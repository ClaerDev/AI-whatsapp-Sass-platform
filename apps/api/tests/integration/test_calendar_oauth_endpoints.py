"""Integration tests for calendar OAuth endpoints"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import status
from httpx import AsyncClient

from app.main import app
from app.models.business import Business
from app.models.user import User
from app.core.security import create_access_token


@pytest.fixture
async def authenticated_client(db_session):
    """Create an authenticated HTTP client with JWT token"""
    # Create test business
    business = Business(
        id=uuid.uuid4(),
        name="Test Business for OAuth",
    )
    db_session.add(business)
    
    # Create test user
    user = User(
        id=uuid.uuid4(),
        tenant_id=business.id,
        email="test@example.com",
        hashed_password="hashed_password",
        full_name="Test User",
        role="business_owner",
    )
    db_session.add(user)
    db_session.commit()
    
    # Generate JWT token
    token = create_access_token(
        data={"sub": str(user.id), "tenant_id": str(business.id)}
    )
    
    async with AsyncClient(app=app, base_url="http://test") as client:
        client.headers["Authorization"] = f"Bearer {token}"
        yield client, business, user


class TestCalendarOAuthEndpoints:
    """Test suite for calendar OAuth connection endpoints"""
    
    @pytest.mark.asyncio
    async def test_initiate_calendar_authorization(self, authenticated_client):
        """Test initiating Google Calendar OAuth flow"""
        client, business, user = authenticated_client
        
        # Call authorization endpoint
        response = await client.get("/api/v1/businesses/me/calendar/authorize")
        
        # Should redirect to Google OAuth page
        assert response.status_code in [status.HTTP_307_TEMPORARY_REDIRECT, status.HTTP_302_FOUND]
        
        # Verify redirect URL contains Google OAuth parameters
        redirect_url = str(response.headers.get("location", ""))
        assert "accounts.google.com/o/oauth2/v2/auth" in redirect_url
        assert "client_id=" in redirect_url
        assert "scope=" in redirect_url
        assert "access_type=offline" in redirect_url
        assert f"state={business.id}" in redirect_url
    
    @pytest.mark.asyncio
    @patch("app.api.v1.businesses.GoogleCalendarClient.exchange_code_for_tokens")
    async def test_calendar_oauth_callback_success(
        self, 
        mock_exchange,
        authenticated_client,
        db_session,
    ):
        """Test successful OAuth callback with authorization code"""
        client, business, user = authenticated_client
        
        # Mock successful token exchange
        mock_exchange.return_value = (
            "mock_access_token",
            "mock_refresh_token",
            3600,  # expires_in
        )
        
        # Call callback endpoint with authorization code
        response = await client.get(
            "/api/v1/businesses/me/calendar/callback",
            params={
                "code": "mock_authorization_code",
                "state": str(business.id),
            }
        )
        
        assert response.status_code == status.HTTP_200_OK
        
        data = response.json()
        assert data["success"] is True
        assert data["message"] == "Google Calendar connected successfully"
        assert data["business_id"] == str(business.id)
        assert data["calendar_provider"] == "google"
        assert "token_expires_at" in data
        
        # Verify tokens were stored in database
        db_session.refresh(business)
        assert business.calendar_provider == "google"
        assert business.calendar_access_token is not None
        assert business.calendar_refresh_token is not None
        assert business.calendar_token_expiry is not None
    
    @pytest.mark.asyncio
    async def test_calendar_oauth_callback_invalid_state(self, authenticated_client):
        """Test callback with invalid state parameter"""
        client, business, user = authenticated_client
        
        response = await client.get(
            "/api/v1/businesses/me/calendar/callback",
            params={
                "code": "mock_authorization_code",
                "state": "invalid-uuid-format",
            }
        )
        
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        
        data = response.json()
        assert "detail" in data
        assert data["detail"]["error_code"] == "invalid_state"
        assert "Invalid state parameter" in data["detail"]["message"]
    
    @pytest.mark.asyncio
    async def test_calendar_oauth_callback_user_denied(self, authenticated_client):
        """Test callback when user denies authorization"""
        client, business, user = authenticated_client
        
        response = await client.get(
            "/api/v1/businesses/me/calendar/callback",
            params={
                "state": str(business.id),
                "error": "access_denied",
            }
        )
        
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        
        data = response.json()
        assert "detail" in data
        assert data["detail"]["error_code"] == "calendar_authorization_denied"
        assert "denied" in data["detail"]["message"].lower()
    
    @pytest.mark.asyncio
    async def test_calendar_oauth_callback_nonexistent_business(self, authenticated_client):
        """Test callback with state pointing to non-existent business"""
        client, business, user = authenticated_client
        
        # Use a random UUID that doesn't exist
        nonexistent_business_id = uuid.uuid4()
        
        response = await client.get(
            "/api/v1/businesses/me/calendar/callback",
            params={
                "code": "mock_authorization_code",
                "state": str(nonexistent_business_id),
            }
        )
        
        assert response.status_code == status.HTTP_404_NOT_FOUND
        
        data = response.json()
        assert "detail" in data
        assert data["detail"]["error_code"] == "business_not_found"
    
    @pytest.mark.asyncio
    @patch("app.api.v1.businesses.GoogleCalendarClient.exchange_code_for_tokens")
    async def test_calendar_oauth_callback_token_exchange_failure(
        self,
        mock_exchange,
        authenticated_client,
    ):
        """Test callback when token exchange fails"""
        client, business, user = authenticated_client
        
        # Mock failed token exchange
        from app.services.calendar import GoogleCalendarAuthError
        mock_exchange.side_effect = GoogleCalendarAuthError("Invalid authorization code")
        
        response = await client.get(
            "/api/v1/businesses/me/calendar/callback",
            params={
                "code": "invalid_code",
                "state": str(business.id),
            }
        )
        
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        
        data = response.json()
        assert "detail" in data
        assert data["detail"]["error_code"] == "calendar_authorization_failed"
        assert "authorization" in data["detail"]["message"].lower()
    
    @pytest.mark.asyncio
    @patch("app.api.v1.businesses.GoogleCalendarClient.exchange_code_for_tokens")
    async def test_calendar_oauth_callback_unexpected_error(
        self,
        mock_exchange,
        authenticated_client,
    ):
        """Test callback with unexpected error during processing"""
        client, business, user = authenticated_client
        
        # Mock unexpected error
        mock_exchange.side_effect = Exception("Unexpected database error")
        
        response = await client.get(
            "/api/v1/businesses/me/calendar/callback",
            params={
                "code": "mock_authorization_code",
                "state": str(business.id),
            }
        )
        
        assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        
        data = response.json()
        assert "detail" in data
        assert data["detail"]["error_code"] == "calendar_connection_failed"
    
    @pytest.mark.asyncio
    async def test_calendar_connection_status_in_business_response(
        self,
        authenticated_client,
        db_session,
    ):
        """Test that calendar connection status is reflected in business profile"""
        client, business, user = authenticated_client
        
        # Initially, calendar should not be connected
        response = await client.get("/api/v1/businesses/me")
        assert response.status_code == status.HTTP_200_OK
        
        data = response.json()
        assert data["calendar_connected"] is False
        assert data["calendar_provider"] is None
        
        # Manually set calendar credentials (simulating successful OAuth)
        business.calendar_provider = "google"
        business.calendar_access_token = "encrypted_token"
        business.calendar_refresh_token = "encrypted_refresh"
        business.calendar_token_expiry = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)).isoformat()
        db_session.commit()
        
        # Check again - should show connected
        response = await client.get("/api/v1/businesses/me")
        assert response.status_code == status.HTTP_200_OK
        
        data = response.json()
        assert data["calendar_connected"] is True
        assert data["calendar_provider"] == "google"
        
        # Verify tokens are NOT exposed in response (security)
        assert "calendar_access_token" not in data
        assert "calendar_refresh_token" not in data


class TestAppointmentCalendarIntegration:
    """Test appointment endpoints with calendar integration"""
    
    @pytest.mark.asyncio
    @patch("app.services.appointment_service.GoogleCalendarClient.create_event")
    async def test_create_appointment_with_calendar_event(
        self,
        mock_create_event,
        authenticated_client,
        db_session,
    ):
        """Test that creating an appointment also creates calendar event"""
        client, business, user = authenticated_client
        
        # Set up business with calendar connected
        business.calendar_provider = "google"
        business.calendar_access_token = "encrypted_token"
        business.calendar_refresh_token = "encrypted_refresh"
        business.calendar_token_expiry = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)).isoformat()
        db_session.commit()
        
        # Mock calendar event creation
        mock_create_event.return_value = "calendar_event_123"
        
        # Mock decryption
        with patch("app.services.business_service.EncryptionService.decrypt") as mock_decrypt:
            mock_decrypt.return_value = "mock_access_token"
            
            # Create appointment
            start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1, hours=10)
            end_time = start_time + timedelta(hours=1)
            
            response = await client.post(
                "/api/v1/appointments",
                json={
                    "customer_name": "John Doe",
                    "customer_phone": "+1234567890",
                    "customer_email": "john@example.com",
                    "service_type": "Consultation",
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                    "status": "pending",
                }
            )
        
        assert response.status_code == status.HTTP_201_CREATED
        
        data = response.json()
        assert data["calendar_event_id"] == "calendar_event_123"
        
        # Verify calendar event creation was called
        mock_create_event.assert_called_once()
    
    @pytest.mark.asyncio
    @patch("app.services.appointment_service.GoogleCalendarClient.update_event")
    async def test_update_appointment_updates_calendar_event(
        self,
        mock_update_event,
        authenticated_client,
        db_session,
    ):
        """Test that updating appointment time also updates calendar event"""
        client, business, user = authenticated_client
        
        # Set up business with calendar connected
        business.calendar_provider = "google"
        business.calendar_access_token = "encrypted_token"
        business.calendar_refresh_token = "encrypted_refresh"
        business.calendar_token_expiry = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)).isoformat()
        db_session.commit()
        
        # First create an appointment
        from app.models.appointment import Appointment
        from app.services.appointment_service import AppointmentService
        
        service = AppointmentService(db_session)
        
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1, hours=10)
        end_time = start_time + timedelta(hours=1)
        
        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Jane Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
            calendar_event_id="existing_calendar_event_123",
            create_calendar_event=False,  # Don't create new event
        )
        
        # Mock calendar event update
        mock_update_event.return_value = True
        
        # Mock decryption
        with patch("app.services.business_service.EncryptionService.decrypt") as mock_decrypt:
            mock_decrypt.return_value = "mock_access_token"
            
            # Update appointment time
            new_start_time = start_time + timedelta(hours=2)
            new_end_time = end_time + timedelta(hours=2)
            
            response = await client.put(
                f"/api/v1/appointments/{appointment.id}",
                json={
                    "start_time": new_start_time.isoformat(),
                    "end_time": new_end_time.isoformat(),
                }
            )
        
        assert response.status_code == status.HTTP_200_OK
        
        # Verify calendar event was updated
        mock_update_event.assert_called_once()
    
    @pytest.mark.asyncio
    @patch("app.services.appointment_service.GoogleCalendarClient.check_availability")
    async def test_check_availability_endpoint(
        self,
        mock_check_availability,
        authenticated_client,
        db_session,
    ):
        """Test availability check endpoint with calendar integration"""
        client, business, user = authenticated_client
        
        # Set up business with calendar connected
        business.calendar_provider = "google"
        business.calendar_access_token = "encrypted_token"
        business.calendar_refresh_token = "encrypted_refresh"
        business.calendar_token_expiry = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)).isoformat()
        db_session.commit()
        
        # Mock availability check
        mock_check_availability.return_value = True
        
        # Mock decryption
        with patch("app.services.business_service.EncryptionService.decrypt") as mock_decrypt:
            mock_decrypt.return_value = "mock_access_token"
            
            # Check availability
            start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1, hours=10)
            end_time = start_time + timedelta(hours=1)
            
            response = await client.get(
                "/api/v1/appointments/availability/check",
                params={
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                }
            )
        
        assert response.status_code == status.HTTP_200_OK
        
        data = response.json()
        assert data["available"] is True
        assert "start_time" in data
        assert "end_time" in data
        
        # Verify calendar check was called
        mock_check_availability.assert_called_once()
    
    @pytest.mark.asyncio
    @patch("app.services.appointment_service.GoogleCalendarClient.check_availability")
    async def test_check_availability_calendar_api_error(
        self,
        mock_check_availability,
        authenticated_client,
        db_session,
    ):
        """Test availability check with calendar API error returns structured error"""
        client, business, user = authenticated_client
        
        # Set up business with calendar connected
        business.calendar_provider = "google"
        business.calendar_access_token = "encrypted_token"
        db_session.commit()
        
        # Mock calendar API error
        from app.services.calendar import GoogleCalendarAPIError
        mock_check_availability.side_effect = GoogleCalendarAPIError("Calendar API unavailable")
        
        # Mock decryption
        with patch("app.services.business_service.EncryptionService.decrypt") as mock_decrypt:
            mock_decrypt.return_value = "mock_access_token"
            
            start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1, hours=10)
            end_time = start_time + timedelta(hours=1)
            
            response = await client.get(
                "/api/v1/appointments/availability/check",
                params={
                    "start_time": start_time.isoformat(),
                    "end_time": end_time.isoformat(),
                }
            )
        
        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        
        data = response.json()
        assert "detail" in data
        assert data["detail"]["error_code"] == "calendar_api_error"
        assert "calendar" in data["detail"]["message"].lower()


# Requirements validated:
# - Requirement 7.7: OAuth flow initiation and callback endpoints
# - Requirement 18.4: Calendar integration with appointment operations
# - Requirement 7.1: OAuth2 authorization flow
# - Requirement 7.5: Token storage and management
# - Structured error responses with error codes
