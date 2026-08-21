"""Lead Pydantic schemas.

Requirements: 13.6, 13.7
"""

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.validators import validate_phone_number, validate_safe_string
from app.utils.sanitization import check_injection_patterns


class LeadCreate(BaseModel):
    """
    Schema for creating a new lead.
    
    Requirements: 13.6, 16.3
    """
    customer_phone: str = Field(
        ...,
        min_length=7,
        max_length=20,
        description="Customer phone number"
    )
    customer_name: Optional[str] = Field(
        None,
        max_length=255,
        description="Customer name"
    )
    customer_email: Optional[EmailStr] = Field(
        None,
        description="Customer email address"
    )
    service_interest: Optional[str] = Field(
        None,
        max_length=1000,
        description="Services the customer is interested in"
    )
    qualification_status: Optional[str] = Field(
        default="new",
        description="Lead qualification status (new, qualified, contacted, converted, lost)"
    )
    conversation_id: Optional[uuid.UUID] = Field(
        None,
        description="Reference to source conversation"
    )
    notes: Optional[str] = Field(
        None,
        max_length=5000,
        description="Additional notes about the lead"
    )
    
    @field_validator("customer_phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        """Validate phone number in E.164 format."""
        result = validate_phone_number(v)
        if result is None:
            raise ValueError("Customer phone is required")
        return result

    @field_validator("customer_name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        """Strip whitespace, reject null bytes, and block injection patterns."""
        cleaned = validate_safe_string(v, field_name="customer_name", max_length=255)
        return check_injection_patterns(cleaned, field_name="customer_name")

    @field_validator("service_interest")
    @classmethod
    def validate_service_interest(cls, v: Optional[str]) -> Optional[str]:
        """Strip whitespace, reject null bytes, and block injection patterns."""
        cleaned = validate_safe_string(v, field_name="service_interest", max_length=1000)
        return check_injection_patterns(cleaned, field_name="service_interest")

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, v: Optional[str]) -> Optional[str]:
        """Strip whitespace, reject null bytes, and block injection patterns."""
        cleaned = validate_safe_string(v, field_name="notes", max_length=5000)
        return check_injection_patterns(cleaned, field_name="notes")

    @field_validator("qualification_status")
    @classmethod
    def validate_status(cls, v: Optional[str]) -> Optional[str]:
        """Validate qualification status is valid"""
        if v is None:
            return "new"
        
        valid_statuses = {"new", "qualified", "contacted", "converted", "lost"}
        if v not in valid_statuses:
            raise ValueError(
                f"Invalid qualification_status '{v}'. "
                f"Must be one of: {', '.join(valid_statuses)}"
            )
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "customer_phone": "+1234567890",
                "customer_name": "Jane Doe",
                "customer_email": "jane@example.com",
                "service_interest": "Dental consultation and cleaning",
                "qualification_status": "new",
                "notes": "Interested in next week"
            }
        }
    }


class LeadUpdate(BaseModel):
    """
    Schema for updating a lead.
    
    All fields are optional - only provided fields will be updated.
    
    Requirements: 13.7, 16.3
    """
    customer_name: Optional[str] = Field(
        None,
        max_length=255,
        description="Customer name"
    )
    customer_email: Optional[EmailStr] = Field(
        None,
        description="Customer email address"
    )
    service_interest: Optional[str] = Field(
        None,
        max_length=1000,
        description="Services the customer is interested in"
    )
    qualification_status: Optional[str] = Field(
        None,
        description="Lead qualification status (new, qualified, contacted, converted, lost)"
    )
    notes: Optional[str] = Field(
        None,
        max_length=5000,
        description="Additional notes about the lead"
    )

    @field_validator("customer_name")
    @classmethod
    def validate_name(cls, v: Optional[str]) -> Optional[str]:
        cleaned = validate_safe_string(v, field_name="customer_name", max_length=255)
        return check_injection_patterns(cleaned, field_name="customer_name")

    @field_validator("service_interest")
    @classmethod
    def validate_service_interest(cls, v: Optional[str]) -> Optional[str]:
        cleaned = validate_safe_string(v, field_name="service_interest", max_length=1000)
        return check_injection_patterns(cleaned, field_name="service_interest")

    @field_validator("notes")
    @classmethod
    def validate_notes(cls, v: Optional[str]) -> Optional[str]:
        cleaned = validate_safe_string(v, field_name="notes", max_length=5000)
        return check_injection_patterns(cleaned, field_name="notes")

    @field_validator("qualification_status")
    @classmethod
    def validate_status(cls, v: Optional[str]) -> Optional[str]:
        """Validate qualification status is valid"""
        if v is None:
            return None
        
        valid_statuses = {"new", "qualified", "contacted", "converted", "lost"}
        if v not in valid_statuses:
            raise ValueError(
                f"Invalid qualification_status '{v}'. "
                f"Must be one of: {', '.join(valid_statuses)}"
            )
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "qualification_status": "qualified",
                "notes": "Called back, very interested. Scheduled appointment."
            }
        }
    }


class LeadResponse(BaseModel):
    """
    Schema for lead data in responses.
    
    Returns complete lead information.
    
    Requirements: 13.6, 13.7
    """
    id: uuid.UUID = Field(..., description="Lead UUID")
    tenant_id: uuid.UUID = Field(..., description="Business (tenant) UUID")
    conversation_id: Optional[uuid.UUID] = Field(
        None,
        description="Source conversation UUID"
    )
    customer_name: Optional[str] = Field(None, description="Customer name")
    customer_phone: str = Field(..., description="Customer phone number")
    customer_email: Optional[str] = Field(None, description="Customer email address")
    service_interest: Optional[str] = Field(
        None,
        description="Services interested in"
    )
    qualification_status: str = Field(
        ...,
        description="Lead qualification status"
    )
    notes: Optional[str] = Field(None, description="Additional notes")
    created_at: datetime = Field(..., description="Lead creation timestamp")
    updated_at: datetime = Field(..., description="Last update timestamp")
    
    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "tenant_id": "123e4567-e89b-12d3-a456-426614174001",
                "conversation_id": "123e4567-e89b-12d3-a456-426614174002",
                "customer_name": "Jane Doe",
                "customer_phone": "+1234567890",
                "customer_email": "jane@example.com",
                "service_interest": "Dental consultation and cleaning",
                "qualification_status": "qualified",
                "notes": "Very interested customer",
                "created_at": "2024-01-01T10:00:00Z",
                "updated_at": "2024-01-01T11:00:00Z"
            }
        }
    }


class LeadListResponse(BaseModel):
    """
    Schema for paginated lead list response.
    
    Requirements: 13.6
    """
    leads: list[LeadResponse] = Field(..., description="List of leads")
    total: int = Field(..., description="Total count of leads matching filters")
    limit: int = Field(..., description="Page size limit")
    offset: int = Field(..., description="Pagination offset")
    
    model_config = {
        "json_schema_extra": {
            "example": {
                "leads": [],
                "total": 42,
                "limit": 50,
                "offset": 0
            }
        }
    }
