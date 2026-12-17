"""Database engine and tenant-scoped sessions.

Every request that touches tenant data runs inside one transaction in which
``app.business_id`` / ``app.user_id`` are set with ``set_config(..., is_local => true)``.
PostgreSQL Row Level Security policies read those settings, so even a buggy query that
forgets a ``WHERE business_id = ...`` cannot read another tenant's rows (defence in depth:
the API layer also checks membership explicitly).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    settings = get_settings()
    return create_engine(
        url or settings.runtime_database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        future=True,
    )


@lru_cache
def get_sessionmaker(url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(url), expire_on_commit=False, autoflush=False)


def set_tenant_context(session: Session, business_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None) -> None:
    """Scope the current transaction to a tenant and/or user (transaction-local)."""
    session.execute(
        text("SELECT set_config('app.business_id', :bid, true), set_config('app.user_id', :uid, true)"),
        {"bid": str(business_id) if business_id else "", "uid": str(user_id) if user_id else ""},
    )


@contextmanager
def tenant_session(business_id: uuid.UUID | None, user_id: uuid.UUID | None = None, url: str | None = None) -> Iterator[Session]:
    """Session for background jobs and scripts: one transaction, committed on success."""
    session = get_sessionmaker(url)()
    try:
        with session.begin():
            set_tenant_context(session, business_id, user_id)
            yield session
    finally:
        session.close()
