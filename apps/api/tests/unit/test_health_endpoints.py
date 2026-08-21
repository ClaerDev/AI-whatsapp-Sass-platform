"""Unit tests for health check endpoints.

Tests cover:
- GET /api/v1/health (liveness probe)
- GET /api/v1/health/ready (readiness probe — happy path and failure paths)

Requirements: 10.7
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers — build a minimal test app that mounts only the health router
# ---------------------------------------------------------------------------


def _make_test_client():
    """Create a FastAPI TestClient with only the health router mounted."""
    from fastapi import FastAPI
    from app.api.v1.health import router

    mini_app = FastAPI()
    mini_app.include_router(router)
    return TestClient(mini_app)


# ---------------------------------------------------------------------------
# Liveness tests
# ---------------------------------------------------------------------------


class TestLiveness:
    """Tests for GET /health (liveness probe)."""

    def test_returns_200(self):
        """Liveness probe always returns HTTP 200."""
        client = _make_test_client()
        response = client.get("/health")
        assert response.status_code == 200

    def test_response_body_has_status_alive(self):
        """Liveness body contains status='alive'."""
        client = _make_test_client()
        body = client.get("/health").json()
        assert body["status"] == "alive"

    def test_response_body_has_app_metadata(self):
        """Liveness body includes app name, version, and environment."""
        client = _make_test_client()
        body = client.get("/health").json()
        assert "app" in body
        assert "version" in body
        assert "environment" in body

    def test_response_body_has_uptime(self):
        """Liveness body includes uptime_seconds field."""
        client = _make_test_client()
        body = client.get("/health").json()
        assert "uptime_seconds" in body
        assert isinstance(body["uptime_seconds"], (int, float))
        assert body["uptime_seconds"] >= 0

    def test_no_database_calls(self):
        """Liveness probe must not make any database calls."""
        client = _make_test_client()
        with patch("app.api.v1.health.AsyncSessionLocal") as mock_session:
            client.get("/health")
        mock_session.assert_not_called()


# ---------------------------------------------------------------------------
# Readiness — healthy path
# ---------------------------------------------------------------------------


class TestReadinessHealthy:
    """Tests for GET /health/ready when all dependencies are healthy."""

    def _mock_healthy_session(self):
        """Return a context-manager mock that simulates a healthy DB session."""
        mock_result = MagicMock()
        mock_result.fetchone.return_value = ("vector",)  # pgvector row found

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        return mock_session

    def test_returns_200_when_all_checks_pass(self):
        """Readiness returns HTTP 200 when DB and pgvector are healthy."""
        client = _make_test_client()
        session = self._mock_healthy_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            response = client.get("/health/ready")
        assert response.status_code == 200

    def test_status_is_ready(self):
        """Readiness body has status='ready' on success."""
        client = _make_test_client()
        session = self._mock_healthy_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = client.get("/health/ready").json()
        assert body["status"] == "ready"

    def test_checks_contain_database_ok(self):
        """checks.database.status is 'ok' when DB query succeeds."""
        client = _make_test_client()
        session = self._mock_healthy_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = client.get("/health/ready").json()
        assert body["checks"]["database"]["status"] == "ok"

    def test_checks_contain_pgvector_ok(self):
        """checks.pgvector.status is 'ok' when extension is present."""
        client = _make_test_client()
        session = self._mock_healthy_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = client.get("/health/ready").json()
        assert body["checks"]["pgvector"]["status"] == "ok"

    def test_response_includes_app_metadata(self):
        """Readiness body includes app, version, environment, uptime_seconds."""
        client = _make_test_client()
        session = self._mock_healthy_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = client.get("/health/ready").json()
        for key in ("app", "version", "environment", "uptime_seconds"):
            assert key in body, f"Missing key: {key}"

    def test_latency_ms_is_present_and_non_negative(self):
        """checks.database.latency_ms is a non-negative number."""
        client = _make_test_client()
        session = self._mock_healthy_session()
        with patch("app.api.v1.health.AsyncSessionLocal", return_value=session):
            body = client.get("/health/ready").json()
        latency = body["checks"]["database"]["latency_ms"]
        assert isinstance(latency, (int, float))
        assert latency >= 0


# ---------------------------------------------------------------------------
# Readiness — failure paths
# ---------------------------------------------------------------------------


class TestReadinessUnhealthy:
    """Tests for GET /health/ready when dependencies are degraded."""

    def test_returns_503_when_database_unreachable(self):
        """Readiness returns HTTP 503 when the DB connection fails."""
        client = _make_test_client()

        # Make the session raise on connect
        failing_session = AsyncMock()
        failing_session.__aenter__ = AsyncMock(side_effect=ConnectionRefusedError("DB down"))
        failing_session.__aexit__ = AsyncMock(return_value=False)

        with patch("app.api.v1.health.AsyncSessionLocal", return_value=failing_session):
            response = client.get("/health/ready")
        assert response.status_code == 503

    def test_status_is_not_ready_when_db_fails(self):
        """Body status is 'not_ready' when DB fails."""
        client = _make_test_client()

        failing_session = AsyncMock()
        failing_session.__aenter__ = AsyncMock(side_effect=ConnectionRefusedError("DB down"))
        failing_session.__aexit__ = AsyncMock(return_value=False)

        with patch("app.api.v1.health.AsyncSessionLocal", return_value=failing_session):
            body = client.get("/health/ready").json()
        assert body["status"] == "not_ready"

    def test_database_check_shows_error(self):
        """checks.database.status is 'error' when DB connection fails."""
        client = _make_test_client()

        failing_session = AsyncMock()
        failing_session.__aenter__ = AsyncMock(side_effect=RuntimeError("connection refused"))
        failing_session.__aexit__ = AsyncMock(return_value=False)

        with patch("app.api.v1.health.AsyncSessionLocal", return_value=failing_session):
            body = client.get("/health/ready").json()
        assert body["checks"]["database"]["status"] == "error"
        assert "error" in body["checks"]["database"]

    def test_returns_503_when_pgvector_missing(self):
        """Readiness returns HTTP 503 when pgvector extension is not installed."""
        client = _make_test_client()

        # First call (SELECT 1) succeeds; second call (pg_extension query) returns no row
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
                if call_count == 1:
                    # First call: SELECT 1 — succeed
                    result.fetchone.return_value = (1,)
                else:
                    # Second call: pg_extension query — no row (extension missing)
                    result.fetchone.return_value = None
                return result

        with patch("app.api.v1.health.AsyncSessionLocal", side_effect=_MockSession):
            response = client.get("/health/ready")
        assert response.status_code == 503

    def test_pgvector_check_shows_error_when_missing(self):
        """checks.pgvector.status is 'error' when extension row is absent."""
        client = _make_test_client()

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
                if call_count == 1:
                    result.fetchone.return_value = (1,)
                else:
                    result.fetchone.return_value = None
                return result

        with patch("app.api.v1.health.AsyncSessionLocal", side_effect=_MockSession):
            body = client.get("/health/ready").json()
        assert body["checks"]["pgvector"]["status"] == "error"

    def test_checks_field_always_present(self):
        """The 'checks' key is always present in readiness response."""
        client = _make_test_client()

        failing_session = AsyncMock()
        failing_session.__aenter__ = AsyncMock(side_effect=OSError("network error"))
        failing_session.__aexit__ = AsyncMock(return_value=False)

        with patch("app.api.v1.health.AsyncSessionLocal", return_value=failing_session):
            body = client.get("/health/ready").json()
        assert "checks" in body
