"""Integration tests for Google Calendar service.

Tests cover:
- OAuth authorization URL generation
- Token exchange from authorization code
- Token refresh when access token expires
- Calendar availability checking
- Event creation with and without attendees
- Event cancellation (including 404 idempotency)
- Event retrieval
- Automatic token refresh flow
- Appointment service integration with calendar
"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.services.calendar import (
    GoogleCalendarClient,
    GoogleCalendarAuthError,
    GoogleCalendarAPIError,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_mock_response(json_data=None, status_code=200, raise_status=False, raise_status_code=None):
    """Build a mock httpx Response-like object.

    raise_for_status is a regular sync method on httpx responses, so we use
    MagicMock for the happy path and set side_effect for error cases.
    """
    mock_resp = MagicMock()
    mock_resp.json.return_value = json_data or {}
    mock_resp.status_code = status_code
    if raise_status:
        sc = raise_status_code or status_code
        error_response = MagicMock()
        error_response.status_code = sc
        error_response.text = "error body"
        mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "HTTP error",
            request=MagicMock(),
            response=error_response,
        )
    else:
        mock_resp.raise_for_status = MagicMock()
    return mock_resp


def make_mock_business(
    *,
    calendar_provider: str = "google",
    access_token: str = "mock_encrypted_access_token",
    refresh_token: str = "mock_encrypted_refresh_token",
    token_expiry_offset_hours: float = 1.0,  # positive = future, negative = past
) -> MagicMock:
    """Create a MagicMock that looks like a Business with calendar credentials.

    Using MagicMock avoids any DB insertion — the tokens are already plain strings
    because we also patch get_decrypted_calendar_tokens to return plain strings.
    """
    business = MagicMock(spec=Business)
    business.id = uuid.uuid4()
    business.name = "Test Business"
    business.calendar_provider = calendar_provider
    business.calendar_access_token = access_token
    business.calendar_refresh_token = refresh_token
    expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=token_expiry_offset_hours)
    business.calendar_token_expiry = expiry.isoformat()
    return business


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def calendar_client(db_session: AsyncSession) -> GoogleCalendarClient:
    """Create a GoogleCalendarClient instance for testing.

    The client's HTTP calls are patched per-test, so the DB session only needs
    to exist; no real network calls are made.
    """
    async with GoogleCalendarClient(db_session) as client:
        yield client


# ---------------------------------------------------------------------------
# 1. Authorization URL generation (sync, no HTTP)
# ---------------------------------------------------------------------------

class TestGetAuthorizationUrl:

    @pytest.mark.asyncio
    async def test_returns_google_oauth_url(self, calendar_client: GoogleCalendarClient):
        business_id = uuid.uuid4()
        redirect_uri = "http://localhost:8000/api/v1/auth/google/callback"

        url = calendar_client.get_authorization_url(business_id, redirect_uri)

        assert "accounts.google.com/o/oauth2/v2/auth" in url

    @pytest.mark.asyncio
    async def test_contains_required_params(self, calendar_client: GoogleCalendarClient):
        business_id = uuid.uuid4()
        redirect_uri = "http://localhost:8000/callback"

        url = calendar_client.get_authorization_url(business_id, redirect_uri)

        assert "client_id=" in url
        assert "redirect_uri=" in url
        assert "scope=" in url
        assert "access_type=offline" in url
        assert f"state={business_id}" in url
        assert "response_type=code" in url

    @pytest.mark.asyncio
    async def test_different_business_ids_produce_different_urls(
        self, calendar_client: GoogleCalendarClient
    ):
        id1 = uuid.uuid4()
        id2 = uuid.uuid4()
        redirect_uri = "http://localhost:8000/callback"

        url1 = calendar_client.get_authorization_url(id1, redirect_uri)
        url2 = calendar_client.get_authorization_url(id2, redirect_uri)

        assert url1 != url2
        assert str(id1) in url1
        assert str(id2) in url2


# ---------------------------------------------------------------------------
# 2. Exchange authorization code for tokens
# ---------------------------------------------------------------------------

class TestExchangeCodeForTokens:

    @pytest.mark.asyncio
    async def test_success_returns_tokens(self, calendar_client: GoogleCalendarClient):
        calendar_client.http_client.post = AsyncMock(
            return_value=make_mock_response({
                "access_token": "new_access_token",
                "refresh_token": "new_refresh_token",
                "expires_in": 3600,
                "token_type": "Bearer",
            })
        )

        access_token, refresh_token, expires_in = await calendar_client.exchange_code_for_tokens(
            code="valid_auth_code",
            redirect_uri="http://localhost:8000/callback",
        )

        assert access_token == "new_access_token"
        assert refresh_token == "new_refresh_token"
        assert expires_in == 3600

    @pytest.mark.asyncio
    async def test_calls_google_token_endpoint(self, calendar_client: GoogleCalendarClient):
        mock_post = AsyncMock(
            return_value=make_mock_response({
                "access_token": "token",
                "refresh_token": "rtoken",
                "expires_in": 3600,
            })
        )
        calendar_client.http_client.post = mock_post

        await calendar_client.exchange_code_for_tokens(
            code="auth_code",
            redirect_uri="http://localhost:8000/callback",
        )

        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args
        assert call_kwargs[0][0] == "https://oauth2.googleapis.com/token"
        assert call_kwargs[1]["data"]["code"] == "auth_code"
        assert call_kwargs[1]["data"]["grant_type"] == "authorization_code"

    @pytest.mark.asyncio
    async def test_http_error_raises_auth_error(self, calendar_client: GoogleCalendarClient):
        calendar_client.http_client.post = AsyncMock(
            return_value=make_mock_response(status_code=400, raise_status=True, raise_status_code=400)
        )

        with pytest.raises(GoogleCalendarAuthError):
            await calendar_client.exchange_code_for_tokens(
                code="invalid_code",
                redirect_uri="http://localhost:8000/callback",
            )

    @pytest.mark.asyncio
    async def test_network_error_raises_auth_error(self, calendar_client: GoogleCalendarClient):
        calendar_client.http_client.post = AsyncMock(
            side_effect=httpx.RequestError("network failure", request=MagicMock())
        )

        with pytest.raises(GoogleCalendarAuthError):
            await calendar_client.exchange_code_for_tokens(
                code="auth_code",
                redirect_uri="http://localhost:8000/callback",
            )

    @pytest.mark.asyncio
    async def test_missing_refresh_token_raises_auth_error(
        self, calendar_client: GoogleCalendarClient
    ):
        # Google returns access_token but no refresh_token
        calendar_client.http_client.post = AsyncMock(
            return_value=make_mock_response({
                "access_token": "token_only",
                # no refresh_token
                "expires_in": 3600,
            })
        )

        with pytest.raises(GoogleCalendarAuthError):
            await calendar_client.exchange_code_for_tokens(
                code="auth_code",
                redirect_uri="http://localhost:8000/callback",
            )


# ---------------------------------------------------------------------------
# 3. Refresh access token
# ---------------------------------------------------------------------------

class TestRefreshAccessToken:

    @pytest.mark.asyncio
    async def test_success_returns_new_access_token(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()

        # Patch the business service to return decrypted tokens
        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("old_access_token", "valid_refresh_token")
        )
        calendar_client.business_service.update_calendar_credentials = AsyncMock()

        calendar_client.http_client.post = AsyncMock(
            return_value=make_mock_response({
                "access_token": "brand_new_access_token",
                "expires_in": 3600,
            })
        )

        new_token = await calendar_client.refresh_access_token(business)

        assert new_token == "brand_new_access_token"

    @pytest.mark.asyncio
    async def test_updates_business_credentials_after_refresh(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("old_token", "refresh_token")
        )
        mock_update = AsyncMock()
        calendar_client.business_service.update_calendar_credentials = mock_update

        calendar_client.http_client.post = AsyncMock(
            return_value=make_mock_response({
                "access_token": "refreshed_token",
                "expires_in": 3600,
            })
        )

        await calendar_client.refresh_access_token(business)

        mock_update.assert_called_once()
        call_kwargs = mock_update.call_args[1]
        assert call_kwargs["access_token"] == "refreshed_token"
        assert call_kwargs["business_id"] == business.id

    @pytest.mark.asyncio
    async def test_no_refresh_token_raises_auth_error(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business(refresh_token=None)
        business.calendar_refresh_token = None

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("access_token", None)  # no refresh token
        )

        with pytest.raises(GoogleCalendarAuthError, match="No refresh token"):
            await calendar_client.refresh_access_token(business)

    @pytest.mark.asyncio
    async def test_network_error_raises_auth_error(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("old_token", "refresh_token")
        )
        calendar_client.business_service.update_calendar_credentials = AsyncMock()
        calendar_client.http_client.post = AsyncMock(
            side_effect=httpx.RequestError("connection refused", request=MagicMock())
        )

        with pytest.raises(GoogleCalendarAuthError):
            await calendar_client.refresh_access_token(business)

    @pytest.mark.asyncio
    async def test_http_error_raises_auth_error(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("old_token", "refresh_token")
        )
        calendar_client.business_service.update_calendar_credentials = AsyncMock()
        calendar_client.http_client.post = AsyncMock(
            return_value=make_mock_response(
                status_code=401, raise_status=True, raise_status_code=401
            )
        )

        with pytest.raises(GoogleCalendarAuthError):
            await calendar_client.refresh_access_token(business)


# ---------------------------------------------------------------------------
# 4. Check availability
# ---------------------------------------------------------------------------

class TestCheckAvailability:

    @pytest.mark.asyncio
    async def test_available_when_no_busy_periods(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = AsyncMock(
                return_value=make_mock_response({
                    "calendars": {
                        "primary": {"busy": []}
                    }
                })
            )

            result = await calendar_client.check_availability(business, start, end)

        assert result is True

    @pytest.mark.asyncio
    async def test_not_available_when_busy_periods_exist(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = AsyncMock(
                return_value=make_mock_response({
                    "calendars": {
                        "primary": {
                            "busy": [
                                {
                                    "start": start.isoformat() + "Z",
                                    "end": end.isoformat() + "Z",
                                }
                            ]
                        }
                    }
                })
            )

            result = await calendar_client.check_availability(business, start, end)

        assert result is False

    @pytest.mark.asyncio
    async def test_calls_freebusy_endpoint(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)

        mock_post = AsyncMock(
            return_value=make_mock_response({
                "calendars": {"primary": {"busy": []}}
            })
        )

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = mock_post
            await calendar_client.check_availability(business, start, end)

        mock_post.assert_called_once()
        call_url = mock_post.call_args[0][0]
        assert "freeBusy" in call_url

    @pytest.mark.asyncio
    async def test_api_error_raises_calendar_api_error(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = AsyncMock(
                return_value=make_mock_response(
                    status_code=500, raise_status=True, raise_status_code=500
                )
            )

            with pytest.raises(GoogleCalendarAPIError):
                await calendar_client.check_availability(business, start, end)


# ---------------------------------------------------------------------------
# 5. Create event
# ---------------------------------------------------------------------------

class TestCreateEvent:

    @pytest.mark.asyncio
    async def test_success_returns_event_id(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = AsyncMock(
                return_value=make_mock_response({
                    "id": "event_abc_123",
                    "summary": "Test Appointment",
                })
            )

            event_id = await calendar_client.create_event(
                business=business,
                summary="Test Appointment",
                start_time=start,
                end_time=end,
            )

        assert event_id == "event_abc_123"

    @pytest.mark.asyncio
    async def test_with_attendee_includes_attendees_in_body(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)
        mock_post = AsyncMock(
            return_value=make_mock_response({"id": "event_with_attendee"})
        )

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = mock_post

            await calendar_client.create_event(
                business=business,
                summary="Meeting",
                start_time=start,
                end_time=end,
                attendee_email="customer@example.com",
            )

        call_json = mock_post.call_args[1]["json"]
        assert "attendees" in call_json
        assert call_json["attendees"][0]["email"] == "customer@example.com"

    @pytest.mark.asyncio
    async def test_without_attendee_omits_attendees_from_body(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)
        mock_post = AsyncMock(
            return_value=make_mock_response({"id": "event_no_attendee"})
        )

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = mock_post

            await calendar_client.create_event(
                business=business,
                summary="Meeting",
                start_time=start,
                end_time=end,
                # no attendee_email
            )

        call_json = mock_post.call_args[1]["json"]
        assert "attendees" not in call_json

    @pytest.mark.asyncio
    async def test_calls_correct_calendar_endpoint(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)
        mock_post = AsyncMock(return_value=make_mock_response({"id": "evt_id"}))

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = mock_post
            await calendar_client.create_event(
                business=business,
                summary="Test",
                start_time=start,
                end_time=end,
            )

        call_url = mock_post.call_args[0][0]
        assert "/calendars/" in call_url
        assert "/events" in call_url

    @pytest.mark.asyncio
    async def test_api_error_raises_calendar_api_error(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = AsyncMock(
                return_value=make_mock_response(
                    status_code=403, raise_status=True, raise_status_code=403
                )
            )

            with pytest.raises(GoogleCalendarAPIError):
                await calendar_client.create_event(
                    business=business,
                    summary="Test",
                    start_time=start,
                    end_time=end,
                )

    @pytest.mark.asyncio
    async def test_missing_event_id_in_response_raises_error(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.post = AsyncMock(
                return_value=make_mock_response({"summary": "Event without id"})
                # no 'id' key
            )

            with pytest.raises(GoogleCalendarAPIError, match="No event ID"):
                await calendar_client.create_event(
                    business=business,
                    summary="Test",
                    start_time=start,
                    end_time=end,
                )


# ---------------------------------------------------------------------------
# 6. Cancel event
# ---------------------------------------------------------------------------

class TestCancelEvent:

    @pytest.mark.asyncio
    async def test_success_returns_true(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.delete = AsyncMock(
                return_value=make_mock_response(status_code=204)
            )

            result = await calendar_client.cancel_event(
                business=business,
                event_id="event_123",
            )

        assert result is True

    @pytest.mark.asyncio
    async def test_not_found_404_returns_true_idempotent(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.delete = AsyncMock(
                return_value=make_mock_response(
                    status_code=404, raise_status=True, raise_status_code=404
                )
            )

            # Should NOT raise — 404 means already cancelled, treated as success
            result = await calendar_client.cancel_event(
                business=business,
                event_id="already_gone_event",
            )

        assert result is True

    @pytest.mark.asyncio
    async def test_non_404_http_error_raises_calendar_api_error(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.delete = AsyncMock(
                return_value=make_mock_response(
                    status_code=500, raise_status=True, raise_status_code=500
                )
            )

            with pytest.raises(GoogleCalendarAPIError):
                await calendar_client.cancel_event(
                    business=business,
                    event_id="event_123",
                )

    @pytest.mark.asyncio
    async def test_send_updates_all_in_params(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        mock_delete = AsyncMock(return_value=make_mock_response(status_code=204))

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.delete = mock_delete
            await calendar_client.cancel_event(
                business=business,
                event_id="event_123",
                send_updates=True,
            )

        call_params = mock_delete.call_args[1]["params"]
        assert call_params["sendUpdates"] == "all"

    @pytest.mark.asyncio
    async def test_send_updates_none_in_params(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        mock_delete = AsyncMock(return_value=make_mock_response(status_code=204))

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.delete = mock_delete
            await calendar_client.cancel_event(
                business=business,
                event_id="event_123",
                send_updates=False,
            )

        call_params = mock_delete.call_args[1]["params"]
        assert call_params["sendUpdates"] == "none"

    @pytest.mark.asyncio
    async def test_event_id_included_in_url(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        mock_delete = AsyncMock(return_value=make_mock_response(status_code=204))

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.delete = mock_delete
            await calendar_client.cancel_event(
                business=business,
                event_id="specific_event_id_xyz",
            )

        call_url = mock_delete.call_args[0][0]
        assert "specific_event_id_xyz" in call_url


# ---------------------------------------------------------------------------
# 7. Get event
# ---------------------------------------------------------------------------

class TestGetEvent:

    @pytest.mark.asyncio
    async def test_success_returns_event_dict(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.get = AsyncMock(
                return_value=make_mock_response({
                    "id": "event_abc",
                    "summary": "My Meeting",
                })
            )

            event = await calendar_client.get_event(business=business, event_id="event_abc")

        assert event is not None
        assert event["id"] == "event_abc"
        assert event["summary"] == "My Meeting"

    @pytest.mark.asyncio
    async def test_not_found_returns_none(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        mock_resp = MagicMock()
        mock_resp.status_code = 404

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.get = AsyncMock(return_value=mock_resp)

            event = await calendar_client.get_event(
                business=business, event_id="nonexistent_event"
            )

        assert event is None

    @pytest.mark.asyncio
    async def test_api_error_raises_calendar_api_error(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.get = AsyncMock(
                return_value=make_mock_response(
                    status_code=403, raise_status=True, raise_status_code=403
                )
            )

            with pytest.raises(GoogleCalendarAPIError):
                await calendar_client.get_event(business=business, event_id="event_abc")

    @pytest.mark.asyncio
    async def test_event_id_included_in_request_url(self, calendar_client: GoogleCalendarClient):
        business = make_mock_business()
        mock_get = AsyncMock(
            return_value=make_mock_response({"id": "target_event_id"})
        )

        with patch.object(
            calendar_client, "_get_valid_access_token", new=AsyncMock(return_value="valid_token")
        ):
            calendar_client.http_client.get = mock_get
            await calendar_client.get_event(business=business, event_id="target_event_id")

        call_url = mock_get.call_args[0][0]
        assert "target_event_id" in call_url


# ---------------------------------------------------------------------------
# 8. Automatic token refresh flow (_get_valid_access_token)
# ---------------------------------------------------------------------------

class TestTokenRefreshFlow:

    @pytest.mark.asyncio
    async def test_valid_token_does_not_trigger_refresh(
        self, calendar_client: GoogleCalendarClient
    ):
        """When the token is fresh, no refresh call should be made."""
        business = make_mock_business(token_expiry_offset_hours=2.0)  # 2 hours in the future

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("current_valid_token", "refresh_token")
        )
        mock_refresh = AsyncMock(return_value="should_not_be_called")
        calendar_client.refresh_access_token = mock_refresh

        token = await calendar_client._get_valid_access_token(business)

        assert token == "current_valid_token"
        mock_refresh.assert_not_called()

    @pytest.mark.asyncio
    async def test_expired_token_triggers_refresh(self, calendar_client: GoogleCalendarClient):
        """When the token expiry is in the past, refresh should be called."""
        business = make_mock_business(token_expiry_offset_hours=-1.0)  # 1 hour in the PAST

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("expired_token", "valid_refresh_token")
        )
        mock_refresh = AsyncMock(return_value="refreshed_access_token")
        calendar_client.refresh_access_token = mock_refresh

        token = await calendar_client._get_valid_access_token(business)

        assert token == "refreshed_access_token"
        mock_refresh.assert_called_once_with(business)

    @pytest.mark.asyncio
    async def test_token_expiring_soon_triggers_refresh(
        self, calendar_client: GoogleCalendarClient
    ):
        """Token that expires in < 5 minutes should be proactively refreshed."""
        business = make_mock_business(
            token_expiry_offset_hours=0.0  # expires right now (within 5 min window)
        )
        # Offset just 1 minute in the future — inside the 5-minute safety window
        expiry = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=1)
        business.calendar_token_expiry = expiry.isoformat()

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("almost_expired_token", "refresh_token")
        )
        mock_refresh = AsyncMock(return_value="proactively_refreshed_token")
        calendar_client.refresh_access_token = mock_refresh

        token = await calendar_client._get_valid_access_token(business)

        assert token == "proactively_refreshed_token"
        mock_refresh.assert_called_once()

    @pytest.mark.asyncio
    async def test_no_access_token_raises_auth_error(
        self, calendar_client: GoogleCalendarClient
    ):
        business = make_mock_business()

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=(None, "refresh_token")  # access_token is None
        )

        with pytest.raises(GoogleCalendarAuthError, match="No calendar access token"):
            await calendar_client._get_valid_access_token(business)

    @pytest.mark.asyncio
    async def test_malformed_expiry_triggers_refresh(
        self, calendar_client: GoogleCalendarClient
    ):
        """Malformed token_expiry should fall back to refresh rather than crash."""
        business = make_mock_business()
        business.calendar_token_expiry = "not-a-valid-iso-datetime"

        calendar_client.business_service.get_decrypted_calendar_tokens = MagicMock(
            return_value=("some_token", "refresh_token")
        )
        mock_refresh = AsyncMock(return_value="token_after_malformed_expiry")
        calendar_client.refresh_access_token = mock_refresh

        token = await calendar_client._get_valid_access_token(business)

        assert token == "token_after_malformed_expiry"
        mock_refresh.assert_called_once()


# ---------------------------------------------------------------------------
# 9. Appointment service integration with calendar
# ---------------------------------------------------------------------------

class TestAppointmentCalendarIntegration:

    @pytest.mark.asyncio
    async def test_create_appointment_stores_calendar_event_id(
        self, db_session: AsyncSession, test_business: Business
    ):
        """Appointment creation should store the calendar event ID returned by the client."""
        from app.services.appointment_service import AppointmentService

        # Give the test business a google calendar provider and a fake encrypted token
        test_business.calendar_provider = "google"
        test_business.calendar_access_token = "any_encrypted_value"
        await db_session.flush()

        service = AppointmentService(db_session)
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=2)
        end = start + timedelta(hours=1)

        with patch(
            "app.services.appointment_service.GoogleCalendarClient"
        ) as MockCalendarClient:
            mock_client_instance = AsyncMock()
            mock_client_instance.create_event = AsyncMock(return_value="cal_event_id_999")
            # Support async context manager
            MockCalendarClient.return_value.__aenter__ = AsyncMock(
                return_value=mock_client_instance
            )
            MockCalendarClient.return_value.__aexit__ = AsyncMock(return_value=False)

            appointment = await service.create_appointment(
                tenant_id=test_business.id,
                customer_name="Jane Smith",
                customer_phone="+15551234567",
                customer_email="jane@example.com",
                service_type="Consultation",
                start_time=start,
                end_time=end,
                create_calendar_event=True,
            )

        assert appointment.calendar_event_id == "cal_event_id_999"
        mock_client_instance.create_event.assert_called_once()

    @pytest.mark.asyncio
    async def test_create_appointment_without_calendar_event(
        self, db_session: AsyncSession, test_business: Business
    ):
        """When create_calendar_event=False, no calendar call should be made."""
        from app.services.appointment_service import AppointmentService

        test_business.calendar_provider = "google"
        test_business.calendar_access_token = "any_encrypted_value"
        await db_session.flush()

        service = AppointmentService(db_session)
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=2)
        end = start + timedelta(hours=1)

        with patch(
            "app.services.appointment_service.GoogleCalendarClient"
        ) as MockCalendarClient:
            mock_client_instance = AsyncMock()
            MockCalendarClient.return_value.__aenter__ = AsyncMock(
                return_value=mock_client_instance
            )
            MockCalendarClient.return_value.__aexit__ = AsyncMock(return_value=False)

            appointment = await service.create_appointment(
                tenant_id=test_business.id,
                customer_name="Bob Brown",
                customer_phone="+15550000001",
                start_time=start,
                end_time=end,
                create_calendar_event=False,  # skip calendar
            )

        MockCalendarClient.assert_not_called()
        assert appointment.calendar_event_id is None

    @pytest.mark.asyncio
    async def test_calendar_failure_does_not_fail_appointment_creation(
        self, db_session: AsyncSession, test_business: Business
    ):
        """A GoogleCalendarAPIError should be swallowed — appointment is still created."""
        from app.services.appointment_service import AppointmentService

        test_business.calendar_provider = "google"
        test_business.calendar_access_token = "any_encrypted_value"
        await db_session.flush()

        service = AppointmentService(db_session)
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=2)
        end = start + timedelta(hours=1)

        with patch(
            "app.services.appointment_service.GoogleCalendarClient"
        ) as MockCalendarClient:
            mock_client_instance = AsyncMock()
            mock_client_instance.create_event = AsyncMock(
                side_effect=GoogleCalendarAPIError("Calendar quota exceeded")
            )
            MockCalendarClient.return_value.__aenter__ = AsyncMock(
                return_value=mock_client_instance
            )
            MockCalendarClient.return_value.__aexit__ = AsyncMock(return_value=False)

            # Should NOT raise — calendar errors are non-fatal
            appointment = await service.create_appointment(
                tenant_id=test_business.id,
                customer_name="Alice Walker",
                customer_phone="+15559876543",
                start_time=start,
                end_time=end,
                create_calendar_event=True,
            )

        # Appointment created but without calendar event ID
        assert appointment is not None
        assert appointment.calendar_event_id is None

    @pytest.mark.asyncio
    async def test_create_appointment_without_calendar_provider(
        self, db_session: AsyncSession, test_business: Business
    ):
        """Business with no calendar provider should skip calendar integration."""
        from app.services.appointment_service import AppointmentService

        # No calendar provider set
        test_business.calendar_provider = None
        test_business.calendar_access_token = None
        await db_session.flush()

        service = AppointmentService(db_session)
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=2)
        end = start + timedelta(hours=1)

        with patch(
            "app.services.appointment_service.GoogleCalendarClient"
        ) as MockCalendarClient:
            appointment = await service.create_appointment(
                tenant_id=test_business.id,
                customer_name="Carlos Diaz",
                customer_phone="+15550000002",
                start_time=start,
                end_time=end,
                create_calendar_event=True,
            )

        # Calendar client should never be instantiated
        MockCalendarClient.assert_not_called()
        assert appointment.calendar_event_id is None
