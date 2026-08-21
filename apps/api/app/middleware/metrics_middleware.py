"""Prometheus metrics collection middleware.

Wraps every HTTP request to record:
- Request count (counter)      labelled by method / path / status_code
- Request latency (histogram)  labelled by method / path / status_code
- In-progress requests (gauge) labelled by method / path

Path normalisation
------------------
Raw URL paths carry UUIDs and other IDs that would create unbounded label
cardinality, e.g.  ``/api/v1/conversations/7f3a...`` would create a new label
combination per conversation.  This middleware normalises such paths to their
route template form (``/api/v1/conversations/{id}``) using FastAPI's route
matching capability.  Paths that cannot be matched fall back to the raw path
with IDs replaced by a ``{id}`` placeholder via a simple regex heuristic.

Requirements: 11.3
"""

from __future__ import annotations

import logging
import re
import time
from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.routing import Match
from starlette.types import ASGIApp

from app.utils.metrics import (
    dec_requests_in_progress,
    inc_requests_in_progress,
    record_http_request,
)

logger = logging.getLogger(__name__)

# Regex that matches UUID4 and plain numeric segments so they can be replaced
# with a generic ``{id}`` placeholder when route matching fails.
_ID_PATTERN = re.compile(
    r"(?<=/)"
    r"(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"|[0-9]+)"
    r"(?=/|$)"
)

# Paths we intentionally skip (Prometheus itself, health probes, etc.).
_SKIP_PATHS: frozenset[str] = frozenset({"/metrics", "/health", "/health/ready"})


class MetricsMiddleware(BaseHTTPMiddleware):
    """
    Starlette ``BaseHTTPMiddleware`` that emits Prometheus HTTP metrics for
    every request that passes through the FastAPI application.

    Placement in the middleware stack
    ----------------------------------
    This middleware should be added **after** CORSMiddleware and
    ``RequestLoggingMiddleware`` so it captures real application latency
    rather than CORS pre-flight overhead.  In ``main.py``::

        app.add_middleware(MetricsMiddleware)   # outermost wrapper
        app.add_middleware(RequestLoggingMiddleware)
        app.add_middleware(CORSMiddleware, ...)

    (Starlette applies middleware in reverse-registration order so the last
    ``add_middleware`` call wraps the outermost layer.)

    Requirements: 11.3
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = self._normalise_path(request)

        # Skip metrics / health endpoints to avoid self-referential noise.
        if path in _SKIP_PATHS:
            return await call_next(request)

        method = request.method

        # Track in-progress requests
        inc_requests_in_progress(method=method, path=path)

        start = time.perf_counter()
        status_code = 500  # default if call_next raises

        try:
            response: Response = await call_next(request)
            status_code = response.status_code
            return response
        except Exception:
            raise
        finally:
            duration = time.perf_counter() - start
            dec_requests_in_progress(method=method, path=path)
            record_http_request(
                method=method,
                path=path,
                status_code=status_code,
                duration_seconds=duration,
            )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _normalise_path(self, request: Request) -> str:
        """
        Return the route-template path for this request when possible.

        Iterates over all registered routes and uses Starlette's own route
        matching to find the best match.  Falls back to a regex-based ID
        replacement if no route matches (e.g. 404 paths).
        """
        raw_path = request.url.path

        # Try Starlette's route matching
        for route in request.app.routes:
            match, _ = route.matches({"type": "http", "path": raw_path, "method": request.method})
            if match == Match.FULL:
                # route.path is the template string, e.g. "/api/v1/leads/{id}"
                template: str = getattr(route, "path", raw_path)
                return template

        # Fallback: replace UUID / numeric IDs with {id}
        return _ID_PATTERN.sub("{id}", raw_path)
