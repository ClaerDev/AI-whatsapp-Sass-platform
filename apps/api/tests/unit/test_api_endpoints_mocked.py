"""Unit tests for API endpoints using mocked service dependencies.

Tests cover the endpoint routing, auth dependency handling, validation, and
HTTP response codes for the main API routers. All database and service calls
are mocked.

Requirements: 9.1, 9.3, 9.4, 18.6, 18.7, 12.7, 13.6, 13.7, 20.1
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_appointment_dict(**overrides) -> dict:
    data = {
        "id": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "conversation_id": None,
        "lead_id": None,
        "customer_name": "Alice",
        "customer_phone": "+1234567890",
        "customer_email": None,
        "service_type": "Haircut",
        "start_time": "2025-07-01T14:00:00",
        "end_time": "2025-07-01T15:00:00",
        "status": "confirmed",
        "calendar_event_id": None,
        "notes": None,
        "created_at": "2025-06-01T10:00:00",
        "updated_at": "2025-06-01T10:00:00",
    }
    data.update(overrides)
    return data


def _make_appt_model(**overrides):
    appt = MagicMock()
    for k, v in _make_appointment_dict(**overrides).items():
        setattr(appt, k, v)
    appt.model_validate = MagicMock(return_value=appt)
    return appt


def _make_conversation_dict(**overrides) -> dict:
    data = {
        "id": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "customer_phone": "+1234567890",
        "customer_name": "Bob",
        "status": "active",
        "last_message_at": None,
        "created_at": "2025-06-01T10:00:00",
        "updated_at": "2025-06-01T10:00:00",
    }
    data.update(overrides)
    return data


def _make_lead_dict(**overrides) -> dict:
    data = {
        "id": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "conversation_id": None,
        "customer_name": "Charlie",
        "customer_phone": "+1987654321",
        "customer_email": None,
        "service_interest": "consulting",
        "qualification_status": "new",
        "source": None,
        "notes": None,
        "created_at": "2025-06-01T10:00:00",
        "updated_at": "2025-06-01T10:00:00",
    }
    data.update(overrides)
    return data


# ---------------------------------------------------------------------------
# WhatsApp webhook endpoint tests
# ---------------------------------------------------------------------------


class TestWhatsAppWebhookVerification:
    """Tests for GET /api/v1/webhooks/whatsapp (verification)."""

    def _make_client(self):
        from fastapi import FastAPI
        from app.api.v1.webhooks import router
        from app.core.deps import get_db

        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        return TestClient(app)

    def test_verification_success_returns_challenge(self):
        client = self._make_client()
        with patch("app.api.v1.webhooks.settings") as mock_settings:
            mock_settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN = "secret-token"
            response = client.get(
                "/api/v1/webhooks/whatsapp",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "secret-token",
                    "hub.challenge": "12345",
                },
            )
        assert response.status_code == 200
        assert response.json() == 12345

    def test_verification_wrong_token_returns_403(self):
        client = self._make_client()
        with patch("app.api.v1.webhooks.settings") as mock_settings:
            mock_settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN = "real-token"
            response = client.get(
                "/api/v1/webhooks/whatsapp",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "wrong-token",
                    "hub.challenge": "abc",
                },
            )
        assert response.status_code == 403

    def test_verification_no_token_configured_returns_500(self):
        client = self._make_client()
        with patch("app.api.v1.webhooks.settings") as mock_settings:
            mock_settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN = ""
            response = client.get(
                "/api/v1/webhooks/whatsapp",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "any",
                    "hub.challenge": "abc",
                },
            )
        assert response.status_code == 500

    def test_verification_string_challenge_returned_as_is(self):
        """Non-numeric challenge string should be echoed back as-is."""
        client = self._make_client()
        with patch("app.api.v1.webhooks.settings") as mock_settings:
            mock_settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN = "tok"
            response = client.get(
                "/api/v1/webhooks/whatsapp",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "tok",
                    "hub.challenge": "abc-challenge",
                },
            )
        assert response.status_code == 200
        assert response.json() == "abc-challenge"


class TestWhatsAppWebhookReceive:
    """Tests for POST /api/v1/webhooks/whatsapp (message receive)."""

    def _make_client(self):
        from fastapi import FastAPI
        from app.api.v1.webhooks import router
        from app.core.deps import get_db

        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        return TestClient(app)

    def _make_valid_signature(self, body: bytes, secret: str = "app-secret") -> str:
        import hashlib
        import hmac
        sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return f"sha256={sig}"

    def test_invalid_signature_returns_401(self):
        client = self._make_client()
        payload = b'{"object": "whatsapp_business_account"}'

        with patch(
            "app.services.whatsapp.WhatsAppWebhookHandler.verify_webhook_signature",
            return_value=False,
        ):
            response = client.post(
                "/api/v1/webhooks/whatsapp",
                content=payload,
                headers={"X-Hub-Signature-256": "sha256=invalidsig"},
            )
        assert response.status_code == 401

    def test_valid_message_returns_200_ok(self):
        client = self._make_client()
        payload = b'{"object": "whatsapp_business_account", "entry": []}'

        mock_handler = AsyncMock()
        mock_handler.handle_webhook_event = AsyncMock(
            return_value={"processed": True, "event_type": "message"}
        )

        with patch(
            "app.services.whatsapp.WhatsAppWebhookHandler.verify_webhook_signature",
            return_value=True,
        ), patch(
            "app.api.v1.webhooks.WhatsAppWebhookHandler",
            return_value=mock_handler,
        ):
            response = client.post(
                "/api/v1/webhooks/whatsapp",
                content=payload,
                headers={"X-Hub-Signature-256": "sha256=valid"},
            )
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    def test_tenant_mapping_error_returns_200_with_warning(self):
        client = self._make_client()
        payload = b'{"object": "whatsapp_business_account", "entry": []}'

        from app.services.whatsapp import TenantMappingError

        mock_handler = AsyncMock()
        mock_handler.handle_webhook_event = AsyncMock(
            side_effect=TenantMappingError("not found")
        )

        with patch(
            "app.services.whatsapp.WhatsAppWebhookHandler.verify_webhook_signature",
            return_value=True,
        ), patch(
            "app.api.v1.webhooks.WhatsAppWebhookHandler",
            return_value=mock_handler,
        ):
            response = client.post(
                "/api/v1/webhooks/whatsapp",
                content=payload,
                headers={"X-Hub-Signature-256": "sha256=valid"},
            )
        assert response.status_code == 200
        assert response.json().get("warning") == "business_not_configured"

    def test_parsing_error_returns_200_with_warning(self):
        client = self._make_client()
        payload = b'{"object": "whatsapp_business_account", "entry": []}'

        from app.services.whatsapp import WebhookParsingError

        mock_handler = AsyncMock()
        mock_handler.handle_webhook_event = AsyncMock(
            side_effect=WebhookParsingError("bad payload")
        )

        with patch(
            "app.services.whatsapp.WhatsAppWebhookHandler.verify_webhook_signature",
            return_value=True,
        ), patch(
            "app.api.v1.webhooks.WhatsAppWebhookHandler",
            return_value=mock_handler,
        ):
            response = client.post(
                "/api/v1/webhooks/whatsapp",
                content=payload,
                headers={"X-Hub-Signature-256": "sha256=valid"},
            )
        assert response.status_code == 200
        assert response.json().get("warning") == "parsing_error"

    def test_unexpected_error_returns_200_with_warning(self):
        client = self._make_client()
        payload = b'{"object": "test", "entry": []}'

        mock_handler = AsyncMock()
        mock_handler.handle_webhook_event = AsyncMock(
            side_effect=RuntimeError("unexpected")
        )

        with patch(
            "app.services.whatsapp.WhatsAppWebhookHandler.verify_webhook_signature",
            return_value=True,
        ), patch(
            "app.api.v1.webhooks.WhatsAppWebhookHandler",
            return_value=mock_handler,
        ):
            response = client.post(
                "/api/v1/webhooks/whatsapp",
                content=payload,
                headers={"X-Hub-Signature-256": "sha256=valid"},
            )
        assert response.status_code == 200
        assert response.json().get("warning") == "processing_error"


# ---------------------------------------------------------------------------
# Appointment endpoint tests
# ---------------------------------------------------------------------------


class TestAppointmentEndpoints:
    """Tests for /api/v1/appointments endpoints with mocked auth + service."""

    def _make_app(self, tenant_id: uuid.UUID):
        from fastapi import FastAPI
        from app.api.v1.appointments import router
        from app.core.deps import get_db, get_current_tenant_id

        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        app.dependency_overrides[get_current_tenant_id] = lambda: tenant_id
        return app

    def test_list_appointments_returns_200(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_appt = MagicMock()
        mock_appt.id = uuid.uuid4()
        mock_appt.tenant_id = tenant_id
        mock_appt.conversation_id = None
        mock_appt.lead_id = None
        mock_appt.customer_name = "Alice"
        mock_appt.customer_phone = "+1234567890"
        mock_appt.customer_email = None
        mock_appt.service_type = "haircut"
        mock_appt.start_time = datetime(2025, 7, 1, 14, 0, 0)
        mock_appt.end_time = datetime(2025, 7, 1, 15, 0, 0)
        mock_appt.status = "confirmed"
        mock_appt.calendar_event_id = None
        mock_appt.notes = None
        mock_appt.created_at = datetime(2025, 6, 1, 10, 0, 0)
        mock_appt.updated_at = datetime(2025, 6, 1, 10, 0, 0)

        mock_service = AsyncMock()
        mock_service.list_appointments = AsyncMock(return_value=[mock_appt])
        mock_service.count_appointments_by_status = AsyncMock(return_value=1)

        with patch(
            "app.api.v1.appointments.AppointmentService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.get("/api/v1/appointments")

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert len(data["appointments"]) == 1

    def test_list_appointments_invalid_status_returns_400(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        with TestClient(app) as client:
            response = client.get("/api/v1/appointments?status=invalid_status")

        assert response.status_code == 400

    def test_get_appointment_not_found_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_service = AsyncMock()
        mock_service.get_appointment = AsyncMock(return_value=None)

        with patch(
            "app.api.v1.appointments.AppointmentService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.get(f"/api/v1/appointments/{uuid.uuid4()}")

        assert response.status_code == 404

    def test_delete_appointment_returns_204(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)
        appt_id = uuid.uuid4()

        mock_appt = MagicMock()
        mock_appt.id = appt_id
        mock_appt.tenant_id = tenant_id
        mock_service = AsyncMock()
        mock_service.get_appointment = AsyncMock(return_value=mock_appt)
        mock_service.delete_appointment = AsyncMock(return_value=True)

        with patch(
            "app.api.v1.appointments.AppointmentService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.delete(f"/api/v1/appointments/{appt_id}")

        assert response.status_code in (200, 204)

    def test_delete_nonexistent_appointment_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_service = AsyncMock()
        mock_service.delete_appointment = AsyncMock(return_value=False)

        with patch(
            "app.api.v1.appointments.AppointmentService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.delete(f"/api/v1/appointments/{uuid.uuid4()}")

        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Conversation endpoint tests
# ---------------------------------------------------------------------------


class TestConversationEndpoints:
    """Tests for /api/v1/conversations endpoints with mocked auth + service."""

    def _make_app(self, tenant_id: uuid.UUID):
        from fastapi import FastAPI
        from app.api.v1.conversations import router
        from app.core.deps import get_db, get_current_tenant_id

        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        app.dependency_overrides[get_current_tenant_id] = lambda: tenant_id
        return app

    def _make_conv_model(self, tenant_id):
        conv = MagicMock()
        conv.id = uuid.uuid4()
        conv.tenant_id = tenant_id
        conv.customer_phone_number = "+1234567890"
        conv.customer_name = "Bob"
        conv.status = "active"
        conv.last_message_at = None
        conv.archived_at = None
        conv.created_at = datetime(2025, 6, 1)
        conv.updated_at = datetime(2025, 6, 1)
        return conv

    def test_list_conversations_returns_200(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_conv = self._make_conv_model(tenant_id)
        mock_service = AsyncMock()
        mock_service.list_conversations = AsyncMock(return_value=[mock_conv])
        mock_service.count_conversations_by_status = AsyncMock(return_value=1)

        with patch(
            "app.api.v1.conversations.ConversationService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.get("/api/v1/conversations")

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1

    def test_get_conversation_not_found_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_service = AsyncMock()
        mock_service.get_conversation = AsyncMock(return_value=None)

        with patch(
            "app.api.v1.conversations.ConversationService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.get(f"/api/v1/conversations/{uuid.uuid4()}")

        assert response.status_code == 404

    def test_get_conversation_messages_returns_200(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_conv = self._make_conv_model(tenant_id)
        mock_msg = MagicMock()
        mock_msg.id = uuid.uuid4()
        mock_msg.conversation_id = mock_conv.id
        mock_msg.sender_type = "customer"
        mock_msg.content = "Hello"
        mock_msg.message_type = "text"
        mock_msg.whatsapp_message_id = None
        mock_msg.created_at = datetime(2025, 6, 1)

        mock_conv_service = AsyncMock()
        mock_conv_service.get_conversation = AsyncMock(return_value=mock_conv)
        mock_msg_service = AsyncMock()
        mock_msg_service.get_messages = AsyncMock(return_value=[mock_msg])

        with patch(
            "app.api.v1.conversations.ConversationService",
            return_value=mock_conv_service,
        ), patch(
            "app.api.v1.conversations.MessageService",
            return_value=mock_msg_service,
        ):
            client = TestClient(app)
            response = client.get(f"/api/v1/conversations/{mock_conv.id}/messages")

        assert response.status_code == 200

    def test_get_messages_of_missing_conversation_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_conv_service = AsyncMock()
        mock_conv_service.get_conversation = AsyncMock(return_value=None)

        with patch(
            "app.api.v1.conversations.ConversationService",
            return_value=mock_conv_service,
        ):
            client = TestClient(app)
            response = client.get(f"/api/v1/conversations/{uuid.uuid4()}/messages")

        assert response.status_code == 404

    def test_update_conversation_status_not_found_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_service = AsyncMock()
        mock_service.update_conversation_status = AsyncMock(return_value=None)

        with patch(
            "app.api.v1.conversations.ConversationService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.put(
                f"/api/v1/conversations/{uuid.uuid4()}/status",
                json={"status": "resolved"},
            )

        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Lead endpoint tests
# ---------------------------------------------------------------------------


class TestLeadEndpoints:
    """Tests for /api/v1/leads endpoints with mocked auth + service."""

    def _make_app(self, tenant_id: uuid.UUID):
        from fastapi import FastAPI
        from app.api.v1.leads import router
        from app.core.deps import get_db, get_current_tenant_id

        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        app.dependency_overrides[get_current_tenant_id] = lambda: tenant_id
        return app

    def _make_lead_model(self, tenant_id):
        lead = MagicMock()
        lead.id = uuid.uuid4()
        lead.tenant_id = tenant_id
        lead.conversation_id = None
        lead.customer_name = "Charlie"
        lead.customer_phone = "+1987654321"
        lead.customer_email = None
        lead.service_interest = "consulting"
        lead.qualification_status = "new"
        lead.source = None
        lead.notes = None
        lead.created_at = datetime(2025, 6, 1)
        lead.updated_at = datetime(2025, 6, 1)
        return lead

    def test_list_leads_returns_200(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_lead = self._make_lead_model(tenant_id)
        mock_service = AsyncMock()
        mock_service.list_leads = AsyncMock(return_value=[mock_lead])
        mock_service.count_leads = AsyncMock(return_value=1)

        with patch(
            "app.api.v1.leads.LeadService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.get("/api/v1/leads")

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1

    def test_get_lead_not_found_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_service = AsyncMock()
        mock_service.get_lead = AsyncMock(return_value=None)

        with patch(
            "app.api.v1.leads.LeadService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.get(f"/api/v1/leads/{uuid.uuid4()}")

        assert response.status_code == 404

    def test_update_lead_not_found_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_service = AsyncMock()
        mock_service.update_lead = AsyncMock(return_value=None)

        with patch(
            "app.api.v1.leads.LeadService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.put(
                f"/api/v1/leads/{uuid.uuid4()}",
                json={"qualification_status": "qualified"},
            )

        assert response.status_code == 404

    def test_delete_lead_not_found_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_service = AsyncMock()
        mock_service.delete_lead = AsyncMock(return_value=False)

        with patch(
            "app.api.v1.leads.LeadService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.delete(f"/api/v1/leads/{uuid.uuid4()}")

        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Business endpoint tests
# ---------------------------------------------------------------------------


class TestBusinessEndpoints:
    """Tests for /api/v1/businesses/me endpoint."""

    def _make_app(self, tenant_id: uuid.UUID):
        from fastapi import FastAPI
        from app.api.v1.businesses import router
        from app.core.deps import get_db, get_current_tenant_id

        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[get_db] = lambda: AsyncMock()
        app.dependency_overrides[get_current_tenant_id] = lambda: tenant_id
        return app

    def test_get_business_me_returns_200(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        # Use spec= so attribute access returns correct types
        mock_business = MagicMock()
        mock_business.id = tenant_id
        mock_business.name = "My Business"
        mock_business.whatsapp_phone_number = "+1234567890"
        mock_business.whatsapp_business_account_id = "wa-biz-123"
        mock_business.whatsapp_access_token = "tok"
        mock_business.calendar_provider = None
        mock_business.calendar_access_token = None
        mock_business.business_hours = {}
        mock_business.ai_configuration = {}
        mock_business.greeting_message = "Hello!"
        mock_business.is_active = True
        mock_business.created_at = datetime(2025, 1, 1)
        mock_business.updated_at = datetime(2025, 1, 1)

        mock_service = AsyncMock()
        mock_service.get_business_by_id = AsyncMock(return_value=mock_business)

        with patch(
            "app.api.v1.businesses.BusinessService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.get("/api/v1/businesses/me")

        assert response.status_code == 200

    def test_get_business_me_not_found_returns_404(self):
        tenant_id = uuid.uuid4()
        app = self._make_app(tenant_id)

        mock_service = AsyncMock()
        mock_service.get_business_by_id = AsyncMock(return_value=None)

        with patch(
            "app.api.v1.businesses.BusinessService",
            return_value=mock_service,
        ):
            client = TestClient(app)
            response = client.get("/api/v1/businesses/me")

        assert response.status_code == 404
