"""Standardized error response schemas.

All API error responses share a consistent structure defined here.
This ensures clients always receive the same envelope regardless of
whether the error originates from a validation failure, a business-logic
exception, or an unexpected internal error.
"""

from typing import Any, Optional

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """
    Standardized error response returned for all API errors.

    Fields
    ------
    status_code : int
        HTTP status code mirroring the response status.
    error_code : str
        Machine-readable error code (snake_case) for client-side handling.
        Examples: ``validation_error``, ``not_found``, ``unauthorized``.
    message : str
        Human-readable description of the error.
    details : Any, optional
        Additional context — e.g. per-field validation errors from Pydantic.
    """

    status_code: int = Field(..., description="HTTP status code")
    error_code: str = Field(..., description="Machine-readable error code")
    message: str = Field(..., description="Human-readable error description")
    details: Optional[Any] = Field(
        default=None,
        description="Additional error context (e.g. validation field errors)",
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "status_code": 422,
                    "error_code": "validation_error",
                    "message": "Request validation failed",
                    "details": [
                        {
                            "field": "body.email",
                            "message": "value is not a valid email address",
                        }
                    ],
                },
                {
                    "status_code": 404,
                    "error_code": "not_found",
                    "message": "Conversation not found",
                    "details": None,
                },
                {
                    "status_code": 401,
                    "error_code": "unauthorized",
                    "message": "Could not validate credentials",
                    "details": None,
                },
            ]
        }
    }


class ValidationErrorDetail(BaseModel):
    """Individual field-level validation error detail."""

    field: str = Field(..., description="Dot-separated path to the invalid field")
    message: str = Field(..., description="Validation failure reason")
    invalid_value: Optional[Any] = Field(
        default=None, description="The value that failed validation"
    )
