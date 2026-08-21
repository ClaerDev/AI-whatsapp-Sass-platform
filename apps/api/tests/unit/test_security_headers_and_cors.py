"""Unit tests for SecurityHeadersMiddleware and CORS configuration.

Validates that:
- Security headers are present on every response (Requirements: 16.4)
- HSTS is emitted in production-like environments but NOT in development
- CORS is restricted to the configured allowed origins

Requirements: 16.4
"""

import sys
import types
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_app(environment: str = "development") -> FastAPI:
    """Create a minimal FastAPI app with SecurityHeadersMiddleware attached."""
    # Local import so the environment arg influences middleware construction
    from app.middleware.security_headers_middleware import SecurityHeadersMiddleware

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware, environment=environment)

    @app.get("/test")
    async def test_route():
        return {"ok": True}

    return app


# ---------------------------------------------------------------------------
# Security headers — development environment (no HSTS)
# ---------------------------------------------------------------------------


class TestSecurityHeadersDevelopment:
    """Security headers are injected in development; HSTS is suppressed."""

    def setup_method(self):
        self.client = TestClient(_make_app(environment="development"))

    def test_x_content_type_options_present(self):
        response = self.client.get("/test")
        assert response.headers.get("X-Content-Type-Options") == "nosniff"

    def test_x_frame_options_present(self):
        response = self.client.get("/test")
        assert response.headers.get("X-Frame-Options") == "DENY"

    def test_x_xss_protection_present(self):
        response = self.client.get("/test")
        assert response.headers.get("X-XSS-Protection") == "1; mode=block"

    def test_referrer_policy_present(self):
        response = self.client.get("/test")
        assert (
            response.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        )

    def test_csp_present(self):
        response = self.client.get("/test")
        csp = response.headers.get("Content-Security-Policy", "")
        assert "frame-ancestors 'none'" in csp

    def test_permissions_policy_present(self):
        response = self.client.get("/test")
        policy = response.headers.get("Permissions-Policy", "")
        assert "camera=()" in policy
        assert "microphone=()" in policy

    def test_hsts_absent_in_development(self):
        """HSTS must NOT be emitted in development to avoid breaking HTTP dev."""
        response = self.client.get("/test")
        assert "Strict-Transport-Security" not in response.headers


# ---------------------------------------------------------------------------
# Security headers — production environment (HSTS required)
# ---------------------------------------------------------------------------


class TestSecurityHeadersProduction:
    """In production-like environments HSTS must be present."""

    def setup_method(self):
        self.client = TestClient(_make_app(environment="production"))

    def test_hsts_present_in_production(self):
        response = self.client.get("/test")
        hsts = response.headers.get("Strict-Transport-Security", "")
        assert "max-age=" in hsts
        assert "includeSubDomains" in hsts

    def test_hsts_max_age_at_least_one_year(self):
        response = self.client.get("/test")
        hsts = response.headers.get("Strict-Transport-Security", "")
        max_age_part = [p for p in hsts.split(";") if "max-age=" in p]
        assert max_age_part, "max-age directive missing from HSTS"
        max_age = int(max_age_part[0].strip().split("=")[1])
        # Minimum 1 year as per HSTS best practices
        assert max_age >= 31_536_000

    def test_all_base_security_headers_still_present_in_production(self):
        response = self.client.get("/test")
        assert response.headers.get("X-Content-Type-Options") == "nosniff"
        assert response.headers.get("X-Frame-Options") == "DENY"
        assert response.headers.get("X-XSS-Protection") == "1; mode=block"


# ---------------------------------------------------------------------------
# Security headers — staging / other named environments
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("env", ["staging", "production", "prod"])
def test_hsts_emitted_for_non_dev_environments(env: str):
    client = TestClient(_make_app(environment=env))
    response = client.get("/test")
    assert "Strict-Transport-Security" in response.headers, (
        f"HSTS should be present for environment={env!r}"
    )


@pytest.mark.parametrize("env", ["development", "dev", "test"])
def test_hsts_suppressed_for_dev_and_test_environments(env: str):
    client = TestClient(_make_app(environment=env))
    response = client.get("/test")
    assert "Strict-Transport-Security" not in response.headers, (
        f"HSTS should be absent for environment={env!r}"
    )


# ---------------------------------------------------------------------------
# Route-level header override should be respected
# ---------------------------------------------------------------------------


def test_route_level_header_not_overwritten():
    """Middleware must not overwrite a header already set by the route handler."""
    from app.middleware.security_headers_middleware import SecurityHeadersMiddleware
    from fastapi.responses import JSONResponse

    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware, environment="development")

    @app.get("/custom")
    async def custom_header_route():
        return JSONResponse(
            content={"ok": True},
            headers={"X-Frame-Options": "SAMEORIGIN"},
        )

    client = TestClient(app)
    response = client.get("/custom")
    # Middleware should preserve the route-set value, not override with DENY
    assert response.headers.get("X-Frame-Options") == "SAMEORIGIN"


# ---------------------------------------------------------------------------
# CORS configuration — ALLOWED_ORIGINS is used (Requirements: 16.4)
# ---------------------------------------------------------------------------


class TestCORSConfiguration:
    """CORS middleware uses ALLOWED_ORIGINS from settings, not a wildcard."""

    def setup_method(self):
        from app.core.config import settings
        self.settings = settings

    def test_allowed_origins_is_configured(self):
        """ALLOWED_ORIGINS setting must exist and be a list."""
        assert isinstance(self.settings.ALLOWED_ORIGINS, list)
        assert len(self.settings.ALLOWED_ORIGINS) > 0

    def test_allowed_origins_are_not_wildcard(self):
        """Production CORS must never allow * as an origin."""
        assert "*" not in self.settings.ALLOWED_ORIGINS

    def test_cors_origins_default_contains_localhost(self):
        """Default dev configuration should include localhost origins."""
        has_localhost = any(
            "localhost" in origin for origin in self.settings.ALLOWED_ORIGINS
        )
        assert has_localhost, (
            "Default ALLOWED_ORIGINS should contain at least one localhost origin "
            "for local development"
        )
