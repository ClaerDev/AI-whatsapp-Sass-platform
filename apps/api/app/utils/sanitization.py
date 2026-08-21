"""Input sanitization utilities for the AI Receptionist Platform.

Provides helpers to:
- Strip leading/trailing whitespace and reject null bytes from string fields
- Detect and block obvious SQL injection and XSS script injection patterns
  in free-text inputs (defense-in-depth on top of the SQLAlchemy ORM, which
  uses parameterized queries by default)
- Escape HTML special characters from strings included in responses

**SQL injection prevention note:**
The platform's primary defense against SQL injection is SQLAlchemy's ORM
which uses parameterized queries for all database operations.  Any raw SQL
executed via ``sqlalchemy.text()`` must use bound parameters (``text(...).bindparams(...)``
or ``:param`` syntax).  The ``check_injection_patterns`` function below acts
as a secondary, best-effort guard for free-text fields.

Requirements: 16.3
"""

import html
import re
from typing import Optional


# ---------------------------------------------------------------------------
# Compiled patterns
# ---------------------------------------------------------------------------

# Characters and sequences that signal a null-byte injection attempt
_NULL_BYTE_RE = re.compile(r"\x00")

# Common SQL injection keyword sequences.  Matches case-insensitively.
# Designed to catch classic payloads without blocking legitimate business text.
_SQL_INJECTION_RE = re.compile(
    r"(--|;|'|\b(SELECT|INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|EXEC|"
    r"UNION|CAST|CONVERT|DECLARE|WAITFOR|BENCHMARK|SLEEP|XP_CMDSHELL|"
    r"INFORMATION_SCHEMA|SYS\.|SYSOBJECTS)\b)",
    re.IGNORECASE,
)

# Obvious script-injection tags and event handlers used for XSS.
_XSS_RE = re.compile(
    r"(<\s*script|</\s*script|javascript\s*:|vbscript\s*:|on\w+\s*=|"
    r"<\s*iframe|<\s*object|<\s*embed|<\s*link|<\s*meta|data:\s*text/html)",
    re.IGNORECASE,
)

# Maximum allowed byte length for generic free-text strings when no explicit
# limit has been enforced by the Pydantic schema.
_DEFAULT_MAX_LEN = 10_000


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def sanitize_string(
    value: Optional[str],
    *,
    max_length: int = _DEFAULT_MAX_LEN,
    field_name: str = "field",
) -> Optional[str]:
    """Strip whitespace and reject null bytes from a string value.

    This is the baseline sanitizer that should be applied to every free-text
    string received from the client before it is stored or processed.

    Args:
        value: The raw string value from the request.
        max_length: Maximum allowed byte length (default 10 000).
        field_name: Human-readable field name used in error messages.

    Returns:
        The cleaned string, or ``None`` if *value* was ``None``.

    Raises:
        ValueError: If the value contains a null byte or exceeds *max_length*.
    """
    if value is None:
        return None

    # Reject null bytes — they are never valid in text content and can be used
    # to bypass downstream validation.
    if _NULL_BYTE_RE.search(value):
        raise ValueError(f"{field_name} contains invalid null bytes")

    cleaned = value.strip()

    # Enforce maximum length after stripping whitespace.
    if len(cleaned) > max_length:
        raise ValueError(
            f"{field_name} exceeds maximum length of {max_length} characters "
            f"(received {len(cleaned)} characters)"
        )

    return cleaned


def check_injection_patterns(
    value: Optional[str],
    *,
    field_name: str = "field",
    check_sql: bool = True,
    check_xss: bool = True,
) -> Optional[str]:
    """Detect obvious SQL injection and XSS patterns in free-text input.

    This is a *defense-in-depth* check.  The primary SQL injection defense is
    SQLAlchemy's parameterized query layer.  This check acts as an additional
    signal and should be applied to fields where users can submit arbitrary
    text that will be *stored* and *later rendered* (e.g., notes, names,
    descriptions).

    Returns the original value if no patterns are detected.

    Args:
        value: The raw string value to inspect.
        field_name: Human-readable field name used in error messages.
        check_sql: Whether to check for SQL injection patterns (default True).
        check_xss: Whether to check for XSS script injection (default True).

    Returns:
        The original string unchanged if safe, or ``None`` if *value* is ``None``.

    Raises:
        ValueError: If a suspicious pattern is detected.
    """
    if value is None:
        return None

    if check_sql and _SQL_INJECTION_RE.search(value):
        raise ValueError(
            f"{field_name} contains characters or keywords that are not allowed. "
            "Please remove any special SQL characters and try again."
        )

    if check_xss and _XSS_RE.search(value):
        raise ValueError(
            f"{field_name} contains disallowed HTML or script content. "
            "Plain text only."
        )

    return value


def escape_html(value: Optional[str]) -> Optional[str]:
    """Escape HTML special characters in a string.

    Converts ``<``, ``>``, ``&``, ``'``, and ``"`` to their HTML entity
    equivalents.  Useful when injecting user-supplied text into any context
    that may be rendered as HTML.

    For JSON API responses this is generally not needed (JSON is not HTML),
    but can be applied as a belt-and-suspenders measure when building
    user-visible strings.

    Args:
        value: The string to escape.

    Returns:
        The HTML-escaped string, or ``None`` if *value* was ``None``.
    """
    if value is None:
        return None
    return html.escape(value, quote=True)


def sanitize_and_validate(
    value: Optional[str],
    *,
    max_length: int = _DEFAULT_MAX_LEN,
    field_name: str = "field",
    check_sql: bool = True,
    check_xss: bool = True,
) -> Optional[str]:
    """Convenience wrapper: sanitize then check for injection patterns.

    Combines :func:`sanitize_string` and :func:`check_injection_patterns` in
    a single call.  Suitable for use as a Pydantic ``field_validator`` body.

    Args:
        value: The raw string value from the request.
        max_length: Maximum allowed length (default 10 000 characters).
        field_name: Human-readable field name for error messages.
        check_sql: Whether to check for SQL injection (default True).
        check_xss: Whether to check for XSS patterns (default True).

    Returns:
        The sanitized string, or ``None`` if *value* is ``None``.

    Raises:
        ValueError: If the value is invalid or contains suspicious patterns.
    """
    cleaned = sanitize_string(value, max_length=max_length, field_name=field_name)
    return check_injection_patterns(
        cleaned,
        field_name=field_name,
        check_sql=check_sql,
        check_xss=check_xss,
    )
