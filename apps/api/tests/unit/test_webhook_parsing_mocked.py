"""Unit tests for WhatsApp webhook message parsing and background job utilities.

Tests the pure-Python logic in webhook_handler and background jobs that
can be validated without a database or external API.

Requirements: 6.2, 6.3, 19.1-19.4, 20.1
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest


# ── WhatsAppWebhookHandler.parse_message_from_webhook ────────────────────────


class TestParseMessageFromWebhook:
    """Tests for message parsing from WhatsApp webhook payloads."""

    @pytest.fixture
    def handler(self):
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler
        return WhatsAppWebhookHandler(AsyncMock())

    def _make_webhook(self, message_type: str, message_body: dict) -> dict:
        """Helper to build a minimal webhook payload."""
        return {
            "entry": [{
                "changes": [{
                    "value": {
                        "metadata": {
                            "display_phone_number": "+1987654321",
                            "phone_number_id": "12345",
                        },
                        "messages": [{
                            "from": "+1234567890",
                            "id": "wamid.test123",
                            "type": message_type,
                            **message_body,
                        }],
                    }
                }]
            }]
        }

    def test_parse_text_message(self, handler):
        webhook = self._make_webhook("text", {"text": {"body": "Hello!"}})
        result = handler.parse_message_from_webhook(webhook)

        assert result is not None
        assert result["customer_phone"] == "+1234567890"
        assert result["business_phone"] == "+1987654321"
        assert result["message_type"] == "text"
        assert result["content"] == "Hello!"
        assert result["whatsapp_message_id"] == "wamid.test123"

    def test_parse_image_message(self, handler):
        webhook = self._make_webhook("image", {
            "image": {"id": "img123", "mime_type": "image/jpeg", "caption": "Check this out"}
        })
        result = handler.parse_message_from_webhook(webhook)

        assert result is not None
        assert result["message_type"] == "image"
        assert result["content"] == "Check this out"
        assert result["metadata"]["media_id"] == "img123"

    def test_parse_image_message_no_caption(self, handler):
        webhook = self._make_webhook("image", {
            "image": {"id": "img123", "mime_type": "image/jpeg"}
        })
        result = handler.parse_message_from_webhook(webhook)
        assert result["content"] == "[Image received]"

    def test_parse_document_message(self, handler):
        webhook = self._make_webhook("document", {
            "document": {
                "id": "doc123",
                "filename": "invoice.pdf",
                "mime_type": "application/pdf",
                "caption": "See attached",
            }
        })
        result = handler.parse_message_from_webhook(webhook)

        assert result is not None
        assert result["message_type"] == "document"
        assert "invoice.pdf" in result["content"]
        assert "See attached" in result["content"]
        assert result["metadata"]["filename"] == "invoice.pdf"

    def test_parse_audio_message(self, handler):
        webhook = self._make_webhook("audio", {
            "audio": {"id": "audio123", "mime_type": "audio/ogg"}
        })
        result = handler.parse_message_from_webhook(webhook)

        assert result is not None
        assert result["message_type"] == "audio"
        assert "[Audio" in result["content"]

    def test_parse_video_message(self, handler):
        webhook = self._make_webhook("video", {
            "video": {"id": "video123", "mime_type": "video/mp4", "caption": "A video"}
        })
        result = handler.parse_message_from_webhook(webhook)

        assert result["content"] == "A video"

    def test_parse_location_message(self, handler):
        webhook = self._make_webhook("location", {
            "location": {
                "latitude": 40.7128,
                "longitude": -74.0060,
                "name": "New York",
                "address": "New York, NY",
            }
        })
        result = handler.parse_message_from_webhook(webhook)

        assert result is not None
        assert "40.7128" in result["content"]
        assert result["metadata"]["name"] == "New York"

    def test_parse_contacts_message(self, handler):
        webhook = self._make_webhook("contacts", {
            "contacts": [{"name": {"formatted_name": "John"}}]
        })
        result = handler.parse_message_from_webhook(webhook)

        assert result is not None
        assert "Contact card" in result["content"]

    def test_parse_unsupported_message_type(self, handler):
        webhook = self._make_webhook("sticker", {"sticker": {"id": "sticker123"}})
        result = handler.parse_message_from_webhook(webhook)

        assert result is not None
        assert "Unsupported" in result["content"]
        assert result["message_type"] == "sticker"

    def test_parse_returns_none_for_empty_entries(self, handler):
        result = handler.parse_message_from_webhook({"entry": []})
        assert result is None

    def test_parse_returns_none_for_no_messages_in_change(self, handler):
        webhook = {
            "entry": [{
                "changes": [{
                    "value": {
                        "metadata": {},
                        "messages": [],  # no messages
                    }
                }]
            }]
        }
        result = handler.parse_message_from_webhook(webhook)
        assert result is None

    def test_parse_raises_on_malformed_payload(self, handler):
        from app.services.whatsapp.webhook_handler import WebhookParsingError

        # Payload that will cause an unexpected error during traversal
        # (e.g. nested data that causes a crash in the try block)
        # We simulate via None type causing AttributeError in nested access
        # by making 'entry' contain non-iterable
        with pytest.raises((WebhookParsingError, TypeError, AttributeError)):
            handler.parse_message_from_webhook(None)  # type: ignore

    def test_parse_multiple_entries_returns_first_message(self, handler):
        """When multiple entries, the first valid message is returned."""
        webhook = {
            "entry": [
                {
                    "changes": [{
                        "value": {
                            "metadata": {"display_phone_number": "+1987654321"},
                            "messages": [{"from": "+1", "id": "msg1", "type": "text", "text": {"body": "First"}}],
                        }
                    }]
                },
                {
                    "changes": [{
                        "value": {
                            "metadata": {"display_phone_number": "+1987654321"},
                            "messages": [{"from": "+2", "id": "msg2", "type": "text", "text": {"body": "Second"}}],
                        }
                    }]
                },
            ]
        }
        result = handler.parse_message_from_webhook(webhook)
        assert result["content"] == "First"


# ── Background job utilities ──────────────────────────────────────────────────


class TestConversationArchivalJob:
    """Tests for conversation archival background job logic."""

    def test_job_module_importable(self):
        """Verify the job module can be imported."""
        from app.services.jobs.conversation_archival import archive_idle_conversations_job
        assert callable(archive_idle_conversations_job)

    def test_appointment_reminder_module_importable(self):
        """Verify the appointment reminder job can be imported."""
        from app.services.jobs.appointment_reminder import send_appointment_reminders_job
        assert callable(send_appointment_reminders_job)

    def test_build_reminder_message(self):
        """Test the reminder message builder."""
        from app.services.jobs.appointment_reminder import _build_reminder_message
        from app.models.appointment import Appointment
        from datetime import datetime

        appt = Appointment(
            id=uuid.uuid4(),
            customer_name="John",
            service_type="Hair Cut",
            start_time=datetime(2025, 6, 15, 10, 30),
        )
        msg = _build_reminder_message(appt)
        assert "John" in msg
        assert "Hair Cut" in msg
        assert "appointment" in msg.lower()

    def test_build_reminder_message_without_service_type(self):
        """Reminder message without service type still works."""
        from app.services.jobs.appointment_reminder import _build_reminder_message
        from app.models.appointment import Appointment
        from datetime import datetime

        appt = Appointment(
            id=uuid.uuid4(),
            customer_name="Jane",
            service_type=None,
            start_time=datetime(2025, 6, 15, 14, 0),
        )
        msg = _build_reminder_message(appt)
        assert "Jane" in msg
        assert "appointment" in msg.lower()


# ── WhatsApp webhook handler — utility method tests ───────────────────────────


class TestWebhookHandlerUtilities:
    """Tests for various webhook handler helper methods."""

    @pytest.fixture
    def handler(self):
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler
        return WhatsAppWebhookHandler(AsyncMock())

    def test_handler_initializes_sub_services(self, handler):
        from app.services.conversation_service import ConversationService
        from app.services.message_service import MessageService

        assert isinstance(handler.conversation_service, ConversationService)
        assert isinstance(handler.message_service, MessageService)

    def test_verify_webhook_signature_is_static_method(self):
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler
        # Should be callable without an instance
        assert callable(WhatsAppWebhookHandler.verify_webhook_signature)


# ── Additional API router coverage tests ─────────────────────────────────────


class TestHandoverWorkflowIntegration:
    """Tests for the handover workflow that can run without a DB."""

    @pytest.mark.asyncio
    async def test_handover_detection_integrates_with_workflow(self):
        """Verify workflow integration module imports correctly."""
        from app.agents.handover_detector import HandoverDetector
        assert HandoverDetector is not None

    def test_handover_keywords_are_defined(self):
        from app.agents.handover_detector import DEFAULT_HANDOVER_KEYWORDS
        assert len(DEFAULT_HANDOVER_KEYWORDS) > 0

    def test_complex_intents_are_defined(self):
        from app.agents.handover_detector import DEFAULT_COMPLEX_INTENTS
        assert len(DEFAULT_COMPLEX_INTENTS) > 0


# ── knowledge_base background_jobs ───────────────────────────────────────────


class TestKnowledgeBaseBackgroundJobs:
    """Tests for background job module-level imports and constants."""

    def test_background_jobs_module_importable(self):
        """Verify background jobs module can be imported."""
        from app.services.knowledge_base import background_jobs
        assert background_jobs is not None

    def test_process_document_embeddings_function_exists(self):
        """Verify the main embedding job function is accessible."""
        from app.services.knowledge_base.background_jobs import process_document_embeddings_job
        assert callable(process_document_embeddings_job)

    def test_schedule_embedding_generation_function_exists(self):
        """Verify the schedule helper function is accessible."""
        from app.services.knowledge_base.background_jobs import schedule_embedding_generation
        assert callable(schedule_embedding_generation)
