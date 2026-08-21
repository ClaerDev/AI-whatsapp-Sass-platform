"""Unit tests for logging and monitoring infrastructure (task 26.5).

Covers:
- Correlation ID generation and propagation (app/utils/logging.py,
  app/middleware/logging_middleware.py)
- Structured logging output fields (tenant_id, user_id, endpoint,
  duration, correlation_id)
- JSON formatter injecting context variables
- Prometheus metrics collection helpers (app/utils/metrics.py)
- MetricsMiddleware path normalisation and metric recording
- /metrics endpoint text exposition
- /health and /health/ready endpoint responses

Requirements: 20.1
"""

from __future__ import annotations

import base64
import json
import logging
import sys
import types
import uuid
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# ---------------------------------------------------------------------------
# Stub pythonjsonlogger so tests run in environments that don't have the
# full optional dependency chain installed.
# ---------------------------------------------------------------------------
if "pythonjsonlogger" not in sys.modules:
    _pjl_mod = types.ModuleType("pythonjsonlogger")
    _pjl_json_mod = types.ModuleType("pythonjsonlogger.jsonlogger")

    class _StubJsonFormatter(logging.Formatter):
        def __init__(self, *args: Any, fmt: str = "", datefmt: str = "", **kwargs: Any) -> None:
            super().__init__(fmt=fmt or "%(message)s", datefmt=datefmt)

        def add_fields(
            self,
            log_record: dict[str, Any],
            record: logging.LogRecord,
            message_dict: dict[str, Any],
        ) -> None:
            pass

    _pjl_json_mod.JsonFormatter = _StubJsonFormatter  # type: ignore[attr-defined]
    _pjl_mod.jsonlogger = _pjl_json_mod  # type: ignore[attr-defined]
    sys.modules["pythonjsonlogger"] = _pjl_mod
    sys.modules["pythonjsonlogger.jsonlogger"] = _pjl_json_mod


# ===========================================================================
# Section 1 — Correlation ID utilities (app/utils/logging.py)
# ===========================================================================


class TestCorrelationIdHelpers:
    """Unit tests for correlation ID generation, storage, and retrieval."""

    def test_generate_correlation_id_returns_hex_string(self):
        """generate_correlation_id() should return a 32-character hex string."""
        from app.utils.logging import generate_correlation_id

        cid = generate_correlation_id()
        assert isinstance(cid, str)
        assert len(cid) == 32
        int(cid, 16)  # raises ValueError if not hex

    def test_generate_correlation_id_is_unique(self):
        """Successive calls must return distinct IDs."""
        from app.utils.logging import generate_correlation_id

        ids = {generate_correlation_id() for _ in range(100)}
        assert len(ids) == 100

    def test_set_and_get_correlation_id_roundtrip(self):
        """set_correlation_id / get_correlation_id round-trips the value."""
        from app.utils.logging import get_correlation_id, set_correlation_id

        cid = "deadbeef" * 4
        set_correlation_id(cid)
        assert get_correlation_id() == cid

    def test_get_correlation_id_default_is_empty(self):
        """get_correlation_id() returns an empty string in a fresh context."""
        from app.utils.logging import _correlation_id_var, get_correlation_id

        # Reset the context var in the current context to confirm the default
        token = _correlation_id_var.set("")
        try:
            assert get_correlation_id() == ""
        finally:
            _correlation_id_var.reset(token)

    def test_correlation_id_isolated_per_context(self):
        """Two concurrent contexts must not bleed correlation IDs into each other."""
        from contextvars import copy_context

        from app.utils.logging import get_correlation_id, set_correlation_id

        results: list[str] = []

        def task(value: str) -> None:
            set_correlation_id(value)
            results.append(get_correlation_id())

        ctx1 = copy_context()
        ctx2 = copy_context()

        ctx1.run(task, "context-A")
        ctx2.run(task, "context-B")

        assert results[0] == "context-A"
        assert results[1] == "context-B"


# ===========================================================================
# Section 2 — bind_context / context variables
# ===========================================================================


class TestBindContext:
    """Tests for the bind_context helper."""

    def test_bind_tenant_id(self):
        """bind_context sets tenant_id in the current context."""
        from contextvars import copy_context

        from app.utils.logging import bind_context

        result: dict[str, str] = {}

        def work():
            bind_context(tenant_id="my-tenant")
            from app.utils.logging import _tenant_id_var
            result["tenant"] = _tenant_id_var.get()

        copy_context().run(work)
        assert result["tenant"] == "my-tenant"

    def test_bind_user_id(self):
        """bind_context sets user_id in the current context."""
        from contextvars import copy_context

        from app.utils.logging import bind_context

        result: dict[str, str] = {}

        def work():
            bind_context(user_id="user-42")
            from app.utils.logging import _user_id_var
            result["user"] = _user_id_var.get()

        copy_context().run(work)
        assert result["user"] == "user-42"

    def test_bind_endpoint(self):
        """bind_context sets endpoint in the current context."""
        from contextvars import copy_context

        from app.utils.logging import bind_context

        result: dict[str, str] = {}

        def work():
            bind_context(endpoint="/api/v1/leads")
            from app.utils.logging import _endpoint_var
            result["ep"] = _endpoint_var.get()

        copy_context().run(work)
        assert result["ep"] == "/api/v1/leads"

    def test_bind_correlation_id(self):
        """bind_context with correlation_id overrides the current value."""
        from contextvars import copy_context

        from app.utils.logging import bind_context, get_correlation_id

        result: dict[str, str] = {}

        def work():
            bind_context(correlation_id="overridden-cid")
            result["cid"] = get_correlation_id()

        copy_context().run(work)
        assert result["cid"] == "overridden-cid"

    def test_bind_none_values_do_not_override(self):
        """Passing None for a field must not clear an already-set value."""
        from contextvars import copy_context

        from app.utils.logging import bind_context

        result: dict[str, str] = {}

        def work():
            bind_context(tenant_id="original-tenant")
            bind_context(tenant_id=None)  # should be a no-op
            from app.utils.logging import _tenant_id_var
            result["tenant"] = _tenant_id_var.get()

        copy_context().run(work)
        assert result["tenant"] == "original-tenant"


# ===========================================================================
# Section 3 — JSON formatter injects context fields
# ===========================================================================


class TestContextInjectingFormatter:
    """Verify that the JSON formatter attaches context variables to records."""

    def _make_formatter(self):
        from app.utils.logging import _ContextInjectingFormatter
        return _ContextInjectingFormatter(
            fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )

    def test_correlation_id_injected_when_set(self):
        """Formatter injects correlation_id from the current context."""
        from contextvars import copy_context

        from app.utils.logging import set_correlation_id

        formatter = self._make_formatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="hello", args=(), exc_info=None,
        )
        log_record: dict[str, Any] = {}

        def work():
            set_correlation_id("abc123")
            formatter.add_fields(log_record, record, {})

        copy_context().run(work)
        assert log_record.get("correlation_id") == "abc123"

    def test_tenant_id_injected_when_set(self):
        """Formatter injects tenant_id from the current context."""
        from contextvars import copy_context

        from app.utils.logging import bind_context

        formatter = self._make_formatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="hello", args=(), exc_info=None,
        )
        log_record: dict[str, Any] = {}

        def work():
            bind_context(tenant_id="tenant-xyz")
            formatter.add_fields(log_record, record, {})

        copy_context().run(work)
        assert log_record.get("tenant_id") == "tenant-xyz"

    def test_empty_fields_not_injected(self):
        """Formatter omits empty context fields to keep log records concise."""
        from app.utils.logging import (
            _correlation_id_var,
            _endpoint_var,
            _tenant_id_var,
            _user_id_var,
        )

        formatter = self._make_formatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="hello", args=(), exc_info=None,
        )
        log_record: dict[str, Any] = {}

        # Temporarily clear all context vars so the formatter sees empty values
        tokens = [
            _correlation_id_var.set(""),
            _tenant_id_var.set(""),
            _user_id_var.set(""),
            _endpoint_var.set(""),
        ]
        try:
            formatter.add_fields(log_record, record, {})
        finally:
            for tok, var in zip(tokens, [_correlation_id_var, _tenant_id_var, _user_id_var, _endpoint_var]):
                var.reset(tok)

        assert "correlation_id" not in log_record
        assert "tenant_id" not in log_record
        assert "user_id" not in log_record
        assert "endpoint" not in log_record

    def test_user_id_injected_when_set(self):
        """Formatter injects user_id when present in context."""
        from contextvars import copy_context

        from app.utils.logging import bind_context

        formatter = self._make_formatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="hello", args=(), exc_info=None,
        )
        log_record: dict[str, Any] = {}

        def work():
            bind_context(user_id="user-99")
            formatter.add_fields(log_record, record, {})

        copy_context().run(work)
        assert log_record.get("user_id") == "user-99"

    def test_endpoint_injected_when_set(self):
        """Formatter injects endpoint when present in context."""
        from contextvars import copy_context

        from app.utils.logging import bind_context

        formatter = self._make_formatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="hello", args=(), exc_info=None,
        )
        log_record: dict[str, Any] = {}

        def work():
            bind_context(endpoint="/api/v1/appointments")
            formatter.add_fields(log_record, record, {})

        copy_context().run(work)
        assert log_record.get("endpoint") == "/api/v1/appointments"


# ===========================================================================
# Section 4 — RequestLoggingMiddleware
# ===========================================================================


def _build_logging_test_app() -> FastAPI:
    """Minimal FastAPI app with RequestLoggingMiddleware for middleware tests."""
    from app.middleware.logging_middleware import RequestLoggingMiddleware

    mini = FastAPI()
    mini.add_middleware(RequestLoggingMiddleware)

    @mini.get("/ping")
    async def ping():
        return {"ok": True}

    @mini.get("/error")
    async def error_endpoint():
        from fastapi import HTTPException
        raise HTTPException(status_code=500, detail="boom")

    return mini


class TestRequestLoggingMiddlewareCorrelationId:
    """Tests for correlation ID propagation through the logging middleware."""

    def test_generated_correlation_id_in_response_header(self):
        """Middleware should echo a correlation ID in X-Correlation-ID response header."""
        client = TestClient(_build_logging_test_app(), raise_server_exceptions=False)
        response = client.get("/ping")
        assert "x-correlation-id" in response.headers
        cid = response.headers["x-correlation-id"]
        assert len(cid) == 32  # UUID4 hex
        int(cid, 16)  # must be valid hex

    def test_client_provided_correlation_id_is_echoed(self):
        """When client sends X-Correlation-ID, middleware must echo the same value."""
        client = TestClient(_build_logging_test_app(), raise_server_exceptions=False)
        custom_cid = "abcdef1234567890abcdef1234567890"
        response = client.get("/ping", headers={"X-Correlation-ID": custom_cid})
        assert response.headers.get("x-correlation-id") == custom_cid

    def test_different_requests_get_different_correlation_ids(self):
        """Two requests without a pre-supplied correlation ID get unique IDs."""
        client = TestClient(_build_logging_test_app(), raise_server_exceptions=False)
        r1 = client.get("/ping")
        r2 = client.get("/ping")
        assert r1.headers["x-correlation-id"] != r2.headers["x-correlation-id"]

    def test_correlation_id_attached_to_request_state(self):
        """Middleware attaches correlation_id to request.state during dispatch."""
        import asyncio
        from app.middleware.logging_middleware import RequestLoggingMiddleware

        mock_app = MagicMock()
        middleware = RequestLoggingMiddleware(mock_app)

        state_holder: dict[str, Any] = {}

        mock_request = MagicMock()
        mock_request.headers = {}
        mock_request.url.path = "/api/test"
        mock_request.url.query = ""
        mock_request.method = "GET"
        mock_request.client = None

        async def call_next(req):
            state_holder["cid"] = getattr(req.state, "correlation_id", None)
            return MagicMock(status_code=200, headers={})

        async def run():
            await middleware.dispatch(mock_request, call_next)

        asyncio.run(run())

        assert "cid" in state_holder
        assert state_holder["cid"] is not None
        assert len(state_holder["cid"]) == 32

    def test_request_state_cid_matches_response_header(self):
        """The CID placed on request.state matches the supplied X-Correlation-ID header."""
        import asyncio
        from app.middleware.logging_middleware import RequestLoggingMiddleware

        mock_app = MagicMock()
        middleware = RequestLoggingMiddleware(mock_app)

        state_holder: dict[str, Any] = {}
        custom_cid = "aaabbbccc111222333444555666deadbe"

        mock_request = MagicMock()
        mock_request.headers = {"X-Correlation-ID": custom_cid}
        mock_request.url.path = "/api/cid-match"
        mock_request.url.query = ""
        mock_request.method = "GET"
        mock_request.client = None

        async def call_next(req):
            state_holder["cid"] = getattr(req.state, "correlation_id", None)
            return MagicMock(status_code=200, headers={})

        async def run():
            await middleware.dispatch(mock_request, call_next)

        asyncio.run(run())

        assert state_holder.get("cid") == custom_cid


class TestRequestLoggingMiddlewareJwtExtraction:
    """Tests for best-effort JWT claim extraction in the logging middleware."""

    def _make_jwt_token(self, payload: dict[str, Any]) -> str:
        """Build a minimal (unsigned) JWT from a payload dict."""
        header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
        payload_b64 = (
            base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
        )
        return f"{header}.{payload_b64}.fakesig"

    def test_tenant_id_extracted_from_jwt(self):
        """Middleware extracts tenant_id from a valid JWT Bearer token."""
        from app.middleware.logging_middleware import _extract_jwt_claims

        tid = str(uuid.uuid4())
        token = self._make_jwt_token({"tenant_id": tid, "sub": "user-1"})
        tenant, user = _extract_jwt_claims(token)
        assert tenant == tid

    def test_user_id_extracted_from_jwt(self):
        """Middleware extracts user id ('sub') from a valid JWT Bearer token."""
        from app.middleware.logging_middleware import _extract_jwt_claims

        token = self._make_jwt_token({"tenant_id": "t1", "sub": "user-99"})
        _, user = _extract_jwt_claims(token)
        assert user == "user-99"

    def test_malformed_token_returns_empty_strings(self):
        """A malformed token must return ('', '') without raising."""
        from app.middleware.logging_middleware import _extract_jwt_claims

        tenant, user = _extract_jwt_claims("not.a.jwt.at.all")
        assert tenant == ""
        assert user == ""

    def test_missing_claims_return_empty_strings(self):
        """JWT without tenant_id / sub claims yields empty strings."""
        from app.middleware.logging_middleware import _extract_jwt_claims

        token = self._make_jwt_token({"role": "admin"})
        tenant, user = _extract_jwt_claims(token)
        assert tenant == ""
        assert user == ""

    def test_non_jwt_auth_header_is_safe(self):
        """Passing a plain string instead of JWT never raises."""
        from app.middleware.logging_middleware import _extract_jwt_claims

        tenant, user = _extract_jwt_claims("plaintext-not-jwt")
        assert tenant == ""
        assert user == ""


class TestRequestLoggingMiddlewareLogging:
    """Tests that the middleware emits the expected log records."""

    def test_request_completed_log_emitted(self):
        """Middleware emits a 'Request completed' INFO record for successful requests."""
        from app.middleware.logging_middleware import RequestLoggingMiddleware

        mini = FastAPI()
        mini.add_middleware(RequestLoggingMiddleware)

        @mini.get("/logged")
        async def logged():
            return {"ok": True}

        with patch("app.middleware.logging_middleware.logger") as mock_log:
            client = TestClient(mini)
            client.get("/logged")

        # info should have been called (request completed, 2xx uses info)
        assert mock_log.info.called or mock_log.debug.called

    def test_4xx_response_uses_warning_log(self):
        """Middleware uses logger.warning for 4xx responses."""
        from app.middleware.logging_middleware import RequestLoggingMiddleware
        from fastapi import HTTPException

        mini = FastAPI()
        mini.add_middleware(RequestLoggingMiddleware)

        @mini.get("/missing")
        async def missing():
            raise HTTPException(status_code=404, detail="gone")

        with patch("app.middleware.logging_middleware.logger") as mock_log:
            client = TestClient(mini, raise_server_exceptions=False)
            client.get("/missing")

        mock_log.warning.assert_called()

    def test_log_record_contains_duration_ms(self):
        """The 'Request completed' log call includes duration_ms in extra."""
        from app.middleware.logging_middleware import RequestLoggingMiddleware

        mini = FastAPI()
        mini.add_middleware(RequestLoggingMiddleware)

        @mini.get("/timed")
        async def timed():
            return {}

        captured_extra: list[dict[str, Any]] = []

        original_info = logging.getLogger("app.middleware.logging_middleware").info

        def capture_info(msg, *args, **kwargs):
            if "extra" in kwargs and "duration_ms" in kwargs["extra"]:
                captured_extra.append(kwargs["extra"])

        with patch("app.middleware.logging_middleware.logger.info", side_effect=capture_info):
            client = TestClient(mini)
            client.get("/timed")

        assert len(captured_extra) >= 1
        assert captured_extra[0]["duration_ms"] >= 0

    def test_log_record_contains_http_method_and_path(self):
        """Log records include http_method and http_path fields."""
        from app.middleware.logging_middleware import RequestLoggingMiddleware

        mini = FastAPI()
        mini.add_middleware(RequestLoggingMiddleware)

        @mini.get("/pathcheck")
        async def pathcheck():
            return {}

        captured: list[dict[str, Any]] = []

        def capture_info(msg, *args, **kwargs):
            if "extra" in kwargs:
                captured.append(kwargs["extra"])

        with patch("app.middleware.logging_middleware.logger.info", side_effect=capture_info), \
             patch("app.middleware.logging_middleware.logger.debug"):
            client = TestClient(mini)
            client.get("/pathcheck")

        # At least one info record should carry http_method and http_path
        info_records = [r for r in captured if "http_method" in r or "http_path" in r]
        # The 'request completed' record from info includes these fields
        # (check in 'extra' of the 'request completed' log call)
        completed = [r for r in captured if r.get("http_method") == "GET"]
        assert len(completed) >= 1
        assert completed[0]["http_path"] == "/pathcheck"


# ===========================================================================
# Section 5 — Prometheus metrics helpers (app/utils/metrics.py)
# ===========================================================================


def _counter_value(counter, **labels: Any) -> float:
    try:
        return counter.labels(**labels)._value.get()
    except Exception:
        return 0.0


def _gauge_value(gauge, **labels: Any) -> float:
    try:
        return gauge.labels(**labels)._value.get()
    except Exception:
        return 0.0


def _histogram_count(histogram, **labels: Any) -> float:
    try:
        child = histogram.labels(**labels)
        for sample in child.collect()[0].samples:
            if sample.name.endswith("_count"):
                return sample.value
        return 0.0
    except Exception:
        return 0.0


class TestMetricsHelperFunctions:
    """Unit tests for app/utils/metrics.py helper functions."""

    def test_record_http_request_increments_total_counter(self):
        """record_http_request increments http_requests_total by 1."""
        from app.utils.metrics import HTTP_REQUESTS_TOTAL, record_http_request

        before = _counter_value(HTTP_REQUESTS_TOTAL, method="GET", path="/api/ping", status_code="200")
        record_http_request(method="GET", path="/api/ping", status_code=200, duration_seconds=0.05)
        after = _counter_value(HTTP_REQUESTS_TOTAL, method="GET", path="/api/ping", status_code="200")

        assert after == before + 1

    def test_record_http_request_observes_latency_histogram(self):
        """record_http_request observes the request duration in the histogram."""
        from app.utils.metrics import HTTP_REQUEST_DURATION, record_http_request

        before = _histogram_count(HTTP_REQUEST_DURATION, method="POST", path="/api/auth", status_code="201")
        record_http_request(method="POST", path="/api/auth", status_code=201, duration_seconds=0.12)
        after = _histogram_count(HTTP_REQUEST_DURATION, method="POST", path="/api/auth", status_code="201")

        assert after == before + 1

    def test_in_progress_gauge_increments_and_decrements(self):
        """inc/dec_requests_in_progress correctly modify the gauge value."""
        from app.utils.metrics import (
            HTTP_REQUESTS_IN_PROGRESS,
            dec_requests_in_progress,
            inc_requests_in_progress,
        )

        baseline = _gauge_value(HTTP_REQUESTS_IN_PROGRESS, method="DELETE", path="/api/leads")
        inc_requests_in_progress(method="DELETE", path="/api/leads")
        assert _gauge_value(HTTP_REQUESTS_IN_PROGRESS, method="DELETE", path="/api/leads") == baseline + 1
        dec_requests_in_progress(method="DELETE", path="/api/leads")
        assert _gauge_value(HTTP_REQUESTS_IN_PROGRESS, method="DELETE", path="/api/leads") == baseline

    def test_record_ai_token_usage_updates_prompt_counter(self):
        """record_ai_token_usage increments the prompt token counter."""
        from app.utils.metrics import AI_PROMPT_TOKENS_TOTAL, record_ai_token_usage

        tenant = f"tenant-{uuid.uuid4().hex[:8]}"
        before = _counter_value(AI_PROMPT_TOKENS_TOTAL, tenant_id=tenant, model="gpt-4")
        record_ai_token_usage(tenant_id=tenant, model="gpt-4", prompt_tokens=150, completion_tokens=60)
        after = _counter_value(AI_PROMPT_TOKENS_TOTAL, tenant_id=tenant, model="gpt-4")

        assert after == before + 150

    def test_record_ai_token_usage_updates_completion_counter(self):
        """record_ai_token_usage increments the completion token counter."""
        from app.utils.metrics import AI_COMPLETION_TOKENS_TOTAL, record_ai_token_usage

        tenant = f"tenant-{uuid.uuid4().hex[:8]}"
        before = _counter_value(AI_COMPLETION_TOKENS_TOTAL, tenant_id=tenant, model="gpt-4")
        record_ai_token_usage(tenant_id=tenant, model="gpt-4", prompt_tokens=10, completion_tokens=80)
        after = _counter_value(AI_COMPLETION_TOKENS_TOTAL, tenant_id=tenant, model="gpt-4")

        assert after == before + 80

    def test_record_ai_request_increments_counter(self):
        """record_ai_request increments ai_requests_total by 1."""
        from app.utils.metrics import AI_REQUESTS_TOTAL, record_ai_request

        tenant = f"tenant-{uuid.uuid4().hex[:8]}"
        before = _counter_value(AI_REQUESTS_TOTAL, tenant_id=tenant, model="gpt-3.5-turbo")
        record_ai_request(tenant_id=tenant, model="gpt-3.5-turbo", duration_seconds=1.5)
        after = _counter_value(AI_REQUESTS_TOTAL, tenant_id=tenant, model="gpt-3.5-turbo")

        assert after == before + 1

    def test_record_ai_request_observes_duration_histogram(self):
        """record_ai_request observes the latency in the ai_request_duration histogram."""
        from app.utils.metrics import AI_REQUEST_DURATION, record_ai_request

        tenant = f"tenant-{uuid.uuid4().hex[:8]}"
        before = _histogram_count(AI_REQUEST_DURATION, tenant_id=tenant, model="gpt-4")
        record_ai_request(tenant_id=tenant, model="gpt-4", duration_seconds=3.0)
        after = _histogram_count(AI_REQUEST_DURATION, tenant_id=tenant, model="gpt-4")

        assert after == before + 1

    def test_set_active_conversations_updates_gauge(self):
        """set_active_conversations sets the gauge to the provided count."""
        from app.utils.metrics import BUSINESS_ACTIVE_CONVERSATIONS, set_active_conversations

        tenant = f"tenant-{uuid.uuid4().hex[:8]}"
        set_active_conversations(tenant_id=tenant, count=7)
        assert _gauge_value(BUSINESS_ACTIVE_CONVERSATIONS, tenant_id=tenant) == 7.0

        set_active_conversations(tenant_id=tenant, count=3)
        assert _gauge_value(BUSINESS_ACTIVE_CONVERSATIONS, tenant_id=tenant) == 3.0

    def test_set_leads_total_updates_gauge(self):
        """set_leads_total sets the gauge to the provided count."""
        from app.utils.metrics import BUSINESS_LEADS_TOTAL, set_leads_total

        tenant = f"tenant-{uuid.uuid4().hex[:8]}"
        set_leads_total(tenant_id=tenant, count=20)
        assert _gauge_value(BUSINESS_LEADS_TOTAL, tenant_id=tenant) == 20.0

    def test_set_appointments_by_status_updates_gauge(self):
        """set_appointments_by_status sets the gauge for a specific status."""
        from app.utils.metrics import BUSINESS_APPOINTMENTS_TOTAL, set_appointments_by_status

        tenant = f"tenant-{uuid.uuid4().hex[:8]}"
        set_appointments_by_status(tenant_id=tenant, status="confirmed", count=4)
        assert _gauge_value(BUSINESS_APPOINTMENTS_TOTAL, tenant_id=tenant, status="confirmed") == 4.0

    def test_multiple_tenants_have_isolated_gauges(self):
        """Gauge values for different tenants must not bleed into each other."""
        from app.utils.metrics import BUSINESS_LEADS_TOTAL, set_leads_total

        t1 = f"tenant-{uuid.uuid4().hex[:8]}"
        t2 = f"tenant-{uuid.uuid4().hex[:8]}"

        set_leads_total(tenant_id=t1, count=100)
        set_leads_total(tenant_id=t2, count=5)

        assert _gauge_value(BUSINESS_LEADS_TOTAL, tenant_id=t1) == 100.0
        assert _gauge_value(BUSINESS_LEADS_TOTAL, tenant_id=t2) == 5.0


# ===========================================================================
# Section 6 — MetricsMiddleware
# ===========================================================================


class TestMetricsMiddlewarePathNormalisation:
    """Tests for path normalisation logic in MetricsMiddleware."""

    def _middleware(self):
        from app.middleware.metrics_middleware import MetricsMiddleware
        return MetricsMiddleware.__new__(MetricsMiddleware)

    def _mock_request(self, path: str, method: str = "GET") -> MagicMock:
        req = MagicMock()
        req.url.path = path
        req.method = method
        req.app.routes = []  # force fallback normalisation
        return req

    def test_uuid_in_path_replaced_with_id_placeholder(self):
        """UUID segments in paths are replaced with {id}."""
        middleware = self._middleware()
        uid = "12345678-1234-4abc-8def-123456789012"
        req = self._mock_request(f"/api/v1/conversations/{uid}")
        normalised = middleware._normalise_path(req)
        assert uid not in normalised
        assert "{id}" in normalised

    def test_numeric_id_in_path_replaced_with_id_placeholder(self):
        """Numeric ID segments in paths are replaced with {id}."""
        middleware = self._middleware()
        req = self._mock_request("/api/v1/leads/999")
        normalised = middleware._normalise_path(req)
        assert "999" not in normalised
        assert "{id}" in normalised

    def test_static_path_unchanged(self):
        """Pure static paths without IDs are not modified."""
        middleware = self._middleware()
        req = self._mock_request("/api/v1/auth/login")
        assert middleware._normalise_path(req) == "/api/v1/auth/login"

    def test_route_template_used_when_route_matches(self):
        """When a Starlette route matches, its template path is returned."""
        from app.middleware.metrics_middleware import MetricsMiddleware
        from starlette.routing import Match

        middleware = MetricsMiddleware.__new__(MetricsMiddleware)

        mock_route = MagicMock()
        mock_route.matches.return_value = (Match.FULL, None)
        mock_route.path = "/api/v1/appointments/{appointment_id}"

        req = MagicMock()
        req.url.path = "/api/v1/appointments/abc123"
        req.method = "GET"
        req.app.routes = [mock_route]

        result = middleware._normalise_path(req)
        assert result == "/api/v1/appointments/{appointment_id}"

    def test_skipped_paths_not_recorded(self):
        """Requests to /metrics and health endpoints bypass metric recording."""
        from app.middleware.metrics_middleware import _SKIP_PATHS
        assert "/metrics" in _SKIP_PATHS
        assert "/health" in _SKIP_PATHS
        assert "/health/ready" in _SKIP_PATHS

    @pytest.mark.asyncio
    async def test_dispatch_calls_record_http_request(self):
        """dispatch() calls record_http_request after the response is returned."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        mock_app = MagicMock()
        middleware = MetricsMiddleware(mock_app)

        req = MagicMock()
        req.url.path = "/api/v1/businesses"
        req.method = "GET"
        req.app.routes = []

        async def call_next(_):
            return MagicMock(status_code=200)

        with patch("app.middleware.metrics_middleware.record_http_request") as mock_record, \
             patch("app.middleware.metrics_middleware.inc_requests_in_progress"), \
             patch("app.middleware.metrics_middleware.dec_requests_in_progress"):
            await middleware.dispatch(req, call_next)

        mock_record.assert_called_once()
        kwargs = mock_record.call_args.kwargs
        assert kwargs["method"] == "GET"
        assert kwargs["status_code"] == 200
        assert isinstance(kwargs["duration_seconds"], float)
        assert kwargs["duration_seconds"] >= 0

    @pytest.mark.asyncio
    async def test_dispatch_increments_then_decrements_in_progress(self):
        """dispatch() increments in-progress gauge before and decrements after."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        mock_app = MagicMock()
        middleware = MetricsMiddleware(mock_app)

        req = MagicMock()
        req.url.path = "/api/v1/leads"
        req.method = "POST"
        req.app.routes = []

        async def call_next(_):
            return MagicMock(status_code=201)

        with patch("app.middleware.metrics_middleware.inc_requests_in_progress") as mock_inc, \
             patch("app.middleware.metrics_middleware.dec_requests_in_progress") as mock_dec, \
             patch("app.middleware.metrics_middleware.record_http_request"):
            await middleware.dispatch(req, call_next)

        mock_inc.assert_called_once_with(method="POST", path="/api/v1/leads")
        mock_dec.assert_called_once_with(method="POST", path="/api/v1/leads")

    @pytest.mark.asyncio
    async def test_dispatch_skips_metrics_endpoint(self):
        """dispatch() returns the response without recording for /metrics."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        mock_app = MagicMock()
        middleware = MetricsMiddleware(mock_app)

        req = MagicMock()
        req.url.path = "/metrics"
        req.method = "GET"
        req.app.routes = []

        called = False

        async def call_next(_):
            nonlocal called
            called = True
            return MagicMock(status_code=200)

        with patch("app.middleware.metrics_middleware.record_http_request") as mock_record:
            await middleware.dispatch(req, call_next)

        mock_record.assert_not_called()
        assert called  # call_next was still invoked

    @pytest.mark.asyncio
    async def test_dispatch_records_error_status_code(self):
        """dispatch() passes the actual error status code to record_http_request."""
        from app.middleware.metrics_middleware import MetricsMiddleware

        mock_app = MagicMock()
        middleware = MetricsMiddleware(mock_app)

        req = MagicMock()
        req.url.path = "/api/v1/auth/refresh"
        req.method = "POST"
        req.app.routes = []

        async def call_next(_):
            return MagicMock(status_code=401)

        with patch("app.middleware.metrics_middleware.record_http_request") as mock_record, \
             patch("app.middleware.metrics_middleware.inc_requests_in_progress"), \
             patch("app.middleware.metrics_middleware.dec_requests_in_progress"):
            await middleware.dispatch(req, call_next)

        assert mock_record.call_args.kwargs["status_code"] == 401


# ===========================================================================
# Section 7 — /metrics endpoint exposition
# ===========================================================================


class TestMetricsEndpoint:
    """Tests for the /metrics Prometheus text exposition endpoint."""

    def _make_app_with_metrics_route(self) -> FastAPI:
        """Create a minimal app with the /metrics route from main.py."""
        mini = FastAPI()

        @mini.get("/metrics")
        async def metrics():
            try:
                from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
                from fastapi.responses import Response
                return Response(
                    content=generate_latest(),
                    media_type=CONTENT_TYPE_LATEST,
                )
            except ImportError:
                from fastapi.responses import Response
                return Response(
                    content="# prometheus_client not installed\n",
                    media_type="text/plain",
                )

        return mini

    def test_metrics_endpoint_returns_200(self):
        """GET /metrics must return HTTP 200."""
        client = TestClient(self._make_app_with_metrics_route())
        response = client.get("/metrics")
        assert response.status_code == 200

    def test_metrics_endpoint_content_type_is_text(self):
        """GET /metrics must return a text/plain content type."""
        client = TestClient(self._make_app_with_metrics_route())
        response = client.get("/metrics")
        assert "text/plain" in response.headers.get("content-type", "")

    def test_metrics_output_contains_http_requests_total(self):
        """generate_latest() output must include our custom http_requests_total metric."""
        from prometheus_client import generate_latest

        from app.utils.metrics import HTTP_REQUESTS_TOTAL  # ensure registered

        output = generate_latest().decode()
        assert "http_requests_total" in output

    def test_metrics_output_contains_ai_prompt_tokens_total(self):
        """generate_latest() output must include ai_prompt_tokens_total metric."""
        from prometheus_client import generate_latest

        from app.utils.metrics import AI_PROMPT_TOKENS_TOTAL  # ensure registered

        output = generate_latest().decode()
        assert "ai_prompt_tokens_total" in output

    def test_metrics_output_contains_business_gauges(self):
        """generate_latest() output must include the business-level gauge metrics."""
        from prometheus_client import generate_latest

        from app.utils.metrics import (  # ensure all registered
            BUSINESS_ACTIVE_CONVERSATIONS,
            BUSINESS_APPOINTMENTS_TOTAL,
            BUSINESS_LEADS_TOTAL,
        )

        output = generate_latest().decode()
        assert "business_active_conversations" in output
        assert "business_leads_total" in output
        assert "business_appointments_total" in output

    def test_metrics_output_is_non_empty(self):
        """The /metrics endpoint body must not be empty."""
        client = TestClient(self._make_app_with_metrics_route())
        response = client.get("/metrics")
        assert len(response.text) > 0


# ===========================================================================
# Section 8 — /health and /health/ready endpoints
# ===========================================================================


def _health_test_client() -> TestClient:
    """Minimal FastAPI app mounting only the health router."""
    from fastapi import FastAPI
    from app.api.v1.health import router

    mini = FastAPI()
    mini.include_router(router)
    return TestClient(mini)


class TestLivenessEndpoint:
    """Tests for GET /health (liveness probe)."""

    def test_returns_200(self):
        """Liveness probe always returns HTTP 200."""
        response = _health_test_client().get("/health")
        assert response.status_code == 200

    def test_status_is_alive(self):
        """Response body contains status='alive'."""
        body = _health_test_client().get("/health").json()
        assert body["status"] == "alive"

    def test_response_includes_app_metadata(self):
        """Response includes app, version, and environment keys."""
        body = _health_test_client().get("/health").json()
        assert "app" in body
        assert "version" in body
        assert "environment" in body

    def test_response_includes_uptime_seconds(self):
        """Response includes a non-negative uptime_seconds value."""
        body = _health_test_client().get("/health").json()
        assert "uptime_seconds" in body
        assert isinstance(body["uptime_seconds"], (int, float))
        assert body["uptime_seconds"] >= 0

    def test_no_database_call(self):
        """Liveness probe must not call AsyncSessionLocal."""
        with patch("app.api.v1.health.AsyncSessionLocal") as mock_session:
            _health_test_client().get("/health")
        mock_session.assert_not_called()


class TestReadinessEndpointHealthy:
    """Tests for GET /health/ready when all dependencies are reachable."""

    def _healthy_db_session(self):
        result = MagicMock()
        result.fetchone.return_value = ("vector",)
        session = AsyncMock()
        session.execute = AsyncMock(return_value=result)
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        return session

    def test_returns_200_when_all_checks_pass(self):
        """Readiness returns HTTP 200 when DB and pgvector are healthy."""
        session = self._healthy_db_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            response = _health_test_client().get("/health/ready")
        assert response.status_code == 200

    def test_status_is_ready(self):
        """Body status='ready' when all checks pass."""
        session = self._healthy_db_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = _health_test_client().get("/health/ready").json()
        assert body["status"] == "ready"

    def test_database_check_status_ok(self):
        """checks.database.status is 'ok' on success."""
        session = self._healthy_db_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = _health_test_client().get("/health/ready").json()
        assert body["checks"]["database"]["status"] == "ok"

    def test_pgvector_check_status_ok(self):
        """checks.pgvector.status is 'ok' when extension is present."""
        session = self._healthy_db_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = _health_test_client().get("/health/ready").json()
        assert body["checks"]["pgvector"]["status"] == "ok"

    def test_latency_ms_non_negative(self):
        """checks.database.latency_ms is a non-negative number."""
        session = self._healthy_db_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = _health_test_client().get("/health/ready").json()
        latency = body["checks"]["database"]["latency_ms"]
        assert isinstance(latency, (int, float))
        assert latency >= 0

    def test_response_includes_full_metadata(self):
        """Readiness body includes app, version, environment, uptime_seconds."""
        session = self._healthy_db_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = _health_test_client().get("/health/ready").json()
        for key in ("app", "version", "environment", "uptime_seconds", "checks"):
            assert key in body, f"Missing key: {key}"


class TestReadinessEndpointUnhealthy:
    """Tests for GET /health/ready when dependencies are degraded."""

    def _failing_db_session(self, exc=None):
        failing = AsyncMock()
        failing.__aenter__ = AsyncMock(
            side_effect=exc or ConnectionRefusedError("DB down")
        )
        failing.__aexit__ = AsyncMock(return_value=False)
        return failing

    def test_returns_503_when_db_unreachable(self):
        """Readiness returns HTTP 503 when DB connection fails."""
        session = self._failing_db_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            response = _health_test_client().get("/health/ready")
        assert response.status_code == 503

    def test_status_is_not_ready_when_db_fails(self):
        """Body status='not_ready' when DB connection fails."""
        session = self._failing_db_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = _health_test_client().get("/health/ready").json()
        assert body["status"] == "not_ready"

    def test_database_check_shows_error(self):
        """checks.database.status is 'error' and 'error' field is populated."""
        session = self._failing_db_session(RuntimeError("connection refused"))
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = _health_test_client().get("/health/ready").json()
        assert body["checks"]["database"]["status"] == "error"
        assert "error" in body["checks"]["database"]

    def test_returns_503_when_pgvector_missing(self):
        """Readiness returns HTTP 503 when pgvector extension row is absent."""
        call_count = 0

        class _MockSession:
            async def __aenter__(self_inner):
                return self_inner

            async def __aexit__(self_inner, *args):
                return False

            async def execute(self_inner, stmt):
                nonlocal call_count
                call_count += 1
                result = MagicMock()
                # First call (SELECT 1) succeeds; second call returns no pgvector row
                result.fetchone.return_value = (1,) if call_count == 1 else None
                return result

        with patch("app.api.v1.health.AsyncSessionLocal", side_effect=_MockSession):
            response = _health_test_client().get("/health/ready")
        assert response.status_code == 503

    def test_pgvector_check_shows_error_when_missing(self):
        """checks.pgvector.status is 'error' when extension row is absent."""
        call_count = 0

        class _MockSession:
            async def __aenter__(self_inner):
                return self_inner

            async def __aexit__(self_inner, *args):
                return False

            async def execute(self_inner, stmt):
                nonlocal call_count
                call_count += 1
                result = MagicMock()
                result.fetchone.return_value = (1,) if call_count == 1 else None
                return result

        with patch("app.api.v1.health.AsyncSessionLocal", side_effect=_MockSession):
            body = _health_test_client().get("/health/ready").json()
        assert body["checks"]["pgvector"]["status"] == "error"

    def test_checks_key_always_present_in_response(self):
        """The 'checks' key must always appear in the response body."""
        session = self._failing_db_session(OSError("network failure"))
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = _health_test_client().get("/health/ready").json()
        assert "checks" in body


# ===========================================================================
# Section 9 — log_ai_interaction helper
# ===========================================================================


class TestLogAiInteraction:
    """Tests for the log_ai_interaction structured logging helper."""

    def test_emits_info_record(self):
        """log_ai_interaction always emits an INFO level log record."""
        from app.utils.logging import log_ai_interaction

        mock_logger = MagicMock()
        mock_logger.isEnabledFor.return_value = False

        log_ai_interaction(
            logger=mock_logger,
            tenant_id="t1",
            model="gpt-4",
            prompt_messages=[{"role": "user", "content": "Hello"}],
            response_content="Hi there",
        )

        mock_logger.info.assert_called_once()

    def test_info_record_contains_event_field(self):
        """INFO log record contains event='ai_interaction'."""
        from app.utils.logging import log_ai_interaction

        captured: list[dict[str, Any]] = []
        mock_logger = MagicMock()
        mock_logger.isEnabledFor.return_value = False
        mock_logger.info.side_effect = lambda msg, **kwargs: captured.append(kwargs.get("extra", {}))

        log_ai_interaction(
            logger=mock_logger,
            tenant_id="t1",
            model="gpt-4",
            prompt_messages=[{"role": "user", "content": "Test"}],
            response_content="Response",
        )

        assert captured[0].get("event") == "ai_interaction"

    def test_token_usage_included_when_provided(self):
        """Token usage counts are present in the log record when supplied."""
        from app.utils.logging import log_ai_interaction

        captured: list[dict[str, Any]] = []
        mock_logger = MagicMock()
        mock_logger.isEnabledFor.return_value = False
        mock_logger.info.side_effect = lambda msg, **kwargs: captured.append(kwargs.get("extra", {}))

        log_ai_interaction(
            logger=mock_logger,
            tenant_id="t2",
            model="gpt-4",
            prompt_messages=[{"role": "user", "content": "Q"}],
            response_content="A",
            token_usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )

        assert captured[0].get("prompt_tokens") == 10
        assert captured[0].get("completion_tokens") == 5
        assert captured[0].get("total_tokens") == 15

    def test_duration_ms_included_when_provided(self):
        """duration_ms is present in the log record when supplied."""
        from app.utils.logging import log_ai_interaction

        captured: list[dict[str, Any]] = []
        mock_logger = MagicMock()
        mock_logger.isEnabledFor.return_value = False
        mock_logger.info.side_effect = lambda msg, **kwargs: captured.append(kwargs.get("extra", {}))

        log_ai_interaction(
            logger=mock_logger,
            tenant_id="t3",
            model="gpt-4",
            prompt_messages=[],
            response_content="",
            duration_ms=123.45,
        )

        assert captured[0].get("duration_ms") == 123.45

    def test_debug_record_emitted_when_debug_enabled(self):
        """A DEBUG record with full prompt/response is emitted when debug is enabled."""
        from app.utils.logging import log_ai_interaction

        mock_logger = MagicMock()
        mock_logger.isEnabledFor.return_value = True  # debug enabled

        log_ai_interaction(
            logger=mock_logger,
            tenant_id="t4",
            model="gpt-4",
            prompt_messages=[{"role": "user", "content": "Debug test"}],
            response_content="Debug response",
        )

        mock_logger.debug.assert_called_once()
        debug_extra = mock_logger.debug.call_args.kwargs.get("extra", {})
        assert "prompt_messages" in debug_extra
        assert "response" in debug_extra

    def test_response_preview_truncated_to_200_chars(self):
        """The response preview in the INFO record is capped at 200 characters."""
        from app.utils.logging import log_ai_interaction

        captured: list[dict[str, Any]] = []
        mock_logger = MagicMock()
        mock_logger.isEnabledFor.return_value = False
        mock_logger.info.side_effect = lambda msg, **kwargs: captured.append(kwargs.get("extra", {}))

        long_response = "x" * 500

        log_ai_interaction(
            logger=mock_logger,
            tenant_id="t5",
            model="gpt-4",
            prompt_messages=[],
            response_content=long_response,
        )

        preview = captured[0].get("response_preview", "")
        assert len(preview) <= 200

    def test_last_user_message_preview_extracted(self):
        """INFO record contains preview of the last user message."""
        from app.utils.logging import log_ai_interaction

        captured: list[dict[str, Any]] = []
        mock_logger = MagicMock()
        mock_logger.isEnabledFor.return_value = False
        mock_logger.info.side_effect = lambda msg, **kwargs: captured.append(kwargs.get("extra", {}))

        log_ai_interaction(
            logger=mock_logger,
            tenant_id="t6",
            model="gpt-4",
            prompt_messages=[
                {"role": "system", "content": "You are helpful."},
                {"role": "user", "content": "What time is it?"},
            ],
            response_content="It is noon.",
        )

        assert "What time is it?" in captured[0].get("last_user_message_preview", "")
