"""help articles for RAG: the pgvector extension and the help_chunks table

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Creating an extension needs a superuser, so the Postgres init script creates it in the
    # agent database (and docs/STAGING.md says how for an existing volume). Here it is only
    # checked: IF NOT EXISTS is a no-op when it is already there.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "help_chunks",
        sa.Column("chunk_id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("article_id", sa.String(80), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("section", sa.Text, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        # No vector index: an exact scan of about 75 rows is faster than any index. An HNSW
        # index (vector_cosine_ops) pays off at thousands of rows.
        sa.Column("embedding", Vector(384), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("help_chunks")
