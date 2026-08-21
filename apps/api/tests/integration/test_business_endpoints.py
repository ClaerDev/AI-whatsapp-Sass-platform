"""Integration tests for business configuration API endpoints

Tests the GET /api/v1/businesses/me and PUT /api/v1/businesses/me endpoints
to ensure proper authentication, tenant isolation, and business configuration management.

Requirements tested: 17.3, 17.6
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token


@pytest.mark.asyncio
class TestGetMyBusinessEndpoint:
    """Test GET /api/v1/businesses/me endpoint"""
    
    async def test_get_business_profile_success(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test successful retrieval of business profile"""
        user, business, _ = test_user_and_business
        
        response = await authenticated_client.get("/api/v1/businesses/me")
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify business data structure
        assert data["id"] == str(business.id)
        assert data["name"] == business.name
        assert "created_at" in data
        assert "updated_at" in data
        
        # Verify connection status fields
        assert "whatsapp_connected" in data
        assert "calendar_connected" in data
        assert isinstance(data["whatsapp_connected"], bool)
        assert isinstance(data["calendar_connected"], bool)
    
    async def test_get_business_profile_excludes_sensitive_tokens(self, authenticated_client: AsyncClient, test_user_and_business, db: AsyncSession):
        """Test that OAuth tokens are not exposed in response"""
        user, business, _ = test_user_and_business
        
        # Update business with encrypted tokens
        business.whatsapp_access_token = "encrypted_whatsapp_token"
        business.calendar_access_token = "encrypted_calendar_token"
        business.calendar_refresh_token = "encrypted_refresh_token"
        await db.commit()
        
        response = await authenticated_client.get("/api/v1/businesses/me")
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify tokens are NOT in response
        assert "whatsapp_access_token" not in data
        assert "calendar_access_token" not in data
        assert "calendar_refresh_token" not in data
        
        # Connection status should be true since tokens exist
        assert data["whatsapp_connected"] is True
        assert data["calendar_connected"] is True
    
    async def test_get_business_profile_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        response = await client.get("/api/v1/businesses/me")
        
        assert response.status_code == 401
    
    async def test_get_business_profile_with_invalid_token(self, client: AsyncClient):
        """Test that invalid JWT tokens are rejected"""
        headers = {"Authorization": "Bearer invalid.jwt.token"}
        response = await client.get("/api/v1/businesses/me", headers=headers)
        
        assert response.status_code == 401
    
    async def test_tenant_isolation_get_business(self, client: AsyncClient, db: AsyncSession):
        """Test that users can only access their own business profile"""
        # Create two businesses
        reg_data_1 = {
            "business_name": "Business One",
            "email": "owner1@isolation-test.com",
            "password": "SecurePassword123",
            "full_name": "Owner One",
        }
        response1 = await client.post("/api/v1/auth/register", json=reg_data_1)
        token1 = response1.json()["access_token"]
        business_id_1 = response1.json()["business_id"]
        
        reg_data_2 = {
            "business_name": "Business Two",
            "email": "owner2@isolation-test.com",
            "password": "SecurePassword123",
            "full_name": "Owner Two",
        }
        response2 = await client.post("/api/v1/auth/register", json=reg_data_2)
        token2 = response2.json()["access_token"]
        business_id_2 = response2.json()["business_id"]
        
        # User 1 should only see Business 1
        headers1 = {"Authorization": f"Bearer {token1}"}
        response = await client.get("/api/v1/businesses/me", headers=headers1)
        assert response.status_code == 200
        assert response.json()["id"] == str(business_id_1)
        assert response.json()["name"] == "Business One"
        
        # User 2 should only see Business 2
        headers2 = {"Authorization": f"Bearer {token2}"}
        response = await client.get("/api/v1/businesses/me", headers=headers2)
        assert response.status_code == 200
        assert response.json()["id"] == str(business_id_2)
        assert response.json()["name"] == "Business Two"


@pytest.mark.asyncio
class TestUpdateMyBusinessEndpoint:
    """Test PUT /api/v1/businesses/me endpoint"""
    
    async def test_update_business_name(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test updating business name"""
        user, business, _ = test_user_and_business
        
        update_data = {"name": "Updated Business Name"}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Updated Business Name"
        assert data["id"] == str(business.id)
    
    async def test_update_greeting_message(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test updating greeting message"""
        user, business, _ = test_user_and_business
        
        new_greeting = "Hello! Welcome to our business. How can we help you today?"
        update_data = {"greeting_message": new_greeting}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 200
        data = response.json()
        assert data["greeting_message"] == new_greeting
    
    async def test_update_business_hours(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test updating business hours configuration"""
        user, business, _ = test_user_and_business
        
        business_hours = {
            "monday": {"open": "09:00", "close": "17:00"},
            "tuesday": {"open": "09:00", "close": "17:00"},
            "wednesday": {"open": "09:00", "close": "17:00"},
            "thursday": {"open": "09:00", "close": "17:00"},
            "friday": {"open": "09:00", "close": "15:00"},
            "saturday": {"open": "10:00", "close": "14:00"},
            "timezone": "America/New_York"
        }
        update_data = {"business_hours": business_hours}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 200
        data = response.json()
        assert data["business_hours"] == business_hours
    
    async def test_update_ai_configuration(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test updating AI behavior configuration"""
        user, business, _ = test_user_and_business
        
        ai_config = {
            "temperature": 0.8,
            "max_response_length": 300,
            "formality": "casual",
            "response_style": "Be friendly and conversational"
        }
        update_data = {"ai_configuration": ai_config}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 200
        data = response.json()
        assert data["ai_configuration"] == ai_config
    
    async def test_update_multiple_fields(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test updating multiple fields at once"""
        user, business, _ = test_user_and_business
        
        update_data = {
            "name": "Multi-Update Business",
            "greeting_message": "Welcome!",
            "business_hours": {
                "monday": {"open": "08:00", "close": "18:00"},
                "timezone": "America/Los_Angeles"
            },
            "ai_configuration": {
                "temperature": 0.7,
                "formality": "professional"
            }
        }
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Multi-Update Business"
        assert data["greeting_message"] == "Welcome!"
        assert data["business_hours"]["monday"]["open"] == "08:00"
        assert data["ai_configuration"]["temperature"] == 0.7
    
    async def test_partial_update_only_changes_specified_fields(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test that only specified fields are updated"""
        user, business, _ = test_user_and_business
        
        # Get original state
        response = await authenticated_client.get("/api/v1/businesses/me")
        original_data = response.json()
        original_name = original_data["name"]
        
        # Update only greeting message
        update_data = {"greeting_message": "Only greeting updated"}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 200
        data = response.json()
        assert data["greeting_message"] == "Only greeting updated"
        assert data["name"] == original_name  # Should remain unchanged
    
    async def test_update_business_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        update_data = {"name": "Unauthorized Update"}
        response = await client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 401
    
    async def test_update_business_hours_validation_invalid_day(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test that invalid business hours are rejected"""
        user, business, _ = test_user_and_business
        
        # Invalid day name
        business_hours = {
            "invalidday": {"open": "09:00", "close": "17:00"}
        }
        update_data = {"business_hours": business_hours}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 422
    
    async def test_update_business_hours_validation_missing_times(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test that business hours without open/close times are rejected"""
        user, business, _ = test_user_and_business
        
        # Missing close time
        business_hours = {
            "monday": {"open": "09:00"}
        }
        update_data = {"business_hours": business_hours}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 422
    
    async def test_update_ai_config_validation_temperature_out_of_range(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test that invalid AI temperature is rejected"""
        user, business, _ = test_user_and_business
        
        # Temperature > 2.0
        ai_config = {"temperature": 3.5}
        update_data = {"ai_configuration": ai_config}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 422
    
    async def test_update_ai_config_validation_invalid_formality(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test that invalid formality setting is rejected"""
        user, business, _ = test_user_and_business
        
        # Invalid formality value
        ai_config = {"formality": "super_formal"}
        update_data = {"ai_configuration": ai_config}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 422
    
    async def test_update_ai_config_validation_response_length_out_of_range(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test that invalid max_response_length is rejected"""
        user, business, _ = test_user_and_business
        
        # Response length > 2000
        ai_config = {"max_response_length": 5000}
        update_data = {"ai_configuration": ai_config}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 422
    
    async def test_tenant_isolation_update_business(self, client: AsyncClient):
        """Test that users can only update their own business"""
        # Create two businesses
        reg_data_1 = {
            "business_name": "Business One",
            "email": "update1@isolation-test.com",
            "password": "SecurePassword123",
            "full_name": "Owner One",
        }
        response1 = await client.post("/api/v1/auth/register", json=reg_data_1)
        token1 = response1.json()["access_token"]
        
        reg_data_2 = {
            "business_name": "Business Two",
            "email": "update2@isolation-test.com",
            "password": "SecurePassword123",
            "full_name": "Owner Two",
        }
        response2 = await client.post("/api/v1/auth/register", json=reg_data_2)
        token2 = response2.json()["access_token"]
        
        # User 1 updates their business
        headers1 = {"Authorization": f"Bearer {token1}"}
        update_data = {"name": "Updated Business One"}
        response = await client.put("/api/v1/businesses/me", json=update_data, headers=headers1)
        assert response.status_code == 200
        assert response.json()["name"] == "Updated Business One"
        
        # User 2's business should remain unchanged
        headers2 = {"Authorization": f"Bearer {token2}"}
        response = await client.get("/api/v1/businesses/me", headers=headers2)
        assert response.status_code == 200
        assert response.json()["name"] == "Business Two"
    
    async def test_update_with_empty_payload(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test that update with no fields returns current state"""
        user, business, _ = test_user_and_business
        
        # Get original state
        response = await authenticated_client.get("/api/v1/businesses/me")
        original_data = response.json()
        
        # Update with empty payload
        update_data = {}
        response = await authenticated_client.put("/api/v1/businesses/me", json=update_data)
        
        assert response.status_code == 200
        data = response.json()
        # All fields should remain unchanged
        assert data["name"] == original_data["name"]
        assert data.get("greeting_message") == original_data.get("greeting_message")


@pytest.mark.asyncio
class TestWhatsAppConnectionEndpoint:
    """Test POST /api/v1/businesses/me/connect-whatsapp endpoint"""
    
    async def test_connect_whatsapp_success(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test successful WhatsApp connection with token encryption"""
        user, business, _ = test_user_and_business
        
        connection_data = {
            "phone_number": "+1234567890",
            "business_account_id": "WABA_TEST_12345",
            "access_token": "test_whatsapp_access_token_secret"
        }
        response = await authenticated_client.post("/api/v1/businesses/me/connect-whatsapp", json=connection_data)
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify WhatsApp fields are updated
        assert data["whatsapp_phone_number"] == "+1234567890"
        assert data["whatsapp_business_account_id"] == "WABA_TEST_12345"
        assert data["whatsapp_connected"] is True
        
        # Verify token is NOT exposed
        assert "whatsapp_access_token" not in data
    
    async def test_connect_whatsapp_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        connection_data = {
            "phone_number": "+1234567890",
            "business_account_id": "WABA_TEST",
            "access_token": "token"
        }
        response = await client.post("/api/v1/businesses/me/connect-whatsapp", json=connection_data)
        
        assert response.status_code == 401


@pytest.mark.asyncio
class TestCalendarConnectionEndpoint:
    """Test POST /api/v1/businesses/me/connect-calendar endpoint"""
    
    async def test_connect_calendar_success(self, authenticated_client: AsyncClient, test_user_and_business):
        """Test successful Google Calendar connection with token encryption"""
        user, business, _ = test_user_and_business
        
        connection_data = {
            "provider": "google",
            "access_token": "google_access_token_secret",
            "refresh_token": "google_refresh_token_secret",
            "token_expiry": "2024-12-31T23:59:59"
        }
        response = await authenticated_client.post("/api/v1/businesses/me/connect-calendar", json=connection_data)
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify calendar provider is updated
        assert data["calendar_provider"] == "google"
        assert data["calendar_connected"] is True
        
        # Verify tokens are NOT exposed
        assert "calendar_access_token" not in data
        assert "calendar_refresh_token" not in data
    
    async def test_connect_calendar_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        connection_data = {
            "provider": "google",
            "access_token": "token",
            "refresh_token": "token"
        }
        response = await client.post("/api/v1/businesses/me/connect-calendar", json=connection_data)
        
        assert response.status_code == 401


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
