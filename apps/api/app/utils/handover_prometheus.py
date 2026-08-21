"""Prometheus metrics for the human handover subsystem.

Registers a minimal set of Prometheus instruments that track handover
activity across all tenants.  Per-tenant labels allow filtering in
Prometheus queries and Grafana dashboards.

Instruments:
- ``ai_handover_total`` (Counter): incremented each time a handover fires.
  Labels: tenant_id, trigger_reason.
- ``ai_handover_response_seconds`` (Histogram): duration from handover to
  first human reply, in seconds.
  Labels: tenant_id.
- ``ai_handover_resolution_seconds`` (Histogram): duration from handover to
  conversation resolved, in seconds.
  Labels: tenant_id.

Usage::

    from app.utils.handover_prometheus import (
        record_handover_counter,
        record_response_duration,
        record_resolution_duration,
    )

    record_handover_counter(tenant_id="abc", trigger_reason="explicit_request")
    record_response_duration(tenant_id="abc", seconds=120.5)
    record_resolution_duration(tenant_id="abc", seconds=600.0)

The ``/metrics`` endpoint is exposed by ``main.py`` via the
``prometheus_client`` ASGI middleware.  Full Prometheus scrape configuration
is handled in the observability task (26.2).

Requirements: 14.7, 11.3 (future)
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy import — prometheus_client is an optional dependency during testing.
# We fail gracefully if the package is not installed so that tests that do
# not need Prometheus still pass.
# ---------------------------------------------------------------------------

try:
    from prometheus_client import Counter, Histogram

    _HANDOVER_TOTAL = Counter(
        "ai_handover_total",
        "Total number of human handover events triggered",
        labelnames=["tenant_id", "trigger_reason"],
    )

    _RESPONSE_SECONDS = Histogram(
        "ai_handover_response_seconds",
        "Seconds from handover trigger to first human reply",
        labelnames=["tenant_id"],
        buckets=(30, 60, 120, 300, 600, 1200, 1800, 3600, float("inf")),
    )

    _RESOLUTION_SECONDS = Histogram(
        "ai_handover_resolution_seconds",
        "Seconds from handover trigger to conversation resolved",
        labelnames=["tenant_id"],
        buckets=(60, 300, 600, 1200, 1800, 3600, 7200, 14400, float("inf")),
    )

    _PROMETHEUS_AVAILABLE = True

except ImportError:  # pragma: no cover
    _PROMETHEUS_AVAILABLE = False
    logger.warning(
        "prometheus_client is not installed — handover Prometheus metrics are disabled. "
        "Install prometheus-client to enable them."
    )


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def record_handover_counter(*, tenant_id: str, trigger_reason: str = "other") -> None:
    """
    Increment the ``ai_handover_total`` counter.

    Args:
        tenant_id: Business UUID as a string (used as a Prometheus label).
        trigger_reason: Why the handover was triggered.
    """
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        _HANDOVER_TOTAL.labels(
            tenant_id=tenant_id, trigger_reason=trigger_reason
        ).inc()
    except Exception as exc:  # pragma: no cover
        logger.debug("record_handover_counter failed: %s", exc)


def record_response_duration(*, tenant_id: str, seconds: float) -> None:
    """
    Observe a response duration in the ``ai_handover_response_seconds``
    histogram.

    Args:
        tenant_id: Business UUID as a string.
        seconds: Time in seconds from handover to first human reply.
    """
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        _RESPONSE_SECONDS.labels(tenant_id=tenant_id).observe(seconds)
    except Exception as exc:  # pragma: no cover
        logger.debug("record_response_duration failed: %s", exc)


def record_resolution_duration(*, tenant_id: str, seconds: float) -> None:
    """
    Observe a resolution duration in the ``ai_handover_resolution_seconds``
    histogram.

    Args:
        tenant_id: Business UUID as a string.
        seconds: Time in seconds from handover to resolution.
    """
    if not _PROMETHEUS_AVAILABLE:
        return
    try:
        _RESOLUTION_SECONDS.labels(tenant_id=tenant_id).observe(seconds)
    except Exception as exc:  # pragma: no cover
        logger.debug("record_resolution_duration failed: %s", exc)
