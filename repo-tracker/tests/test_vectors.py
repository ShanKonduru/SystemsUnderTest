from __future__ import annotations

import json
import math

import httpx
import pytest
from conftest import GITHUB_SPEC
from fastapi.testclient import TestClient
from test_graph import CORE, KEY, SAVE, V1, graph, world  # noqa: F401  (fixtures)

from repo_tracker.components import open_components
from repo_tracker.sync import Tracker
from repo_tracker.vectors import EmbedError, HashEmbedder, HttpEmbedder, VectorIndex, make_embedder
from repo_tracker.vectors.embedders import OPENAI_URL, words


# ---------------------------------------------------------------------- embedders
def test_hash_embedder_is_deterministic_and_normalized():
    e = HashEmbedder(32)
    a, b, empty = e.embed(["savePolicy in pkg/core.py", "savePolicy in pkg/core.py", ""])
    assert e.name == "hash-32" and len(a) == 32 and a == b
    assert math.isclose(sum(v * v for v in a), 1.0) and empty == [0.0] * 32
    assert words("savePolicy_v2 HTTPServer/x") == ["save", "policy", "v", "2", "http", "server", "x"]
    e.close()


def _fake(captured: list[httpx.Request], dims: int = 3, status: int = 200, count: int | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        texts = json.loads(request.content)["input"]
        n = len(texts) if count is None else count
        data = [{"index": i, "embedding": [float(i + 1)] * dims} for i in reversed(range(n))]
        return httpx.Response(status, json={"data": data} if status == 200 else {"error": "nope"})
    return httpx.MockTransport(handler)


def test_openai_compatible_embedder(settings):
    seen: list[httpx.Request] = []
    settings.embed_provider, settings.embed_model, settings.embed_api_key = "openai", "text-embedding-3-small", "k1"
    settings.embed_dim = 0
    e = make_embedder(settings, _fake(seen))
    assert e.name == "openai:text-embedding-3-small" and e.dim == 0
    assert e.embed(["a", "b"]) == [[1.0] * 3, [2.0] * 3]          # ordered by index
    assert e.dim == 3
    req = seen[0]
    assert str(req.url) == OPENAI_URL and req.headers["authorization"] == "Bearer k1"
    assert json.loads(req.content) == {"input": ["a", "b"], "model": "text-embedding-3-small"}
    e.close()


def test_azure_embedder_and_fixed_dimensions(settings):
    seen: list[httpx.Request] = []
    url = "https://r.openai.azure.com/openai/deployments/emb/embeddings?api-version=2024-10-21"
    settings.embed_provider, settings.embed_url, settings.embed_api_key = "azure", url, "k2"
    settings.embed_model, settings.embed_dim = "", 3
    e = make_embedder(settings, _fake(seen))
    assert e.name == "azure:deployment@3"
    e.embed(["x"])
    assert str(seen[0].url) == url and seen[0].headers["api-key"] == "k2" and "authorization" not in seen[0].headers
    assert json.loads(seen[0].content) == {"input": ["x"], "dimensions": 3}


def test_embedder_errors(settings):
    with pytest.raises(ValueError, match="needs TRACKER_EMBED_URL"):
        HttpEmbedder("azure", "", "", "k")
    with pytest.raises(ValueError, match="needs TRACKER_EMBED_MODEL"):
        HttpEmbedder("openai", "", "", "k")
    settings.embed_provider = "magic"
    with pytest.raises(ValueError, match="use hash, openai or azure"):
        make_embedder(settings)
    with pytest.raises(EmbedError, match="HTTP 500"):
        HttpEmbedder("openai", "", "m", "", transport=_fake([], status=500)).embed(["a"])
    with pytest.raises(EmbedError, match="asked for 2 embeddings, got 1"):
        HttpEmbedder("openai", "", "m", "", transport=_fake([], count=1)).embed(["a", "b"])

    def down(request):
        raise httpx.ConnectError("refused", request=request)
    with pytest.raises(EmbedError, match="refused"):
        HttpEmbedder("openai", "http://x/v1/embeddings", "m", "", transport=httpx.MockTransport(down)).embed(["a"])


# ---------------------------------------------------------------------- the index
@pytest.fixture
def index(db, world):  # noqa: F811
    tracker, _ = world
    vi = VectorIndex(db, HashEmbedder(64), batch=4)
    return vi, tracker


def test_refresh_embeds_only_what_changed(index, upstream, github, settings, store, graph, transport):  # noqa: F811
    vi, tracker = index
    first = vi.refresh(KEY, tracker.mirror(GITHUB_SPEC))
    kinds = {r["kind"]: r["n"] for r in vi.stats()}
    # symbols at the tip (app.py was dropped), 4 commits, 1 pull request, 1 issue, 2 releases
    assert kinds == {"symbol": 8, "commit": 4, "pull": 1, "issue": 1, "release": 2}
    assert first == {"documents": 16, "embedded": 16, "deleted": 0}
    assert vi.refresh(KEY, tracker.mirror(GITHUB_SPEC)) == {"documents": 16, "embedded": 0, "deleted": 0}

    # a change at the tip: load() goes away, one symbol changes; the sync refreshes the index itself
    upstream.commit("Drop load, rename the helper", {"pkg/load.py": "x = 1\n",
                                                     CORE: V1[CORE].replace("return x\n", "return x + 1\n")})
    upstream.publish()
    tracker = Tracker(settings, store, transport, graph, vi)
    report = tracker.sync(GITHUB_SPEC)
    assert report.errors == []
    assert report.vectors == {"documents": 16, "embedded": 3, "deleted": 1}   # helper + new commit + load gone
    assert report.as_dict()["vectors"] == report.vectors


def test_search(index):
    vi, tracker = index
    vi.refresh(KEY, tracker.mirror(GITHUB_SPEC))
    hits = vi.search("def load save", kinds=["symbol"], limit=3)
    assert hits[0]["key"] == "pkg/load.py::load" and hits[0]["ref"] == "pkg/load.py:4"
    assert all(h["kind"] == "symbol" for h in hits) and hits[0]["score"] >= hits[1]["score"]
    assert vi.search("faster save", kinds=["pull", "commit"], repo=KEY, limit=1)[0]["title"].startswith("Faster")
    assert vi.search("bug", kinds=["issue"])[0]["key"] == "7"
    assert vi.search("save", repo="git:other") == []
    assert vi.clear(KEY, "some-other-model") == 0
    assert vi.clear(model=vi.model) == 16 and vi.stats() == []
    vi.refresh(KEY, tracker.mirror(GITHUB_SPEC))
    assert vi.clear() == 16


def test_vector_errors_are_reported_by_the_sync(index, settings, store, graph, transport):  # noqa: F811
    vi, _ = index

    class Broken(HashEmbedder):
        def embed(self, texts):
            raise EmbedError("the model is down")
    vi.embedder = Broken(64)
    report = Tracker(settings, store, transport, graph, vi).sync(GITHUB_SPEC)
    assert report.errors == ["vectors: the model is down"] and report.vectors is None


def test_components_follow_the_settings(settings):
    parts = open_components(settings)
    assert parts.graph is not None and parts.vectors is not None and parts.vectors.model == "hash-64"
    parts.close()
    settings.graph_enabled = False
    parts = open_components(settings)
    assert parts.graph is None and parts.vectors is None
    parts.close()
    settings.embed_provider = "magic"
    with pytest.raises(ValueError):
        open_components(settings, graph=True)


# ---------------------------------------------------------------------- service and command line
def test_search_endpoints(world, settings):  # noqa: F811
    from repo_tracker.service import create_app

    with TestClient(create_app(settings)) as client:
        client.post("/sync", headers={"Authorization": "Bearer tracktok"})
        stats = client.get("/vectors").json()
        assert stats["model"] == "hash-64" and sum(c["n"] for c in stats["counts"]) == 16
        hits = client.get("/search", params={"q": "def load", "kind": "symbol", "limit": 2}).json()
        assert hits["model"] == "hash-64" and hits["hits"][0]["key"] == "pkg/load.py::load"
        assert len(client.get("/search", params={"q": "save", "repo": KEY}).json()["hits"]) == 10
        assert client.get("/search", params={"q": "x", "kind": "symbol,nope"}).status_code == 400
        assert client.get("/search", params={"q": "x", "repo": "git:other"}).status_code == 404
        assert client.get("/search", params={"q": ""}).status_code == 422
    settings.embed_enabled = False
    with TestClient(create_app(settings)) as client:
        assert client.get("/search", params={"q": "x"}).status_code == 404
        assert client.get("/vectors").status_code == 404
        assert client.get("/healthz").json()["vectors"] is None


def test_search_endpoint_reports_a_failing_model(world, settings, monkeypatch):  # noqa: F811
    from repo_tracker.service import create_app

    def broken(self, texts):
        raise EmbedError("the model is down")
    with TestClient(create_app(settings)) as client:
        monkeypatch.setattr(HashEmbedder, "embed", broken)
        response = client.get("/search", params={"q": "x"})
    assert response.status_code == 502 and "down" in response.json()["detail"]


def test_search_and_vectors_command_line(world, settings, monkeypatch, capsys):  # noqa: F811
    from repo_tracker.__main__ import main

    monkeypatch.setenv("TRACKER_REPOS", "acme/widgets")
    monkeypatch.setenv("TRACKER_DATA", str(settings.data_dir))
    monkeypatch.setenv("TRACKER_EMBED_DIM", "64")
    assert main(["vectors", "refresh"]) == 0
    assert json.loads(capsys.readouterr().out) == {"repo": KEY, "documents": 16, "embedded": 16, "deleted": 0}
    assert main(["search", "def load", "--kind", "symbol", "--limit", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["key"] == "pkg/load.py::load"
    assert main(["vectors", "stats"]) == 0
    assert json.loads(capsys.readouterr().out)["model"] == "hash-64"
    assert main(["vectors", "clear", "--repo", KEY]) == 0
    assert json.loads(capsys.readouterr().out) == {"deleted": 16}
    # graph reset empties the graph; a build replays the log
    assert main(["graph", "reset"]) == 0
    assert json.loads(capsys.readouterr().out) == {"repo": KEY, "reset": True}
    assert main(["graph", "build"]) == 0
    assert json.loads(capsys.readouterr().out)["revisions"] == 3
    assert main(["graph", "symbol", SAVE]) == 0
    assert json.loads(capsys.readouterr().out)["path"] == CORE
