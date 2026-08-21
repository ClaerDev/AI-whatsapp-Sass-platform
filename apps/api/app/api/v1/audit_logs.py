"""Audit log API endpoints.

Exposes a read-only, paginated, filterable view of the audit trail for the
authenticated business owner.  Only entries belonging to the caller's
``tenant_id`` are returned — cross-tenant access is not possible.

Requirements: 16.6
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_tenant_id, get_db
from app.schemas.audit_log import AuditLogListResponse, AuditLogResponse
from app.services.audit_service import AuditService

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])


@router.get("", response_model=AuditLogListResponse)
async def list_audit_logs(
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
    action: Optional[str] = Query(
        None,
        description="Filter by action verb (CREATE, READ, UPDATE, DELETE, LOGIN, …)",
    ),
    resource_type: Optional[str] = Query(
        None,
        description="Filter by resource type, e.g. 'lead', 'conversation'",
    ),
    resource_id: Optional[str] = Query(
        None,
        description="Filter by the primary key of a specific resource",
    ),
    user_id: Optional[UUID] = Query(
        None,
        description="Filter by the user who performed the action",
    ),
    from_date: Optional[datetime] = Query(
        None,
        description="Lower bound for created_at (ISO 8601, e.g. 2024-01-01T00:00:00)",
    ),
    to_date: Optional[datetime] = Query(
        None,
        description="Upper bound for created_at (ISO 8601, e.g. 2024-12-31T23:59:59)",
    ),
    limit: int = Query(50, ge=1, le=100, description="Page size (max 100)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
) -> AuditLogListResponse:
    """
    List audit log entries for the authenticated business.

    Returns a paginated list of all audit events recorded for the caller's
    tenant, ordered by creation time (newest first).

    **Filters (all optional)**

    | Parameter     | Description                                                  |
    |---------------|--------------------------------------------------------------|
    | `action`      | Exact action verb — case-insensitive                         |
    | `resource_type` | Resource type string, e.g. ``lead``, ``conversation``      |
    | `resource_id`  | Primary key of a specific affected record                   |
    | `user_id`     | UUID of the user who performed the action                    |
    | `from_date`   | Lower bound on `created_at` (inclusive, ISO 8601)            |
    | `to_date`     | Upper bound on `created_at` (inclusive, ISO 8601)            |

    **Requirements: 16.6**
    """
    service = AuditService(db)

    logs = await service.list_logs(
        tenant_id=tenant_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        user_id=user_id,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
        offset=offset,
    )

    total = await service.count_logs(
        tenant_id=tenant_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        user_id=user_id,
        from_date=from_date,
        to_date=to_date,
    )

    return AuditLogListResponse(
        logs=[AuditLogResponse.model_validate(entry) for entry in logs],
        total=total,
        limit=limit,
        offset=offset,
    )
