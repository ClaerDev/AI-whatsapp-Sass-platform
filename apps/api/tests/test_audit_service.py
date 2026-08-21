"""Unit tests for the audit logging service (AuditService) and middleware helpers.

Tests cover:
- Writing audit log entries via log_action
- Listing and counting audit log entries with tenant isolation
- Filtering by action, resource_type, resource_id, user_id, date range
- Retention policy cleanup (cleanup_old_logs)
- AuditMiddleware helper functions (_parse_resource, _extract_jwt_claims, _get_client_ip)

Requirements: 16.6, 20.1
"""

import base64
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.business import Business
from app.services.audit_service import (
    ACTION_CREATE,
    ACTION_DELETE,
    ACTION_LOGIN,
    ACTION_UPDATE,
    AuditService,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def business(db_session: AsyncSession) -> Business:
    biz = Business(name="Audit Test Business", whatsapp_phone_number="+10000000001")
    db_session.add(biz)
    await db_session.commit()
    await db_session.refresh(biz)
    return biz


@pytest_asyncio.fixture
async def other_business(db_session: AsyncSession) -> Business:
    biz = Business(name="Other Business", whatsapp_phone_number="+10000000002")
    db_session.add(biz)
    await db_session.commit()
    await db_session.refresh(biz)
    return biz


@pytest.fixture
def audit_service(db_session: AsyncSession) -> AuditService:
    return AuditService(db_session)


@pytest.fixture
def tenant_id(business: Business) -> uuid.UUID:
    return business.id


@pytest.fixture
def other_tenant_id(other_business: Business) -> uuid.UUID:
    return other_business.id


@pytest.fixture
def user_id() -> uuid.UUID:
    return uuid.uuid4()


# ---------------------------------------------------------------------------
# AuditService.log_action
# ---------------------------------------------------------------------------


class TestLogAction:
    """Tests for AuditService.log_action."""

    async def test_log_action_creates_entry(
        self,
        audit_service: AuditService,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ):
        """log_action persists a complete audit entry and returns it."""
        entry = await audit_service.log_action(
            action=ACTION_CREATE,
            resource_type="lead",
            tenant_id=tenant_id,
            user_id=user_id,
            resource_id="res-123",
            details={"path": "/api/v1/leads"},
            ip_address="10.0.0.1",
        )

        assert entry.id is not None
        assert entry.tenant_id == tenant_id
        assert entry.user_id == user_id
        assert entry.action == "CREATE"
        assert entry.resource_type == "lead"
        assert entry.resource_id == "res-123"
        assert entry.details == {"path": "/api/v1/leads"}
        assert entry.ip_address == "10.0.0.1"
        assert isinstance(entry.created_at, datetime)

    async def test_log_action_normalises_action_to_uppercase(
        self,
        audit_service: AuditService,
        tenant_id: uuid.UUID,
    ):
        """action string is uppercased regardless of caller's casing."""
        entry = await audit_service.log_action(
            action="create",
            resource_type="conversation",
            tenant_id=tenant_id,
        )
        assert entry.action == "CREATE"

    async def test_log_action_nullable_tenant(self, audit_service: AuditService):
        """tenant_id may be None for system-level operations."""
        entry = await audit_service.log_action(
            action=ACTION_LOGIN,
            resource_type="auth",
        )
        assert entry.tenant_id is None
        assert entry.user_id is None

    async def test_log_action_resource_id_converted_to_str(
        self,
        audit_service: AuditService,
        tenant_id: uuid.UUID,
    ):
        """UUID resource_id is stored as string."""
        rid = uuid.uuid4()
        entry = await audit_service.log_action(
            action=ACTION_UPDATE,
            resource_type="appointment",
            tenant_id=tenant_id,
            resource_id=rid,
        )
        assert entry.resource_id == str(rid)


# ---------------------------------------------------------------------------
# AuditService.list_logs — tenant isolation
# ---------------------------------------------------------------------------


class TestListLogsIsolation:
    """Verify that list_logs never leaks cross-tenant data."""

    async def test_list_logs_only_returns_own_tenant(
        self,
        audit_service: AuditService,
        tenant_id: uuid.UUID,
        other_tenant_id: uuid.UUID,
    ):
        """Entries created for another tenant are invisible."""
        # Create entries for both tenants
        await audit_service.log_action(
            action=ACTION_CREATE, resource_type="lead", tenant_id=tenant_id
        )
        await audit_service.log_action(
            action=ACTION_DELETE, resource_type="lead", tenant_id=other_tenant_id
        )

        logs = await audit_service.list_logs(tenant_id=tenant_id)

        assert all(entry.tenant_id == tenant_id for entry in logs)
        assert len(logs) >= 1

    async def test_list_logs_empty_for_tenant_with_no_entries(
        self,
        audit_service: AuditService,
    ):
        """Returns empty list when tenant has no audit events."""
        fresh_tenant = uuid.uuid4()
        logs = await audit_service.list_logs(tenant_id=fresh_tenant)
        assert logs == []


# ---------------------------------------------------------------------------
# AuditService.list_logs — filtering
# ---------------------------------------------------------------------------


class TestListLogsFiltering:
    """Tests for optional filter parameters in list_logs."""

    @pytest_asyncio.fixture(autouse=True)
    async def seed_entries(
        self,
        audit_service: AuditService,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ):
        """Seed a consistent set of audit entries for filtering tests."""
        self._user_id = user_id
        await audit_service.log_action(
            action=ACTION_CREATE,
            resource_type="lead",
            resource_id="lead-1",
            tenant_id=tenant_id,
            user_id=user_id,
        )
        await audit_service.log_action(
            action=ACTION_UPDATE,
            resource_type="lead",
            resource_id="lead-1",
            tenant_id=tenant_id,
        )
        await audit_service.log_action(
            action=ACTION_CREATE,
            resource_type="appointment",
            resource_id="appt-1",
            tenant_id=tenant_id,
        )

    async def test_filter_by_action(
        self, audit_service: AuditService, tenant_id: uuid.UUID
    ):
        logs = await audit_service.list_logs(tenant_id=tenant_id, action="CREATE")
        assert all(e.action == "CREATE" for e in logs)
        assert len(logs) >= 2

    async def test_filter_by_resource_type(
        self, audit_service: AuditService, tenant_id: uuid.UUID
    ):
        logs = await audit_service.list_logs(
            tenant_id=tenant_id, resource_type="lead"
        )
        assert all(e.resource_type == "lead" for e in logs)
        assert len(logs) >= 2

    async def test_filter_by_resource_id(
        self, audit_service: AuditService, tenant_id: uuid.UUID
    ):
        logs = await audit_service.list_logs(
            tenant_id=tenant_id, resource_id="appt-1"
        )
        assert all(e.resource_id == "appt-1" for e in logs)
        assert len(logs) >= 1

    async def test_filter_by_user_id(
        self, audit_service: AuditService, tenant_id: uuid.UUID, user_id: uuid.UUID
    ):
        logs = await audit_service.list_logs(
            tenant_id=tenant_id, user_id=user_id
        )
        assert all(e.user_id == user_id for e in logs)

    async def test_filter_by_date_range(
        self, audit_service: AuditService, tenant_id: uuid.UUID
    ):
        future = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
        logs = await audit_service.list_logs(tenant_id=tenant_id, to_date=future)
        assert len(logs) >= 3

        past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
        future_only = await audit_service.list_logs(
            tenant_id=tenant_id, from_date=future
        )
        assert future_only == []

    async def test_pagination(
        self, audit_service: AuditService, tenant_id: uuid.UUID
    ):
        first_page = await audit_service.list_logs(
            tenant_id=tenant_id, limit=2, offset=0
        )
        second_page = await audit_service.list_logs(
            tenant_id=tenant_id, limit=2, offset=2
        )
        assert len(first_page) <= 2

        first_ids = {e.id for e in first_page}
        second_ids = {e.id for e in second_page}
        assert first_ids.isdisjoint(second_ids)

    async def test_ordering_newest_first(
        self, audit_service: AuditService, tenant_id: uuid.UUID
    ):
        logs = await audit_service.list_logs(tenant_id=tenant_id)
        timestamps = [e.created_at for e in logs]
        assert timestamps == sorted(timestamps, reverse=True)


# ---------------------------------------------------------------------------
# AuditService.count_logs
# ---------------------------------------------------------------------------


class TestCountLogs:
    async def test_count_matches_list_len(
        self, audit_service: AuditService, tenant_id: uuid.UUID
    ):
        """count_logs returns the same number as len(list_logs) for same filters."""
        for i in range(3):
            await audit_service.log_action(
                action=ACTION_CREATE,
                resource_type="message",
                tenant_id=tenant_id,
                resource_id=f"msg-{i}",
            )

        total = await audit_service.count_logs(
            tenant_id=tenant_id, action="CREATE", resource_type="message"
        )
        logs = await audit_service.list_logs(
            tenant_id=tenant_id, action="CREATE", resource_type="message"
        )
        assert total == len(logs)


# ---------------------------------------------------------------------------
# AuditService.cleanup_old_logs
# ---------------------------------------------------------------------------


class TestCleanupOldLogs:
    async def test_cleanup_removes_old_entries(
        self,
        audit_service: AuditService,
        tenant_id: uuid.UUID,
        db_session: AsyncSession,
    ):
        """Entries older than retention_days are deleted."""
        # Manually insert an old entry bypassing log_action
        old_entry = AuditLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            action="CREATE",
            resource_type="lead",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=100),
        )
        db_session.add(old_entry)
        await db_session.commit()

        # Also create a fresh entry
        await audit_service.log_action(
            action=ACTION_UPDATE,
            resource_type="lead",
            tenant_id=tenant_id,
        )

        deleted = await audit_service.cleanup_old_logs(retention_days=90)
        assert deleted >= 1

        # Fresh entry should still exist
        remaining = await audit_service.list_logs(tenant_id=tenant_id)
        old_ids = {old_entry.id}
        for entry in remaining:
            assert entry.id not in old_ids

    async def test_cleanup_respects_retention_threshold(
        self,
        audit_service: AuditService,
        tenant_id: uuid.UUID,
        db_session: AsyncSession,
    ):
        """Entries within the retention window are NOT deleted."""
        recent_entry = AuditLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            action="READ",
            resource_type="conversation",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=10),
        )
        db_session.add(recent_entry)
        await db_session.commit()

        deleted = await audit_service.cleanup_old_logs(retention_days=90)

        # Recent entry still accessible
        remaining = await audit_service.list_logs(tenant_id=tenant_id)
        remaining_ids = {e.id for e in remaining}
        assert recent_entry.id in remaining_ids

    async def test_cleanup_raises_on_invalid_retention_days(
        self, audit_service: AuditService
    ):
        with pytest.raises(ValueError, match="positive integer"):
            await audit_service.cleanup_old_logs(retention_days=0)

        with pytest.raises(ValueError, match="positive integer"):
            await audit_service.cleanup_old_logs(retention_days=-5)

    async def test_cleanup_scoped_to_tenant(
        self,
        audit_service: AuditService,
        tenant_id: uuid.UUID,
        other_tenant_id: uuid.UUID,
        db_session: AsyncSession,
    ):
        """cleanup_old_logs with tenant_id only deletes that tenant's old entries."""
        old_mine = AuditLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            action="DELETE",
            resource_type="lead",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=200),
        )
        old_theirs = AuditLog(
            id=uuid.uuid4(),
            tenant_id=other_tenant_id,
            action="DELETE",
            resource_type="lead",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=200),
        )
        db_session.add_all([old_mine, old_theirs])
        await db_session.commit()

        deleted = await audit_service.cleanup_old_logs(
            retention_days=90, tenant_id=tenant_id
        )
        assert deleted >= 1

        # Other tenant's old entry must not be touched
        other_logs = await audit_service.list_logs(tenant_id=other_tenant_id)
        other_ids = {e.id for e in other_logs}
        assert old_theirs.id in other_ids


# ---------------------------------------------------------------------------
# AuditMiddleware helper functions (pure unit tests — no DB needed)
# ---------------------------------------------------------------------------


class TestParseResource:
    """Tests for _parse_resource path parser."""

    def test_collection_path(self):
        from app.core.audit_middleware import _parse_resource

        rt, rid = _parse_resource("/api/v1/leads")
        assert rt == "lead"
        assert rid is None

    def test_resource_with_id(self):
        from app.core.audit_middleware import _parse_resource

        rt, rid = _parse_resource("/api/v1/leads/abc-123")
        assert rt == "lead"
        assert rid == "abc-123"

    def test_nested_resource(self):
        from app.core.audit_middleware import _parse_resource

        rt, rid = _parse_resource("/api/v1/conversations/xyz/messages")
        assert rt == "conversation"
        assert rid == "xyz"

    def test_hyphenated_segment(self):
        from app.core.audit_middleware import _parse_resource

        rt, rid = _parse_resource("/api/v1/audit-logs")
        assert rt == "audit_log"
        assert rid is None

    def test_auth_login(self):
        from app.core.audit_middleware import _parse_resource

        rt, rid = _parse_resource("/api/v1/auth/login")
        assert rt == "auth"
        # "login" is treated as a resource_id here (second path segment)
        assert rid == "login"

    def test_unknown_path(self):
        from app.core.audit_middleware import _parse_resource

        rt, rid = _parse_resource("/")
        assert rt == "unknown"
        assert rid is None


class TestExtractJwtClaims:
    """Tests for _extract_jwt_claims JWT helper."""

    def _make_bearer(self, payload: dict) -> str:
        header = base64.urlsafe_b64encode(
            json.dumps({"alg": "HS256", "typ": "JWT"}).encode()
        ).rstrip(b"=").decode()
        body = base64.urlsafe_b64encode(
            json.dumps(payload).encode()
        ).rstrip(b"=").decode()
        return f"Bearer {header}.{body}.fake-sig"

    def test_extracts_tenant_and_user(self):
        from app.core.audit_middleware import _extract_jwt_claims

        tid = str(uuid.uuid4())
        uid = str(uuid.uuid4())
        token = self._make_bearer({"tenant_id": tid, "sub": uid})
        t, u = _extract_jwt_claims(token)
        assert t == tid
        assert u == uid

    def test_missing_auth_header(self):
        from app.core.audit_middleware import _extract_jwt_claims

        t, u = _extract_jwt_claims("")
        assert t == ""
        assert u == ""

    def test_non_bearer_token(self):
        from app.core.audit_middleware import _extract_jwt_claims

        t, u = _extract_jwt_claims("Basic dXNlcjpwYXNz")
        assert t == ""
        assert u == ""

    def test_malformed_jwt(self):
        from app.core.audit_middleware import _extract_jwt_claims

        t, u = _extract_jwt_claims("Bearer notajwt")
        assert t == ""
        assert u == ""


class TestGetClientIp:
    """Tests for _get_client_ip helper."""

    def test_uses_x_forwarded_for(self):
        from app.core.audit_middleware import _get_client_ip

        request = MagicMock()
        request.headers = {"X-Forwarded-For": "1.2.3.4, 10.0.0.1"}
        request.client = None
        assert _get_client_ip(request) == "1.2.3.4"

    def test_falls_back_to_client_host(self):
        from app.core.audit_middleware import _get_client_ip

        request = MagicMock()
        request.headers = {}
        request.client = MagicMock()
        request.client.host = "192.168.1.1"
        assert _get_client_ip(request) == "192.168.1.1"

    def test_returns_none_when_no_client(self):
        from app.core.audit_middleware import _get_client_ip

        request = MagicMock()
        request.headers = {}
        request.client = None
        assert _get_client_ip(request) is None
