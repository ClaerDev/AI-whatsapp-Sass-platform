"""Audit logging service.

Provides a lightweight, async-safe interface for writing and querying
append-only audit log entries.  All public methods accept a database session
so they compose naturally with existing FastAPI dependency-injected sessions.

Responsibilities
----------------
- Writing audit log entries for data access and modification operations.
- Querying audit logs for the dashboard endpoint (tenant-scoped, paginated).
- Enforcing the configurable retention policy by deleting entries older than
  ``retention_days`` days.

Requirements: 16.6
"""

import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.utils.logging import get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Action constants — use these rather than raw strings to avoid typos.
# ---------------------------------------------------------------------------

ACTION_CREATE = "CREATE"
ACTION_READ = "READ"
ACTION_UPDATE = "UPDATE"
ACTION_DELETE = "DELETE"
ACTION_LOGIN = "LOGIN"
ACTION_LOGOUT = "LOGOUT"
ACTION_EXPORT = "EXPORT"
ACTION_UPLOAD = "UPLOAD"
ACTION_WEBHOOK = "WEBHOOK"


class AuditService:
    """
    Service layer for audit log management.

    All query methods enforce tenant isolation: a ``tenant_id`` argument is
    always required and is injected into every WHERE clause.

    Requirements: 16.6
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Write operations
    # ------------------------------------------------------------------

    async def log_action(
        self,
        action: str,
        resource_type: str,
        *,
        tenant_id: Optional[uuid.UUID] = None,
        user_id: Optional[uuid.UUID] = None,
        resource_id: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
        ip_address: Optional[str] = None,
    ) -> AuditLog:
        """
        Create an immutable audit log entry.

        This is the primary write method.  It is intentionally permissive
        about which fields are provided so it can be called from middleware,
        background jobs, and service methods alike.

        Parameters
        ----------
        action:
            Verb describing the operation (use the ``ACTION_*`` constants or a
            plain string like ``"CREATE"``).
        resource_type:
            Type of the affected resource, e.g. ``"conversation"``,
            ``"lead"``, ``"appointment"``.
        tenant_id:
            Business that owns the affected resource.  Pass ``None`` for
            platform-level / cross-tenant operations.
        user_id:
            User who triggered the action.  Pass ``None`` for automated
            background jobs.
        resource_id:
            String PK of the affected resource.  Pass ``None`` when no
            specific record is targeted (e.g. a list endpoint READ).
        details:
            Optional JSONB dict with extra context such as changed field names,
            request path, or before/after values.
        ip_address:
            Client IP address from the HTTP request.

        Returns
        -------
        AuditLog
            The persisted audit log entry.

        Requirements: 16.6
        """
        entry = AuditLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            user_id=user_id,
            action=action.upper(),
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            details=details,
            ip_address=ip_address,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )

        self.db.add(entry)
        await self.db.commit()
        await self.db.refresh(entry)

        logger.debug(
            "Audit log written",
            extra={
                "audit_action": entry.action,
                "audit_resource_type": entry.resource_type,
                "audit_resource_id": entry.resource_id,
                "audit_tenant_id": str(entry.tenant_id) if entry.tenant_id else None,
                "audit_user_id": str(entry.user_id) if entry.user_id else None,
            },
        )

        return entry

    # ------------------------------------------------------------------
    # Read operations
    # ------------------------------------------------------------------

    async def list_logs(
        self,
        tenant_id: uuid.UUID,
        *,
        action: Optional[str] = None,
        resource_type: Optional[str] = None,
        resource_id: Optional[str] = None,
        user_id: Optional[uuid.UUID] = None,
        from_date: Optional[datetime] = None,
        to_date: Optional[datetime] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AuditLog]:
        """
        List audit log entries for a tenant with optional filtering.

        All results are scoped to ``tenant_id`` — cross-tenant reads are
        not possible through this method.

        Parameters
        ----------
        tenant_id:
            Business whose audit logs to retrieve (required).
        action:
            Optional filter by action verb (case-insensitive).
        resource_type:
            Optional filter by resource type.
        resource_id:
            Optional filter by resource ID.
        user_id:
            Optional filter by acting user.
        from_date:
            Optional lower bound for ``created_at`` (inclusive).
        to_date:
            Optional upper bound for ``created_at`` (inclusive).
        limit:
            Page size (default 50, max 100 enforced by the API layer).
        offset:
            Pagination offset.

        Returns
        -------
        list[AuditLog]
            Entries ordered by ``created_at`` descending (newest first).

        Requirements: 16.6
        """
        query = select(AuditLog).where(AuditLog.tenant_id == tenant_id)

        if action:
            query = query.where(AuditLog.action == action.upper())

        if resource_type:
            query = query.where(AuditLog.resource_type == resource_type)

        if resource_id:
            query = query.where(AuditLog.resource_id == str(resource_id))

        if user_id:
            query = query.where(AuditLog.user_id == user_id)

        if from_date:
            query = query.where(AuditLog.created_at >= from_date)

        if to_date:
            query = query.where(AuditLog.created_at <= to_date)

        query = query.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)

        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def count_logs(
        self,
        tenant_id: uuid.UUID,
        *,
        action: Optional[str] = None,
        resource_type: Optional[str] = None,
        resource_id: Optional[str] = None,
        user_id: Optional[uuid.UUID] = None,
        from_date: Optional[datetime] = None,
        to_date: Optional[datetime] = None,
    ) -> int:
        """
        Count audit log entries for a tenant with optional filtering.

        Accepts the same filter parameters as ``list_logs`` for consistent
        pagination metadata.

        Requirements: 16.6
        """
        query = select(func.count(AuditLog.id)).where(AuditLog.tenant_id == tenant_id)

        if action:
            query = query.where(AuditLog.action == action.upper())

        if resource_type:
            query = query.where(AuditLog.resource_type == resource_type)

        if resource_id:
            query = query.where(AuditLog.resource_id == str(resource_id))

        if user_id:
            query = query.where(AuditLog.user_id == user_id)

        if from_date:
            query = query.where(AuditLog.created_at >= from_date)

        if to_date:
            query = query.where(AuditLog.created_at <= to_date)

        result = await self.db.execute(query)
        return result.scalar_one()

    # ------------------------------------------------------------------
    # Retention policy
    # ------------------------------------------------------------------

    async def cleanup_old_logs(
        self,
        retention_days: int,
        *,
        tenant_id: Optional[uuid.UUID] = None,
    ) -> int:
        """
        Delete audit log entries older than ``retention_days`` days.

        This method is designed to be called from a scheduled background job
        (e.g. daily at off-peak hours).

        Parameters
        ----------
        retention_days:
            Entries with ``created_at`` older than this many days are deleted.
            Must be a positive integer.
        tenant_id:
            When provided, only entries for that specific tenant are deleted.
            When ``None``, entries across *all* tenants older than the
            threshold are cleaned up (useful for a global maintenance job).

        Returns
        -------
        int
            Number of rows deleted.

        Raises
        ------
        ValueError
            If ``retention_days`` is not a positive integer.

        Requirements: 16.6, 16.7
        """
        if retention_days <= 0:
            raise ValueError("retention_days must be a positive integer")

        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=retention_days)

        stmt = delete(AuditLog).where(AuditLog.created_at < cutoff)

        if tenant_id is not None:
            stmt = stmt.where(AuditLog.tenant_id == tenant_id)

        result = await self.db.execute(stmt)
        await self.db.commit()

        deleted_count: int = result.rowcount  # type: ignore[assignment]

        logger.info(
            "Audit log retention cleanup completed",
            extra={
                "deleted_count": deleted_count,
                "retention_days": retention_days,
                "cutoff": cutoff.isoformat(),
                "tenant_id": str(tenant_id) if tenant_id else "all",
            },
        )

        return deleted_count

