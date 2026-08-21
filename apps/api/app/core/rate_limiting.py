"""Rate limiting configuration for the AI Receptionist Platform.

Uses ``slowapi`` (the standard FastAPI/Starlette rate limiting library built
on top of the ``limits`` package) to enforce per-IP and per-tenant limits.

Two limit tiers are defined:

1. **Default / IP-based** — applied globally to all routes via the limiter's
   ``default_limits`` parameter.  Uses the client's IP address as the key.
   Default: 100 requests per minute per IP.

2. **Per-tenant strict** — applied explicitly to AI-heavy endpoints (e.g.
   conversation webhooks).  Uses the ``tenant_id`` extracted from the JWT
   as the key, falling back to the client IP when no tenant context exists.
   Default: 60 requests per minute per tenant.

Both limits are configurable via environment variables:

- ``RATE_LIMIT_PER_MINUTE``  — IP-based default limit (default: 100)
- ``RATE_LIMIT_PER_HOUR``    — IP-based hourly limit (default: 1000)
- ``RATE_LIMIT_TENANT_PER_MINUTE`` — Per-tenant limit for strict endpoints
  (default: 60)

Backend: in-memory (``memory://``) by default.  Set ``RATE_LIMIT_STORAGE_URI``
to a Redis URI (e.g. ``redis://localhost:6379``) for a shared backend across
multiple API instances.

Requirements: 15.6
"""

import logging
from typing import Optional

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.core.config import settings

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Key functions
# ---------------------------------------------------------------------------


def _get_ip_key(request: Request) -> str:
    """Return the client IP address as the rate limit key.

    Used for the global default limit applied to every route.
    Falls back to ``"unknown"`` when the client address cannot be determined
    (e.g. during tests using the ASGI test transport).
    """
    return get_remote_address(request) or "unknown"


def _get_tenant_key(request: Request) -> str:
    """Return the tenant_id as the rate limit key for authenticated endpoints.

    Decodes the JWT ``tenant_id`` claim from the ``Authorization`` header
    *without* full signature verification (the auth dependency handles that).
    Falls back to the client IP when no valid JWT is present so that
    unauthenticated callers are still rate-limited.
    """
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:]
        tenant_id = _extract_tenant_id_from_jwt(token)
        if tenant_id:
            return f"tenant:{tenant_id}"

    # Fallback: use IP so unauthenticated callers are still rate-limited.
    return f"ip:{get_remote_address(request) or 'unknown'}"


def _extract_tenant_id_from_jwt(token: str) -> Optional[str]:
    """Decode JWT payload without signature verification to get tenant_id."""
    try:
        import base64
        import json

        parts = token.split(".")
        if len(parts) != 3:
            return None

        payload_b64 = parts[1]
        # Re-pad to a multiple of 4
        padding = "=" * (4 - len(payload_b64) % 4)
        payload_bytes = base64.urlsafe_b64decode(payload_b64 + padding)
        payload: dict = json.loads(payload_bytes)
        return str(payload.get("tenant_id", "")) or None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# Storage URI
# ---------------------------------------------------------------------------

def _get_storage_uri() -> str:
    """Return the rate-limit backend URI from environment or default to memory."""
    import os
    return os.getenv("RATE_LIMIT_STORAGE_URI", "memory://")


# ---------------------------------------------------------------------------
# Limiter instance
# ---------------------------------------------------------------------------

#: Global limiter instance — imported by ``main.py`` and attached to the app.
limiter = Limiter(
    key_func=_get_ip_key,
    storage_uri=_get_storage_uri(),
    default_limits=[
        f"{settings.RATE_LIMIT_PER_MINUTE}/minute",
        f"{settings.RATE_LIMIT_PER_HOUR}/hour",
    ],
)

# Per-tenant limit string for AI-heavy endpoints.
# Applied explicitly with ``@limiter.limit(TENANT_RATE_LIMIT)``.
TENANT_RATE_LIMIT = "60/minute"


# ---------------------------------------------------------------------------
# 429 error handler
# ---------------------------------------------------------------------------


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> Response:
    """Return a structured 429 JSON response when a rate limit is hit.

    This handler is registered on the FastAPI ``app`` instance in ``main.py``
    so it matches the platform's standard error envelope format.
    """
    logger.warning(
        "Rate limit exceeded",
        extra={
            "path": request.url.path,
            "method": request.method,
            "limit": str(exc.limit),
            "client": get_remote_address(request),
        },
    )
    return JSONResponse(
        status_code=429,
        content={
            "status_code": 429,
            "error_code": "rate_limit_exceeded",
            "message": (
                "Too many requests. "
                f"Limit: {exc.limit}. "
                "Please slow down and try again later."
            ),
            "details": {"limit": str(exc.limit)},
        },
        headers={"Retry-After": "60"},
    )
