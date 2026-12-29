"""Database engine and session management.

SQLite for the POC, created automatically on first startup — no migration
tooling (Alembic) in Phase 1. The engine and ``sessionmaker`` are built from
``DATABASE_URL`` so a later swap to PostgreSQL requires only an env change, not
a code change. ``get_session`` is a FastAPI-friendly dependency.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import get_logger
from app.database.models import Base

logger = get_logger(__name__)

_engine: Engine | None = None
_SessionFactory: sessionmaker[Session] | None = None


def _build_engine(database_url: str) -> Engine:
    """Create an engine, applying SQLite-specific connect args when needed."""
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        # Allow use across FastAPI's threadpool; SQLite-only argument.
        connect_args["check_same_thread"] = False
    return create_engine(database_url, connect_args=connect_args, future=True)


def get_engine() -> Engine:
    """Return the process-wide engine, building it on first use."""
    global _engine
    if _engine is None:
        _engine = _build_engine(get_settings().database_url)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the process-wide session factory, building it on first use."""
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(
            bind=get_engine(), autoflush=False, expire_on_commit=False, future=True
        )
    return _SessionFactory


# Additive columns introduced after a table may already exist on disk. Phase 1
# deliberately ships no migration tool (Alembic); SQLite's ``create_all`` never
# alters an existing table, so these purely-additive, nullable-with-default
# columns are back-filled here. Keyed by table → {column: DDL type + default}.
# Every entry is idempotent (guarded by an existence check) and additive only —
# no column is ever dropped or retyped (see DECISIONS D28).
_ADDITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "tender_document": {"source_content_hash": "VARCHAR(64) NOT NULL DEFAULT ''"},
    "qualification": {
        "source_content_hash": "VARCHAR(64) NOT NULL DEFAULT ''",
        "value_source": "VARCHAR(16) NOT NULL DEFAULT 'unknown'",
    },
}


def _ensure_additive_columns(engine: Engine) -> None:
    """Back-fill new nullable/defaulted columns onto pre-existing tables.

    A no-op on a freshly created schema (the columns already exist) and on any
    table that is not present yet. Only ever *adds* columns.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, columns in _ADDITIVE_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {col["name"] for col in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name in present:
                    continue
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                logger.info("added column", extra={"table": table, "column": name})


def init_db() -> None:
    """Create all tables if they do not exist. Safe to call repeatedly."""
    engine = get_engine()
    Base.metadata.create_all(engine)
    _ensure_additive_columns(engine)
    logger.info(
        "database initialized", extra={"database_url": get_settings().database_url}
    )


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transactional session scope: commit on success, rollback on error."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Iterator[Session]:
    """FastAPI dependency yielding a session (no auto-commit; routes are reads)."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
