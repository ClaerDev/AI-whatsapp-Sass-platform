"""Google Calendar API client service for calendar integration"""

import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional
from urllib.parse import urlencode

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.business import Business
from app.services.business_service import BusinessService
from app.utils.retry import ServiceTimeouts, with_retry


class GoogleCalendarError(Exception):
    """Base exception for Google Calendar API errors"""
    pass


class GoogleCalendarAuthError(GoogleCalendarError):
    """Exception for authentication/authorization errors"""
    pass


class GoogleCalendarAPIError(GoogleCalendarError):
    """Exception for API call errors"""
    pass


class GoogleCalendarClient:
    """
    Google Calendar API client for managing calendar operations.
    
    Implements OAuth2 flow for authorization, calendar availability checking,
    event creation, and event cancellation. Automatically refreshes expired tokens.
    
    Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7
    """
    
    GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
    GOOGLE_CALENDAR_API_BASE = "https://www.googleapis.com/calendar/v3"
    
    # OAuth2 scopes required for calendar operations
    SCOPES = [
        "https://www.googleapis.com/auth/calendar",
        "https://www.googleapis.com/auth/calendar.events",
    ]
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self.business_service = BusinessService(db)
        self.http_client = httpx.AsyncClient(timeout=ServiceTimeouts.for_service("google_calendar"))
    
    async def __aenter__(self):
        """Async context manager entry"""
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit - close HTTP client"""
        await self.http_client.aclose()
    
    def get_authorization_url(self, business_id: uuid.UUID, redirect_uri: str) -> str:
        """
        Generate OAuth2 authorization URL for Google Calendar.
        
        Business owners will be redirected to this URL to grant calendar access.
        The state parameter includes the business_id for security and session tracking.
        
        Args:
            business_id: UUID of the business requesting authorization
            redirect_uri: Callback URL where Google will redirect after authorization
        
        Returns:
            Full Google OAuth2 authorization URL
        
        Requirements: 7.1
        """
        params = {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(self.SCOPES),
            "access_type": "offline",  # Request refresh token
            "prompt": "consent",  # Force consent screen to get refresh token
            "state": str(business_id),  # Include business_id in state for security
        }
        
        return f"{self.GOOGLE_AUTH_URL}?{urlencode(params)}"
    
    async def exchange_code_for_tokens(
        self, 
        code: str, 
        redirect_uri: str
    ) -> tuple[str, str, int]:
        """
        Exchange authorization code for access and refresh tokens.
        
        This is called after the user grants permission and Google redirects
        back with an authorization code.
        
        Args:
            code: Authorization code from Google OAuth callback
            redirect_uri: Same redirect URI used in authorization request
        
        Returns:
            Tuple of (access_token, refresh_token, expires_in_seconds)
        
        Raises:
            GoogleCalendarAuthError: If token exchange fails
        
        Requirements: 7.1, 7.5
        """
        data = {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "code": code,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
        
        try:
            @with_retry(service_name="google_calendar")
            async def _post() -> httpx.Response:
                return await self.http_client.post(
                    self.GOOGLE_TOKEN_URL,
                    data=data,
                )

            response = await _post()
            response.raise_for_status()
            
            tokens = response.json()
            
            access_token = tokens.get("access_token")
            refresh_token = tokens.get("refresh_token")
            expires_in = tokens.get("expires_in", 3600)
            
            if not access_token or not refresh_token:
                raise GoogleCalendarAuthError("Missing tokens in Google response")
            
            return access_token, refresh_token, expires_in
            
        except httpx.HTTPStatusError as e:
            error_detail = e.response.text if e.response else str(e)
            raise GoogleCalendarAuthError(
                f"Failed to exchange authorization code: {error_detail}"
            )
        except httpx.RequestError as e:
            raise GoogleCalendarAuthError(f"Network error during token exchange: {str(e)}")
    
    async def refresh_access_token(self, business: Business) -> str:
        """
        Refresh expired access token using refresh token.
        
        Automatically called when access token is expired. Updates the business
        record with new access token and expiry.
        
        Args:
            business: Business model instance with calendar credentials
        
        Returns:
            New access token
        
        Raises:
            GoogleCalendarAuthError: If refresh fails or refresh token is missing
        
        Requirements: 7.6
        """
        # Get decrypted refresh token
        _, refresh_token = self.business_service.get_decrypted_calendar_tokens(business)
        
        if not refresh_token:
            raise GoogleCalendarAuthError(
                "No refresh token available. Business needs to re-authorize calendar access."
            )
        
        data = {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        
        try:
            @with_retry(service_name="google_calendar")
            async def _post() -> httpx.Response:
                return await self.http_client.post(
                    self.GOOGLE_TOKEN_URL,
                    data=data,
                )

            response = await _post()
            response.raise_for_status()
            
            tokens = response.json()
            access_token = tokens.get("access_token")
            expires_in = tokens.get("expires_in", 3600)
            
            if not access_token:
                raise GoogleCalendarAuthError("Missing access token in refresh response")
            
            # Calculate expiry timestamp
            expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=expires_in)
            
            # Update business with new access token and expiry
            await self.business_service.update_calendar_credentials(
                business_id=business.id,
                access_token=access_token,
                token_expiry=expiry.isoformat(),
            )
            
            return access_token
            
        except httpx.HTTPStatusError as e:
            error_detail = e.response.text if e.response else str(e)
            raise GoogleCalendarAuthError(f"Failed to refresh access token: {error_detail}")
        except httpx.RequestError as e:
            raise GoogleCalendarAuthError(f"Network error during token refresh: {str(e)}")
    
    async def _get_valid_access_token(self, business: Business) -> str:
        """
        Get a valid access token, refreshing if necessary.
        
        Checks if current token is expired and automatically refreshes if needed.
        
        Args:
            business: Business model instance with calendar credentials
        
        Returns:
            Valid access token
        
        Raises:
            GoogleCalendarAuthError: If no tokens are available or refresh fails
        
        Requirements: 7.6
        """
        access_token, _ = self.business_service.get_decrypted_calendar_tokens(business)
        
        if not access_token:
            raise GoogleCalendarAuthError("No calendar access token available")
        
        # Check if token is expired
        if business.calendar_token_expiry:
            try:
                expiry = datetime.fromisoformat(business.calendar_token_expiry)
                # Refresh if token expires in less than 5 minutes
                if expiry <= datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=5):
                    access_token = await self.refresh_access_token(business)
            except (ValueError, TypeError):
                # If expiry is malformed, try to refresh
                access_token = await self.refresh_access_token(business)
        
        return access_token
    
    async def check_availability(
        self,
        business: Business,
        start_time: datetime,
        end_time: datetime,
        calendar_id: str = "primary",
    ) -> bool:
        """
        Check if a time slot is available in the calendar.
        
        Queries Google Calendar API for events in the specified time range.
        Returns True if no conflicting events exist.
        
        Args:
            business: Business model instance with calendar credentials
            start_time: Start of time slot to check
            end_time: End of time slot to check
            calendar_id: Google Calendar ID (default: "primary")
        
        Returns:
            True if time slot is available (no conflicts), False otherwise
        
        Raises:
            GoogleCalendarAPIError: If API call fails
        
        Requirements: 7.2
        """
        access_token = await self._get_valid_access_token(business)
        
        # Build freebusy query
        url = f"{self.GOOGLE_CALENDAR_API_BASE}/freeBusy"
        
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }
        
        body = {
            "timeMin": start_time.isoformat() + "Z",
            "timeMax": end_time.isoformat() + "Z",
            "items": [{"id": calendar_id}],
        }
        
        try:
            @with_retry(service_name="google_calendar")
            async def _post() -> httpx.Response:
                return await self.http_client.post(url, headers=headers, json=body)

            response = await _post()
            response.raise_for_status()
            
            result = response.json()
            
            # Check if any busy periods exist
            calendars = result.get("calendars", {})
            calendar_data = calendars.get(calendar_id, {})
            busy_periods = calendar_data.get("busy", [])
            
            # If no busy periods, slot is available
            return len(busy_periods) == 0
            
        except httpx.HTTPStatusError as e:
            error_detail = e.response.text if e.response else str(e)
            raise GoogleCalendarAPIError(
                f"Failed to check calendar availability: {error_detail}"
            )
        except httpx.RequestError as e:
            raise GoogleCalendarAPIError(
                f"Network error during availability check: {str(e)}"
            )
    
    async def create_event(
        self,
        business: Business,
        summary: str,
        start_time: datetime,
        end_time: datetime,
        description: Optional[str] = None,
        attendee_email: Optional[str] = None,
        calendar_id: str = "primary",
    ) -> str:
        """
        Create a calendar event.
        
        Creates an event in the business's Google Calendar and returns the event ID.
        Optionally adds an attendee if email is provided.
        
        Args:
            business: Business model instance with calendar credentials
            summary: Event title/summary
            start_time: Event start time
            end_time: Event end time
            description: Optional event description
            attendee_email: Optional attendee email address
            calendar_id: Google Calendar ID (default: "primary")
        
        Returns:
            Google Calendar event ID
        
        Raises:
            GoogleCalendarAPIError: If event creation fails
        
        Requirements: 7.3
        """
        access_token = await self._get_valid_access_token(business)
        
        url = f"{self.GOOGLE_CALENDAR_API_BASE}/calendars/{calendar_id}/events"
        
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }
        
        # Build event data
        event_data = {
            "summary": summary,
            "description": description or "",
            "start": {
                "dateTime": start_time.isoformat(),
                "timeZone": "UTC",
            },
            "end": {
                "dateTime": end_time.isoformat(),
                "timeZone": "UTC",
            },
        }
        
        # Add attendee if email provided
        if attendee_email:
            event_data["attendees"] = [{"email": attendee_email}]
            event_data["sendUpdates"] = "all"  # Send email notifications
        
        try:
            @with_retry(service_name="google_calendar")
            async def _post() -> httpx.Response:
                return await self.http_client.post(url, headers=headers, json=event_data)

            response = await _post()
            response.raise_for_status()
            
            event = response.json()
            event_id = event.get("id")
            
            if not event_id:
                raise GoogleCalendarAPIError("No event ID in Google Calendar response")
            
            return event_id
            
        except httpx.HTTPStatusError as e:
            error_detail = e.response.text if e.response else str(e)
            raise GoogleCalendarAPIError(f"Failed to create calendar event: {error_detail}")
        except httpx.RequestError as e:
            raise GoogleCalendarAPIError(f"Network error during event creation: {str(e)}")
    
    async def cancel_event(
        self,
        business: Business,
        event_id: str,
        calendar_id: str = "primary",
        send_updates: bool = True,
    ) -> bool:
        """
        Cancel (delete) a calendar event.
        
        Deletes the event from Google Calendar. Optionally sends cancellation
        notifications to attendees.
        
        Args:
            business: Business model instance with calendar credentials
            event_id: Google Calendar event ID to cancel
            calendar_id: Google Calendar ID (default: "primary")
            send_updates: Whether to send cancellation emails to attendees
        
        Returns:
            True if event was cancelled successfully
        
        Raises:
            GoogleCalendarAPIError: If cancellation fails
        
        Requirements: 7.4
        """
        access_token = await self._get_valid_access_token(business)
        
        url = f"{self.GOOGLE_CALENDAR_API_BASE}/calendars/{calendar_id}/events/{event_id}"
        
        headers = {
            "Authorization": f"Bearer {access_token}",
        }
        
        params = {
            "sendUpdates": "all" if send_updates else "none",
        }
        
        try:
            @with_retry(service_name="google_calendar")
            async def _delete() -> httpx.Response:
                return await self.http_client.delete(url, headers=headers, params=params)

            response = await _delete()
            response.raise_for_status()
            
            return True
            
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                # Event not found - consider it already cancelled
                return True
            
            error_detail = e.response.text if e.response else str(e)
            raise GoogleCalendarAPIError(f"Failed to cancel calendar event: {error_detail}")
        except httpx.RequestError as e:
            raise GoogleCalendarAPIError(f"Network error during event cancellation: {str(e)}")
    
    async def get_event(
        self,
        business: Business,
        event_id: str,
        calendar_id: str = "primary",
    ) -> Optional[dict]:
        """
        Retrieve event details from Google Calendar.
        
        Args:
            business: Business model instance with calendar credentials
            event_id: Google Calendar event ID
            calendar_id: Google Calendar ID (default: "primary")
        
        Returns:
            Event data dict or None if not found
        
        Raises:
            GoogleCalendarAPIError: If API call fails
        """
        access_token = await self._get_valid_access_token(business)
        
        url = f"{self.GOOGLE_CALENDAR_API_BASE}/calendars/{calendar_id}/events/{event_id}"
        
        headers = {
            "Authorization": f"Bearer {access_token}",
        }
        
        try:
            @with_retry(service_name="google_calendar")
            async def _get() -> httpx.Response:
                return await self.http_client.get(url, headers=headers)

            response = await _get()
            
            if response.status_code == 404:
                return None
            
            response.raise_for_status()
            return response.json()
            
        except httpx.HTTPStatusError as e:
            error_detail = e.response.text if e.response else str(e)
            raise GoogleCalendarAPIError(f"Failed to retrieve calendar event: {error_detail}")
        except httpx.RequestError as e:
            raise GoogleCalendarAPIError(f"Network error during event retrieval: {str(e)}")
    
    async def update_event(
        self,
        business: Business,
        event_id: str,
        summary: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        description: Optional[str] = None,
        calendar_id: str = "primary",
    ) -> bool:
        """
        Update an existing calendar event.
        
        Args:
            business: Business model instance with calendar credentials
            event_id: Google Calendar event ID to update
            summary: New event title (if provided)
            start_time: New start time (if provided)
            end_time: New end time (if provided)
            description: New description (if provided)
            calendar_id: Google Calendar ID (default: "primary")
        
        Returns:
            True if event was updated successfully
        
        Raises:
            GoogleCalendarAPIError: If update fails
        """
        access_token = await self._get_valid_access_token(business)
        
        # First, get the current event
        current_event = await self.get_event(business, event_id, calendar_id)
        
        if not current_event:
            raise GoogleCalendarAPIError(f"Event {event_id} not found")
        
        # Update only provided fields
        if summary is not None:
            current_event["summary"] = summary
        
        if description is not None:
            current_event["description"] = description
        
        if start_time is not None:
            current_event["start"] = {
                "dateTime": start_time.isoformat(),
                "timeZone": "UTC",
            }
        
        if end_time is not None:
            current_event["end"] = {
                "dateTime": end_time.isoformat(),
                "timeZone": "UTC",
            }
        
        url = f"{self.GOOGLE_CALENDAR_API_BASE}/calendars/{calendar_id}/events/{event_id}"
        
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }
        
        try:
            @with_retry(service_name="google_calendar")
            async def _put() -> httpx.Response:
                return await self.http_client.put(url, headers=headers, json=current_event)

            response = await _put()
            response.raise_for_status()
            
            return True
            
        except httpx.HTTPStatusError as e:
            error_detail = e.response.text if e.response else str(e)
            raise GoogleCalendarAPIError(f"Failed to update calendar event: {error_detail}")
        except httpx.RequestError as e:
            raise GoogleCalendarAPIError(f"Network error during event update: {str(e)}")

