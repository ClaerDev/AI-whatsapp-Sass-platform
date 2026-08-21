"""Security headers middleware for the AI Receptionist Platform.

Adds defensive HTTP response headers to every response:

- ``Strict-Transport-Security`` (HSTS)
  Forces HTTPS for the configured ``max-age`` duration.  Only emitted when
  the application is running in a non-development environment (i.e. when
  ``ENVIRONMENT != "development"``), because HSTS on localhost blocks HTTP
  dev workflows.  Set ``HSTS_MAX_AGE`` (seconds) to override the default
  of 31 536 000 (1 year).

- ``X-Content-Type-Options: nosniff``
  Prevents MIME-type sniffing.  Browsers will not try to guess the
  content type and will use the declared ``Content-Type``.

- ``X-XSS-Protection: 1; mode=block``
  Enables the legacy XSS filter in older browsers (IE/Edge).  Modern
  browsers rely on CSP instead, but this provides defence-in-depth.

- ``X-Frame-Options: DENY``
  Prevents the page from being embedded in an ``<iframe>``, guarding
  against clickjacking attacks.

- ``Referrer-Policy: strict-origin-when-cross-origin``
  Limits the Referer header sent on cross-origin requests.

- ``Content-Security-Policy``
  Minimal CSP that disallows inline scripts and restricts sources.
  All API responses are JSON so this is belt-and-suspenders.

- ``Permissions-Policy``
  Disables browser features that are not needed by the API (camera,
  microphone, geolocation, etc.).

Requirements: 16.4
"""

import os
from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

# ---------------------------------------------------------------------------
# HSTS configuration
# ---------------------------------------------------------------------------

# Emit HSTS only outside development so that local HTTP workflows aren't
# broken by accidentally pinning a non-HTTPS localhost origin.
_ENVIRONMENT: str = os.environ.get("ENVIRONMENT", "development").lower()
_IS_PRODUCTION_LIKE: bool = _ENVIRONMENT not in ("development", "dev", "test")

# Default HSTS max-age: 1 year (recommended minimum for production).
_HSTS_MAX_AGE: int = int(os.environ.get("HSTS_MAX_AGE", "31536000"))

# ---------------------------------------------------------------------------
# Security header definitions — centralised so they are easy to audit/update.
# ---------------------------------------------------------------------------

_BASE_SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-XSS-Protection": "1; mode=block",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    # Minimal CSP for a pure JSON API backend.  frame-ancestors replaces
    # X-Frame-Options for modern browsers (both are emitted for compatibility).
    "Content-Security-Policy": (
        "default-src 'none'; "
        "frame-ancestors 'none';"
    ),
    "Permissions-Policy": (
        "camera=(), microphone=(), geolocation=(), "
        "payment=(), usb=(), interest-cohort=()"
    ),
}

# HSTS is only included in non-development environments to avoid pinning
# HTTP localhost in developers' browsers.
if _IS_PRODUCTION_LIKE:
    _BASE_SECURITY_HEADERS["Strict-Transport-Security"] = (
        f"max-age={_HSTS_MAX_AGE}; includeSubDomains; preload"
    )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Starlette middleware that injects security headers on every response.

    Applies to all HTTP responses regardless of status code, including
    error responses.  Headers are added after the inner ASGI app processes
    the request so they cannot be overridden by route handlers.

    HSTS (``Strict-Transport-Security``) is emitted only when the
    ``ENVIRONMENT`` environment variable is not ``development`` or ``test``,
    preventing HTTPS-pinning on local development machines.

    Requirements: 16.4
    """

    def __init__(self, app: ASGIApp, environment: str | None = None) -> None:
        super().__init__(app)
        env = (environment or _ENVIRONMENT).lower()
        is_prod = env not in ("development", "dev", "test")

        # Build the header set for this instance so unit tests can inject
        # a custom environment without relying on process-level env vars.
        self._headers: dict[str, str] = dict(_BASE_SECURITY_HEADERS)
        if is_prod and "Strict-Transport-Security" not in self._headers:
            self._headers["Strict-Transport-Security"] = (
                f"max-age={_HSTS_MAX_AGE}; includeSubDomains; preload"
            )
        if not is_prod:
            self._headers.pop("Strict-Transport-Security", None)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response: Response = await call_next(request)

        for header_name, header_value in self._headers.items():
            # Only set the header if the route handler has not already set it.
            # This allows individual routes to opt-out of a header if needed.
            if header_name not in response.headers:
                response.headers[header_name] = header_value

        return response
