"""pgvector: runbook chunks and incident embeddings

Revision ID: b81d4e6a2c10
Revises: 7c1e2f9a0b31
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy.dialects.postgresql import TSVECTOR

revision = "b81d4e6a2c10"
down_revision = "7c1e2f9a0b31"
branch_labels = None
depends_on = None

DIM = 384


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "runbook_chunks",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("slug", sa.String, sa.ForeignKey("runbooks.slug", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("title", sa.String, nullable=False),
        sa.Column("heading", sa.String, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("embed_text", sa.Text, nullable=False),
        sa.Column("search", TSVECTOR, sa.Computed(
            "setweight(to_tsvector('english', coalesce(title,'') || ' ' || coalesce(heading,'')),"
            " 'A') || setweight(to_tsvector('english', coalesce(text,'')), 'B')",
            persisted=True)),
        sa.Column("embedding", Vector(DIM), nullable=True),
    )
    op.create_index("ix_runbook_chunks_slug", "runbook_chunks", ["slug"])
    op.create_index("ix_runbook_chunks_search", "runbook_chunks", ["search"],
                    postgresql_using="gin")
    op.create_index("ix_runbook_chunks_embedding", "runbook_chunks", ["embedding"],
                    postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"})
    op.add_column("incidents", sa.Column("embedding", Vector(DIM), nullable=True))
    op.create_index("ix_incidents_embedding", "incidents", ["embedding"],
                    postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"})


def downgrade() -> None:
    op.drop_index("ix_incidents_embedding", table_name="incidents")
    op.drop_column("incidents", "embedding")
    op.drop_table("runbook_chunks")
