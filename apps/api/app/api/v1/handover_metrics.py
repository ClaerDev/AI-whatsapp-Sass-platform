"""Handover metrics API endpoints.

Exposes aggregate and per-event handover statistics for the authenticated
business (tenant).  Business Owners use these endpoints to monitor how often
conversations are escalated to humans, how quickly the team responds, and
how long resolutions take.

Endpoints:
  GET /api/v1/handover-metrics           — aggregate metrics summary
  GET /api/v1/handover-metrics/events    — paginated list of individual events

Requirements: 14.7
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_tenant_id, get_db
from app.schemas.handover_metrics import (
    HandoverMetricResponse,
    HandoverMetricsListResponse,
    TenantHandoverMetricsResponse,
)
from app.services.handover_metrics_service import HandoverMetricsService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/handover-metrics", tags=["handover-metrics"])


@router.get("", response_model=TenantHandoverMetricsResponse)
async def get_handover_metrics(
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
    since: Optional[datetime] = Query(
        None,
        description="Start of the reporting window (ISO 8601, inclusive). "
        "Filters on handover_at timestamp.",
    ),
    until: Optional[datetime] = Query(
        None,
        description="End of the reporting window (ISO 8601, inclusive). "
        "Filters on handover_at timestamp.",
    ),
) -> TenantHandoverMetricsResponse:
    """
    Get aggregate handover metrics for the authenticated business.

    Returns:
    - **handover_rate**: proportion of total conversations escalated to a human
    - **avg_response_seconds**: mean time from escalation to first human reply
    - **avg_resolution_seconds**: mean time from escalation to conversation resolved
    - **trigger_breakdown**: handover count per trigger reason

    Both ``since`` and ``until`` are optional.  When omitted, all-time metrics
    are returned.

    **Requirements: 14.7**
    """
    service = HandoverMetricsService(db)
    result = await service.get_tenant_metrics(
        tenant_id=tenant_id,
        since=since,
        until=until,
    )

    return TenantHandoverMetricsResponse(
        tenant_id=result.tenant_id,
        total_conversations=result.total_conversations,
        total_handovers=result.total_handovers,
        handover_rate=result.handover_rate,
        avg_response_seconds=result.avg_response_seconds,
        avg_resolution_seconds=result.avg_resolution_seconds,
        trigger_breakdown=result.trigger_breakdown,
    )


@router.get("/events", response_model=HandoverMetricsListResponse)
async def list_handover_events(
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
    since: Optional[datetime] = Query(
        None,
        description="Filter events on or after this datetime (handover_at, ISO 8601).",
    ),
    until: Optional[datetime] = Query(
        None,
        description="Filter events on or before this datetime (handover_at, ISO 8601).",
    ),
    limit: int = Query(50, ge=1, le=200, description="Page size (max 200)"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
) -> HandoverMetricsListResponse:
    """
    List individual handover events for the authenticated business.

    Each row corresponds to a single escalation event for a conversation and
    shows the full lifecycle: when the handover fired, when the human first
    responded, and when it was resolved.

    Results are ordered most-recent-first.

    **Requirements: 14.7**
    """
    service = HandoverMetricsService(db)

    metrics = await service.list_handover_metrics(
        tenant_id=tenant_id,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )

    # Fetch aggregate total for pagination metadata
    summary = await service.get_tenant_metrics(
        tenant_id=tenant_id,
        since=since,
        until=until,
    )

    return HandoverMetricsListResponse(
        metrics=[HandoverMetricResponse.model_validate(m) for m in metrics],
        total_handovers=summary.total_handovers,
        limit=limit,
        offset=offset,
    )
