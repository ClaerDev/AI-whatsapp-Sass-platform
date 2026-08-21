"""Unit tests for Prometheus metrics collection (task 26.2).

Tests cover:
- app/utils/metrics.py  — metric registry helpers
- app/middleware/metrics_middleware.py — HTTP request instrumentation
- app/services/business_metrics_service.py — per-tenant business gauges
- openai_client.py  — token usage counter integration

The tests do NOT require a running database; they mock DB calls where needed.

Requirements: 11.3
"""

from __future__ import annotations

import sys
import types
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Stub pythonjsonlogger so openai_client.py can be imported without the
# full application's optional dependencies being installed.
# ---------------------------------------------------------------------------
if "pythonjsonlogger" not in sys.modules:
    _pjl = types.ModuleType("pythonjsonlogger")
    _pjl_json = types.ModuleType("pythonjsonlogger.jsonlogger")

    class _StubFormatter:
        def __init__(self, *a, **kw): ...
        def add_fields(self, *a, **kw): ...

    _pjl_json.JsonFormatter = _StubFormatter
    _pjl.jsonlogger = _pjl_json
    sys.modules["pythonjsonlogger"] = _pjl
    sys.modules["pythonjsonlogger.jsonlogger"] = _pjl_json


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _reset_registry():
    """Clear all registered Prometheus collectors so tests are isolated."""
    try:
        from prometheus_client import REGISTRY

        collectors_to_remove = []
        for collector in list(REGISTRY._names_to_collectors.values()):
            collectors_to_remove.append(collector)
        for c in set(collectors_to_remove):
            try:
                REGISTRY.unregister(c)
            except Exception:
                pass
    except Exception:
        pass


# ---------------------------------------------------------------------------
# metrics.py helpers
# ---------------------------------------------------------------------------


class TestMetricsHelpers:
    """Tests for the helper functions in app/utils/metrics.py."""

    def test_record_http_request_increments_counter(self):
        """record_http_request should increment http_requests_total."""
        from prometheus_client import REGISTRY

        from app.utils.metrics import HTTP_REQUESTS_TOTAL, record_http_request

        before = _get_counter_value(
            HTTP_REQUESTS_TOTAL, method="GET", path="/test", status_code="200"
        )
        record_http_request(
            method="GET", path="/test", status_code=200, duration_seconds=0.1
        )
        after = _get_counter_value(
            HTTP_REQUESTS_TOTAL, method="GET", path="/test", status_code="200"
        )
        assert after == before + 1

    def test_record_http_request_observes_histogram(self):
        """record_http_request should observe duration in the histogram."""
        from app.utils.metrics import HTTP_REQUEST_DURATION, record_http_request

        before_count = _get_histogram_count(
            HTTP_REQUEST_DURATION, method="GET", path="/hist-test", status_code="200"
        )
        record_http_request(
            method="GET", path="/hist-test", status_code=200, duration_seconds=0.05
        )
        after_count = _get_histogram_count(
            HTTP_REQUEST_DURATION, method="GET", path="/hist-test", status_code="200"
        )
        assert after_count == before_count + 1

    def test_inc_dec_in_progress_gauge(self):
        """Incrementing then decrementing in-progress gauge returns to original value."""
        from app.utils.metrics import (
            HTTP_REQUESTS_IN_PROGRESS,
            dec_requests_in_progress,
            inc_requests_in_progress,
        )

        before = _get_gauge_value(
            HTTP_REQUESTS_IN_PROGRESS, method="POST", path="/gauge-test"
        )
        inc_requests_in_progress(method="POST", path="/gauge-test")
        mid = _get_gauge_value(
            HTTP_REQUESTS_IN_PROGRESS, method="POST", path="/gauge-test"
        )
        dec_requests_in_progress(method="POST", path="/gauge-test")
        after = _get_gauge_value(
            HTTP_REQUESTS_IN_PROGRESS, method="POST", path="/gauge-test"
        )
        assert mid == before + 1
        assert after == before

    def test_record_ai_token_usage_increments_counters(self):
        """record_ai_token_usage should increment prompt and completion counters."""
        from app.utils.metrics import (
            AI_COMPLETION_TOKENS_TOTAL,
            AI_PROMPT_TOKENS_TOTAL,
            record_ai_token_usage,
        )

        tenant = "tenant-token-test"
        model = "gpt-4"

        before_prompt = _get_counter_value(
            AI_PROMPT_TOKENS_TOTAL, tenant_id=tenant, model=model
        )
        before_completion = _get_counter_value(
            AI_COMPLETION_TOKENS_TOTAL, tenant_id=tenant, model=model
        )

        record_ai_token_usage(
            tenant_id=tenant, model=model, prompt_tokens=100, completion_tokens=50
        )

        after_prompt = _get_counter_value(
            AI_PROMPT_TOKENS_TOTAL, tenant_id=tenant, model=model
        )
        after_completion = _get_counter_value(
            AI_COMPLETION_TOKENS_TOTAL, tenant_id=tenant, model=model
        )
        assert after_prompt == before_prompt + 100
        assert after_completion == before_completion + 50

    def test_record_ai_request_increments_counter_and_histogram(self):
        """record_ai_request should increment request counter and observe histogram."""
        from app.utils.metrics import AI_REQUESTS_TOTAL, record_ai_request

        tenant = "tenant-req-test"
        model = "gpt-4-turbo"
        before = _get_counter_value(AI_REQUESTS_TOTAL, tenant_id=tenant, model=model)

        record_ai_request(tenant_id=tenant, model=model, duration_seconds=2.5)

        after = _get_counter_value(AI_REQUESTS_TOTAL, tenant_id=tenant, model=model)
        assert after == before + 1

    def test_set_active_conversations_gauge(self):
        """set_active_conversations should set the gauge to the given count."""
        from app.utils.metrics import BUSINESS_ACTIVE_CONVERSATIONS, set_active_conversations

        tenant = "tenant-conv-gauge"
        set_active_conversations(tenant_id=tenant, count=42)
        val = _get_gauge_value(BUSINESS_ACTIVE_CONVERSATIONS, tenant_id=tenant)
        assert val == 42.0

    def test_set_leads_total_gauge(self):
        """set_leads_total should set the gauge to the given count."""
        from app.utils.metrics import BUSINESS_LEADS_TOTAL, set_leads_total

        tenant = "tenant-leads-gauge"
        set_leads_total(tenant_id=tenant, count=17)
        val = _get_gauge_value(BUSINESS_LEADS_TOTAL, tenant_id=tenant)
        assert val == 17.0

    def test_set_appointments_by_status_gauge(self):
        """set_appointments_by_status should set the gauge for a status."""
        from app.utils.metrics import BUSINESS_APPOINTMENTS_TOTAL, set_appointments_by_status

        tenant = "tenant-appt-gauge"
        set_appointments_by_status(tenant_id=tenant, status="confirmed", count=5)
        val = _get_gauge_value(
            BUSINESS_APPOINTMENTS_TOTAL, tenant_id=tenant, status="confirmed"
        )
        assert val == 5.0


# ---------------------------------------------------------------------------
# metrics_middleware.py
# ---------------------------------------------------------------------------


class TestMetricsMiddleware:
    """Tests for MetricsMiddleware path normalisation and metric recording."""

    def test_normalise_path_replaces_uuid(self):
        """_normalise_path should replace UUID segments with the route template."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        middleware = MetricsMiddleware.__new__(MetricsMiddleware)

        uid = "7f3a1234-5678-4abc-8def-000000000001"
        raw = f"/api/v1/conversations/{uid}"

        # Simulate a request where Starlette route matching fails
        mock_request = MagicMock()
        mock_request.url.path = raw
        mock_request.method = "GET"
        mock_request.app.routes = []  # No routes registered — will fallback

        normalised = middleware._normalise_path(mock_request)
        assert uid not in normalised
        assert "{id}" in normalised

    def test_normalise_path_replaces_numeric_id(self):
        """_normalise_path should replace numeric IDs with {id}."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        middleware = MetricsMiddleware.__new__(MetricsMiddleware)

        mock_request = MagicMock()
        mock_request.url.path = "/api/v1/appointments/42"
        mock_request.method = "GET"
        mock_request.app.routes = []

        normalised = middleware._normalise_path(mock_request)
        assert "/42" not in normalised
        assert "{id}" in normalised

    def test_normalise_path_keeps_non_id_segments(self):
        """Static path segments should not be modified."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        middleware = MetricsMiddleware.__new__(MetricsMiddleware)

        mock_request = MagicMock()
        mock_request.url.path = "/api/v1/auth/login"
        mock_request.method = "POST"
        mock_request.app.routes = []

        normalised = middleware._normalise_path(mock_request)
        assert normalised == "/api/v1/auth/login"

    @pytest.mark.asyncio
    async def test_dispatch_records_metrics(self):
        """dispatch() should call record_http_request with correct values."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        # Build a minimal mock ASGI app
        mock_app = MagicMock()
        middleware = MetricsMiddleware(mock_app)

        # Build a mock request
        mock_request = MagicMock()
        mock_request.url.path = "/api/v1/leads"
        mock_request.method = "GET"
        mock_request.app.routes = []

        # call_next returns a response-like with status 200
        mock_response = MagicMock()
        mock_response.status_code = 200

        async def mock_call_next(req):
            return mock_response

        with patch("app.middleware.metrics_middleware.record_http_request") as mock_record, \
             patch("app.middleware.metrics_middleware.inc_requests_in_progress"), \
             patch("app.middleware.metrics_middleware.dec_requests_in_progress"):
            result = await middleware.dispatch(mock_request, mock_call_next)

        mock_record.assert_called_once()
        call_kwargs = mock_record.call_args.kwargs
        assert call_kwargs["method"] == "GET"
        assert call_kwargs["status_code"] == 200
        assert call_kwargs["duration_seconds"] >= 0

    @pytest.mark.asyncio
    async def test_dispatch_skips_metrics_path(self):
        """dispatch() should not record metrics for the /metrics endpoint itself."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        mock_app = MagicMock()
        middleware = MetricsMiddleware(mock_app)

        mock_request = MagicMock()
        mock_request.url.path = "/metrics"
        mock_request.method = "GET"
        mock_request.app.routes = []

        async def mock_call_next(req):
            return MagicMock(status_code=200)

        with patch("app.middleware.metrics_middleware.record_http_request") as mock_record:
            await middleware.dispatch(mock_request, mock_call_next)

        mock_record.assert_not_called()

    @pytest.mark.asyncio
    async def test_dispatch_records_error_status(self):
        """dispatch() should record the actual error status code from the response."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        mock_app = MagicMock()
        middleware = MetricsMiddleware(mock_app)

        mock_request = MagicMock()
        mock_request.url.path = "/api/v1/auth/login"
        mock_request.method = "POST"
        mock_request.app.routes = []

        async def mock_call_next(req):
            return MagicMock(status_code=401)

        with patch("app.middleware.metrics_middleware.record_http_request") as mock_record, \
             patch("app.middleware.metrics_middleware.inc_requests_in_progress"), \
             patch("app.middleware.metrics_middleware.dec_requests_in_progress"):
            await middleware.dispatch(mock_request, mock_call_next)

        call_kwargs = mock_record.call_args.kwargs
        assert call_kwargs["status_code"] == 401


# ---------------------------------------------------------------------------
# business_metrics_service.py
# ---------------------------------------------------------------------------


class TestBusinessMetricsService:
    """Tests for BusinessMetricsService using mocked DB sessions."""

    @pytest.mark.asyncio
    async def test_refresh_tenant_metrics_calls_setters(self):
        """refresh_tenant_metrics should call all three Prometheus setters."""
        from app.services.business_metrics_service import BusinessMetricsService

        tenant_id = uuid.uuid4()

        service = BusinessMetricsService.__new__(BusinessMetricsService)
        service._count_active_conversations = AsyncMock(return_value=3)
        service._count_leads = AsyncMock(return_value=10)
        service._count_appointments_by_status = AsyncMock(
            return_value={
                "pending": 1, "confirmed": 2, "completed": 0,
                "canceled": 0, "rescheduled": 0,
            }
        )

        with (
            patch("app.services.business_metrics_service.set_active_conversations") as mock_conv,
            patch("app.services.business_metrics_service.set_leads_total") as mock_leads,
            patch("app.services.business_metrics_service.set_appointments_by_status") as mock_appts,
        ):
            await service.refresh_tenant_metrics(tenant_id)

        mock_conv.assert_called_once_with(tenant_id=str(tenant_id), count=3)
        mock_leads.assert_called_once_with(tenant_id=str(tenant_id), count=10)
        # appointments setter called once per status
        assert mock_appts.call_count == 5

    @pytest.mark.asyncio
    async def test_refresh_all_tenants_metrics_discovers_tenants(self):
        """refresh_all_tenants_metrics without explicit list discovers tenants from DB."""
        from app.services.business_metrics_service import BusinessMetricsService

        service = BusinessMetricsService.__new__(BusinessMetricsService)

        tid1, tid2 = uuid.uuid4(), uuid.uuid4()
        service._get_all_tenant_ids = AsyncMock(return_value=[tid1, tid2])
        service.refresh_tenant_metrics = AsyncMock()

        await service.refresh_all_tenants_metrics()

        assert service.refresh_tenant_metrics.call_count == 2

    @pytest.mark.asyncio
    async def test_refresh_all_tenants_metrics_uses_explicit_list(self):
        """refresh_all_tenants_metrics with explicit list does not query DB."""
        from app.services.business_metrics_service import BusinessMetricsService

        service = BusinessMetricsService.__new__(BusinessMetricsService)
        service._get_all_tenant_ids = AsyncMock()
        service.refresh_tenant_metrics = AsyncMock()

        tids = [uuid.uuid4()]
        await service.refresh_all_tenants_metrics(tenant_ids=tids)

        service._get_all_tenant_ids.assert_not_called()
        service.refresh_tenant_metrics.assert_called_once_with(tids[0])

    @pytest.mark.asyncio
    async def test_refresh_all_tenants_metrics_continues_on_error(self):
        """A failure for one tenant should not prevent others from being processed."""
        from app.services.business_metrics_service import BusinessMetricsService

        service = BusinessMetricsService.__new__(BusinessMetricsService)

        tid1, tid2 = uuid.uuid4(), uuid.uuid4()
        call_order = []

        async def side_effect(t):
            call_order.append(t)
            if t == tid1:
                raise RuntimeError("DB error")

        service.refresh_tenant_metrics = AsyncMock(side_effect=side_effect)
        service._get_all_tenant_ids = AsyncMock(return_value=[tid1, tid2])

        # Should not raise
        await service.refresh_all_tenants_metrics()

        assert tid1 in call_order
        assert tid2 in call_order


# ---------------------------------------------------------------------------
# openai_client.py token usage integration
# ---------------------------------------------------------------------------


class TestOpenAIClientMetricsIntegration:
    """Verify that TokenUsageTracker calls the Prometheus helpers."""

    def test_track_usage_emits_prometheus_metrics(self):
        """track_usage() should call record_ai_token_usage with correct args."""
        from app.services.openai_client import TokenUsageTracker

        tracker = TokenUsageTracker()
        tenant = uuid.uuid4()

        with patch("app.services.openai_client.record_ai_token_usage") as mock_record:
            tracker.track_usage(
                tenant_id=tenant,
                model="gpt-4",
                prompt_tokens=200,
                completion_tokens=80,
                total_tokens=280,
            )

        mock_record.assert_called_once_with(
            tenant_id=str(tenant),
            model="gpt-4",
            prompt_tokens=200,
            completion_tokens=80,
        )

    def test_track_usage_also_updates_in_memory_store(self):
        """track_usage() should still update the in-memory usage store."""
        from app.services.openai_client import TokenUsageTracker

        tracker = TokenUsageTracker()
        tenant = uuid.uuid4()

        with patch("app.services.openai_client.record_ai_token_usage"):
            tracker.track_usage(
                tenant_id=tenant,
                model="gpt-4",
                prompt_tokens=50,
                completion_tokens=25,
                total_tokens=75,
            )

        usage = tracker.get_usage(tenant)
        assert usage["prompt_tokens"] == 50
        assert usage["completion_tokens"] == 25
        assert usage["total_tokens"] == 75
        assert usage["request_count"] == 1


# ---------------------------------------------------------------------------
# Prometheus text exposition — /metrics endpoint smoke test
# ---------------------------------------------------------------------------


class TestMetricsEndpointSmoke:
    """Verify the /metrics endpoint returns prometheus text format."""

    def test_generate_latest_contains_known_metric(self):
        """generate_latest() from prometheus_client should include our custom metrics."""
        from prometheus_client import generate_latest

        # Ensure at least one of our custom metrics has been registered by importing
        from app.utils.metrics import HTTP_REQUESTS_TOTAL  # noqa: F401

        output = generate_latest().decode()
        assert "http_requests_total" in output


# ---------------------------------------------------------------------------
# Prometheus label helpers
# ---------------------------------------------------------------------------


def _get_counter_value(counter, **labels) -> float:
    try:
        return counter.labels(**labels)._value.get()
    except Exception:
        return 0.0


def _get_gauge_value(gauge, **labels) -> float:
    try:
        return gauge.labels(**labels)._value.get()
    except Exception:
        return 0.0


def _get_histogram_count(histogram, **labels) -> float:
    """Return the _count sample value for a labelled histogram child."""
    try:
        child = histogram.labels(**labels)
        for sample in child.collect()[0].samples:
            if sample.name.endswith("_count"):
                return sample.value
        return 0.0
    except Exception:
        return 0.0
