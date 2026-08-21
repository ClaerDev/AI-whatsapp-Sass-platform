"""Request / response logging middleware.

Generates a unique correlation ID for every incoming HTTP request, attaches it
to the request state, propagates it via ``contextvars``, and emits structured
JSON log records for both the start and end of every request.

Context fields captured per request:
- ``correlation_id`` — UUID4 hex, generated here or taken from ``X-Correlation-ID`` header
- ``tenant_id``      — extracted from the JWT ``tenant_id`` claim when present
- ``user_id``        — extracted from the JWT ``sub`` claim when present
- ``endpoint``       — request path
- ``duration_ms``    — end-to-end processing time in milliseconds

Requirements: 11.1
"""

import logging
import time
from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.utils.logging import (
    bind_context,
    generate_correlation_id,
    set_correlation_id,
)

logger = logging.getLogger(__name__)

# Header name clients may send to propagate an existing trace / correlation ID.
_CORRELATION_ID_HEADER = "X-Correlation-ID"
# Header name we echo back on every response so clients can correlate logs.
_CORRELATION_ID_RESPONSE_HEADER = "X-Correlation-ID"


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    Starlette ``BaseHTTPMiddleware`` that wraps every request with:

    1. Correlation ID generation / extraction
    2. Context binding (correlation_id, tenant_id, user_id, endpoint)
    3. Structured request-start log at DEBUG level
    4. Structured request-end log at INFO level with status code and duration

    The correlation ID is:
    - Taken from the ``X-Correlation-ID`` request header if present (allows
      callers to propagate an existing trace ID)
    - Otherwise generated as a new UUID4 hex string

    Tenant and user context is extracted by lightly decoding the JWT
    ``Authorization: Bearer`` header *without* performing full signature
    verification (that remains the job of the auth dependency).  This means
    the logging context is best-effort; if the header is absent or malformed
    the fields are simply left empty.

    Requirements: 11.1
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # ----------------------------------------------------------------
        # 1. Resolve correlation ID
        # ----------------------------------------------------------------
        correlation_id = (
            request.headers.get(_CORRELATION_ID_HEADER) or generate_correlation_id()
        )

        # ----------------------------------------------------------------
        # 2. Best-effort JWT extraction for logging context
        # ----------------------------------------------------------------
        tenant_id = ""
        user_id = ""
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:]
            tenant_id, user_id = _extract_jwt_claims(token)

        # ----------------------------------------------------------------
        # 3. Bind context to the current async task
        # ----------------------------------------------------------------
        set_correlation_id(correlation_id)
        bind_context(
            tenant_id=tenant_id,
            user_id=user_id,
            endpoint=request.url.path,
            correlation_id=correlation_id,
        )

        # Attach to request state so downstream handlers can read it
        request.state.correlation_id = correlation_id

        # ----------------------------------------------------------------
        # 4. Log request start
        # ----------------------------------------------------------------
        logger.debug(
            "Request started",
            extra={
                "http_method": request.method,
                "http_path": request.url.path,
                "query_string": str(request.url.query),
                "client_host": _safe_client_host(request),
                "correlation_id": correlation_id,
                "tenant_id": tenant_id or None,
                "user_id": user_id or None,
            },
        )

        # ----------------------------------------------------------------
        # 5. Process the request
        # ----------------------------------------------------------------
        start_time = time.perf_counter()

        try:
            response: Response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.exception(
                "Unhandled exception during request",
                extra={
                    "http_method": request.method,
                    "http_path": request.url.path,
                    "duration_ms": round(duration_ms, 2),
                    "correlation_id": correlation_id,
                    "tenant_id": tenant_id or None,
                },
            )
            raise

        duration_ms = (time.perf_counter() - start_time) * 1000

        # ----------------------------------------------------------------
        # 6. Log request end
        # ----------------------------------------------------------------
        log_fn = logger.warning if response.status_code >= 400 else logger.info
        log_fn(
            "Request completed",
            extra={
                "http_method": request.method,
                "http_path": request.url.path,
                "http_status": response.status_code,
                "duration_ms": round(duration_ms, 2),
                "correlation_id": correlation_id,
                "tenant_id": tenant_id or None,
                "user_id": user_id or None,
            },
        )

        # ----------------------------------------------------------------
        # 7. Echo correlation ID back to the caller
        # ----------------------------------------------------------------
        response.headers[_CORRELATION_ID_RESPONSE_HEADER] = correlation_id

        return response


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _safe_client_host(request: Request) -> str:
    """Return the client IP or an empty string if unavailable."""
    if request.client:
        return request.client.host
    return ""


def _extract_jwt_claims(token: str) -> tuple[str, str]:
    """
    Decode the JWT payload without verifying the signature to extract
    ``tenant_id`` and ``sub`` (user_id) for logging context.

    Returns ``("", "")`` on any error so logging never breaks auth-free
    paths.  Full verification is done by the auth dependency in ``deps.py``.
    """
    try:
        import base64
        import json

        # A JWT is: header.payload.signature (Base64URL-encoded)
        parts = token.split(".")
        if len(parts) != 3:
            return "", ""

        # Pad the payload segment to a multiple of 4 for base64 decoding
        payload_b64 = parts[1]
        padding = "=" * (4 - len(payload_b64) % 4)
        payload_bytes = base64.urlsafe_b64decode(payload_b64 + padding)
        payload: dict = json.loads(payload_bytes)

        tenant_id = str(payload.get("tenant_id", ""))
        user_id = str(payload.get("sub", ""))
        return tenant_id, user_id

    except Exception:  # noqa: BLE001
        return "", ""
