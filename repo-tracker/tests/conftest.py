from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
import sqlalchemy as sa

from repo_tracker.config import Settings
from repo_tracker.db import Database, upgrade
from repo_tracker.graph import GraphQuery, GraphStore
from repo_tracker.repos import RepoSpec
from repo_tracker.store import Store
from repo_tracker.sync import Tracker

API = "https://api.github.test"
# The suite runs on SQLite (a file per test) unless TRACKER_TEST_DATABASE_URL names a PostgreSQL database
# (with pgvector available); that database's public schema is dropped and migrated again before every test.
PG_URL = os.environ.get("TRACKER_TEST_DATABASE_URL", "").strip()


@pytest.fixture(autouse=True)
def database_url(monkeypatch, tmp_path) -> str:
    """The test's database, also in TRACKER_DATABASE_URL so the CLI and Settings() find it."""
    for name in list(os.environ):
        if name.startswith(("TRACKER_EMBED", "TRACKER_DB_", "TRACKER_GITHUB_TOKEN")) or name == "TRACKER_DATABASE_URL":
            monkeypatch.delenv(name)
    if not PG_URL:
        return ""
    engine = sa.create_engine(PG_URL)
    with engine.begin() as conn:
        conn.execute(sa.text("DROP SCHEMA public CASCADE"))
        conn.execute(sa.text("CREATE SCHEMA public"))
    engine.dispose()
    monkeypatch.setenv("TRACKER_DATABASE_URL", PG_URL)
    return PG_URL


@pytest.fixture(autouse=True)
def git_identity(monkeypatch, tmp_path_factory):
    """Commits made by the tests: fixed identity, no user or system git config (signing, hooks, helpers)."""
    home = tmp_path_factory.mktemp("gitconfig")
    (home / "config").write_text("[init]\n\tdefaultBranch = main\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Dana Park")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "dana@harbor.test")


class Upstream:
    """A working copy that publishes to a bare remote: the repository the tracker follows."""

    def __init__(self, root: Path, name: str = "acme/widgets") -> None:
        self.work = root / "work" / name
        self.bare = root / "remotes" / f"{name}.git"
        self.clock = 0
        self.work.mkdir(parents=True)
        self.bare.parent.mkdir(parents=True, exist_ok=True)
        self.git("init", "--quiet", "-b", "main")
        subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(self.bare)], check=True)

    def git(self, *args: str) -> str:
        self.clock += 1
        stamp = f"2026-11-{1 + self.clock // 1440:02d}T{(self.clock // 60) % 24:02d}:{self.clock % 60:02d}:00+05:30"
        proc = subprocess.run(["git", *args], cwd=self.work, capture_output=True, text=True, check=True, timeout=60,
                              env={**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})
        return proc.stdout.strip()

    def commit(self, message: str, files: dict[str, str] | None = None) -> str:
        default = {message.split()[0].lower() + ".txt": message}
        for path, text in (default if files is None else files).items():
            target = self.work / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        self.git("add", "-A")
        self.git("commit", "--quiet", "--allow-empty", "-m", message)
        return self.head()

    def head(self, rev: str = "HEAD") -> str:
        return self.git("rev-parse", rev)

    def publish(self) -> None:
        subprocess.run(["git", "push", "--quiet", "--mirror", "--force", str(self.bare)], cwd=self.work,
                       capture_output=True, check=True, timeout=60)


@pytest.fixture
def upstream(tmp_path) -> Upstream:
    return Upstream(tmp_path)


@pytest.fixture
def settings(tmp_path, database_url) -> Settings:
    s = Settings()
    s.repos = []
    s.data_dir = tmp_path / "data"
    s.database_url = database_url
    s.db_auto_migrate = True
    s.embed_enabled = True
    s.embed_provider = "hash"
    s.embed_dim = 64
    s.poll_seconds = 0
    s.token = "tracktok"
    s.github_token = ""
    s.github_tokens = {}
    s.github_api = API
    s.github_git = str(tmp_path / "remotes")
    s.defect_labels = frozenset({"bug", "defect"})
    s.backfill_commits = 0
    s.http_timeout = 5
    s.git_timeout = 60
    return s


@pytest.fixture
def db(settings) -> Database:
    d = Database(settings.database)
    upgrade(d)
    yield d
    d.close()


@pytest.fixture
def store(db) -> Store:
    return Store(db)


def git_spec(upstream: Upstream) -> RepoSpec:
    return RepoSpec("git", "widgets", str(upstream.bare))


GITHUB_SPEC = RepoSpec("github", "acme/widgets", "acme/widgets")


# ---------------------------------------------------------------------- a fake GitHub REST API
def raw_pull(number: int, *, state: str = "open", head_sha: str = "a" * 40, title: str | None = None,
             updated: str = "2026-11-01T10:00:00Z", merged_at: str | None = None, closed_at: str | None = None,
             labels: tuple[str, ...] = (), draft: bool = False, base: str = "main") -> dict[str, Any]:
    return {"number": number, "title": title or f"PR {number}", "state": state, "draft": draft,
            "user": {"login": "dana"}, "head": {"ref": f"feature/{number}", "sha": head_sha},
            "base": {"ref": base}, "merge_commit_sha": "m" * 40, "labels": [{"name": x} for x in labels],
            "html_url": f"https://github.com/acme/widgets/pull/{number}", "created_at": "2026-11-01T09:00:00Z",
            "updated_at": updated, "closed_at": closed_at, "merged_at": merged_at}


def raw_issue(number: int, *, state: str = "open", labels: tuple[str, ...] = (), title: str | None = None,
              updated: str = "2026-11-01T10:00:00Z", closed_at: str | None = None,
              pull: bool = False) -> dict[str, Any]:
    out = {"number": number, "title": title or f"Issue {number}", "state": state, "user": {"login": "lee"},
           "labels": [{"name": x} for x in labels], "html_url": f"https://github.com/acme/widgets/issues/{number}",
           "created_at": "2026-11-01T09:00:00Z", "updated_at": updated, "closed_at": closed_at}
    if pull:
        out["pull_request"] = {"url": "..."}
    return out


def raw_release(rid: int, tag: str, *, name: str | None = None, draft: bool = False,
                prerelease: bool = False) -> dict[str, Any]:
    return {"id": rid, "tag_name": tag, "name": name, "draft": draft, "prerelease": prerelease,
            "target_commitish": "main", "author": {"login": "dana"},
            "html_url": f"https://github.com/acme/widgets/releases/tag/{tag}",
            "created_at": f"2026-11-0{rid % 9 + 1}T08:00:00Z", "published_at": f"2026-11-0{rid % 9 + 1}T09:00:00Z"}


class FakeGitHub:
    def __init__(self) -> None:
        self.repo = {"default_branch": "main"}
        self.pulls: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []
        self.releases: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.not_modified = 0
        self.fail: dict[str, int] = {}      # path suffix -> status to answer with
        self.rate_limited = False
        self.down = False
        self.etags = True

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        if self.rate_limited:
            return httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1767225600"},
                                  json={"message": "API rate limit exceeded"})
        path = request.url.path
        query = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        for suffix, status in self.fail.items():
            if path.endswith(suffix):
                return httpx.Response(status, json={"message": "nope"})
        base = "/repos/acme/widgets"
        if path == base:
            body: list[Any] | dict[str, Any] = self.repo
        elif path == base + "/pulls":
            body = sorted(self.pulls, key=lambda p: p["updated_at"], reverse=True)
        elif path == base + "/issues":
            since = query.get("since", "")
            body = sorted([i for i in self.issues if i["updated_at"] >= since], key=lambda i: i["updated_at"])
        elif path == base + "/releases":
            body = sorted(self.releases, key=lambda r: r["id"], reverse=True)
        else:
            return httpx.Response(404, json={"message": "Not Found"})
        headers = {}
        if isinstance(body, list):
            per_page, page = int(query.get("per_page", "100")), int(query.get("page", "1"))
            total = len(body)
            body = body[(page - 1) * per_page: page * per_page]
            if page * per_page < total:
                nxt = request.url.copy_merge_params({"page": str(page + 1)})
                headers["link"] = f'<{nxt}>; rel="next"'
        if self.etags:
            etag = '"' + hashlib.sha1(json.dumps([body, headers], sort_keys=True).encode()).hexdigest() + '"'
            if request.headers.get("if-none-match") == etag:
                self.not_modified += 1
                return httpx.Response(304, headers={"etag": etag})
            headers["etag"] = etag
        return httpx.Response(200, json=body, headers=headers)


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def transport(github) -> httpx.MockTransport:
    return httpx.MockTransport(github.handler)


# ---------------------------------------------------------------------- a tracked repository with a code graph
KEY = GITHUB_SPEC.key
CORE = "pkg/core.py"
SAVE = f"{CORE}::save"

V1 = {
    "pkg/__init__.py": "from .core import save\n",
    CORE: "def save(x):\n    return helper(x)\n\n\ndef helper(x):\n    return x\n\n\nclass Store:\n"
          "    def put(self, x):\n        save(x)\n",
    "app.py": "from pkg import save\n\n\ndef main():\n    save(1)\n",
    "tests/test_core.py": "from pkg.core import Store\n\n\ndef test_put():\n    Store().put(1)\n",
    "web/util.ts": "export function fmt(v: number) { return v.toFixed(2); }\n",
    "web/main.test.ts": "import { fmt } from './util';\ntest('formats', () => { fmt(1); });\n",
    "CODEOWNERS": "* @all\npkg/ @core\n",
    "node_modules/dep/index.js": "function vendored() {}\n",
    "README.md": "# widgets\n",
}


@pytest.fixture
def graph(db):
    return GraphStore(db)


@pytest.fixture
def world(settings, store, graph, upstream, github, transport):
    """A GitHub repository with two releases' worth of history, a merged pull request and a fixed defect."""
    upstream.commit("Widgets v1", V1)
    upstream.git("tag", "v1")
    upstream.git("checkout", "--quiet", "-b", "feature/fast-save")
    upstream.commit("Faster save, fixes #7", {CORE: V1[CORE].replace("return helper(x)", "return helper(x) or x")})
    upstream.git("checkout", "--quiet", "main")
    upstream.git("merge", "--quiet", "--no-ff", "-m", "Merge pull request #3", "feature/fast-save")
    upstream.git("rm", "--quiet", "app.py")
    upstream.commit("Drop the app; add load", {"pkg/load.py": "from pkg.core import save\n\n\ndef load():\n"
                                                                "    save(2)\n"})
    upstream.git("tag", "v2")
    upstream.publish()
    settings.repos = [GITHUB_SPEC]
    feature = upstream.head("feature/fast-save")
    github.pulls = [raw_pull(3, state="closed", head_sha=feature, merged_at="2026-11-02T00:00:00Z",
                             closed_at="2026-11-02T00:00:00Z", updated="2026-11-02T00:00:00Z",
                             title="Faster save (closes #8)") | {"head": {"ref": "feature/fast-save", "sha": feature},
                                                                 "merge_commit_sha": upstream.head("HEAD~1")}]
    github.issues = [raw_issue(7, labels=("bug",), state="closed", closed_at="2026-11-02T00:00:00Z")]
    github.releases = [raw_release(1, "v1"), raw_release(2, "v2")]
    tracker = Tracker(settings, store, transport, graph)
    report = tracker.sync(GITHUB_SPEC)
    assert report.errors == [] and report.graph == {"events": report.new_events, "revisions": 3}
    return tracker, GraphQuery(graph, tracker.mirror(GITHUB_SPEC))
