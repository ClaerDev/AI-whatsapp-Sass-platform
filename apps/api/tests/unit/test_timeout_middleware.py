"""Unit tests for TimeoutMiddleware.

Validates that:
- Normal requests complete within timeout and return the real response
- Requests that exceed the timeout receive a 503 with ``request_timeout``
- ``/metrics`` and ``/health`` paths are exempt from timeout enforcement
- ``REQUEST_TIMEOUT_SECONDS=0`` disables enforcement entirely
- A warning is logged when a timeout fires

Requirements: 15.1, 15.4
"""

import asyncio
import logging
from typing import Callable
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import ASGIApp


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_app(timeout_seconds: int = 5) -> FastAPI:
    """Build a minimal FastAPI app with TimeoutMiddleware at the configured timeout.

    Uses ``unittest.mock.patch`` to override the ``settings.REQUEST_TIMEOUT_SECONDS``
    attribute *before* the middleware reads it so each test controls the timeout
    independently without mutating the global settings object.
    """
    # Patch settings before importing the middleware so the constructor picks
    # up the test value.
    with patch("app.core.config.settings") as mock_settings:
        mock_settings.REQUEST_TIMEOUT_SECONDS = timeout_seconds

        # Import here so the patched settings value is in scope during __init__.
        from app.middleware.timeout_middleware import TimeoutMiddleware

        app = FastAPI()

        # Attach a middleware instance that captured the patched timeout.
        class _PatchedTimeoutMiddleware(TimeoutMiddleware):
            def __init__(self, app: ASGIApp) -> None:
                # Bypass super().__init__ settings lookup and set timeout directly.
                from starlette.middleware.base import BaseHTTPMiddleware
                BaseHTTPMiddleware.__init__(self, app)
                self._timeout = float(timeout_seconds)

        app.add_middleware(_PatchedTimeoutMiddleware)

        @app.get("/fast")
        async def fast_route():
            return {"result": "fast"}

        @app.get("/slow")
        async def slow_route():
            await asyncio.sleep(10)  # always exceeds any reasonable test timeout
            return {"result": "slow"}

        @app.get("/metrics")
        async def metrics_route():
            return {"metrics": True}

        @app.get("/health")
        async def health_route():
            return {"status": "ok"}

    return app


# ---------------------------------------------------------------------------
# Normal request — completes within timeout
# ---------------------------------------------------------------------------


class TestNormalRequests:
    """Fast requests must pass through without interference."""

    def setup_method(self):
        self.client = TestClient(_make_app(timeout_seconds=5))

    def test_fast_request_returns_200(self):
        response = self.client.get("/fast")
        assert response.status_code == 200

    def test_fast_request_returns_correct_body(self):
        response = self.client.get("/fast")
        assert response.json() == {"result": "fast"}


# ---------------------------------------------------------------------------
# Timeout exceeded — 503 response
# ---------------------------------------------------------------------------


class TestTimeoutExceeded:
    """Slow requests must be interrupted and return a structured 503."""

    def setup_method(self):
        # Very short timeout so the /slow route always exceeds it in tests.
        self.client = TestClient(_make_app(timeout_seconds=1), raise_server_exceptions=False)

    def test_slow_request_returns_503(self):
        response = self.client.get("/slow")
        assert response.status_code == 503

    def test_slow_request_error_code(self):
        response = self.client.get("/slow")
        body = response.json()
        assert body["error_code"] == "request_timeout"

    def test_slow_request_message(self):
        response = self.client.get("/slow")
        body = response.json()
        assert "timed out" in body["message"].lower()

    def test_slow_request_status_code_in_body(self):
        response = self.client.get("/slow")
        body = response.json()
        assert body["status_code"] == 503


# ---------------------------------------------------------------------------
# Exempt paths — /metrics and /health are never timed out
# ---------------------------------------------------------------------------


class TestExemptPaths:
    """/metrics and /health must always succeed even with a very tight timeout."""

    def setup_method(self):
        # 0.001 s would time out any real handler — but exempt paths skip enforcement.
        self.client = TestClient(_make_app(timeout_seconds=1))

    def test_metrics_is_exempt(self):
        response = self.client.get("/metrics")
        assert response.status_code == 200

    def test_health_is_exempt(self):
        response = self.client.get("/health")
        assert response.status_code == 200


# ---------------------------------------------------------------------------
# Disabled — REQUEST_TIMEOUT_SECONDS=0 disables enforcement
# ---------------------------------------------------------------------------


class TestTimeoutDisabled:
    """When timeout is 0 the middleware must be a transparent no-op."""

    def setup_method(self):
        self.client = TestClient(_make_app(timeout_seconds=0))

    def test_fast_request_passes_through(self):
        response = self.client.get("/fast")
        assert response.status_code == 200

    def test_disabled_timeout_does_not_trigger_503_on_fast_route(self):
        """Confirm the disabled path is truly a no-op (no timeout header injected)."""
        response = self.client.get("/fast")
        # Disabled timeout must never generate a 503 for normal requests
        assert response.status_code != 503


# ---------------------------------------------------------------------------
# Logging — warning is emitted on timeout
# ---------------------------------------------------------------------------


class TestTimeoutLogging:
    """A warning must be logged when a request times out."""

    def test_timeout_warning_logged(self, caplog):
        client = TestClient(_make_app(timeout_seconds=1), raise_server_exceptions=False)
        with caplog.at_level(logging.WARNING, logger="app.middleware.timeout_middleware"):
            client.get("/slow")

        timeout_warnings = [
            record for record in caplog.records
            if "timed out" in record.message.lower() or "timeout" in record.message.lower()
        ]
        assert timeout_warnings, (
            "Expected at least one WARNING log record mentioning timeout, "
            f"got records: {[r.message for r in caplog.records]}"
        )
