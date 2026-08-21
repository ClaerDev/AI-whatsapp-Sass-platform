"""Add handover_metrics table for tracking per-conversation escalation data.

Tracks handover rate, response time, and resolution time per tenant.

Revision ID: 002
Revises: 001
Create Date: 2024-01-02 12:00:00.000000

Requirements: 14.7
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "handover_metrics",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("businesses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Lifecycle timestamps
        sa.Column("handover_at", sa.DateTime(), nullable=False),
        sa.Column("first_human_response_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        # Derived durations (stored for query efficiency)
        sa.Column("response_seconds", sa.Float(), nullable=True),
        sa.Column("resolution_seconds", sa.Float(), nullable=True),
        # Trigger reason label
        sa.Column("trigger_reason", sa.String(50), nullable=True),
        # Audit timestamps
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    op.create_index(
        "idx_handover_metrics_tenant",
        "handover_metrics",
        ["tenant_id"],
    )
    op.create_index(
        "idx_handover_metrics_conversation",
        "handover_metrics",
        ["conversation_id"],
    )
    op.create_index(
        "idx_handover_metrics_handover_at",
        "handover_metrics",
        ["handover_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_handover_metrics_handover_at", table_name="handover_metrics")
    op.drop_index("idx_handover_metrics_conversation", table_name="handover_metrics")
    op.drop_index("idx_handover_metrics_tenant", table_name="handover_metrics")
    op.drop_table("handover_metrics")
