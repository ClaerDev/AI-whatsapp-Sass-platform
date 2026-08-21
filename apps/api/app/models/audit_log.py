"""AuditLog model - records all data access and modification operations.

Stores an immutable audit trail of every significant action performed against
tenant data.  Each row is append-only: audit logs are never updated after
insertion.

Requirements: 16.6
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AuditLog(Base):
    """
    Audit log entry.

    Intentionally does **not** inherit from ``BaseModel`` / ``TimestampMixin``
    to keep the schema minimal and avoid the ``updated_at`` column which is
    meaningless for an append-only log.  Only ``created_at`` is stored.

    Fields
    ------
    id              : Primary key (UUID).
    tenant_id       : Business that owns the affected resource.  NULL for
                      system-level operations that span all tenants.
    user_id         : User who performed the action.  NULL for automated
                      system operations (e.g. background jobs).
    action          : Verb describing the operation: CREATE, READ, UPDATE,
                      DELETE, LOGIN, LOGOUT, EXPORT, etc.
    resource_type   : Name of the affected resource type, e.g. "conversation",
                      "lead", "appointment", "knowledge_document".
    resource_id     : String representation of the affected resource's primary
                      key.  Stored as text so it works for UUID and integer PKs.
    details         : Optional JSONB payload with additional context (e.g.
                      changed field names, request path, old/new values).
    ip_address      : Client IP address from the HTTP request, if available.
    created_at      : UTC timestamp of the operation.

    Requirements: 16.6
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_tenant_id", "tenant_id"),
        Index("idx_audit_logs_created_at", "created_at"),
        Index("idx_audit_logs_tenant_created", "tenant_id", "created_at"),
        Index("idx_audit_logs_resource", "resource_type", "resource_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # Tenant context (nullable for platform-level / cross-tenant ops)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    # Actor context (nullable for automated system operations)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    # What happened
    action: Mapped[str] = mapped_column(String(50), nullable=False)

    # What was affected
    resource_type: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Extra context
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    # Network context
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)  # IPv6 max 45 chars

    # Timestamp (append-only — no updated_at)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<AuditLog(id={self.id}, action={self.action}, "
            f"resource_type={self.resource_type}, tenant_id={self.tenant_id})>"
        )
