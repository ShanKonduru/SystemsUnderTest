"""One sync of a repository: fetch its mirror, poll its host, diff against the last sync, log the events.

Events (kind: subject; the payload is the item's snapshot unless noted):

repo.tracked          repo key       first sync of a repository
commit.added          sha            a commit seen for the first time; ref/branch say where it arrived
merge.committed       sha            a commit with more than one parent (also logged as commit.added)
branch.created        refs/heads/x   sha
branch.updated        refs/heads/x   before, after, forced (not a fast-forward), commits (new on the branch)
branch.deleted        refs/heads/x   last sha
tag.created / tag.moved / tag.deleted   refs/tags/x
pr.opened / pr.synchronized (new head) / pr.edited (changes) / pr.closed / pr.reopened / pr.merged   pr#N
issue.opened / issue.edited (changes) / issue.closed / issue.reopened   issue#N; "defect" says whether the
                      issue carries one of TRACKER_DEFECT_LABELS
release.published / release.edited / release.deleted   release#<id>

On a repository's first sync its whole current state is logged this way (history included), so a consumer that
reads the log from seq 0 can rebuild everything without asking the host.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from repo_tracker.config import Settings
from repo_tracker.gitmirror import REFSPECS, GitError, Mirror
from repo_tracker.graph import GraphBuilder, GraphStore
from repo_tracker.hosts import Host, HostError, RateLimited, Snapshot, make_host
from repo_tracker.repos import RepoSpec
from repo_tracker.store import Event, Store
from repo_tracker.vectors import EmbedError, VectorIndex

MAX_LISTED_COMMITS = 200          # branch.updated lists at most this many of the branch's new commits
PR_FIELDS = ("title", "body", "draft", "labels", "base_ref")
ISSUE_FIELDS = ("title", "body", "labels", "defect")
RELEASE_FIELDS = ("tag", "name", "prerelease")


def utc(stamp: str | None) -> str | None:
    """Any ISO-8601 time as UTC "...Z" (git reports the committer's own offset)."""
    if not stamp:
        return None
    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass
class Report:
    repo: str
    new_events: int = 0
    errors: list[str] = field(default_factory=list)
    graph: dict[str, int] | None = None
    vectors: dict[str, int] | None = None
    enriched: dict[str, int] | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"repo": self.repo, "new_events": self.new_events, "ok": not self.errors,
                               "errors": self.errors}
        if self.graph is not None:
            out["graph"] = self.graph
        if self.vectors is not None:
            out["vectors"] = self.vectors
        if self.enriched is not None:
            out["enriched"] = self.enriched
        return out


# ---------------------------------------------------------------------- host item diffs (pure)
def _changes(prev: Snapshot, cur: Snapshot, fields: tuple[str, ...]) -> dict[str, Any]:
    # a description is only said to have changed (the payload has the new one); the rest give from and to
    return {f: {"changed": True} if f == "body" else {"from": prev.get(f), "to": cur.get(f)}
            for f in fields if (prev.get(f) or None) != (cur.get(f) or None)}


def _state_events(repo: str, family: str, subject: str, prev_state: str | None, cur: Snapshot) -> list[Event]:
    state = cur["state"]
    if state == prev_state:
        return []
    if state == "merged":
        return [Event(repo, f"{family}.merged", subject, cur, utc(cur.get("merged_at")))]
    if state == "closed":
        return [Event(repo, f"{family}.closed", subject, cur, utc(cur.get("closed_at")), cur.get("closed_at") or "")]
    if prev_state is None:
        return []
    return [Event(repo, f"{family}.reopened", subject, cur, utc(cur["updated_at"]), cur["updated_at"])]


def diff_pull(repo: str, prev: Snapshot | None, cur: Snapshot) -> list[Event]:
    subject = f"pr#{cur['number']}"
    if prev is None:
        opened = Event(repo, "pr.opened", subject, cur, utc(cur["created_at"]))
        return [opened, *_state_events(repo, "pr", subject, None, cur)]
    events = []
    if cur["head_sha"] != prev["head_sha"]:
        events.append(Event(repo, "pr.synchronized", subject, {**cur, "before": prev["head_sha"]},
                            utc(cur["updated_at"]), cur["head_sha"]))
    if changes := _changes(prev, cur, PR_FIELDS):
        events.append(Event(repo, "pr.edited", subject, {**cur, "changes": changes}, utc(cur["updated_at"]),
                            cur["updated_at"]))
    return events + _state_events(repo, "pr", subject, prev["state"], cur)


def diff_issue(repo: str, prev: Snapshot | None, cur: Snapshot) -> list[Event]:
    subject = f"issue#{cur['number']}"
    if prev is None:
        opened = Event(repo, "issue.opened", subject, cur, utc(cur["created_at"]))
        return [opened, *_state_events(repo, "issue", subject, None, cur)]
    events = []
    if changes := _changes(prev, cur, ISSUE_FIELDS):
        events.append(Event(repo, "issue.edited", subject, {**cur, "changes": changes}, utc(cur["updated_at"]),
                             cur["updated_at"]))
    return events + _state_events(repo, "issue", subject, prev["state"], cur)


def diff_releases(repo: str, old: dict[str, Snapshot], current: list[Snapshot]) -> list[Event]:
    events = []
    for cur in sorted(current, key=lambda r: (r.get("published_at") or r["created_at"], r["id"])):
        subject, prev = f"release#{cur['id']}", old.get(str(cur["id"]))
        if prev is None:
            events.append(Event(repo, "release.published", subject, cur, utc(cur.get("published_at"))))
        elif changes := _changes(prev, cur, RELEASE_FIELDS):
            stamp = "|".join(str(cur[f]) for f in RELEASE_FIELDS)
            events.append(Event(repo, "release.edited", subject, {**cur, "changes": changes}, None, stamp))
    seen = {str(r["id"]) for r in current}
    events += [Event(repo, "release.deleted", f"release#{key}", prev)
               for key, prev in sorted(old.items()) if key not in seen]
    return events


# ---------------------------------------------------------------------- the tracker
class Tracker:
    def __init__(self, settings: Settings, store: Store, transport: httpx.BaseTransport | None = None,
                 graph: GraphStore | None = None, vectors: VectorIndex | None = None, llm: Any = None) -> None:
        self.settings, self.store, self.transport = settings, store, transport
        # with a graph store, every sync ends with a graph build of the repository, with a vector index (which
        # needs the graph) with a refresh of its embeddings, and (TRACKER_ENRICH=1) with the enricher's analyses
        self.builder = GraphBuilder(settings, store, graph) if graph is not None else None
        self.vectors = vectors if graph is not None else None
        self.enricher = None
        if graph is not None and settings.enrich_enabled:
            from repo_tracker.enrich import Enricher

            if llm is None:
                from harbor_llm import make_llm

                llm = make_llm(override_var="TRACKER_LLM_PROVIDER")
            self.enricher = Enricher(settings, store, graph, llm)

    def sync_all(self, only: str | None = None) -> list[Report]:
        return [self.sync(spec) for spec in self.settings.repos if only in (None, spec.key)]

    def sync(self, spec: RepoSpec) -> Report:
        report = Report(spec.key)
        self.store.ensure_repo(spec.key, spec.provider, spec.name, spec.location)
        host = make_host(spec, self.settings, self.store, self.transport)
        try:
            try:
                report.new_events += self._sync_git(spec, host)
            except (GitError, HostError) as exc:
                report.errors.append(str(exc))
            for step in (self._sync_pulls, self._sync_issues, self._sync_releases):
                try:
                    report.new_events += step(spec, host)
                except RateLimited as exc:
                    report.errors.append(str(exc))
                    break
                except HostError as exc:
                    report.errors.append(str(exc))
            if self.builder is not None:
                try:
                    report.graph = self.builder.build(spec, self.mirror(spec, host))
                except GitError as exc:
                    report.errors.append(f"graph: {exc}")
                else:
                    if self.vectors is not None:
                        try:
                            report.vectors = self.vectors.refresh(spec.key, self.mirror(spec, host))
                        except (EmbedError, GitError) as exc:
                            report.errors.append(f"vectors: {exc}")
                    if self.enricher is not None:
                        try:
                            report.enriched = asyncio.run(self.enricher.run(spec, self.mirror(spec, host)))
                        except Exception as exc:  # a model or network failure: retried on the next sync
                            report.errors.append(f"enrich: {type(exc).__name__}: {exc}")
        finally:
            host.close()
        self.store.record_sync(spec.key, "; ".join(report.errors) or None)
        return report

    # ------------------------------------------------------------------ git
    def mirror(self, spec: RepoSpec, host: Host | None = None) -> Mirror:
        """The repository's mirror; without a host it can only be read, not fetched."""
        folder = re.sub(r"[^A-Za-z0-9_.-]", "__", spec.name) + ".git"
        return Mirror(self.settings.mirrors_dir / spec.provider / folder, host.clone_url if host else "",
                      host.token if host else "", self.settings.git_timeout,
                      host.refspecs if host else REFSPECS)

    def _sync_git(self, spec: RepoSpec, host: Host) -> int:
        key = spec.key
        mirror = self.mirror(spec, host)
        mirror.fetch()
        try:
            default = host.default_branch()
        except HostError:   # the API is down or out of quota: git alone can still answer
            default = None
        default = default or mirror.default_branch()
        first = self.store.cursor(key, "git") is None
        old, new = self.store.refs(key), mirror.refs()
        events: list[Event] = []
        if first:
            events.append(Event(key, "repo.tracked", key, {"provider": spec.provider, "location": spec.location,
                                                            "default_branch": default}))

        def order(ref: str) -> tuple[int, str]:
            if ref == f"refs/heads/{default}":
                return 0, ref
            return (1 if ref.startswith("refs/heads/") else 2), ref

        current = set(new.values())
        known = [sha for sha in set(old.values()) if sha in current or mirror.has_commit(sha)]
        limit = self.settings.backfill_commits if first else 0
        for ref in sorted(set(old) | set(new), key=order):
            before, after = old.get(ref), new.get(ref)
            if before == after:
                continue
            is_branch = ref.startswith("refs/heads/")
            short = ref.split("/", 2)[2]
            if after is not None:
                events += self._commit_events(key, mirror, ref, short if is_branch else None, after, known, limit)
                known.append(after)
            family = "branch" if is_branch else "tag"
            if before is None:
                events.append(Event(key, f"{family}.created", ref, {family: short, "sha": after}, dedupe=after or ""))
            elif after is None:
                events.append(Event(key, f"{family}.deleted", ref, {family: short, "sha": before}, dedupe=before))
            elif not is_branch:
                events.append(Event(key, "tag.moved", ref, {"tag": short, "before": before, "after": after},
                                    dedupe=f"{before}..{after}"))
            else:
                events.append(Event(key, "branch.updated", ref, self._update_payload(mirror, short, before, after),
                                    dedupe=f"{before}..{after}"))
        with self.store.transaction():
            added = self.store.append(events)
            self.store.replace_refs(key, new)
            self.store.set_default_branch(key, default)
            self.store.set_cursor(key, "git", "synced")
        return added

    @staticmethod
    def _commit_events(key: str, mirror: Mirror, ref: str, branch: str | None, tip: str, known: list[str],
                       limit: int) -> list[Event]:
        events = []
        for info in mirror.commits(mirror.rev_list([tip], known, limit)):
            merge = len(info["parents"]) > 1
            payload = {**info, "ref": ref, "branch": branch, "merge": merge}
            events.append(Event(key, "commit.added", info["sha"], payload, utc(info["committed_at"])))
            if merge:
                events.append(Event(key, "merge.committed", info["sha"],
                                    {k: payload[k] for k in ("sha", "parents", "subject", "ref", "branch",
                                                             "author", "committed_at")},
                                    utc(info["committed_at"])))
        return events

    @staticmethod
    def _update_payload(mirror: Mirror, branch: str, before: str, after: str) -> dict[str, Any]:
        reachable = mirror.has_commit(before)
        commits = mirror.rev_list([after], [before]) if reachable else []
        return {"branch": branch, "before": before, "after": after,
                "forced": not (reachable and mirror.is_ancestor(before, after)),
                "commits": commits[-MAX_LISTED_COMMITS:], "commit_count": len(commits)}

    # ------------------------------------------------------------------ host items
    def _sync_items(self, spec: RepoSpec, kind: str, items: list[Snapshot] | None, diff: Any) -> int:
        if items is None:
            return 0
        old = self.store.items(spec.key, kind)
        events: list[Event] = []
        for cur in sorted(items, key=lambda x: (x["updated_at"], x["number"])):
            events += diff(spec.key, old.get(str(cur["number"])), cur)
            old[str(cur["number"])] = cur
        with self.store.transaction():
            added = self.store.append(events)
            for cur in items:
                self.store.put_item(spec.key, kind, str(cur["number"]), cur)
            if items:
                self.store.set_cursor(spec.key, kind, max(x["updated_at"] for x in items))
        return added

    def _sync_pulls(self, spec: RepoSpec, host: Host) -> int:
        return self._sync_items(spec, "pull", host.pulls(self.store.cursor(spec.key, "pull")), diff_pull)

    def _sync_issues(self, spec: RepoSpec, host: Host) -> int:
        items = host.issues(self.store.cursor(spec.key, "issue"))
        labels = self.settings.defect_labels
        for item in items or []:
            item["defect"] = bool(labels & {x.lower() for x in item["labels"]})
        return self._sync_items(spec, "issue", items, diff_issue)

    def _sync_releases(self, spec: RepoSpec, host: Host) -> int:
        current = host.releases()
        if current is None:
            return 0
        old = self.store.items(spec.key, "release")
        events = diff_releases(spec.key, old, current)
        with self.store.transaction():
            added = self.store.append(events)
            for cur in current:
                self.store.put_item(spec.key, "release", str(cur["id"]), cur)
            for key in set(old) - {str(r["id"]) for r in current}:
                self.store.delete_item(spec.key, "release", key)
        return added
