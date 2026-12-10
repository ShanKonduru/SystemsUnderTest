from __future__ import annotations

import subprocess

from conftest import GITHUB_SPEC, git_spec, raw_issue, raw_pull, raw_release

from repo_tracker.hosts import CloneHost
from repo_tracker.repos import RepoSpec
from repo_tracker.sync import Tracker, diff_issue, diff_pull, diff_releases, utc


def kinds(store, after: int = 0) -> list[tuple[str, str]]:
    return [(e["kind"], e["subject"]) for e in store.events(after=after, limit=1000)]


def test_utc():
    assert utc(None) is None
    assert utc("2026-11-01T10:00:00+05:30") == "2026-11-01T04:30:00Z"
    assert utc("2026-11-01T10:00:00Z") == "2026-11-01T10:00:00Z"


# ---------------------------------------------------------------------- git: commits, branches, tags, merges
def test_first_sync_logs_the_whole_history(settings, store, upstream):
    c1 = upstream.commit("One")
    upstream.git("tag", "-a", "v1.0.0", "-m", "first release")
    upstream.git("checkout", "--quiet", "-b", "feature/login")
    c2 = upstream.commit("Login")
    upstream.git("checkout", "--quiet", "main")
    c3 = upstream.commit("Two")
    upstream.publish()
    settings.repos = [spec := git_spec(upstream)]

    report = Tracker(settings, store).sync(spec)
    assert report.as_dict() == {"repo": "git:widgets", "new_events": 7, "ok": True, "errors": []}
    assert kinds(store) == [
        ("repo.tracked", "git:widgets"),
        ("commit.added", c1), ("commit.added", c3), ("branch.created", "refs/heads/main"),
        ("commit.added", c2), ("branch.created", "refs/heads/feature/login"),
        ("tag.created", "refs/tags/v1.0.0"),
    ]
    commit = store.events(kind="commit.added")[2]["payload"]
    assert commit["branch"] == "feature/login" and commit["ref"] == "refs/heads/feature/login"
    assert commit["merge"] is False and commit["subject"] == "Login"
    assert store.events(kind="repo.tracked")[0]["payload"]["default_branch"] == "main"
    assert store.repo("git:widgets")["default_branch"] == "main"
    assert store.events(kind="commit.added")[0]["occurred_at"].endswith("Z")

    assert Tracker(settings, store).sync(spec).new_events == 0       # nothing changed, nothing logged


def test_later_syncs_log_changes(settings, store, upstream):
    base = upstream.commit("Base")
    upstream.git("branch", "old")
    upstream.git("branch", "rewrite")
    upstream.git("tag", "moving")
    upstream.publish()
    spec = git_spec(upstream)
    tracker = Tracker(settings, store)
    tracker.sync(spec)
    seq = store.last_seq()

    # feature branch with a commit, merged into main with a merge commit
    upstream.git("checkout", "--quiet", "-b", "feature/pay")
    f1 = upstream.commit("Pay")
    upstream.git("checkout", "--quiet", "main")
    m1 = upstream.commit("Main work")
    upstream.git("merge", "--quiet", "--no-ff", "-m", "Merge feature/pay", "feature/pay")
    merge = upstream.head()
    # a force-push: rewrite gets a commit that replaces its history
    upstream.git("checkout", "--quiet", "--orphan", "fresh")
    orphan = upstream.commit("Orphan")
    upstream.git("branch", "-f", "rewrite", orphan)
    upstream.git("checkout", "--quiet", "main")
    upstream.git("branch", "-D", "fresh")
    upstream.git("branch", "-D", "old")
    upstream.git("tag", "-f", "moving", merge)
    upstream.publish()

    tracker.sync(spec)
    assert kinds(store, seq) == [
        ("commit.added", m1), ("commit.added", f1), ("commit.added", merge), ("merge.committed", merge),
        ("branch.updated", "refs/heads/main"),
        ("branch.created", "refs/heads/feature/pay"),
        ("branch.deleted", "refs/heads/old"),
        ("commit.added", orphan), ("branch.updated", "refs/heads/rewrite"),
        ("tag.moved", "refs/tags/moving"),
    ]
    updates = {e["subject"]: e["payload"] for e in store.events(after=seq, kind="branch.updated")}
    assert updates["refs/heads/main"] == {"branch": "main", "before": base, "after": merge, "forced": False,
                                          "commits": [m1, f1, merge], "commit_count": 3}
    assert updates["refs/heads/rewrite"]["forced"] is True
    assert store.events(after=seq, kind="merge.committed")[0]["payload"]["parents"] == [m1, f1]
    assert store.events(after=seq, kind="branch.deleted")[0]["payload"] == {"branch": "old", "sha": base}

    seq = store.last_seq()
    upstream.git("tag", "-d", "moving")
    upstream.publish()
    tracker.sync(spec)
    assert kinds(store, seq) == [("tag.deleted", "refs/tags/moving")]


def test_branch_update_when_the_old_tip_is_gone(settings, store, upstream, monkeypatch):
    upstream.commit("Base")
    upstream.publish()
    spec = git_spec(upstream)
    tracker = Tracker(settings, store)
    tracker.sync(spec)
    store.replace_refs(spec.key, {"refs/heads/main": "f" * 40})     # a tip the mirror never had
    upstream.commit("Next")
    upstream.publish()
    tracker.sync(spec)
    update = store.events(kind="branch.updated")[0]["payload"]
    assert update["forced"] is True and update["commits"] == [] and update["before"] == "f" * 40


def test_backfill_limit_applies_to_the_first_sync_only(settings, store, upstream):
    for n in range(5):
        upstream.commit(f"C{n}")
    upstream.publish()
    settings.backfill_commits = 2
    spec = git_spec(upstream)
    tracker = Tracker(settings, store)
    tracker.sync(spec)
    assert [e["payload"]["subject"] for e in store.events(kind="commit.added")] == ["C3", "C4"]
    for n in range(5, 9):
        upstream.commit(f"C{n}")
    upstream.publish()
    tracker.sync(spec)
    assert len(store.events(kind="commit.added")) == 6


def test_git_errors_are_reported_and_recorded(settings, store, tmp_path):
    spec = RepoSpec("git", "missing", str(tmp_path / "missing.git"))
    settings.repos = [spec]
    report = Tracker(settings, store).sync_all()[0]
    assert report.errors and "fetch" in report.errors[0]
    assert store.repo("git:missing")["last_error"] == report.errors[0]
    assert Tracker(settings, store).sync_all(only="git:other") == []


# ---------------------------------------------------------------------- GitHub: PRs, issues, releases
def test_github_repository_end_to_end(settings, store, upstream, github, transport):
    upstream.commit("One")
    upstream.publish()
    settings.repos = [GITHUB_SPEC]
    github.pulls = [raw_pull(1), raw_pull(2, state="closed", merged_at="2026-11-01T11:00:00Z",
                                          closed_at="2026-11-01T11:00:00Z", updated="2026-11-01T11:00:00Z")]
    github.issues = [raw_issue(7, labels=("Bug",)), raw_issue(8, labels=("question",)), raw_issue(1, pull=True)]
    github.releases = [raw_release(1, "v1.0.0")]
    tracker = Tracker(settings, store, transport)

    report = tracker.sync(GITHUB_SPEC)
    assert report.errors == []
    assert [k for k in kinds(store) if not k[0].startswith(("commit", "branch", "repo"))] == [
        ("pr.opened", "pr#1"), ("pr.opened", "pr#2"), ("pr.merged", "pr#2"),
        ("issue.opened", "issue#7"), ("issue.opened", "issue#8"), ("release.published", "release#1"),
    ]
    defects = {e["subject"]: e["payload"]["defect"] for e in store.events(kind="issue.opened")}
    assert defects == {"issue#7": True, "issue#8": False}
    assert store.cursor("github:acme/widgets", "pull") == "2026-11-01T11:00:00Z"

    seq = store.last_seq()
    assert tracker.sync(GITHUB_SPEC).new_events == 0
    assert github.not_modified >= 3                                  # unchanged listings cost no quota

    github.pulls[0] = raw_pull(1, head_sha="b" * 40, title="PR one, renamed", updated="2026-11-02T00:00:00Z")
    github.issues[1] = raw_issue(8, labels=("defect",), updated="2026-11-02T00:00:00Z")
    github.issues[0] = raw_issue(7, labels=("Bug",), state="closed", closed_at="2026-11-02T01:00:00Z",
                                 updated="2026-11-02T01:00:00Z")
    github.releases = [raw_release(1, "v1.0.0", name="First"), raw_release(2, "v1.1.0")]
    tracker.sync(GITHUB_SPEC)
    assert kinds(store, seq) == [
        ("pr.synchronized", "pr#1"), ("pr.edited", "pr#1"),
        ("issue.edited", "issue#8"), ("issue.closed", "issue#7"),
        ("release.edited", "release#1"), ("release.published", "release#2"),
    ]
    edited = store.events(after=seq, kind="issue.edited")[0]["payload"]["changes"]
    assert edited == {"labels": {"from": ["question"], "to": ["defect"]}, "defect": {"from": False, "to": True}}

    seq = store.last_seq()
    github.releases = [raw_release(2, "v1.1.0")]
    tracker.sync(GITHUB_SPEC)
    assert kinds(store, seq) == [("release.deleted", "release#1")]
    assert set(store.items("github:acme/widgets", "release")) == {"2"}


def test_rate_limit_stops_the_host_steps_but_not_git(settings, store, upstream, github, transport):
    upstream.commit("One")
    upstream.publish()
    github.rate_limited = True
    report = Tracker(settings, store, transport).sync(GITHUB_SPEC)
    assert len(report.errors) == 1 and "rate limit" in report.errors[0]
    assert [k for k, _ in kinds(store)][:2] == ["repo.tracked", "commit.added"]   # git needs no API
    assert store.repo("github:acme/widgets")["default_branch"] == "main"


def test_other_host_errors_do_not_stop_the_next_step(settings, store, upstream, github, transport):
    upstream.commit("One")
    upstream.publish()
    github.fail = {"/pulls": 500}
    github.releases = [raw_release(1, "v1.0.0")]
    report = Tracker(settings, store, transport).sync(GITHUB_SPEC)
    assert len(report.errors) == 1 and "500" in report.errors[0]
    assert store.events(kind="release.published")


# ---------------------------------------------------------------------- diffs
def snap_pull(**kw):
    base = {"number": 3, "title": "t", "state": "open", "draft": False, "labels": [], "base_ref": "main",
            "head_sha": "a", "created_at": "2026-11-01T00:00:00Z", "updated_at": "2026-11-01T00:00:00Z",
            "closed_at": None, "merged_at": None}
    return base | kw


def test_diff_pull_lifecycle():
    opened = snap_pull()
    assert [e.kind for e in diff_pull("r", None, opened)] == ["pr.opened"]
    closed = snap_pull(state="closed", closed_at="2026-11-01T12:00:00Z", updated_at="2026-11-01T12:00:00Z")
    assert [e.kind for e in diff_pull("r", None, closed)] == ["pr.opened", "pr.closed"]
    assert [e.kind for e in diff_pull("r", opened, closed)] == ["pr.closed"]
    reopened = snap_pull(updated_at="2026-11-02T12:00:00Z")
    assert [e.kind for e in diff_pull("r", closed, reopened)] == ["pr.reopened"]
    drafted = snap_pull(draft=True, labels=["x"], updated_at="2026-11-03T12:00:00Z")
    edit = diff_pull("r", reopened, drafted)[0]
    assert edit.kind == "pr.edited" and edit.payload["changes"] == {"draft": {"from": False, "to": True},
                                                                     "labels": {"from": [], "to": ["x"]}}
    merged = snap_pull(state="merged", merged_at="2026-11-04T00:00:00Z", updated_at="2026-11-04T12:00:00Z")
    assert [(e.kind, e.occurred_at) for e in diff_pull("r", opened, merged)] == [
        ("pr.merged", "2026-11-04T00:00:00Z")]
    assert diff_pull("r", merged, merged) == []
    # closing twice at different times is two events; the same close seen twice is one
    again = snap_pull(state="closed", closed_at="2026-11-09T12:00:00Z", updated_at="2026-11-09T12:00:00Z")
    assert diff_pull("r", reopened, again)[0].id != diff_pull("r", opened, closed)[0].id


def test_diff_issue_and_releases():
    issue = {"number": 1, "title": "x", "state": "open", "labels": [], "defect": False,
             "created_at": "2026-11-01T00:00:00Z", "updated_at": "2026-11-01T00:00:00Z", "closed_at": None}
    assert diff_issue("r", issue, issue) == []
    reopened = diff_issue("r", issue | {"state": "closed"}, issue | {"updated_at": "2026-11-02T00:00:00Z"})
    assert [e.kind for e in reopened] == ["issue.reopened"]
    r1 = {"id": 1, "tag": "v1", "name": "v1", "prerelease": False, "created_at": "c", "published_at": None}
    assert [e.kind for e in diff_releases("r", {}, [r1])] == ["release.published"]
    assert diff_releases("r", {"1": r1}, [r1]) == []


def test_a_working_copy_is_tracked_by_its_origin_branches(settings, store, upstream, tmp_path):
    """clone:<path> mirrors what the working copy knows of its origin, whatever it has checked out locally."""
    upstream.commit("One")
    upstream.git("checkout", "--quiet", "-b", "feature/x")
    upstream.commit("Feature")
    upstream.git("checkout", "--quiet", "main")
    upstream.publish()
    work = tmp_path / "clone"
    subprocess.run(["git", "clone", "--quiet", str(upstream.bare), str(work)], check=True)
    subprocess.run(["git", "-C", str(work), "checkout", "--quiet", "-b", "local-only"], check=True)
    spec = RepoSpec("clone", "clone", str(work))
    report = Tracker(settings, store).sync(spec)
    assert report.errors == []
    assert sorted(store.refs(spec.key)) == ["refs/heads/feature/x", "refs/heads/main"]
    assert store.repo(spec.key)["default_branch"] == "main"

    # without origin/HEAD the checked-out branch is all git can say
    subprocess.run(["git", "-C", str(work), "remote", "set-head", "origin", "--delete"], check=True)
    assert CloneHost(str(work)).default_branch() is None
