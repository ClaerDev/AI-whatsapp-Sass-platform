"""Prometheus metrics registry for the AI Receptionist Platform.

All Prometheus instruments are defined here in one place so that:
- Metric names are consistent across the codebase.
- There are no duplicate-registration errors from re-importing.
- Middleware, services, and the AI layer all share the same objects.

Metric catalogue
----------------
HTTP layer (collected by MetricsMiddleware):
  http_request_duration_seconds   Histogram  per method/path/status_code
  http_requests_total             Counter    per method/path/status_code
  http_requests_in_progress       Gauge      per method/path

AI layer (incremented by OpenAIClient):
  ai_prompt_tokens_total          Counter    per tenant/model
  ai_completion_tokens_total      Counter    per tenant/model
  ai_requests_total               Counter    per tenant/model
  ai_request_duration_seconds     Histogram  per tenant/model

Business layer (refreshed by BusinessMetricsService):
  business_active_conversations   Gauge      per tenant
  business_leads_total            Gauge      per tenant
  business_appointments_total     Gauge      per tenant/status

Handover layer (see app/utils/handover_prometheus.py for existing instruments):
  ai_handover_total               Counter    already defined elsewhere
  ai_handover_response_seconds    Histogram  already defined elsewhere
  ai_handover_resolution_seconds  Histogram  already defined elsewhere

Requirements: 11.3
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy import — allows the app to run without prometheus_client installed
# (e.g. lightweight unit-test environments).  All public helpers guard on
# _PROMETHEUS_AVAILABLE before touching any metric objects.
# ---------------------------------------------------------------------------

try:
    from prometheus_client import Counter, Gauge, Histogram

    # ------------------------------------------------------------------
    # HTTP request metrics
    # ------------------------------------------------------------------

    HTTP_REQUEST_DURATION = Histogram(
        "http_request_duration_seconds",
        "End-to-end HTTP request processing time in seconds",
        labelnames=["method", "path", "status_code"],
        buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    )

    HTTP_REQUESTS_TOTAL = Counter(
        "http_requests_total",
        "Total HTTP requests handled",
        labelnames=["method", "path", "status_code"],
    )

    HTTP_REQUESTS_IN_PROGRESS = Gauge(
        "http_requests_in_progress",
        "Number of HTTP requests currently being processed",
        labelnames=["method", "path"],
    )

    # ------------------------------------------------------------------
    # AI token / request metrics
    # ------------------------------------------------------------------

    AI_PROMPT_TOKENS_TOTAL = Counter(
        "ai_prompt_tokens_total",
        "Total prompt tokens sent to the AI model",
        labelnames=["tenant_id", "model"],
    )

    AI_COMPLETION_TOKENS_TOTAL = Counter(
        "ai_completion_tokens_total",
        "Total completion tokens received from the AI model",
        labelnames=["tenant_id", "model"],
    )

    AI_REQUESTS_TOTAL = Counter(
        "ai_requests_total",
        "Total AI chat-completion API calls made",
        labelnames=["tenant_id", "model"],
    )

    AI_REQUEST_DURATION = Histogram(
        "ai_request_duration_seconds",
        "AI chat-completion round-trip latency in seconds",
        labelnames=["tenant_id", "model"],
        buckets=(0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 30.0, 60.0),
    )

    # ------------------------------------------------------------------
    # Business metrics (per-tenant gauges refreshed periodically)
    # ------------------------------------------------------------------

    BUSINESS_ACTIVE_CONVERSATIONS = Gauge(
        "business_active_conversations",
        "Number of active (non-resolved) conversations per tenant",
        labelnames=["tenant_id"],
    )

    BUSINESS_LEADS_TOTAL = Gauge(
        "business_leads_total",
        "Total number of leads tracked per tenant",
        labelnames=["tenant_id"],
    )

    BUSINESS_APPOINTMENTS_TOTAL = Gauge(
        "business_appointments_total",
        "Total number of appointments per tenant and status",
        labelnames=["tenant_id", "status"],
    )

    _PROMETHEUS_AVAILABLE = True

except ImportError:  # pragma: no cover
    _PROMETHEUS_AVAILABLE = False
    logger.warning(
        "prometheus_client not installed — Prometheus metrics are disabled. "
        "Install prometheus-client to enable them."
    )


# ---------------------------------------------------------------------------
# HTTP helpers (called by MetricsMiddleware)
# ---------------------------------------------------------------------------


def record_http_request(
    *,
    method: str,
    path: str,
    status_code: int,
    duration_seconds: float,
) -> None:
    """
    Record a completed HTTP request.

    Increments the request counter, observes the latency histogram, and
    decrements the in-progress gauge.

    Args:
        method: HTTP method (GET, POST, etc.)
        path: Normalised request path (route template preferred over raw URL)
        status_code: HTTP status code of the response
        duration_seconds: Request processing time in seconds
    """
    if not _PROMETHEUS_AVAILABLE:
        return
    labels = {"method": method, "path": path, "status_code": str(status_code)}
    try:
        HTTP_REQUESTS_TOTAL.labels(**labels).inc()
        HTTP_REQUEST_DURATION.labels(**labels).observe(duration_seconds)
    except Exception as exc:  # pragma: no cover
        logger.debug("record_http_request failed: %s", exc)


def inc_requests_in_progress(*, method: str, path: str) -> None:
    """Increment the in-progress gauge at the start of a request."""
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        HTTP_REQUESTS_IN_PROGRESS.labels(method=method, path=path).inc()
    except Exception as exc:  # pragma: no cover
        logger.debug("inc_requests_in_progress failed: %s", exc)


def dec_requests_in_progress(*, method: str, path: str) -> None:
    """Decrement the in-progress gauge when a request finishes."""
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        HTTP_REQUESTS_IN_PROGRESS.labels(method=method, path=path).dec()
    except Exception as exc:  # pragma: no cover
        logger.debug("dec_requests_in_progress failed: %s", exc)


# ---------------------------------------------------------------------------
# AI helpers (called by OpenAIClient)
# ---------------------------------------------------------------------------


def record_ai_token_usage(
    *,
    tenant_id: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> None:
    """
    Increment AI token counters for one completion call.

    Args:
        tenant_id: Business UUID as a string (used as Prometheus label).
        model: Model name string (e.g. ``"gpt-4-turbo-preview"``).
        prompt_tokens: Prompt token count from the API response.
        completion_tokens: Completion token count from the API response.
    """
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        AI_PROMPT_TOKENS_TOTAL.labels(tenant_id=tenant_id, model=model).inc(prompt_tokens)
        AI_COMPLETION_TOKENS_TOTAL.labels(tenant_id=tenant_id, model=model).inc(completion_tokens)
    except Exception as exc:  # pragma: no cover
        logger.debug("record_ai_token_usage failed: %s", exc)


def record_ai_request(
    *,
    tenant_id: str,
    model: str,
    duration_seconds: float,
) -> None:
    """
    Increment the AI request counter and observe the latency histogram.

    Args:
        tenant_id: Business UUID as a string.
        model: Model name string.
        duration_seconds: Round-trip duration in seconds.
    """
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        AI_REQUESTS_TOTAL.labels(tenant_id=tenant_id, model=model).inc()
        AI_REQUEST_DURATION.labels(tenant_id=tenant_id, model=model).observe(duration_seconds)
    except Exception as exc:  # pragma: no cover
        logger.debug("record_ai_request failed: %s", exc)


# ---------------------------------------------------------------------------
# Business metrics helpers (called by BusinessMetricsService)
# ---------------------------------------------------------------------------


def set_active_conversations(*, tenant_id: str, count: int) -> None:
    """Set the active-conversations gauge for a tenant."""
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        BUSINESS_ACTIVE_CONVERSATIONS.labels(tenant_id=tenant_id).set(count)
    except Exception as exc:  # pragma: no cover
        logger.debug("set_active_conversations failed: %s", exc)


def set_leads_total(*, tenant_id: str, count: int) -> None:
    """Set the total-leads gauge for a tenant."""
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        BUSINESS_LEADS_TOTAL.labels(tenant_id=tenant_id).set(count)
    except Exception as exc:  # pragma: no cover
        logger.debug("set_leads_total failed: %s", exc)


def set_appointments_by_status(*, tenant_id: str, status: str, count: int) -> None:
    """Set the appointments gauge for a specific tenant and status."""
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        BUSINESS_APPOINTMENTS_TOTAL.labels(tenant_id=tenant_id, status=status).set(count)
    except Exception as exc:  # pragma: no cover
        logger.debug("set_appointments_by_status failed: %s", exc)
