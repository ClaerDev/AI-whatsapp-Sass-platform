"""Audit logging middleware.

Automatically logs write operations (POST, PUT, PATCH, DELETE) to the audit
log table after each successful response.  Read-only requests (GET, HEAD,
OPTIONS) are intentionally skipped to avoid flooding the audit log with
high-frequency read noise; individual service methods can call
``AuditService.log_action`` directly for sensitive READ operations.

How it works
------------
1. For every mutating HTTP method the middleware intercepts the response
   *after* it has been fully processed by the route handler.
2. It extracts ``tenant_id`` and ``user_id`` from the JWT ``Authorization``
   header using the same lightweight (no-verify) decode already used by the
   logging and rate-limiting layers.
3. It derives a human-readable ``resource_type`` from the URL path (e.g.
   ``/api/v1/leads/123`` → ``"lead"``).
4. It writes the audit entry in a separate database session so that failures
   here never roll back the business transaction.

Design notes
------------
- The middleware uses ``BaseHTTPMiddleware`` (consistent with the existing
  logging and metrics middleware) rather than a FastAPI dependency so that
  it runs outside the route's own database session and transaction.
- Webhook and health-check paths are excluded from audit logging.
- 4xx/5xx responses are still logged so failed mutation attempts are
  visible in the audit trail.

Requirements: 16.6
"""

import logging
from typing import Callable, Optional
import uuid

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.utils.logging import get_logger

logger = get_logger(__name__)

# HTTP methods that represent data mutations
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Path prefixes that should NOT be audit-logged (noisy / non-business data)
_EXCLUDED_PREFIXES = (
    "/api/v1/webhooks",  # Verified separately via signature
    "/api/v1/health",
    "/health",
    "/metrics",
    "/docs",
    "/openapi.json",
    "/redoc",
)

# Map HTTP method to audit action verb
_METHOD_TO_ACTION = {
    "POST": "CREATE",
    "PUT": "UPDATE",
    "PATCH": "UPDATE",
    "DELETE": "DELETE",
}


class AuditMiddleware(BaseHTTPMiddleware):
    """
    Starlette ``BaseHTTPMiddleware`` that writes an audit log entry for every
    mutating HTTP request once the response has been produced.

    The audit write is best-effort: any exception raised while persisting the
    entry is logged at WARNING level and swallowed so that audit failures
    never propagate to the client.

    Requirements: 16.6
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Let the request proceed first — we log *after* we know the outcome
        response: Response = await call_next(request)

        # Skip non-mutating methods
        if request.method not in _WRITE_METHODS:
            return response

        # Skip excluded paths
        path = request.url.path
        if any(path.startswith(prefix) for prefix in _EXCLUDED_PREFIXES):
            return response

        # Write the audit entry asynchronously and swallow any errors
        try:
            await self._write_audit_entry(request, response)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to write audit log entry",
                exc_info=exc,
                extra={"path": path, "method": request.method},
            )

        return response

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _write_audit_entry(self, request: Request, response: Response) -> None:
        """
        Persist a single audit log entry for the completed request.

        Uses its own database session (not the route's session) so that
        the audit write is independent of the business transaction.
        """
        from app.db.session import get_db as get_db_session
        from app.services.audit_service import AuditService

        tenant_id, user_id = _extract_jwt_claims(
            request.headers.get("Authorization", "")
        )

        action = _METHOD_TO_ACTION.get(request.method, request.method)
        resource_type, resource_id = _parse_resource(request.url.path)
        ip_address = _get_client_ip(request)

        details: dict = {
            "http_method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
        }
        if request.url.query:
            details["query_string"] = str(request.url.query)

        async for db in get_db_session():
            service = AuditService(db)
            await service.log_action(
                action=action,
                resource_type=resource_type,
                tenant_id=uuid.UUID(tenant_id) if tenant_id else None,
                user_id=uuid.UUID(user_id) if user_id else None,
                resource_id=resource_id,
                details=details,
                ip_address=ip_address,
            )
            break  # We only need one iteration of the async generator


# ---------------------------------------------------------------------------
# Path parsing helpers
# ---------------------------------------------------------------------------


def _parse_resource(path: str) -> tuple[str, Optional[str]]:
    """
    Derive ``(resource_type, resource_id)`` from a URL path.

    Examples
    --------
    ``/api/v1/leads``          → ``("lead", None)``
    ``/api/v1/leads/abc-123``  → ``("lead", "abc-123")``
    ``/api/v1/conversations/x/messages`` → ``("conversation_message", "x")``
    ``/api/v1/auth/login``     → ``("auth", None)``

    The heuristic strips the ``/api/v1/`` prefix, splits by ``/``, and
    derives the resource name from the first path segment (singularised) and
    the resource_id from the second segment when present.
    """
    # Strip leading slash and common prefix
    stripped = path.lstrip("/")
    for prefix in ("api/v1/", "api/"):
        if stripped.startswith(prefix):
            stripped = stripped[len(prefix):]
            break

    parts = [p for p in stripped.split("/") if p]

    if not parts:
        return "unknown", None

    # Singularise the first segment (simple trailing-s removal)
    segment = parts[0]
    resource_type = segment.rstrip("s") if segment.endswith("s") else segment

    # Replace hyphens with underscores for consistency
    resource_type = resource_type.replace("-", "_")

    resource_id: Optional[str] = None
    if len(parts) >= 2:
        resource_id = parts[1]

    return resource_type, resource_id


# ---------------------------------------------------------------------------
# JWT / IP helpers (mirrors the pattern already used in logging_middleware.py)
# ---------------------------------------------------------------------------


def _extract_jwt_claims(auth_header: str) -> tuple[str, str]:
    """
    Extract ``tenant_id`` and ``sub`` (user_id) from a Bearer JWT without
    verifying the signature.  Returns empty strings on any error.
    """
    if not auth_header.lower().startswith("bearer "):
        return "", ""

    token = auth_header[7:]
    try:
        import base64
        import json

        parts = token.split(".")
        if len(parts) != 3:
            return "", ""

        payload_b64 = parts[1]
        padding = "=" * (4 - len(payload_b64) % 4)
        payload_bytes = base64.urlsafe_b64decode(payload_b64 + padding)
        payload: dict = json.loads(payload_bytes)

        tenant_id = str(payload.get("tenant_id", ""))
        user_id = str(payload.get("sub", ""))
        return tenant_id, user_id

    except Exception:  # noqa: BLE001
        return "", ""


def _get_client_ip(request: Request) -> Optional[str]:
    """Return the client IP address, preferring X-Forwarded-For."""
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        # X-Forwarded-For may be a comma-separated list; take the first
        return forwarded_for.split(",")[0].strip()
    if request.client:
        return request.client.host
    return None
