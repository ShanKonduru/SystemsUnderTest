"""Episode stores: where an agent service keeps the episodes it returns, so GET /episodes/{id} works on any replica.

episode_store(url, namespace) picks one from a setting such as CLAIMS_EPISODE_STORE:
    ""                     in process memory (the default; what the services always did)
    sqlite:///path/to.db   a SQLite file: replicas on one host sharing a volume
    redis://host:6379/0    Redis: replicas anywhere (pip install harbor-agents[redis])
Every store keeps at most max_items episodes per namespace, dropping the oldest first.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections import OrderedDict
from pathlib import Path
from typing import Any, Protocol

DEFAULT_MAX = 500


class EpisodeStore(Protocol):
    async def put(self, episode_id: str, data: dict[str, Any]) -> None: ...
    async def get(self, episode_id: str) -> dict[str, Any] | None: ...
    async def count(self) -> int: ...
    async def clear(self) -> None: ...


class MemoryEpisodeStore:
    def __init__(self, max_items: int = DEFAULT_MAX) -> None:
        self.max_items = max_items
        self._data: OrderedDict[str, dict[str, Any]] = OrderedDict()

    async def put(self, episode_id: str, data: dict[str, Any]) -> None:
        self._data[episode_id] = data
        self._data.move_to_end(episode_id)
        while len(self._data) > self.max_items:
            self._data.popitem(last=False)

    async def get(self, episode_id: str) -> dict[str, Any] | None:
        return self._data.get(episode_id)

    async def count(self) -> int:
        return len(self._data)

    async def clear(self) -> None:
        self._data.clear()


class SqliteEpisodeStore:
    def __init__(self, path: str | Path, namespace: str, max_items: int = DEFAULT_MAX) -> None:
        self.path = Path(path)
        self.namespace = namespace
        self.max_items = max_items
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS episodes (ns TEXT NOT NULL, id TEXT NOT NULL, "
                       "seq REAL NOT NULL, data TEXT NOT NULL, PRIMARY KEY (ns, id))")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def _put(self, episode_id: str, data: dict[str, Any]) -> None:
        with self._connect() as db:
            # seq is a per-namespace counter (not a clock), so eviction order is exact
            db.execute("INSERT OR REPLACE INTO episodes VALUES (?, ?, "
                       "(SELECT COALESCE(MAX(seq), 0) + 1 FROM episodes WHERE ns = ?), ?)",
                       (self.namespace, episode_id, self.namespace, json.dumps(data)))
            db.execute("DELETE FROM episodes WHERE ns = ? AND id NOT IN (SELECT id FROM episodes WHERE ns = ? "
                       "ORDER BY seq DESC LIMIT ?)", (self.namespace, self.namespace, self.max_items))

    def _get(self, episode_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT data FROM episodes WHERE ns = ? AND id = ?",
                             (self.namespace, episode_id)).fetchone()
        return None if row is None else dict(json.loads(row[0]))

    def _count(self) -> int:
        with self._connect() as db:
            return int(db.execute("SELECT COUNT(*) FROM episodes WHERE ns = ?", (self.namespace,)).fetchone()[0])

    def _clear(self) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM episodes WHERE ns = ?", (self.namespace,))

    async def put(self, episode_id: str, data: dict[str, Any]) -> None:
        await asyncio.to_thread(self._put, episode_id, data)

    async def get(self, episode_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._get, episode_id)

    async def count(self) -> int:
        return await asyncio.to_thread(self._count)

    async def clear(self) -> None:
        await asyncio.to_thread(self._clear)


class RedisEpisodeStore:
    """Episodes as hash entries plus an ordered index, under 'harbor:episodes:<namespace>'."""

    def __init__(self, url: str, namespace: str, max_items: int = DEFAULT_MAX, client: Any = None) -> None:
        if client is None:
            import redis.asyncio as aioredis  # optional extra

            client = aioredis.from_url(url)
        self.redis = client
        self.max_items = max_items
        self.data_key = f"harbor:episodes:{namespace}"
        self.order_key = f"harbor:episodes:{namespace}:order"
        self.seq_key = f"harbor:episodes:{namespace}:seq"

    async def put(self, episode_id: str, data: dict[str, Any]) -> None:
        await self.redis.hset(self.data_key, episode_id, json.dumps(data))
        await self.redis.zadd(self.order_key, {episode_id: await self.redis.incr(self.seq_key)})
        extra = await self.redis.zcard(self.order_key) - self.max_items
        if extra > 0:
            old = await self.redis.zrange(self.order_key, 0, extra - 1)
            await self.redis.zrem(self.order_key, *old)
            await self.redis.hdel(self.data_key, *old)

    async def get(self, episode_id: str) -> dict[str, Any] | None:
        raw = await self.redis.hget(self.data_key, episode_id)
        return None if raw is None else dict(json.loads(raw))

    async def count(self) -> int:
        return int(await self.redis.zcard(self.order_key))

    async def clear(self) -> None:
        await self.redis.delete(self.data_key, self.order_key, self.seq_key)


def episode_store(url: str | None, namespace: str, max_items: int = DEFAULT_MAX) -> EpisodeStore:
    url = (url or "").strip()
    if not url:
        return MemoryEpisodeStore(max_items)
    if url.startswith("sqlite:///"):
        return SqliteEpisodeStore(url[len("sqlite:///"):], namespace, max_items)
    if url.startswith(("redis://", "rediss://", "unix://")):
        return RedisEpisodeStore(url, namespace, max_items)
    raise ValueError(f"unsupported episode store {url!r}: use '', sqlite:///path or redis://host:port/db")
