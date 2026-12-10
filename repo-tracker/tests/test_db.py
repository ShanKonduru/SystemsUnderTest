from __future__ import annotations

import json

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy.dialects import postgresql

from repo_tracker.__main__ import main
from repo_tracker.db import Database, Rec, current, open_database, upgrade
from repo_tracker.db import schema as t
from repo_tracker.db.database import bind
from repo_tracker.db.migrate import downgrade, head
from repo_tracker.store import Event, Store


def test_bind_numbers_the_placeholders():
    clause, params = bind("SELECT ? WHERE a = ? AND b IN (?, ?)", [1, "x", 2, 3])
    assert str(clause) == "SELECT :p0 WHERE a = :p1 AND b IN (:p2, :p3)"
    assert params == {"p0": 1, "p1": "x", "p2": 2, "p3": 3}
    with pytest.raises(ValueError, match="2 arguments"):
        bind("SELECT ?", [1, 2])
    with pytest.raises(ValueError, match="0 arguments"):
        bind("SELECT ?", [])


def test_rows_read_by_name_or_position():
    row = Rec({"a": 1, "b": 2})
    assert row["b"] == 2 and row[0] == 1 and row[1] == 2 and dict(row) == {"a": 1, "b": 2}


def test_migrations_match_the_schema(db):
    """schema.py and the migrations never drift: autogenerate finds nothing to add."""
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), t.metadata)
    assert diffs == []
    assert current(db) == head() == "0002"


def test_downgrade_to_empty_and_up_again(db, store):
    store.append([Event("r", "k", "s")])
    downgrade(db, "base")
    assert current(db) is None
    assert "events" not in sa.inspect(db.engine).get_table_names()
    upgrade(db)
    assert Store(db).count() == 0 and current(db) == "0002"


def test_open_database_migrates_unless_told_not_to(settings):
    settings.db_auto_migrate = False
    db = open_database(settings)
    assert current(db) is None
    db.close()
    settings.db_auto_migrate = True
    db = open_database(settings)
    assert current(db) == "0002"
    db.close()


def test_transactions_nest_and_roll_back_together(db):
    store = Store(db)
    with pytest.raises(RuntimeError), db.transaction():
        store.append([Event("r", "k", "one")])
        with db.transaction():                    # joins the outer one
            store.append([Event("r", "k", "two")])
        raise RuntimeError("crash")
    assert store.count() == 0
    with db.transaction():
        store.append([Event("r", "k", "one")])
        assert store.count() == 1                 # reads inside see the transaction's writes
    assert store.count() == 1


@pytest.mark.parametrize("dialect", ["native", "generic"])
def test_upserts(db, dialect):
    if dialect == "generic":
        db.dialect = "other"                      # a database without ON CONFLICT: delete + insert, check first
    db.upsert(t.cursors, [])
    db.upsert(t.cursors, [{"repo": "r", "name": "a", "value": "1"}, {"repo": "r", "name": "b", "value": "2"}])
    db.upsert(t.cursors, [{"repo": "r", "name": "a", "value": "3"}])
    assert {r["name"]: r["value"] for r in db.all("SELECT name, value FROM cursors")} == {"a": "3", "b": "2"}
    db.upsert(t.pull_commits, [{"repo": "r", "number": 1, "sha": "s", "role": "head"}])   # key columns only
    assert db.insert_ignore(t.fixes, []) == 0
    rows = [{"repo": "r", "issue": 1, "kind": "commit", "source": "x"},
            {"repo": "r", "issue": 2, "kind": "commit", "source": "x"}]
    assert db.insert_ignore(t.fixes, rows) == 2
    assert db.insert_ignore(t.fixes, rows[:1]) == 0
    assert db.insert_ignore(t.fixes, [*rows, {"repo": "r", "issue": 3, "kind": "pull", "source": "4"}]) == 1
    db.many("INSERT INTO refs (repo, ref, sha) VALUES (?, ?, ?)", [])
    assert db.execute(sa.select(sa.func.count()).select_from(t.fixes)).scalar() == 3
    assert db.execute(sa.text("SELECT COUNT(*) FROM fixes WHERE issue = :i"), {"i": 1}).scalar() == 1


def test_embedding_column_is_pgvector_on_postgresql_and_text_elsewhere():
    ddl = str(sa.schema.CreateTable(t.embeddings).compile(dialect=postgresql.dialect()))
    assert "embedding vector NOT NULL" in ddl
    assert "embedding TEXT NOT NULL" in str(sa.schema.CreateTable(t.embeddings).compile(dialect=sa.create_engine(
        "sqlite://").dialect))


def test_settings_pick_the_database(settings, tmp_path):
    settings.database_url = ""
    assert settings.database == f"sqlite:///{(settings.data_dir / 'tracker.db').as_posix()}"
    settings.database_url = "postgresql+psycopg://u:p@db:5432/tracker"
    assert settings.database == "postgresql+psycopg://u:p@db:5432/tracker"


def test_database_on_a_sqlite_file_creates_its_folder(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'deep' / 'x.db').as_posix()}")
    upgrade(db)
    assert (tmp_path / "deep" / "x.db").exists()
    db.close()


def test_db_command_line(settings, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("TRACKER_DATA", str(settings.data_dir))
    assert main(["db", "current"]) == 0
    assert json.loads(capsys.readouterr().out)["revision"] is None
    assert main(["db", "upgrade"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["revision"] == "0002" and "p@" not in out["database"]
    assert main(["db", "history"]) == 0
    assert "0002" in capsys.readouterr().out
    assert main(["db", "downgrade", "base"]) == 0
    assert json.loads(capsys.readouterr().out)["revision"] is None
    assert main(["db", "upgrade", "0001"]) == 0 and main(["db", "upgrade"]) == 0
    capsys.readouterr()
    # a new migration is written into the migrations folder: point it at a copy
    import shutil

    from repo_tracker.db import migrate

    copy = tmp_path / "migrations"
    shutil.copytree(migrate.MIGRATIONS, copy, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(migrate, "MIGRATIONS", copy)
    assert main(["db", "revision", "-m", "nothing yet", "--autogenerate"]) == 0
    written = [p for p in (copy / "versions").glob("*.py") if "nothing_yet" in p.name]
    assert len(written) == 1 and "down_revision: str | None = '0002'" in written[0].read_text()
