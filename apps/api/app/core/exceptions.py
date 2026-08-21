"""Custom exception classes for the AI Receptionist Platform.

Every custom exception maps to a specific HTTP status code and carries a
machine-readable ``error_code`` string.  The global exception handlers in
``app/main.py`` catch these exceptions and convert them into the standardized
``ErrorResponse`` schema automatically.

Usage example
-------------
Raise in a service or router::

    from app.core.exceptions import NotFoundError, TenantMismatchError

    raise NotFoundError("Conversation not found")
    raise TenantMismatchError("Resource belongs to a different tenant")

The global handler will respond with::

    HTTP 404
    {
        "status_code": 404,
        "error_code": "not_found",
        "message": "Conversation not found",
        "details": null
    }
"""

from typing import Any, Optional


# ---------------------------------------------------------------------------
# Base exception
# ---------------------------------------------------------------------------


class AppBaseException(Exception):
    """
    Base class for all platform-specific exceptions.

    Attributes
    ----------
    status_code : int
        HTTP status code for the response.
    error_code : str
        Machine-readable error identifier (snake_case).
    message : str
        Human-readable description.
    details : Any, optional
        Additional context to include in the error response body.
    """

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(
        self,
        message: str = "An unexpected error occurred",
        details: Optional[Any] = None,
    ) -> None:
        self.message = message
        self.details = details
        super().__init__(message)


# ---------------------------------------------------------------------------
# 400 Bad Request
# ---------------------------------------------------------------------------


class BadRequestError(AppBaseException):
    """Raised when the request is syntactically correct but semantically invalid."""

    status_code = 400
    error_code = "bad_request"

    def __init__(
        self,
        message: str = "Bad request",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class ValidationError(AppBaseException):
    """
    Raised for business-logic validation failures (distinct from Pydantic
    schema validation which is handled by ``RequestValidationError``).
    """

    status_code = 400
    error_code = "validation_error"

    def __init__(
        self,
        message: str = "Validation failed",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class DuplicateResourceError(AppBaseException):
    """Raised when attempting to create a resource that already exists."""

    status_code = 409
    error_code = "duplicate_resource"

    def __init__(
        self,
        message: str = "Resource already exists",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


# ---------------------------------------------------------------------------
# 401 Unauthorized
# ---------------------------------------------------------------------------


class UnauthorizedError(AppBaseException):
    """Raised when a request lacks valid authentication credentials."""

    status_code = 401
    error_code = "unauthorized"

    def __init__(
        self,
        message: str = "Authentication required",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class InvalidCredentialsError(AppBaseException):
    """Raised when provided credentials (email/password) are incorrect."""

    status_code = 401
    error_code = "invalid_credentials"

    def __init__(
        self,
        message: str = "Invalid email or password",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class TokenExpiredError(AppBaseException):
    """Raised when an access or refresh token has expired."""

    status_code = 401
    error_code = "token_expired"

    def __init__(
        self,
        message: str = "Token has expired",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class InvalidTokenError(AppBaseException):
    """Raised when a JWT token cannot be decoded or verified."""

    status_code = 401
    error_code = "invalid_token"

    def __init__(
        self,
        message: str = "Invalid or malformed token",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


# ---------------------------------------------------------------------------
# 403 Forbidden
# ---------------------------------------------------------------------------


class ForbiddenError(AppBaseException):
    """Raised when an authenticated user lacks permission for the action."""

    status_code = 403
    error_code = "forbidden"

    def __init__(
        self,
        message: str = "Access denied",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class TenantMismatchError(AppBaseException):
    """
    Raised when a resource is accessed by a user from a different tenant.

    This is a critical multi-tenancy safety guard and should be raised
    whenever a cross-tenant access attempt is detected.
    """

    status_code = 403
    error_code = "tenant_mismatch"

    def __init__(
        self,
        message: str = "Resource does not belong to your organization",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class InsufficientRoleError(AppBaseException):
    """Raised when the user's role does not satisfy the required role."""

    status_code = 403
    error_code = "insufficient_role"

    def __init__(
        self,
        message: str = "Insufficient permissions for this action",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


# ---------------------------------------------------------------------------
# 404 Not Found
# ---------------------------------------------------------------------------


class NotFoundError(AppBaseException):
    """Raised when a requested resource does not exist."""

    status_code = 404
    error_code = "not_found"

    def __init__(
        self,
        message: str = "Resource not found",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class BusinessNotFoundError(AppBaseException):
    """Raised when the requested business/tenant cannot be found."""

    status_code = 404
    error_code = "business_not_found"

    def __init__(
        self,
        message: str = "Business not found",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class ConversationNotFoundError(AppBaseException):
    """Raised when the requested conversation cannot be found."""

    status_code = 404
    error_code = "conversation_not_found"

    def __init__(
        self,
        message: str = "Conversation not found",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class LeadNotFoundError(AppBaseException):
    """Raised when the requested lead cannot be found."""

    status_code = 404
    error_code = "lead_not_found"

    def __init__(
        self,
        message: str = "Lead not found",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class AppointmentNotFoundError(AppBaseException):
    """Raised when the requested appointment cannot be found."""

    status_code = 404
    error_code = "appointment_not_found"

    def __init__(
        self,
        message: str = "Appointment not found",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class DocumentNotFoundError(AppBaseException):
    """Raised when the requested knowledge document cannot be found."""

    status_code = 404
    error_code = "document_not_found"

    def __init__(
        self,
        message: str = "Document not found",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


# ---------------------------------------------------------------------------
# 409 Conflict
# ---------------------------------------------------------------------------


class ConflictError(AppBaseException):
    """Raised when the request conflicts with the current resource state."""

    status_code = 409
    error_code = "conflict"

    def __init__(
        self,
        message: str = "Resource conflict",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


# ---------------------------------------------------------------------------
# 422 Unprocessable Entity
# ---------------------------------------------------------------------------


class UnprocessableError(AppBaseException):
    """
    Raised when the request is well-formed but cannot be processed due to
    semantic errors that Pydantic validation did not catch.
    """

    status_code = 422
    error_code = "unprocessable_entity"

    def __init__(
        self,
        message: str = "Request cannot be processed",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


# ---------------------------------------------------------------------------
# 429 Too Many Requests
# ---------------------------------------------------------------------------


class RateLimitError(AppBaseException):
    """Raised when a tenant or IP exceeds the configured rate limit."""

    status_code = 429
    error_code = "rate_limit_exceeded"

    def __init__(
        self,
        message: str = "Rate limit exceeded. Please slow down your requests.",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


# ---------------------------------------------------------------------------
# 500 Internal Server Error
# ---------------------------------------------------------------------------


class InternalError(AppBaseException):
    """Raised for unexpected internal errors that are not client-facing."""

    status_code = 500
    error_code = "internal_error"

    def __init__(
        self,
        message: str = "An internal server error occurred",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class ExternalServiceError(AppBaseException):
    """
    Raised when a call to an external service (WhatsApp, Google Calendar,
    OpenAI) fails in a way that prevents the request from completing.
    """

    status_code = 502
    error_code = "external_service_error"

    def __init__(
        self,
        message: str = "External service unavailable",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)


class ServiceUnavailableError(AppBaseException):
    """Raised when a required platform service is temporarily unavailable."""

    status_code = 503
    error_code = "service_unavailable"

    def __init__(
        self,
        message: str = "Service temporarily unavailable",
        details: Optional[Any] = None,
    ) -> None:
        super().__init__(message=message, details=details)
