"""Add audit_logs table for tracking all data access and modification operations.

Each row is an immutable, append-only record of a significant platform action
(CREATE / READ / UPDATE / DELETE / LOGIN / etc.) performed by a user or the
system.

Revision ID: 003
Revises: 002
Create Date: 2024-01-03 12:00:00.000000

Requirements: 16.6
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        # Tenant context (nullable — platform-level ops have no tenant)
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        # Actor context (nullable — automated jobs have no user)
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        # Operation verb: CREATE, READ, UPDATE, DELETE, LOGIN, LOGOUT, EXPORT, …
        sa.Column("action", sa.String(50), nullable=False),
        # Affected resource type: "conversation", "lead", "appointment", …
        sa.Column("resource_type", sa.String(100), nullable=False),
        # String representation of the affected resource's PK (UUID or int)
        sa.Column("resource_id", sa.String(255), nullable=True),
        # Additional context — changed fields, request path, diff, etc.
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        # Network context
        sa.Column("ip_address", sa.String(45), nullable=True),
        # Append-only timestamp — no updated_at column
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )

    # Primary lookup: tenant + time window
    op.create_index(
        "idx_audit_logs_tenant_id",
        "audit_logs",
        ["tenant_id"],
    )
    op.create_index(
        "idx_audit_logs_created_at",
        "audit_logs",
        ["created_at"],
    )
    op.create_index(
        "idx_audit_logs_tenant_created",
        "audit_logs",
        ["tenant_id", "created_at"],
    )
    # Resource-level lookup: find all events for a specific record
    op.create_index(
        "idx_audit_logs_resource",
        "audit_logs",
        ["resource_type", "resource_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_audit_logs_resource", table_name="audit_logs")
    op.drop_index("idx_audit_logs_tenant_created", table_name="audit_logs")
    op.drop_index("idx_audit_logs_created_at", table_name="audit_logs")
    op.drop_index("idx_audit_logs_tenant_id", table_name="audit_logs")
    op.drop_table("audit_logs")
