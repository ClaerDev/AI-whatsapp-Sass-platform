"""
Unit tests for app.utils.retry — timeout configuration and retry/backoff logic.

Requirements validated: 9.6, 19.4
"""

import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.utils.retry import (
    DEFAULT_BASE_DELAY,
    DEFAULT_MAX_DELAY,
    DEFAULT_MAX_RETRIES,
    RETRYABLE_STATUS_CODES,
    ServiceTimeouts,
    _compute_backoff,
    _is_retryable_httpx_error,
    call_with_retry,
    with_retry,
)


# ---------------------------------------------------------------------------
# ServiceTimeouts
# ---------------------------------------------------------------------------


class TestServiceTimeouts:
    """Validate per-service timeout configuration (Requirement 9.6)."""

    def test_whatsapp_timeout_returns_httpx_timeout(self):
        timeout = ServiceTimeouts.for_service("whatsapp")
        assert isinstance(timeout, httpx.Timeout)

    def test_google_calendar_timeout_returns_httpx_timeout(self):
        timeout = ServiceTimeouts.for_service("google_calendar")
        assert isinstance(timeout, httpx.Timeout)

    def test_openai_timeout_returns_httpx_timeout(self):
        timeout = ServiceTimeouts.for_service("openai")
        assert isinstance(timeout, httpx.Timeout)

    def test_unknown_service_returns_default_timeout(self):
        timeout = ServiceTimeouts.for_service("unknown_service")
        assert isinstance(timeout, httpx.Timeout)

    def test_calendar_alias_works(self):
        """'calendar' is an alias for 'google_calendar'."""
        t1 = ServiceTimeouts.for_service("calendar")
        t2 = ServiceTimeouts.for_service("google_calendar")
        assert t1.connect == t2.connect
        assert t1.read == t2.read

    def test_openai_read_timeout_is_longer_than_whatsapp(self):
        """OpenAI streaming needs more time than WhatsApp."""
        openai_t = ServiceTimeouts.for_service("openai")
        wa_t = ServiceTimeouts.for_service("whatsapp")
        assert openai_t.read > wa_t.read

    def test_connect_timeouts_are_defined(self):
        for service in ("whatsapp", "google_calendar", "openai"):
            t = ServiceTimeouts.for_service(service)
            assert t.connect is not None
            assert t.connect > 0

    def test_read_timeouts_are_defined(self):
        for service in ("whatsapp", "google_calendar", "openai"):
            t = ServiceTimeouts.for_service(service)
            assert t.read is not None
            assert t.read > 0


# ---------------------------------------------------------------------------
# _compute_backoff
# ---------------------------------------------------------------------------


class TestComputeBackoff:
    """Validate exponential backoff calculation."""

    def test_first_attempt_no_jitter(self):
        delay = _compute_backoff(0, base=1.0, cap=60.0, jitter=False)
        assert delay == 1.0

    def test_second_attempt_no_jitter(self):
        delay = _compute_backoff(1, base=1.0, cap=60.0, jitter=False)
        assert delay == 2.0

    def test_third_attempt_no_jitter(self):
        delay = _compute_backoff(2, base=1.0, cap=60.0, jitter=False)
        assert delay == 4.0

    def test_delay_capped_at_max(self):
        # Attempt 10 → 1024 s, but capped at 60 s
        delay = _compute_backoff(10, base=1.0, cap=60.0, jitter=False)
        assert delay == 60.0

    def test_jitter_within_bounds(self):
        """Jitter variant must stay in [0, cap]."""
        for attempt in range(5):
            delay = _compute_backoff(attempt, base=1.0, cap=60.0, jitter=True)
            exponential = min(60.0, 1.0 * (2**attempt))
            assert 0.0 <= delay <= exponential + 1e-9  # small float tolerance


# ---------------------------------------------------------------------------
# _is_retryable_httpx_error
# ---------------------------------------------------------------------------


class TestIsRetryableHttpxError:
    """Validate the transient-failure detection logic."""

    def test_timeout_is_retryable(self):
        exc = httpx.TimeoutException("timeout")
        assert _is_retryable_httpx_error(exc) is True

    def test_connect_error_is_retryable(self):
        exc = httpx.ConnectError("refused")
        assert _is_retryable_httpx_error(exc) is True

    def test_network_error_is_retryable(self):
        exc = httpx.NetworkError("network error")
        assert _is_retryable_httpx_error(exc) is True

    def test_remote_protocol_error_is_retryable(self):
        exc = httpx.RemoteProtocolError("protocol error")
        assert _is_retryable_httpx_error(exc) is True

    @pytest.mark.parametrize("status_code", sorted(RETRYABLE_STATUS_CODES))
    def test_retryable_status_codes(self, status_code):
        request = httpx.Request("GET", "https://example.com")
        response = httpx.Response(status_code, request=request)
        exc = httpx.HTTPStatusError("error", request=request, response=response)
        assert _is_retryable_httpx_error(exc) is True

    @pytest.mark.parametrize("status_code", [400, 401, 403, 404, 422])
    def test_client_errors_not_retryable(self, status_code):
        request = httpx.Request("GET", "https://example.com")
        response = httpx.Response(status_code, request=request)
        exc = httpx.HTTPStatusError("error", request=request, response=response)
        assert _is_retryable_httpx_error(exc) is False

    def test_non_httpx_error_not_retryable(self):
        exc = ValueError("something else")
        assert _is_retryable_httpx_error(exc) is False


# ---------------------------------------------------------------------------
# with_retry decorator
# ---------------------------------------------------------------------------


class TestWithRetryDecorator:
    """Validate retry decorator behaviour (Requirements 9.6, 19.4)."""

    async def test_success_on_first_attempt(self):
        call_count = 0

        @with_retry(service_name="test", max_retries=3)
        async def fn():
            nonlocal call_count
            call_count += 1
            return "ok"

        result = await fn()
        assert result == "ok"
        assert call_count == 1

    async def test_retries_on_transient_error_then_succeeds(self):
        call_count = 0

        @with_retry(service_name="test", max_retries=3, base_delay=0.0, jitter=False)
        async def fn():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise httpx.ConnectError("refused")
            return "ok"

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            result = await fn()

        assert result == "ok"
        assert call_count == 3

    async def test_raises_after_max_retries_exhausted(self):
        call_count = 0

        @with_retry(service_name="test", max_retries=2, base_delay=0.0, jitter=False)
        async def fn():
            nonlocal call_count
            call_count += 1
            raise httpx.ConnectError("refused")

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(httpx.ConnectError):
                await fn()

        # 1 initial + 2 retries = 3 total
        assert call_count == 3

    async def test_non_retryable_error_raised_immediately(self):
        call_count = 0
        request = httpx.Request("POST", "https://example.com")
        response = httpx.Response(400, request=request)

        @with_retry(service_name="test", max_retries=3, base_delay=0.0, jitter=False)
        async def fn():
            nonlocal call_count
            call_count += 1
            raise httpx.HTTPStatusError("bad request", request=request, response=response)

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(httpx.HTTPStatusError):
                await fn()

        # No retries — 400 is a client error
        assert call_count == 1

    async def test_timeout_is_retried(self):
        call_count = 0

        @with_retry(service_name="test", max_retries=2, base_delay=0.0, jitter=False)
        async def fn():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise httpx.TimeoutException("timed out")
            return "ok"

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            result = await fn()

        assert result == "ok"
        assert call_count == 2

    async def test_sleep_is_called_between_retries(self):
        @with_retry(service_name="test", max_retries=2, base_delay=1.0, jitter=False)
        async def fn():
            raise httpx.ConnectError("refused")

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            with pytest.raises(httpx.ConnectError):
                await fn()

        # Sleep should be called once per retry (2 retries = 2 sleeps)
        assert mock_sleep.call_count == 2

    async def test_custom_retryable_predicate(self):
        """A custom predicate can make ValueError retryable."""
        call_count = 0

        @with_retry(
            service_name="test",
            max_retries=1,
            base_delay=0.0,
            jitter=False,
            retryable_predicate=lambda e: isinstance(e, ValueError),
        )
        async def fn():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise ValueError("transient")
            return "ok"

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            result = await fn()

        assert result == "ok"
        assert call_count == 2

    async def test_logs_warning_on_retry(self, caplog):
        import logging

        @with_retry(service_name="my_service", max_retries=1, base_delay=0.0, jitter=False)
        async def fn():
            raise httpx.ConnectError("refused")

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(httpx.ConnectError):
                with caplog.at_level(logging.WARNING, logger="app.utils.retry"):
                    await fn()

        # Should have logged at least one WARNING about transient error / retry
        warning_messages = [r.message for r in caplog.records if r.levelno >= logging.WARNING]
        assert any("my_service" in m for m in warning_messages)

    async def test_logs_error_when_retries_exhausted(self, caplog):
        import logging

        @with_retry(service_name="failing_svc", max_retries=1, base_delay=0.0, jitter=False)
        async def fn():
            raise httpx.ConnectError("refused")

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(httpx.ConnectError):
                with caplog.at_level(logging.ERROR, logger="app.utils.retry"):
                    await fn()

        error_messages = [r.message for r in caplog.records if r.levelno >= logging.ERROR]
        assert any("failing_svc" in m for m in error_messages)

    async def test_preserves_function_return_value(self):
        @with_retry(service_name="test")
        async def fn(x: int, y: int) -> int:
            return x + y

        assert await fn(3, 4) == 7

    async def test_preserves_function_name(self):
        @with_retry(service_name="test")
        async def my_awesome_function():
            pass

        assert my_awesome_function.__name__ == "my_awesome_function"

    async def test_zero_retries_raises_immediately(self):
        call_count = 0

        @with_retry(service_name="test", max_retries=0)
        async def fn():
            nonlocal call_count
            call_count += 1
            raise httpx.ConnectError("refused")

        with pytest.raises(httpx.ConnectError):
            await fn()

        assert call_count == 1

    async def test_server_error_500_is_retried(self):
        call_count = 0
        request = httpx.Request("POST", "https://example.com")
        response = httpx.Response(500, request=request)

        @with_retry(service_name="test", max_retries=1, base_delay=0.0, jitter=False)
        async def fn():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise httpx.HTTPStatusError("server error", request=request, response=response)
            return "ok"

        with patch("app.utils.retry.asyncio.sleep", new_callable=AsyncMock):
            result = await fn()

        assert result == "ok"
        assert call_count == 2


# ---------------------------------------------------------------------------
# Default constants
# ---------------------------------------------------------------------------


class TestDefaultConstants:
    """Ensure default constants are sane."""

    def test_max_retries_positive(self):
        assert DEFAULT_MAX_RETRIES > 0

    def test_base_delay_positive(self):
        assert DEFAULT_BASE_DELAY > 0

    def test_max_delay_greater_than_base(self):
        assert DEFAULT_MAX_DELAY > DEFAULT_BASE_DELAY

    def test_retryable_status_codes_includes_5xx(self):
        assert 500 in RETRYABLE_STATUS_CODES
        assert 503 in RETRYABLE_STATUS_CODES

    def test_retryable_status_codes_includes_429(self):
        assert 429 in RETRYABLE_STATUS_CODES
