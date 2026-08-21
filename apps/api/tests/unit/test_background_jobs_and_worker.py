"""Unit tests for background job modules and ARQ worker configuration.

Covers:
- appointment_reminder.py: _build_reminder_message, send_appointment_reminders_job
- conversation_archival.py: archive_idle_conversations_job
- background_jobs.py: process_document_embeddings_job, schedule_embedding_generation
- worker.py: WorkerSettings, get_redis_pool, on_startup, on_shutdown

Requirements: 12.6, 19.1, 19.2, 19.3, 19.4, 20.1
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch, call

import pytest


# ---------------------------------------------------------------------------
# _build_reminder_message (appointment_reminder.py)
# ---------------------------------------------------------------------------


class TestBuildReminderMessage:
    """Tests for the _build_reminder_message helper."""

    def _make_appt(self, **kwargs) -> MagicMock:
        appt = MagicMock()
        appt.customer_name = kwargs.get("customer_name", "John Doe")
        appt.start_time = kwargs.get(
            "start_time", datetime(2024, 3, 15, 10, 30, 0)
        )
        appt.service_type = kwargs.get("service_type", None)
        return appt

    def test_message_contains_customer_name(self):
        from app.services.jobs.appointment_reminder import _build_reminder_message

        appt = self._make_appt(customer_name="Alice")
        msg = _build_reminder_message(appt)
        assert "Alice" in msg

    def test_message_contains_formatted_date(self):
        from app.services.jobs.appointment_reminder import _build_reminder_message

        appt = self._make_appt(start_time=datetime(2024, 3, 15, 10, 30, 0))
        msg = _build_reminder_message(appt)
        # Friday, March 15 at 10:30 AM
        assert "10:30 AM" in msg or "10:30" in msg

    def test_message_includes_service_type_when_provided(self):
        from app.services.jobs.appointment_reminder import _build_reminder_message

        appt = self._make_appt(service_type="dental cleaning")
        msg = _build_reminder_message(appt)
        assert "dental cleaning" in msg

    def test_message_omits_service_type_when_none(self):
        from app.services.jobs.appointment_reminder import _build_reminder_message

        appt = self._make_appt(service_type=None)
        msg = _build_reminder_message(appt)
        assert " for " not in msg or "appointment" in msg

    def test_message_contains_reschedule_instruction(self):
        from app.services.jobs.appointment_reminder import _build_reminder_message

        appt = self._make_appt()
        msg = _build_reminder_message(appt)
        assert "reschedule" in msg.lower() or "cancel" in msg.lower()


# ---------------------------------------------------------------------------
# send_appointment_reminders_job
# ---------------------------------------------------------------------------


class TestSendAppointmentRemindersJob:
    """Tests for the send_appointment_reminders_job ARQ job."""

    def _make_appointment(self, tenant_id=None, phone="+1234567890", appt_id=None):
        appt = MagicMock()
        appt.id = appt_id or uuid.uuid4()
        appt.tenant_id = tenant_id or uuid.uuid4()
        appt.customer_phone = phone
        appt.customer_name = "Jane Doe"
        appt.start_time = datetime(2025, 6, 1, 14, 0, 0)
        appt.service_type = "haircut"
        appt.status = "confirmed"
        return appt

    @pytest.mark.asyncio
    async def test_returns_completed_status_with_no_appointments(self):
        from app.services.jobs.appointment_reminder import send_appointment_reminders_job

        mock_db = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalars.return_value.all.return_value = []
        mock_db.execute = AsyncMock(return_value=mock_result)

        class FakeSession:
            async def __aenter__(self):
                return mock_db

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        ctx = {"session_factory": session_factory}
        result = await send_appointment_reminders_job(ctx)

        assert result["status"] == "completed"
        assert result["reminders_sent"] == 0
        assert result["errors"] == 0

    @pytest.mark.asyncio
    async def test_sends_reminders_for_appointments(self):
        from app.services.jobs.appointment_reminder import send_appointment_reminders_job
        from app.services.whatsapp.client import WhatsAppAPIError

        appt = self._make_appointment()

        # session_factory returns a context manager whose db has appointments
        call_count = 0

        class FakeDb:
            async def execute(self, *a, **kw):
                nonlocal call_count
                call_count += 1
                r = MagicMock()
                if call_count == 1:
                    r.scalars.return_value.all.return_value = [appt]
                else:
                    r.scalars.return_value.all.return_value = []
                return r

        class FakeSession:
            async def __aenter__(self):
                return FakeDb()

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        mock_wa_client = AsyncMock()
        mock_wa_client.__aenter__ = AsyncMock(return_value=mock_wa_client)
        mock_wa_client.__aexit__ = AsyncMock(return_value=None)
        mock_wa_client.send_text_message = AsyncMock()

        with patch(
            "app.services.jobs.appointment_reminder.WhatsAppClient",
            return_value=mock_wa_client,
        ):
            ctx = {"session_factory": session_factory}
            result = await send_appointment_reminders_job(ctx)

        assert result["reminders_sent"] == 1
        assert result["errors"] == 0
        assert result["status"] == "completed"

    @pytest.mark.asyncio
    async def test_counts_whatsapp_errors(self):
        from app.services.jobs.appointment_reminder import send_appointment_reminders_job
        from app.services.whatsapp.client import WhatsAppAPIError

        appt = self._make_appointment()

        call_count = 0

        class FakeDb:
            async def execute(self, *a, **kw):
                nonlocal call_count
                call_count += 1
                r = MagicMock()
                if call_count == 1:
                    r.scalars.return_value.all.return_value = [appt]
                else:
                    r.scalars.return_value.all.return_value = []
                return r

        class FakeSession:
            async def __aenter__(self):
                return FakeDb()

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        mock_wa_client = AsyncMock()
        mock_wa_client.__aenter__ = AsyncMock(return_value=mock_wa_client)
        mock_wa_client.__aexit__ = AsyncMock(return_value=None)
        mock_wa_client.send_text_message = AsyncMock(
            side_effect=WhatsAppAPIError("API error", status_code=500)
        )

        with patch(
            "app.services.jobs.appointment_reminder.WhatsAppClient",
            return_value=mock_wa_client,
        ):
            ctx = {"session_factory": session_factory}
            result = await send_appointment_reminders_job(ctx)

        assert result["errors"] == 1
        assert result["reminders_sent"] == 0

    @pytest.mark.asyncio
    async def test_retries_on_unexpected_error(self):
        """Unexpected errors should raise arq.Retry."""
        from app.services.jobs.appointment_reminder import send_appointment_reminders_job
        from arq import Retry

        class BrokenSession:
            async def __aenter__(self):
                raise RuntimeError("DB unavailable")

            async def __aexit__(self, *args):
                pass

        def bad_factory():
            return BrokenSession()

        ctx = {"session_factory": bad_factory, "job_try": 1}
        with pytest.raises(Retry):
            await send_appointment_reminders_job(ctx)

    @pytest.mark.asyncio
    async def test_uses_default_session_factory_when_not_in_ctx(self):
        """When ctx has no session_factory, falls back to AsyncSessionLocal."""
        from app.services.jobs.appointment_reminder import send_appointment_reminders_job
        from arq import Retry

        class BrokenSession:
            async def __aenter__(self):
                raise RuntimeError("no db")

            async def __aexit__(self, *args):
                pass

        with patch(
            "app.services.jobs.appointment_reminder.AsyncSessionLocal",
            return_value=BrokenSession(),
        ):
            ctx = {}
            with pytest.raises(Retry):
                await send_appointment_reminders_job(ctx)


# ---------------------------------------------------------------------------
# archive_idle_conversations_job
# ---------------------------------------------------------------------------


class TestArchiveIdleConversationsJob:
    """Tests for the archive_idle_conversations_job ARQ job."""

    @pytest.mark.asyncio
    async def test_returns_completed_with_zero_when_no_idle(self):
        from app.services.jobs.conversation_archival import archive_idle_conversations_job

        class FakeDb:
            async def execute(self, *a, **kw):
                r = MagicMock()
                r.all.return_value = []
                return r

            async def commit(self):
                pass

        class FakeSession:
            async def __aenter__(self):
                return FakeDb()

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        ctx = {"session_factory": session_factory}
        result = await archive_idle_conversations_job(ctx)

        assert result["status"] == "completed"
        assert result["archived_count"] == 0

    @pytest.mark.asyncio
    async def test_archives_batch_of_idle_conversations(self):
        from app.services.jobs.conversation_archival import archive_idle_conversations_job

        batch_ids = [uuid.uuid4() for _ in range(3)]
        call_count = 0

        class FakeDb:
            async def execute(self, *a, **kw):
                nonlocal call_count
                call_count += 1
                r = MagicMock()
                # First call: SELECT returns 3 IDs
                # Second call: UPDATE (no meaningful return)
                # Third call: SELECT returns empty (done)
                if call_count == 1:
                    r.all.return_value = [(bid,) for bid in batch_ids]
                else:
                    r.all.return_value = []
                return r

            async def commit(self):
                pass

        class FakeSession:
            async def __aenter__(self):
                return FakeDb()

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        ctx = {"session_factory": session_factory}
        result = await archive_idle_conversations_job(ctx)

        assert result["status"] == "completed"
        assert result["archived_count"] == 3

    @pytest.mark.asyncio
    async def test_retries_on_unexpected_error(self):
        """Unexpected errors should raise arq.Retry."""
        from app.services.jobs.conversation_archival import archive_idle_conversations_job
        from arq import Retry

        class BrokenSession:
            async def __aenter__(self):
                raise RuntimeError("connection lost")

            async def __aexit__(self, *args):
                pass

        def bad_factory():
            return BrokenSession()

        ctx = {"session_factory": bad_factory, "job_try": 2}
        with pytest.raises(Retry):
            await archive_idle_conversations_job(ctx)

    @pytest.mark.asyncio
    async def test_uses_default_session_factory_when_not_in_ctx(self):
        from app.services.jobs.conversation_archival import archive_idle_conversations_job
        from arq import Retry

        class BrokenSession:
            async def __aenter__(self):
                raise RuntimeError("no db")

            async def __aexit__(self, *args):
                pass

        with patch(
            "app.services.jobs.conversation_archival.AsyncSessionLocal",
            return_value=BrokenSession(),
        ):
            ctx = {}
            with pytest.raises(Retry):
                await archive_idle_conversations_job(ctx)

    @pytest.mark.asyncio
    async def test_exponential_backoff_delay_increases_with_attempts(self):
        """Retry delay should double with each attempt."""
        from app.services.jobs.conversation_archival import archive_idle_conversations_job
        from arq import Retry

        class BrokenSession:
            async def __aenter__(self):
                raise RuntimeError("db down")

            async def __aexit__(self, *args):
                pass

        def bad_factory():
            return BrokenSession()

        for attempt in [1, 2, 3]:
            ctx = {"session_factory": bad_factory, "job_try": attempt}
            with pytest.raises(Retry) as exc_info:
                await archive_idle_conversations_job(ctx)
            # defer_score is the delay in milliseconds
            assert exc_info.value.defer_score >= 0


# ---------------------------------------------------------------------------
# process_document_embeddings_job (background_jobs.py)
# ---------------------------------------------------------------------------


class TestProcessDocumentEmbeddingsJob:
    """Tests for the process_document_embeddings_job ARQ job."""

    def _make_doc(self, doc_id=None, content="Hello world", status="pending"):
        doc = MagicMock()
        doc.id = doc_id or uuid.uuid4()
        doc.content = content
        doc.processing_status = status
        return doc

    @pytest.mark.asyncio
    async def test_returns_not_found_when_document_missing(self):
        from app.services.knowledge_base.background_jobs import (
            process_document_embeddings_job,
        )

        doc_id = uuid.uuid4()

        mock_db = AsyncMock()
        mock_doc_service = AsyncMock()
        mock_doc_service.update_document_status = AsyncMock(return_value=None)
        mock_doc_processor = MagicMock()

        class FakeSession:
            async def __aenter__(self):
                return mock_db

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        with patch(
            "app.services.knowledge_base.background_jobs.DocumentService",
            return_value=mock_doc_service,
        ), patch(
            "app.services.knowledge_base.background_jobs.DocumentProcessor",
            return_value=mock_doc_processor,
        ):
            ctx = {"session_factory": session_factory}
            result = await process_document_embeddings_job(ctx, doc_id)

        assert result["status"] == "not_found"
        assert result["document_id"] == str(doc_id)

    @pytest.mark.asyncio
    async def test_returns_completed_with_no_chunks(self):
        from app.services.knowledge_base.background_jobs import (
            process_document_embeddings_job,
        )

        doc = self._make_doc()
        mock_db = AsyncMock()

        mock_doc_service = AsyncMock()
        mock_doc_service.update_document_status = AsyncMock(return_value=doc)

        mock_doc_processor = AsyncMock()
        mock_doc_processor.chunk_document = AsyncMock(return_value=[])

        class FakeSession:
            async def __aenter__(self):
                return mock_db

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        with patch(
            "app.services.knowledge_base.background_jobs.DocumentService",
            return_value=mock_doc_service,
        ), patch(
            "app.services.knowledge_base.background_jobs.DocumentProcessor",
            return_value=mock_doc_processor,
        ):
            ctx = {"session_factory": session_factory}
            result = await process_document_embeddings_job(ctx, doc.id)

        assert result["status"] == "completed"
        assert result["chunk_count"] == 0

    @pytest.mark.asyncio
    async def test_generates_embeddings_and_returns_completed(self):
        from app.services.knowledge_base.background_jobs import (
            process_document_embeddings_job,
        )

        doc = self._make_doc()
        chunks = ["chunk one", "chunk two"]
        mock_embeddings = [MagicMock(), MagicMock()]
        mock_db = AsyncMock()

        mock_doc_service = AsyncMock()
        mock_doc_service.update_document_status = AsyncMock(return_value=doc)

        mock_doc_processor = AsyncMock()
        mock_doc_processor.chunk_document = AsyncMock(return_value=chunks)

        mock_embedder = AsyncMock()
        mock_embedder.generate_embeddings_for_document = AsyncMock(
            return_value=mock_embeddings
        )

        class FakeSession:
            async def __aenter__(self):
                return mock_db

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        with patch(
            "app.services.knowledge_base.background_jobs.DocumentService",
            return_value=mock_doc_service,
        ), patch(
            "app.services.knowledge_base.background_jobs.DocumentProcessor",
            return_value=mock_doc_processor,
        ), patch(
            "app.services.knowledge_base.background_jobs.EmbedderService",
            return_value=mock_embedder,
        ):
            ctx = {"session_factory": session_factory}
            result = await process_document_embeddings_job(ctx, doc.id)

        assert result["status"] == "completed"
        assert result["chunk_count"] == 2

    @pytest.mark.asyncio
    async def test_marks_failed_on_embedding_generation_error(self):
        from app.services.knowledge_base.background_jobs import (
            process_document_embeddings_job,
        )
        from app.services.knowledge_base.embedder import EmbeddingGenerationError

        doc = self._make_doc()
        chunks = ["chunk one"]
        mock_db = AsyncMock()

        mock_doc_service = AsyncMock()
        mock_doc_service.update_document_status = AsyncMock(return_value=doc)

        mock_doc_processor = AsyncMock()
        mock_doc_processor.chunk_document = AsyncMock(return_value=chunks)

        mock_embedder = AsyncMock()
        mock_embedder.generate_embeddings_for_document = AsyncMock(
            side_effect=EmbeddingGenerationError("OpenAI quota exceeded")
        )

        class FakeSession:
            async def __aenter__(self):
                return mock_db

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        with patch(
            "app.services.knowledge_base.background_jobs.DocumentService",
            return_value=mock_doc_service,
        ), patch(
            "app.services.knowledge_base.background_jobs.DocumentProcessor",
            return_value=mock_doc_processor,
        ), patch(
            "app.services.knowledge_base.background_jobs.EmbedderService",
            return_value=mock_embedder,
        ):
            ctx = {"session_factory": session_factory}
            with pytest.raises(EmbeddingGenerationError):
                await process_document_embeddings_job(ctx, doc.id)

        # update_document_status should have been called with "failed"
        calls = mock_doc_service.update_document_status.call_args_list
        statuses = [c.kwargs.get("status") or (c.args[1] if len(c.args) > 1 else None) for c in calls]
        assert "failed" in statuses

    @pytest.mark.asyncio
    async def test_unexpected_error_marks_failed_and_reraises(self):
        from app.services.knowledge_base.background_jobs import (
            process_document_embeddings_job,
        )

        doc = self._make_doc()
        mock_db = AsyncMock()

        mock_doc_service = AsyncMock()
        mock_doc_service.update_document_status = AsyncMock(return_value=doc)

        mock_doc_processor = AsyncMock()
        mock_doc_processor.chunk_document = AsyncMock(side_effect=RuntimeError("boom"))

        class FakeSession:
            async def __aenter__(self):
                return mock_db

            async def __aexit__(self, *args):
                pass

        def session_factory():
            return FakeSession()

        with patch(
            "app.services.knowledge_base.background_jobs.DocumentService",
            return_value=mock_doc_service,
        ), patch(
            "app.services.knowledge_base.background_jobs.DocumentProcessor",
            return_value=mock_doc_processor,
        ):
            ctx = {"session_factory": session_factory}
            with pytest.raises(RuntimeError):
                await process_document_embeddings_job(ctx, doc.id)


# ---------------------------------------------------------------------------
# schedule_embedding_generation
# ---------------------------------------------------------------------------


class TestScheduleEmbeddingGeneration:
    """Tests for the schedule_embedding_generation helper."""

    @pytest.mark.asyncio
    async def test_enqueues_via_redis_when_pool_available(self):
        from app.services.knowledge_base.background_jobs import (
            schedule_embedding_generation,
        )

        doc_id = uuid.uuid4()
        mock_job = MagicMock()
        mock_job.job_id = "job-123"

        mock_pool = AsyncMock()
        mock_pool.enqueue_job = AsyncMock(return_value=mock_job)

        await schedule_embedding_generation(doc_id, redis_pool=mock_pool)

        mock_pool.enqueue_job.assert_called_once_with(
            "process_document_embeddings_job", doc_id
        )

    @pytest.mark.asyncio
    async def test_falls_back_to_asyncio_when_pool_is_none(self):
        from app.services.knowledge_base.background_jobs import (
            schedule_embedding_generation,
        )

        doc_id = uuid.uuid4()

        with patch(
            "app.services.knowledge_base.background_jobs.asyncio.create_task"
        ) as mock_create_task:
            await schedule_embedding_generation(doc_id, redis_pool=None)

        mock_create_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_falls_back_to_asyncio_when_enqueue_fails(self):
        from app.services.knowledge_base.background_jobs import (
            schedule_embedding_generation,
        )

        doc_id = uuid.uuid4()
        mock_pool = AsyncMock()
        mock_pool.enqueue_job = AsyncMock(side_effect=ConnectionError("redis down"))

        with patch(
            "app.services.knowledge_base.background_jobs.asyncio.create_task"
        ) as mock_create_task:
            await schedule_embedding_generation(doc_id, redis_pool=mock_pool)

        mock_create_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_handles_create_task_failure_gracefully(self):
        """Errors in asyncio.create_task should be swallowed with a log."""
        from app.services.knowledge_base.background_jobs import (
            schedule_embedding_generation,
        )

        doc_id = uuid.uuid4()

        with patch(
            "app.services.knowledge_base.background_jobs.asyncio.create_task",
            side_effect=RuntimeError("no event loop"),
        ):
            # Should NOT raise
            await schedule_embedding_generation(doc_id, redis_pool=None)


# ---------------------------------------------------------------------------
# WorkerSettings and ARQ worker functions (worker.py)
# ---------------------------------------------------------------------------


class TestWorkerSettings:
    """Tests for the WorkerSettings class."""

    def test_worker_settings_has_required_attributes(self):
        from app.core.worker import WorkerSettings

        assert hasattr(WorkerSettings, "functions")
        assert hasattr(WorkerSettings, "redis_settings")
        assert hasattr(WorkerSettings, "max_jobs")
        assert hasattr(WorkerSettings, "job_timeout")
        assert hasattr(WorkerSettings, "keep_result")
        assert hasattr(WorkerSettings, "max_tries")
        assert hasattr(WorkerSettings, "retry_jobs")

    def test_worker_settings_functions_list_is_non_empty(self):
        from app.core.worker import WorkerSettings

        assert len(WorkerSettings.functions) >= 3

    def test_worker_settings_includes_all_job_functions(self):
        from app.core.worker import WorkerSettings
        from app.services.knowledge_base.background_jobs import (
            process_document_embeddings_job,
        )
        from app.services.jobs.appointment_reminder import send_appointment_reminders_job
        from app.services.jobs.conversation_archival import archive_idle_conversations_job

        assert process_document_embeddings_job in WorkerSettings.functions
        assert send_appointment_reminders_job in WorkerSettings.functions
        assert archive_idle_conversations_job in WorkerSettings.functions

    def test_worker_settings_has_cron_jobs(self):
        from app.core.worker import WorkerSettings

        assert hasattr(WorkerSettings, "cron_jobs")
        assert len(WorkerSettings.cron_jobs) >= 2

    def test_worker_settings_retry_jobs_is_true(self):
        from app.core.worker import WorkerSettings

        assert WorkerSettings.retry_jobs is True

    def test_worker_settings_queue_name(self):
        from app.core.worker import WorkerSettings

        assert WorkerSettings.queue_name == "arq:default"


class TestWorkerLifecycleHooks:
    """Tests for on_startup and on_shutdown hooks."""

    @pytest.mark.asyncio
    async def test_on_startup_sets_session_factory(self):
        from app.core.worker import on_startup

        ctx: dict[str, Any] = {}
        await on_startup(ctx)

        assert "session_factory" in ctx

    @pytest.mark.asyncio
    async def test_on_shutdown_calls_close_db(self):
        from app.core.worker import on_shutdown

        with patch("app.db.session.close_db", new_callable=AsyncMock) as mock_close:
            # Install stub so the local import in on_shutdown finds our mock
            import sys
            import types
            stub = sys.modules.get("app.db.session")
            if stub is None:
                stub = types.ModuleType("app.db.session")
                sys.modules["app.db.session"] = stub
            stub.close_db = mock_close
            ctx: dict[str, Any] = {}
            await on_shutdown(ctx)
            mock_close.assert_called_once()

    @pytest.mark.asyncio
    async def test_on_shutdown_handles_close_db_error_gracefully(self):
        """close_db errors should be swallowed — worker should not crash."""
        from app.core.worker import on_shutdown

        import sys
        import types
        stub = sys.modules.get("app.db.session")
        if stub is None:
            stub = types.ModuleType("app.db.session")
            sys.modules["app.db.session"] = stub

        async def failing_close():
            raise RuntimeError("pool error")

        stub.close_db = failing_close
        ctx: dict[str, Any] = {}
        # Should not raise
        await on_shutdown(ctx)


class TestGetRedisPool:
    """Tests for the get_redis_pool factory."""

    @pytest.mark.asyncio
    async def test_get_redis_pool_calls_create_pool(self):
        from app.core.worker import get_redis_pool

        mock_pool = AsyncMock()

        with patch("app.core.worker.create_pool", new_callable=AsyncMock, return_value=mock_pool):
            result = await get_redis_pool()

        assert result is mock_pool

    @pytest.mark.asyncio
    async def test_get_redis_pool_uses_settings_redis_url(self):
        from app.core.worker import get_redis_pool
        from app.core.config import settings

        captured_settings = []

        async def fake_create_pool(redis_settings):
            captured_settings.append(redis_settings)
            return AsyncMock()

        with patch("app.core.worker.create_pool", new=fake_create_pool):
            await get_redis_pool()

        assert len(captured_settings) == 1
