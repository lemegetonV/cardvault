"""agent-service tables (SQLAlchemy Core).

* ``conversations``: one row per chat, owned by one customer.
* ``messages``: the conversation as the model sees it, one row per message, in order.
  ``content`` is a list of content blocks (text, tool_use, tool_result, thinking) as JSON.
* ``turns``: one row per customer message, with its trace: every model call and tool call,
  tokens, cost and latency. Evals read it to check what the agent did, not only what it said.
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

messages = sa.Table(
    "messages",
    metadata,
    sa.Column("message_id", sa.BigInteger, sa.Identity(), primary_key=True),
    sa.Column(
        "conversation_id",
        UUID(as_uuid=True),
        sa.ForeignKey("conversations.conversation_id"),
        nullable=False,
        index=True,
    ),
    sa.Column("role", sa.String(16), nullable=False),  # user | assistant
    sa.Column("content", JSONB, nullable=False),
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

RESET_TABLES = ["turns", "messages", "conversations"]
