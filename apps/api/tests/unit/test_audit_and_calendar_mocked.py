"""Unit tests for AuditService, GoogleCalendarClient, and HandoverMetricsService using mocks.

Tests the service methods that can be validated without a live database.

Requirements: 16.6, 7.1, 14.7, 20.1
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ── AuditService ─────────────────────────────────────────────────────────────


class TestAuditServiceMocked:
    """Unit tests for AuditService using mocked DB."""

    @pytest.fixture
    def db(self):
        session = AsyncMock()
        session.add = MagicMock()
        return session

    @pytest.fixture
    def service(self, db):
        from app.services.audit_service import AuditService
        return AuditService(db)

    # ── log_action ────────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_log_action_creates_entry(self, service, db):
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.log_action(
            action="CREATE",
            resource_type="lead",
            tenant_id=uuid.uuid4(),
        )

        db.add.assert_called_once()
        db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_log_action_uppercases_action(self, service, db):
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        added_obj = None
        def capture_add(obj):
            nonlocal added_obj
            added_obj = obj
        db.add = MagicMock(side_effect=capture_add)

        await service.log_action(
            action="create",
            resource_type="conversation",
        )

        assert added_obj is not None
        assert added_obj.action == "CREATE"

    @pytest.mark.asyncio
    async def test_log_action_with_all_fields(self, service, db):
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        added_obj = None
        def capture_add(obj):
            nonlocal added_obj
            added_obj = obj
        db.add = MagicMock(side_effect=capture_add)

        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()

        await service.log_action(
            action="UPDATE",
            resource_type="appointment",
            tenant_id=tenant_id,
            user_id=user_id,
            resource_id="appt-123",
            details={"field": "status", "new_value": "confirmed"},
            ip_address="1.2.3.4",
        )

        assert added_obj.action == "UPDATE"
        assert added_obj.resource_type == "appointment"
        assert added_obj.tenant_id == tenant_id
        assert added_obj.user_id == user_id
        assert added_obj.resource_id == "appt-123"
        assert added_obj.ip_address == "1.2.3.4"

    @pytest.mark.asyncio
    async def test_log_action_without_tenant_id(self, service, db):
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        added_obj = None
        def capture_add(obj):
            nonlocal added_obj
            added_obj = obj
        db.add = MagicMock(side_effect=capture_add)

        await service.log_action(action="LOGIN", resource_type="user")

        assert added_obj.tenant_id is None

    # ── list_logs ─────────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_list_logs_returns_list(self, service, db):
        from app.models.audit_log import AuditLog

        tenant_id = uuid.uuid4()
        logs = [AuditLog(id=uuid.uuid4(), action="CREATE", resource_type="lead") for _ in range(3)]
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = logs
        mock_result.scalars.return_value = mock_scalars
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.list_logs(tenant_id=tenant_id)
        assert len(result) == 3

    @pytest.mark.asyncio
    async def test_list_logs_with_all_filters(self, service, db):
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_result.scalars.return_value = mock_scalars
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.list_logs(
            tenant_id=uuid.uuid4(),
            action="DELETE",
            resource_type="appointment",
            resource_id="appt-123",
            user_id=uuid.uuid4(),
            from_date=datetime.now(timezone.utc) - timedelta(days=7),
            to_date=datetime.now(timezone.utc),
            limit=10,
            offset=5,
        )
        assert result == []

    # ── count_logs ────────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_count_logs_returns_count(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one.return_value = 42
        db.execute = AsyncMock(return_value=mock_result)

        count = await service.count_logs(tenant_id=uuid.uuid4())
        assert count == 42

    # ── cleanup_old_logs ─────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_cleanup_raises_on_zero_days(self, service):
        with pytest.raises(ValueError, match="retention_days must be a positive integer"):
            await service.cleanup_old_logs(retention_days=0)

    @pytest.mark.asyncio
    async def test_cleanup_raises_on_negative_days(self, service):
        with pytest.raises(ValueError, match="retention_days must be a positive integer"):
            await service.cleanup_old_logs(retention_days=-1)

    @pytest.mark.asyncio
    async def test_cleanup_returns_deleted_count(self, service, db):
        mock_result = MagicMock()
        mock_result.rowcount = 5
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()

        count = await service.cleanup_old_logs(retention_days=30)
        assert count == 5

    @pytest.mark.asyncio
    async def test_cleanup_with_tenant_id(self, service, db):
        mock_result = MagicMock()
        mock_result.rowcount = 0
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()

        count = await service.cleanup_old_logs(
            retention_days=7, tenant_id=uuid.uuid4()
        )
        assert count == 0
        db.commit.assert_called_once()


# ── GoogleCalendarClient.get_authorization_url ───────────────────────────────


class TestGoogleCalendarAuthorizationUrl:
    """Tests for the OAuth URL generation (no HTTP call needed)."""

    @pytest.fixture
    def client(self):
        from app.services.calendar.google_client import GoogleCalendarClient
        db = AsyncMock()
        return GoogleCalendarClient(db)

    def test_get_authorization_url_contains_client_id(self, client):
        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "test-client-id"
            mock_settings.GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar"

            biz_id = uuid.uuid4()
            url = client.get_authorization_url(biz_id, "http://localhost/callback")

        assert "test-client-id" in url

    def test_get_authorization_url_contains_redirect_uri(self, client):
        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "test-client-id"
            mock_settings.GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar"

            biz_id = uuid.uuid4()
            redirect = "http://localhost/callback"
            url = client.get_authorization_url(biz_id, redirect)

        assert "callback" in url

    def test_get_authorization_url_contains_business_id_in_state(self, client):
        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "test-client-id"
            mock_settings.GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar"

            biz_id = uuid.uuid4()
            url = client.get_authorization_url(biz_id, "http://localhost/callback")

        assert str(biz_id) in url

    def test_get_authorization_url_starts_with_google_auth(self, client):
        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "test-client-id"
            mock_settings.GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar"

            biz_id = uuid.uuid4()
            url = client.get_authorization_url(biz_id, "http://localhost/callback")

        assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth")


# ── HandoverMetricsService unit tests ────────────────────────────────────────


class TestHandoverMetricsServiceMocked:
    """Unit tests for HandoverMetricsService using mocked DB."""

    @pytest.fixture
    def db(self):
        session = AsyncMock()
        session.add = MagicMock()
        return session

    @pytest.fixture
    def service(self, db):
        from app.services.handover_metrics_service import HandoverMetricsService
        return HandoverMetricsService(db)

    @pytest.mark.asyncio
    async def test_record_handover_event_creates_metric(self, service, db):
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        with patch("app.services.handover_metrics_service.record_handover_counter"):
            await service.record_handover_event(
                tenant_id=uuid.uuid4(),
                conversation_id=uuid.uuid4(),
                trigger_reason="explicit_request",
            )

        db.add.assert_called_once()
        db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_record_handover_event_sanitizes_invalid_trigger_reason(self, service, db):
        """Invalid trigger_reason should be sanitized to 'other'."""
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        added_obj = None
        def capture_add(obj):
            nonlocal added_obj
            added_obj = obj
        db.add = MagicMock(side_effect=capture_add)

        with patch("app.services.handover_metrics_service.record_handover_counter"):
            await service.record_handover_event(
                tenant_id=uuid.uuid4(),
                conversation_id=uuid.uuid4(),
                trigger_reason="custom_trigger",  # invalid
            )

        assert added_obj.trigger_reason == "other"

    @pytest.mark.asyncio
    async def test_record_human_first_response_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.record_human_first_response(
            conversation_id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_record_resolution_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.record_resolution(
            conversation_id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_list_handover_metrics_returns_list(self, service, db):
        from app.models.handover_metric import HandoverMetric

        events = [
            HandoverMetric(id=uuid.uuid4(), trigger_reason="explicit_request")
            for _ in range(2)
        ]
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = events
        mock_result.scalars.return_value = mock_scalars
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.list_handover_metrics(
            tenant_id=uuid.uuid4(), limit=10, offset=0
        )
        assert len(result) == 2
