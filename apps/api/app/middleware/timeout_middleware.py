"""Per-request processing timeout middleware.

Enforces a maximum wall-clock budget for every HTTP request so that slow
handlers (e.g. a stalled AI call or a long-running DB query) cannot hold
connections indefinitely and exhaust the async worker pool.

Behaviour
---------
- When ``REQUEST_TIMEOUT_SECONDS > 0``, wraps ``call_next`` in
  ``asyncio.wait_for``.  If the handler exceeds the budget a structured
  503 JSON response is returned and a warning is logged.
- When ``REQUEST_TIMEOUT_SECONDS <= 0``, the middleware is a transparent
  no-op — useful for development or integration tests that intentionally
  exercise slow paths.
- ``/metrics`` and ``/health`` paths are always exempt so operational
  probes are never disrupted by a tight timeout.

This is a different concern from the *external-service* timeouts managed
by ``app.utils.retry.ServiceTimeouts``.  Those govern outbound calls
(OpenAI, WhatsApp, Google Calendar); this middleware governs the end-to-end
processing budget for inbound HTTP requests.

Requirements: 15.1, 15.4
"""

import asyncio
import logging
from typing import Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.core.config import settings
from app.utils.logging import get_logger

logger = get_logger(__name__)

# Paths that are exempt from timeout enforcement.  Operational probes must
# always succeed regardless of application load.
_EXEMPT_PATHS: frozenset[str] = frozenset({"/metrics", "/health", "/health/ready"})


class TimeoutMiddleware(BaseHTTPMiddleware):
    """
    Starlette ``BaseHTTPMiddleware`` that enforces a per-request processing
    timeout.

    When the configured timeout is exceeded the middleware:
    1. Cancels the pending handler coroutine.
    2. Returns a JSON 503 response matching the platform error envelope.
    3. Logs a warning with the request path and configured timeout.

    When ``REQUEST_TIMEOUT_SECONDS <= 0`` the middleware is disabled and
    every request is passed through without any timeout constraint.

    Requirements: 15.1, 15.4
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        self._timeout: float = float(settings.REQUEST_TIMEOUT_SECONDS)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Disabled — pass through without any timeout constraint.
        if self._timeout <= 0:
            return await call_next(request)

        # Exempt operational endpoints from timeout enforcement.
        if request.url.path in _EXEMPT_PATHS:
            return await call_next(request)

        try:
            response: Response = await asyncio.wait_for(
                call_next(request),
                timeout=self._timeout,
            )
            return response
        except asyncio.TimeoutError:
            logger.warning(
                "Request timed out",
                extra={
                    "http_method": request.method,
                    "http_path": request.url.path,
                    "timeout_seconds": self._timeout,
                },
            )
            return JSONResponse(
                status_code=503,
                content={
                    "status_code": 503,
                    "error_code": "request_timeout",
                    "message": "Request processing timed out",
                },
            )
