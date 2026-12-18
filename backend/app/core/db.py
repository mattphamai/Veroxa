"""SQLAlchemy 2.0 relational database engine & async session setup for Roxa v2.

Vector embeddings live in Qdrant; PostgreSQL owns relational state
(users, profiles, vibe_posts/hangouts, matches, messages).
"""
from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def make_async_engine(database_url: str) -> AsyncEngine:
    """Create an async SQLAlchemy engine (postgresql+psycopg:// or sqlite+aiosqlite://)."""
    return create_async_engine(database_url, pool_pre_ping=True)


def make_async_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(bind=engine, expire_on_commit=False)


def make_engine(database_url: str):
    """Sync engine helper for CLI scripts and synchronous migrations/tests."""
    return create_engine(database_url, pool_pre_ping=True)


def make_session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


def ensure_v3_columns(sync_conn) -> None:
    """Idempotently add Roxa 3.0 columns on pre-existing SQLite/Postgres databases."""
    insp = inspect(sync_conn)
    tables = set(insp.get_table_names())
    if "profiles" in tables:
        prof_cols = {c["name"] for c in insp.get_columns("profiles")}
        if "vibe_dna_json" not in prof_cols:
            sync_conn.execute(
                text("ALTER TABLE profiles ADD COLUMN vibe_dna_json JSON")
            )
    if "messages" in tables:
        msg_cols = {c["name"] for c in insp.get_columns("messages")}
        if "message_kind" not in msg_cols:
            sync_conn.execute(
                text(
                    "ALTER TABLE messages ADD COLUMN message_kind VARCHAR(24) DEFAULT 'text'"
                )
            )
