"""agent-service tables (SQLAlchemy Core).

* ``conversations``: one row per chat, owned by one customer.
* The conversation itself (every message, tool request and result) is saved by the
  LangGraph checkpointer in its own tables (see ``checkpoints.py``), not here.
* ``turns``: one row per request (a message, or a Confirm/Cancel answer), with its trace:
  every model call and tool call, tokens, cost and latency. Evals read it to check what
  the agent did, not only what it said.
* ``help_chunks``: the help articles, one row per section, each with its embedding (a
  vector of 384 numbers). Rebuilt from ``help/`` at every start-up (see
  ``help_articles.py``), so it is not a test-reset table.
"""

from __future__ import annotations

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB, UUID

metadata = sa.MetaData()

conversations = sa.Table(
    "conversations",
    metadata,
    sa.Column("conversation_id", UUID(as_uuid=True), primary_key=True),
    sa.Column("customer_id", UUID(as_uuid=True), nullable=False, index=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

turns = sa.Table(
    "turns",
    metadata,
    sa.Column("trace_id", UUID(as_uuid=True), primary_key=True),
    sa.Column(
        "conversation_id",
        UUID(as_uuid=True),
        sa.ForeignKey("conversations.conversation_id"),
        nullable=False,
        index=True,
    ),
    sa.Column("customer_id", UUID(as_uuid=True), nullable=False),
    sa.Column("user_message", sa.Text, nullable=False),
    sa.Column("reply", sa.Text, nullable=False),
    sa.Column("model", sa.String(64), nullable=False),
    sa.Column("trace", JSONB, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

EMBEDDING_SIZE = 384  # numbers per vector for the embedding model in help_articles.py

help_chunks = sa.Table(
    "help_chunks",
    metadata,
    sa.Column("chunk_id", sa.BigInteger, sa.Identity(), primary_key=True),
    sa.Column("article_id", sa.String(80), nullable=False),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("section", sa.Text, nullable=False),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("embedding", Vector(EMBEDDING_SIZE), nullable=False),
)

RESET_TABLES = ["turns", "conversations"]
