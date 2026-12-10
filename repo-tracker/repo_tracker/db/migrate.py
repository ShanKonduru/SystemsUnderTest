"""Alembic, driven from code: the service and the CLI upgrade the database to the newest revision when they start
(TRACKER_DB_AUTO_MIGRATE=1, the default), and `python -m repo_tracker db ...` runs any other Alembic command.

The migrations live in repo_tracker/migrations; repo-tracker/alembic.ini points the plain `alembic` command there
too, with the URL taken from TRACKER_DATABASE_URL (or the .env), so both ways act on the same database.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from repo_tracker.config import Settings
from repo_tracker.db.database import Database

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


def alembic_config(db: Database) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", db.url.replace("%", "%%"))
    cfg.attributes["engine"] = db.engine
    return cfg


def upgrade(db: Database, revision: str = "head") -> None:
    command.upgrade(alembic_config(db), revision)


def downgrade(db: Database, revision: str) -> None:
    command.downgrade(alembic_config(db), revision)


def current(db: Database) -> str | None:
    with db.engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def head() -> str | None:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    return ScriptDirectory.from_config(cfg).get_current_head()


def open_database(settings: Settings) -> Database:
    """The configured database, upgraded to the newest migration unless TRACKER_DB_AUTO_MIGRATE=0."""
    db = Database(settings.database)
    if settings.db_auto_migrate:
        upgrade(db)
    return db
