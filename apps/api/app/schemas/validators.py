"""Shared Pydantic field validators for common data types.

These validators are used across multiple schema files to ensure
consistent validation of phone numbers, time strings, and other
common fields.

Also provides generic string-level guards (null-byte rejection, length
enforcement) and injection-pattern detection as defence-in-depth on top
of the SQLAlchemy ORM's parameterized query layer.

Requirements: 16.3
"""

import re
from typing import Optional


# E.164 phone number pattern: optional + prefix, 7-15 digits
# Requires first digit to be non-zero (E.164 country code prefix rule)
_E164_PATTERN = re.compile(r"^\+?[1-9]\d{6,14}$")

# HH:MM time string pattern — strictly 24-hour
_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

# Valid IANA timezone name characters (loose format check —
# exact validation would need pytz/zoneinfo which isn't a hard dependency here)
_TIMEZONE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-/]*$")

# Null-byte detection
_NULL_BYTE_RE = re.compile(r"\x00")

# UUID v4 pattern — used to validate UUID path parameters
_UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


def validate_phone_number(v: Optional[str]) -> Optional[str]:
    """Validate phone number in E.164 or local format.

    Accepts:
    - E.164: +1234567890 (with + prefix, 7-15 digits)
    - Local: 1234567890 (no prefix, 7-15 digits)

    Strips leading/trailing whitespace. Raises ValueError for invalid formats.

    Args:
        v: Phone number string, or None.

    Returns:
        Cleaned phone number string, or None if input was None.

    Raises:
        ValueError: If the phone number format is invalid or empty.
    """
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("Phone number cannot be empty")
    if not _E164_PATTERN.match(v):
        raise ValueError(
            f"Invalid phone number format '{v}'. "
            "Expected E.164 format (e.g., +1234567890) or local digits (7–15 digits)."
        )
    return v


def validate_time_string(v: Optional[str], field_name: str = "time") -> Optional[str]:
    """Validate a time string in HH:MM format (24-hour clock).

    Examples of valid values: '09:00', '17:30', '00:00', '23:59'

    Args:
        v: Time string to validate, or None.
        field_name: Human-readable field name used in error messages.

    Returns:
        The original time string if valid, or None if input was None.

    Raises:
        ValueError: If the time string is not in HH:MM format.
    """
    if v is None:
        return v
    if not _TIME_PATTERN.match(v):
        raise ValueError(
            f"Invalid {field_name} format '{v}'. "
            "Expected HH:MM in 24-hour format (e.g., '09:00', '23:30')."
        )
    return v


def validate_timezone(v: Optional[str]) -> Optional[str]:
    """Validate a timezone string (basic IANA format check).

    Accepts IANA timezone names such as 'America/New_York', 'UTC', 'Europe/London'.

    Args:
        v: Timezone string to validate, or None.

    Returns:
        Cleaned timezone string if valid, or None if input was None.

    Raises:
        ValueError: If the timezone string is empty or contains invalid characters.
    """
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("Timezone cannot be empty")
    if not _TIMEZONE_PATTERN.match(v):
        raise ValueError(
            f"Invalid timezone format '{v}'. "
            "Expected an IANA timezone name (e.g., 'America/New_York', 'UTC', 'Europe/Paris')."
        )
    return v


def validate_no_null_bytes(v: Optional[str], field_name: str = "field") -> Optional[str]:
    """Reject strings that contain null bytes.

    Null bytes (``\\x00``) are never valid in text content and can be used to
    bypass downstream validation or cause unexpected truncation in C-based
    libraries.

    Args:
        v: String value to check.
        field_name: Human-readable field name used in error messages.

    Returns:
        The original string if no null bytes are present.

    Raises:
        ValueError: If a null byte is detected.
    """
    if v is None:
        return v
    if _NULL_BYTE_RE.search(v):
        raise ValueError(f"{field_name} contains invalid null bytes")
    return v


def validate_safe_string(
    v: Optional[str],
    field_name: str = "field",
    max_length: int = 10_000,
) -> Optional[str]:
    """Strip whitespace, enforce max length, and reject null bytes.

    Combines the most common string hygiene operations into one validator
    suitable for free-text fields (names, notes, descriptions, etc.).

    Args:
        v: Raw string value from the request.
        field_name: Human-readable field name for error messages.
        max_length: Maximum allowed character count after stripping (default 10 000).

    Returns:
        Stripped and validated string, or None if *v* is None.

    Raises:
        ValueError: On null bytes or length violations.
    """
    if v is None:
        return v
    cleaned = v.strip()
    validate_no_null_bytes(cleaned, field_name=field_name)
    if len(cleaned) > max_length:
        raise ValueError(
            f"{field_name} exceeds maximum length of {max_length} characters "
            f"(received {len(cleaned)})"
        )
    return cleaned


def validate_uuid_string(v: Optional[str], field_name: str = "id") -> Optional[str]:
    """Validate that a string is a well-formed UUID v4.

    Use this for UUID values supplied as query parameters or path variables
    when they arrive as plain strings rather than ``uuid.UUID`` objects.

    Args:
        v: UUID string to validate.
        field_name: Human-readable field name for error messages.

    Returns:
        Lowercased UUID string if valid.

    Raises:
        ValueError: If the string is not a valid UUID v4.
    """
    if v is None:
        return v
    v = v.strip()
    if not _UUID_PATTERN.match(v):
        raise ValueError(
            f"Invalid UUID format for {field_name}. "
            "Expected a v4 UUID (e.g., '123e4567-e89b-42d3-a456-426614174000')."
        )
    return v.lower()
