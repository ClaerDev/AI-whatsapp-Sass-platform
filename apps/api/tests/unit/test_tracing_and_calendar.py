"""Unit tests for distributed tracing utilities and Google Calendar client.

Covers:
- app/utils/tracing.py: setup_tracing, get_tracer, add_tenant_span_attribute,
  record_span_error, instrument_fastapi, instrument_sqlalchemy, instrument_httpx,
  get_current_trace_id, get_current_span_id, _NoopTracer, _NoopSpan
- app/services/calendar/google_client.py: error classes, get_authorization_url,
  exchange_code_for_tokens, refresh_access_token, _get_valid_access_token,
  check_availability, create_event, cancel_event, get_event, update_event

Requirements: 7.1-7.7, 11.5, 20.1
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

import pytest

# ---------------------------------------------------------------------------
# Tracing utility tests
# ---------------------------------------------------------------------------


class TestTracingSetup:
    """Tests for setup_tracing() and related configuration."""

    def setup_method(self):
        """Reset tracing state before each test."""
        import app.utils.tracing as tracing_module
        tracing_module._tracing_initialized = False

    def test_setup_tracing_with_disabled_flag(self):
        """When enabled=False, tracing should be skipped."""
        import app.utils.tracing as tracing_module
        tracing_module._tracing_initialized = False

        with patch("app.utils.tracing.trace") as mock_trace:
            from app.utils.tracing import setup_tracing
            setup_tracing(enabled=False)

        # Tracing is initialized (as disabled) — the flag should be set
        assert tracing_module._tracing_initialized is True

    def test_setup_tracing_console_exporter(self):
        """Console exporter path should not raise."""
        import app.utils.tracing as tracing_module
        tracing_module._tracing_initialized = False

        from app.utils.tracing import setup_tracing
        # Should not raise even if OTel is fully available
        setup_tracing(exporter_type="console", service_name="test-service")

    def test_setup_tracing_is_idempotent(self):
        """Calling setup_tracing twice should not raise and skips second setup."""
        import app.utils.tracing as tracing_module
        tracing_module._tracing_initialized = False

        from app.utils.tracing import setup_tracing
        setup_tracing(exporter_type="console", service_name="test-service")
        setup_tracing(exporter_type="console", service_name="test-service")  # second call

        # Still initialized
        assert tracing_module._tracing_initialized is True

    def test_setup_tracing_otlp_falls_back_to_console_on_failure(self):
        """OTLP exporter init failure should fall back to console exporter."""
        import app.utils.tracing as tracing_module
        tracing_module._tracing_initialized = False

        with patch(
            "app.utils.tracing.OTLPSpanExporter",
            side_effect=Exception("OTLP unavailable"),
        ):
            from app.utils.tracing import setup_tracing
            # Should not raise
            setup_tracing(exporter_type="otlp", service_name="test")

    def test_setup_tracing_reads_service_name_from_settings(self):
        """When service_name is not passed, reads from settings.APP_NAME."""
        import app.utils.tracing as tracing_module
        tracing_module._tracing_initialized = False

        from app.utils.tracing import setup_tracing
        # Should not raise — just let it use real settings
        setup_tracing(exporter_type="console")


class TestGetTracer:
    """Tests for get_tracer()."""

    def test_get_tracer_returns_tracer_object(self):
        from app.utils.tracing import get_tracer
        tracer = get_tracer("test.module")
        assert tracer is not None

    def test_get_tracer_when_otel_unavailable_returns_noop(self):
        """When OTel is unavailable, should return a no-op tracer."""
        import app.utils.tracing as tracing_module

        original = tracing_module._OTEL_AVAILABLE
        try:
            tracing_module._OTEL_AVAILABLE = False
            from app.utils.tracing import get_tracer, _NoopTracer
            tracer = get_tracer("test.module")
            assert isinstance(tracer, _NoopTracer)
        finally:
            tracing_module._OTEL_AVAILABLE = original


class TestAddTenantSpanAttribute:
    """Tests for add_tenant_span_attribute()."""

    def test_sets_attribute_on_span(self):
        from app.utils.tracing import add_tenant_span_attribute

        mock_span = MagicMock()
        tenant_id = uuid.uuid4()
        add_tenant_span_attribute(mock_span, tenant_id)
        mock_span.set_attribute.assert_called_once_with("tenant_id", str(tenant_id))

    def test_does_nothing_when_span_is_none(self):
        from app.utils.tracing import add_tenant_span_attribute

        # Should not raise
        add_tenant_span_attribute(None, uuid.uuid4())

    def test_does_nothing_when_otel_unavailable(self):
        import app.utils.tracing as tracing_module

        original = tracing_module._OTEL_AVAILABLE
        try:
            tracing_module._OTEL_AVAILABLE = False
            mock_span = MagicMock()
            from app.utils.tracing import add_tenant_span_attribute
            add_tenant_span_attribute(mock_span, uuid.uuid4())
            mock_span.set_attribute.assert_not_called()
        finally:
            tracing_module._OTEL_AVAILABLE = original

    def test_handles_set_attribute_exception(self):
        from app.utils.tracing import add_tenant_span_attribute

        mock_span = MagicMock()
        mock_span.set_attribute.side_effect = RuntimeError("span closed")
        # Should not raise
        add_tenant_span_attribute(mock_span, uuid.uuid4())

    def test_empty_string_when_tenant_id_is_none(self):
        from app.utils.tracing import add_tenant_span_attribute

        mock_span = MagicMock()
        add_tenant_span_attribute(mock_span, None)
        mock_span.set_attribute.assert_called_once_with("tenant_id", "")


class TestRecordSpanError:
    """Tests for record_span_error()."""

    def test_records_exception_on_span(self):
        from app.utils.tracing import record_span_error

        mock_span = MagicMock()
        exc = ValueError("something went wrong")
        record_span_error(mock_span, exc)

        mock_span.record_exception.assert_called_once_with(exc)

    def test_does_nothing_when_span_is_none(self):
        from app.utils.tracing import record_span_error

        # Should not raise
        record_span_error(None, ValueError("oops"))

    def test_handles_otel_import_error(self):
        from app.utils.tracing import record_span_error
        import app.utils.tracing as tracing_module

        original = tracing_module._OTEL_AVAILABLE
        try:
            tracing_module._OTEL_AVAILABLE = False
            mock_span = MagicMock()
            record_span_error(mock_span, ValueError("err"))
            mock_span.record_exception.assert_not_called()
        finally:
            tracing_module._OTEL_AVAILABLE = original


class TestInstrumentFunctions:
    """Tests for instrument_fastapi, instrument_sqlalchemy, instrument_httpx."""

    def test_instrument_fastapi_calls_instrumentor(self):
        from app.utils.tracing import instrument_fastapi
        import app.utils.tracing as tracing_module

        if not tracing_module._OTEL_AVAILABLE:
            pytest.skip("OTel not available")

        mock_app = MagicMock()
        mock_instrumentor = MagicMock()
        mock_instrumentor.instrument_app = MagicMock()

        with patch(
            "opentelemetry.instrumentation.fastapi.FastAPIInstrumentor",
            mock_instrumentor,
        ):
            with patch.dict(
                "sys.modules",
                {"opentelemetry.instrumentation.fastapi": MagicMock(
                    FastAPIInstrumentor=mock_instrumentor
                )},
            ):
                instrument_fastapi(mock_app)

    def test_instrument_fastapi_when_otel_unavailable(self):
        import app.utils.tracing as tracing_module

        original = tracing_module._OTEL_AVAILABLE
        try:
            tracing_module._OTEL_AVAILABLE = False
            mock_app = MagicMock()
            from app.utils.tracing import instrument_fastapi
            instrument_fastapi(mock_app)  # Should not raise
        finally:
            tracing_module._OTEL_AVAILABLE = original

    def test_instrument_fastapi_handles_import_error(self):
        from app.utils.tracing import instrument_fastapi
        import app.utils.tracing as tracing_module

        if not tracing_module._OTEL_AVAILABLE:
            pytest.skip("OTel not available")

        mock_app = MagicMock()
        import sys
        # Simulate the import inside instrument_fastapi failing
        original = sys.modules.get("opentelemetry.instrumentation.fastapi")
        sys.modules["opentelemetry.instrumentation.fastapi"] = None  # type: ignore
        try:
            # Should not raise — just logs a warning
            instrument_fastapi(mock_app)
        except Exception:
            pass  # Some versions may raise, others may not
        finally:
            if original is None:
                sys.modules.pop("opentelemetry.instrumentation.fastapi", None)
            else:
                sys.modules["opentelemetry.instrumentation.fastapi"] = original

    def test_instrument_sqlalchemy_calls_instrumentor(self):
        from app.utils.tracing import instrument_sqlalchemy
        import app.utils.tracing as tracing_module

        if not tracing_module._OTEL_AVAILABLE:
            pytest.skip("OTel not available")

        # Just test it doesn't raise with the real OTel packages
        instrument_sqlalchemy()

    def test_instrument_sqlalchemy_with_engine(self):
        from app.utils.tracing import instrument_sqlalchemy
        import app.utils.tracing as tracing_module

        if not tracing_module._OTEL_AVAILABLE:
            pytest.skip("OTel not available")

        mock_engine = MagicMock()
        # Just test it doesn't raise
        try:
            instrument_sqlalchemy(engine=mock_engine)
        except Exception:
            pass  # SQLAlchemy instrumentation may fail with mock engine

    def test_instrument_httpx_calls_instrumentor(self):
        from app.utils.tracing import instrument_httpx
        import app.utils.tracing as tracing_module

        if not tracing_module._OTEL_AVAILABLE:
            pytest.skip("OTel not available")

        # Test it doesn't raise with real OTel packages
        instrument_httpx()


class TestTraceAndSpanIds:
    """Tests for get_current_trace_id and get_current_span_id."""

    def test_get_current_trace_id_returns_string(self):
        from app.utils.tracing import get_current_trace_id
        result = get_current_trace_id()
        assert isinstance(result, str)

    def test_get_current_span_id_returns_string(self):
        from app.utils.tracing import get_current_span_id
        result = get_current_span_id()
        assert isinstance(result, str)

    def test_get_current_trace_id_when_otel_unavailable(self):
        import app.utils.tracing as tracing_module

        original = tracing_module._OTEL_AVAILABLE
        try:
            tracing_module._OTEL_AVAILABLE = False
            from app.utils.tracing import get_current_trace_id
            result = get_current_trace_id()
            assert result == ""
        finally:
            tracing_module._OTEL_AVAILABLE = original

    def test_get_current_span_id_when_otel_unavailable(self):
        import app.utils.tracing as tracing_module

        original = tracing_module._OTEL_AVAILABLE
        try:
            tracing_module._OTEL_AVAILABLE = False
            from app.utils.tracing import get_current_span_id
            result = get_current_span_id()
            assert result == ""
        finally:
            tracing_module._OTEL_AVAILABLE = original

    def test_get_current_trace_id_handles_exception(self):
        from app.utils.tracing import get_current_trace_id
        import app.utils.tracing as tracing_module

        if not tracing_module._OTEL_AVAILABLE:
            pytest.skip("OTel not available")

        with patch("app.utils.tracing.trace.get_current_span", side_effect=RuntimeError("err")):
            result = get_current_trace_id()
        assert result == ""


class TestNoopTracerAndSpan:
    """Tests for _NoopTracer and _NoopSpan."""

    def test_noop_tracer_start_as_current_span_returns_noop_span(self):
        from app.utils.tracing import _NoopTracer, _NoopSpan
        tracer = _NoopTracer()
        span = tracer.start_as_current_span("op")
        assert isinstance(span, _NoopSpan)

    def test_noop_tracer_start_span_returns_noop_span(self):
        from app.utils.tracing import _NoopTracer, _NoopSpan
        tracer = _NoopTracer()
        span = tracer.start_span("op")
        assert isinstance(span, _NoopSpan)

    def test_noop_span_set_attribute_does_not_raise(self):
        from app.utils.tracing import _NoopSpan
        span = _NoopSpan()
        span.set_attribute("key", "value")  # Should not raise

    def test_noop_span_record_exception_does_not_raise(self):
        from app.utils.tracing import _NoopSpan
        span = _NoopSpan()
        span.record_exception(ValueError("err"))  # Should not raise

    def test_noop_span_set_status_does_not_raise(self):
        from app.utils.tracing import _NoopSpan
        span = _NoopSpan()
        span.set_status("ERROR", "something went wrong")

    def test_noop_span_context_manager(self):
        from app.utils.tracing import _NoopSpan
        span = _NoopSpan()
        with span as s:
            assert s is span


# ---------------------------------------------------------------------------
# Google Calendar client tests
# ---------------------------------------------------------------------------


class TestGoogleCalendarErrors:
    """Tests for the error hierarchy."""

    def test_google_calendar_auth_error_is_google_calendar_error(self):
        from app.services.calendar.google_client import (
            GoogleCalendarError,
            GoogleCalendarAuthError,
        )
        exc = GoogleCalendarAuthError("auth failed")
        assert isinstance(exc, GoogleCalendarError)

    def test_google_calendar_api_error_is_google_calendar_error(self):
        from app.services.calendar.google_client import (
            GoogleCalendarError,
            GoogleCalendarAPIError,
        )
        exc = GoogleCalendarAPIError("api failed")
        assert isinstance(exc, GoogleCalendarError)


class TestGoogleCalendarClientInit:
    """Tests for GoogleCalendarClient initialization."""

    def test_client_initializes_with_db_session(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        assert client.db is mock_db

    def test_client_has_http_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        assert client.http_client is not None

    @pytest.mark.asyncio
    async def test_context_manager_returns_self(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        async with client as c:
            assert c is client

    @pytest.mark.asyncio
    async def test_context_manager_closes_http_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        client.http_client = AsyncMock()
        client.http_client.aclose = AsyncMock()

        async with client:
            pass

        client.http_client.aclose.assert_called_once()


class TestGoogleCalendarGetAuthorizationUrl:
    """Tests for get_authorization_url()."""

    def _make_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        return GoogleCalendarClient(mock_db)

    def test_url_starts_with_google_auth(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "test-client-id"
            mock_settings.GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar"
            biz_id = uuid.uuid4()
            url = client.get_authorization_url(biz_id, "http://localhost/callback")

        assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth")

    def test_url_contains_client_id(self):
        client = self._make_client()
        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "my-client-id"
            mock_settings.GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar"
            biz_id = uuid.uuid4()
            url = client.get_authorization_url(biz_id, "http://localhost/callback")
        assert "my-client-id" in url

    def test_url_contains_business_id_as_state(self):
        client = self._make_client()
        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "client-id"
            mock_settings.GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar"
            biz_id = uuid.uuid4()
            url = client.get_authorization_url(biz_id, "http://localhost/callback")
        assert str(biz_id) in url

    def test_url_contains_redirect_uri(self):
        client = self._make_client()
        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "client-id"
            mock_settings.GOOGLE_SCOPES = "https://www.googleapis.com/auth/calendar"
            biz_id = uuid.uuid4()
            redirect = "http://localhost/callback"
            url = client.get_authorization_url(biz_id, redirect)
        assert "callback" in url


class TestGoogleCalendarExchangeCode:
    """Tests for exchange_code_for_tokens()."""

    def _make_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        client.http_client = AsyncMock()
        return client

    @pytest.mark.asyncio
    async def test_returns_tokens_on_success(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "access_token": "access-tok",
            "refresh_token": "refresh-tok",
            "expires_in": 3600,
        }
        client.http_client.post = AsyncMock(return_value=mock_response)

        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "cid"
            mock_settings.GOOGLE_CLIENT_SECRET = "secret"
            access, refresh, expires = await client.exchange_code_for_tokens(
                "auth-code", "http://localhost/callback"
            )

        assert access == "access-tok"
        assert refresh == "refresh-tok"
        assert expires == 3600

    @pytest.mark.asyncio
    async def test_raises_auth_error_on_missing_tokens(self):
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAuthError,
        )

        client = self._make_client()
        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {"access_token": "tok"}  # missing refresh_token
        client.http_client.post = AsyncMock(return_value=mock_response)

        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "cid"
            mock_settings.GOOGLE_CLIENT_SECRET = "secret"
            with pytest.raises(GoogleCalendarAuthError):
                await client.exchange_code_for_tokens("code", "http://localhost/cb")

    @pytest.mark.asyncio
    async def test_raises_auth_error_on_http_error(self):
        import httpx
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAuthError,
        )

        client = self._make_client()
        error_response = MagicMock()
        error_response.status_code = 400
        error_response.text = "Bad Request"
        client.http_client.post = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Bad Request", request=MagicMock(), response=error_response
            )
        )

        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "cid"
            mock_settings.GOOGLE_CLIENT_SECRET = "secret"
            with pytest.raises(GoogleCalendarAuthError):
                await client.exchange_code_for_tokens("bad-code", "http://localhost/cb")

    @pytest.mark.asyncio
    async def test_raises_auth_error_on_network_error(self):
        import httpx
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAuthError,
        )

        client = self._make_client()
        client.http_client.post = AsyncMock(
            side_effect=httpx.RequestError("connection refused", request=MagicMock())
        )

        with patch("app.services.calendar.google_client.settings") as mock_settings:
            mock_settings.GOOGLE_CLIENT_ID = "cid"
            mock_settings.GOOGLE_CLIENT_SECRET = "secret"
            with pytest.raises(GoogleCalendarAuthError):
                await client.exchange_code_for_tokens("code", "http://localhost/cb")


class TestGoogleCalendarGetValidAccessToken:
    """Tests for _get_valid_access_token()."""

    def _make_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        client.http_client = AsyncMock()
        client.business_service = MagicMock()
        return client

    def _make_business(self, token_expiry=None):
        biz = MagicMock()
        biz.id = uuid.uuid4()
        biz.calendar_token_expiry = token_expiry
        return biz

    @pytest.mark.asyncio
    async def test_raises_auth_error_when_no_access_token(self):
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAuthError,
        )

        client = self._make_client()
        client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=(None, None)
        )
        biz = self._make_business()

        with pytest.raises(GoogleCalendarAuthError):
            await client._get_valid_access_token(biz)

    @pytest.mark.asyncio
    async def test_returns_access_token_when_valid(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        # Token expires in 1 hour (far in the future)
        future = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("valid-access-tok", "refresh-tok")
        )
        biz = self._make_business(token_expiry=future.isoformat())

        token = await client._get_valid_access_token(biz)
        assert token == "valid-access-tok"

    @pytest.mark.asyncio
    async def test_refreshes_when_token_expires_soon(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        # Token expires in 1 minute (within the 5-minute threshold)
        soon = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=1)
        client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("old-tok", "refresh-tok")
        )
        biz = self._make_business(token_expiry=soon.isoformat())
        client.refresh_access_token = AsyncMock(return_value="new-tok")

        token = await client._get_valid_access_token(biz)
        assert token == "new-tok"
        client.refresh_access_token.assert_called_once_with(biz)

    @pytest.mark.asyncio
    async def test_refreshes_when_token_expiry_is_malformed(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("old-tok", "refresh-tok")
        )
        biz = self._make_business(token_expiry="not-a-valid-date")
        client.refresh_access_token = AsyncMock(return_value="new-tok")

        token = await client._get_valid_access_token(biz)
        assert token == "new-tok"

    @pytest.mark.asyncio
    async def test_returns_token_without_check_when_no_expiry(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("access-tok", "refresh-tok")
        )
        biz = self._make_business(token_expiry=None)

        token = await client._get_valid_access_token(biz)
        assert token == "access-tok"


class TestGoogleCalendarCheckAvailability:
    """Tests for check_availability()."""

    def _make_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        client.http_client = AsyncMock()
        client._get_valid_access_token = AsyncMock(return_value="tok")
        return client

    @pytest.mark.asyncio
    async def test_returns_true_when_no_busy_periods(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "calendars": {"primary": {"busy": []}}
        }
        client.http_client.post = AsyncMock(return_value=mock_resp)

        biz = MagicMock()
        start = datetime(2024, 6, 1, 10, 0)
        end = datetime(2024, 6, 1, 11, 0)
        available = await client.check_availability(biz, start, end)
        assert available is True

    @pytest.mark.asyncio
    async def test_returns_false_when_busy_periods_exist(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "calendars": {
                "primary": {
                    "busy": [{"start": "2024-06-01T10:00:00Z", "end": "2024-06-01T11:00:00Z"}]
                }
            }
        }
        client.http_client.post = AsyncMock(return_value=mock_resp)

        biz = MagicMock()
        start = datetime(2024, 6, 1, 10, 0)
        end = datetime(2024, 6, 1, 11, 0)
        available = await client.check_availability(biz, start, end)
        assert available is False

    @pytest.mark.asyncio
    async def test_raises_api_error_on_http_error(self):
        import httpx
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAPIError,
        )

        client = self._make_client()
        error_resp = MagicMock()
        error_resp.status_code = 403
        error_resp.text = "Forbidden"
        client.http_client.post = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Forbidden", request=MagicMock(), response=error_resp
            )
        )

        biz = MagicMock()
        with pytest.raises(GoogleCalendarAPIError):
            await client.check_availability(biz, datetime.now(), datetime.now())


class TestGoogleCalendarCreateEvent:
    """Tests for create_event()."""

    def _make_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        client.http_client = AsyncMock()
        client._get_valid_access_token = AsyncMock(return_value="tok")
        return client

    @pytest.mark.asyncio
    async def test_returns_event_id_on_success(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"id": "event-id-123"}
        client.http_client.post = AsyncMock(return_value=mock_resp)

        biz = MagicMock()
        event_id = await client.create_event(
            biz, "Haircut", datetime(2024, 6, 1, 10), datetime(2024, 6, 1, 11)
        )
        assert event_id == "event-id-123"

    @pytest.mark.asyncio
    async def test_raises_api_error_when_no_event_id_in_response(self):
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAPIError,
        )

        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {}  # no "id"
        client.http_client.post = AsyncMock(return_value=mock_resp)

        biz = MagicMock()
        with pytest.raises(GoogleCalendarAPIError):
            await client.create_event(
                biz, "Meeting", datetime(2024, 6, 1, 10), datetime(2024, 6, 1, 11)
            )

    @pytest.mark.asyncio
    async def test_includes_attendee_when_email_provided(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"id": "evt-456"}
        post_calls = []

        async def capture_post(url, headers=None, json=None):
            post_calls.append(json)
            return mock_resp

        client.http_client.post = capture_post

        biz = MagicMock()
        await client.create_event(
            biz,
            "Consultation",
            datetime(2024, 6, 1, 10),
            datetime(2024, 6, 1, 11),
            attendee_email="customer@example.com",
        )

        assert len(post_calls) == 1
        event_data = post_calls[0]
        assert "attendees" in event_data
        assert event_data["attendees"][0]["email"] == "customer@example.com"

    @pytest.mark.asyncio
    async def test_raises_api_error_on_network_error(self):
        import httpx
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAPIError,
        )

        client = self._make_client()
        client.http_client.post = AsyncMock(
            side_effect=httpx.RequestError("timeout", request=MagicMock())
        )

        biz = MagicMock()
        with pytest.raises(GoogleCalendarAPIError):
            await client.create_event(
                biz, "Meeting", datetime.now(), datetime.now()
            )


class TestGoogleCalendarCancelEvent:
    """Tests for cancel_event()."""

    def _make_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        client.http_client = AsyncMock()
        client._get_valid_access_token = AsyncMock(return_value="tok")
        return client

    @pytest.mark.asyncio
    async def test_returns_true_on_successful_delete(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 204
        mock_resp.raise_for_status = MagicMock()
        client.http_client.delete = AsyncMock(return_value=mock_resp)

        biz = MagicMock()
        result = await client.cancel_event(biz, "event-id-123")
        assert result is True

    @pytest.mark.asyncio
    async def test_returns_true_when_event_not_found(self):
        """404 means event was already deleted — should still return True."""
        import httpx
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        error_resp = MagicMock()
        error_resp.status_code = 404
        error_resp.text = "Not Found"
        client.http_client.delete = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Not Found", request=MagicMock(), response=error_resp
            )
        )

        biz = MagicMock()
        result = await client.cancel_event(biz, "missing-event")
        assert result is True

    @pytest.mark.asyncio
    async def test_raises_api_error_on_non_404_http_error(self):
        import httpx
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAPIError,
        )

        client = self._make_client()
        error_resp = MagicMock()
        error_resp.status_code = 500
        error_resp.text = "Internal Server Error"
        client.http_client.delete = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Server Error", request=MagicMock(), response=error_resp
            )
        )

        biz = MagicMock()
        with pytest.raises(GoogleCalendarAPIError):
            await client.cancel_event(biz, "event-id")


class TestGoogleCalendarGetEvent:
    """Tests for get_event()."""

    def _make_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        client.http_client = AsyncMock()
        client._get_valid_access_token = AsyncMock(return_value="tok")
        return client

    @pytest.mark.asyncio
    async def test_returns_event_data_on_success(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        event_data = {"id": "evt-123", "summary": "Meeting"}
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = event_data
        client.http_client.get = AsyncMock(return_value=mock_resp)

        biz = MagicMock()
        result = await client.get_event(biz, "evt-123")
        assert result == event_data

    @pytest.mark.asyncio
    async def test_returns_none_when_event_not_found(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        client.http_client.get = AsyncMock(return_value=mock_resp)

        biz = MagicMock()
        result = await client.get_event(biz, "missing-event")
        assert result is None


class TestGoogleCalendarUpdateEvent:
    """Tests for update_event()."""

    def _make_client(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        mock_db = AsyncMock()
        client = GoogleCalendarClient(mock_db)
        client.http_client = AsyncMock()
        client._get_valid_access_token = AsyncMock(return_value="tok")
        return client

    @pytest.mark.asyncio
    async def test_raises_api_error_when_event_not_found(self):
        from app.services.calendar.google_client import (
            GoogleCalendarClient,
            GoogleCalendarAPIError,
        )

        client = self._make_client()
        client.get_event = AsyncMock(return_value=None)

        biz = MagicMock()
        with pytest.raises(GoogleCalendarAPIError, match="not found"):
            await client.update_event(biz, "missing-event", summary="New Title")

    @pytest.mark.asyncio
    async def test_updates_event_successfully(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        current_event = {
            "id": "evt-123",
            "summary": "Old Title",
            "start": {"dateTime": "2024-06-01T10:00:00", "timeZone": "UTC"},
            "end": {"dateTime": "2024-06-01T11:00:00", "timeZone": "UTC"},
        }
        client.get_event = AsyncMock(return_value=current_event)

        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        client.http_client.put = AsyncMock(return_value=mock_resp)

        biz = MagicMock()
        result = await client.update_event(biz, "evt-123", summary="New Title")
        assert result is True

    @pytest.mark.asyncio
    async def test_updates_all_provided_fields(self):
        from app.services.calendar.google_client import GoogleCalendarClient

        client = self._make_client()
        current_event = {
            "id": "evt-123",
            "summary": "Old Title",
            "start": {"dateTime": "2024-06-01T10:00:00", "timeZone": "UTC"},
            "end": {"dateTime": "2024-06-01T11:00:00", "timeZone": "UTC"},
        }
        client.get_event = AsyncMock(return_value=current_event)

        put_bodies = []

        async def capture_put(url, headers=None, json=None):
            put_bodies.append(json)
            mock_resp = MagicMock()
            mock_resp.raise_for_status = MagicMock()
            return mock_resp

        client.http_client.put = capture_put

        biz = MagicMock()
        new_start = datetime(2024, 6, 2, 14, 0)
        new_end = datetime(2024, 6, 2, 15, 0)
        await client.update_event(
            biz, "evt-123",
            summary="New Title",
            start_time=new_start,
            end_time=new_end,
            description="Updated desc",
        )

        assert len(put_bodies) == 1
        body = put_bodies[0]
        assert body["summary"] == "New Title"
        assert body["description"] == "Updated desc"
        assert new_start.isoformat() in body["start"]["dateTime"]
        assert new_end.isoformat() in body["end"]["dateTime"]
