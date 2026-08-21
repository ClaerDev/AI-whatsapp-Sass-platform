"""Appointment Pydantic schemas.

Requirements: 18.6, 18.7
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.validators import validate_phone_number


class AppointmentCreate(BaseModel):
    """
    Schema for creating a new appointment.
    
    Requirements: 18.6
    """
    customer_name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Customer name"
    )
    customer_phone: str = Field(
        ...,
        min_length=7,
        max_length=20,
        description="Customer phone number"
    )
    customer_email: Optional[EmailStr] = Field(
        None,
        description="Customer email address"
    )
    service_type: Optional[str] = Field(
        None,
        max_length=255,
        description="Type of service being booked"
    )
    start_time: datetime = Field(
        ...,
        description="Appointment start date and time (ISO 8601 format)"
    )
    end_time: datetime = Field(
        ...,
        description="Appointment end date and time (ISO 8601 format)"
    )
    status: Optional[str] = Field(
        default="pending",
        description="Appointment status (pending, confirmed, completed, canceled, rescheduled)"
    )
    conversation_id: Optional[uuid.UUID] = Field(
        None,
        description="Reference to source conversation"
    )
    lead_id: Optional[uuid.UUID] = Field(
        None,
        description="Reference to associated lead"
    )
    calendar_event_id: Optional[str] = Field(
        None,
        max_length=255,
        description="External calendar event ID"
    )
    notes: Optional[str] = Field(
        None,
        description="Additional notes about the appointment"
    )
    
    @field_validator("customer_name")
    @classmethod
    def validate_name_not_empty(cls, v: str) -> str:
        """Validate customer_name is not empty or only whitespace."""
        if not v or not v.strip():
            raise ValueError("Field cannot be empty")
        return v.strip()

    @field_validator("customer_phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        """Validate phone number in E.164 format."""
        result = validate_phone_number(v)
        if result is None:
            raise ValueError("Customer phone is required")
        return result

    @field_validator("start_time")
    @classmethod
    def validate_future_start(cls, v: datetime) -> datetime:
        """Validate that the appointment start time is in the future (UTC)."""
        now = datetime.now(timezone.utc)
        v_aware = v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v
        if v_aware < now:
            raise ValueError("Appointment start_time must be in the future")
        return v

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: Optional[str]) -> Optional[str]:
        """Validate appointment status is valid."""
        if v is None:
            return "pending"

        valid_statuses = {"pending", "confirmed", "completed", "canceled", "rescheduled"}
        if v not in valid_statuses:
            raise ValueError(
                f"Invalid status '{v}'. "
                f"Must be one of: {', '.join(sorted(valid_statuses))}"
            )
        return v

    @field_validator("end_time")
    @classmethod
    def validate_time_range(cls, v: datetime, info) -> datetime:
        """Validate end_time is strictly after start_time."""
        if "start_time" in info.data:
            start_time = info.data["start_time"]
            if v <= start_time:
                raise ValueError("end_time must be after start_time")
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "customer_name": "John Doe",
                "customer_phone": "+1234567890",
                "customer_email": "john@example.com",
                "service_type": "Dental Consultation",
                "start_time": "2024-06-15T14:00:00Z",
                "end_time": "2024-06-15T15:00:00Z",
                "status": "pending",
                "notes": "First-time patient"
            }
        }
    }


class AppointmentUpdate(BaseModel):
    """
    Schema for updating an appointment.
    
    All fields are optional - only provided fields will be updated.
    
    Requirements: 18.7
    """
    customer_name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="Customer name"
    )
    customer_phone: Optional[str] = Field(
        None,
        min_length=7,
        max_length=20,
        description="Customer phone number"
    )
    customer_email: Optional[EmailStr] = Field(
        None,
        description="Customer email address"
    )
    service_type: Optional[str] = Field(
        None,
        max_length=255,
        description="Type of service being booked"
    )
    start_time: Optional[datetime] = Field(
        None,
        description="Appointment start date and time (ISO 8601 format)"
    )
    end_time: Optional[datetime] = Field(
        None,
        description="Appointment end date and time (ISO 8601 format)"
    )
    status: Optional[str] = Field(
        None,
        description="Appointment status (pending, confirmed, completed, canceled, rescheduled)"
    )
    calendar_event_id: Optional[str] = Field(
        None,
        max_length=255,
        description="External calendar event ID"
    )
    notes: Optional[str] = Field(
        None,
        description="Additional notes about the appointment"
    )
    
    @field_validator("customer_phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        """Validate phone number in E.164 format if provided."""
        return validate_phone_number(v)

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: Optional[str]) -> Optional[str]:
        """Validate appointment status is valid"""
        if v is None:
            return None
        
        valid_statuses = {"pending", "confirmed", "completed", "canceled", "rescheduled"}
        if v not in valid_statuses:
            raise ValueError(
                f"Invalid status '{v}'. "
                f"Must be one of: {', '.join(valid_statuses)}"
            )
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "status": "confirmed",
                "notes": "Confirmed with patient via phone"
            }
        }
    }


class AppointmentResponse(BaseModel):
    """
    Schema for appointment data in responses.
    
    Returns complete appointment information.
    
    Requirements: 18.6, 18.7
    """
    id: uuid.UUID = Field(..., description="Appointment UUID")
    tenant_id: uuid.UUID = Field(..., description="Business (tenant) UUID")
    conversation_id: Optional[uuid.UUID] = Field(
        None,
        description="Source conversation UUID"
    )
    lead_id: Optional[uuid.UUID] = Field(
        None,
        description="Associated lead UUID"
    )
    customer_name: str = Field(..., description="Customer name")
    customer_phone: str = Field(..., description="Customer phone number")
    customer_email: Optional[str] = Field(None, description="Customer email address")
    service_type: Optional[str] = Field(
        None,
        description="Type of service"
    )
    start_time: datetime = Field(..., description="Appointment start time")
    end_time: datetime = Field(..., description="Appointment end time")
    status: str = Field(..., description="Appointment status")
    calendar_event_id: Optional[str] = Field(
        None,
        description="External calendar event ID"
    )
    notes: Optional[str] = Field(None, description="Additional notes")
    created_at: datetime = Field(..., description="Appointment creation timestamp")
    updated_at: datetime = Field(..., description="Last update timestamp")
    
    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "tenant_id": "123e4567-e89b-12d3-a456-426614174001",
                "conversation_id": "123e4567-e89b-12d3-a456-426614174002",
                "lead_id": "123e4567-e89b-12d3-a456-426614174003",
                "customer_name": "John Doe",
                "customer_phone": "+1234567890",
                "customer_email": "john@example.com",
                "service_type": "Dental Consultation",
                "start_time": "2024-06-15T14:00:00Z",
                "end_time": "2024-06-15T15:00:00Z",
                "status": "confirmed",
                "calendar_event_id": "google_cal_event_123",
                "notes": "First-time patient",
                "created_at": "2024-06-01T10:00:00Z",
                "updated_at": "2024-06-10T15:30:00Z"
            }
        }
    }


class AppointmentListResponse(BaseModel):
    """
    Schema for paginated appointment list response.
    
    Requirements: 18.6
    """
    appointments: list[AppointmentResponse] = Field(..., description="List of appointments")
    total: int = Field(..., description="Total count of appointments matching filters")
    limit: int = Field(..., description="Page size limit")
    offset: int = Field(..., description="Pagination offset")
    
    model_config = {
        "json_schema_extra": {
            "example": {
                "appointments": [],
                "total": 25,
                "limit": 50,
                "offset": 0
            }
        }
    }
