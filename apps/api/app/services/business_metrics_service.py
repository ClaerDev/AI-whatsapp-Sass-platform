"""Business metrics service — Prometheus gauge refresher.

Queries the database for per-tenant business metrics and pushes the results
into Prometheus gauges so they are exposed on ``/metrics`` for scraping.

Metrics updated
---------------
- ``business_active_conversations``  number of non-resolved conversations
- ``business_leads_total``           total leads regardless of status
- ``business_appointments_total``    appointments broken down by status

Usage
-----
Call ``refresh_tenant_metrics()`` for a single tenant after any state-changing
operation (e.g. after creating a lead or resolving a conversation).  Call
``refresh_all_tenants_metrics()`` periodically (e.g. from a background job or
application startup) to seed all gauges from the current database state.

Requirements: 11.3
"""

from __future__ import annotations

import logging
import uuid
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.appointment import Appointment
from app.models.conversation import Conversation
from app.models.lead import Lead
from app.utils.metrics import (
    set_active_conversations,
    set_appointments_by_status,
    set_leads_total,
)

logger = logging.getLogger(__name__)

# Statuses defined in the Appointment model
_APPOINTMENT_STATUSES = ("pending", "confirmed", "completed", "canceled", "rescheduled")

# Conversation statuses that we consider "active" (i.e. not fully resolved)
_ACTIVE_CONV_STATUSES = ("active", "waiting_for_human")


class BusinessMetricsService:
    """
    Service responsible for computing and publishing per-tenant business
    metrics to Prometheus.

    All methods are tenant-scoped to enforce multi-tenancy isolation.
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def refresh_tenant_metrics(self, tenant_id: uuid.UUID) -> None:
        """
        Recompute and publish all business metrics for a single tenant.

        This is a lightweight read-only operation that issues three aggregate
        queries and then sets the corresponding Prometheus gauges.

        Args:
            tenant_id: Business UUID to refresh metrics for.
        """
        tenant_str = str(tenant_id)

        active_conv = await self._count_active_conversations(tenant_id)
        leads = await self._count_leads(tenant_id)
        appointments_by_status = await self._count_appointments_by_status(tenant_id)

        set_active_conversations(tenant_id=tenant_str, count=active_conv)
        set_leads_total(tenant_id=tenant_str, count=leads)
        for status, count in appointments_by_status.items():
            set_appointments_by_status(
                tenant_id=tenant_str, status=status, count=count
            )

        logger.debug(
            "BusinessMetricsService.refresh_tenant_metrics: tenant=%s "
            "active_conversations=%d leads=%d appointments=%s",
            tenant_str,
            active_conv,
            leads,
            appointments_by_status,
        )

    async def refresh_all_tenants_metrics(
        self,
        tenant_ids: Optional[list[uuid.UUID]] = None,
    ) -> None:
        """
        Refresh metrics for a list of tenants (or all distinct tenants in the DB).

        Iterates through each tenant and calls ``refresh_tenant_metrics()``.
        Safe to call at startup or from a periodic background job.

        Args:
            tenant_ids: Optional explicit list of tenant UUIDs.  When omitted
                        the method discovers all distinct tenant IDs from the
                        conversations table.
        """
        if tenant_ids is None:
            tenant_ids = await self._get_all_tenant_ids()

        for tid in tenant_ids:
            try:
                await self.refresh_tenant_metrics(tid)
            except Exception:  # noqa: BLE001
                logger.exception(
                    "BusinessMetricsService.refresh_all_tenants_metrics: "
                    "failed for tenant %s — skipping",
                    tid,
                )

    # ------------------------------------------------------------------
    # Read-only DB helpers
    # ------------------------------------------------------------------

    async def _count_active_conversations(self, tenant_id: uuid.UUID) -> int:
        """Return the count of active and waiting_for_human conversations."""
        result = await self.db.execute(
            select(func.count(Conversation.id)).where(
                Conversation.tenant_id == tenant_id,
                Conversation.status.in_(_ACTIVE_CONV_STATUSES),
            )
        )
        return result.scalar_one()

    async def _count_leads(self, tenant_id: uuid.UUID) -> int:
        """Return the total lead count for a tenant."""
        result = await self.db.execute(
            select(func.count(Lead.id)).where(
                Lead.tenant_id == tenant_id,
            )
        )
        return result.scalar_one()

    async def _count_appointments_by_status(
        self, tenant_id: uuid.UUID
    ) -> dict[str, int]:
        """Return a mapping of appointment status → count for a tenant."""
        result = await self.db.execute(
            select(Appointment.status, func.count(Appointment.id).label("cnt"))
            .where(Appointment.tenant_id == tenant_id)
            .group_by(Appointment.status)
        )
        rows = result.all()
        # Seed all known statuses with 0 so every label combo is published
        counts: dict[str, int] = {s: 0 for s in _APPOINTMENT_STATUSES}
        for row in rows:
            counts[row.status] = row.cnt
        return counts

    async def _get_all_tenant_ids(self) -> list[uuid.UUID]:
        """Discover all distinct tenant IDs from the conversations table."""
        result = await self.db.execute(
            select(Conversation.tenant_id).distinct()
        )
        return [row[0] for row in result.all()]
