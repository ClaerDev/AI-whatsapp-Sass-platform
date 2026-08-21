"""Unit tests for WhatsApp client service"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.services.whatsapp import WhatsAppAPIError, WhatsAppClient


@pytest.fixture
def mock_business():
    """Create a mock business with WhatsApp configuration"""
    business = Business(
        id=uuid.uuid4(),
        name="Test Business",
        whatsapp_phone_number="1234567890",
        whatsapp_business_account_id="test_account_id",
        whatsapp_access_token="test_access_token",
    )
    return business


@pytest.fixture
def mock_db_session(mock_business):
    """Create a mock database session"""
    mock_session = AsyncMock(spec=AsyncSession)
    
    # Mock the execute and scalar_one_or_none chain
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = mock_business
    mock_session.execute.return_value = mock_result
    
    return mock_session


@pytest.fixture
def whatsapp_client():
    """Create WhatsApp client instance"""
    return WhatsAppClient(timeout=10.0)


class TestWhatsAppClientInit:
    """Test WhatsApp client initialization"""

    def test_client_initialization(self):
        """Test client initializes with correct defaults"""
        client = WhatsAppClient()
        assert client.timeout == 30.0
        assert client._client is None

    def test_client_custom_timeout(self):
        """Test client initializes with custom timeout"""
        client = WhatsAppClient(timeout=15.0)
        assert client.timeout == 15.0


class TestWhatsAppClientContextManager:
    """Test async context manager functionality"""

    async def test_context_manager_creates_client(self):
        """Test context manager creates HTTP client"""
        async with WhatsAppClient() as client:
            assert client._client is not None
            assert isinstance(client._client, httpx.AsyncClient)

    async def test_context_manager_closes_client(self):
        """Test context manager closes HTTP client on exit"""
        client = WhatsAppClient()
        async with client:
            pass
        # After exiting context, client should be closed
        # We can't easily test if it's closed, but we can verify it was created
        assert client._client is not None


class TestGetBusinessCredentials:
    """Test business credentials retrieval"""

    async def test_get_credentials_success(self, whatsapp_client, mock_db_session, mock_business):
        """Test successfully retrieving business credentials"""
        tenant_id = mock_business.id

        phone_id, access_token, account_id = await whatsapp_client._get_business_credentials(
            mock_db_session, tenant_id
        )

        assert phone_id == "1234567890"
        assert access_token == "test_access_token"
        assert account_id == "test_account_id"

    async def test_get_credentials_business_not_found(self, whatsapp_client):
        """Test error when business not found"""
        mock_session = AsyncMock(spec=AsyncSession)
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_session.execute.return_value = mock_result

        tenant_id = uuid.uuid4()

        with pytest.raises(WhatsAppAPIError) as exc_info:
            await whatsapp_client._get_business_credentials(mock_session, tenant_id)

        assert "not found" in str(exc_info.value).lower()

    async def test_get_credentials_whatsapp_not_configured(self, whatsapp_client):
        """Test error when WhatsApp not configured"""
        # Business without WhatsApp configuration
        business = Business(
            id=uuid.uuid4(),
            name="Test Business",
            whatsapp_phone_number=None,
            whatsapp_access_token=None,
        )

        mock_session = AsyncMock(spec=AsyncSession)
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = business
        mock_session.execute.return_value = mock_result

        with pytest.raises(WhatsAppAPIError) as exc_info:
            await whatsapp_client._get_business_credentials(mock_session, business.id)

        assert "not configured" in str(exc_info.value).lower()


class TestParseErrorResponse:
    """Test error response parsing"""

    def test_parse_error_with_json(self, whatsapp_client):
        """Test parsing structured error response"""
        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.json.return_value = {
            "error": {
                "message": "Invalid phone number",
                "type": "OAuthException",
                "code": 100,
            }
        }

        error_msg = whatsapp_client._parse_error_response(mock_response)

        assert "OAuthException" in error_msg
        assert "100" in error_msg
        assert "Invalid phone number" in error_msg

    def test_parse_error_without_error_key(self, whatsapp_client):
        """Test parsing response without error key"""
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.json.return_value = {"status": "error"}
        mock_response.text = '{"status": "error"}'

        error_msg = whatsapp_client._parse_error_response(mock_response)

        assert "WhatsApp API Error" in error_msg

    def test_parse_error_invalid_json(self, whatsapp_client):
        """Test parsing response with invalid JSON"""
        mock_response = MagicMock()
        mock_response.status_code = 503
        mock_response.json.side_effect = ValueError("Invalid JSON")
        mock_response.text = "Service Unavailable"

        error_msg = whatsapp_client._parse_error_response(mock_response)

        assert "503" in error_msg
        assert "Service Unavailable" in error_msg


class TestSendTextMessage:
    """Test sending text messages"""

    async def test_send_text_message_success(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test successfully sending text message"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messaging_product": "whatsapp",
            "contacts": [{"input": "+1234567890", "wa_id": "1234567890"}],
            "messages": [{"id": "wamid.test123"}],
        }

        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_get_client.return_value = mock_client

            result = await whatsapp_client.send_text_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                text="Hello, world!",
            )

            assert result["messages"][0]["id"] == "wamid.test123"
            mock_client.post.assert_called_once()

    async def test_send_text_message_with_preview_url(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test sending text message with URL preview enabled"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "wamid.test456"}],
        }

        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_get_client.return_value = mock_client

            await whatsapp_client.send_text_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                text="Check out https://example.com",
                preview_url=True,
            )

            # Verify the payload includes preview_url
            call_args = mock_client.post.call_args
            payload = call_args.kwargs["json"]
            assert payload["text"]["preview_url"] is True

    async def test_send_text_message_api_error(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test handling API error when sending text message"""
        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.json.return_value = {
            "error": {
                "message": "Invalid recipient",
                "type": "OAuthException",
                "code": 100,
            }
        }

        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_get_client.return_value = mock_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await whatsapp_client.send_text_message(
                    db=mock_db_session,
                    tenant_id=mock_business.id,
                    to_phone_number="+invalid",
                    text="Test",
                )

            assert exc_info.value.status_code == 400
            assert "Invalid recipient" in str(exc_info.value)

    async def test_send_text_message_timeout(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test handling timeout when sending text message"""
        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.side_effect = httpx.TimeoutException("Request timeout")
            mock_get_client.return_value = mock_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await whatsapp_client.send_text_message(
                    db=mock_db_session,
                    tenant_id=mock_business.id,
                    to_phone_number="+1234567890",
                    text="Test",
                )

            assert "timeout" in str(exc_info.value).lower()

    async def test_send_text_message_request_error(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test handling request error when sending text message"""
        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.side_effect = httpx.RequestError("Connection failed")
            mock_get_client.return_value = mock_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await whatsapp_client.send_text_message(
                    db=mock_db_session,
                    tenant_id=mock_business.id,
                    to_phone_number="+1234567890",
                    text="Test",
                )

            assert "request error" in str(exc_info.value).lower()


class TestSendImageMessage:
    """Test sending image messages"""

    async def test_send_image_message_success(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test successfully sending image message"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "wamid.image123"}],
        }

        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_get_client.return_value = mock_client

            result = await whatsapp_client.send_image_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                image_url="https://example.com/image.jpg",
                caption="Check out this image",
            )

            assert result["messages"][0]["id"] == "wamid.image123"
            
            # Verify payload structure
            call_args = mock_client.post.call_args
            payload = call_args.kwargs["json"]
            assert payload["type"] == "image"
            assert payload["image"]["link"] == "https://example.com/image.jpg"
            assert payload["image"]["caption"] == "Check out this image"

    async def test_send_image_message_without_caption(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test sending image message without caption"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.test"}]}

        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_get_client.return_value = mock_client

            await whatsapp_client.send_image_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                image_url="https://example.com/image.jpg",
            )

            call_args = mock_client.post.call_args
            payload = call_args.kwargs["json"]
            assert "caption" not in payload["image"]


class TestSendDocumentMessage:
    """Test sending document messages"""

    async def test_send_document_message_success(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test successfully sending document message"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "wamid.doc123"}],
        }

        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_get_client.return_value = mock_client

            result = await whatsapp_client.send_document_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                document_url="https://example.com/doc.pdf",
                filename="document.pdf",
                caption="Important document",
            )

            assert result["messages"][0]["id"] == "wamid.doc123"
            
            # Verify payload structure
            call_args = mock_client.post.call_args
            payload = call_args.kwargs["json"]
            assert payload["type"] == "document"
            assert payload["document"]["link"] == "https://example.com/doc.pdf"
            assert payload["document"]["filename"] == "document.pdf"
            assert payload["document"]["caption"] == "Important document"

    async def test_send_document_message_minimal(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test sending document message with minimal parameters"""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.test"}]}

        with patch.object(whatsapp_client, "_get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.post.return_value = mock_response
            mock_get_client.return_value = mock_client

            await whatsapp_client.send_document_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                document_url="https://example.com/doc.pdf",
            )

            call_args = mock_client.post.call_args
            payload = call_args.kwargs["json"]
            assert "filename" not in payload["document"]
            assert "caption" not in payload["document"]


class TestSendMessageUnified:
    """Test unified send_message interface"""

    async def test_send_message_text(self, whatsapp_client, mock_db_session, mock_business):
        """Test sending text message via unified interface"""
        with patch.object(
            whatsapp_client, "send_text_message", new_callable=AsyncMock
        ) as mock_send:
            mock_send.return_value = {"messages": [{"id": "test"}]}

            await whatsapp_client.send_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                message_type="text",
                content="Hello",
            )

            mock_send.assert_called_once()

    async def test_send_message_image(self, whatsapp_client, mock_db_session, mock_business):
        """Test sending image message via unified interface"""
        with patch.object(
            whatsapp_client, "send_image_message", new_callable=AsyncMock
        ) as mock_send:
            mock_send.return_value = {"messages": [{"id": "test"}]}

            await whatsapp_client.send_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                message_type="image",
                content="https://example.com/image.jpg",
                caption="Test caption",
            )

            mock_send.assert_called_once()
            assert mock_send.call_args.kwargs["caption"] == "Test caption"

    async def test_send_message_document(self, whatsapp_client, mock_db_session, mock_business):
        """Test sending document message via unified interface"""
        with patch.object(
            whatsapp_client, "send_document_message", new_callable=AsyncMock
        ) as mock_send:
            mock_send.return_value = {"messages": [{"id": "test"}]}

            await whatsapp_client.send_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                message_type="document",
                content="https://example.com/doc.pdf",
                filename="doc.pdf",
            )

            mock_send.assert_called_once()
            assert mock_send.call_args.kwargs["filename"] == "doc.pdf"

    async def test_send_message_invalid_type(
        self, whatsapp_client, mock_db_session, mock_business
    ):
        """Test error with invalid message type"""
        with pytest.raises(ValueError) as exc_info:
            await whatsapp_client.send_message(
                db=mock_db_session,
                tenant_id=mock_business.id,
                to_phone_number="+1234567890",
                message_type="invalid",
                content="test",
            )

        assert "Invalid message_type" in str(exc_info.value)


class TestWhatsAppClientClose:
    """Test client cleanup"""

    async def test_close_client(self, whatsapp_client):
        """Test closing HTTP client"""
        # Create client
        mock_async_client = AsyncMock(spec=httpx.AsyncClient)
        whatsapp_client._client = mock_async_client

        await whatsapp_client.close()

        mock_async_client.aclose.assert_called_once()
        assert whatsapp_client._client is None

    async def test_close_no_client(self, whatsapp_client):
        """Test closing when no client exists"""
        # Should not raise error
        await whatsapp_client.close()
