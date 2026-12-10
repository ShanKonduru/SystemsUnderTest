"""The tracker's one connection to its database, on any SQLAlchemy URL (TRACKER_DATABASE_URL).

PostgreSQL (with pgvector) is what Docker runs; SQLite is the default for a local run and for the tests. The SQL
the tracker writes is portable: `?` placeholders (bound as named parameters), no dialect functions, and upserts go
through `upsert`/`insert_ignore`, which use each dialect's own ON CONFLICT form.

Reads outside a transaction use a short-lived pooled connection, so the service answers while a sync holds its
transaction open in another thread. `transaction()` pins one connection to the calling thread; every statement
that thread runs inside it (in the store, the graph and the vector index alike) joins that transaction, and a
nested `transaction()` joins the outer one.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

_MARK = re.compile(r"\?")


class Rec(dict[str, Any]):
    """A result row: by column name like a dict, or by position like a tuple."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def bind(sql: str, args: Iterable[Any]) -> tuple[sa.TextClause, dict[str, Any]]:
    """`?` placeholders, in order, as named parameters (:p0, :p1...)."""
    values = list(args)
    marks = len(_MARK.findall(sql))
    if marks != len(values):
        raise ValueError(f"{len(values)} arguments for the {marks} placeholders of: {sql}")
    count = iter(range(marks))
    named = _MARK.sub(lambda _: f":p{next(count)}", sql)
    return sa.text(named), {f"p{i}": v for i, v in enumerate(values)}


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        path = sa.make_url(url).database
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        engine = sa.create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @sa.event.listens_for(engine, "connect")
        def _pragmas(dbapi: Any, _record: Any) -> None:
            cur = dbapi.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()

        return engine
    return sa.create_engine(url, pool_pre_ping=True)


class Database:
    def __init__(self, url: str, engine: Engine | None = None) -> None:
        self.url = url
        self.engine = engine or make_engine(url)
        self.dialect = self.engine.dialect.name
        self._local = threading.local()

    def close(self) -> None:
        self.engine.dispose()

    # ------------------------------------------------------------------ transactions
    def _pinned(self) -> Connection | None:
        return getattr(self._local, "conn", None)

    @contextmanager
    def transaction(self) -> Iterator[Connection]:
        conn = self._pinned()
        if conn is not None:               # nested: join the outer transaction
            yield conn
            return
        with self.engine.connect() as conn:
            self._local.conn = conn
            try:
                with conn.begin():
                    yield conn
            finally:
                self._local.conn = None

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        conn = self._pinned()
        if conn is not None:
            yield conn
        else:
            with self.engine.begin() as conn:
                yield conn

    # ------------------------------------------------------------------ statements
    def all(self, sql: str, args: Iterable[Any] = ()) -> list[Rec]:
        clause, params = bind(sql, args)
        with self._connection() as conn:
            return [Rec(r._mapping) for r in conn.execute(clause, params)]

    def run(self, sql: str, args: Iterable[Any] = ()) -> int:
        clause, params = bind(sql, args)
        with self._connection() as conn:
            return conn.execute(clause, params).rowcount

    def many(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        rows = [list(r) for r in rows]
        if not rows:
            return
        clause, _ = bind(sql, rows[0])
        params = [{f"p{i}": v for i, v in enumerate(r)} for r in rows]
        with self._connection() as conn:
            conn.execute(clause, params)

    def execute(self, statement: sa.Executable, params: Any = None) -> sa.CursorResult[Any]:
        with self._connection() as conn:
            return conn.execute(statement, params) if params is not None else conn.execute(statement)

    # ------------------------------------------------------------------ upserts
    def _insert(self, table: sa.Table) -> Any:
        if self.dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
            return insert(table)
        if self.dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
            return insert(table)
        return None

    def upsert(self, table: sa.Table, rows: Sequence[dict[str, Any]]) -> None:
        """Insert rows, replacing any row with the same primary key."""
        if not rows:
            return
        keys = [c.name for c in table.primary_key.columns]
        stmt = self._insert(table)
        with self._connection() as conn:
            if stmt is None:   # any other database: replace by delete + insert
                for row in rows:
                    conn.execute(sa.delete(table).where(*(table.c[k] == row[k] for k in keys)))
                conn.execute(sa.insert(table), list(rows))
                return
            update = {c: stmt.excluded[c] for c in rows[0] if c not in keys}
            stmt = stmt.on_conflict_do_update(index_elements=keys, set_=update) if update else \
                stmt.on_conflict_do_nothing(index_elements=keys)
            conn.execute(stmt, list(rows))

    def insert_ignore(self, table: sa.Table, rows: Sequence[dict[str, Any]]) -> int:
        """Insert the rows whose primary key is not there yet; returns how many were new."""
        if not rows:
            return 0
        keys = [c.name for c in table.primary_key.columns]
        stmt = self._insert(table)
        with self._connection() as conn:
            if stmt is None:
                added = 0
                for row in rows:
                    there = conn.execute(sa.select(sa.literal(1)).select_from(table).where(
                        *(table.c[k] == row[k] for k in keys))).first()
                    if there is None:
                        conn.execute(sa.insert(table), [row])
                        added += 1
                return added
            # counted with RETURNING: drivers disagree on the rowcount of ON CONFLICT DO NOTHING (psycopg says -1)
            stmt = stmt.on_conflict_do_nothing(index_elements=keys).returning(table.c[keys[0]])
            return sum(len(conn.execute(stmt, row).all()) for row in rows)
