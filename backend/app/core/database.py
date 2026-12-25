"""SQLAlchemy 2.0 PostgreSQL engine and declarative Base.

Note: When connected via Supabase `service_role` or privileged Postgres role,
PostgreSQL RLS is bypassed. Phase 2+ repositories MUST enforce explicit
`user_id` ownership checks on every user-owned query.
"""

from collections.abc import Generator
from typing import Literal

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy 2.0 ORM models (added in Phase 2)."""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine | None:
    global _engine
    if _engine is not None:
        return _engine

    settings = get_settings()
    if not settings.database_url:
        return None

    _engine = create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        # Never expose bind parameters or DSN details in SQLAlchemy logs/tracebacks.
        echo=False,
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    return _engine


def reset_engine() -> None:
    """Dispose cached engine (useful when settings change in tests)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is not None:
        return _session_factory

    engine = get_engine()
    if engine is None:
        raise RuntimeError(
            "DATABASE_URL is not configured. Provide a Supabase or local PostgreSQL URL."
        )
    _session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_database_connection() -> tuple[Literal["connected", "not_configured", "unreachable"], str | None]:
    """Honest PostgreSQL readiness check. Never fakes connectivity."""
    settings = get_settings()
    if not settings.database_url:
        return "not_configured", "DATABASE_URL is not set."

    engine = get_engine()
    if engine is None:
        return "not_configured", "SQLAlchemy engine could not be initialized."

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "connected", None
    except SQLAlchemyError as exc:
        return "unreachable", f"{type(exc).__name__}: failed to connect to PostgreSQL."
