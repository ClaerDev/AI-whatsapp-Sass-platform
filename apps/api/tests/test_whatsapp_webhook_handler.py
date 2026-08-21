"""Unit tests for WhatsApp webhook handler service"""

import hmac
import hashlib
import json
import pytest
from uuid import uuid4

from app.services.whatsapp.webhook_handler import (
    WhatsAppWebhookHandler,
    WebhookVerificationError,
    WebhookParsingError,
    TenantMappingError,
)
from app.models.business import Business
from app.models.conversation import Conversation
from app.models.message import Message


# Sample webhook payloads for testing

def create_text_message_webhook(
    customer_phone: str = "+1234567890",
    business_phone: str = "+0987654321",
    message_id: str = "wamid.test123",
    text_body: str = "Hello, I need help"
) -> dict:
    """Create a sample text message webhook payload"""
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "123456789",
                "changes": [
                    {
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": business_phone,
                                "phone_number_id": "987654321",
                            },
                            "contacts": [
                                {
                                    "profile": {"name": "Test Customer"},
                                    "wa_id": customer_phone,
                                }
                            ],
                            "messages": [
                                {
                                    "from": customer_phone,
                                    "id": message_id,
                                    "timestamp": "1234567890",
                                    "type": "text",
                                    "text": {"body": text_body},
                                }
                            ],
                        },
                        "field": "messages",
                    }
                ],
            }
        ],
    }


def create_image_message_webhook(
    customer_phone: str = "+1234567890",
    business_phone: str = "+0987654321",
    message_id: str = "wamid.test123",
    caption: str = "Check this image"
) -> dict:
    """Create a sample image message webhook payload"""
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "123456789",
                "changes": [
                    {
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": business_phone,
                                "phone_number_id": "987654321",
                            },
                            "messages": [
                                {
                                    "from": customer_phone,
                                    "id": message_id,
                                    "timestamp": "1234567890",
                                    "type": "image",
                                    "image": {
                                        "caption": caption,
                                        "mime_type": "image/jpeg",
                                        "sha256": "abc123sha",
                                        "id": "media123",
                                    },
                                }
                            ],
                        },
                        "field": "messages",
                    }
                ],
            }
        ],
    }


def create_document_message_webhook(
    customer_phone: str = "+1234567890",
    business_phone: str = "+0987654321",
    message_id: str = "wamid.test123",
    filename: str = "contract.pdf",
    caption: str = "Please review"
) -> dict:
    """Create a sample document message webhook payload"""
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "123456789",
                "changes": [
                    {
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": business_phone,
                                "phone_number_id": "987654321",
                            },
                            "messages": [
                                {
                                    "from": customer_phone,
                                    "id": message_id,
                                    "timestamp": "1234567890",
                                    "type": "document",
                                    "document": {
                                        "caption": caption,
                                        "filename": filename,
                                        "mime_type": "application/pdf",
                                        "sha256": "def456sha",
                                        "id": "media456",
                                    },
                                }
                            ],
                        },
                        "field": "messages",
                    }
                ],
            }
        ],
    }


def create_status_update_webhook() -> dict:
    """Create a sample status update webhook payload"""
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "123456789",
                "changes": [
                    {
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "+0987654321",
                                "phone_number_id": "987654321",
                            },
                            "statuses": [
                                {
                                    "id": "wamid.test123",
                                    "status": "delivered",
                                    "timestamp": "1234567890",
                                    "recipient_id": "+1234567890",
                                }
                            ],
                        },
                        "field": "messages",
                    }
                ],
            }
        ],
    }


class TestWebhookSignatureVerification:
    """Test webhook signature verification"""

    def test_verify_valid_signature(self, monkeypatch):
        """Test that valid signatures are accepted"""
        monkeypatch.setenv("WHATSAPP_APP_SECRET", "test_secret_key")
        from app.core.config import Settings
        settings = Settings()
        
        payload = b'{"test": "data"}'
        expected_signature = hmac.new(
            key=b"test_secret_key",
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()

        is_valid = WhatsAppWebhookHandler.verify_webhook_signature(
            payload, f"sha256={expected_signature}"
        )
        assert is_valid is True

    def test_verify_signature_without_prefix(self, monkeypatch):
        """Test signature verification without sha256= prefix"""
        monkeypatch.setenv("WHATSAPP_APP_SECRET", "test_secret_key")
        from app.core.config import Settings
        settings = Settings()
        
        payload = b'{"test": "data"}'
        expected_signature = hmac.new(
            key=b"test_secret_key",
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()

        is_valid = WhatsAppWebhookHandler.verify_webhook_signature(
            payload, expected_signature
        )
        assert is_valid is True

    def test_verify_invalid_signature(self, monkeypatch):
        """Test that invalid signatures are rejected"""
        monkeypatch.setenv("WHATSAPP_APP_SECRET", "test_secret_key")
        from app.core.config import Settings
        settings = Settings()
        
        payload = b'{"test": "data"}'
        invalid_signature = "sha256=invalid_signature_hash"

        is_valid = WhatsAppWebhookHandler.verify_webhook_signature(
            payload, invalid_signature
        )
        assert is_valid is False

    def test_verify_missing_signature(self, monkeypatch):
        """Test that missing signatures are rejected"""
        monkeypatch.setenv("WHATSAPP_APP_SECRET", "test_secret_key")
        from app.core.config import Settings
        settings = Settings()
        
        payload = b'{"test": "data"}'
        is_valid = WhatsAppWebhookHandler.verify_webhook_signature(payload, "")
        assert is_valid is False

    def test_verify_signature_no_secret_configured(self, monkeypatch):
        """Test that verification is skipped when no secret is configured"""
        monkeypatch.setenv("WHATSAPP_APP_SECRET", "")
        from app.core.config import Settings
        settings = Settings()
        
        payload = b'{"test": "data"}'
        # Should return True with warning when no secret configured (dev mode)
        is_valid = WhatsAppWebhookHandler.verify_webhook_signature(
            payload, "any_signature"
        )
        assert is_valid is True


class TestWebhookParsing:
    """Test webhook payload parsing"""

    def test_parse_text_message(self, db_session):
        """Test parsing a text message webhook"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_text_message_webhook(
            customer_phone="+1234567890",
            business_phone="+0987654321",
            message_id="wamid.test123",
            text_body="Hello, I need help with my appointment"
        )

        result = handler.parse_message_from_webhook(webhook_data)

        assert result is not None
        assert result["customer_phone"] == "+1234567890"
        assert result["business_phone"] == "+0987654321"
        assert result["message_type"] == "text"
        assert result["content"] == "Hello, I need help with my appointment"
        assert result["whatsapp_message_id"] == "wamid.test123"
        assert result["metadata"]["text_type"] == "plain"

    def test_parse_image_message(self, db_session):
        """Test parsing an image message webhook"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_image_message_webhook(
            customer_phone="+1234567890",
            business_phone="+0987654321",
            message_id="wamid.img123",
            caption="Look at this"
        )

        result = handler.parse_message_from_webhook(webhook_data)

        assert result is not None
        assert result["customer_phone"] == "+1234567890"
        assert result["business_phone"] == "+0987654321"
        assert result["message_type"] == "image"
        assert result["content"] == "Look at this"
        assert result["whatsapp_message_id"] == "wamid.img123"
        assert result["metadata"]["media_id"] == "media123"
        assert result["metadata"]["mime_type"] == "image/jpeg"

    def test_parse_document_message(self, db_session):
        """Test parsing a document message webhook"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_document_message_webhook(
            customer_phone="+1234567890",
            business_phone="+0987654321",
            message_id="wamid.doc123",
            filename="invoice.pdf",
            caption="Payment invoice"
        )

        result = handler.parse_message_from_webhook(webhook_data)

        assert result is not None
        assert result["customer_phone"] == "+1234567890"
        assert result["message_type"] == "document"
        assert "invoice.pdf" in result["content"]
        assert "Payment invoice" in result["content"]
        assert result["metadata"]["filename"] == "invoice.pdf"
        assert result["metadata"]["mime_type"] == "application/pdf"

    def test_parse_empty_webhook(self, db_session):
        """Test parsing an empty webhook payload"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = {"entry": []}

        result = handler.parse_message_from_webhook(webhook_data)
        assert result is None

    def test_parse_webhook_without_messages(self, db_session):
        """Test parsing webhook without messages"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {
                                    "display_phone_number": "+0987654321"
                                }
                            }
                        }
                    ]
                }
            ]
        }

        result = handler.parse_message_from_webhook(webhook_data)
        assert result is None


@pytest.mark.asyncio
class TestTenantMapping:
    """Test mapping business phone numbers to tenant_id"""

    async def test_get_tenant_id_by_business_phone(self, db_session):
        """Test successful tenant lookup by phone number"""
        # Create test business
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+0987654321",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)

        handler = WhatsAppWebhookHandler(db_session)
        tenant_id = await handler.get_tenant_id_by_business_phone("+0987654321")

        assert tenant_id == business.id

    async def test_get_tenant_id_phone_not_found(self, db_session):
        """Test tenant lookup with non-existent phone number"""
        handler = WhatsAppWebhookHandler(db_session)
        tenant_id = await handler.get_tenant_id_by_business_phone("+9999999999")

        assert tenant_id is None


@pytest.mark.asyncio
class TestIncomingMessageProcessing:
    """Test complete incoming message processing workflow"""

    async def test_process_text_message_new_conversation(self, db_session):
        """Test processing text message creates new conversation"""
        # Create test business
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+0987654321",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)

        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_text_message_webhook(
            customer_phone="+1234567890",
            business_phone="+0987654321",
            message_id="wamid.test123",
            text_body="I need an appointment"
        )

        result = await handler.process_incoming_message(webhook_data)

        assert result is not None
        assert result["success"] is True
        assert result["tenant_id"] == business.id
        assert result["customer_phone"] == "+1234567890"
        assert result["message_type"] == "text"
        assert result["conversation_id"] is not None
        assert result["message_id"] is not None

        # Verify conversation was created
        conversation = await db_session.get(Conversation, result["conversation_id"])
        assert conversation is not None
        assert conversation.tenant_id == business.id
        assert conversation.customer_phone_number == "+1234567890"
        assert conversation.status == "active"

        # Verify message was stored
        message = await db_session.get(Message, result["message_id"])
        assert message is not None
        assert message.conversation_id == result["conversation_id"]
        assert message.sender_type == "customer"
        assert message.content == "I need an appointment"
        assert message.message_type == "text"
        assert message.whatsapp_message_id == "wamid.test123"

    async def test_process_message_existing_conversation(self, db_session):
        """Test processing message uses existing conversation"""
        # Create test business
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+0987654321",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)

        # Create existing conversation
        conversation = Conversation(
            tenant_id=business.id,
            customer_phone_number="+1234567890",
            status="active",
        )
        db_session.add(conversation)
        await db_session.commit()
        await db_session.refresh(conversation)

        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_text_message_webhook(
            customer_phone="+1234567890",
            business_phone="+0987654321",
            message_id="wamid.test456",
            text_body="Follow-up message"
        )

        result = await handler.process_incoming_message(webhook_data)

        assert result is not None
        assert result["success"] is True
        assert result["conversation_id"] == conversation.id  # Same conversation

    async def test_process_image_message(self, db_session):
        """Test processing image message"""
        # Create test business
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+0987654321",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)

        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_image_message_webhook(
            customer_phone="+1234567890",
            business_phone="+0987654321",
            message_id="wamid.img999",
            caption="My problem"
        )

        result = await handler.process_incoming_message(webhook_data)

        assert result is not None
        assert result["success"] is True
        assert result["message_type"] == "image"

        # Verify message metadata
        message = await db_session.get(Message, result["message_id"])
        assert message.message_type == "image"
        assert message.extra_metadata["media_id"] == "media123"
        assert message.extra_metadata["mime_type"] == "image/jpeg"

    async def test_process_message_unknown_business(self, db_session):
        """Test processing message for unknown business raises error"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_text_message_webhook(
            customer_phone="+1234567890",
            business_phone="+9999999999",  # Unknown business
            message_id="wamid.test999",
            text_body="Test message"
        )

        with pytest.raises(TenantMappingError):
            await handler.process_incoming_message(webhook_data)

    async def test_process_message_empty_webhook(self, db_session):
        """Test processing empty webhook returns None"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = {"entry": []}

        result = await handler.process_incoming_message(webhook_data)
        assert result is None


@pytest.mark.asyncio
class TestWebhookEventHandling:
    """Test complete webhook event handling"""

    async def test_handle_message_event(self, db_session):
        """Test handling a message webhook event"""
        # Create test business
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+0987654321",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)

        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_text_message_webhook(
            customer_phone="+1234567890",
            business_phone="+0987654321",
            message_id="wamid.event123",
            text_body="Event test"
        )

        result = await handler.handle_webhook_event(webhook_data)

        assert result["event_type"] == "message"
        assert result["processed"] is True
        assert result["result"] is not None

    async def test_handle_status_event(self, db_session):
        """Test handling a status update webhook event"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = create_status_update_webhook()

        result = await handler.handle_webhook_event(webhook_data)

        assert result["event_type"] == "status"
        assert result["processed"] is True

    async def test_handle_empty_webhook_event(self, db_session):
        """Test handling empty webhook event"""
        handler = WhatsAppWebhookHandler(db_session)
        webhook_data = {"entry": []}

        result = await handler.handle_webhook_event(webhook_data)

        assert result["event_type"] == "unknown"
        assert result["processed"] is False

