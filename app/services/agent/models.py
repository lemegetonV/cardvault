"""agent-service tables (SQLAlchemy Core).

* ``conversations``: one row per chat, owned by one customer.
* The conversation itself (every message, tool request and result) is saved by the
  LangGraph checkpointer in its own tables (see ``checkpoints.py``), not here.
* ``turns``: one row per request (a message, or a Confirm/Cancel answer), with its trace:
  every model call and tool call, tokens, cost and latency. Evals read it to check what
  the agent did, not only what it said.
"""

from __future__ import annotations

import sqlalchemy as sa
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

RESET_TABLES = ["turns", "conversations"]
