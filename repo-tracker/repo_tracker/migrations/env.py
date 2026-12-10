"""Alembic environment. The engine comes from repo_tracker.db.migrate (config.attributes["engine"]) or, for the
plain `alembic` command, from sqlalchemy.url / TRACKER_DATABASE_URL (see alembic.ini)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context

from repo_tracker.db.schema import metadata

config = context.config


def _engine() -> sa.Engine:
    engine = config.attributes.get("engine")
    if engine is not None:
        return engine
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        from repo_tracker.config import Settings
        url = Settings().database
    from repo_tracker.db.database import make_engine
    return make_engine(url)


def run_offline() -> None:
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=metadata,
                      literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    with _engine().connect() as conn:
        # batch mode lets ALTER TABLE work on SQLite (it copies the table); other databases alter in place
        context.configure(connection=conn, target_metadata=metadata, render_as_batch=True,
                          user_module_prefix="repo_tracker.db.schema.")
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
