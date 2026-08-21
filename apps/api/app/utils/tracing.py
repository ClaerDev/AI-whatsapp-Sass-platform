"""Distributed tracing utilities for the AI Receptionist Platform.

Sets up OpenTelemetry tracing with:
- TracerProvider configured from environment variables
- OTLP gRPC exporter (default) or console/stdout exporter for local dev
- W3C TraceContext + Baggage propagators
- Automatic instrumentation for FastAPI, SQLAlchemy, and httpx
- Helper to attach tenant_id as a span attribute on every span

Configuration is driven entirely by environment variables so no code
change is needed between environments:

  OTEL_ENABLED            "true" | "false"   (default: "true")
  OTEL_SERVICE_NAME       Service name label  (default: APP_NAME from settings)
  OTEL_EXPORTER_TYPE      "otlp" | "console"  (default: "console" in dev, "otlp" otherwise)
  OTEL_EXPORTER_OTLP_ENDPOINT  gRPC endpoint  (default: "http://localhost:4317")

Requirements: 11.5

Usage::

    # Call once during application startup (in lifespan or module-level)
    from app.utils.tracing import setup_tracing, get_tracer, add_tenant_span_attribute

    setup_tracing()

    # In a service / endpoint
    tracer = get_tracer(__name__)
    with tracer.start_as_current_span("my_operation") as span:
        add_tenant_span_attribute(span, tenant_id)
        ...

    # Instrument FastAPI (call before app.include_router)
    from app.utils.tracing import instrument_fastapi
    instrument_fastapi(app)

    # Instrument SQLAlchemy engine
    from app.utils.tracing import instrument_sqlalchemy
    instrument_sqlalchemy(engine)

    # Instrument httpx (global — affects all AsyncClient instances)
    from app.utils.tracing import instrument_httpx
    instrument_httpx()
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, Any, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional import guard — tracing is best-effort.  If opentelemetry packages
# are not installed the helpers become no-ops so the rest of the app still
# works in minimal / test environments.
# ---------------------------------------------------------------------------

try:
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource, SERVICE_NAME
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import (
        BatchSpanProcessor,
        ConsoleSpanExporter,
        SimpleSpanProcessor,
    )
    from opentelemetry.propagate import set_global_textmap
    from opentelemetry.propagators.composite import CompositePropagator
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    from opentelemetry.baggage.propagation import W3CBaggagePropagator

    _OTEL_AVAILABLE = True
except ImportError:  # pragma: no cover
    _OTEL_AVAILABLE = False
    logger.warning(
        "opentelemetry packages not installed — distributed tracing is disabled. "
        "Install opentelemetry-sdk and related packages to enable it."
    )

if TYPE_CHECKING:
    from opentelemetry.trace import Span


# ---------------------------------------------------------------------------
# Module-level state
# ---------------------------------------------------------------------------

_tracing_initialized: bool = False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def setup_tracing(
    service_name: Optional[str] = None,
    *,
    enabled: Optional[bool] = None,
    exporter_type: Optional[str] = None,
    otlp_endpoint: Optional[str] = None,
) -> None:
    """
    Configure and register the global OpenTelemetry TracerProvider.

    Call this **once** at application startup before any spans are created.
    Subsequent calls are safe but will log a warning and return early.

    The function reads configuration from environment variables when
    keyword arguments are not supplied:

    - ``OTEL_ENABLED``                  — ``"true"`` (default) or ``"false"``
    - ``OTEL_SERVICE_NAME``             — overrides *service_name*
    - ``OTEL_EXPORTER_TYPE``            — ``"console"`` or ``"otlp"`` (default depends on env)
    - ``OTEL_EXPORTER_OTLP_ENDPOINT``   — gRPC endpoint URL

    Args:
        service_name:   Human-readable service identifier shown in traces.
        enabled:        Explicitly enable or disable tracing. When *None* the
                        ``OTEL_ENABLED`` env var is consulted (default ``True``).
        exporter_type:  ``"console"`` writes spans to stdout; ``"otlp"`` sends
                        to a Collector via gRPC.  Default: ``"console"`` when
                        ``ENVIRONMENT=development``, otherwise ``"otlp"``.
        otlp_endpoint:  OTLP gRPC endpoint.  Default: ``"http://localhost:4317"``.

    Requirements: 11.5
    """
    global _tracing_initialized  # noqa: PLW0603

    if not _OTEL_AVAILABLE:
        return

    if _tracing_initialized:
        logger.debug("Tracing already initialized — skipping duplicate setup_tracing() call")
        return

    # Resolve configuration -------------------------------------------------
    if enabled is None:
        enabled = os.getenv("OTEL_ENABLED", "true").lower() not in ("false", "0", "no")

    if not enabled:
        logger.info("Distributed tracing is disabled (OTEL_ENABLED=false)")
        _tracing_initialized = True
        return

    # Resolve service name
    if service_name is None:
        service_name = os.getenv("OTEL_SERVICE_NAME")
    if not service_name:
        try:
            from app.core.config import settings
            service_name = settings.APP_NAME
        except Exception:  # noqa: BLE001
            service_name = "ai-receptionist-platform"

    # Resolve exporter type
    if exporter_type is None:
        exporter_type = os.getenv("OTEL_EXPORTER_TYPE")
    if not exporter_type:
        try:
            from app.core.config import settings
            exporter_type = "console" if settings.ENVIRONMENT == "development" else "otlp"
        except Exception:  # noqa: BLE001
            exporter_type = "console"

    # Resolve OTLP endpoint
    if otlp_endpoint is None:
        otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")

    # Build resource ---------------------------------------------------------
    resource = Resource(attributes={SERVICE_NAME: service_name})

    # Build TracerProvider with the chosen exporter -------------------------
    provider = TracerProvider(resource=resource)

    if exporter_type == "otlp":
        try:
            otlp_exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
            provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
            logger.info(
                "OpenTelemetry tracing configured with OTLP exporter",
                extra={"otlp_endpoint": otlp_endpoint, "service_name": service_name},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Failed to create OTLP exporter (%s) — falling back to console exporter", exc
            )
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    else:
        # Console exporter — human-readable span output to stdout
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
        logger.info(
            "OpenTelemetry tracing configured with console exporter",
            extra={"service_name": service_name},
        )

    # Register as the global provider ----------------------------------------
    trace.set_tracer_provider(provider)

    # Configure W3C TraceContext + Baggage propagators -----------------------
    set_global_textmap(
        CompositePropagator(
            [
                TraceContextTextMapPropagator(),
                W3CBaggagePropagator(),
            ]
        )
    )

    _tracing_initialized = True
    logger.info(
        "Distributed tracing initialised",
        extra={
            "service_name": service_name,
            "exporter": exporter_type,
            "otel_available": True,
        },
    )


def get_tracer(name: str) -> "trace.Tracer":
    """
    Return an OpenTelemetry ``Tracer`` for *name*.

    Prefer this over ``opentelemetry.trace.get_tracer`` directly so callers
    don't need to import from opentelemetry at their call sites.  Returns a
    no-op tracer if the opentelemetry SDK is not installed.

    Args:
        name: Typically ``__name__`` of the calling module.

    Requirements: 11.5
    """
    if not _OTEL_AVAILABLE:
        return _NoopTracer()  # type: ignore[return-value]
    return trace.get_tracer(name)


def add_tenant_span_attribute(span: Any, tenant_id: Any) -> None:
    """
    Set ``tenant_id`` as an attribute on *span*.

    This should be called in every operation that is scoped to a tenant so
    that traces can be filtered by tenant in any APM tool.

    Args:
        span:       An OpenTelemetry ``Span`` (or any object with a
                    ``set_attribute`` method).  Passing ``None`` or a no-op
                    span is safe.
        tenant_id:  Business UUID (str, UUID, or any type coercible to str).

    Requirements: 11.5
    """
    if span is None or not _OTEL_AVAILABLE:
        return
    try:
        span.set_attribute("tenant_id", str(tenant_id) if tenant_id else "")
    except Exception as exc:  # noqa: BLE001
        logger.debug("add_tenant_span_attribute failed: %s", exc)


def record_span_error(span: Any, exc: Exception) -> None:
    """
    Mark *span* as errored and record the exception details.

    Args:
        span: An OpenTelemetry ``Span``.
        exc:  The exception that caused the error.

    Requirements: 11.5
    """
    if span is None or not _OTEL_AVAILABLE:
        return
    try:
        from opentelemetry.trace import StatusCode

        span.record_exception(exc)
        span.set_status(StatusCode.ERROR, str(exc))
    except Exception as inner:  # noqa: BLE001
        logger.debug("record_span_error failed: %s", inner)


# ---------------------------------------------------------------------------
# FastAPI instrumentation
# ---------------------------------------------------------------------------


def instrument_fastapi(app: Any) -> None:
    """
    Apply ``FastAPIInstrumentor`` to *app*.

    This attaches OTel middleware that:
    - Creates a server span for every HTTP request.
    - Propagates ``traceparent`` / ``tracestate`` headers from incoming
      requests.
    - Records span attributes: HTTP method, path, status code.

    Should be called **once**, after the FastAPI ``app`` object is created
    but before any routers are included.

    Args:
        app: The ``FastAPI`` (or ``Starlette``) application instance.

    Requirements: 11.5
    """
    if not _OTEL_AVAILABLE:
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(
            app,
            # Exclude noisy internal endpoints from tracing
            excluded_urls="/health,/health/ready,/metrics",
        )
        logger.info("FastAPI OpenTelemetry instrumentation applied")
    except ImportError:
        logger.warning(
            "opentelemetry-instrumentation-fastapi not installed — "
            "FastAPI auto-instrumentation skipped"
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to instrument FastAPI: %s", exc)


# ---------------------------------------------------------------------------
# SQLAlchemy instrumentation
# ---------------------------------------------------------------------------


def instrument_sqlalchemy(engine: Any = None) -> None:
    """
    Apply ``SQLAlchemyInstrumentor`` to capture database query spans.

    When *engine* is ``None`` the instrumentor hooks at the library level
    and captures spans for any engine created afterwards.  Pass an explicit
    engine to instrument an already-created engine.

    Args:
        engine: A SQLAlchemy ``Engine`` or ``AsyncEngine`` instance, or
                ``None`` to use library-level instrumentation.

    Requirements: 11.5
    """
    if not _OTEL_AVAILABLE:
        return
    try:
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        kwargs: dict[str, Any] = {}
        if engine is not None:
            kwargs["engine"] = engine

        SQLAlchemyInstrumentor().instrument(**kwargs)
        logger.info("SQLAlchemy OpenTelemetry instrumentation applied")
    except ImportError:
        logger.warning(
            "opentelemetry-instrumentation-sqlalchemy not installed — "
            "SQLAlchemy auto-instrumentation skipped"
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to instrument SQLAlchemy: %s", exc)


# ---------------------------------------------------------------------------
# httpx instrumentation
# ---------------------------------------------------------------------------


def instrument_httpx() -> None:
    """
    Apply ``HTTPXClientInstrumentor`` to inject trace context into all
    outbound httpx requests.

    This covers all external service calls made through ``httpx.AsyncClient``
    or ``httpx.Client``, including calls to:
    - WhatsApp Cloud API
    - Google Calendar API
    - OpenAI API

    Call this **once** at startup.  It instruments at the library level so
    all ``AsyncClient`` instances created afterwards are automatically covered.

    Requirements: 11.5
    """
    if not _OTEL_AVAILABLE:
        return
    try:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument()
        logger.info("httpx OpenTelemetry instrumentation applied")
    except ImportError:
        logger.warning(
            "opentelemetry-instrumentation-httpx not installed — "
            "httpx auto-instrumentation skipped"
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to instrument httpx: %s", exc)


# ---------------------------------------------------------------------------
# Trace context propagation helpers
# ---------------------------------------------------------------------------


def get_current_trace_id() -> str:
    """
    Return the current trace ID as a 32-character hex string, or an empty
    string if there is no active span.

    Useful for injecting the trace ID into log records so that logs and
    traces can be correlated in an APM tool.

    Requirements: 11.5
    """
    if not _OTEL_AVAILABLE:
        return ""
    try:
        span = trace.get_current_span()
        ctx = span.get_span_context()
        if ctx and ctx.is_valid:
            return format(ctx.trace_id, "032x")
    except Exception as exc:  # noqa: BLE001
        logger.debug("get_current_trace_id failed: %s", exc)
    return ""


def get_current_span_id() -> str:
    """
    Return the current span ID as a 16-character hex string, or empty string.

    Requirements: 11.5
    """
    if not _OTEL_AVAILABLE:
        return ""
    try:
        span = trace.get_current_span()
        ctx = span.get_span_context()
        if ctx and ctx.is_valid:
            return format(ctx.span_id, "016x")
    except Exception as exc:  # noqa: BLE001
        logger.debug("get_current_span_id failed: %s", exc)
    return ""


# ---------------------------------------------------------------------------
# No-op fallback tracer (used when OTel is not installed)
# ---------------------------------------------------------------------------


class _NoopSpan:
    """Minimal no-op span used when opentelemetry is not available."""

    def set_attribute(self, key: str, value: Any) -> None:  # noqa: ARG002
        pass

    def record_exception(self, exc: Exception) -> None:  # noqa: ARG002
        pass

    def set_status(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> "_NoopSpan":
        return self

    def __exit__(self, *args: Any) -> None:
        pass


class _NoopTracer:
    """Minimal no-op tracer used when opentelemetry is not available."""

    def start_as_current_span(self, name: str, **kwargs: Any) -> "_NoopSpan":  # noqa: ARG002
        return _NoopSpan()

    def start_span(self, name: str, **kwargs: Any) -> "_NoopSpan":  # noqa: ARG002
        return _NoopSpan()
