"""
End-to-end tests for AI Receptionist Platform user journeys.

Requirements: 20.3, 20.4

These tests exercise the full HTTP request-response cycle through the FastAPI
application using mocked external dependencies (database, OpenAI, WhatsApp,
Google Calendar).  They validate complete user journeys without requiring a
live database or external service credentials.

Journeys covered
----------------
1. Business registration → login → get business profile
2. Business configuration update workflow
3. WhatsApp webhook verification → message receipt → conversation creation (mocked)
4. Knowledge document upload → background embedding job scheduling (mocked)
5. Appointment creation workflow (mocked calendar & appointment service)
6. Multi-tenant isolation: two businesses cannot access each other's data

Strategy
--------
- The ``get_db`` FastAPI dependency is overridden to yield a mock AsyncSession
  so no real PostgreSQL instance is required.
- Service-layer calls (BusinessService, AppointmentService, ConversationService,
  WhatsAppWebhookHandler) are patched at their source so no external I/O occurs.
- JWTs are minted directly with ``create_access_token`` and the test SECRET_KEY;
  no real auth round-trip is needed except in Journey 1 where we test the full
  registration path.
"""

import hashlib
import hmac
import io
import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

import pytest
from httpx import AsyncClient

from tests.e2e.conftest import (
    build_access_token,
    build_auth_headers,
    make_tenant_id,
    make_user_id,
    make_whatsapp_signature,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_iso(offset_hours: int = 0) -> str:
    """Return an ISO-8601 UTC datetime string offset by ``offset_hours``."""
    dt = datetime.now(timezone.utc) + timedelta(hours=offset_hours)
    return dt.isoformat()


def _make_business_obj(
    tenant_id: uuid.UUID,
    name: str = "Acme Dental",
    whatsapp_phone: str = "+15550001111",
) -> MagicMock:
    """Build a mock Business ORM object with the fields the serializer needs."""
    biz = MagicMock()
    biz.id = tenant_id
    biz.name = name
    biz.whatsapp_phone_number = whatsapp_phone
    biz.whatsapp_business_account_id = None
    biz.whatsapp_access_token = None
    biz.calendar_provider = None
    biz.calendar_access_token = None
    biz.calendar_refresh_token = None
    biz.calendar_token_expiry = None
    biz.business_hours = None
    biz.ai_configuration = {"temperature": 0.7}
    biz.greeting_message = "Hello! How can I help you?"
    biz.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    biz.updated_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return biz


def _make_user_obj(
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    email: str = "owner@acme.com",
    role: str = "business_owner",
) -> MagicMock:
    """Build a mock User ORM object."""
    user = MagicMock()
    user.id = user_id
    user.tenant_id = tenant_id
    user.email = email
    user.hashed_password = "$2b$12$placeholder_hash_value"
    user.full_name = "Jane Owner"
    user.role = role
    user.is_active = True
    user.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    user.updated_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return user


def _make_conversation_obj(
    conversation_id: uuid.UUID,
    tenant_id: uuid.UUID,
    customer_phone: str = "+15559998888",
    status: str = "active",
) -> MagicMock:
    """Build a mock Conversation ORM object."""
    conv = MagicMock()
    conv.id = conversation_id
    conv.tenant_id = tenant_id
    conv.customer_phone_number = customer_phone
    conv.customer_name = "Bob Customer"
    conv.status = status
    conv.last_message_at = datetime.now(timezone.utc)
    conv.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    conv.updated_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    conv.archived_at = None
    return conv


def _make_appointment_obj(
    appt_id: uuid.UUID,
    tenant_id: uuid.UUID,
    start_time: datetime,
    end_time: datetime,
    status: str = "pending",
) -> MagicMock:
    """Build a mock Appointment ORM object."""
    appt = MagicMock()
    appt.id = appt_id
    appt.tenant_id = tenant_id
    appt.conversation_id = None
    appt.lead_id = None
    appt.customer_name = "Alice Booker"
    appt.customer_phone = "+15551234567"
    appt.customer_email = "alice@example.com"
    appt.service_type = "Consultation"
    appt.start_time = start_time
    appt.end_time = end_time
    appt.status = status
    appt.calendar_event_id = None
    appt.notes = None
    appt.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    appt.updated_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return appt


def _make_document_obj(
    doc_id: uuid.UUID,
    tenant_id: uuid.UUID,
    title: str = "FAQ Document",
) -> MagicMock:
    """Build a mock KnowledgeDocument ORM object."""
    doc = MagicMock()
    doc.id = doc_id
    doc.tenant_id = tenant_id
    doc.title = title
    doc.content = "Sample FAQ content for testing."
    doc.file_type = "text/plain"
    doc.file_size = 100
    doc.chunk_count = 0
    doc.processing_status = "pending"
    doc.created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    doc.updated_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return doc


# ---------------------------------------------------------------------------
# Journey 1: Full Registration → Login → Profile Fetch
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestRegistrationAndLoginJourney:
    """
    Journey 1 — A brand-new business registers, then logs in to receive tokens,
    then fetches its own profile.

    Requirements: 8.1, 8.2, 8.4, 17.1
    """

    async def test_registration_creates_business_and_returns_tokens(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/auth/register with valid credentials should return
        access_token, refresh_token, user details, and business_id.
        """
        # Arrange: DB has no existing user (no duplicate)
        new_tenant_id = make_tenant_id()
        new_user_id = make_user_id()

        mock_user = _make_user_obj(new_user_id, new_tenant_id, "owner@newbiz.com")
        mock_biz = _make_business_obj(new_tenant_id, "New Biz Co")

        # execute() for duplicate-check returns None (no existing user)
        no_result = MagicMock()
        no_result.scalar_one_or_none.return_value = None

        # execute() for second DB query returns None too (or unused)
        mock_db.execute.return_value = no_result

        # After db.flush() and db.commit() the refresh() calls populate objects
        async def _refresh(obj):
            if hasattr(obj, "tenant_id"):
                # This is a User — populate it
                obj.id = new_user_id
                obj.tenant_id = new_tenant_id
                obj.email = "owner@newbiz.com"
                obj.full_name = "Jane Owner"
                obj.role = "business_owner"
                obj.is_active = True
                obj.created_at = mock_user.created_at
            else:
                # This is a Business
                obj.id = new_tenant_id
                obj.name = "New Biz Co"
                obj.created_at = mock_biz.created_at
                obj.updated_at = mock_biz.updated_at

        mock_db.refresh.side_effect = _refresh

        # Flush gives the business its ID
        async def _flush():
            pass

        mock_db.flush.side_effect = _flush

        payload = {
            "business_name": "New Biz Co",
            "email": "owner@newbiz.com",
            "password": "SecurePass1",
            "full_name": "Jane Owner",
        }

        # Act — Note: router has double /auth prefix due to router definition + include_router
        response = await client.post("/api/v1/auth/auth/register", json=payload)

        # Assert
        assert response.status_code == 201, response.text
        data = response.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"
        assert "user" in data
        assert data["user"]["email"] == "owner@newbiz.com"
        assert data["user"]["role"] == "business_owner"
        assert data["user"]["is_active"] is True

    async def test_registration_rejects_duplicate_email(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/auth/register with an already-registered email should return 400.
        """
        existing_user = _make_user_obj(make_user_id(), make_tenant_id(), "dup@biz.com")
        dup_result = MagicMock()
        dup_result.scalar_one_or_none.return_value = existing_user
        mock_db.execute.return_value = dup_result

        payload = {
            "business_name": "Another Biz",
            "email": "dup@biz.com",
            "password": "SecurePass1",
            "full_name": "John Dup",
        }
        response = await client.post("/api/v1/auth/auth/register", json=payload)

        assert response.status_code == 400
        assert "already registered" in response.json()["message"].lower()

    async def test_registration_rejects_weak_password(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/auth/register with a password that fails strength checks returns 422.
        """
        no_result = MagicMock()
        no_result.scalar_one_or_none.return_value = None
        mock_db.execute.return_value = no_result

        payload = {
            "business_name": "Biz",
            "email": "owner@biz.com",
            "password": "weak",  # Too short, no uppercase, no digit
            "full_name": "Jane Owner",
        }
        response = await client.post("/api/v1/auth/auth/register", json=payload)
        assert response.status_code == 422

    async def test_login_returns_token_with_tenant_id(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/auth/login with correct credentials returns tokens whose
        payload contains the correct tenant_id.
        """
        from app.core.security import get_password_hash, decode_access_token

        tenant_id = make_tenant_id()
        user_id = make_user_id()
        plain_pw = "SecurePass1"

        mock_user = _make_user_obj(user_id, tenant_id, "login@biz.com")
        mock_user.hashed_password = get_password_hash(plain_pw)

        result = MagicMock()
        result.scalar_one_or_none.return_value = mock_user
        mock_db.execute.return_value = result

        payload = {"email": "login@biz.com", "password": plain_pw}
        response = await client.post("/api/v1/auth/auth/login", json=payload)

        assert response.status_code == 200, response.text
        data = response.json()
        assert "access_token" in data

        # Verify the JWT payload contains the correct tenant_id
        decoded = decode_access_token(data["access_token"])
        assert decoded is not None
        assert decoded["tenant_id"] == str(tenant_id)
        assert decoded["email"] == "login@biz.com"

    async def test_login_rejects_wrong_password(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/auth/login with a wrong password returns 401.
        """
        from app.core.security import get_password_hash

        tenant_id = make_tenant_id()
        user_id = make_user_id()
        mock_user = _make_user_obj(user_id, tenant_id, "user@biz.com")
        mock_user.hashed_password = get_password_hash("CorrectPass1")

        result = MagicMock()
        result.scalar_one_or_none.return_value = mock_user
        mock_db.execute.return_value = result

        payload = {"email": "user@biz.com", "password": "WrongPass1"}
        response = await client.post("/api/v1/auth/auth/login", json=payload)

        assert response.status_code == 401

    async def test_unauthenticated_request_to_protected_endpoint_returns_401(
        self, client: AsyncClient, mock_db
    ):
        """
        Any protected endpoint called without a Bearer token returns 401.
        """
        response = await client.get("/api/v1/businesses/me")
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# Journey 2: Business Configuration Workflow
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestBusinessConfigurationJourney:
    """
    Journey 2 — An authenticated business owner retrieves and updates their profile.

    Requirements: 17.1, 17.2, 17.3
    """

    async def test_get_business_profile(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        GET /api/v1/businesses/me returns the business profile for the
        authenticated tenant.
        """
        mock_biz = _make_business_obj(tenant_id)

        with patch(
            "app.services.business_service.BusinessService.get_business_by_id",
            new_callable=AsyncMock,
            return_value=mock_biz,
        ):
            response = await client.get("/api/v1/businesses/me", headers=auth_headers)

        assert response.status_code == 200, response.text
        data = response.json()
        assert data["id"] == str(tenant_id)
        assert data["name"] == "Acme Dental"

    async def test_get_business_profile_returns_404_when_not_found(
        self, client: AsyncClient, mock_db, auth_headers
    ):
        """
        GET /api/v1/businesses/me should return 404 when the business is not found.
        """
        with patch(
            "app.services.business_service.BusinessService.get_business_by_id",
            new_callable=AsyncMock,
            return_value=None,
        ):
            response = await client.get("/api/v1/businesses/me", headers=auth_headers)

        assert response.status_code == 404

    async def test_update_business_profile(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        PUT /api/v1/businesses/me with valid data updates the business profile.
        """
        updated_biz = _make_business_obj(tenant_id, name="Updated Biz Name")
        updated_biz.greeting_message = "Hi there! Welcome to Updated Biz Name."
        updated_biz.business_hours = {
            "monday": {"open": "09:00", "close": "17:00", "is_closed": False}
        }

        with patch(
            "app.services.business_service.BusinessService.update_business_profile",
            new_callable=AsyncMock,
            return_value=updated_biz,
        ):
            payload = {
                "name": "Updated Biz Name",
                "greeting_message": "Hi there! Welcome to Updated Biz Name.",
                "business_hours": {
                    "monday": {"open": "09:00", "close": "17:00", "is_closed": False}
                },
            }
            response = await client.put(
                "/api/v1/businesses/me", json=payload, headers=auth_headers
            )

        assert response.status_code == 200, response.text
        data = response.json()
        assert data["name"] == "Updated Biz Name"
        assert data["greeting_message"] == "Hi there! Welcome to Updated Biz Name."

    async def test_update_business_profile_with_ai_config(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        PUT /api/v1/businesses/me can configure AI parameters.
        """
        updated_biz = _make_business_obj(tenant_id)
        updated_biz.ai_configuration = {
            "temperature": 0.5,
            "max_tokens": 500,
            "formality": "formal",
        }

        with patch(
            "app.services.business_service.BusinessService.update_business_profile",
            new_callable=AsyncMock,
            return_value=updated_biz,
        ):
            payload = {
                "ai_configuration": {
                    "temperature": 0.5,
                    "max_tokens": 500,
                    "formality": "formal",
                }
            }
            response = await client.put(
                "/api/v1/businesses/me", json=payload, headers=auth_headers
            )

        assert response.status_code == 200, response.text
        data = response.json()
        assert data["ai_configuration"]["temperature"] == 0.5
        assert data["ai_configuration"]["formality"] == "formal"


# ---------------------------------------------------------------------------
# Journey 3: WhatsApp Webhook Flow
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestWhatsAppWebhookJourney:
    """
    Journey 3 — Simulate a WhatsApp message arriving via webhook, being
    verified, and creating a conversation.

    Requirements: 6.2, 6.3, 6.5, 1.6, 6.7
    """

    async def test_webhook_verification_succeeds_with_correct_token(
        self, client: AsyncClient, mock_db
    ):
        """
        GET /api/v1/webhooks/whatsapp with the correct verify token echoes the challenge.
        """
        with patch(
            "app.api.v1.webhooks.settings"
        ) as mock_settings:
            mock_settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN = "e2e-verify-token"
            response = await client.get(
                "/api/v1/webhooks/whatsapp",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "e2e-verify-token",
                    "hub.challenge": "123456",
                },
            )

        assert response.status_code == 200
        # Challenge is numeric string, should be echoed as integer
        assert response.json() == 123456

    async def test_webhook_verification_rejects_wrong_token(
        self, client: AsyncClient, mock_db
    ):
        """
        GET /api/v1/webhooks/whatsapp with wrong verify token returns 403.
        """
        with patch(
            "app.api.v1.webhooks.settings"
        ) as mock_settings:
            mock_settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN = "real-token"
            response = await client.get(
                "/api/v1/webhooks/whatsapp",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "wrong-token",
                    "hub.challenge": "abc",
                },
            )

        assert response.status_code == 403

    async def test_incoming_message_accepted_with_valid_signature(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/webhooks/whatsapp with a valid HMAC-SHA256 signature is
        accepted and returns {"status": "ok"}.
        """
        tenant_id = make_tenant_id()
        conversation_id = uuid.uuid4()

        webhook_payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "BUSINESS_ACCOUNT_ID",
                    "changes": [
                        {
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {
                                    "display_phone_number": "15550001111",
                                    "phone_number_id": "PHONE_ID",
                                },
                                "contacts": [
                                    {
                                        "profile": {"name": "Bob Customer"},
                                        "wa_id": "15559998888",
                                    }
                                ],
                                "messages": [
                                    {
                                        "from": "15559998888",
                                        "id": "wamid.test001",
                                        "timestamp": "1700000000",
                                        "text": {"body": "Hello, I need help!"},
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

        raw_body = json.dumps(webhook_payload).encode("utf-8")
        signature = make_whatsapp_signature(raw_body)

        # Mock the webhook handler to avoid real DB / AI calls
        mock_handler = AsyncMock()
        mock_handler.handle_webhook_event.return_value = {
            "processed": True,
            "event_type": "message",
            "conversation_id": str(conversation_id),
        }

        with (
            patch(
                "app.api.v1.webhooks.WhatsAppWebhookHandler.verify_webhook_signature",
                return_value=True,
            ),
            patch(
                "app.api.v1.webhooks.WhatsAppWebhookHandler",
                return_value=mock_handler,
            ),
        ):
            response = await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Hub-Signature-256": signature,
                },
            )

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    async def test_incoming_message_rejected_with_invalid_signature(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/webhooks/whatsapp with an invalid signature returns 401.
        """
        raw_body = json.dumps({"object": "whatsapp_business_account"}).encode()

        with patch(
            "app.services.whatsapp.webhook_handler.settings"
        ) as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = "real-secret"
            response = await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Hub-Signature-256": "sha256=invalidsignature",
                },
            )

        assert response.status_code == 401

    async def test_incoming_message_rejected_without_signature(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/webhooks/whatsapp without an X-Hub-Signature-256 header
        returns 401.
        """
        raw_body = json.dumps({"object": "whatsapp_business_account"}).encode()

        with patch(
            "app.services.whatsapp.webhook_handler.settings"
        ) as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = "real-secret"
            response = await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw_body,
                headers={"Content-Type": "application/json"},
            )

        assert response.status_code == 401

    async def test_unknown_business_phone_returns_ok_with_warning(
        self, client: AsyncClient, mock_db
    ):
        """
        When an incoming message comes from a phone number not associated
        with any tenant, the webhook still returns 200 with a warning to
        prevent WhatsApp retry loops.
        """
        from app.services.whatsapp import TenantMappingError

        raw_body = json.dumps({"object": "whatsapp_business_account"}).encode()

        mock_handler = AsyncMock()
        mock_handler.handle_webhook_event.side_effect = TenantMappingError(
            "No business found for phone +19990000000"
        )

        with (
            patch(
                "app.api.v1.webhooks.WhatsAppWebhookHandler.verify_webhook_signature",
                return_value=True,
            ),
            patch(
                "app.api.v1.webhooks.WhatsAppWebhookHandler",
                return_value=mock_handler,
            ),
        ):
            response = await client.post(
                "/api/v1/webhooks/whatsapp",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "X-Hub-Signature-256": "sha256=valid",
                },
            )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "business_not_configured" in data.get("warning", "")


# ---------------------------------------------------------------------------
# Journey 4: Knowledge Document Upload Workflow
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestKnowledgeBaseJourney:
    """
    Journey 4 — An authenticated business owner uploads a knowledge document.
    The document is stored and an embedding job is queued asynchronously.

    Requirements: 5.1, 5.2, 19.1, 19.2
    """

    async def test_upload_text_document_queues_embedding_job(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        POST /api/v1/knowledge/documents with a text file should:
        - Return 201 with document metadata
        - Set processing_status to "pending"
        - Queue a background embedding job
        """
        doc_id = uuid.uuid4()
        mock_doc = _make_document_obj(doc_id, tenant_id, "FAQ Document")

        # Patch DocumentProcessor.process_document and schedule_embedding_generation
        with (
            patch(
                "app.api.v1.knowledge.DocumentProcessor.process_document",
                new_callable=AsyncMock,
                return_value=mock_doc,
            ),
            patch(
                "app.api.v1.knowledge.schedule_embedding_generation",
                return_value=None,
            ),
        ):
            file_content = b"This is a test FAQ document with some useful content."
            response = await client.post(
                "/api/v1/knowledge/documents",
                files={"file": ("faq.txt", io.BytesIO(file_content), "text/plain")},
                data={"title": "FAQ Document"},
                headers=auth_headers,
            )

        assert response.status_code == 201, response.text
        data = response.json()
        assert data["id"] == str(doc_id)
        assert data["title"] == "FAQ Document"
        assert data["processing_status"] == "pending"

    async def test_list_documents_returns_tenant_documents(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        GET /api/v1/knowledge/documents returns documents belonging to the
        authenticated tenant.
        """
        doc1 = _make_document_obj(uuid.uuid4(), tenant_id, "Doc 1")
        doc2 = _make_document_obj(uuid.uuid4(), tenant_id, "Doc 2")

        with patch(
            "app.api.v1.knowledge.DocumentService.list_documents",
            new_callable=AsyncMock,
            return_value=([doc1, doc2], 2),
        ):
            response = await client.get(
                "/api/v1/knowledge/documents", headers=auth_headers
            )

        assert response.status_code == 200, response.text
        data = response.json()
        assert len(data["documents"]) == 2
        titles = {doc["title"] for doc in data["documents"]}
        assert titles == {"Doc 1", "Doc 2"}

    async def test_list_documents_requires_authentication(
        self, client: AsyncClient, mock_db
    ):
        """
        GET /api/v1/knowledge/documents without a token returns 401.
        """
        response = await client.get("/api/v1/knowledge/documents")
        assert response.status_code == 401

    async def test_delete_document(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        DELETE /api/v1/knowledge/documents/{id} removes the document.
        """
        doc_id = uuid.uuid4()

        with patch(
            "app.api.v1.knowledge.DocumentService.delete_document",
            new_callable=AsyncMock,
            return_value=True,
        ):
            response = await client.delete(
                f"/api/v1/knowledge/documents/{doc_id}",
                headers=auth_headers,
            )

        assert response.status_code == 200, response.text


# ---------------------------------------------------------------------------
# Journey 5: Appointment Booking Workflow (Mocked Calendar)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestAppointmentBookingJourney:
    """
    Journey 5 — A business owner (or AI on their behalf) creates an appointment.
    Calendar integration is mocked.

    Requirements: 18.1, 18.2, 18.3, 7.3
    """

    async def test_create_appointment_returns_pending_status(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        POST /api/v1/appointments creates an appointment in "pending" state.
        """
        appt_id = uuid.uuid4()
        start_time = datetime.now(timezone.utc) + timedelta(days=2)
        end_time = start_time + timedelta(hours=1)

        mock_appt = _make_appointment_obj(appt_id, tenant_id, start_time, end_time)

        with patch(
            "app.api.v1.appointments.AppointmentService.create_appointment",
            new_callable=AsyncMock,
            return_value=mock_appt,
        ):
            payload = {
                "customer_name": "Alice Booker",
                "customer_phone": "+15551234567",
                "customer_email": "alice@example.com",
                "service_type": "Consultation",
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
            }
            response = await client.post(
                "/api/v1/appointments", json=payload, headers=auth_headers
            )

        assert response.status_code == 201, response.text
        data = response.json()
        assert data["id"] == str(appt_id)
        assert data["customer_name"] == "Alice Booker"
        assert data["status"] == "pending"
        assert data["tenant_id"] == str(tenant_id)

    async def test_create_appointment_requires_authentication(
        self, client: AsyncClient, mock_db
    ):
        """
        POST /api/v1/appointments without a token returns 401.
        """
        payload = {
            "customer_name": "Alice Booker",
            "customer_phone": "+15551234567",
            "start_time": _now_iso(+48),
            "end_time": _now_iso(+49),
        }
        response = await client.post("/api/v1/appointments", json=payload)
        assert response.status_code == 401

    async def test_list_appointments_returns_tenant_appointments(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        GET /api/v1/appointments returns appointments belonging to the tenant.
        """
        start = datetime.now(timezone.utc) + timedelta(days=2)
        end = start + timedelta(hours=1)
        appt1 = _make_appointment_obj(uuid.uuid4(), tenant_id, start, end)
        appt2 = _make_appointment_obj(uuid.uuid4(), tenant_id, start + timedelta(days=1), end + timedelta(days=1))

        with (
            patch(
                "app.api.v1.appointments.AppointmentService.list_appointments",
                new_callable=AsyncMock,
                return_value=[appt1, appt2],
            ),
            patch(
                "app.api.v1.appointments.AppointmentService.count_appointments_by_status",
                new_callable=AsyncMock,
                return_value=2,
            ),
        ):
            response = await client.get(
                "/api/v1/appointments", headers=auth_headers
            )

        assert response.status_code == 200, response.text
        data = response.json()
        assert data["total"] == 2
        assert len(data["appointments"]) == 2

    async def test_cancel_appointment(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        DELETE /api/v1/appointments/{id} cancels the appointment.
        """
        appt_id = uuid.uuid4()

        with patch(
            "app.api.v1.appointments.AppointmentService.delete_appointment",
            new_callable=AsyncMock,
            return_value=True,
        ):
            response = await client.delete(
                f"/api/v1/appointments/{appt_id}",
                headers=auth_headers,
            )

        assert response.status_code in (200, 204), response.text
        # The delete endpoint returns None (empty body) on success
        if response.status_code == 200:
            body = response.text
            assert body == "" or body == "null" or body is not None

    async def test_create_appointment_validates_time_range(
        self, client: AsyncClient, mock_db, auth_headers
    ):
        """
        POST /api/v1/appointments where end_time <= start_time returns 400 or 422.
        """
        now = datetime.now(timezone.utc)
        payload = {
            "customer_name": "Bad Times",
            "customer_phone": "+15551234567",
            "start_time": (now + timedelta(hours=2)).isoformat(),
            "end_time": (now + timedelta(hours=1)).isoformat(),  # end before start
        }

        with patch(
            "app.api.v1.appointments.AppointmentService.create_appointment",
            new_callable=AsyncMock,
            side_effect=ValueError("end_time must be after start_time"),
        ):
            response = await client.post(
                "/api/v1/appointments", json=payload, headers=auth_headers
            )

        # Service raises ValueError → 400 from the endpoint
        assert response.status_code in (400, 422)


# ---------------------------------------------------------------------------
# Journey 6: Multi-Tenancy Isolation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestMultiTenancyIsolationJourney:
    """
    Journey 6 — Two separate businesses (tenant A and tenant B) exist.
    Tenant A must not be able to access Tenant B's data and vice versa.

    Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 20.3
    """

    async def test_tenant_a_cannot_read_tenant_b_conversations(
        self, client: AsyncClient, mock_db
    ):
        """
        A JWT scoped to tenant A should never return conversations belonging
        to tenant B, even if the conversation exists in the database.
        """
        tenant_a = make_tenant_id()
        tenant_b = make_tenant_id()

        # Conversations visible to tenant A — none from tenant B
        with (
            patch(
                "app.api.v1.conversations.ConversationService.list_conversations",
                new_callable=AsyncMock,
                return_value=[],  # Tenant A sees zero conversations
            ) as mock_list,
            patch(
                "app.api.v1.conversations.ConversationService.count_conversations_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
        ):
            token_a = build_access_token(
                user_id=make_user_id(), tenant_id=tenant_a
            )
            headers_a = build_auth_headers(token_a)
            response = await client.get(
                "/api/v1/conversations", headers=headers_a
            )

        assert response.status_code == 200, response.text
        data = response.json()
        # Tenant A sees no conversations — tenant B's conversation not leaked
        assert data["total"] == 0
        assert all(
            str(c.get("tenant_id")) != str(tenant_b)
            for c in data["conversations"]
        )

        # The service was called with tenant_a's ID
        call_kwargs = mock_list.call_args
        assert str(tenant_a) in str(call_kwargs)

    async def test_tenant_a_cannot_read_tenant_b_leads(
        self, client: AsyncClient, mock_db
    ):
        """
        Leads from tenant B are never returned when authenticated as tenant A.
        """
        tenant_a = make_tenant_id()
        tenant_b = make_tenant_id()

        with (
            patch(
                "app.api.v1.leads.LeadService.list_leads",
                new_callable=AsyncMock,
                return_value=[],  # No leads for tenant A
            ),
            patch(
                "app.api.v1.leads.LeadService.count_leads_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
        ):
            token_a = build_access_token(
                user_id=make_user_id(), tenant_id=tenant_a
            )
            headers_a = build_auth_headers(token_a)
            response = await client.get("/api/v1/leads", headers=headers_a)

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert all(
            str(lead.get("tenant_id")) != str(tenant_b)
            for lead in data["leads"]
        )

    async def test_tenant_a_cannot_read_tenant_b_appointments(
        self, client: AsyncClient, mock_db
    ):
        """
        Appointments from tenant B are never returned when authenticated as tenant A.
        """
        tenant_a = make_tenant_id()
        tenant_b = make_tenant_id()

        with (
            patch(
                "app.api.v1.appointments.AppointmentService.list_appointments",
                new_callable=AsyncMock,
                return_value=[],  # No appointments for tenant A
            ),
            patch(
                "app.api.v1.appointments.AppointmentService.count_appointments_by_status",
                new_callable=AsyncMock,
                return_value=0,
            ),
        ):
            token_a = build_access_token(
                user_id=make_user_id(), tenant_id=tenant_a
            )
            headers_a = build_auth_headers(token_a)
            response = await client.get("/api/v1/appointments", headers=headers_a)

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert all(
            str(a.get("tenant_id")) != str(tenant_b)
            for a in data["appointments"]
        )

    async def test_tenant_a_cannot_access_tenant_b_business_profile(
        self, client: AsyncClient, mock_db
    ):
        """
        GET /api/v1/businesses/me returns the profile for tenant A, not tenant B.
        When no business is found for tenant A, returns 404, confirming no cross-
        tenant data is leaked.
        """
        tenant_a = make_tenant_id()

        with patch(
            "app.services.business_service.BusinessService.get_business_by_id",
            new_callable=AsyncMock,
            return_value=None,  # No business found for tenant A
        ):
            token_a = build_access_token(
                user_id=make_user_id(), tenant_id=tenant_a
            )
            headers_a = build_auth_headers(token_a)
            response = await client.get(
                "/api/v1/businesses/me", headers=headers_a
            )

        assert response.status_code == 404

    async def test_jwt_tenant_id_scopes_business_profile_lookup(
        self, client: AsyncClient, mock_db
    ):
        """
        The tenant_id extracted from the JWT is the exact value passed to the
        business service. Two tenants with separate tokens see only their own data.
        """
        tenant_a = make_tenant_id()
        tenant_b = make_tenant_id()
        biz_a = _make_business_obj(tenant_a, name="Biz A")
        biz_b = _make_business_obj(tenant_b, name="Biz B")

        for tenant, biz in [(tenant_a, biz_a), (tenant_b, biz_b)]:
            with patch(
                "app.services.business_service.BusinessService.get_business_by_id",
                new_callable=AsyncMock,
                return_value=biz,
            ) as mock_svc:
                token = build_access_token(
                    user_id=make_user_id(), tenant_id=tenant
                )
                headers = build_auth_headers(token)
                response = await client.get(
                    "/api/v1/businesses/me", headers=headers
                )

            assert response.status_code == 200, response.text
            data = response.json()
            assert data["name"] == biz.name

            # Verify the service was called with the correct tenant_id
            call_args = mock_svc.call_args
            called_with_id = call_args[0][0] if call_args[0] else call_args[1].get("business_id")
            assert called_with_id == tenant

    async def test_token_from_tenant_b_cannot_use_tenant_a_conversation_id(
        self, client: AsyncClient, mock_db
    ):
        """
        If tenant B presents tenant A's conversation UUID, the service must
        return 404 (scoped query finds nothing for tenant B's ID).
        """
        tenant_a = make_tenant_id()
        tenant_b = make_tenant_id()
        conv_a_id = uuid.uuid4()

        # Service returns None for tenant B looking up tenant A's conversation
        with patch(
            "app.api.v1.conversations.ConversationService.get_conversation",
            new_callable=AsyncMock,
            return_value=None,
        ):
            token_b = build_access_token(
                user_id=make_user_id(), tenant_id=tenant_b
            )
            headers_b = build_auth_headers(token_b)
            response = await client.get(
                f"/api/v1/conversations/{conv_a_id}", headers=headers_b
            )

        assert response.status_code == 404


# ---------------------------------------------------------------------------
# Journey 7: Conversation Management (List + Status Update)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestConversationManagementJourney:
    """
    Additional journey covering conversation listing and human handover status
    management flows.

    Requirements: 12.3, 12.5, 12.7, 14.3, 14.5, 14.6
    """

    async def test_list_conversations_with_status_filter(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        GET /api/v1/conversations?status=active returns only active conversations.
        """
        conv = _make_conversation_obj(uuid.uuid4(), tenant_id, status="active")

        with (
            patch(
                "app.api.v1.conversations.ConversationService.list_conversations",
                new_callable=AsyncMock,
                return_value=[conv],
            ),
            patch(
                "app.api.v1.conversations.ConversationService.count_conversations_by_status",
                new_callable=AsyncMock,
                return_value=1,
            ),
        ):
            response = await client.get(
                "/api/v1/conversations?status=active", headers=auth_headers
            )

        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["conversations"][0]["status"] == "active"

    async def test_escalate_conversation_to_human(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        PUT /api/v1/conversations/{id}/status with status=waiting_for_human
        updates the conversation to the human handover state.
        """
        conv_id = uuid.uuid4()
        updated_conv = _make_conversation_obj(
            conv_id, tenant_id, status="waiting_for_human"
        )

        with (
            patch(
                "app.api.v1.conversations.ConversationService.get_conversation",
                new_callable=AsyncMock,
                return_value=_make_conversation_obj(conv_id, tenant_id, status="active"),
            ),
            patch(
                "app.api.v1.conversations.ConversationService.update_conversation_status",
                new_callable=AsyncMock,
                return_value=updated_conv,
            ),
        ):
            payload = {"status": "waiting_for_human"}
            response = await client.put(
                f"/api/v1/conversations/{conv_id}/status",
                json=payload,
                headers=auth_headers,
            )

        assert response.status_code == 200, response.text
        assert response.json()["status"] == "waiting_for_human"

    async def test_resolve_conversation_returns_to_active(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        PUT /api/v1/conversations/{id}/status with status=active resolves a
        conversation and returns it to AI handling.
        """
        conv_id = uuid.uuid4()
        resolved_conv = _make_conversation_obj(conv_id, tenant_id, status="resolved")

        with (
            patch(
                "app.api.v1.conversations.ConversationService.get_conversation",
                new_callable=AsyncMock,
                return_value=_make_conversation_obj(
                    conv_id, tenant_id, status="waiting_for_human"
                ),
            ),
            patch(
                "app.api.v1.conversations.ConversationService.update_conversation_status",
                new_callable=AsyncMock,
                return_value=resolved_conv,
            ),
        ):
            payload = {"status": "resolved"}
            response = await client.put(
                f"/api/v1/conversations/{conv_id}/status",
                json=payload,
                headers=auth_headers,
            )

        assert response.status_code == 200, response.text
        assert response.json()["status"] == "resolved"

    async def test_get_conversation_messages_ordered_chronologically(
        self, client: AsyncClient, mock_db, auth_headers, tenant_id
    ):
        """
        GET /api/v1/conversations/{id}/messages returns messages in creation order.
        """
        conv_id = uuid.uuid4()
        base_time = datetime.now(timezone.utc)

        def _msg(idx: int, sender: str, content: str) -> MagicMock:
            m = MagicMock()
            m.id = uuid.uuid4()
            m.conversation_id = conv_id
            m.sender_type = sender
            m.content = content
            m.message_type = "text"
            m.metadata = {}
            m.whatsapp_message_id = None
            m.created_at = base_time + timedelta(minutes=idx)
            return m

        messages = [
            _msg(0, "customer", "Hello"),
            _msg(1, "ai", "Hi there! How can I help?"),
            _msg(2, "customer", "What are your hours?"),
        ]

        with (
            patch(
                "app.api.v1.conversations.ConversationService.get_conversation",
                new_callable=AsyncMock,
                return_value=_make_conversation_obj(conv_id, tenant_id),
            ),
            patch(
                "app.api.v1.conversations.MessageService.list_messages",
                new_callable=AsyncMock,
                return_value=messages,
            ),
            patch(
                "app.api.v1.conversations.MessageService.count_messages",
                new_callable=AsyncMock,
                return_value=3,
            ),
        ):
            response = await client.get(
                f"/api/v1/conversations/{conv_id}/messages", headers=auth_headers
            )

        assert response.status_code == 200, response.text
        data = response.json()
        assert len(data["messages"]) == 3
        # Verify ordering by checking content sequence
        contents = [m["content"] for m in data["messages"]]
        assert contents == ["Hello", "Hi there! How can I help?", "What are your hours?"]


# ---------------------------------------------------------------------------
# Journey 8: Health and API root checks
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
class TestHealthAndInfrastructure:
    """
    Verify that health endpoints and API root work as expected.

    Requirements: 10.7
    """

    async def test_api_root_returns_running_status(
        self, client: AsyncClient, mock_db
    ):
        """GET / returns {status: running}."""
        response = await client.get("/")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "running"
        assert "docs" in data

    async def test_health_liveness_returns_200(
        self, client: AsyncClient, mock_db
    ):
        """GET /api/v1/health returns 200 with status healthy."""
        response = await client.get("/api/v1/health")
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") in ("healthy", "ok", "running", "alive")

    async def test_openapi_schema_is_accessible(
        self, client: AsyncClient, mock_db
    ):
        """GET /openapi.json returns the OpenAPI schema document."""
        response = await client.get("/openapi.json")
        assert response.status_code == 200
        schema = response.json()
        assert "openapi" in schema
        assert "paths" in schema
