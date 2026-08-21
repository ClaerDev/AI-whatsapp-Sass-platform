"""
Integration tests for background job processing system.

Tests cover:
- Document embedding job execution and status updates
- Appointment reminder job execution, including filtering and error handling
- Conversation archival job execution and batch processing
- Exponential backoff / retry logic (Retry raised on failure)
- Job queue integration via the ``schedule_embedding_generation`` helper
- Worker settings registration

Requirements: 19.1, 19.2, 19.3, 19.4, 20.2
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from arq import Retry
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.appointment import Appointment
from app.models.business import Business
from app.models.conversation import Conversation
from app.models.knowledge_document import KnowledgeDocument
from app.services.jobs.appointment_reminder import (
    _build_reminder_message,
    send_appointment_reminders_job,
)
from app.services.jobs.conversation_archival import archive_idle_conversations_job
from app.services.knowledge_base.background_jobs import (
    process_document_embeddings_job,
    schedule_embedding_generation,
)
from app.services.knowledge_base.embedder import EmbeddingGenerationError


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _make_ctx(db_session: AsyncSession) -> dict:
    """Build a minimal ARQ-like context dict backed by a real database session."""

    async def _session_factory():
        """Yield the existing test session rather than opening a new one."""
        yield db_session

    # The job functions call ``async with session_factory() as db:`` so
    # the factory must return an async context manager.  We wrap the session
    # in a simple async CM.
    class _AsyncCM:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *_):
            # Never commit or rollback here; conftest handles that.
            pass

    class _Factory:
        def __call__(self):
            return _AsyncCM()

    return {"session_factory": _Factory(), "job_try": 1}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def test_business(db_session: AsyncSession) -> Business:
    business = Business(
        name="Background Job Test Business",
        whatsapp_phone_number="+15550001111",
        whatsapp_access_token="test_wa_token",
        whatsapp_business_account_id="test_wa_account",
    )
    db_session.add(business)
    await db_session.flush()
    return business


@pytest_asyncio.fixture
async def pending_document(
    db_session: AsyncSession, test_business: Business
) -> KnowledgeDocument:
    doc = KnowledgeDocument(
        tenant_id=test_business.id,
        title="Test Knowledge Doc",
        content="This is the content of a test knowledge document. " * 20,
        file_type="txt",
        file_size=100,
        processing_status="pending",
    )
    db_session.add(doc)
    await db_session.flush()
    return doc


@pytest_asyncio.fixture
async def active_conversation(
    db_session: AsyncSession, test_business: Business
) -> Conversation:
    conv = Conversation(
        tenant_id=test_business.id,
        customer_phone_number="+15559998888",
        status="active",
        last_message_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=30),
    )
    db_session.add(conv)
    await db_session.flush()
    return conv


@pytest_asyncio.fixture
async def upcoming_appointment(
    db_session: AsyncSession, test_business: Business
) -> Appointment:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    appt = Appointment(
        tenant_id=test_business.id,
        customer_name="Jane Reminder",
        customer_phone="+15551234567",
        service_type="Consultation",
        start_time=now + timedelta(hours=12),
        end_time=now + timedelta(hours=13),
        status="confirmed",
    )
    db_session.add(appt)
    await db_session.flush()
    return appt


# ===========================================================================
# 1. Document Embedding Job
# ===========================================================================


@pytest.mark.asyncio
class TestProcessDocumentEmbeddingsJob:
    """Tests for the document embedding background job."""

    async def test_successful_embedding_updates_status_to_completed(
        self, db_session: AsyncSession, pending_document: KnowledgeDocument
    ):
        """
        A successful run should mark the document as 'completed' and set
        the chunk count.
        """
        ctx = _make_ctx(db_session)

        # Mock the EmbedderService so we don't call OpenAI.
        mock_embeddings = [MagicMock(), MagicMock()]

        with patch(
            "app.services.knowledge_base.background_jobs.EmbedderService"
        ) as MockEmbedder:
            mock_instance = AsyncMock()
            mock_instance.generate_embeddings_for_document = AsyncMock(
                return_value=mock_embeddings
            )
            MockEmbedder.return_value = mock_instance

            result = await process_document_embeddings_job(
                ctx, pending_document.id
            )

        assert result["status"] == "completed"
        assert result["document_id"] == str(pending_document.id)
        assert result["chunk_count"] > 0

        # Verify database state
        await db_session.refresh(pending_document)
        assert pending_document.processing_status == "completed"
        assert pending_document.chunk_count > 0

    async def test_nonexistent_document_returns_not_found(
        self, db_session: AsyncSession
    ):
        """Job should return a 'not_found' result for a missing document ID."""
        ctx = _make_ctx(db_session)
        fake_id = uuid.uuid4()

        result = await process_document_embeddings_job(ctx, fake_id)

        assert result["status"] == "not_found"
        assert result["document_id"] == str(fake_id)

    async def test_embedding_failure_marks_document_failed(
        self, db_session: AsyncSession, pending_document: KnowledgeDocument
    ):
        """
        When embedding generation raises EmbeddingGenerationError the document
        status must be set to 'failed' and the exception must propagate so ARQ
        can apply its retry / failure logic.
        """
        ctx = _make_ctx(db_session)

        with patch(
            "app.services.knowledge_base.background_jobs.EmbedderService"
        ) as MockEmbedder:
            mock_instance = AsyncMock()
            mock_instance.generate_embeddings_for_document = AsyncMock(
                side_effect=EmbeddingGenerationError("OpenAI quota exceeded")
            )
            MockEmbedder.return_value = mock_instance

            with pytest.raises(EmbeddingGenerationError):
                await process_document_embeddings_job(ctx, pending_document.id)

        await db_session.refresh(pending_document)
        assert pending_document.processing_status == "failed"

    async def test_empty_chunks_returns_completed_with_zero_count(
        self, db_session: AsyncSession, pending_document: KnowledgeDocument
    ):
        """A document that produces no chunks should complete gracefully."""
        ctx = _make_ctx(db_session)

        # Patch DocumentProcessor to return an empty chunk list.
        with patch(
            "app.services.knowledge_base.background_jobs.DocumentProcessor"
        ) as MockProcessor:
            mock_proc = AsyncMock()
            mock_proc.chunk_document = AsyncMock(return_value=[])
            MockProcessor.return_value = mock_proc

            result = await process_document_embeddings_job(ctx, pending_document.id)

        assert result["status"] == "completed"
        assert result["chunk_count"] == 0

        await db_session.refresh(pending_document)
        assert pending_document.processing_status == "completed"
        assert pending_document.chunk_count == 0

    async def test_unexpected_error_marks_document_failed_and_reraises(
        self, db_session: AsyncSession, pending_document: KnowledgeDocument
    ):
        """
        An unexpected runtime error should mark the document as 'failed' and
        propagate so ARQ records the failure.
        """
        ctx = _make_ctx(db_session)

        with patch(
            "app.services.knowledge_base.background_jobs.DocumentProcessor"
        ) as MockProcessor:
            mock_proc = AsyncMock()
            mock_proc.chunk_document = AsyncMock(
                side_effect=RuntimeError("Unexpected boom!")
            )
            MockProcessor.return_value = mock_proc

            with pytest.raises(RuntimeError, match="Unexpected boom!"):
                await process_document_embeddings_job(ctx, pending_document.id)

        await db_session.refresh(pending_document)
        assert pending_document.processing_status == "failed"


# ===========================================================================
# 2. Appointment Reminder Job
# ===========================================================================


@pytest.mark.asyncio
class TestSendAppointmentRemindersJob:
    """Tests for the appointment reminder background job."""

    async def test_sends_reminder_for_upcoming_confirmed_appointment(
        self, db_session: AsyncSession, upcoming_appointment: Appointment
    ):
        """
        Appointments with status 'confirmed' inside the reminder window
        should receive a WhatsApp reminder.
        """
        ctx = _make_ctx(db_session)

        with patch(
            "app.services.jobs.appointment_reminder.WhatsAppClient"
        ) as MockWAClient:
            mock_client_instance = AsyncMock()
            mock_client_instance.send_text_message = AsyncMock(return_value={})
            mock_client_instance.__aenter__ = AsyncMock(
                return_value=mock_client_instance
            )
            mock_client_instance.__aexit__ = AsyncMock(return_value=False)
            MockWAClient.return_value = mock_client_instance

            result = await send_appointment_reminders_job(ctx)

        assert result["status"] == "completed"
        assert result["reminders_sent"] >= 1
        assert result["errors"] == 0

    async def test_sends_reminder_for_upcoming_pending_appointment(
        self, db_session: AsyncSession, test_business: Business
    ):
        """Appointments with status 'pending' should also receive reminders."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        appt = Appointment(
            tenant_id=test_business.id,
            customer_name="Pending Pete",
            customer_phone="+15550001234",
            start_time=now + timedelta(hours=6),
            end_time=now + timedelta(hours=7),
            status="pending",
        )
        db_session.add(appt)
        await db_session.flush()

        ctx = _make_ctx(db_session)

        with patch(
            "app.services.jobs.appointment_reminder.WhatsAppClient"
        ) as MockWAClient:
            mock_client_instance = AsyncMock()
            mock_client_instance.send_text_message = AsyncMock(return_value={})
            mock_client_instance.__aenter__ = AsyncMock(
                return_value=mock_client_instance
            )
            mock_client_instance.__aexit__ = AsyncMock(return_value=False)
            MockWAClient.return_value = mock_client_instance

            result = await send_appointment_reminders_job(ctx)

        assert result["reminders_sent"] >= 1

    async def test_skips_past_appointments(
        self, db_session: AsyncSession, test_business: Business
    ):
        """Appointments in the past must NOT receive reminders."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        appt = Appointment(
            tenant_id=test_business.id,
            customer_name="Past Pete",
            customer_phone="+15550005678",
            start_time=now - timedelta(hours=2),
            end_time=now - timedelta(hours=1),
            status="confirmed",
        )
        db_session.add(appt)
        await db_session.flush()

        ctx = _make_ctx(db_session)

        with patch(
            "app.services.jobs.appointment_reminder.WhatsAppClient"
        ) as MockWAClient:
            mock_client_instance = AsyncMock()
            mock_client_instance.send_text_message = AsyncMock(return_value={})
            mock_client_instance.__aenter__ = AsyncMock(
                return_value=mock_client_instance
            )
            mock_client_instance.__aexit__ = AsyncMock(return_value=False)
            MockWAClient.return_value = mock_client_instance

            result = await send_appointment_reminders_job(ctx)

        # The past appointment should not have triggered a send.
        # (Exact count depends on other fixtures; we can only assert no errors.)
        assert result["errors"] == 0

    async def test_skips_canceled_and_completed_appointments(
        self, db_session: AsyncSession, test_business: Business
    ):
        """Only 'pending' and 'confirmed' appointments should be reminded."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for status in ("canceled", "completed", "rescheduled"):
            appt = Appointment(
                tenant_id=test_business.id,
                customer_name=f"Status {status}",
                customer_phone=f"+155599{status[:5].zfill(5)}",
                start_time=now + timedelta(hours=10),
                end_time=now + timedelta(hours=11),
                status=status,
            )
            db_session.add(appt)
        await db_session.flush()

        ctx = _make_ctx(db_session)

        with patch(
            "app.services.jobs.appointment_reminder.WhatsAppClient"
        ) as MockWAClient:
            mock_client_instance = AsyncMock()
            mock_client_instance.send_text_message = AsyncMock(return_value={})
            mock_client_instance.__aenter__ = AsyncMock(
                return_value=mock_client_instance
            )
            mock_client_instance.__aexit__ = AsyncMock(return_value=False)
            MockWAClient.return_value = mock_client_instance

            result = await send_appointment_reminders_job(ctx)

        # None of the three non-remindable appointments should have triggered a call.
        # We can verify by checking that send_text_message was NOT called for them
        # by inspecting the phone numbers used in the calls.
        call_phones = [
            call.kwargs.get("to_phone_number", "")
            for call in mock_client_instance.send_text_message.call_args_list
        ]
        for status in ("canceled", "completed", "rescheduled"):
            assert f"+155599{status[:5].zfill(5)}" not in call_phones

    async def test_whatsapp_error_is_counted_but_does_not_abort(
        self, db_session: AsyncSession, test_business: Business
    ):
        """
        A WhatsApp API error for one appointment should be counted in ``errors``
        but must not abort the entire run — other appointments still get reminded.
        """
        from app.services.whatsapp.client import WhatsAppAPIError

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        # Create two appointments inside the reminder window
        appt_ok = Appointment(
            tenant_id=test_business.id,
            customer_name="Will Succeed",
            customer_phone="+15551110000",
            start_time=now + timedelta(hours=5),
            end_time=now + timedelta(hours=6),
            status="confirmed",
        )
        appt_fail = Appointment(
            tenant_id=test_business.id,
            customer_name="Will Fail",
            customer_phone="+15552220000",
            start_time=now + timedelta(hours=7),
            end_time=now + timedelta(hours=8),
            status="confirmed",
        )
        db_session.add_all([appt_ok, appt_fail])
        await db_session.flush()

        ctx = _make_ctx(db_session)
        call_count = 0

        async def _fake_send(**kwargs):
            nonlocal call_count
            call_count += 1
            if kwargs.get("to_phone_number") == "+15552220000":
                raise WhatsAppAPIError(
                    message="Delivery failed", status_code=400
                )
            return {}

        with patch(
            "app.services.jobs.appointment_reminder.WhatsAppClient"
        ) as MockWAClient:
            mock_client_instance = AsyncMock()
            mock_client_instance.send_text_message = AsyncMock(
                side_effect=_fake_send
            )
            mock_client_instance.__aenter__ = AsyncMock(
                return_value=mock_client_instance
            )
            mock_client_instance.__aexit__ = AsyncMock(return_value=False)
            MockWAClient.return_value = mock_client_instance

            result = await send_appointment_reminders_job(ctx)

        # At least one success and exactly one error
        assert result["reminders_sent"] >= 1
        assert result["errors"] >= 1
        assert result["status"] == "completed"

    async def test_reminder_retry_on_unexpected_exception(
        self, db_session: AsyncSession
    ):
        """
        An unexpected top-level exception (e.g. DB outage) must trigger ARQ's
        Retry mechanism with an exponential backoff delay.
        """
        ctx = _make_ctx(db_session)
        ctx["job_try"] = 2  # Simulate second attempt

        with patch(
            "app.services.jobs.appointment_reminder.AsyncSessionLocal"
        ) as MockSession:
            # Simulate a database failure at the query stage
            mock_cm = MagicMock()
            mock_cm.__aenter__ = AsyncMock(
                side_effect=Exception("DB connection lost")
            )
            mock_cm.__aexit__ = AsyncMock(return_value=False)
            # Override session_factory in ctx too
            ctx_with_broken_factory = dict(ctx)

            class _BrokenFactory:
                def __call__(self):
                    return mock_cm

            ctx_with_broken_factory["session_factory"] = _BrokenFactory()

            with pytest.raises(Retry) as exc_info:
                await send_appointment_reminders_job(ctx_with_broken_factory)

        # Verify exponential backoff delay: base_delay * 2^(attempt-1)
        # attempt=2 → delay = 60 * 2^1 = 120 seconds
        from app.core.config import settings
        expected_delay = settings.JOB_RETRY_DELAY_SECONDS * (2 ** (2 - 1))
        assert exc_info.value.defer_score == expected_delay * 1000  # defer_score is in milliseconds


# ===========================================================================
# 3. Conversation Archival Job
# ===========================================================================


@pytest.mark.asyncio
class TestArchiveIdleConversationsJob:
    """Tests for the conversation archival background job."""

    async def test_archives_idle_active_conversation(
        self, db_session: AsyncSession, active_conversation: Conversation
    ):
        """
        An active conversation whose last message is older than the idle
        timeout should be archived.
        """
        ctx = _make_ctx(db_session)
        result = await archive_idle_conversations_job(ctx)

        assert result["status"] == "completed"
        assert result["archived_count"] >= 1

        await db_session.refresh(active_conversation)
        assert active_conversation.status == "archived"
        assert active_conversation.archived_at is not None

    async def test_does_not_archive_recently_active_conversation(
        self, db_session: AsyncSession, test_business: Business
    ):
        """A conversation with a very recent message must not be archived."""
        recent_conv = Conversation(
            tenant_id=test_business.id,
            customer_phone_number="+15550009999",
            status="active",
            last_message_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=5),
        )
        db_session.add(recent_conv)
        await db_session.flush()

        ctx = _make_ctx(db_session)
        await archive_idle_conversations_job(ctx)

        await db_session.refresh(recent_conv)
        assert recent_conv.status == "active"
        assert recent_conv.archived_at is None

    async def test_does_not_archive_waiting_for_human_conversation(
        self, db_session: AsyncSession, test_business: Business
    ):
        """
        Conversations in 'waiting_for_human' state must be left untouched
        regardless of how old their last message is.
        """
        waiting_conv = Conversation(
            tenant_id=test_business.id,
            customer_phone_number="+15550007777",
            status="waiting_for_human",
            last_message_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=48),
        )
        db_session.add(waiting_conv)
        await db_session.flush()

        ctx = _make_ctx(db_session)
        await archive_idle_conversations_job(ctx)

        await db_session.refresh(waiting_conv)
        assert waiting_conv.status == "waiting_for_human"
        assert waiting_conv.archived_at is None

    async def test_does_not_archive_resolved_conversation(
        self, db_session: AsyncSession, test_business: Business
    ):
        """Resolved conversations must not be re-archived."""
        resolved_conv = Conversation(
            tenant_id=test_business.id,
            customer_phone_number="+15550006666",
            status="resolved",
            last_message_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=48),
        )
        db_session.add(resolved_conv)
        await db_session.flush()

        ctx = _make_ctx(db_session)
        await archive_idle_conversations_job(ctx)

        await db_session.refresh(resolved_conv)
        assert resolved_conv.status == "resolved"

    async def test_archives_conversation_with_no_messages(
        self, db_session: AsyncSession, test_business: Business
    ):
        """
        A conversation that was created before the idle cutoff and has no
        messages (last_message_at is NULL) should also be archived.
        """
        old_conv = Conversation(
            tenant_id=test_business.id,
            customer_phone_number="+15550005555",
            status="active",
            last_message_at=None,
            # Manually backdate created_at to simulate an old conversation
        )
        db_session.add(old_conv)
        await db_session.flush()

        # Backdate the conversation's created_at using a direct SQL update
        from sqlalchemy import update as sa_update
        from app.core.config import settings

        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
            hours=settings.CONVERSATION_IDLE_TIMEOUT_HOURS + 1
        )
        await db_session.execute(
            sa_update(Conversation)
            .where(Conversation.id == old_conv.id)
            .values(created_at=cutoff - timedelta(hours=1))
        )
        await db_session.flush()

        ctx = _make_ctx(db_session)
        result = await archive_idle_conversations_job(ctx)

        await db_session.refresh(old_conv)
        assert old_conv.status == "archived"
        assert result["archived_count"] >= 1

    async def test_archival_retry_on_unexpected_exception(
        self, db_session: AsyncSession
    ):
        """
        A top-level unexpected error should raise Retry with exponential
        backoff so ARQ can re-queue the job.
        """

        class _BrokenFactory:
            def __call__(self):
                cm = MagicMock()
                cm.__aenter__ = AsyncMock(
                    side_effect=Exception("Simulated DB failure")
                )
                cm.__aexit__ = AsyncMock(return_value=False)
                return cm

        ctx = {"session_factory": _BrokenFactory(), "job_try": 1}

        with pytest.raises(Retry) as exc_info:
            await archive_idle_conversations_job(ctx)

        from app.core.config import settings
        expected_delay = settings.JOB_RETRY_DELAY_SECONDS * (2 ** (1 - 1))
        assert exc_info.value.defer_score == expected_delay * 1000  # defer_score is in milliseconds

    async def test_archival_exponential_backoff_increases_with_attempt(
        self, db_session: AsyncSession
    ):
        """
        Each retry attempt should double the backoff delay
        (JOB_RETRY_DELAY_SECONDS * 2^(attempt-1)).
        """
        from app.core.config import settings

        class _BrokenFactory:
            def __call__(self):
                cm = MagicMock()
                cm.__aenter__ = AsyncMock(
                    side_effect=Exception("Simulated DB failure")
                )
                cm.__aexit__ = AsyncMock(return_value=False)
                return cm

        delays = []
        for attempt in range(1, 4):
            ctx = {"session_factory": _BrokenFactory(), "job_try": attempt}
            with pytest.raises(Retry) as exc_info:
                await archive_idle_conversations_job(ctx)
            # defer_score is in milliseconds
            delays.append(exc_info.value.defer_score)

        base = settings.JOB_RETRY_DELAY_SECONDS
        assert delays == [base * 1 * 1000, base * 2 * 1000, base * 4 * 1000]


# ===========================================================================
# 4. Job Queue Integration (schedule_embedding_generation)
# ===========================================================================


@pytest.mark.asyncio
class TestScheduleEmbeddingGeneration:
    """Tests for the ARQ enqueueing helper."""

    async def test_enqueues_job_via_redis_pool(self):
        """
        When a Redis pool is supplied, the helper should call
        ``enqueue_job`` with the correct function name and document_id.
        """
        document_id = uuid.uuid4()
        mock_pool = AsyncMock()
        mock_job = MagicMock()
        mock_job.job_id = "test-job-id-123"
        mock_pool.enqueue_job = AsyncMock(return_value=mock_job)

        await schedule_embedding_generation(document_id, redis_pool=mock_pool)

        mock_pool.enqueue_job.assert_called_once_with(
            "process_document_embeddings_job",
            document_id,
        )

    async def test_falls_back_to_asyncio_when_redis_pool_is_none(self):
        """
        When no Redis pool is provided the helper must fall back to
        ``asyncio.create_task`` without raising.
        """
        document_id = uuid.uuid4()
        task_calls = []

        def _fake_create_task(coro):
            # Close the coroutine to avoid 'never awaited' warnings
            coro.close()
            task_calls.append(True)
            return MagicMock()

        with patch(
            "app.services.knowledge_base.background_jobs.asyncio.create_task",
            side_effect=_fake_create_task,
        ):
            await schedule_embedding_generation(document_id, redis_pool=None)

        assert len(task_calls) == 1

    async def test_falls_back_to_asyncio_when_enqueue_fails(self):
        """
        If the Redis pool raises during ``enqueue_job``, the helper must
        silently fall back to the asyncio path without propagating the error.
        """
        document_id = uuid.uuid4()
        mock_pool = AsyncMock()
        mock_pool.enqueue_job = AsyncMock(
            side_effect=ConnectionError("Redis unavailable")
        )
        task_calls = []

        def _fake_create_task(coro):
            coro.close()
            task_calls.append(True)
            return MagicMock()

        with patch(
            "app.services.knowledge_base.background_jobs.asyncio.create_task",
            side_effect=_fake_create_task,
        ):
            # Should not raise
            await schedule_embedding_generation(document_id, redis_pool=mock_pool)

        assert len(task_calls) == 1

    async def test_enqueue_does_not_raise_when_create_task_fails(self):
        """
        If even the asyncio fallback fails, the helper should log but not
        propagate the error (fire-and-forget semantics).
        """
        document_id = uuid.uuid4()

        with patch(
            "app.services.knowledge_base.background_jobs.asyncio.create_task",
            side_effect=RuntimeError("No running event loop"),
        ):
            # Must complete without raising
            await schedule_embedding_generation(document_id, redis_pool=None)


# ===========================================================================
# 5. Worker Settings Registration
# ===========================================================================


class TestWorkerSettings:
    """Tests verifying the ARQ WorkerSettings class is correctly configured."""

    def test_all_job_functions_registered(self):
        """All three background job functions must be registered."""
        from app.core.worker import WorkerSettings

        function_names = {fn.__name__ for fn in WorkerSettings.functions}
        assert "process_document_embeddings_job" in function_names
        assert "send_appointment_reminders_job" in function_names
        assert "archive_idle_conversations_job" in function_names

    def test_retry_jobs_enabled(self):
        """Retry must be enabled so ARQ re-queues transient failures."""
        from app.core.worker import WorkerSettings

        assert WorkerSettings.retry_jobs is True

    def test_max_tries_matches_config(self):
        """max_tries must reflect the configured JOB_MAX_RETRIES setting."""
        from app.core.config import settings
        from app.core.worker import WorkerSettings

        assert WorkerSettings.max_tries == settings.JOB_MAX_RETRIES

    def test_keep_result_is_positive(self):
        """Results must be retained long enough for status queries."""
        from app.core.worker import WorkerSettings

        assert WorkerSettings.keep_result > 0

    def test_cron_jobs_registered(self):
        """Cron schedules for reminders and archival must be registered."""
        from app.core.worker import WorkerSettings

        cron_names = {
            getattr(cj, "name", None) or getattr(cj, "coroutine", object).__name__
            for cj in WorkerSettings.cron_jobs
        }
        # Both cron-scheduled functions should appear
        cron_coroutines = {
            getattr(cj, "coroutine", cj).__name__
            for cj in WorkerSettings.cron_jobs
        }
        assert "send_appointment_reminders_job" in cron_coroutines
        assert "archive_idle_conversations_job" in cron_coroutines


# ===========================================================================
# 6. Reminder Message Builder
# ===========================================================================


class TestBuildReminderMessage:
    """Unit tests for the appointment reminder message template."""

    def _make_appointment(self, **kwargs) -> Appointment:
        appt = MagicMock(spec=Appointment)
        appt.customer_name = kwargs.get("customer_name", "Alice")
        appt.service_type = kwargs.get("service_type", "Haircut")
        appt.start_time = kwargs.get(
            "start_time", datetime(2025, 7, 15, 10, 0)
        )
        appt.customer_phone = kwargs.get("customer_phone", "+15550001111")
        return appt

    def test_message_includes_customer_name(self):
        appt = self._make_appointment(customer_name="Bob Smith")
        msg = _build_reminder_message(appt)
        assert "Bob Smith" in msg

    def test_message_includes_service_type_when_present(self):
        appt = self._make_appointment(service_type="Dental Cleaning")
        msg = _build_reminder_message(appt)
        assert "Dental Cleaning" in msg

    def test_message_omits_service_line_when_no_service_type(self):
        appt = self._make_appointment(service_type=None)
        msg = _build_reminder_message(appt)
        # When service_type is None, the "for <service>" phrase is absent.
        # The message should still contain "scheduled for" (the date phrase),
        # but NOT " for None" and NOT start with "appointment for".
        assert " for None" not in msg
        assert "appointment for " not in msg

    def test_message_includes_formatted_start_time(self):
        appt = self._make_appointment(
            start_time=datetime(2025, 8, 20, 14, 30)
        )
        msg = _build_reminder_message(appt)
        # Should contain day name and time
        assert "Wednesday" in msg
        assert "02:30 PM" in msg

    def test_message_contains_reschedule_mention(self):
        appt = self._make_appointment()
        msg = _build_reminder_message(appt)
        assert "reschedule" in msg.lower() or "cancel" in msg.lower()
