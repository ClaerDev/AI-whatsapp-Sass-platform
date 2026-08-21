"""Health check endpoints for container orchestration.

Provides two endpoints:

- ``GET /health``       — Liveness probe.  Returns 200 immediately as long as
                          the process is alive; no external I/O is performed.
                          Use this for Docker / Kubernetes *liveness* checks.

- ``GET /health/ready`` — Readiness probe.  Verifies that the application is
                          fully initialised and that its critical dependencies
                          (database, pgvector extension) are reachable before
                          marking itself ready to serve traffic.  Returns 200
                          when all checks pass, or 503 when any check fails.
                          Use this for Docker / Kubernetes *readiness* checks.

Requirements: 10.7
"""

import time
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.utils.logging import get_logger

router = APIRouter(tags=["health"])
logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Response helpers
# ---------------------------------------------------------------------------

_START_TIME = time.time()


def _uptime_seconds() -> float:
    """Return process uptime in seconds (approximate, measured from module load)."""
    return round(time.time() - _START_TIME, 1)


# ---------------------------------------------------------------------------
# Liveness endpoint
# ---------------------------------------------------------------------------


@router.get(
    "/health",
    summary="Liveness probe",
    response_description="Application process is alive",
    include_in_schema=True,
)
async def liveness() -> dict[str, Any]:
    """
    Liveness probe for container orchestration.

    Returns 200 OK immediately without performing any external I/O.  A
    container orchestrator (Docker HEALTHCHECK, Kubernetes liveness probe)
    should restart the container only when this endpoint stops responding.

    **Requirements: 10.7**
    """
    return {
        "status": "alive",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "uptime_seconds": _uptime_seconds(),
    }


# ---------------------------------------------------------------------------
# Readiness endpoint
# ---------------------------------------------------------------------------


@router.get(
    "/health/ready",
    summary="Readiness probe",
    response_description="Application is ready to serve traffic",
    include_in_schema=True,
)
async def readiness() -> JSONResponse:
    """
    Readiness probe for container orchestration.

    Performs lightweight checks against every critical dependency:

    1. **database** — executes ``SELECT 1`` over an async connection from the
       shared pool.  Validates connectivity and that the pool is healthy.
    2. **pgvector** — queries ``pg_extension`` to confirm the ``vector``
       extension is installed and active in the current database.

    Returns ``200 OK`` with a JSON body listing each check's result when all
    checks pass.  Returns ``503 Service Unavailable`` if any check fails,
    with details indicating which dependency is unavailable.

    Container orchestrators should use this endpoint to gate traffic routing;
    instances that fail readiness checks are removed from the load-balancer
    rotation until they recover.

    **Requirements: 10.7**
    """
    checks: dict[str, dict[str, Any]] = {}
    all_healthy = True

    # ------------------------------------------------------------------
    # 1. Database connectivity check
    # ------------------------------------------------------------------
    db_start = time.monotonic()
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        db_latency_ms = round((time.monotonic() - db_start) * 1000, 1)
        checks["database"] = {
            "status": "ok",
            "latency_ms": db_latency_ms,
        }
        logger.debug("Health readiness: database check passed in %s ms", db_latency_ms)
    except Exception as exc:
        all_healthy = False
        checks["database"] = {
            "status": "error",
            "error": str(exc),
        }
        logger.warning("Health readiness: database check failed: %s", exc)

    # ------------------------------------------------------------------
    # 2. pgvector extension check
    # ------------------------------------------------------------------
    pgvector_start = time.monotonic()
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                text(
                    "SELECT extname FROM pg_extension WHERE extname = 'vector'"
                )
            )
            row = result.fetchone()
        pgvector_latency_ms = round((time.monotonic() - pgvector_start) * 1000, 1)
        if row:
            checks["pgvector"] = {
                "status": "ok",
                "latency_ms": pgvector_latency_ms,
            }
            logger.debug(
                "Health readiness: pgvector check passed in %s ms", pgvector_latency_ms
            )
        else:
            all_healthy = False
            checks["pgvector"] = {
                "status": "error",
                "error": "pgvector extension is not installed in the database",
            }
            logger.warning("Health readiness: pgvector extension not found")
    except Exception as exc:
        all_healthy = False
        checks["pgvector"] = {
            "status": "error",
            "error": str(exc),
        }
        logger.warning("Health readiness: pgvector check failed: %s", exc)

    # ------------------------------------------------------------------
    # Build response
    # ------------------------------------------------------------------
    overall_status = "ready" if all_healthy else "not_ready"
    http_status = 200 if all_healthy else 503

    body: dict[str, Any] = {
        "status": overall_status,
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "uptime_seconds": _uptime_seconds(),
        "checks": checks,
    }

    if not all_healthy:
        logger.error(
            "Health readiness check failed",
            extra={"checks": checks},
        )

    return JSONResponse(content=body, status_code=http_status)
