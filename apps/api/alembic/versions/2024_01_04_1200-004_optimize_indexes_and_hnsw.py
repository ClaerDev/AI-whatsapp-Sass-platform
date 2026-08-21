"""Optimize database indexes and upgrade vector index from IVFFlat to HNSW.

Adds composite indexes for common query patterns and replaces the existing
IVFFlat vector index with an HNSW index for better high-recall search
performance.

New composite indexes:
- conversations(tenant_id, status)          -- filtered list queries
- conversations(tenant_id, last_message_at) -- recency-ordered list queries
- appointments(tenant_id, start_time)       -- date-range filtered queries
- appointments(tenant_id, status)           -- status-filtered list queries
- leads(tenant_id, created_at)              -- ordered lead list queries
- messages(conversation_id, created_at)     -- chronological message fetch

Vector index:
- Drops existing IVFFlat index (idx_vector_embeddings_embedding)
- Creates HNSW index (idx_vector_embeddings_hnsw) with m=16, ef_construction=64

Revision ID: 004
Revises: 003
Create Date: 2024-01-04 12:00:00.000000

Requirements: 15.2, 15.5
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # Composite indexes for conversations
    # ------------------------------------------------------------------
    op.create_index(
        "idx_conversations_tenant_status",
        "conversations",
        ["tenant_id", "status"],
    )
    op.create_index(
        "idx_conversations_tenant_last_message",
        "conversations",
        ["tenant_id", "last_message_at"],
    )

    # ------------------------------------------------------------------
    # Composite indexes for appointments
    # ------------------------------------------------------------------
    op.create_index(
        "idx_appointments_tenant_start_time",
        "appointments",
        ["tenant_id", "start_time"],
    )
    op.create_index(
        "idx_appointments_tenant_status",
        "appointments",
        ["tenant_id", "status"],
    )

    # ------------------------------------------------------------------
    # Composite index for leads
    # ------------------------------------------------------------------
    op.create_index(
        "idx_leads_tenant_created_at",
        "leads",
        ["tenant_id", "created_at"],
    )

    # ------------------------------------------------------------------
    # Composite index for messages
    # ------------------------------------------------------------------
    op.create_index(
        "idx_messages_conversation_created_at",
        "messages",
        ["conversation_id", "created_at"],
    )

    # ------------------------------------------------------------------
    # Upgrade vector index: IVFFlat → HNSW
    # HNSW provides lower query latency and higher recall at the cost of
    # slightly more memory and a longer build time.
    #   m              = 16  (max connections per node; higher = better recall)
    #   ef_construction = 64  (size of dynamic candidate list during build)
    # ------------------------------------------------------------------
    op.execute("DROP INDEX IF EXISTS idx_vector_embeddings_embedding")
    op.execute(
        "CREATE INDEX idx_vector_embeddings_hnsw ON vector_embeddings "
        "USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )


def downgrade() -> None:
    # ------------------------------------------------------------------
    # Restore IVFFlat vector index
    # ------------------------------------------------------------------
    op.execute("DROP INDEX IF EXISTS idx_vector_embeddings_hnsw")
    op.execute(
        "CREATE INDEX idx_vector_embeddings_embedding ON vector_embeddings "
        "USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100)"
    )

    # ------------------------------------------------------------------
    # Drop composite indexes
    # ------------------------------------------------------------------
    op.drop_index("idx_messages_conversation_created_at", table_name="messages")
    op.drop_index("idx_leads_tenant_created_at", table_name="leads")
    op.drop_index("idx_appointments_tenant_status", table_name="appointments")
    op.drop_index("idx_appointments_tenant_start_time", table_name="appointments")
    op.drop_index("idx_conversations_tenant_last_message", table_name="conversations")
    op.drop_index("idx_conversations_tenant_status", table_name="conversations")
