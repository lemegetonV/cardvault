"""The LangGraph checkpointer: where every conversation's graph state is saved.

``AsyncPostgresSaver`` (from ``langgraph-checkpoint-postgres``) writes the state to the agent
database after every node, keyed by ``thread_id``. It manages its own tables
(``checkpoints``, ``checkpoint_blobs``, ``checkpoint_writes`` and
``checkpoint_migrations``), created by ``setup()`` when the service starts; our Alembic
migrations do not touch them.

It talks to Postgres with ``psycopg`` (the rest of CardVault uses asyncpg through
SQLAlchemy), so it gets its own small connection pool.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from services.agent.graph import build_graph

CHECKPOINT_TABLES = ["checkpoints", "checkpoint_blobs", "checkpoint_writes"]

_pool: AsyncConnectionPool | None = None
_graph: Any = None


def psycopg_url(database_url: str) -> str:
    """``postgresql+asyncpg://...`` (SQLAlchemy) -> ``postgresql://...`` (psycopg)."""
    return database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def start(database_url: str) -> None:
    global _pool, _graph
    _pool = AsyncConnectionPool(
        psycopg_url(database_url),
        min_size=1,
        max_size=5,
        open=False,
        # The settings AsyncPostgresSaver needs (see its documentation).
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await _pool.open()
    saver = AsyncPostgresSaver(_pool)
    await saver.setup()  # creates or upgrades its tables; safe to run every start
    _graph = build_graph(saver)


async def stop() -> None:
    if _pool is not None:
        await _pool.close()


def get_graph() -> Any:
    if _graph is None:
        raise RuntimeError("The agent graph is not started")
    return _graph
