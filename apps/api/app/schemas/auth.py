"""Authentication Pydantic schemas"""

import re
import uuid
from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.utils.sanitization import sanitize_and_validate


class UserCreate(BaseModel):
    """
    Schema for user registration.
    
    Creates both a business and a user account.
    """
    # Business information
    business_name: str = Field(
        ..., 
        min_length=2, 
        max_length=255,
        description="Business name"
    )
    
    # User information
    email: EmailStr = Field(..., description="User email address")
    password: str = Field(
        ..., 
        min_length=8, 
        max_length=128,
        description="Password (min 8 characters, must include uppercase, lowercase, number)"
    )
    full_name: str = Field(
        ..., 
        min_length=2, 
        max_length=255,
        description="User's full name"
    )
    
    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        """
        Validate password meets security requirements.
        
        Requirements:
        - At least 8 characters
        - Contains uppercase letter
        - Contains lowercase letter
        - Contains number
        """
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        
        if not re.search(r"[A-Z]", v):
            raise ValueError("Password must contain at least one uppercase letter")
        
        if not re.search(r"[a-z]", v):
            raise ValueError("Password must contain at least one lowercase letter")
        
        if not re.search(r"\d", v):
            raise ValueError("Password must contain at least one number")
        
        return v
    
    @field_validator("business_name")
    @classmethod
    def validate_business_name(cls, v: str) -> str:
        """Validate business name: not empty, no null bytes, no injection patterns."""
        if not v or not v.strip():
            raise ValueError("Business name cannot be empty")
        cleaned = sanitize_and_validate(v, field_name="business_name", max_length=255)
        return cleaned or v

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        """Validate full name: not empty, no null bytes, no injection patterns."""
        if not v or not v.strip():
            raise ValueError("Full name cannot be empty")
        cleaned = sanitize_and_validate(v, field_name="full_name", max_length=255)
        return cleaned or v


class UserLogin(BaseModel):
    """
    Schema for user login.
    
    Uses email and password for authentication.
    """
    email: EmailStr = Field(..., description="User email address")
    password: str = Field(..., description="User password")


class Token(BaseModel):
    """
    Schema for JWT token response.
    
    Returned after successful login or registration.
    """
    access_token: str = Field(..., description="JWT access token")
    refresh_token: str = Field(..., description="JWT refresh token for token renewal")
    token_type: str = Field(default="bearer", description="Token type (always 'bearer')")
    expires_in: int = Field(..., description="Access token expiration time in seconds")


class TokenRefresh(BaseModel):
    """
    Schema for token refresh request.
    
    Used to obtain a new access token using a refresh token.
    """
    refresh_token: str = Field(..., description="Valid refresh token")


class UserResponse(BaseModel):
    """
    Schema for user data in responses.
    
    Returns non-sensitive user information.
    """
    id: uuid.UUID = Field(..., description="User UUID")
    email: str = Field(..., description="User email address")
    full_name: Optional[str] = Field(None, description="User's full name")
    role: str = Field(..., description="User role (e.g., business_owner)")
    is_active: bool = Field(..., description="Whether user account is active")
    tenant_id: uuid.UUID = Field(..., description="Associated business (tenant) UUID")
    created_at: str = Field(..., description="Account creation timestamp")
    
    model_config = {
        "from_attributes": True,
        "json_schema_extra": {
            "example": {
                "id": "123e4567-e89b-12d3-a456-426614174000",
                "email": "owner@business.com",
                "full_name": "John Doe",
                "role": "business_owner",
                "is_active": True,
                "tenant_id": "123e4567-e89b-12d3-a456-426614174001",
                "created_at": "2024-01-01T00:00:00Z"
            }
        }
    }


class LoginResponse(BaseModel):
    """
    Schema for successful login response.
    
    Includes both token and user information.
    """
    access_token: str = Field(..., description="JWT access token")
    refresh_token: str = Field(..., description="JWT refresh token")
    token_type: str = Field(default="bearer", description="Token type")
    expires_in: int = Field(..., description="Token expiration in seconds")
    user: UserResponse = Field(..., description="User information")


class RegisterResponse(BaseModel):
    """
    Schema for successful registration response.
    
    Includes token, user, and business information.
    """
    access_token: str = Field(..., description="JWT access token")
    refresh_token: str = Field(..., description="JWT refresh token")
    token_type: str = Field(default="bearer", description="Token type")
    expires_in: int = Field(..., description="Token expiration in seconds")
    user: UserResponse = Field(..., description="User information")
    business_id: uuid.UUID = Field(..., description="Created business UUID")
    business_name: str = Field(..., description="Business name")
