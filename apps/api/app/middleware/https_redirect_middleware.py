"""HTTPS redirect middleware for the AI Receptionist Platform.

In production the platform sits behind an nginx reverse proxy that handles
TLS termination (see infra/nginx/nginx.conf).  This middleware provides an
additional defence-in-depth layer by:

1. Redirecting any plain-HTTP request to HTTPS (when FORCE_HTTPS is enabled).
2. Setting the Strict-Transport-Security (HSTS) header on all HTTPS responses
   to instruct browsers to always use HTTPS for the configured domain.

NOTE: HSTS is set here *in addition* to nginx so that it is present even
      when the API is accessed directly (e.g., during integration tests with
      HTTPS enabled).

NOTE: This middleware is only active when ENVIRONMENT=production or when
      FORCE_HTTPS=True is explicitly set.  It is skipped in development and
      test environments to avoid breaking plain-HTTP local workflows.

Requirements: 16.1
"""

from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import RedirectResponse
from starlette.types import ASGIApp

from app.core.config import settings


# HSTS header value — 1 year, include sub-domains, allow preload registration
_HSTS_HEADER = "max-age=31536000; includeSubDomains; preload"

# Paths that are exempt from HTTPS redirect (e.g. ACME challenge)
_EXEMPT_PATHS: set[str] = {
    "/.well-known/acme-challenge",
}


def _is_https_request(request: Request) -> bool:
    """
    Determine whether the incoming request is already over HTTPS.

    Checks both the direct scheme and the X-Forwarded-Proto header set by the
    nginx reverse proxy after TLS termination.
    """
    if request.url.scheme == "https":
        return True

    forwarded_proto = request.headers.get("X-Forwarded-Proto", "")
    if forwarded_proto.lower() == "https":
        return True

    return False


class HTTPSRedirectMiddleware(BaseHTTPMiddleware):
    """
    Middleware that enforces HTTPS connections in production.

    Behaviour:
    - When ``FORCE_HTTPS`` is False (development/test): no-op.
    - When ``FORCE_HTTPS`` is True (production):
        - HTTP requests are redirected 301 to the HTTPS equivalent.
        - HSTS header is injected on all responses.

    Requirements: 16.1
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        self._enabled = settings.FORCE_HTTPS

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if not self._enabled:
            return await call_next(request)

        # Skip redirect for ACME challenge paths (Let's Encrypt)
        for exempt in _EXEMPT_PATHS:
            if request.url.path.startswith(exempt):
                return await call_next(request)

        if not _is_https_request(request):
            # Build the HTTPS equivalent URL
            https_url = str(request.url).replace("http://", "https://", 1)
            return RedirectResponse(url=https_url, status_code=301)

        # Request is already HTTPS — process normally and add HSTS
        response: Response = await call_next(request)
        if "Strict-Transport-Security" not in response.headers:
            response.headers["Strict-Transport-Security"] = _HSTS_HEADER

        return response
