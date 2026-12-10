from __future__ import annotations

import pytest
from conftest import GITHUB_SPEC, git_spec, raw_issue, raw_pull, raw_release

from repo_tracker.graph import GraphQuery, GraphStore, NotFound
from repo_tracker.graph.builder import fixed_issues
from repo_tracker.graph.query import FileIndex, resolve
from repo_tracker.sync import Tracker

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
def graph(settings):
    g = GraphStore(settings.graph_db_path)
    yield g
    g.close()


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


def test_structure_and_versions(world, upstream):
    _, q = world
    stats = q.stats(KEY)
    assert stats["rev"] == 3 and stats["revisions"] == 3 and stats["sha"] == upstream.head()
    assert stats["files"] == {"python": 4, "typescript": 2, "other": 2}       # node_modules left out
    assert stats["symbols"] == {"class": 1, "function": 4, "method": 1, "test": 2}
    assert q.stats(KEY, "v1")["symbols"]["function"] == 4 and q.stats(KEY, "v1")["rev"] == 1
    # a commit off the default branch answers as the newest default-branch revision it contains
    assert q.rev(KEY, "feature/fast-save")["rev"] == 1
    assert [s["id"] for s in q.find(KEY, "save")] == [SAVE]
    assert [s["id"] for s in q.find(KEY, "*", kind="function")] == [SAVE, "pkg/core.py::helper", "pkg/load.py::load",
                                                                     "web/util.ts::fmt"]
    assert [s["id"] for s in q.find(KEY, "hel*")] == ["pkg/core.py::helper"]
    assert [s["id"] for s in q.find(KEY, "main", at="v1")] == ["app.py::main"]
    assert q.find(KEY, "main") == []
    with pytest.raises(NotFound):
        q.rev(KEY, "no-such-ref")
    with pytest.raises(NotFound):
        q.symbol(KEY, "app.py::main")


def test_callers_callees_and_tests(world):
    _, q = world
    callers = q.callers(KEY, SAVE)
    assert [(c["id"], c["confidence"]) for c in callers["callers"]] == [
        ("pkg/core.py::Store.put", "same_file"), ("pkg/load.py::load", "imports")]
    # app.py imports pkg (its __init__ re-exports core), so at v1 main is a caller through the package
    assert ("app.py::main", "imports") in [(c["id"], c["confidence"]) for c in q.callers(KEY, SAVE, "v1")["callers"]]
    assert q.callees(KEY, SAVE)["callees"] == [
        {"name": "helper", "symbols": ["pkg/core.py::helper"], "confidence": "same_file"}]
    assert q.callees(KEY, "pkg/load.py::load")["callees"][0]["confidence"] == "imports"
    assert q.callees(KEY, "web/util.ts::fmt")["callees"] == [
        {"name": "toFixed", "symbols": [], "confidence": "external"}]
    tests = q.tests_for(KEY, "pkg/core.py::helper")["tests"]
    assert [(t["id"], t["depth"]) for t in tests] == [("tests/test_core.py::test_put", 3)]
    assert [t["id"] for t in q.tests_for(KEY, "web/util.ts::fmt")["tests"]] == ["web/main.test.ts::formats"]


def test_symbol_and_file(world):
    _, q = world
    s = q.symbol(KEY, SAVE)
    assert s["owners"] == ["@core"] and s["introduced"]["subject"] == "Widgets v1"
    assert [h["change"] for h in s["history"]] == ["modified", "added"]
    assert s["history"][0]["pulls"] == [3]
    assert s["tests"][0]["id"] == "tests/test_core.py::test_put"
    f = q.file(KEY, CORE)
    assert f["owners"] == ["@core"] and [x["qualname"] for x in f["symbols"]] == ["save", "helper", "Store",
                                                                                 "Store.put"]
    assert f["importers"] == ["pkg/__init__.py", "pkg/load.py", "tests/test_core.py"]
    assert [h["subject"] for h in f["history"]] == ["Faster save, fixes #7", "Widgets v1"]
    assert q.file(KEY, "web/main.test.ts")["imports"] == [{"target": "./util", "files": ["web/util.ts"]}]
    assert q.file(KEY, "README.md")["owners"] == ["@all"]
    with pytest.raises(NotFound):
        q.file(KEY, "app.py")


def test_history_links(world, upstream):
    _, q = world
    fast = upstream.head("feature/fast-save")
    c = q.commit(KEY, fast[:10])
    # first seen on main (the merge brought it); the pull request links it by its head
    assert c["fixes"] == [7] and c["pulls"] == [3] and c["branch"] == "main"
    assert c["files"] == [{"path": CORE, "status": "M", "old_path": None}]
    assert c["released_in"] == {"tag": "v2", "published_at": "2026-11-03T09:00:00Z"}
    merge = q.commit(KEY, upstream.head("HEAD~1"))
    assert merge["merge"] is True and merge["symbols"] == [{"symbol": SAVE, "change": "modified"}]
    root = q.commit(KEY, "v1")
    assert root["released_in"]["tag"] == "v1"
    with pytest.raises(NotFound):
        q.commit(KEY, "0" * 40)

    pull = q.pull(KEY, 3)
    assert pull["fixes"] == [8] and pull["files"] == [CORE]
    assert [x["sha"] for x in pull["commits"]] == [fast, upstream.head("HEAD~1")]
    issue = q.issue(KEY, 7)
    assert issue["defect"] is True and issue["fixed_by"] == {"commits": [fast], "pulls": []}
    assert issue["symbols_changed"] == []                    # the fix's own commit is off the default branch
    with pytest.raises(NotFound):
        q.pull(KEY, 99)
    with pytest.raises(NotFound):
        q.issue(KEY, 99)

    v2 = q.release(KEY, "v2")
    assert v2["previous"] == "v1" and v2["pulls"] == [3] and v2["fixes"] == [7] and len(v2["commits"]) == 3
    assert q.release(KEY, "v1")["previous"] is None
    with pytest.raises(NotFound):
        q.release(KEY, "v9")


def test_changes_between_revisions(world):
    _, q = world
    c = q.changes(KEY, "v1", "v2")
    assert c["from"]["rev"] == 1 and c["to"]["rev"] == 3
    assert c["symbols"] == {"added": ["pkg/load.py::load"], "removed": ["app.py::main"], "modified": [SAVE]}
    assert c["files"] == {"added": ["pkg/load.py"], "removed": ["app.py"], "modified": [CORE]}
    assert [x["subject"] for x in c["commits"]] == ["Merge pull request #3", "Drop the app; add load"]
    assert c["pulls"] == [3]


def test_incremental_build_and_rewritten_default_branch(world, settings, upstream, graph):
    tracker, q = world
    upstream.commit("Rename helper", {CORE: V1[CORE].replace("helper", "assist"), "CODEOWNERS": "* @new\n"})
    upstream.publish()
    assert tracker.sync(GITHUB_SPEC).graph["revisions"] == 1
    assert q.stats(KEY)["rev"] == 4 and q.owners(KEY, 4, CORE) == ["@new"]
    assert q.find(KEY, "assist") and not q.find(KEY, "helper")
    assert q.find(KEY, "helper", at="v2")                    # still there as of v2

    # force-push main back to v1 plus one new commit: the graph rewinds to v1 and replays
    upstream.git("reset", "--quiet", "--hard", "v1")
    upstream.commit("Rewritten", {"pkg/new.py": "def fresh():\n    pass\n"})
    upstream.publish()
    assert tracker.sync(GITHUB_SPEC).graph["revisions"] == 1
    assert [r["subject"] for r in graph.revisions(KEY)] == ["Widgets v1", "Rewritten"]
    assert q.find(KEY, "fresh") and q.find(KEY, "main") and not q.find(KEY, "load")
    assert q.owners(KEY, 2, CORE) == ["@core"]

    # rewritten from scratch (no shared history): the graph starts over
    upstream.git("checkout", "--quiet", "--orphan", "fresh")
    upstream.git("rm", "-r", "--quiet", "--cached", ".")
    upstream.git("clean", "-fdxq")
    upstream.commit("Orphan", {"only.py": "def alone():\n    pass\n"})
    upstream.git("branch", "-M", "fresh", "main")
    upstream.publish()
    tracker.sync(GITHUB_SPEC)
    assert [r["subject"] for r in graph.revisions(KEY)] == ["Orphan"]
    assert q.stats(KEY)["symbols"] == {"function": 1}


def test_tip_mode_and_exclusions(settings, store, graph, upstream):
    upstream.commit("One", {"a.py": "def a():\n    pass\n", "gen/x.min.js": "function m(){}",
                            "docs/conf.py": "def setup(app):\n    pass\n", "big.py": "x = 1\n" * 50})
    upstream.commit("Two", {"b.py": "def b():\n    a()\n"})
    upstream.publish()
    settings.graph_history = "tip"
    settings.graph_exclude = ("*.min.js", "docs/*")
    settings.graph_max_file_kb = 0                          # every file is "too big" to parse but still listed
    spec = git_spec(upstream)
    settings.repos = [spec]
    tracker = Tracker(settings, store, graph=graph)
    assert tracker.sync(spec).graph == {"events": 4, "revisions": 1}
    q = GraphQuery(graph, tracker.mirror(spec))
    stats = q.stats(spec.key)
    assert stats["revisions"] == 1 and stats["files"] == {"python": 3} and stats["symbols"] == {}

    settings.graph_max_file_kb = 512
    upstream.commit("Three", {"b.py": "def b():\n    a()\n\n\ndef c():\n    b()\n"})
    upstream.publish()
    assert tracker.sync(spec).graph["revisions"] == 1
    assert [s["qualname"] for s in q.find(spec.key, "*")] == ["b", "c"]
    assert q.callers(spec.key, "b.py::b")["callers"] == [
        {"id": "b.py::c", "kind": "function", "name": "c", "qualname": "c", "path": "b.py", "line_start": 5,
         "line_end": 6, "confidence": "same_file"}]


def test_graph_with_no_default_branch_yet(settings, store, graph, tmp_path):
    import subprocess

    subprocess.run(["git", "init", "--quiet", "--bare", str(tmp_path / "empty.git")], check=True)
    from repo_tracker.repos import RepoSpec

    spec = RepoSpec("git", "empty", str(tmp_path / "empty.git"))
    tracker = Tracker(settings, store, graph=graph)
    assert tracker.sync(spec).graph == {"events": 1, "revisions": 0}
    with pytest.raises(NotFound, match="no code graph"):
        GraphQuery(graph, tracker.mirror(spec)).stats(spec.key)


def test_graph_errors_are_reported(settings, store, graph, upstream, monkeypatch):
    upstream.commit("One")
    upstream.publish()
    spec = git_spec(upstream)
    tracker = Tracker(settings, store, graph=graph)
    from repo_tracker.gitmirror import GitError, Mirror

    def broken(*args, **kwargs):
        raise GitError("git log failed")

    monkeypatch.setattr(Mirror, "changes", broken)
    assert tracker.sync(spec).errors == ["graph: git log failed"]


def test_fixed_issues():
    assert fixed_issues("Fixes #12, closes #3 and resolved: #4; mentions #5; prefix#6") == {12, 3, 4}
    assert fixed_issues(None) == set()


@pytest.mark.parametrize(("target", "importer", "lang", "expected"), [
    ("..core", "pkg/sub/x.py", "python", ["pkg/core.py"]),
    (".", "pkg/sub/x.py", "python", ["pkg/sub/__init__.py"]),
    (".missing", "pkg/x.py", "python", []),
    ("pkg.core.save", "app/main.py", "python", ["pkg/core.py"]),
    ("os.path", "pkg/x.py", "python", []),
    ("./util.js", "web/a.ts", "typescript", ["web/util.ts"]),
    ("./lib", "web/a.js", "javascript", ["web/lib/index.js"]),
    ("react", "web/a.js", "javascript", []),
    ("k.hpp", "src/k.cpp", "cpp", ["src/k.hpp"]),
    ("inc/deep.hpp", "src/k.cpp", "cpp", ["include/inc/deep.hpp"]),
    ("a.b.C", "src/D.java", "java", ["src/a/b/C.java"]),
    ("a.b.C.m", "src/D.java", "java", ["src/a/b/C.java"]),
    ("a.b.*", "src/D.java", "java", ["src/a/b/C.java"]),
    ("x.Y", "src/D.java", "java", []),
    ("N.M", "src/C.cs", "csharp", ["src/A.cs"]),
    ("x", "README", None, []),
])
def test_resolve(target, importer, lang, expected):
    files = ["pkg/core.py", "pkg/sub/__init__.py", "other/pkg/core.py", "web/util.ts", "web/lib/index.js",
             "src/k.hpp", "include/inc/deep.hpp", "src/a/b/C.java", "src/A.cs"]
    index = FileIndex({p: None for p in files})
    for p in files:
        index.by_name[p.rsplit("/", 1)[-1]].append(p)
    index.namespaces["a.b"].append("src/a/b/C.java")
    index.namespaces["N.M"].append("src/A.cs")
    assert resolve(target, importer, lang, index) == expected


# ---------------------------------------------------------------------- over HTTP and the command line
def test_graph_endpoints(world, settings, upstream):
    from fastapi.testclient import TestClient

    from repo_tracker.service import create_app

    with TestClient(create_app(settings)) as client:
        def get(url, **params):
            return client.get(url, params=params)

        assert get("/graph/stats").json()["rev"] == 3
        assert get("/graph/stats", repo=KEY, at="v1").json()["rev"] == 1
        assert [s["id"] for s in get("/graph/symbols", q="save").json()["symbols"]] == [SAVE]
        assert get("/graph/symbol", id=SAVE).json()["owners"] == ["@core"]
        assert len(get("/graph/callers", id=SAVE).json()["callers"]) == 2
        assert get("/graph/callees", id=SAVE).json()["callees"][0]["name"] == "helper"
        assert get("/graph/tests", id=SAVE).json()["tests"][0]["depth"] == 2
        assert get("/graph/file", path=CORE).json()["lang"] == "python"
        assert get("/graph/changes", **{"from": "v1", "to": "v2"}).json()["pulls"] == [3]
        assert get("/graph/changes", **{"from": "v1"}).json()["to"]["rev"] == 3
        assert get("/graph/commit", sha="v2").json()["sha"] == upstream.head()
        assert get("/graph/pull", number=3).json()["number"] == 3
        assert get("/graph/issue", number=7).json()["defect"] is True
        assert get("/graph/release", tag="v2").json()["previous"] == "v1"
        assert get("/graph/symbol", id="nope").status_code == 404
        assert get("/graph/stats", repo="git:other").status_code == 404
        assert get("/graph/symbols").status_code == 422

    settings.repos = [GITHUB_SPEC, git_spec(upstream)]
    with TestClient(create_app(settings)) as client:
        assert client.get("/graph/stats").status_code == 400
        assert client.get("/graph/stats", params={"repo": KEY}).status_code == 200
    settings.graph_enabled = False
    with TestClient(create_app(settings)) as client:
        assert client.get("/graph/stats").status_code == 404


def test_graph_command_line(world, settings, upstream, monkeypatch, capsys):
    import json

    from repo_tracker.__main__ import main

    monkeypatch.setenv("TRACKER_REPOS", "acme/widgets")
    monkeypatch.setenv("TRACKER_DATA", str(settings.data_dir))
    assert main(["graph", "build"]) == 0
    assert json.loads(capsys.readouterr().out) == {"repo": KEY, "events": 0, "revisions": 0}
    assert main(["graph", "build", "--repo", KEY]) == 0
    capsys.readouterr()
    for argv, check in [
        (["stats"], lambda a: a["rev"] == 3),
        (["find", "s*", "--kind", "function", "--limit", "5"], lambda a: [s["name"] for s in a] == ["save"]),
        (["symbol", SAVE, "--at", "v1"], lambda a: a["rev"] == 1),
        (["callers", SAVE], lambda a: len(a["callers"]) == 2),
        (["callees", SAVE], lambda a: a["callees"]),
        (["tests", SAVE], lambda a: a["tests"]),
        (["file", CORE], lambda a: a["path"] == CORE),
        (["changes", "v1", "v2"], lambda a: a["pulls"] == [3]),
        (["commit", "v1"], lambda a: a["subject"] == "Widgets v1"),
        (["pull", "3"], lambda a: a["number"] == 3),
        (["issue", "7"], lambda a: a["number"] == 7),
        (["release", "v1", "--repo", KEY], lambda a: a["tag"] == "v1"),
    ]:
        assert main(["graph", *argv]) == 0, argv
        assert check(json.loads(capsys.readouterr().out)), argv
    assert main(["graph", "symbol", "nope"]) == 2
    assert "no symbol" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="not tracked"):
        main(["graph", "stats", "--repo", "git:other"])
    monkeypatch.setenv("TRACKER_REPOS", "acme/widgets,acme/gadgets")
    with pytest.raises(SystemExit, match="say which repository"):
        main(["graph", "stats"])
    # sync builds the graph too (a plain git remote: no API call)
    monkeypatch.setenv("TRACKER_REPOS", f"git:{upstream.bare}")
    assert main(["sync"]) == 0
    assert json.loads(capsys.readouterr().out)["graph"]["revisions"] == 3


def test_caller_confidence(settings, store, graph, upstream):
    upstream.commit("Mixed", {
        "src/A.cs": "namespace N { class A { void Run() { Helper(); } } }",
        "src/B.cs": "namespace N { class B { void Helper() { Helper(); } } }",
        "lib/x.py": "def dup():\n    pass\n", "lib/y.py": "def dup():\n    pass\n",
        "lib/z.py": "def use():\n    dup()\n",
        "lib/u.py": "def only():\n    pass\n", "lib/w.py": "def use2():\n    only()\n    missing()\n",
    })
    upstream.publish()
    spec = git_spec(upstream)
    tracker = Tracker(settings, store, graph=graph)
    tracker.sync(spec)
    q = GraphQuery(graph, tracker.mirror(spec))
    helper = q.callers(spec.key, "src/B.cs::B.Helper")
    assert [(c["id"], c["confidence"]) for c in helper["callers"]] == [("src/A.cs::A.Run", "same_namespace")]
    assert q.callers(spec.key, "lib/x.py::dup") == {"symbol": "lib/x.py::dup", "rev": 1, "callers": [],
                                                    "ambiguous": 1}
    assert q.callers(spec.key, "lib/u.py::only")["callers"][0]["confidence"] == "unique_name"
    callees = {c["name"]: c for c in q.callees(spec.key, "lib/w.py::use2")["callees"]}
    assert callees["only"]["confidence"] == "unique_name" and callees["missing"]["confidence"] == "external"
    assert q.callees(spec.key, "lib/z.py::use")["callees"][0]["confidence"] == "ambiguous"
