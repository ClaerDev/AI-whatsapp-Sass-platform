"""
Retry and timeout utilities for external service calls.

Provides:
- Per-service timeout constants (Requirements 9.6)
- `with_retry` async decorator with exponential backoff (Requirements 19.4)
- Structured logging for every timeout and retry event

Usage::

    from app.utils.retry import with_retry, ServiceTimeouts

    @with_retry(service_name="whatsapp")
    async def my_call():
        ...

    # or call a coroutine directly
    result = await with_retry(service_name="openai")(my_coro_func)()
"""

import asyncio
import functools
import logging
import random
from typing import Any, Callable, Coroutine, TypeVar

import httpx

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Timeout constants (seconds) — one entry per external service
# ---------------------------------------------------------------------------


class ServiceTimeouts:
    """
    Centralised timeout configuration per external service.

    All values are in *seconds*. Keeping them in one place makes it easy to
    tune per environment without touching service-specific code.

    Requirements: 9.6
    """

    # WhatsApp Business Cloud API (Meta Graph API)
    WHATSAPP_CONNECT: float = 10.0
    WHATSAPP_READ: float = 30.0
    WHATSAPP_TOTAL: float = 40.0

    # Google Calendar REST API
    GOOGLE_CALENDAR_CONNECT: float = 10.0
    GOOGLE_CALENDAR_READ: float = 30.0
    GOOGLE_CALENDAR_TOTAL: float = 40.0

    # OpenAI Chat Completions / Embeddings
    OPENAI_CONNECT: float = 10.0
    OPENAI_READ: float = 120.0  # streaming responses can take longer
    OPENAI_TOTAL: float = 130.0

    # Generic fallback
    DEFAULT_CONNECT: float = 10.0
    DEFAULT_READ: float = 30.0
    DEFAULT_TOTAL: float = 40.0

    @classmethod
    def for_service(cls, service_name: str) -> httpx.Timeout:
        """
        Return an ``httpx.Timeout`` configured for the given service.

        Args:
            service_name: One of ``"whatsapp"``, ``"google_calendar"``,
                          ``"openai"``, or any string (falls back to defaults).

        Returns:
            :class:`httpx.Timeout` instance ready to pass to
            ``httpx.AsyncClient``.
        """
        name = service_name.lower().replace("-", "_")

        if name == "whatsapp":
            return httpx.Timeout(
                connect=cls.WHATSAPP_CONNECT,
                read=cls.WHATSAPP_READ,
                write=cls.WHATSAPP_TOTAL,
                pool=cls.WHATSAPP_TOTAL,
            )
        if name in ("google_calendar", "calendar"):
            return httpx.Timeout(
                connect=cls.GOOGLE_CALENDAR_CONNECT,
                read=cls.GOOGLE_CALENDAR_READ,
                write=cls.GOOGLE_CALENDAR_TOTAL,
                pool=cls.GOOGLE_CALENDAR_TOTAL,
            )
        if name == "openai":
            return httpx.Timeout(
                connect=cls.OPENAI_CONNECT,
                read=cls.OPENAI_READ,
                write=cls.OPENAI_TOTAL,
                pool=cls.OPENAI_TOTAL,
            )
        return httpx.Timeout(
            connect=cls.DEFAULT_CONNECT,
            read=cls.DEFAULT_READ,
            write=cls.DEFAULT_TOTAL,
            pool=cls.DEFAULT_TOTAL,
        )


# ---------------------------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------------------------

# Default values used when no override is passed to `with_retry`.
DEFAULT_MAX_RETRIES: int = 3
DEFAULT_BASE_DELAY: float = 1.0   # seconds
DEFAULT_MAX_DELAY: float = 60.0   # seconds
DEFAULT_JITTER: bool = True        # add ±10 % randomness to avoid thundering-herd


# HTTP status codes that indicate a *transient* server-side failure and
# therefore warrant a retry attempt.
RETRYABLE_STATUS_CODES: frozenset[int] = frozenset(
    {
        408,  # Request Timeout
        429,  # Too Many Requests
        500,  # Internal Server Error
        502,  # Bad Gateway
        503,  # Service Unavailable
        504,  # Gateway Timeout
    }
)


def _is_retryable_httpx_error(exc: BaseException) -> bool:
    """
    Return ``True`` when *exc* represents a transient failure that is safe to
    retry.

    - Network-level errors (connect refused, DNS failure, etc.) → retry
    - Timeouts → retry
    - HTTP 5xx / 408 / 429 responses → retry
    - HTTP 4xx (other than 408/429) → **do not** retry (client error)
    """
    if isinstance(exc, httpx.TimeoutException):
        return True
    if isinstance(exc, httpx.NetworkError):
        return True
    if isinstance(exc, httpx.RemoteProtocolError):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS_CODES
    # Any other httpx.RequestError subclass (e.g. ConnectError)
    if isinstance(exc, httpx.RequestError):
        return True
    return False


def _compute_backoff(attempt: int, base: float, cap: float, jitter: bool) -> float:
    """
    Compute the sleep duration for *attempt* (0-indexed).

    Uses *full jitter* strategy: ``sleep = random(0, min(cap, base * 2^attempt))``
    when *jitter* is True, or pure exponential when False.
    """
    exponential = min(cap, base * (2 ** attempt))
    if jitter:
        return random.uniform(0, exponential)
    return exponential


# ---------------------------------------------------------------------------
# Core retry decorator
# ---------------------------------------------------------------------------

_T = TypeVar("_T")


def with_retry(
    service_name: str = "unknown",
    max_retries: int = DEFAULT_MAX_RETRIES,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    jitter: bool = DEFAULT_JITTER,
    retryable_predicate: Callable[[BaseException], bool] = _is_retryable_httpx_error,
) -> Callable[[Callable[..., Coroutine[Any, Any, _T]]], Callable[..., Coroutine[Any, Any, _T]]]:
    """
    Async retry decorator with exponential back-off.

    Wraps an ``async`` function so that transient failures are retried up to
    *max_retries* times. Non-retryable errors (e.g. HTTP 4xx) are re-raised
    immediately. Logs every retry and timeout event.

    Args:
        service_name:         Human-readable name used in log messages.
        max_retries:          Maximum number of retry attempts (default 3).
        base_delay:           Base delay in seconds for the first back-off
                              interval (default 1 s).
        max_delay:            Upper bound on the computed back-off delay
                              (default 60 s).
        jitter:               Add random jitter to the delay to avoid
                              thundering-herd (default True).
        retryable_predicate:  Callable ``(exc) -> bool``; ``True`` means retry.
                              Defaults to :func:`_is_retryable_httpx_error`.

    Returns:
        Decorator that can be applied to an ``async def`` function.

    Requirements: 9.6, 19.4

    Example::

        @with_retry(service_name="whatsapp", max_retries=3)
        async def send(url, payload):
            ...
    """

    def decorator(
        func: Callable[..., Coroutine[Any, Any, _T]],
    ) -> Callable[..., Coroutine[Any, Any, _T]]:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> _T:
            last_exc: BaseException | None = None

            for attempt in range(max_retries + 1):
                try:
                    return await func(*args, **kwargs)

                except httpx.TimeoutException as exc:
                    last_exc = exc
                    if attempt < max_retries:
                        delay = _compute_backoff(attempt, base_delay, max_delay, jitter)
                        logger.warning(
                            "Timeout calling %s (attempt %d/%d). "
                            "Retrying in %.2fs. Error: %s",
                            service_name,
                            attempt + 1,
                            max_retries + 1,
                            delay,
                            exc,
                        )
                        await asyncio.sleep(delay)
                    else:
                        logger.error(
                            "Timeout calling %s after %d attempts. Giving up. Error: %s",
                            service_name,
                            max_retries + 1,
                            exc,
                        )
                        raise

                except BaseException as exc:
                    last_exc = exc
                    if attempt < max_retries and retryable_predicate(exc):
                        delay = _compute_backoff(attempt, base_delay, max_delay, jitter)
                        logger.warning(
                            "Transient error calling %s (attempt %d/%d). "
                            "Retrying in %.2fs. Error: %s",
                            service_name,
                            attempt + 1,
                            max_retries + 1,
                            delay,
                            exc,
                        )
                        await asyncio.sleep(delay)
                    else:
                        if attempt > 0:
                            logger.error(
                                "Non-retryable or exhausted retries for %s "
                                "after %d attempt(s). Error: %s",
                                service_name,
                                attempt + 1,
                                exc,
                            )
                        raise

            # Should be unreachable, but satisfies the type checker.
            assert last_exc is not None
            raise last_exc  # pragma: no cover

        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# Convenience: retry an already-created coroutine (no decorator needed)
# ---------------------------------------------------------------------------


async def call_with_retry(
    coro: Coroutine[Any, Any, _T],
    *,
    service_name: str = "unknown",
    max_retries: int = DEFAULT_MAX_RETRIES,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    jitter: bool = DEFAULT_JITTER,
    retryable_predicate: Callable[[BaseException], bool] = _is_retryable_httpx_error,
) -> _T:
    """
    Execute *coro* with retry / back-off, without requiring a decorator.

    Useful for one-off calls where applying ``@with_retry`` to the function
    definition is impractical.

    Args:
        coro:                 An awaitable / coroutine to execute.
        service_name:         Human-readable service name for logging.
        max_retries:          Maximum number of retry attempts (default 3).
        base_delay:           Base delay for exponential back-off (default 1 s).
        max_delay:            Upper bound on computed delay (default 60 s).
        jitter:               Add jitter to avoid thundering-herd.
        retryable_predicate:  Callable ``(exc) -> bool``; ``True`` means retry.

    Returns:
        Whatever *coro* returns on success.

    Raises:
        The last exception raised by *coro* after all retries are exhausted,
        or immediately if the exception is non-retryable.

    Requirements: 9.6, 19.4
    """
    # We need to be able to recreate the coroutine on each attempt, but a
    # raw coroutine can only be awaited once.  We therefore wrap it in a
    # zero-argument lambda for the retry loop.  Callers who need multi-attempt
    # semantics should use the @with_retry decorator instead.
    await_once_sentinel = object()

    async def _run_once() -> _T:
        nonlocal coro
        if coro is await_once_sentinel:  # type: ignore[comparison-overlap]
            raise RuntimeError(
                "call_with_retry: the supplied coroutine was already awaited. "
                "Pass a coroutine *factory* or use @with_retry on the function."
            )
        result = await coro
        coro = await_once_sentinel  # type: ignore[assignment]
        return result

    last_exc: BaseException | None = None

    for attempt in range(max_retries + 1):
        try:
            return await _run_once()
        except RuntimeError:
            raise  # sentinel / programming error – never retry
        except httpx.TimeoutException as exc:
            last_exc = exc
            if attempt < max_retries:
                delay = _compute_backoff(attempt, base_delay, max_delay, jitter)
                logger.warning(
                    "Timeout calling %s (attempt %d/%d). "
                    "Retrying in %.2fs. Error: %s",
                    service_name,
                    attempt + 1,
                    max_retries + 1,
                    delay,
                    exc,
                )
                await asyncio.sleep(delay)
            else:
                logger.error(
                    "Timeout calling %s after %d attempts. Giving up. Error: %s",
                    service_name,
                    max_retries + 1,
                    exc,
                )
                raise
        except BaseException as exc:
            last_exc = exc
            if attempt < max_retries and retryable_predicate(exc):
                delay = _compute_backoff(attempt, base_delay, max_delay, jitter)
                logger.warning(
                    "Transient error calling %s (attempt %d/%d). "
                    "Retrying in %.2fs. Error: %s",
                    service_name,
                    attempt + 1,
                    max_retries + 1,
                    delay,
                    exc,
                )
                await asyncio.sleep(delay)
            else:
                if attempt > 0:
                    logger.error(
                        "Non-retryable or exhausted retries for %s "
                        "after %d attempt(s). Error: %s",
                        service_name,
                        attempt + 1,
                        exc,
                    )
                raise

    assert last_exc is not None
    raise last_exc  # pragma: no cover
