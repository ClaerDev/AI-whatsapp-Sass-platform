"""Unit tests for authentication flows"""

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, AsyncMock, patch
import uuid

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    get_password_hash,
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    verify_refresh_token,
)
from app.schemas.auth import UserCreate, UserLogin
from app.models.user import User
from app.models.business import Business


class TestPasswordHashing:
    """Test password hashing and verification"""
    
    def test_password_hash_and_verify(self):
        """Test that password hashing and verification works correctly"""
        plain_password = "TestPassword123"
        hashed = get_password_hash(plain_password)
        
        # Hash should be different from plain password
        assert hashed != plain_password
        
        # Verification should succeed with correct password
        assert verify_password(plain_password, hashed) is True
        
        # Verification should fail with incorrect password
        assert verify_password("WrongPassword", hashed) is False
    
    def test_same_password_different_hashes(self):
        """Test that same password generates different hashes (bcrypt salt)"""
        password = "TestPassword123"
        hash1 = get_password_hash(password)
        hash2 = get_password_hash(password)
        
        # Hashes should be different due to random salt
        assert hash1 != hash2
        
        # Both should verify correctly
        assert verify_password(password, hash1) is True
        assert verify_password(password, hash2) is True


class TestJWTTokens:
    """Test JWT token creation and verification"""
    
    def test_create_and_decode_access_token(self):
        """Test creating and decoding access token with tenant_id"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        email = "test@example.com"
        role = "business_owner"
        
        token = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id,
            email=email,
            role=role,
        )
        
        # Token should be a string
        assert isinstance(token, str)
        
        # Decode token
        payload = decode_access_token(token)
        
        # Verify payload contents
        assert payload is not None
        assert payload["sub"] == user_id
        assert payload["tenant_id"] == tenant_id
        assert payload["email"] == email
        assert payload["role"] == role
        assert "exp" in payload
        assert "iat" in payload
    
    def test_create_and_verify_refresh_token(self):
        """Test creating and verifying refresh token"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        token = create_refresh_token(user_id=user_id, tenant_id=tenant_id)
        
        # Verify refresh token
        payload = verify_refresh_token(token)
        
        assert payload is not None
        assert payload["sub"] == user_id
        assert payload["tenant_id"] == tenant_id
        assert payload["type"] == "refresh"
        assert "exp" in payload
    
    def test_decode_invalid_token(self):
        """Test that invalid tokens return None"""
        invalid_token = "invalid.token.here"
        payload = decode_access_token(invalid_token)
        assert payload is None
    
    def test_verify_access_token_as_refresh_token(self):
        """Test that access tokens are rejected as refresh tokens"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        # Create access token (not refresh token)
        access_token = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id,
            email="test@example.com",
            role="business_owner",
        )
        
        # Should return None when verified as refresh token
        payload = verify_refresh_token(access_token)
        assert payload is None
    
    def test_token_expiration(self):
        """Test that token expiration is set correctly"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        # Create token with custom expiration
        expires_delta = timedelta(minutes=5)
        token = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id,
            email="test@example.com",
            role="business_owner",
            expires_delta=expires_delta,
        )
        
        payload = decode_access_token(token)
        assert payload is not None
        
        # Check expiration is approximately correct (within 10 seconds)
        exp_timestamp = payload["exp"]
        expected_exp = datetime.now(timezone.utc).replace(tzinfo=None) + expires_delta
        actual_exp = datetime.fromtimestamp(exp_timestamp, tz=timezone.utc).replace(tzinfo=None)
        
        time_diff = abs((actual_exp - expected_exp).total_seconds())
        assert time_diff < 10


class TestUserCreateSchema:
    """Test UserCreate Pydantic schema validation"""
    
    def test_valid_user_creation(self):
        """Test valid user creation data"""
        data = {
            "business_name": "Test Business",
            "email": "owner@test.com",
            "password": "SecurePass123",
            "full_name": "John Doe",
        }
        
        user = UserCreate(**data)
        assert user.business_name == "Test Business"
        assert user.email == "owner@test.com"
        assert user.full_name == "John Doe"
    
    def test_password_too_short(self):
        """Test that short passwords are rejected"""
        data = {
            "business_name": "Test Business",
            "email": "owner@test.com",
            "password": "Short1",  # Less than 8 characters
            "full_name": "John Doe",
        }
        
        with pytest.raises(ValueError, match="at least 8 characters"):
            UserCreate(**data)
    
    def test_password_no_uppercase(self):
        """Test that passwords without uppercase are rejected"""
        data = {
            "business_name": "Test Business",
            "email": "owner@test.com",
            "password": "lowercase123",  # No uppercase
            "full_name": "John Doe",
        }
        
        with pytest.raises(ValueError, match="uppercase letter"):
            UserCreate(**data)
    
    def test_password_no_lowercase(self):
        """Test that passwords without lowercase are rejected"""
        data = {
            "business_name": "Test Business",
            "email": "owner@test.com",
            "password": "UPPERCASE123",  # No lowercase
            "full_name": "John Doe",
        }
        
        with pytest.raises(ValueError, match="lowercase letter"):
            UserCreate(**data)
    
    def test_password_no_number(self):
        """Test that passwords without numbers are rejected"""
        data = {
            "business_name": "Test Business",
            "email": "owner@test.com",
            "password": "NoNumbers",  # No number
            "full_name": "John Doe",
        }
        
        with pytest.raises(ValueError, match="number"):
            UserCreate(**data)
    
    def test_invalid_email(self):
        """Test that invalid emails are rejected"""
        data = {
            "business_name": "Test Business",
            "email": "not-an-email",
            "password": "SecurePass123",
            "full_name": "John Doe",
        }
        
        with pytest.raises(ValueError):
            UserCreate(**data)
    
    def test_empty_business_name(self):
        """Test that empty business name is rejected"""
        data = {
            "business_name": "   ",  # Only whitespace
            "email": "owner@test.com",
            "password": "SecurePass123",
            "full_name": "John Doe",
        }
        
        with pytest.raises(ValueError, match="cannot be empty"):
            UserCreate(**data)
    
    def test_empty_full_name(self):
        """Test that empty full name is rejected"""
        data = {
            "business_name": "Test Business",
            "email": "owner@test.com",
            "password": "SecurePass123",
            "full_name": "   ",  # Only whitespace
        }
        
        with pytest.raises(ValueError, match="cannot be empty"):
            UserCreate(**data)


class TestUserLoginSchema:
    """Test UserLogin Pydantic schema"""
    
    def test_valid_login(self):
        """Test valid login credentials"""
        data = {
            "email": "user@test.com",
            "password": "password123",
        }
        
        login = UserLogin(**data)
        assert login.email == "user@test.com"
        assert login.password == "password123"
    
    def test_invalid_email_format(self):
        """Test that invalid email format is rejected"""
        data = {
            "email": "not-valid-email",
            "password": "password123",
        }
        
        with pytest.raises(ValueError):
            UserLogin(**data)


class TestTenantIdBinding:
    """Test tenant_id binding and extraction from JWT"""
    
    def test_tenant_id_in_access_token(self):
        """Test that tenant_id is properly embedded in access token"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        token = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id,
            email="test@example.com",
            role="business_owner",
        )
        
        payload = decode_access_token(token)
        
        # Verify tenant_id is in token
        assert "tenant_id" in payload
        assert payload["tenant_id"] == tenant_id
    
    def test_tenant_id_in_refresh_token(self):
        """Test that tenant_id is in refresh token"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        token = create_refresh_token(user_id=user_id, tenant_id=tenant_id)
        payload = verify_refresh_token(token)
        
        assert payload is not None
        assert payload["tenant_id"] == tenant_id
    
    def test_multiple_tenants_different_tokens(self):
        """Test that different tenants get different tokens"""
        user_id = str(uuid.uuid4())
        tenant_id_1 = str(uuid.uuid4())
        tenant_id_2 = str(uuid.uuid4())
        
        token1 = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id_1,
            email="test@example.com",
            role="business_owner",
        )
        
        token2 = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id_2,
            email="test@example.com",
            role="business_owner",
        )
        
        # Tokens should be different
        assert token1 != token2
        
        # Each token should contain correct tenant_id
        payload1 = decode_access_token(token1)
        payload2 = decode_access_token(token2)
        
        assert payload1["tenant_id"] == tenant_id_1
        assert payload2["tenant_id"] == tenant_id_2


class TestTokenRefresh:
    """Test token refresh functionality"""
    
    def test_refresh_token_contains_required_fields(self):
        """Test that refresh token contains minimum required fields"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        token = create_refresh_token(user_id=user_id, tenant_id=tenant_id)
        payload = verify_refresh_token(token)
        
        assert payload is not None
        assert "sub" in payload  # user_id
        assert "tenant_id" in payload
        assert "type" in payload
        assert payload["type"] == "refresh"
        assert "exp" in payload
    
    def test_refresh_token_longer_expiration(self):
        """Test that refresh tokens have longer expiration than access tokens"""
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        
        access_token = create_access_token(
            user_id=user_id,
            tenant_id=tenant_id,
            email="test@example.com",
            role="business_owner",
        )
        refresh_token = create_refresh_token(user_id=user_id, tenant_id=tenant_id)
        
        access_payload = decode_access_token(access_token)
        refresh_payload = verify_refresh_token(refresh_token)
        
        # Refresh token should expire later than access token
        assert refresh_payload["exp"] > access_payload["exp"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
