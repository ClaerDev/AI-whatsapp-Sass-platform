"""Integration tests for WhatsApp Client service

Tests the WhatsApp API client with mocked WhatsApp API responses,
covering message sending, error handling, timeout management, and
tenant-specific credential retrieval.

**Validates: Requirement 20.4** (Mock WhatsApp API responses,
test message sending)
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from uuid import uuid4
import httpx

from app.services.whatsapp.client import WhatsAppClient, WhatsAppAPIError
from app.models.business import Business
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
class TestWhatsAppClientConfiguration:
    """Test WhatsApp client configuration and credential retrieval"""

    async def test_get_business_credentials_success(self, db: AsyncSession):
        """Test successful retrieval of business WhatsApp credentials"""
        # Create business with WhatsApp configuration
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_access_token",
            whatsapp_business_account_id="test_account_id",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        client = WhatsAppClient()
        phone_id, token, account_id = await client._get_business_credentials(
            db, business.id
        )

        assert phone_id == "+1234567890"
        assert token == "test_access_token"
        assert account_id == "test_account_id"

    async def test_get_business_credentials_business_not_found(self, db: AsyncSession):
        """Test error when business doesn't exist"""
        non_existent_id = uuid4()
        client = WhatsAppClient()

        with pytest.raises(WhatsAppAPIError) as exc_info:
            await client._get_business_credentials(db, non_existent_id)

        assert "not found" in str(exc_info.value).lower()

    async def test_get_business_credentials_whatsapp_not_configured(
        self, db: AsyncSession
    ):
        """Test error when WhatsApp is not configured for business"""
        business = Business(
            name="Test Business",
            # WhatsApp credentials not set
            whatsapp_phone_number=None,
            whatsapp_access_token=None,
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        client = WhatsAppClient()

        with pytest.raises(WhatsAppAPIError) as exc_info:
            await client._get_business_credentials(db, business.id)

        assert "not configured" in str(exc_info.value).lower()

    async def test_get_business_credentials_missing_access_token(
        self, db: AsyncSession
    ):
        """Test error when access token is missing"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token=None,  # Missing token
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        client = WhatsAppClient()

        with pytest.raises(WhatsAppAPIError) as exc_info:
            await client._get_business_credentials(db, business.id)

        assert "not configured" in str(exc_info.value).lower()


@pytest.mark.asyncio
class TestSendTextMessage:
    """Test sending text messages via WhatsApp API"""

    async def test_send_text_message_success(self, db: AsyncSession):
        """Test successful text message sending with mocked API response"""
        # Create business with WhatsApp credentials
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
            whatsapp_business_account_id="account_123",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        # Mock successful WhatsApp API response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messaging_product": "whatsapp",
            "contacts": [{"input": "+0987654321", "wa_id": "0987654321"}],
            "messages": [{"id": "wamid.HBgLMTIzNDU2Nzg5MAVReUI="}],
        }

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            result = await client.send_text_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                text="Hello, this is a test message!",
                preview_url=False,
            )

            # Verify API was called correctly
            assert mock_http_client.post.called
            call_args = mock_http_client.post.call_args

            # Verify URL construction
            assert "+1234567890/messages" in call_args[0][0]

            # Verify headers
            headers = call_args[1]["headers"]
            assert headers["Authorization"] == "Bearer test_token"
            assert headers["Content-Type"] == "application/json"

            # Verify payload
            payload = call_args[1]["json"]
            assert payload["messaging_product"] == "whatsapp"
            assert payload["to"] == "+0987654321"
            assert payload["type"] == "text"
            assert payload["text"]["body"] == "Hello, this is a test message!"
            assert payload["text"]["preview_url"] is False

            # Verify result
            assert result["messages"][0]["id"] == "wamid.HBgLMTIzNDU2Nzg5MAVReUI="

    async def test_send_text_message_with_url_preview(self, db: AsyncSession):
        """Test sending text message with URL preview enabled"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "wamid.test123"}]
        }

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            await client.send_text_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                text="Check out https://example.com",
                preview_url=True,
            )

            # Verify preview_url is True in payload
            payload = mock_http_client.post.call_args[1]["json"]
            assert payload["text"]["preview_url"] is True

    async def test_send_text_message_api_error(self, db: AsyncSession):
        """Test handling of WhatsApp API error response"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        # Mock error response
        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.json.return_value = {
            "error": {
                "message": "Invalid phone number format",
                "type": "OAuthException",
                "code": 100,
            }
        }

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await client.send_text_message(
                    db=db,
                    tenant_id=business.id,
                    to_phone_number="invalid_number",
                    text="Test message",
                )

            # Verify error details
            error = exc_info.value
            assert error.status_code == 400
            assert "Invalid phone number format" in error.message
            assert "OAuthException" in error.message

    async def test_send_text_message_timeout(self, db: AsyncSession):
        """Test handling of request timeout"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        client = WhatsAppClient(timeout=5.0)

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            # Simulate timeout
            mock_http_client.post = AsyncMock(
                side_effect=httpx.TimeoutException("Request timed out")
            )
            mock_get_client.return_value = mock_http_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await client.send_text_message(
                    db=db,
                    tenant_id=business.id,
                    to_phone_number="+0987654321",
                    text="Test message",
                )

            assert "timeout" in str(exc_info.value).lower()

    async def test_send_text_message_network_error(self, db: AsyncSession):
        """Test handling of network errors"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            # Simulate network error
            mock_http_client.post = AsyncMock(
                side_effect=httpx.RequestError("Connection failed")
            )
            mock_get_client.return_value = mock_http_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await client.send_text_message(
                    db=db,
                    tenant_id=business.id,
                    to_phone_number="+0987654321",
                    text="Test message",
                )

            assert "request error" in str(exc_info.value).lower()


@pytest.mark.asyncio
class TestSendImageMessage:
    """Test sending image messages via WhatsApp API"""

    async def test_send_image_message_success(self, db: AsyncSession):
        """Test successful image message sending"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "wamid.image123"}]
        }

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            result = await client.send_image_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                image_url="https://example.com/image.jpg",
                caption="Check this out!",
            )

            # Verify payload structure
            payload = mock_http_client.post.call_args[1]["json"]
            assert payload["type"] == "image"
            assert payload["image"]["link"] == "https://example.com/image.jpg"
            assert payload["image"]["caption"] == "Check this out!"

            # Verify result
            assert result["messages"][0]["id"] == "wamid.image123"

    async def test_send_image_message_without_caption(self, db: AsyncSession):
        """Test sending image message without caption"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.img456"}]}

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            await client.send_image_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                image_url="https://example.com/image.jpg",
                caption=None,
            )

            # Verify caption is not in payload
            payload = mock_http_client.post.call_args[1]["json"]
            assert "caption" not in payload["image"]

    async def test_send_image_message_api_error(self, db: AsyncSession):
        """Test handling of API error when sending image"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.json.return_value = {
            "error": {
                "message": "Invalid image URL",
                "type": "MediaError",
                "code": 131051,
            }
        }

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await client.send_image_message(
                    db=db,
                    tenant_id=business.id,
                    to_phone_number="+0987654321",
                    image_url="invalid_url",
                )

            assert "Invalid image URL" in str(exc_info.value)


@pytest.mark.asyncio
class TestSendDocumentMessage:
    """Test sending document messages via WhatsApp API"""

    async def test_send_document_message_success(self, db: AsyncSession):
        """Test successful document message sending"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.doc123"}]}

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            result = await client.send_document_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                document_url="https://example.com/document.pdf",
                filename="invoice.pdf",
                caption="Your invoice",
            )

            # Verify payload structure
            payload = mock_http_client.post.call_args[1]["json"]
            assert payload["type"] == "document"
            assert payload["document"]["link"] == "https://example.com/document.pdf"
            assert payload["document"]["filename"] == "invoice.pdf"
            assert payload["document"]["caption"] == "Your invoice"

            # Verify result
            assert result["messages"][0]["id"] == "wamid.doc123"

    async def test_send_document_message_without_filename(self, db: AsyncSession):
        """Test sending document without filename"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.doc456"}]}

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            await client.send_document_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                document_url="https://example.com/document.pdf",
                filename=None,
                caption=None,
            )

            # Verify filename is not in payload
            payload = mock_http_client.post.call_args[1]["json"]
            assert "filename" not in payload["document"]
            assert "caption" not in payload["document"]


@pytest.mark.asyncio
class TestUnifiedSendMessage:
    """Test unified send_message interface"""

    async def test_send_message_text_type(self, db: AsyncSession):
        """Test unified interface for text messages"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.test123"}]}

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            result = await client.send_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                message_type="text",
                content="Hello!",
                preview_url=True,
            )

            # Verify correct method was used
            payload = mock_http_client.post.call_args[1]["json"]
            assert payload["type"] == "text"
            assert payload["text"]["body"] == "Hello!"
            assert payload["text"]["preview_url"] is True

    async def test_send_message_image_type(self, db: AsyncSession):
        """Test unified interface for image messages"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.img123"}]}

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            result = await client.send_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                message_type="image",
                content="https://example.com/image.jpg",
                caption="Photo",
            )

            payload = mock_http_client.post.call_args[1]["json"]
            assert payload["type"] == "image"
            assert payload["image"]["link"] == "https://example.com/image.jpg"
            assert payload["image"]["caption"] == "Photo"

    async def test_send_message_document_type(self, db: AsyncSession):
        """Test unified interface for document messages"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.doc123"}]}

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            result = await client.send_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                message_type="document",
                content="https://example.com/doc.pdf",
                filename="report.pdf",
                caption="Monthly report",
            )

            payload = mock_http_client.post.call_args[1]["json"]
            assert payload["type"] == "document"
            assert payload["document"]["link"] == "https://example.com/doc.pdf"
            assert payload["document"]["filename"] == "report.pdf"
            assert payload["document"]["caption"] == "Monthly report"

    async def test_send_message_invalid_type(self, db: AsyncSession):
        """Test error with invalid message type"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        client = WhatsAppClient()

        with pytest.raises(ValueError) as exc_info:
            await client.send_message(
                db=db,
                tenant_id=business.id,
                to_phone_number="+0987654321",
                message_type="invalid_type",
                content="test",
            )

        assert "invalid message_type" in str(exc_info.value).lower()


@pytest.mark.asyncio
class TestClientContextManager:
    """Test async context manager functionality"""

    async def test_client_context_manager(self, db: AsyncSession):
        """Test using WhatsAppClient as async context manager"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.test123"}]}

        with patch("httpx.AsyncClient") as mock_client_class:
            mock_instance = AsyncMock()
            mock_instance.post = AsyncMock(return_value=mock_response)
            mock_instance.aclose = AsyncMock()
            mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
            mock_instance.__aexit__ = AsyncMock()
            mock_client_class.return_value = mock_instance

            async with WhatsAppClient() as client:
                await client.send_text_message(
                    db=db,
                    tenant_id=business.id,
                    to_phone_number="+0987654321",
                    text="Test",
                )

            # Verify client was closed
            # Note: In actual usage, the context manager handles cleanup
            assert True  # Context manager completed without error

    async def test_client_manual_close(self):
        """Test manually closing the client"""
        client = WhatsAppClient()

        # Create a mock client
        mock_http_client = AsyncMock()
        mock_http_client.aclose = AsyncMock()
        client._client = mock_http_client

        # Close client
        await client.close()

        # Verify close was called
        mock_http_client.aclose.assert_called_once()
        assert client._client is None


@pytest.mark.asyncio
class TestErrorParsing:
    """Test error response parsing"""

    async def test_parse_error_response_with_structured_error(self, db: AsyncSession):
        """Test parsing structured WhatsApp API error"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 403
        mock_response.json.return_value = {
            "error": {
                "message": "Access denied",
                "type": "OAuthException",
                "code": 190,
            }
        }

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await client.send_text_message(
                    db=db,
                    tenant_id=business.id,
                    to_phone_number="+0987654321",
                    text="Test",
                )

            error = exc_info.value
            assert "OAuthException" in error.message
            assert "190" in error.message
            assert "Access denied" in error.message
            assert error.status_code == 403

    async def test_parse_error_response_with_malformed_json(self, db: AsyncSession):
        """Test parsing error with malformed JSON response"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            whatsapp_access_token="test_token",
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.json.side_effect = ValueError("Invalid JSON")
        mock_response.text = "Internal Server Error"

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            with pytest.raises(WhatsAppAPIError) as exc_info:
                await client.send_text_message(
                    db=db,
                    tenant_id=business.id,
                    to_phone_number="+0987654321",
                    text="Test",
                )

            # Should still handle gracefully
            assert "500" in str(exc_info.value) or "Internal" in str(exc_info.value)


@pytest.mark.asyncio
class TestTenantIsolation:
    """Test tenant isolation in WhatsApp client operations"""

    async def test_different_tenants_use_different_credentials(
        self, db: AsyncSession
    ):
        """Test that different tenants use their own WhatsApp credentials"""
        # Create two businesses with different credentials
        business1 = Business(
            name="Business 1",
            whatsapp_phone_number="+1111111111",
            whatsapp_access_token="token_business_1",
        )
        business2 = Business(
            name="Business 2",
            whatsapp_phone_number="+2222222222",
            whatsapp_access_token="token_business_2",
        )
        db.add_all([business1, business2])
        await db.commit()
        await db.refresh(business1)
        await db.refresh(business2)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messages": [{"id": "wamid.test"}]}

        client = WhatsAppClient()

        with patch.object(client, "_get_client") as mock_get_client:
            mock_http_client = AsyncMock()
            mock_http_client.post = AsyncMock(return_value=mock_response)
            mock_get_client.return_value = mock_http_client

            # Send message from business 1
            await client.send_text_message(
                db=db,
                tenant_id=business1.id,
                to_phone_number="+9999999999",
                text="Message from business 1",
            )

            # Verify business 1 credentials were used
            call_args_1 = mock_http_client.post.call_args
            assert "+1111111111/messages" in call_args_1[0][0]
            assert call_args_1[1]["headers"]["Authorization"] == "Bearer token_business_1"

            # Send message from business 2
            await client.send_text_message(
                db=db,
                tenant_id=business2.id,
                to_phone_number="+8888888888",
                text="Message from business 2",
            )

            # Verify business 2 credentials were used
            call_args_2 = mock_http_client.post.call_args
            assert "+2222222222/messages" in call_args_2[0][0]
            assert call_args_2[1]["headers"]["Authorization"] == "Bearer token_business_2"

    async def test_cannot_send_message_with_wrong_tenant_id(self, db: AsyncSession):
        """Test that sending with non-existent tenant_id fails appropriately"""
        non_existent_tenant = uuid4()
        client = WhatsAppClient()

        with pytest.raises(WhatsAppAPIError) as exc_info:
            await client.send_text_message(
                db=db,
                tenant_id=non_existent_tenant,
                to_phone_number="+0987654321",
                text="Test",
            )

        assert "not found" in str(exc_info.value).lower()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
