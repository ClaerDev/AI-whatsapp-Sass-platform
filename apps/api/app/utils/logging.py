"""Structured logging utilities for the AI Receptionist Platform.

Provides:
- JSON-formatted log records via ``python-json-logger``
- Per-request correlation IDs stored in ``contextvars``
- Context binding helpers for tenant_id, user_id, endpoint, duration
- ``log_ai_interaction()`` for capturing every OpenAI prompt/response pair

Requirements: 11.1, 11.2

Usage::

    from app.utils.logging import configure_logging, get_logger, bind_context, log_ai_interaction

    # Call once at application startup
    configure_logging()

    # In a service / endpoint
    logger = get_logger(__name__)
    bind_context(tenant_id="abc", user_id="xyz")
    logger.info("Handling request")

    # After an AI call
    await log_ai_interaction(
        logger=logger,
        tenant_id=tenant_id,
        model="gpt-4",
        prompt_messages=[...],
        response_content="Hello!",
        token_usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    )
"""

import logging
import logging.config
import uuid
from contextvars import ContextVar
from typing import Any, Optional

from pythonjsonlogger import jsonlogger

# ---------------------------------------------------------------------------
# Context variables — propagated automatically across async tasks
# ---------------------------------------------------------------------------

#: Unique identifier generated once per HTTP request.
_correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="")

#: Tenant UUID string bound at the start of a request (once JWT is decoded).
_tenant_id_var: ContextVar[str] = ContextVar("tenant_id", default="")

#: User UUID string — set when the JWT is available.
_user_id_var: ContextVar[str] = ContextVar("user_id", default="")

#: Current endpoint path, e.g. ``/api/v1/conversations``.
_endpoint_var: ContextVar[str] = ContextVar("endpoint", default="")


# ---------------------------------------------------------------------------
# Correlation ID helpers
# ---------------------------------------------------------------------------


def generate_correlation_id() -> str:
    """Generate a new random correlation ID (UUID4 hex string)."""
    return uuid.uuid4().hex


def set_correlation_id(correlation_id: str) -> None:
    """Store *correlation_id* in the current async context."""
    _correlation_id_var.set(correlation_id)


def get_correlation_id() -> str:
    """Return the current request's correlation ID (empty string if none)."""
    return _correlation_id_var.get()


# ---------------------------------------------------------------------------
# Context binding
# ---------------------------------------------------------------------------


def bind_context(
    *,
    tenant_id: Optional[str] = None,
    user_id: Optional[str] = None,
    endpoint: Optional[str] = None,
    correlation_id: Optional[str] = None,
) -> None:
    """
    Bind contextual fields to the current async context.

    These values are injected automatically into every log record emitted
    from the same async task (or any child task created afterwards) via
    :class:`ContextInjectingFilter`.

    Args:
        tenant_id:      Business / tenant UUID string.
        user_id:        Authenticated user UUID string.
        endpoint:       Request path (e.g. ``/api/v1/leads``).
        correlation_id: Override the auto-generated correlation ID.
    """
    if tenant_id is not None:
        _tenant_id_var.set(tenant_id)
    if user_id is not None:
        _user_id_var.set(user_id)
    if endpoint is not None:
        _endpoint_var.set(endpoint)
    if correlation_id is not None:
        _correlation_id_var.set(correlation_id)


# ---------------------------------------------------------------------------
# Custom JSON formatter
# ---------------------------------------------------------------------------


class _ContextInjectingFormatter(jsonlogger.JsonFormatter):
    """
    Extend ``JsonFormatter`` to inject the correlation / context variables
    stored in :mod:`contextvars` into every log record automatically.

    The injected fields are:
    - ``correlation_id`` — request-scoped UUID
    - ``tenant_id``      — business / tenant UUID
    - ``user_id``        — authenticated user UUID (may be empty)
    - ``endpoint``       — current request path (may be empty)
    """

    def add_fields(
        self,
        log_record: dict[str, Any],
        record: logging.LogRecord,
        message_dict: dict[str, Any],
    ) -> None:
        super().add_fields(log_record, record, message_dict)

        # Inject context variables — only include non-empty values to keep
        # logs concise when a field is not yet set (e.g. before auth).
        if correlation_id := _correlation_id_var.get():
            log_record["correlation_id"] = correlation_id
        if tenant_id := _tenant_id_var.get():
            log_record["tenant_id"] = tenant_id
        if user_id := _user_id_var.get():
            log_record["user_id"] = user_id
        if endpoint := _endpoint_var.get():
            log_record["endpoint"] = endpoint


# ---------------------------------------------------------------------------
# Logger factory
# ---------------------------------------------------------------------------


def get_logger(name: str) -> logging.Logger:
    """
    Return a standard :class:`logging.Logger` for *name*.

    Prefer this over ``logging.getLogger`` directly so that callers
    don't need to import the standard library themselves.
    """
    return logging.getLogger(name)


# ---------------------------------------------------------------------------
# Logging configuration
# ---------------------------------------------------------------------------


def configure_logging(log_level: str = "INFO") -> None:
    """
    Configure application-wide structured JSON logging.

    Call this **once** during application startup (e.g. inside the FastAPI
    lifespan handler).  Subsequent calls are safe but have no effect beyond
    updating the root log level.

    The configuration:
    - Attaches :class:`_ContextInjectingFormatter` to the root handler so
      every logger in the process emits JSON with context fields.
    - Sets the root log level from *log_level*.
    - Suppresses overly verbose third-party loggers.

    Args:
        log_level: Log level string (e.g. ``"INFO"``, ``"DEBUG"``).
                   Defaults to ``"INFO"``.
    """
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    formatter = _ContextInjectingFormatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root = logging.getLogger()
    # Remove any pre-existing handlers to avoid duplicate output
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(numeric_level)

    # Quiet down noisy third-party loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)
    logging.getLogger("langchain").setLevel(logging.WARNING)


# ---------------------------------------------------------------------------
# AI interaction logging
# ---------------------------------------------------------------------------


def log_ai_interaction(
    logger: logging.Logger,
    *,
    tenant_id: Any,
    model: str,
    prompt_messages: list[dict[str, str]],
    response_content: str,
    token_usage: Optional[dict[str, int]] = None,
    finish_reason: Optional[str] = None,
    duration_ms: Optional[float] = None,
    extra: Optional[dict[str, Any]] = None,
) -> None:
    """
    Emit a structured INFO log record capturing a complete AI interaction.

    Logs the full prompt/response at DEBUG level and a summary at INFO level
    so that production deployments can disable verbose prompt logging without
    losing observability.

    Requirements: 11.2

    Args:
        logger:           Logger instance of the calling module.
        tenant_id:        Business / tenant UUID (any type, coerced to str).
        model:            OpenAI model identifier (e.g. ``"gpt-4-turbo-preview"``).
        prompt_messages:  List of ``{"role": ..., "content": ...}`` dicts sent
                          to the API.  At DEBUG level the full content is logged;
                          at INFO level only the last user message is included.
        response_content: The AI-generated reply text.
        token_usage:      Dict with ``prompt_tokens``, ``completion_tokens``,
                          and ``total_tokens`` keys.
        finish_reason:    OpenAI finish_reason string (e.g. ``"stop"``).
        duration_ms:      Request round-trip duration in milliseconds.
        extra:            Additional key/value pairs to merge into the record.
    """
    correlation_id = get_correlation_id()
    tenant_str = str(tenant_id) if tenant_id else ""

    # Build the base record shared across both log levels
    base: dict[str, Any] = {
        "event": "ai_interaction",
        "model": model,
        "finish_reason": finish_reason,
        "correlation_id": correlation_id or None,
        "tenant_id": tenant_str or None,
    }

    if token_usage:
        base["prompt_tokens"] = token_usage.get("prompt_tokens")
        base["completion_tokens"] = token_usage.get("completion_tokens")
        base["total_tokens"] = token_usage.get("total_tokens")

    if duration_ms is not None:
        base["duration_ms"] = round(duration_ms, 2)

    if extra:
        base.update(extra)

    # Verbose debug record — includes full prompt and response
    if logger.isEnabledFor(logging.DEBUG):
        debug_record = {**base, "prompt_messages": prompt_messages, "response": response_content}
        logger.debug("AI interaction detail", extra=debug_record)

    # Concise info record — just the last user turn and response preview
    last_user_msg = ""
    for msg in reversed(prompt_messages):
        if msg.get("role") == "user":
            last_user_msg = (msg.get("content") or "")[:200]
            break

    info_record = {
        **base,
        "last_user_message_preview": last_user_msg,
        "response_preview": response_content[:200] if response_content else "",
    }
    logger.info("AI interaction", extra=info_record)
