from __future__ import annotations

import pytest

from repo_tracker.config import Settings, parse_tokens
from repo_tracker.db import Database, upgrade
from repo_tracker.repos import RepoSpec, parse_repo, parse_repos
from repo_tracker.store import Event, Store


@pytest.mark.parametrize(("text", "expected"), [
    ("acme/widgets", RepoSpec("github", "acme/widgets", "acme/widgets")),
    (" github:acme/widgets ", RepoSpec("github", "acme/widgets", "acme/widgets")),
    ("https://github.com/acme/widgets.git", RepoSpec("github", "acme/widgets", "acme/widgets")),
    ("https://github.com/acme/widgets/", RepoSpec("github", "acme/widgets", "acme/widgets")),
    ("git:D:/repos/legacy.git", RepoSpec("git", "legacy", "D:/repos/legacy.git")),
    ("git:git@example.com:team/legacy.git", RepoSpec("git", "legacy", "git@example.com:team/legacy.git")),
    ("git:https://example.com/team/legacy/", RepoSpec("git", "legacy", "https://example.com/team/legacy/")),
    ("clone:/sources/agentic-sdlc-platform", RepoSpec("clone", "agentic-sdlc-platform",
                                                      "/sources/agentic-sdlc-platform")),
])
def test_parse_repo(text, expected):
    assert parse_repo(text) == expected
    assert expected.key == f"{expected.provider}:{expected.name}"


@pytest.mark.parametrize("text", ["widgets", "gitlab:acme/widgets", "acme/widgets/extra", "git:/", "github:"])
def test_parse_repo_rejects(text):
    with pytest.raises(ValueError):
        parse_repo(text)


def test_parse_repos_list_and_duplicates():
    assert [s.key for s in parse_repos("acme/a, ,git:/x/b.git,")] == ["github:acme/a", "git:b"]
    assert parse_repos("") == []
    with pytest.raises(ValueError, match="twice"):
        parse_repos("acme/a,https://github.com/acme/a")


def test_settings_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("TRACKER_REPOS", "acme/a,git:/x/b.git")
    monkeypatch.setenv("TRACKER_DATA", str(tmp_path))
    monkeypatch.setenv("TRACKER_POLL_SECONDS", "60")
    monkeypatch.setenv("TRACKER_DEFECT_LABELS", "Bug, regression,")
    monkeypatch.delenv("TRACKER_GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_x")
    monkeypatch.setenv("TRACKER_BACKFILL_COMMITS", "50")
    s = Settings()
    assert [r.key for r in s.repos] == ["github:acme/a", "git:b"]
    assert s.db_path == tmp_path / "tracker.db" and s.mirrors_dir == tmp_path / "mirrors"
    assert s.poll_seconds == 60 and s.backfill_commits == 50
    assert s.defect_labels == {"bug", "regression"}
    assert s.github_token == "ghp_x"


def test_store_events_are_idempotent_and_filterable(store):
    events = [Event("r1", "commit.added", "abc", {"n": 1}, "2026-11-01T00:00:00Z"),
              Event("r1", "pr.opened", "pr#1", {}), Event("r2", "pr.merged", "pr#1", {})]
    assert store.append(events) == 3
    assert store.append(events) == 0                       # same ids: dropped
    assert store.append([Event("r1", "pr.opened", "pr#1", {}, dedupe="again")]) == 1
    assert store.last_seq() == 4 and store.count() == 4 and store.count("r2") == 1
    assert [e["kind"] for e in store.events(kind="pr.*")] == ["pr.opened", "pr.merged", "pr.opened"]
    assert [e["seq"] for e in store.events(kind="pr.merged")] == [3]
    first = store.events(repo="r1", limit=1)[0]
    assert first["payload"] == {"n": 1} and first["occurred_at"] == "2026-11-01T00:00:00Z"
    assert [e["seq"] for e in store.events(after=2)] == [3, 4]


def test_store_state_tables(store):
    assert store.ensure_repo("git:x", "git", "x", "/x") is True
    assert store.ensure_repo("git:x", "git", "x", "/x") is False
    store.set_default_branch("git:x", "main")
    store.record_sync("git:x", "boom")
    assert store.repo("git:x")["last_error"] == "boom" and store.repo("git:x")["last_ok_at"] is None
    store.record_sync("git:x", None)
    row = store.repos()[0]
    assert row["last_error"] is None and row["last_ok_at"] and row["default_branch"] == "main"
    assert store.repo("nope") is None

    store.replace_refs("git:x", {"refs/heads/main": "1" * 40})
    store.replace_refs("git:x", {"refs/heads/dev": "2" * 40})
    assert store.refs("git:x") == {"refs/heads/dev": "2" * 40}

    store.put_item("git:x", "pull", "1", {"a": 1})
    assert store.items("git:x", "pull") == {"1": {"a": 1}}
    store.delete_item("git:x", "pull", "1")
    assert store.items("git:x", "pull") == {}

    assert store.cursor("git:x", "pull") is None
    store.set_cursor("git:x", "pull", "t1")
    assert store.cursor("git:x", "pull") == "t1"
    assert store.cached("u") is None
    store.cache("u", '"e"', {"body": [1]})
    assert store.cached("u") == ('"e"', {"body": [1]})


def test_store_transaction_rolls_back(store):
    with pytest.raises(RuntimeError), store.transaction():
        store.append([Event("r", "k", "s")])
        raise RuntimeError("crash")
    assert store.count() == 0
    with store.transaction():
        store.append([Event("r", "k", "s")])
    assert store.count() == 1


def test_store_reopens_existing_database(settings):
    first = Database(settings.database)
    upgrade(first)
    Store(first).append([Event("r", "k", "s")])
    first.close()
    again = Database(settings.database)
    upgrade(again)                       # already at head: nothing to do
    assert Store(again).count() == 1
    again.close()


def test_a_token_per_github_account(monkeypatch, settings):
    monkeypatch.setenv("TRACKER_GITHUB_TOKENS", " ShanKonduru:tok_a , acme:tok_b,")
    monkeypatch.setenv("TRACKER_GITHUB_TOKEN", "tok_default")
    s = Settings()
    assert s.github_tokens == {"shankonduru": "tok_a", "acme": "tok_b"}
    assert s.github_token_for("shankonduru/VandV4MedTec") == "tok_a"
    assert s.github_token_for("Acme/widgets") == "tok_b"
    assert s.github_token_for("someone/else") == "tok_default"
    assert parse_tokens("") == {}
    for bad in ("acme", "acme:", ":tok", "acme:x,ACME:y"):
        with pytest.raises(ValueError, match="TRACKER_GITHUB_TOKENS"):
            parse_tokens(bad)
    # the host gets its owner's token, for the API and for git
    from repo_tracker.hosts import make_host
    from repo_tracker.repos import RepoSpec as Spec
    settings.github_tokens, settings.github_token = {"acme": "tok_b"}, "tok_default"
    store = Store(Database(settings.database))
    host = make_host(Spec("github", "acme/widgets", "acme/widgets"), settings, store)
    assert host.token == "tok_b" and host.http.headers["authorization"] == "Bearer tok_b"
    host.close()
    other = make_host(Spec("github", "zed/x", "zed/x"), settings, store)
    assert other.token == "tok_default"
    other.close()
    store.db.close()
