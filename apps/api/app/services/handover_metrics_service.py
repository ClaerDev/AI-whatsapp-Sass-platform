"""Handover metrics service.

Provides business logic for tracking, storing, and querying handover metrics
per tenant (business).  Three primary metrics are tracked:

- **handover_rate**: proportion of total conversations that were escalated to
  a human (handover count / total conversation count).
- **avg_response_seconds**: average time (in seconds) between a handover event
  and the first human reply.
- **avg_resolution_seconds**: average time (in seconds) between a handover
  event and the conversation being resolved.

Usage by the conversation workflow and API layer:
1. Call ``record_handover_event()`` when a conversation status changes to
   ``waiting_for_human``.
2. Call ``record_human_first_response()`` when a human agent sends the first
   message after a handover.
3. Call ``record_resolution()`` when the conversation is marked resolved or
   returned to active after a handover.
4. Call ``get_tenant_metrics()`` to retrieve aggregate statistics for the
   metrics endpoint.

Requirements: 14.7
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation
from app.models.handover_metric import HandoverMetric
from app.utils.handover_prometheus import (
    record_handover_counter,
    record_resolution_duration,
    record_response_duration,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data Transfer Objects
# ---------------------------------------------------------------------------


@dataclass
class TenantHandoverMetrics:
    """
    Aggregate handover metrics for a single tenant over a time period.

    Attributes:
        tenant_id: The business UUID.
        total_conversations: Total number of conversations in the period.
        total_handovers: Number of conversations escalated to a human.
        handover_rate: handover count / total conversation count (0.0–1.0).
            Returns 0.0 when there are no conversations.
        avg_response_seconds: Mean seconds from handover to first human reply.
            None when no completed response times are available.
        avg_resolution_seconds: Mean seconds from handover to resolution.
            None when no completed resolution times are available.
        trigger_breakdown: Counts of handovers by trigger_reason label.
    """

    tenant_id: uuid.UUID
    total_conversations: int
    total_handovers: int
    handover_rate: float
    avg_response_seconds: Optional[float]
    avg_resolution_seconds: Optional[float]
    trigger_breakdown: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# HandoverMetricsService
# ---------------------------------------------------------------------------


class HandoverMetricsService:
    """
    Service for recording and querying handover metrics.

    All methods are tenant-scoped via ``tenant_id`` to enforce multi-tenancy.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Recording methods
    # ------------------------------------------------------------------

    async def record_handover_event(
        self,
        *,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        trigger_reason: str = "other",
        handover_at: Optional[datetime] = None,
    ) -> HandoverMetric:
        """
        Record a new handover event for a conversation.

        Creates a HandoverMetric row with the ``handover_at`` timestamp.
        Subsequent updates (first response, resolution) are recorded via
        ``record_human_first_response()`` and ``record_resolution()``.

        If a metric row already exists for this conversation (i.e., the same
        conversation was escalated again), a new row is created so that each
        escalation is tracked independently.

        Args:
            tenant_id: Business UUID.
            conversation_id: Conversation UUID.
            trigger_reason: Label describing why the handover fired.
                Allowed values: explicit_request, low_confidence, out_of_scope,
                complex_intent, other.
            handover_at: Override timestamp (defaults to ``datetime.now(timezone.utc).replace(tzinfo=None)``).

        Returns:
            The newly created HandoverMetric instance.
        """
        valid_reasons = {
            "explicit_request",
            "low_confidence",
            "out_of_scope",
            "complex_intent",
            "other",
        }
        if trigger_reason not in valid_reasons:
            logger.warning(
                "record_handover_event: unknown trigger_reason '%s', using 'other'",
                trigger_reason,
            )
            trigger_reason = "other"

        now = handover_at or datetime.now(timezone.utc).replace(tzinfo=None)

        metric = HandoverMetric(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            handover_at=now,
            trigger_reason=trigger_reason,
        )
        self.db.add(metric)
        await self.db.commit()
        await self.db.refresh(metric)

        logger.info(
            "record_handover_event: created HandoverMetric %s "
            "for conversation %s (tenant=%s, reason=%s)",
            metric.id,
            conversation_id,
            tenant_id,
            trigger_reason,
        )

        # Update Prometheus counter
        record_handover_counter(
            tenant_id=str(tenant_id),
            trigger_reason=trigger_reason,
        )

        return metric

    async def record_human_first_response(
        self,
        *,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        response_at: Optional[datetime] = None,
    ) -> Optional[HandoverMetric]:
        """
        Record the timestamp of the first human response after a handover.

        Finds the most recent unresolved HandoverMetric for the conversation
        that has not yet received a human response and updates it.

        Args:
            tenant_id: Business UUID (for tenant safety check).
            conversation_id: Conversation UUID.
            response_at: Override timestamp (defaults to ``datetime.now(timezone.utc).replace(tzinfo=None)``).

        Returns:
            Updated HandoverMetric, or None if no open handover metric found.
        """
        metric = await self._get_open_handover_metric(tenant_id, conversation_id)

        if not metric:
            logger.debug(
                "record_human_first_response: no open handover metric for "
                "conversation %s (tenant=%s) — skipping",
                conversation_id,
                tenant_id,
            )
            return None

        # Only set once — don't overwrite if already recorded
        if metric.first_human_response_at is not None:
            logger.debug(
                "record_human_first_response: response already recorded for "
                "metric %s — skipping",
                metric.id,
            )
            return metric

        now = response_at or datetime.now(timezone.utc).replace(tzinfo=None)
        metric.first_human_response_at = now
        metric.response_seconds = (now - metric.handover_at).total_seconds()

        await self.db.commit()
        await self.db.refresh(metric)

        logger.info(
            "record_human_first_response: metric %s updated — "
            "response_seconds=%.1f (conversation=%s, tenant=%s)",
            metric.id,
            metric.response_seconds,
            conversation_id,
            tenant_id,
        )

        # Update Prometheus histogram
        record_response_duration(
            tenant_id=str(tenant_id),
            seconds=metric.response_seconds,
        )

        return metric

    async def record_resolution(
        self,
        *,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        resolved_at: Optional[datetime] = None,
    ) -> Optional[HandoverMetric]:
        """
        Record the resolution timestamp for a handover event.

        Finds the most recent HandoverMetric for the conversation and stamps it
        with the resolution time, computing ``resolution_seconds`` in place.

        Args:
            tenant_id: Business UUID.
            conversation_id: Conversation UUID.
            resolved_at: Override timestamp (defaults to ``datetime.now(timezone.utc).replace(tzinfo=None)``).

        Returns:
            Updated HandoverMetric, or None if no open handover metric found.
        """
        metric = await self._get_open_handover_metric(tenant_id, conversation_id)

        if not metric:
            logger.debug(
                "record_resolution: no open handover metric for conversation %s "
                "(tenant=%s) — skipping",
                conversation_id,
                tenant_id,
            )
            return None

        now = resolved_at or datetime.now(timezone.utc).replace(tzinfo=None)
        metric.resolved_at = now
        metric.resolution_seconds = (now - metric.handover_at).total_seconds()

        await self.db.commit()
        await self.db.refresh(metric)

        logger.info(
            "record_resolution: metric %s resolved — "
            "resolution_seconds=%.1f (conversation=%s, tenant=%s)",
            metric.id,
            metric.resolution_seconds,
            conversation_id,
            tenant_id,
        )

        # Update Prometheus histogram
        record_resolution_duration(
            tenant_id=str(tenant_id),
            seconds=metric.resolution_seconds,
        )

        return metric

    # ------------------------------------------------------------------
    # Query / aggregate methods
    # ------------------------------------------------------------------

    async def get_tenant_metrics(
        self,
        tenant_id: uuid.UUID,
        *,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
    ) -> TenantHandoverMetrics:
        """
        Compute aggregate handover metrics for a tenant over an optional window.

        Args:
            tenant_id: Business UUID.
            since: Start of the time window (inclusive, based on handover_at).
            until: End of the time window (inclusive, based on handover_at).

        Returns:
            A ``TenantHandoverMetrics`` dataclass with all computed fields.
        """
        # ── Total conversations for the tenant (for rate calculation) ──
        conv_query = select(func.count(Conversation.id)).where(
            Conversation.tenant_id == tenant_id,
        )
        # Scope by creation time if a window is provided
        if since:
            conv_query = conv_query.where(Conversation.created_at >= since)
        if until:
            conv_query = conv_query.where(Conversation.created_at <= until)

        total_conversations: int = (
            await self.db.execute(conv_query)
        ).scalar_one()

        # ── Base filter for handover metrics ──────────────────────────
        base_filter = [HandoverMetric.tenant_id == tenant_id]
        if since:
            base_filter.append(HandoverMetric.handover_at >= since)
        if until:
            base_filter.append(HandoverMetric.handover_at <= until)

        # ── Handover count ────────────────────────────────────────────
        handover_count_query = select(
            func.count(HandoverMetric.id)
        ).where(and_(*base_filter))
        total_handovers: int = (
            await self.db.execute(handover_count_query)
        ).scalar_one()

        # ── Avg response seconds ──────────────────────────────────────
        avg_response_query = select(
            func.avg(HandoverMetric.response_seconds)
        ).where(
            and_(
                *base_filter,
                HandoverMetric.response_seconds.isnot(None),
            )
        )
        avg_response_seconds: Optional[float] = (
            await self.db.execute(avg_response_query)
        ).scalar_one()

        # ── Avg resolution seconds ────────────────────────────────────
        avg_resolution_query = select(
            func.avg(HandoverMetric.resolution_seconds)
        ).where(
            and_(
                *base_filter,
                HandoverMetric.resolution_seconds.isnot(None),
            )
        )
        avg_resolution_seconds: Optional[float] = (
            await self.db.execute(avg_resolution_query)
        ).scalar_one()

        # ── Trigger reason breakdown ──────────────────────────────────
        breakdown_query = (
            select(
                HandoverMetric.trigger_reason,
                func.count(HandoverMetric.id).label("cnt"),
            )
            .where(and_(*base_filter))
            .group_by(HandoverMetric.trigger_reason)
        )
        breakdown_rows = (await self.db.execute(breakdown_query)).all()
        trigger_breakdown: dict[str, int] = {
            (row.trigger_reason or "other"): row.cnt for row in breakdown_rows
        }

        # ── Compute rate ──────────────────────────────────────────────
        handover_rate: float = (
            (total_handovers / total_conversations)
            if total_conversations > 0
            else 0.0
        )

        return TenantHandoverMetrics(
            tenant_id=tenant_id,
            total_conversations=total_conversations,
            total_handovers=total_handovers,
            handover_rate=handover_rate,
            avg_response_seconds=(
                float(avg_response_seconds) if avg_response_seconds is not None else None
            ),
            avg_resolution_seconds=(
                float(avg_resolution_seconds) if avg_resolution_seconds is not None else None
            ),
            trigger_breakdown=trigger_breakdown,
        )

    async def list_handover_metrics(
        self,
        tenant_id: uuid.UUID,
        *,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HandoverMetric]:
        """
        List individual HandoverMetric rows for a tenant (paginated).

        Useful for detailed reporting and debugging.

        Args:
            tenant_id: Business UUID.
            since: Optional start filter on handover_at.
            until: Optional end filter on handover_at.
            limit: Maximum rows to return (default 50).
            offset: Pagination offset.

        Returns:
            Ordered list (most recent first) of HandoverMetric rows.
        """
        filters = [HandoverMetric.tenant_id == tenant_id]
        if since:
            filters.append(HandoverMetric.handover_at >= since)
        if until:
            filters.append(HandoverMetric.handover_at <= until)

        query = (
            select(HandoverMetric)
            .where(and_(*filters))
            .order_by(HandoverMetric.handover_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _get_open_handover_metric(
        self,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> Optional[HandoverMetric]:
        """
        Retrieve the most recent HandoverMetric for a conversation that has
        not yet been resolved (resolved_at is NULL).

        Args:
            tenant_id: Business UUID (tenant safety check).
            conversation_id: Conversation UUID.

        Returns:
            The most recent unresolved HandoverMetric, or None.
        """
        result = await self.db.execute(
            select(HandoverMetric)
            .where(
                and_(
                    HandoverMetric.tenant_id == tenant_id,
                    HandoverMetric.conversation_id == conversation_id,
                    HandoverMetric.resolved_at.is_(None),
                )
            )
            .order_by(HandoverMetric.handover_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

