import fakeredis.aioredis
import pytest

from harbor_agents import MemoryEpisodeStore, RedisEpisodeStore, SqliteEpisodeStore, episode_store


@pytest.fixture(params=["memory", "sqlite", "redis"])
def store(request, tmp_path):
    if request.param == "memory":
        return MemoryEpisodeStore(max_items=3)
    if request.param == "sqlite":
        return SqliteEpisodeStore(tmp_path / "ep.db", "claims", max_items=3)
    return RedisEpisodeStore("redis://unused", "claims", max_items=3, client=fakeredis.aioredis.FakeRedis())


async def test_put_get_count_clear_and_bound(store):
    assert await store.get("a") is None and await store.count() == 0
    for i in range(5):
        await store.put(f"e{i}", {"episode_id": f"e{i}", "n": i})
    assert await store.count() == 3
    assert await store.get("e0") is None and await store.get("e1") is None
    assert await store.get("e4") == {"episode_id": "e4", "n": 4}
    await store.put("e4", {"episode_id": "e4", "n": 40})          # overwrite keeps one entry
    assert await store.count() == 3 and (await store.get("e4"))["n"] == 40
    await store.clear()
    assert await store.count() == 0


async def test_sqlite_namespaces_and_replicas_share(tmp_path):
    path = tmp_path / "shared" / "ep.db"
    a, b = SqliteEpisodeStore(path, "claims"), SqliteEpisodeStore(path, "claims")
    other = SqliteEpisodeStore(path, "expense")
    await a.put("x", {"v": 1})
    assert await b.get("x") == {"v": 1}           # a second replica sees it
    assert await other.get("x") is None
    await b.clear()
    assert await a.count() == 0


def test_factory(tmp_path, monkeypatch):
    assert isinstance(episode_store("", "n"), MemoryEpisodeStore)
    assert isinstance(episode_store(None, "n", 7), MemoryEpisodeStore)
    assert episode_store("  ", "n", 7).max_items == 7
    s = episode_store(f"sqlite:///{tmp_path / 'e.db'}", "n")
    assert isinstance(s, SqliteEpisodeStore) and s.namespace == "n"
    r = episode_store("redis://localhost:6390/0", "n")
    assert isinstance(r, RedisEpisodeStore) and r.data_key == "harbor:episodes:n"
    with pytest.raises(ValueError, match="unsupported episode store"):
        episode_store("postgres://x", "n")
