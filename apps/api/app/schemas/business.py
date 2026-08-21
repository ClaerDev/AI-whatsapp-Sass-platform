"""Pydantic schemas for business endpoints.

Covers business profile responses, update requests, external service
connection payloads (WhatsApp, Google Calendar), and structured business
hours / AI configuration sub-models.

Requirements: 8.7, 17.1, 17.3, 17.5, 17.6, 9.3
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.validators import validate_phone_number, validate_time_string, validate_timezone


# ---------------------------------------------------------------------------
# Business hours sub-models
# ---------------------------------------------------------------------------


class BusinessHoursDay(BaseModel):
    """Operating hours for a single day of the week.

    Both ``open`` and ``close`` must be in HH:MM 24-hour format.
    When ``is_closed`` is True the open/close values are still stored
    but are not interpreted during validation.
    """

    open: str = Field(
        ...,
        description="Opening time in HH:MM 24-hour format, e.g. '09:00'",
    )
    close: str = Field(
        ...,
        description="Closing time in HH:MM 24-hour format, e.g. '17:00'",
    )
    is_closed: bool = Field(
        False,
        description="Set to True if the business is closed on this day",
    )

    @field_validator("open")
    @classmethod
    def validate_open(cls, v: str) -> str:
        return validate_time_string(v, "open time")  # type: ignore[return-value]

    @field_validator("close")
    @classmethod
    def validate_close(cls, v: str) -> str:
        return validate_time_string(v, "close time")  # type: ignore[return-value]

    @model_validator(mode="after")
    def validate_close_after_open(self) -> "BusinessHoursDay":
        """Ensure close time is strictly after open time when the day is not closed."""
        if not self.is_closed and self.open >= self.close:
            raise ValueError(
                f"Close time '{self.close}' must be after open time '{self.open}'"
            )
        return self

    model_config = {
        "json_schema_extra": {
            "example": {"open": "09:00", "close": "17:00", "is_closed": False}
        }
    }


class BusinessHours(BaseModel):
    """Business operating hours for each day of the week.

    Each day is optional — omit a day to leave it unconfigured.
    The ``timezone`` field should be a valid IANA timezone name.
    """

    monday: Optional[BusinessHoursDay] = None
    tuesday: Optional[BusinessHoursDay] = None
    wednesday: Optional[BusinessHoursDay] = None
    thursday: Optional[BusinessHoursDay] = None
    friday: Optional[BusinessHoursDay] = None
    saturday: Optional[BusinessHoursDay] = None
    sunday: Optional[BusinessHoursDay] = None
    timezone: Optional[str] = Field(
        None,
        description="IANA timezone name, e.g. 'America/New_York' or 'UTC'",
    )

    @field_validator("timezone")
    @classmethod
    def validate_tz(cls, v: Optional[str]) -> Optional[str]:
        return validate_timezone(v)

    model_config = {
        "json_schema_extra": {
            "example": {
                "monday": {"open": "09:00", "close": "17:00", "is_closed": False},
                "saturday": {"open": "10:00", "close": "14:00", "is_closed": False},
                "sunday": {"open": "00:00", "close": "23:59", "is_closed": True},
                "timezone": "America/New_York",
            }
        }
    }


# ---------------------------------------------------------------------------
# AI configuration sub-model
# ---------------------------------------------------------------------------


class AIConfiguration(BaseModel):
    """AI behavior configuration for the business receptionist.

    Controls tone, verbosity, and creativity of AI-generated responses.
    """

    temperature: Optional[float] = Field(
        0.7,
        ge=0.0,
        le=2.0,
        description="Creativity level: 0.0 = deterministic, 2.0 = very creative",
    )
    max_response_length: Optional[int] = Field(
        500,
        ge=50,
        le=2000,
        description="Maximum response length in tokens (50–2000)",
    )
    formality: Optional[str] = Field(
        "professional",
        description="Response formality: 'casual', 'professional', or 'formal'",
    )
    response_style: Optional[str] = Field(
        None,
        max_length=500,
        description="Additional style instructions for the AI (max 500 characters)",
    )

    @field_validator("formality")
    @classmethod
    def validate_formality(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        allowed = {"casual", "professional", "formal"}
        if v not in allowed:
            raise ValueError(
                f"Invalid formality '{v}'. Must be one of: {', '.join(sorted(allowed))}"
            )
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "temperature": 0.7,
                "max_response_length": 500,
                "formality": "professional",
                "response_style": "Be concise and friendly.",
            }
        }
    }


# ---------------------------------------------------------------------------
# Business profile response
# ---------------------------------------------------------------------------


class BusinessResponse(BaseModel):
    """Schema for business profile response.

    OAuth tokens are never exposed in the response.
    ``whatsapp_connected`` and ``calendar_connected`` are computed
    from the presence of the respective credentials.
    """

    id: UUID
    name: str
    whatsapp_phone_number: Optional[str] = None
    whatsapp_business_account_id: Optional[str] = None
    whatsapp_connected: bool = Field(
        False, description="True when WhatsApp credentials are fully configured"
    )
    calendar_provider: Optional[str] = None
    calendar_connected: bool = Field(
        False, description="True when calendar credentials are fully configured"
    )
    business_hours: Optional[dict] = None
    ai_configuration: Optional[dict] = None
    greeting_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def from_business(cls, business) -> "BusinessResponse":
        """Create a response schema from a Business ORM model instance.

        Args:
            business: Business SQLAlchemy model instance.

        Returns:
            BusinessResponse with connection status fields computed.
        """
        return cls(
            id=business.id,
            name=business.name,
            whatsapp_phone_number=business.whatsapp_phone_number,
            whatsapp_business_account_id=business.whatsapp_business_account_id,
            whatsapp_connected=bool(
                business.whatsapp_phone_number
                and business.whatsapp_business_account_id
                and business.whatsapp_access_token
            ),
            calendar_provider=business.calendar_provider,
            calendar_connected=bool(
                business.calendar_provider and business.calendar_access_token
            ),
            business_hours=business.business_hours,
            ai_configuration=business.ai_configuration,
            greeting_message=business.greeting_message,
            created_at=business.created_at,
            updated_at=business.updated_at,
        )


# ---------------------------------------------------------------------------
# Business update request
# ---------------------------------------------------------------------------


class BusinessUpdate(BaseModel):
    """Schema for business profile update request.

    All fields are optional — only provided fields are updated.
    ``business_hours`` and ``ai_configuration`` are validated as typed
    models to catch structural errors early.
    """

    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="Business display name",
    )
    greeting_message: Optional[str] = Field(
        None,
        max_length=1000,
        description="Custom greeting message shown to customers at conversation start",
    )
    business_hours: Optional[BusinessHours] = Field(
        None,
        description="Business operating hours — validated per-day structure",
    )
    ai_configuration: Optional[AIConfiguration] = Field(
        None,
        description="AI behavior configuration — validated typed sub-model",
    )

    @field_validator("name")
    @classmethod
    def name_not_whitespace(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError("Business name cannot be empty or whitespace")
        return v.strip() if v else v

    model_config = {
        "json_schema_extra": {
            "example": {
                "name": "Sunshine Dental Clinic",
                "greeting_message": "Welcome! How can we help you today?",
                "business_hours": {
                    "monday": {"open": "09:00", "close": "17:00", "is_closed": False},
                    "timezone": "America/Chicago",
                },
                "ai_configuration": {
                    "temperature": 0.6,
                    "formality": "professional",
                },
            }
        }
    }


# ---------------------------------------------------------------------------
# External service connection requests
# ---------------------------------------------------------------------------


class WhatsAppConnectionUpdate(BaseModel):
    """Schema for connecting WhatsApp Business Platform credentials.

    The access token is encrypted with AES-256 before storage.
    Phone number must be in E.164 format.
    """

    phone_number: str = Field(
        ...,
        description="WhatsApp phone number in E.164 format, e.g. '+1234567890'",
    )
    business_account_id: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="WhatsApp Business Account ID from Meta Business Manager",
    )
    access_token: str = Field(
        ...,
        min_length=1,
        description="WhatsApp Cloud API access token",
    )

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        result = validate_phone_number(v)
        if result is None:
            raise ValueError("Phone number is required")
        return result

    model_config = {
        "json_schema_extra": {
            "example": {
                "phone_number": "+1234567890",
                "business_account_id": "1234567890",
                "access_token": "EAAxxxxxxx",
            }
        }
    }


class CalendarConnectionUpdate(BaseModel):
    """Schema for connecting a calendar provider (direct token method).

    For production OAuth flows use the /me/calendar/authorize endpoint instead.
    Both tokens are encrypted with AES-256 before storage.
    """

    provider: str = Field(
        ...,
        description="Calendar provider identifier. Currently only 'google' is supported.",
    )
    access_token: str = Field(
        ...,
        min_length=1,
        description="OAuth access token",
    )
    refresh_token: str = Field(
        ...,
        min_length=1,
        description="OAuth refresh token for automatic renewal",
    )
    token_expiry: Optional[str] = Field(
        None,
        description="ISO 8601 timestamp for access token expiry, e.g. '2024-12-31T23:59:59Z'",
    )

    @field_validator("provider")
    @classmethod
    def validate_provider(cls, v: str) -> str:
        allowed = {"google"}
        if v not in allowed:
            raise ValueError(
                f"Unsupported calendar provider '{v}'. Allowed: {', '.join(sorted(allowed))}"
            )
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "provider": "google",
                "access_token": "ya29.xxxxxxx",
                "refresh_token": "1//xxxxxxx",
                "token_expiry": "2024-12-31T23:59:59Z",
            }
        }
    }
