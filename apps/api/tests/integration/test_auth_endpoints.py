"""Integration tests for authentication API endpoints"""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models.user import User
from app.models.business import Business
from app.core.security import decode_access_token, verify_refresh_token


@pytest.mark.asyncio
class TestRegistrationEndpoint:
    """Test /api/v1/auth/register endpoint"""
    
    async def test_successful_registration(self, client: AsyncClient, db: AsyncSession):
        """Test successful business and user registration"""
        registration_data = {
            "business_name": "Test Company",
            "email": "owner@testcompany.com",
            "password": "SecurePassword123",
            "full_name": "John Doe",
        }
        
        response = await client.post("/api/v1/auth/register", json=registration_data)
        
        assert response.status_code == 201
        data = response.json()
        
        # Verify response structure
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"
        assert "user" in data
        assert "business_id" in data
        assert data["business_name"] == "Test Company"
        
        # Verify user data
        user_data = data["user"]
        assert user_data["email"] == "owner@testcompany.com"
        assert user_data["full_name"] == "John Doe"
        assert user_data["role"] == "business_owner"
        assert user_data["is_active"] is True
        
        # Verify token contains tenant_id
        access_payload = decode_access_token(data["access_token"])
        assert access_payload is not None
        assert "tenant_id" in access_payload
        assert access_payload["tenant_id"] == str(user_data["tenant_id"])
        assert access_payload["email"] == "owner@testcompany.com"
        
        # Verify business was created in database
        result = await db.execute(
            select(Business).where(Business.id == data["business_id"])
        )
        business = result.scalar_one_or_none()
        assert business is not None
        assert business.name == "Test Company"
        
        # Verify user was created in database
        result = await db.execute(
            select(User).where(User.email == "owner@testcompany.com")
        )
        user = result.scalar_one_or_none()
        assert user is not None
        assert user.tenant_id == business.id
    
    async def test_duplicate_email_registration(self, client: AsyncClient, db: AsyncSession):
        """Test that duplicate email registration is rejected"""
        registration_data = {
            "business_name": "First Company",
            "email": "duplicate@test.com",
            "password": "SecurePassword123",
            "full_name": "First User",
        }
        
        # First registration should succeed
        response1 = await client.post("/api/v1/auth/register", json=registration_data)
        assert response1.status_code == 201
        
        # Second registration with same email should fail
        registration_data["business_name"] = "Second Company"
        registration_data["full_name"] = "Second User"
        
        response2 = await client.post("/api/v1/auth/register", json=registration_data)
        assert response2.status_code == 400
        assert "already registered" in response2.json()["detail"].lower()
    
    async def test_registration_with_weak_password(self, client: AsyncClient):
        """Test that weak passwords are rejected"""
        registration_data = {
            "business_name": "Test Company",
            "email": "owner@test.com",
            "password": "weak",  # Too short, no uppercase, no number
            "full_name": "John Doe",
        }
        
        response = await client.post("/api/v1/auth/register", json=registration_data)
        assert response.status_code == 422  # Validation error
    
    async def test_registration_with_invalid_email(self, client: AsyncClient):
        """Test that invalid email is rejected"""
        registration_data = {
            "business_name": "Test Company",
            "email": "not-an-email",
            "password": "SecurePassword123",
            "full_name": "John Doe",
        }
        
        response = await client.post("/api/v1/auth/register", json=registration_data)
        assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
class TestLoginEndpoint:
    """Test /api/v1/auth/login endpoint"""
    
    async def test_successful_login(self, client: AsyncClient, test_user_and_business):
        """Test successful login with valid credentials"""
        user, business, plain_password = test_user_and_business
        
        login_data = {
            "email": user.email,
            "password": plain_password,
        }
        
        response = await client.post("/api/v1/auth/login", json=login_data)
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify response structure
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"
        assert "user" in data
        
        # Verify user data
        user_data = data["user"]
        assert user_data["email"] == user.email
        assert user_data["tenant_id"] == str(user.tenant_id)
        
        # Verify token payload
        access_payload = decode_access_token(data["access_token"])
        assert access_payload is not None
        assert access_payload["tenant_id"] == str(user.tenant_id)
        assert access_payload["email"] == user.email
    
    async def test_login_with_incorrect_password(self, client: AsyncClient, test_user_and_business):
        """Test that login fails with incorrect password"""
        user, business, _ = test_user_and_business
        
        login_data = {
            "email": user.email,
            "password": "WrongPassword123",
        }
        
        response = await client.post("/api/v1/auth/login", json=login_data)
        
        assert response.status_code == 401
        assert "incorrect" in response.json()["detail"].lower()
    
    async def test_login_with_nonexistent_email(self, client: AsyncClient):
        """Test that login fails with non-existent email"""
        login_data = {
            "email": "nonexistent@test.com",
            "password": "SomePassword123",
        }
        
        response = await client.post("/api/v1/auth/login", json=login_data)
        
        assert response.status_code == 401
        assert "incorrect" in response.json()["detail"].lower()
    
    async def test_login_inactive_user(self, client: AsyncClient, db: AsyncSession, test_user_and_business):
        """Test that login fails for inactive users"""
        user, business, plain_password = test_user_and_business
        
        # Deactivate user
        user.is_active = False
        await db.commit()
        
        login_data = {
            "email": user.email,
            "password": plain_password,
        }
        
        response = await client.post("/api/v1/auth/login", json=login_data)
        
        assert response.status_code == 403
        assert "inactive" in response.json()["detail"].lower()


@pytest.mark.asyncio
class TestTokenRefreshEndpoint:
    """Test /api/v1/auth/refresh endpoint"""
    
    async def test_successful_token_refresh(self, client: AsyncClient, test_user_and_business):
        """Test successful token refresh"""
        user, business, plain_password = test_user_and_business
        
        # Login to get refresh token
        login_data = {"email": user.email, "password": plain_password}
        login_response = await client.post("/api/v1/auth/login", json=login_data)
        refresh_token = login_response.json()["refresh_token"]
        
        # Use refresh token to get new access token
        refresh_data = {"refresh_token": refresh_token}
        response = await client.post("/api/v1/auth/refresh", json=refresh_data)
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify new tokens are provided
        assert "access_token" in data
        assert "refresh_token" in data
        
        # Verify new tokens are different from old ones
        assert data["access_token"] != login_response.json()["access_token"]
        assert data["refresh_token"] != refresh_token
        
        # Verify new token payload is correct
        access_payload = decode_access_token(data["access_token"])
        assert access_payload["tenant_id"] == str(user.tenant_id)
        assert access_payload["email"] == user.email
    
    async def test_refresh_with_invalid_token(self, client: AsyncClient):
        """Test that refresh fails with invalid token"""
        refresh_data = {"refresh_token": "invalid.token.here"}
        response = await client.post("/api/v1/auth/refresh", json=refresh_data)
        
        assert response.status_code == 401
    
    async def test_refresh_with_access_token(self, client: AsyncClient, test_user_and_business):
        """Test that refresh fails when using access token instead of refresh token"""
        user, business, plain_password = test_user_and_business
        
        # Login to get tokens
        login_data = {"email": user.email, "password": plain_password}
        login_response = await client.post("/api/v1/auth/login", json=login_data)
        access_token = login_response.json()["access_token"]
        
        # Try to use access token for refresh (should fail)
        refresh_data = {"refresh_token": access_token}
        response = await client.post("/api/v1/auth/refresh", json=refresh_data)
        
        assert response.status_code == 401


@pytest.mark.asyncio
class TestTenantIdExtraction:
    """Test tenant_id extraction and isolation"""
    
    async def test_tenant_id_in_jwt_after_registration(self, client: AsyncClient):
        """Test that tenant_id is correctly embedded in JWT after registration"""
        registration_data = {
            "business_name": "Tenant Test Co",
            "email": "tenant@test.com",
            "password": "SecurePassword123",
            "full_name": "Tenant User",
        }
        
        response = await client.post("/api/v1/auth/register", json=registration_data)
        data = response.json()
        
        # Extract and verify tenant_id from token
        access_payload = decode_access_token(data["access_token"])
        refresh_payload = verify_refresh_token(data["refresh_token"])
        
        # Both tokens should contain the same tenant_id
        assert access_payload["tenant_id"] == refresh_payload["tenant_id"]
        
        # Tenant_id should match the business_id
        assert access_payload["tenant_id"] == str(data["business_id"])
        
        # User's tenant_id should match business_id
        assert data["user"]["tenant_id"] == data["business_id"]
    
    async def test_tenant_id_persists_through_login(self, client: AsyncClient, test_user_and_business):
        """Test that tenant_id is correctly maintained through login"""
        user, business, plain_password = test_user_and_business
        
        login_data = {"email": user.email, "password": plain_password}
        response = await client.post("/api/v1/auth/login", json=login_data)
        data = response.json()
        
        # Verify tenant_id matches business
        access_payload = decode_access_token(data["access_token"])
        assert access_payload["tenant_id"] == str(business.id)
        assert access_payload["tenant_id"] == str(user.tenant_id)
    
    async def test_different_businesses_different_tenants(
        self, client: AsyncClient, db: AsyncSession
    ):
        """Test that different businesses have different tenant_ids"""
        # Register first business
        reg_data_1 = {
            "business_name": "Business One",
            "email": "owner1@test.com",
            "password": "SecurePassword123",
            "full_name": "Owner One",
        }
        response1 = await client.post("/api/v1/auth/register", json=reg_data_1)
        tenant_id_1 = response1.json()["business_id"]
        
        # Register second business
        reg_data_2 = {
            "business_name": "Business Two",
            "email": "owner2@test.com",
            "password": "SecurePassword123",
            "full_name": "Owner Two",
        }
        response2 = await client.post("/api/v1/auth/register", json=reg_data_2)
        tenant_id_2 = response2.json()["business_id"]
        
        # Tenant IDs should be different
        assert tenant_id_1 != tenant_id_2
        
        # Each token should contain the correct tenant_id
        token1_payload = decode_access_token(response1.json()["access_token"])
        token2_payload = decode_access_token(response2.json()["access_token"])
        
        assert token1_payload["tenant_id"] == str(tenant_id_1)
        assert token2_payload["tenant_id"] == str(tenant_id_2)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
