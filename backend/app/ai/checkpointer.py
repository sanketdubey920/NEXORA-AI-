"""Persistent PostgreSQL-backed LangGraph checkpointer with SQLite MemorySaver fallback."""

from functools import lru_cache
from typing import Any

from app.core.config import get_settings


@lru_cache(maxsize=4)
def _get_postgres_checkpointer(db_url: str) -> Any:
    """Create and initialize a persistent PostgresSaver backed by psycopg_pool."""
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg_pool import ConnectionPool

    # LangGraph PostgresSaver expects a standard libpq URI (postgresql://...)
    pg_uri = db_url.replace("postgresql+psycopg://", "postgresql://")
    pool = ConnectionPool(
        conninfo=pg_uri,
        max_size=10,
        kwargs={"autocommit": True, "prepare_threshold": 0},
    )
    saver = PostgresSaver(pool)
    saver.setup()
    return saver


_MEMORY_CHECKPOINTER = None


def get_langgraph_checkpointer(database_url: str | None = None) -> Any:
    """Return PostgresSaver when using PostgreSQL, or MemorySaver for SQLite unit tests."""
    url = database_url or get_settings().database_url
    if url.startswith("postgresql"):
        return _get_postgres_checkpointer(url)

    global _MEMORY_CHECKPOINTER
    if _MEMORY_CHECKPOINTER is None:
        from langgraph.checkpoint.memory import MemorySaver

        _MEMORY_CHECKPOINTER = MemorySaver()
    return _MEMORY_CHECKPOINTER
