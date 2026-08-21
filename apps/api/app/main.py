"""FastAPI application entry point"""

import asyncio
import logging
import signal
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import settings
from app.core.exceptions import AppBaseException
from app.core.rate_limiting import limiter, rate_limit_exceeded_handler
from app.api.v1 import api_router
from app.utils.logging import configure_logging, get_logger
from app.utils.tracing import (
    instrument_fastapi,
    instrument_httpx,
    instrument_sqlalchemy,
    setup_tracing,
)
from app.middleware.https_redirect_middleware import HTTPSRedirectMiddleware
from app.middleware.logging_middleware import RequestLoggingMiddleware
from app.middleware.metrics_middleware import MetricsMiddleware
from app.middleware.security_headers_middleware import SecurityHeadersMiddleware
from app.middleware.timeout_middleware import TimeoutMiddleware
from app.core.audit_middleware import AuditMiddleware
from slowapi.errors import RateLimitExceeded

# Initialise structured JSON logging before anything else so that all
# subsequent ``logging.getLogger(...)`` calls inherit the JSON formatter.
configure_logging(log_level=settings.LOG_LEVEL)

# Initialise distributed tracing early so that the TracerProvider is in
# place before any instrumented library (FastAPI, SQLAlchemy, httpx) is
# used for the first time.  setup_tracing() reads OTEL_* env vars and
# falls back to console exporter in development environments.
setup_tracing()

# Instrument httpx at library level — covers all AsyncClient instances
# created by WhatsApp, Calendar, and OpenAI service layers.
instrument_httpx()

# Instrument SQLAlchemy at library level — engine-specific calls can be
# made later via instrument_sqlalchemy(engine) after engine creation.
instrument_sqlalchemy()

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Graceful shutdown helpers
# ---------------------------------------------------------------------------

# Event set when a SIGTERM or SIGINT is received.  The lifespan handler waits
# for this event before beginning teardown so that in-flight requests have a
# chance to complete within the drain window.
_shutdown_event = asyncio.Event()

# Seconds to wait for in-flight requests to drain after a signal arrives.
_DRAIN_TIMEOUT_SECONDS = 15


def _handle_signal(sig: signal.Signals) -> None:
    """
    Signal handler registered for SIGTERM and SIGINT.

    Sets the shutdown event so the lifespan coroutine can start its graceful
    drain sequence.  This function must be non-blocking (no awaits) because
    it runs inside the event loop's signal-handling path.
    """
    logger.info(
        "Shutdown signal received",
        extra={"signal": sig.name},
    )
    _shutdown_event.set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan context manager.

    Startup:
    - Logs application metadata for observability.
    - Registers SIGTERM / SIGINT handlers for graceful shutdown under
      container orchestration (Docker STOP, Kubernetes pod termination).

    Shutdown:
    - Waits up to ``_DRAIN_TIMEOUT_SECONDS`` for in-flight requests to
      complete before tearing down resources.
    - Disposes the SQLAlchemy async engine, closing all pooled connections
      cleanly.  This prevents ``asyncpg`` connection leaks when the
      container is stopped.

    Requirements: 10.7
    """
    # ---- Startup ----
    logger.info(
        "Application starting",
        extra={
            "app_name": settings.APP_NAME,
            "app_version": settings.APP_VERSION,
            "environment": settings.ENVIRONMENT,
            "log_level": settings.LOG_LEVEL,
        },
    )

    # Register OS-level signal handlers so the process responds gracefully
    # to Docker/Kubernetes stop requests.  asyncio signal handlers must be
    # registered from the running event loop.
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _handle_signal, sig)
        except (NotImplementedError, OSError):
            # Windows does not support loop.add_signal_handler for SIGTERM.
            # Fall back silently; Uvicorn's own shutdown handling applies.
            logger.debug("Signal handler not supported for %s on this platform", sig.name)

    # Initialise the ARQ Redis pool for background job enqueueing.
    # The pool is stored on app.state so API route handlers can access it
    # via ``request.app.state.redis_pool``.
    # Requirements: 19.1, 19.3
    from app.core.worker import get_redis_pool
    try:
        app.state.redis_pool = await get_redis_pool()
        logger.info("ARQ Redis pool initialised")
    except Exception as exc:
        # Redis is not strictly required for the API to serve requests.
        # Log a warning and set the pool to None — background_jobs.py will
        # fall back to asyncio.create_task when it receives a None pool.
        logger.warning(
            "Could not connect to Redis — background jobs will use asyncio fallback: %s",
            exc,
        )
        app.state.redis_pool = None

    yield  # Application is running — serve requests

    # ---- Shutdown ----
    logger.info(
        "Application shutdown initiated — draining in-flight requests",
        extra={"drain_timeout_seconds": _DRAIN_TIMEOUT_SECONDS},
    )

    # Give in-flight requests a window to complete.  Uvicorn sends SIGTERM
    # and then waits for the process to exit; we cooperate by sleeping here
    # so any pending response coroutines can finish.
    try:
        await asyncio.wait_for(_shutdown_event.wait(), timeout=_DRAIN_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        # Normal path when shutdown is triggered programmatically (e.g. tests)
        # rather than via an OS signal — the event was never set, so we just
        # continue to teardown after the timeout.
        pass

    # Close the ARQ Redis pool cleanly.
    if getattr(app.state, "redis_pool", None) is not None:
        try:
            await app.state.redis_pool.close()
            logger.info("ARQ Redis pool closed")
        except Exception as exc:
            logger.warning("Error closing ARQ Redis pool during shutdown: %s", exc)

    # Close database connection pool cleanly.
    from app.db.session import close_db
    try:
        await close_db()
        logger.info("Database connection pool closed")
    except Exception as exc:
        logger.warning("Error closing database pool during shutdown: %s", exc)

    # Close the Redis cache client cleanly.
    from app.core.cache import close_redis_client
    try:
        await close_redis_client()
    except Exception as exc:
        logger.warning("Error closing Redis cache client during shutdown: %s", exc)

    logger.info("Application shutdown complete")


_DESCRIPTION = """
## AI Receptionist Platform API

A multi-tenant SaaS platform that enables businesses to deploy AI-powered receptionists
communicating with customers through WhatsApp.

### Key Capabilities

* **Multi-tenancy** — complete data isolation per business, enforced at every layer
* **AI Orchestration** — LangGraph-based workflows for Q&A, lead qualification, and appointment booking
* **WhatsApp Integration** — receive and send messages via WhatsApp Business Platform (Cloud API)
* **RAG Knowledge Base** — per-tenant vector search with pgvector for context-aware AI responses
* **Google Calendar** — availability checking and appointment booking via Google Calendar API
* **Human Handover** — automatic escalation detection with dashboard-based human response

### Authentication

All protected endpoints require a **Bearer JWT** token in the `Authorization` header:

```
Authorization: Bearer <access_token>
```

Obtain tokens via `POST /api/v1/auth/login` or `POST /api/v1/auth/register`.

The JWT payload contains a `tenant_id` claim that scopes every request to the
authenticated business — cross-tenant access is prevented at both the service and
database layers.

### Standard Error Envelope

All errors return a consistent JSON structure:

```json
{
  "status_code": 404,
  "error_code": "not_found",
  "message": "Conversation not found",
  "details": null
}
```

### Rate Limiting

Requests are rate-limited per IP address. When the limit is exceeded the API
returns `429 Too Many Requests`.
"""

_TAGS_METADATA = [
    {
        "name": "authentication",
        "description": (
            "Register a new business, log in, and refresh JWT tokens. "
            "The `tenant_id` embedded in every token scopes all subsequent "
            "requests to the authenticated business."
        ),
    },
    {
        "name": "businesses",
        "description": (
            "Manage your business profile, configure business hours, AI behavior, "
            "and connect external services (WhatsApp Business Platform and Google Calendar). "
            "All endpoints are scoped to the authenticated tenant."
        ),
    },
    {
        "name": "conversations",
        "description": (
            "Monitor and manage customer conversations. Business owners can list "
            "conversations, read message history, update statuses (resolve, archive, "
            "return to AI), and post human responses during handover."
        ),
    },
    {
        "name": "leads",
        "description": (
            "Manage qualified leads collected during AI conversations. Supports "
            "creating, updating, filtering by qualification status, and deleting leads. "
            "Duplicate phone numbers within a tenant are prevented."
        ),
    },
    {
        "name": "appointments",
        "description": (
            "Create and manage customer appointments. Integrates with Google Calendar "
            "for availability checking. Supports status transitions (pending → confirmed "
            "→ completed / canceled / rescheduled) and date-range filtering."
        ),
    },
    {
        "name": "knowledge",
        "description": (
            "Upload and manage knowledge base documents (plain text and PDF). "
            "Documents are chunked and embedded asynchronously for RAG retrieval. "
            "Includes a search endpoint for testing knowledge retrieval quality."
        ),
    },
    {
        "name": "jobs",
        "description": (
            "Check the status of background jobs such as document embedding generation. "
            "Polls the ARQ Redis queue and falls back to the database processing_status "
            "field when Redis is unavailable."
        ),
    },
    {
        "name": "handover-metrics",
        "description": (
            "Aggregate and per-event statistics on AI-to-human handovers. "
            "Includes handover rate, average response time, and resolution time "
            "for the authenticated business over configurable date ranges."
        ),
    },
    {
        "name": "webhooks",
        "description": (
            "Unauthenticated endpoints for WhatsApp Business Platform integration. "
            "`GET /webhooks/whatsapp` handles webhook verification during setup; "
            "`POST /webhooks/whatsapp` receives incoming messages and verifies the "
            "HMAC-SHA256 `X-Hub-Signature-256` header on every request."
        ),
    },
    {
        "name": "health",
        "description": (
            "Liveness and readiness probes for container orchestration. "
            "`GET /health` is a fast liveness check; `GET /health/ready` checks "
            "database connectivity and pgvector extension availability."
        ),
    },
    {
        "name": "audit-logs",
        "description": (
            "Access immutable audit log entries for the authenticated business. "
            "Records all mutating operations (POST, PUT, PATCH, DELETE) with "
            "timestamp, user, resource, and action for compliance purposes."
        ),
    },
]

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=_DESCRIPTION,
    debug=settings.DEBUG,
    lifespan=lifespan,
    openapi_tags=_TAGS_METADATA,
    contact={
        "name": "AI Receptionist Platform",
        "url": "https://github.com/ai-receptionist-platform",
        "email": "support@ai-receptionist-platform.example.com",
    },
    license_info={
        "name": "Proprietary",
        "url": "https://ai-receptionist-platform.example.com/terms",
    },
    terms_of_service="https://ai-receptionist-platform.example.com/terms",
    swagger_ui_parameters={
        "defaultModelsExpandDepth": 2,
        "docExpansion": "list",
        "persistAuthorization": True,
        "displayRequestDuration": True,
    },
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
)

# Attach slowapi limiter state to the app so the limiter can access it
# per-request.  This must be done immediately after app creation.
app.state.limiter = limiter

# Register the 429 Too Many Requests error handler.
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

# ---------------------------------------------------------------------------
# OpenAPI security scheme — Bearer JWT
# ---------------------------------------------------------------------------
# Override the default openapi() method to inject a Bearer JWT security
# scheme into the generated OpenAPI schema.  This makes the "Authorize"
# button in Swagger UI accept the access token and attach it automatically
# to protected endpoint requests.

from fastapi.openapi.utils import get_openapi as _get_openapi


def _custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema

    schema = _get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        terms_of_service=app.terms_of_service,
        contact=app.contact,
        license_info=app.license_info,
        tags=app.openapi_tags,
        routes=app.routes,
    )

    # Inject Bearer JWT security scheme
    schema.setdefault("components", {})
    schema["components"].setdefault("securitySchemes", {})
    schema["components"]["securitySchemes"]["BearerAuth"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": (
            "JWT access token obtained from `POST /api/v1/auth/login` or "
            "`POST /api/v1/auth/register`. Include in the `Authorization` header as: "
            "`Bearer <token>`"
        ),
    }

    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = _custom_openapi  # type: ignore[method-assign]

# Apply OpenTelemetry FastAPI instrumentation immediately after app creation.
# This injects trace context propagation middleware and creates server spans
# for every incoming HTTP request.  Must be called before add_middleware /
# include_router so that the OTel middleware is the innermost wrapper.
instrument_fastapi(app)

# ---------------------------------------------------------------------------
# Global exception handlers
# ---------------------------------------------------------------------------


def _error_response(
    status_code: int,
    error_code: str,
    message: str,
    details: Any = None,
) -> JSONResponse:
    """Build a standardized JSON error response."""
    content = {
        "status_code": status_code,
        "error_code": error_code,
        "message": message,
        "details": details,
    }
    return JSONResponse(status_code=status_code, content=content)


@app.exception_handler(AppBaseException)
async def app_exception_handler(
    request: Request, exc: AppBaseException
) -> JSONResponse:
    """
    Handle all custom platform exceptions.

    Converts ``AppBaseException`` subclasses (e.g. ``NotFoundError``,
    ``UnauthorizedError``, ``TenantMismatchError``) into the standardized
    ``ErrorResponse`` JSON envelope.

    **Requirements: 9.4**
    """
    logger.info(
        "Application exception: %s - %s",
        exc.error_code,
        exc.message,
    )
    return _error_response(
        status_code=exc.status_code,
        error_code=exc.error_code,
        message=exc.message,
        details=exc.details,
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """
    Handle FastAPI / Starlette ``HTTPException``.

    Maps common HTTP status codes to machine-readable ``error_code`` values
    so clients receive the same structured envelope regardless of how the
    error was raised.

    **Requirements: 9.4**
    """
    _STATUS_TO_ERROR_CODE: dict[int, str] = {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        405: "method_not_allowed",
        408: "request_timeout",
        409: "conflict",
        410: "gone",
        422: "unprocessable_entity",
        429: "rate_limit_exceeded",
        500: "internal_error",
        502: "bad_gateway",
        503: "service_unavailable",
    }

    error_code = _STATUS_TO_ERROR_CODE.get(exc.status_code, "http_error")
    message = exc.detail if isinstance(exc.detail, str) else str(exc.detail)

    if exc.status_code >= 500:
        logger.error("HTTP %d: %s %s", exc.status_code, request.method, request.url)
    else:
        logger.info("HTTP %d: %s", exc.status_code, message)

    return _error_response(
        status_code=exc.status_code,
        error_code=error_code,
        message=message,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """
    Handle Pydantic ``RequestValidationError`` (422 Unprocessable Entity).

    Formats per-field validation errors into a human-friendly ``details``
    list so clients know exactly which field failed and why.

    **Requirements: 9.4**
    """
    field_errors = []
    for error in exc.errors():
        # Build a dot-separated field path, skipping the leading "body" segment
        # so the path refers to the field name as defined in the schema.
        loc = error.get("loc", [])
        field_path = ".".join(str(part) for part in loc)

        field_errors.append(
            {
                "field": field_path,
                "message": error.get("msg", "Invalid value"),
                "invalid_value": error.get("input"),
            }
        )

    logger.info(
        "Validation error on %s %s: %d field(s) invalid",
        request.method,
        request.url.path,
        len(field_errors),
    )

    return _error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        error_code="validation_error",
        message="Request validation failed",
        details=field_errors,
    )


@app.exception_handler(Exception)
async def generic_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    """
    Catch-all handler for unexpected exceptions.

    Logs the full traceback and returns a generic 500 response. The detailed
    error is intentionally kept out of the response body to avoid leaking
    implementation details to clients.

    **Requirements: 9.4**
    """
    logger.exception(
        "Unhandled exception during %s %s: %s",
        request.method,
        request.url,
        exc,
    )
    return _error_response(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code="internal_error",
        message="An internal server error occurred",
    )

# Configure CORS
# Origins are read from the ALLOWED_ORIGINS environment variable (comma-
# separated list).  In production this should be restricted to the dashboard
# origin, e.g. ALLOWED_ORIGINS=https://dashboard.example.com
# Requirements: 16.4
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "Origin",
        "X-Requested-With",
        "X-Request-ID",
    ],
    expose_headers=["X-Request-ID"],
    max_age=600,  # Pre-flight cache: 10 minutes
)

# Register request logging middleware — runs after CORS so all requests
# (including OPTIONS pre-flights) still pass through CORS first.
# Starlette middleware is applied in reverse order of addition, so adding
# RequestLoggingMiddleware after CORSMiddleware means it wraps the request
# lifecycle *outside* CORS processing.
app.add_middleware(RequestLoggingMiddleware)

# Register per-request timeout middleware — enforces a maximum processing
# budget for each request so slow handlers cannot exhaust async workers.
# Placed between RequestLoggingMiddleware and SecurityHeadersMiddleware so
# that timeout responses still receive security headers, and the logging
# middleware records the resulting 503 with its full duration.
# Only active when REQUEST_TIMEOUT_SECONDS > 0.
# Requirements: 15.1, 15.4
app.add_middleware(TimeoutMiddleware)

# Register security headers middleware — injects XSS / clickjacking / MIME
# protection headers on every response.  Pass the configured environment so
# HSTS is emitted only in non-development deployments.
# Requirements: 16.4
app.add_middleware(SecurityHeadersMiddleware, environment=settings.ENVIRONMENT)

# Register Prometheus metrics middleware — added last so it is the outermost
# wrapper and measures the full end-to-end request latency including logging.
# Starlette calls middleware in reverse registration order, so this one
# executes first on inbound requests and last on outbound responses.
app.add_middleware(MetricsMiddleware)

# Register audit logging middleware — writes immutable audit log entries for
# all mutating HTTP methods (POST, PUT, PATCH, DELETE) after each response.
# Added between MetricsMiddleware and the HTTPS redirect so audit writes are
# included within the metrics timing window but run outside HTTPS enforcement.
app.add_middleware(AuditMiddleware)

# Register HTTPS redirect middleware — must be the outermost wrapper so
# plain-HTTP requests are redirected before any other processing occurs.
# Added after MetricsMiddleware so that (in Starlette's reverse order) it
# runs first on every request.  Only active when FORCE_HTTPS=True.
app.add_middleware(HTTPSRedirectMiddleware)


@app.get(
    "/",
    summary="API root",
    description=(
        "Returns basic application metadata. Use `/docs` for interactive Swagger UI "
        "or `/redoc` for ReDoc documentation."
    ),
    tags=["health"],
    include_in_schema=True,
)
async def root():
    """API root — returns application name, version, and running status."""
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running",
        "docs": "/docs",
        "redoc": "/redoc",
        "openapi": "/openapi.json",
    }


@app.get("/metrics", include_in_schema=False)
async def metrics():
    """
    Prometheus metrics endpoint.

    Exposes all registered Prometheus metrics in the text/plain exposition
    format.  Scraped by Prometheus at a configurable interval.

    This endpoint is intentionally excluded from the OpenAPI schema.
    """
    try:
        from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

        return Response(
            content=generate_latest(),
            media_type=CONTENT_TYPE_LATEST,
        )
    except ImportError:
        return Response(
            content="# prometheus_client not installed\n",
            media_type="text/plain",
        )


# Include API v1 routes
app.include_router(api_router, prefix="/api/v1")

