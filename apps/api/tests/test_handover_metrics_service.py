"""Unit tests for HandoverMetricsService.

Tests cover:
- recording a handover event
- recording first human response (and idempotency)
- recording resolution
- aggregate metrics calculation (rate, avg times, breakdown)
- paginated event listing
- trigger_reason validation / sanitization
- empty-database behaviour (zero handovers, zero conversations)

These tests use the real async database via the ``db_session`` fixture from
conftest.py.  Each test runs inside a transaction that is rolled back after
the test completes.

Requirements: 14.7, 20.1
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.conversation import Conversation
from app.services.handover_metrics_service import HandoverMetricsService, TenantHandoverMetrics


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def tenant(db_session: AsyncSession) -> Business:
    """Create a tenant (business) for use in tests."""
    business = Business(name="Metrics Test Business")
    db_session.add(business)
    await db_session.flush()
    return business


@pytest_asyncio.fixture
async def conversation(
    db_session: AsyncSession, tenant: Business
) -> Conversation:
    """Create a single active conversation for ``tenant``."""
    conv = Conversation(
        tenant_id=tenant.id,
        customer_phone_number="+10000000001",
        status="waiting_for_human",
    )
    db_session.add(conv)
    await db_session.flush()
    return conv


@pytest_asyncio.fixture
async def service(db_session: AsyncSession) -> HandoverMetricsService:
    """Instantiate the service under test."""
    return HandoverMetricsService(db_session)


# ---------------------------------------------------------------------------
# Test: record_handover_event
# ---------------------------------------------------------------------------


class TestRecordHandoverEvent:
    """Tests for recording new handover events."""

    @pytest.mark.asyncio
    async def test_creates_metric_row(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        metric = await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            trigger_reason="explicit_request",
        )

        assert metric.id is not None
        assert metric.tenant_id == tenant.id
        assert metric.conversation_id == conversation.id
        assert metric.trigger_reason == "explicit_request"
        assert metric.handover_at is not None
        assert metric.first_human_response_at is None
        assert metric.resolved_at is None
        assert metric.response_seconds is None
        assert metric.resolution_seconds is None

    @pytest.mark.asyncio
    async def test_accepts_all_valid_trigger_reasons(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        valid_reasons = [
            "explicit_request",
            "low_confidence",
            "out_of_scope",
            "complex_intent",
            "other",
        ]
        for reason in valid_reasons:
            conv = Conversation(
                tenant_id=tenant.id,
                customer_phone_number=f"+1000000{valid_reasons.index(reason):04d}",
                status="waiting_for_human",
            )
            db_session.add(conv)
            await db_session.flush()

            metric = await service.record_handover_event(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                trigger_reason=reason,
            )
            assert metric.trigger_reason == reason, f"Expected '{reason}', got '{metric.trigger_reason}'"

    @pytest.mark.asyncio
    async def test_unknown_trigger_reason_falls_back_to_other(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        metric = await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            trigger_reason="nonexistent_reason",
        )
        assert metric.trigger_reason == "other"

    @pytest.mark.asyncio
    async def test_custom_handover_at_timestamp(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        fixed_time = datetime(2024, 6, 1, 12, 0, 0)
        metric = await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            trigger_reason="other",
            handover_at=fixed_time,
        )
        assert metric.handover_at == fixed_time

    @pytest.mark.asyncio
    async def test_multiple_handovers_for_same_conversation(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        """Each escalation creates a separate metric row."""
        m1 = await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
        )
        m2 = await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
        )
        assert m1.id != m2.id


# ---------------------------------------------------------------------------
# Test: record_human_first_response
# ---------------------------------------------------------------------------


class TestRecordHumanFirstResponse:
    """Tests for recording the first human response after handover."""

    @pytest.mark.asyncio
    async def test_stamps_response_time(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        handover_time = datetime(2024, 6, 1, 10, 0, 0)
        response_time = datetime(2024, 6, 1, 10, 5, 0)  # 5 minutes later

        await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            handover_at=handover_time,
        )

        metric = await service.record_human_first_response(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            response_at=response_time,
        )

        assert metric is not None
        assert metric.first_human_response_at == response_time
        assert metric.response_seconds == pytest.approx(300.0)  # 5 * 60

    @pytest.mark.asyncio
    async def test_idempotent_second_call_does_not_overwrite(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        handover_time = datetime(2024, 6, 1, 10, 0, 0)
        first_response = datetime(2024, 6, 1, 10, 5, 0)
        second_response = datetime(2024, 6, 1, 10, 10, 0)

        await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            handover_at=handover_time,
        )
        await service.record_human_first_response(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            response_at=first_response,
        )
        metric = await service.record_human_first_response(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            response_at=second_response,
        )

        # Still shows original first response time
        assert metric is not None
        assert metric.first_human_response_at == first_response
        assert metric.response_seconds == pytest.approx(300.0)

    @pytest.mark.asyncio
    async def test_returns_none_when_no_open_handover(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        # No handover recorded — response should be None
        metric = await service.record_human_first_response(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
        )
        assert metric is None

    @pytest.mark.asyncio
    async def test_no_cross_tenant_leak(
        self,
        service: HandoverMetricsService,
        db_session: AsyncSession,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        """Response recording for another tenant must not touch our metric."""
        other_tenant = Business(name="Other Tenant")
        db_session.add(other_tenant)
        await db_session.flush()

        await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
        )

        # Record for a different tenant_id — should find nothing and return None
        result = await service.record_human_first_response(
            tenant_id=other_tenant.id,
            conversation_id=conversation.id,
        )
        assert result is None


# ---------------------------------------------------------------------------
# Test: record_resolution
# ---------------------------------------------------------------------------


class TestRecordResolution:
    """Tests for recording conversation resolution after handover."""

    @pytest.mark.asyncio
    async def test_stamps_resolution_time(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        handover_time = datetime(2024, 6, 1, 10, 0, 0)
        resolution_time = datetime(2024, 6, 1, 10, 20, 0)  # 20 minutes later

        await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            handover_at=handover_time,
        )

        metric = await service.record_resolution(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            resolved_at=resolution_time,
        )

        assert metric is not None
        assert metric.resolved_at == resolution_time
        assert metric.resolution_seconds == pytest.approx(1200.0)  # 20 * 60

    @pytest.mark.asyncio
    async def test_returns_none_when_no_open_handover(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        metric = await service.record_resolution(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
        )
        assert metric is None

    @pytest.mark.asyncio
    async def test_resolved_metric_not_updated_again(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        conversation: Conversation,
    ) -> None:
        """A resolved metric (resolved_at set) is excluded from open queries."""
        handover_time = datetime(2024, 6, 1, 10, 0, 0)
        resolution_time = datetime(2024, 6, 1, 10, 20, 0)

        await service.record_handover_event(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            handover_at=handover_time,
        )
        await service.record_resolution(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            resolved_at=resolution_time,
        )

        # Second call should find no open metric
        second = await service.record_resolution(
            tenant_id=tenant.id,
            conversation_id=conversation.id,
            resolved_at=datetime(2024, 6, 1, 11, 0, 0),
        )
        assert second is None


# ---------------------------------------------------------------------------
# Test: get_tenant_metrics
# ---------------------------------------------------------------------------


class TestGetTenantMetrics:
    """Tests for aggregate metrics computation."""

    @pytest.mark.asyncio
    async def test_zero_conversations_returns_zero_rate(
        self,
        service: HandoverMetricsService,
        tenant: Business,
    ) -> None:
        result = await service.get_tenant_metrics(tenant_id=tenant.id)
        assert isinstance(result, TenantHandoverMetrics)
        assert result.total_conversations == 0
        assert result.total_handovers == 0
        assert result.handover_rate == 0.0
        assert result.avg_response_seconds is None
        assert result.avg_resolution_seconds is None

    @pytest.mark.asyncio
    async def test_handover_rate_calculation(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        """With 4 conversations and 2 handovers the rate should be 0.5."""
        convs = []
        for i in range(4):
            c = Conversation(
                tenant_id=tenant.id,
                customer_phone_number=f"+2000000{i:04d}",
                status="active",
            )
            db_session.add(c)
            convs.append(c)
        await db_session.flush()

        # Record handovers for 2 of the 4 conversations
        for conv in convs[:2]:
            await service.record_handover_event(
                tenant_id=tenant.id,
                conversation_id=conv.id,
            )

        result = await service.get_tenant_metrics(tenant_id=tenant.id)
        assert result.total_conversations == 4
        assert result.total_handovers == 2
        assert result.handover_rate == pytest.approx(0.5)

    @pytest.mark.asyncio
    async def test_avg_response_seconds(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        """Average response time should be computed correctly."""
        handover_base = datetime(2024, 6, 1, 10, 0, 0)

        for i, response_delta_seconds in enumerate([60, 120, 180]):
            conv = Conversation(
                tenant_id=tenant.id,
                customer_phone_number=f"+3000000{i:04d}",
                status="waiting_for_human",
            )
            db_session.add(conv)
            await db_session.flush()

            await service.record_handover_event(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                handover_at=handover_base,
            )
            await service.record_human_first_response(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                response_at=handover_base + timedelta(seconds=response_delta_seconds),
            )

        result = await service.get_tenant_metrics(tenant_id=tenant.id)
        # Average of 60, 120, 180 = 120
        assert result.avg_response_seconds == pytest.approx(120.0)

    @pytest.mark.asyncio
    async def test_avg_resolution_seconds(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        """Average resolution time should be computed correctly."""
        handover_base = datetime(2024, 6, 1, 10, 0, 0)

        for i, resolution_delta_seconds in enumerate([300, 600]):
            conv = Conversation(
                tenant_id=tenant.id,
                customer_phone_number=f"+4000000{i:04d}",
                status="waiting_for_human",
            )
            db_session.add(conv)
            await db_session.flush()

            await service.record_handover_event(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                handover_at=handover_base,
            )
            await service.record_resolution(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                resolved_at=handover_base + timedelta(seconds=resolution_delta_seconds),
            )

        result = await service.get_tenant_metrics(tenant_id=tenant.id)
        # Average of 300, 600 = 450
        assert result.avg_resolution_seconds == pytest.approx(450.0)

    @pytest.mark.asyncio
    async def test_trigger_breakdown(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        """Breakdown should count each trigger_reason correctly."""
        reasons = [
            "explicit_request",
            "explicit_request",
            "low_confidence",
            "out_of_scope",
        ]
        for i, reason in enumerate(reasons):
            conv = Conversation(
                tenant_id=tenant.id,
                customer_phone_number=f"+5000000{i:04d}",
                status="waiting_for_human",
            )
            db_session.add(conv)
            await db_session.flush()
            await service.record_handover_event(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                trigger_reason=reason,
            )

        result = await service.get_tenant_metrics(tenant_id=tenant.id)
        assert result.trigger_breakdown.get("explicit_request") == 2
        assert result.trigger_breakdown.get("low_confidence") == 1
        assert result.trigger_breakdown.get("out_of_scope") == 1

    @pytest.mark.asyncio
    async def test_metrics_isolated_by_tenant(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        """Metrics for one tenant must not include data from another tenant."""
        other_tenant = Business(name="Other Business")
        db_session.add(other_tenant)
        await db_session.flush()

        # Conversation + handover for our tenant
        our_conv = Conversation(
            tenant_id=tenant.id,
            customer_phone_number="+6000000001",
            status="waiting_for_human",
        )
        # Conversation + handover for the other tenant
        other_conv = Conversation(
            tenant_id=other_tenant.id,
            customer_phone_number="+6000000002",
            status="waiting_for_human",
        )
        db_session.add(our_conv)
        db_session.add(other_conv)
        await db_session.flush()

        await service.record_handover_event(
            tenant_id=tenant.id, conversation_id=our_conv.id
        )
        await service.record_handover_event(
            tenant_id=other_tenant.id, conversation_id=other_conv.id
        )

        our_metrics = await service.get_tenant_metrics(tenant_id=tenant.id)
        other_metrics = await service.get_tenant_metrics(tenant_id=other_tenant.id)

        assert our_metrics.total_handovers == 1
        assert other_metrics.total_handovers == 1

    @pytest.mark.asyncio
    async def test_time_window_filter(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        """Only handovers within the since/until window should be counted."""
        t0 = datetime(2024, 1, 1, 0, 0, 0)
        t1 = datetime(2024, 3, 1, 0, 0, 0)

        for i, ts in enumerate([
            datetime(2024, 1, 15),  # within window
            datetime(2024, 2, 15),  # within window
            datetime(2024, 6, 15),  # outside window
        ]):
            conv = Conversation(
                tenant_id=tenant.id,
                customer_phone_number=f"+7000000{i:04d}",
                status="waiting_for_human",
            )
            db_session.add(conv)
            await db_session.flush()
            await service.record_handover_event(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                handover_at=ts,
            )

        result = await service.get_tenant_metrics(
            tenant_id=tenant.id,
            since=t0,
            until=t1,
        )
        assert result.total_handovers == 2


# ---------------------------------------------------------------------------
# Test: list_handover_metrics
# ---------------------------------------------------------------------------


class TestListHandoverMetrics:
    """Tests for paginated event listing."""

    @pytest.mark.asyncio
    async def test_returns_empty_list_when_no_events(
        self,
        service: HandoverMetricsService,
        tenant: Business,
    ) -> None:
        rows = await service.list_handover_metrics(tenant_id=tenant.id)
        assert rows == []

    @pytest.mark.asyncio
    async def test_returns_most_recent_first(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        timestamps = [
            datetime(2024, 1, 1),
            datetime(2024, 3, 1),
            datetime(2024, 6, 1),
        ]
        for i, ts in enumerate(timestamps):
            conv = Conversation(
                tenant_id=tenant.id,
                customer_phone_number=f"+8000000{i:04d}",
                status="waiting_for_human",
            )
            db_session.add(conv)
            await db_session.flush()
            await service.record_handover_event(
                tenant_id=tenant.id,
                conversation_id=conv.id,
                handover_at=ts,
            )

        rows = await service.list_handover_metrics(tenant_id=tenant.id)
        assert len(rows) == 3
        # Most recent first
        assert rows[0].handover_at > rows[1].handover_at
        assert rows[1].handover_at > rows[2].handover_at

    @pytest.mark.asyncio
    async def test_pagination(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        for i in range(5):
            conv = Conversation(
                tenant_id=tenant.id,
                customer_phone_number=f"+9000000{i:04d}",
                status="waiting_for_human",
            )
            db_session.add(conv)
            await db_session.flush()
            await service.record_handover_event(
                tenant_id=tenant.id, conversation_id=conv.id
            )

        page1 = await service.list_handover_metrics(tenant_id=tenant.id, limit=3, offset=0)
        page2 = await service.list_handover_metrics(tenant_id=tenant.id, limit=3, offset=3)

        assert len(page1) == 3
        assert len(page2) == 2
        # No overlap
        page1_ids = {m.id for m in page1}
        page2_ids = {m.id for m in page2}
        assert page1_ids.isdisjoint(page2_ids)

    @pytest.mark.asyncio
    async def test_tenant_isolation(
        self,
        service: HandoverMetricsService,
        tenant: Business,
        db_session: AsyncSession,
    ) -> None:
        other_tenant = Business(name="List Isolation Tenant")
        db_session.add(other_tenant)
        await db_session.flush()

        other_conv = Conversation(
            tenant_id=other_tenant.id,
            customer_phone_number="+0000099999",
            status="waiting_for_human",
        )
        db_session.add(other_conv)
        await db_session.flush()
        await service.record_handover_event(
            tenant_id=other_tenant.id, conversation_id=other_conv.id
        )

        # Our tenant should see nothing
        rows = await service.list_handover_metrics(tenant_id=tenant.id)
        assert rows == []
