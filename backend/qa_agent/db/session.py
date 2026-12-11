"""Engine and session setup, plus database-level guarantees."""

from collections.abc import Callable
from contextlib import AbstractContextManager

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from qa_agent.db.tables import Base

SessionFactory = Callable[[], AbstractContextManager[Session]]

# The doc says evidence and agent events are never updated, only inserted.
# Enforcing it in the database means no bug in application code can break it.
_APPEND_ONLY = ("evidence", "agent_events")


def make_engine(url: str) -> sa.Engine:
    kwargs: dict = {}
    if url.startswith("sqlite"):
        # Several worker threads write to the same file.
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    engine = sa.create_engine(url, **kwargs)

    if url.startswith("sqlite"):

        @sa.event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")  # SQLite ignores foreign keys by default
            cur.execute("PRAGMA journal_mode=WAL")  # readers do not block the writer
            cur.close()

    return engine


def install_triggers(engine: sa.Engine) -> None:
    if engine.dialect.name != "sqlite":
        return  # PostgreSQL gets the equivalent through migrations / role permissions
    with engine.begin() as conn:
        for table in _APPEND_ONLY:
            conn.execute(
                sa.text(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, '{table} rows are append-only'); END"
                )
            )


def add_missing_columns(engine: sa.Engine) -> None:
    """create_all never alters an existing table, so add columns introduced later.
    A stop-gap until Alembic migrations replace it."""
    inspector = sa.inspect(engine)
    if "targets" in inspector.get_table_names():
        have = {c["name"] for c in inspector.get_columns("targets")}
        if "repo_url" not in have:
            with engine.begin() as conn:
                conn.execute(sa.text("ALTER TABLE targets ADD COLUMN repo_url TEXT"))


def init_db(engine: sa.Engine) -> None:
    Base.metadata.create_all(engine)  # Alembic replaces this before production
    add_missing_columns(engine)
    install_triggers(engine)


def make_session_factory(engine: sa.Engine) -> sessionmaker[Session]:
    # expire_on_commit=False: rows stay readable after the short transaction ends.
    return sessionmaker(engine, expire_on_commit=False)
