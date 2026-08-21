"""Unit tests for RetrieverService and WhatsAppWebhookHandler using mocks.

Tests logic that can be validated without a live database or external API calls.

Requirements: 5.3-5.7, 6.2, 6.3, 1.6, 20.1
"""

from __future__ import annotations

import hmac
import hashlib
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ── RetrievalResult ──────────────────────────────────────────────────────────


class TestRetrievalResult:
    """Unit tests for the RetrievalResult data class."""

    def setup_method(self):
        from app.services.knowledge_base.retriever import RetrievalResult
        self.RetrievalResult = RetrievalResult

    def test_to_dict_contains_expected_keys(self):
        doc_id = uuid.uuid4()
        result = self.RetrievalResult(
            chunk_text="Some content",
            similarity_score=0.87,
            document_title="FAQ Doc",
            document_id=doc_id,
            chunk_index=2,
            metadata={"source": "manual"},
        )
        d = result.to_dict()
        assert d["chunk_text"] == "Some content"
        assert d["similarity_score"] == 0.87
        assert d["document_title"] == "FAQ Doc"
        assert d["document_id"] == str(doc_id)
        assert d["chunk_index"] == 2
        assert d["metadata"] == {"source": "manual"}

    def test_to_dict_with_no_metadata(self):
        result = self.RetrievalResult(
            chunk_text="text",
            similarity_score=0.5,
            document_title="Doc",
            document_id=uuid.uuid4(),
            chunk_index=0,
        )
        d = result.to_dict()
        assert d["metadata"] == {}

    def test_repr_contains_key_info(self):
        result = self.RetrievalResult(
            chunk_text="text",
            similarity_score=0.75,
            document_title="MyDoc",
            document_id=uuid.uuid4(),
            chunk_index=1,
        )
        r = repr(result)
        assert "MyDoc" in r
        assert "0.750" in r
        assert "1" in r


# ── RetrieverService.format_context_for_ai ──────────────────────────────────


class TestRetrieverFormatContext:
    """Tests for the context formatting helper (no DB needed)."""

    @pytest.fixture
    def retriever(self):
        from app.services.knowledge_base.retriever import RetrieverService
        from app.services.knowledge_base.embedder import EmbedderService

        mock_embedder = MagicMock(spec=EmbedderService)
        return RetrieverService(embedder=mock_embedder, top_k=5, similarity_threshold=0.5)

    @pytest.fixture
    def sample_results(self):
        from app.services.knowledge_base.retriever import RetrievalResult

        return [
            RetrievalResult(
                chunk_text="Chunk A",
                similarity_score=0.9,
                document_title="Doc 1",
                document_id=uuid.uuid4(),
                chunk_index=0,
            ),
            RetrievalResult(
                chunk_text="Chunk B",
                similarity_score=0.8,
                document_title="Doc 2",
                document_id=uuid.uuid4(),
                chunk_index=1,
            ),
        ]

    @pytest.mark.asyncio
    async def test_format_empty_results_returns_empty_string(self, retriever):
        result = await retriever.format_context_for_ai([])
        assert result == ""

    @pytest.mark.asyncio
    async def test_format_includes_all_chunks(self, retriever, sample_results):
        context = await retriever.format_context_for_ai(sample_results)
        assert "Chunk A" in context
        assert "Chunk B" in context

    @pytest.mark.asyncio
    async def test_format_includes_document_title(self, retriever, sample_results):
        context = await retriever.format_context_for_ai(sample_results)
        assert "Doc 1" in context
        assert "Doc 2" in context

    @pytest.mark.asyncio
    async def test_format_includes_similarity_score(self, retriever, sample_results):
        context = await retriever.format_context_for_ai(sample_results)
        assert "0.90" in context or "0.9" in context

    @pytest.mark.asyncio
    async def test_format_max_chunks_limits_output(self, retriever, sample_results):
        context = await retriever.format_context_for_ai(sample_results, max_chunks=1)
        assert "Chunk A" in context
        assert "Chunk B" not in context

    @pytest.mark.asyncio
    async def test_format_contains_section_header(self, retriever, sample_results):
        context = await retriever.format_context_for_ai(sample_results)
        assert "Knowledge" in context

    @pytest.mark.asyncio
    async def test_format_numbers_chunks(self, retriever, sample_results):
        context = await retriever.format_context_for_ai(sample_results)
        assert "[1]" in context
        assert "[2]" in context


# ── WhatsAppWebhookHandler.verify_webhook_signature ─────────────────────────


class TestWebhookSignatureVerification:
    """Tests for HMAC-SHA256 webhook signature verification."""

    @pytest.fixture
    def handler(self):
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler
        db = AsyncMock()
        return WhatsAppWebhookHandler(db)

    def _make_signature(self, payload: bytes, secret: str) -> str:
        sig = hmac.new(
            key=secret.encode("utf-8"),
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()
        return f"sha256={sig}"

    def test_valid_signature_returns_true(self, handler):
        payload = b'{"test": "data"}'
        secret = "test_secret_123"
        signature = self._make_signature(payload, secret)

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = secret
            result = handler.verify_webhook_signature(payload, signature)

        assert result is True

    def test_invalid_signature_returns_false(self, handler):
        payload = b'{"test": "data"}'

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = "test_secret_123"
            result = handler.verify_webhook_signature(payload, "sha256=invalidsig")

        assert result is False

    def test_empty_signature_returns_false(self, handler):
        payload = b'{"test": "data"}'

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = "test_secret_123"
            result = handler.verify_webhook_signature(payload, "")

        assert result is False

    def test_signature_without_sha256_prefix(self, handler):
        payload = b'{"test": "data"}'
        secret = "test_secret_123"
        # Compute without prefix
        raw_sig = hmac.new(
            key=secret.encode("utf-8"),
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = secret
            # Without sha256= prefix — still should work
            result = handler.verify_webhook_signature(payload, raw_sig)

        assert result is True

    def test_missing_app_secret_returns_true(self, handler):
        """When WHATSAPP_APP_SECRET is not configured, returns True (dev mode)."""
        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = None
            result = handler.verify_webhook_signature(b"payload", "sha256=anything")

        assert result is True

    def test_different_payload_invalid_signature(self, handler):
        """Tampered payload should fail signature verification."""
        original_payload = b'{"message": "original"}'
        tampered_payload = b'{"message": "tampered"}'
        secret = "secret"
        sig = self._make_signature(original_payload, secret)

        with patch("app.services.whatsapp.webhook_handler.settings") as mock_settings:
            mock_settings.WHATSAPP_APP_SECRET = secret
            result = handler.verify_webhook_signature(tampered_payload, sig)

        assert result is False


# ── WhatsAppWebhookHandler.get_tenant_id_by_business_phone ──────────────────


class TestGetTenantIdByBusinessPhone:
    """Tests for phone-to-tenant mapping."""

    @pytest.fixture
    def db(self):
        return AsyncMock()

    @pytest.fixture
    def handler(self, db):
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler
        return WhatsAppWebhookHandler(db)

    @pytest.mark.asyncio
    async def test_returns_none_when_business_not_found(self, handler, db):
        no_result = MagicMock()
        no_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=no_result)

        with patch("app.services.whatsapp.webhook_handler.cache_service") as mock_cache:
            mock_cache.get_whatsapp_phone_tenant = AsyncMock(return_value=None)
            result = await handler.get_tenant_id_by_business_phone("+19999999999")

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_tenant_id_from_database(self, handler, db):
        from app.models.business import Business

        tenant_id = uuid.uuid4()
        business = Business(id=tenant_id, name="Test Business")
        business.whatsapp_phone_number = "+1234567890"

        db_result = MagicMock()
        db_result.scalar_one_or_none.return_value = business
        db.execute = AsyncMock(return_value=db_result)

        with patch("app.services.whatsapp.webhook_handler.cache_service") as mock_cache:
            mock_cache.get_whatsapp_phone_tenant = AsyncMock(return_value=None)
            mock_cache.set_whatsapp_phone_tenant = AsyncMock()

            result = await handler.get_tenant_id_by_business_phone("+1234567890")

        assert result == tenant_id

    @pytest.mark.asyncio
    async def test_returns_tenant_id_from_cache(self, handler, db):
        """When cache hit occurs, DB is not called."""
        tenant_id = uuid.uuid4()

        with patch("app.services.whatsapp.webhook_handler.cache_service") as mock_cache:
            mock_cache.get_whatsapp_phone_tenant = AsyncMock(return_value=str(tenant_id))

            result = await handler.get_tenant_id_by_business_phone("+1234567890")

        assert result == tenant_id
        db.execute.assert_not_called()


# ── knowledge_base document_service ─────────────────────────────────────────


class TestKnowledgeDocumentServiceMocked:
    """Unit tests for DocumentService using mock DB."""

    @pytest.fixture
    def db(self):
        return AsyncMock()

    @pytest.fixture
    def service(self, db):
        from app.services.knowledge_base.document_service import DocumentService
        return DocumentService(db)

    @pytest.mark.asyncio
    async def test_get_document_by_id_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.get_document_by_id(uuid.uuid4(), uuid.uuid4())
        assert result is None

    @pytest.mark.asyncio
    async def test_list_documents_returns_tuple(self, service, db):
        from app.models.knowledge_document import KnowledgeDocument

        tenant_id = uuid.uuid4()
        docs = [KnowledgeDocument(id=uuid.uuid4(), tenant_id=tenant_id, title=f"Doc {i}") for i in range(3)]

        count_result = MagicMock()
        count_result.scalar.return_value = 3

        list_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = docs
        list_result.scalars.return_value = mock_scalars

        db.execute = AsyncMock(side_effect=[count_result, list_result])

        documents, total = await service.list_documents(tenant_id=tenant_id)
        assert len(documents) == 3
        assert total == 3

    @pytest.mark.asyncio
    async def test_delete_document_returns_false_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.delete_document(uuid.uuid4(), uuid.uuid4())
        assert result is False

    @pytest.mark.asyncio
    async def test_delete_document_returns_true_when_found(self, service, db):
        from app.models.knowledge_document import KnowledgeDocument

        tenant_id = uuid.uuid4()
        doc = KnowledgeDocument(id=uuid.uuid4(), tenant_id=tenant_id, title="Doc")
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = doc
        db.execute = AsyncMock(return_value=mock_result)
        db.delete = AsyncMock()
        db.commit = AsyncMock()

        result = await service.delete_document(doc.id, tenant_id)
        assert result is True
        db.delete.assert_called_once_with(doc)

    @pytest.mark.asyncio
    async def test_update_document_status_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.update_document_status(uuid.uuid4(), "completed")
        assert result is None

    @pytest.mark.asyncio
    async def test_update_document_status_updates_fields(self, service, db):
        from app.models.knowledge_document import KnowledgeDocument

        doc = KnowledgeDocument(id=uuid.uuid4(), tenant_id=uuid.uuid4(), title="Doc")
        doc.processing_status = "pending"
        doc.chunk_count = None

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = doc
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.update_document_status(doc.id, "completed", chunk_count=10)

        assert doc.processing_status == "completed"
        assert doc.chunk_count == 10


# ── WhatsAppWebhookHandler.handle_webhook_event ──────────────────────────────


class TestHandleWebhookEvent:
    """Tests for handle_webhook_event() routing logic (lines 463-507)."""

    @pytest.fixture
    def db(self):
        return AsyncMock()

    @pytest.fixture
    def handler(self, db):
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler
        h = WhatsAppWebhookHandler(db)
        return h

    @pytest.mark.asyncio
    async def test_no_entries_returns_unknown(self, handler):
        result = await handler.handle_webhook_event({"entry": []})
        assert result["event_type"] == "unknown"
        assert result["processed"] is False

    @pytest.mark.asyncio
    async def test_empty_dict_returns_unknown(self, handler):
        result = await handler.handle_webhook_event({})
        assert result["event_type"] == "unknown"
        assert result["processed"] is False

    @pytest.mark.asyncio
    async def test_status_update_entry_returns_status_event(self, handler):
        webhook = {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "statuses": [
                                    {"id": "msg-id", "status": "delivered"}
                                ]
                            }
                        }
                    ]
                }
            ]
        }
        result = await handler.handle_webhook_event(webhook)
        assert result["event_type"] == "status"
        assert result["processed"] is True

    @pytest.mark.asyncio
    async def test_message_entry_calls_process_incoming_message(self, handler):
        webhook = {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [{"type": "text", "text": {"body": "hello"}}]
                            }
                        }
                    ]
                }
            ]
        }

        mock_result = {"success": True, "message_type": "text"}
        handler.process_incoming_message = AsyncMock(return_value=mock_result)

        result = await handler.handle_webhook_event(webhook)

        assert result["event_type"] == "message"
        assert result["processed"] is True
        handler.process_incoming_message.assert_called_once_with(webhook)

    @pytest.mark.asyncio
    async def test_message_entry_none_result_returns_not_processed(self, handler):
        webhook = {
            "entry": [
                {
                    "changes": [
                        {"value": {"messages": [{"type": "text"}]}}
                    ]
                }
            ]
        }

        handler.process_incoming_message = AsyncMock(return_value=None)

        result = await handler.handle_webhook_event(webhook)

        assert result["event_type"] == "message"
        assert result["processed"] is False

    @pytest.mark.asyncio
    async def test_unknown_change_type_returns_unknown(self, handler):
        webhook = {
            "entry": [
                {
                    "changes": [
                        {"value": {"some_other_field": "value"}}
                    ]
                }
            ]
        }

        result = await handler.handle_webhook_event(webhook)

        assert result["event_type"] == "unknown"
        assert result["processed"] is False

    @pytest.mark.asyncio
    async def test_exception_returns_error_event(self, handler):
        """Unexpected exception should be caught and return error event."""
        handler.process_incoming_message = AsyncMock(side_effect=RuntimeError("boom"))

        webhook = {
            "entry": [
                {
                    "changes": [
                        {"value": {"messages": [{"type": "text"}]}}
                    ]
                }
            ]
        }

        result = await handler.handle_webhook_event(webhook)

        assert result["event_type"] == "error"
        assert result["processed"] is False


# ── process_incoming_message edge cases ──────────────────────────────────────


class TestProcessIncomingMessageMocked:
    """Tests for process_incoming_message paths that don't need a real DB."""

    def _make_handler_with_mock_db(self):
        from app.services.whatsapp.webhook_handler import WhatsAppWebhookHandler
        db = AsyncMock()
        return WhatsAppWebhookHandler(db)

    def _make_text_message_webhook(
        self,
        customer_phone="+1234567890",
        business_phone="+0987654321",
    ):
        return {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "biz-123",
                    "changes": [
                        {
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {
                                    "display_phone_number": business_phone,
                                    "phone_number_id": "987",
                                },
                                "contacts": [
                                    {
                                        "profile": {"name": "Test"},
                                        "wa_id": customer_phone,
                                    }
                                ],
                                "messages": [
                                    {
                                        "from": customer_phone,
                                        "id": "wamid.test",
                                        "timestamp": "1700000000",
                                        "type": "text",
                                        "text": {"body": "Hello"},
                                    }
                                ],
                            }
                        }
                    ],
                }
            ],
        }

    @pytest.mark.asyncio
    async def test_returns_none_when_parse_returns_none(self):
        handler = self._make_handler_with_mock_db()
        handler.parse_incoming_message = MagicMock(return_value=None)

        result = await handler.process_incoming_message({"entry": []})
        assert result is None

    @pytest.mark.asyncio
    async def test_raises_tenant_mapping_error_when_no_tenant(self):
        from app.services.whatsapp.webhook_handler import TenantMappingError

        handler = self._make_handler_with_mock_db()
        handler.get_tenant_id_by_business_phone = AsyncMock(return_value=None)

        webhook = self._make_text_message_webhook()

        with pytest.raises(TenantMappingError):
            await handler.process_incoming_message(webhook)

    @pytest.mark.asyncio
    async def test_returns_none_when_message_creation_fails(self):
        handler = self._make_handler_with_mock_db()
        tenant_id = uuid.uuid4()
        handler.get_tenant_id_by_business_phone = AsyncMock(return_value=tenant_id)

        mock_conv = MagicMock()
        mock_conv.id = uuid.uuid4()
        handler.conversation_service = AsyncMock()
        handler.conversation_service.create_conversation = AsyncMock(return_value=mock_conv)

        handler.message_service = AsyncMock()
        handler.message_service.create_message = AsyncMock(return_value=None)

        webhook = self._make_text_message_webhook()

        result = await handler.process_incoming_message(webhook)
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_success_with_ai_orchestration_error_swallowed(self):
        """AI orchestration errors should not fail the webhook processing."""
        handler = self._make_handler_with_mock_db()
        tenant_id = uuid.uuid4()
        handler.get_tenant_id_by_business_phone = AsyncMock(return_value=tenant_id)

        mock_conv = MagicMock()
        mock_conv.id = uuid.uuid4()
        handler.conversation_service = AsyncMock()
        handler.conversation_service.create_conversation = AsyncMock(return_value=mock_conv)

        mock_msg = MagicMock()
        mock_msg.id = uuid.uuid4()
        handler.message_service = AsyncMock()
        handler.message_service.create_message = AsyncMock(return_value=mock_msg)

        mock_orchestrator = AsyncMock()
        mock_orchestrator.process_message = AsyncMock(side_effect=RuntimeError("AI error"))

        webhook = self._make_text_message_webhook()

        with patch("app.agents.orchestrator.AIOrchestrator", return_value=mock_orchestrator):
            result = await handler.process_incoming_message(webhook)

        # Should succeed even with AI error
        assert result is not None
        assert result["success"] is True
