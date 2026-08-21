"""Integration tests for WhatsApp webhook API endpoints"""

import hmac
import hashlib
import json
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.business import Business
from app.models.conversation import Conversation
from app.models.message import Message


@pytest.mark.asyncio
class TestWhatsAppWebhookVerification:
    """Test GET /api/v1/webhooks/whatsapp for WhatsApp webhook verification"""

    async def test_successful_webhook_verification(self, client: AsyncClient):
        """Test successful webhook verification with correct token"""
        params = {
            "hub.mode": "subscribe",
            "hub.verify_token": settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN,
            "hub.challenge": "1234567890",
        }

        response = await client.get("/api/v1/webhooks/whatsapp", params=params)

        assert response.status_code == 200
        # WhatsApp expects the challenge value back
        assert response.json() == 1234567890

    async def test_verification_with_string_challenge(self, client: AsyncClient):
        """Test verification with non-numeric challenge string"""
        params = {
            "hub.mode": "subscribe",
            "hub.verify_token": settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN,
            "hub.challenge": "test_challenge_string",
        }

        response = await client.get("/api/v1/webhooks/whatsapp", params=params)

        assert response.status_code == 200
        assert response.json() == "test_challenge_string"

    async def test_verification_fails_with_wrong_token(self, client: AsyncClient):
        """Test that verification fails with incorrect verify token"""
        params = {
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong_token",
            "hub.challenge": "1234567890",
        }

        response = await client.get("/api/v1/webhooks/whatsapp", params=params)

        assert response.status_code == 403
        assert "verification failed" in response.json()["detail"].lower()

    async def test_verification_fails_with_wrong_mode(self, client: AsyncClient):
        """Test that verification fails with incorrect mode"""
        params = {
            "hub.mode": "unsubscribe",  # Should be "subscribe"
            "hub.verify_token": settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN,
            "hub.challenge": "1234567890",
        }

        response = await client.get("/api/v1/webhooks/whatsapp", params=params)

        assert response.status_code == 403

    async def test_verification_without_verify_token_configured(self, client: AsyncClient):
        """Test behavior when WHATSAPP_WEBHOOK_VERIFY_TOKEN is not configured"""
        original_token = settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN
        settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN = ""

        try:
            params = {
                "hub.mode": "subscribe",
                "hub.verify_token": "any_token",
                "hub.challenge": "1234567890",
            }

            response = await client.get("/api/v1/webhooks/whatsapp", params=params)

            assert response.status_code == 500
            assert "not configured" in response.json()["detail"].lower()
        finally:
            settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN = original_token


@pytest.mark.asyncio
class TestWhatsAppWebhookMessageReception:
    """Test POST /api/v1/webhooks/whatsapp for receiving messages"""

    def create_webhook_signature(self, payload: bytes) -> str:
        """Create HMAC-SHA256 signature for webhook payload"""
        if not settings.WHATSAPP_APP_SECRET:
            return ""

        signature = hmac.new(
            key=settings.WHATSAPP_APP_SECRET.encode("utf-8"),
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()

        return f"sha256={signature}"

    def create_text_message_webhook(
        self, business_phone: str, customer_phone: str, message_text: str
    ) -> dict:
        """Create a sample WhatsApp text message webhook payload"""
        return {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "WHATSAPP_BUSINESS_ACCOUNT_ID",
                    "changes": [
                        {
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {
                                    "display_phone_number": business_phone,
                                    "phone_number_id": "PHONE_NUMBER_ID",
                                },
                                "contacts": [
                                    {
                                        "profile": {"name": "Customer Name"},
                                        "wa_id": customer_phone,
                                    }
                                ],
                                "messages": [
                                    {
                                        "from": customer_phone,
                                        "id": "wamid.test123",
                                        "timestamp": "1234567890",
                                        "text": {"body": message_text},
                                        "type": "text",
                                    }
                                ],
                            },
                            "field": "messages",
                        }
                    ],
                }
            ],
        }

    async def test_successful_message_reception(
        self, client: AsyncClient, db: AsyncSession
    ):
        """Test successful reception and processing of WhatsApp message"""
        # Create a test business with WhatsApp phone
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            ai_configuration={},
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        # Create webhook payload
        webhook_data = self.create_text_message_webhook(
            business_phone="+1234567890",
            customer_phone="+9876543210",
            message_text="Hello, I need help!",
        )

        # Create signature
        payload_bytes = json.dumps(webhook_data).encode("utf-8")
        signature = self.create_webhook_signature(payload_bytes)

        # Send webhook request
        response = await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data,
            headers={"X-Hub-Signature-256": signature},
        )

        assert response.status_code == 200
        assert response.json()["status"] == "ok"

        # Verify conversation was created
        from sqlalchemy import select

        result = await db.execute(
            select(Conversation).where(
                Conversation.tenant_id == business.id,
                Conversation.customer_phone_number == "+9876543210",
            )
        )
        conversation = result.scalar_one_or_none()
        assert conversation is not None
        assert conversation.status == "active"

        # Verify message was stored
        result = await db.execute(
            select(Message).where(Message.conversation_id == conversation.id)
        )
        message = result.scalar_one_or_none()
        assert message is not None
        assert message.content == "Hello, I need help!"
        assert message.sender_type == "customer"
        assert message.message_type == "text"

    async def test_message_reception_without_signature(self, client: AsyncClient):
        """Test that message reception fails without signature"""
        webhook_data = self.create_text_message_webhook(
            business_phone="+1234567890",
            customer_phone="+9876543210",
            message_text="Test message",
        )

        response = await client.post("/api/v1/webhooks/whatsapp", json=webhook_data)

        assert response.status_code == 401
        assert "signature" in response.json()["detail"].lower()

    async def test_message_reception_with_invalid_signature(
        self, client: AsyncClient
    ):
        """Test that message reception fails with invalid signature"""
        webhook_data = self.create_text_message_webhook(
            business_phone="+1234567890",
            customer_phone="+9876543210",
            message_text="Test message",
        )

        response = await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data,
            headers={"X-Hub-Signature-256": "sha256=invalidsignature123"},
        )

        assert response.status_code == 401
        assert "signature" in response.json()["detail"].lower()

    async def test_message_reception_with_invalid_json(self, client: AsyncClient):
        """Test that message reception fails with invalid JSON payload"""
        invalid_payload = b"not valid json"
        signature = self.create_webhook_signature(invalid_payload)

        response = await client.post(
            "/api/v1/webhooks/whatsapp",
            content=invalid_payload,
            headers={
                "X-Hub-Signature-256": signature,
                "Content-Type": "application/json",
            },
        )

        assert response.status_code == 400
        assert "json" in response.json()["detail"].lower()

    async def test_message_for_unconfigured_business(
        self, client: AsyncClient, db: AsyncSession
    ):
        """Test message reception for business phone not configured in system"""
        # Don't create a business for this phone number
        webhook_data = self.create_text_message_webhook(
            business_phone="+9999999999",  # Not configured
            customer_phone="+9876543210",
            message_text="Test message",
        )

        payload_bytes = json.dumps(webhook_data).encode("utf-8")
        signature = self.create_webhook_signature(payload_bytes)

        response = await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data,
            headers={"X-Hub-Signature-256": signature},
        )

        # Should return 200 OK to avoid WhatsApp retries, but with warning
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert "warning" in response.json()

    async def test_message_creates_new_conversation(
        self, client: AsyncClient, db: AsyncSession
    ):
        """Test that first message from customer creates new conversation"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            ai_configuration={},
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        webhook_data = self.create_text_message_webhook(
            business_phone="+1234567890",
            customer_phone="+1111111111",
            message_text="First message",
        )

        payload_bytes = json.dumps(webhook_data).encode("utf-8")
        signature = self.create_webhook_signature(payload_bytes)

        response = await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data,
            headers={"X-Hub-Signature-256": signature},
        )

        assert response.status_code == 200

        # Verify conversation was created
        from sqlalchemy import select

        result = await db.execute(
            select(Conversation).where(
                Conversation.tenant_id == business.id,
                Conversation.customer_phone_number == "+1111111111",
            )
        )
        conversations = result.scalars().all()
        assert len(conversations) == 1

    async def test_message_reuses_existing_conversation(
        self, client: AsyncClient, db: AsyncSession
    ):
        """Test that subsequent messages from same customer reuse conversation"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            ai_configuration={},
        )
        db.add(business)
        await db.commit()
        await db.refresh(business)

        # Send first message
        webhook_data_1 = self.create_text_message_webhook(
            business_phone="+1234567890",
            customer_phone="+2222222222",
            message_text="First message",
        )

        payload_bytes_1 = json.dumps(webhook_data_1).encode("utf-8")
        signature_1 = self.create_webhook_signature(payload_bytes_1)

        await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data_1,
            headers={"X-Hub-Signature-256": signature_1},
        )

        # Send second message from same customer
        webhook_data_2 = self.create_text_message_webhook(
            business_phone="+1234567890",
            customer_phone="+2222222222",
            message_text="Second message",
        )

        payload_bytes_2 = json.dumps(webhook_data_2).encode("utf-8")
        signature_2 = self.create_webhook_signature(payload_bytes_2)

        await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data_2,
            headers={"X-Hub-Signature-256": signature_2},
        )

        # Verify only one conversation exists
        from sqlalchemy import select

        result = await db.execute(
            select(Conversation).where(
                Conversation.tenant_id == business.id,
                Conversation.customer_phone_number == "+2222222222",
            )
        )
        conversations = result.scalars().all()
        assert len(conversations) == 1

        # Verify both messages exist
        result = await db.execute(
            select(Message).where(Message.conversation_id == conversations[0].id)
        )
        messages = result.scalars().all()
        assert len(messages) == 2

    async def test_status_update_webhook(self, client: AsyncClient, db: AsyncSession):
        """Test that status update webhooks are acknowledged"""
        business = Business(
            name="Test Business",
            whatsapp_phone_number="+1234567890",
            ai_configuration={},
        )
        db.add(business)
        await db.commit()

        # WhatsApp status update webhook
        webhook_data = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "WHATSAPP_BUSINESS_ACCOUNT_ID",
                    "changes": [
                        {
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {
                                    "display_phone_number": "+1234567890",
                                    "phone_number_id": "PHONE_NUMBER_ID",
                                },
                                "statuses": [
                                    {
                                        "id": "wamid.test123",
                                        "status": "delivered",
                                        "timestamp": "1234567890",
                                        "recipient_id": "+9876543210",
                                    }
                                ],
                            },
                            "field": "messages",
                        }
                    ],
                }
            ],
        }

        payload_bytes = json.dumps(webhook_data).encode("utf-8")
        signature = self.create_webhook_signature(payload_bytes)

        response = await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data,
            headers={"X-Hub-Signature-256": signature},
        )

        # Should return 200 OK and acknowledge
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    async def test_webhook_with_no_app_secret_configured(
        self, client: AsyncClient, db: AsyncSession
    ):
        """Test webhook processing when WHATSAPP_APP_SECRET is not configured"""
        original_secret = settings.WHATSAPP_APP_SECRET
        settings.WHATSAPP_APP_SECRET = ""

        try:
            business = Business(
                name="Test Business",
                whatsapp_phone_number="+1234567890",
                ai_configuration={},
            )
            db.add(business)
            await db.commit()
            await db.refresh(business)

            webhook_data = self.create_text_message_webhook(
                business_phone="+1234567890",
                customer_phone="+9876543210",
                message_text="Test message",
            )

            # Send without signature (should pass since verification is skipped)
            response = await client.post(
                "/api/v1/webhooks/whatsapp",
                json=webhook_data,
                headers={"X-Hub-Signature-256": ""},
            )

            # Should process successfully (insecure, but for development)
            assert response.status_code == 200

        finally:
            settings.WHATSAPP_APP_SECRET = original_secret


@pytest.mark.asyncio
class TestWebhookTenantIsolation:
    """Test that webhook processing maintains tenant isolation"""

    def create_webhook_signature(self, payload: bytes) -> str:
        """Create HMAC-SHA256 signature for webhook payload"""
        if not settings.WHATSAPP_APP_SECRET:
            return ""

        signature = hmac.new(
            key=settings.WHATSAPP_APP_SECRET.encode("utf-8"),
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()

        return f"sha256={signature}"

    def create_text_message_webhook(
        self, business_phone: str, customer_phone: str, message_text: str
    ) -> dict:
        """Create a sample WhatsApp text message webhook payload"""
        return {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "WHATSAPP_BUSINESS_ACCOUNT_ID",
                    "changes": [
                        {
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {
                                    "display_phone_number": business_phone,
                                    "phone_number_id": "PHONE_NUMBER_ID",
                                },
                                "messages": [
                                    {
                                        "from": customer_phone,
                                        "id": "wamid.test123",
                                        "timestamp": "1234567890",
                                        "text": {"body": message_text},
                                        "type": "text",
                                    }
                                ],
                            },
                            "field": "messages",
                        }
                    ],
                }
            ],
        }

    async def test_messages_isolated_by_tenant(
        self, client: AsyncClient, db: AsyncSession
    ):
        """Test that messages for different businesses are properly isolated"""
        # Create two businesses with different phone numbers
        business1 = Business(
            name="Business 1",
            whatsapp_phone_number="+1111111111",
            ai_configuration={},
        )
        business2 = Business(
            name="Business 2",
            whatsapp_phone_number="+2222222222",
            ai_configuration={},
        )
        db.add_all([business1, business2])
        await db.commit()
        await db.refresh(business1)
        await db.refresh(business2)

        # Send message to business 1
        webhook_data_1 = self.create_text_message_webhook(
            business_phone="+1111111111",
            customer_phone="+9999999999",
            message_text="Message to business 1",
        )

        payload_bytes_1 = json.dumps(webhook_data_1).encode("utf-8")
        signature_1 = self.create_webhook_signature(payload_bytes_1)

        await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data_1,
            headers={"X-Hub-Signature-256": signature_1},
        )

        # Send message to business 2
        webhook_data_2 = self.create_text_message_webhook(
            business_phone="+2222222222",
            customer_phone="+8888888888",
            message_text="Message to business 2",
        )

        payload_bytes_2 = json.dumps(webhook_data_2).encode("utf-8")
        signature_2 = self.create_webhook_signature(payload_bytes_2)

        await client.post(
            "/api/v1/webhooks/whatsapp",
            json=webhook_data_2,
            headers={"X-Hub-Signature-256": signature_2},
        )

        # Verify business 1 has only its conversation
        from sqlalchemy import select

        result = await db.execute(
            select(Conversation).where(Conversation.tenant_id == business1.id)
        )
        business1_conversations = result.scalars().all()
        assert len(business1_conversations) == 1
        assert business1_conversations[0].customer_phone_number == "+9999999999"

        # Verify business 2 has only its conversation
        result = await db.execute(
            select(Conversation).where(Conversation.tenant_id == business2.id)
        )
        business2_conversations = result.scalars().all()
        assert len(business2_conversations) == 1
        assert business2_conversations[0].customer_phone_number == "+8888888888"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
