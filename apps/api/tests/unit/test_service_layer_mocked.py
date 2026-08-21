"""Unit tests for service layer using mocked database sessions.

Covers ConversationService, MessageService, LeadService, and AppointmentService
with async mock DB to achieve coverage without requiring a live PostgreSQL instance.

Requirements: 12.1-12.5, 13.1-13.5, 18.1-18.5, 20.1
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── ConversationService ──────────────────────────────────────────────────────


class TestConversationServiceMocked:
    """Unit tests for ConversationService using a mocked AsyncSession."""

    @pytest.fixture
    def db(self):
        session = AsyncMock()
        session.add = MagicMock()
        return session

    @pytest.fixture
    def service(self, db):
        from app.services.conversation_service import ConversationService
        return ConversationService(db)

    # ── create_conversation ──────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_create_conversation_raises_on_missing_tenant_id(self, service):
        with pytest.raises(ValueError, match="tenant_id is required"):
            await service.create_conversation(
                tenant_id=None,
                customer_phone="+1234567890",
            )

    @pytest.mark.asyncio
    async def test_create_conversation_raises_on_empty_phone(self, service):
        with pytest.raises(ValueError, match="customer_phone is required"):
            await service.create_conversation(
                tenant_id=uuid.uuid4(),
                customer_phone="   ",
            )

    @pytest.mark.asyncio
    async def test_create_conversation_returns_existing_active(self, service, db):
        from app.models.conversation import Conversation

        tenant_id = uuid.uuid4()
        existing = Conversation(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            customer_phone_number="+1234567890",
            status="active",
        )

        # Simulate "no active conversation" returning the existing one
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = existing
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.create_conversation(
            tenant_id=tenant_id,
            customer_phone="+1234567890",
        )

        assert result is existing
        db.add.assert_not_called()

    @pytest.mark.asyncio
    async def test_create_conversation_creates_new_when_none_exist(self, service, db):
        from app.models.conversation import Conversation

        tenant_id = uuid.uuid4()

        # First execute call returns no existing conversation
        no_result = MagicMock()
        no_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=no_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        result = await service.create_conversation(
            tenant_id=tenant_id,
            customer_phone="+1234567890",
            customer_name="John Doe",
        )

        db.add.assert_called_once()
        db.commit.assert_called_once()
        db.refresh.assert_called_once()

    @pytest.mark.asyncio
    async def test_create_conversation_strips_whitespace(self, service, db):
        from app.models.conversation import Conversation

        tenant_id = uuid.uuid4()
        no_result = MagicMock()
        no_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=no_result)
        db.commit = AsyncMock()

        added_obj = None

        def capture_add(obj):
            nonlocal added_obj
            added_obj = obj

        db.add = MagicMock(side_effect=capture_add)
        db.refresh = AsyncMock()

        await service.create_conversation(
            tenant_id=tenant_id,
            customer_phone="  +1234567890  ",
            customer_name="  Jane  ",
        )

        assert added_obj is not None
        assert added_obj.customer_phone_number == "+1234567890"
        assert added_obj.customer_name == "Jane"

    # ── get_conversation ─────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_get_conversation_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.get_conversation(uuid.uuid4(), uuid.uuid4())
        assert result is None

    @pytest.mark.asyncio
    async def test_get_conversation_returns_conversation_when_found(self, service, db):
        from app.models.conversation import Conversation

        tenant_id = uuid.uuid4()
        conv = Conversation(id=uuid.uuid4(), tenant_id=tenant_id, status="active")
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = conv
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.get_conversation(conv.id, tenant_id)
        assert result is conv

    # ── update_conversation_status ───────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_update_conversation_status_invalid_raises(self, service):
        with pytest.raises(ValueError, match="Invalid status"):
            await service.update_conversation_status(
                conversation_id=uuid.uuid4(),
                tenant_id=uuid.uuid4(),
                new_status="flying",
            )

    @pytest.mark.asyncio
    async def test_update_conversation_status_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.update_conversation_status(
            conversation_id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
            new_status="resolved",
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_update_conversation_status_sets_archived_at(self, service, db):
        from app.models.conversation import Conversation

        tenant_id = uuid.uuid4()
        conv = Conversation(id=uuid.uuid4(), tenant_id=tenant_id, status="active")
        conv.archived_at = None

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = conv
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.update_conversation_status(
            conversation_id=conv.id,
            tenant_id=tenant_id,
            new_status="archived",
        )

        assert conv.status == "archived"
        assert conv.archived_at is not None

    @pytest.mark.asyncio
    async def test_update_conversation_status_clears_archived_at_when_unarchiving(self, service, db):
        from app.models.conversation import Conversation

        tenant_id = uuid.uuid4()
        conv = Conversation(id=uuid.uuid4(), tenant_id=tenant_id, status="archived")
        conv.archived_at = datetime.now(timezone.utc)

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = conv
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.update_conversation_status(
            conversation_id=conv.id,
            tenant_id=tenant_id,
            new_status="active",
        )

        assert conv.status == "active"
        assert conv.archived_at is None

    # ── list_conversations ───────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_list_conversations_returns_list(self, service, db):
        from app.models.conversation import Conversation

        tenant_id = uuid.uuid4()
        conversations = [
            Conversation(id=uuid.uuid4(), tenant_id=tenant_id, status="active"),
            Conversation(id=uuid.uuid4(), tenant_id=tenant_id, status="active"),
        ]
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = conversations
        mock_result.scalars.return_value = mock_scalars
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.list_conversations(tenant_id=tenant_id)
        assert len(result) == 2

    # ── count_conversations_by_status ────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_count_conversations_by_status(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one.return_value = 5
        db.execute = AsyncMock(return_value=mock_result)

        count = await service.count_conversations_by_status(
            tenant_id=uuid.uuid4(), status="active"
        )
        assert count == 5

    # ── update_last_message_time ─────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_update_last_message_time_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.update_last_message_time(
            conversation_id=uuid.uuid4(), tenant_id=uuid.uuid4()
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_update_last_message_time_updates_timestamp(self, service, db):
        from app.models.conversation import Conversation

        tenant_id = uuid.uuid4()
        conv = Conversation(id=uuid.uuid4(), tenant_id=tenant_id)
        conv.last_message_at = None

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = conv
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.update_last_message_time(conv.id, tenant_id)
        assert conv.last_message_at is not None


# ── MessageService ──────────────────────────────────────────────────────────


class TestMessageServiceMocked:
    """Unit tests for MessageService using a mocked AsyncSession."""

    @pytest.fixture
    def db(self):
        session = AsyncMock()
        session.add = MagicMock()
        return session

    @pytest.fixture
    def service(self, db):
        from app.services.message_service import MessageService
        return MessageService(db)

    @pytest.fixture
    def sample_conversation(self):
        from app.models.conversation import Conversation
        return Conversation(
            id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
            status="active",
        )

    # ── create_message ───────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_create_message_raises_on_empty_content(self, service):
        with pytest.raises(ValueError, match="content is required"):
            await service.create_message(
                conversation_id=uuid.uuid4(),
                tenant_id=uuid.uuid4(),
                sender_type="customer",
                content="  ",
            )

    @pytest.mark.asyncio
    async def test_create_message_raises_on_invalid_sender_type(self, service):
        with pytest.raises(ValueError, match="Invalid sender_type"):
            await service.create_message(
                conversation_id=uuid.uuid4(),
                tenant_id=uuid.uuid4(),
                sender_type="robot",
                content="Hello",
            )

    @pytest.mark.asyncio
    async def test_create_message_returns_none_when_conversation_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.create_message(
            conversation_id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
            sender_type="ai",
            content="Hello",
        )
        assert result is None
        db.add.assert_not_called()

    @pytest.mark.asyncio
    async def test_create_message_creates_and_updates_conversation(
        self, service, db, sample_conversation
    ):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = sample_conversation
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        old_last_message_at = sample_conversation.last_message_at

        await service.create_message(
            conversation_id=sample_conversation.id,
            tenant_id=sample_conversation.tenant_id,
            sender_type="customer",
            content="Hello!",
        )

        db.add.assert_called_once()
        db.commit.assert_called_once()
        # Verify last_message_at was updated
        assert sample_conversation.last_message_at != old_last_message_at

    @pytest.mark.asyncio
    async def test_create_message_strips_whitespace(self, service, db, sample_conversation):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = sample_conversation
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        added_obj = None
        def capture_add(obj):
            nonlocal added_obj
            added_obj = obj

        db.add = MagicMock(side_effect=capture_add)

        await service.create_message(
            conversation_id=sample_conversation.id,
            tenant_id=sample_conversation.tenant_id,
            sender_type="human",
            content="  Hi there!  ",
        )

        assert added_obj is not None
        assert added_obj.content == "Hi there!"

    # ── get_message ──────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_get_message_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.get_message(uuid.uuid4(), uuid.uuid4())
        assert result is None

    # ── list_messages ────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_list_messages_returns_empty_when_conversation_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.list_messages(
            conversation_id=uuid.uuid4(), tenant_id=uuid.uuid4()
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_list_messages_returns_messages(self, service, db, sample_conversation):
        from app.models.message import Message

        messages = [
            Message(id=uuid.uuid4(), conversation_id=sample_conversation.id, content="A"),
            Message(id=uuid.uuid4(), conversation_id=sample_conversation.id, content="B"),
        ]

        results = [
            MagicMock(scalar_one_or_none=MagicMock(return_value=sample_conversation)),
            MagicMock(scalars=MagicMock(return_value=MagicMock(all=MagicMock(return_value=messages)))),
        ]
        db.execute = AsyncMock(side_effect=results)

        result = await service.list_messages(
            conversation_id=sample_conversation.id,
            tenant_id=sample_conversation.tenant_id,
        )
        assert len(result) == 2

    # ── count_messages ───────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_count_messages_returns_zero_when_conv_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        count = await service.count_messages(uuid.uuid4(), uuid.uuid4())
        assert count == 0

    # ── list_messages_by_sender_type ─────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_list_messages_by_sender_type_invalid_raises(self, service, db, sample_conversation):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = sample_conversation
        db.execute = AsyncMock(return_value=mock_result)

        with pytest.raises(ValueError, match="Invalid sender_type"):
            await service.list_messages_by_sender_type(
                conversation_id=sample_conversation.id,
                tenant_id=sample_conversation.tenant_id,
                sender_type="bot",
            )

    # ── get_latest_message ───────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_get_latest_message_returns_none_when_conv_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.get_latest_message(uuid.uuid4(), uuid.uuid4())
        assert result is None


# ── LeadService ─────────────────────────────────────────────────────────────


class TestLeadServiceMocked:
    """Unit tests for LeadService using a mocked AsyncSession."""

    @pytest.fixture
    def db(self):
        session = AsyncMock()
        session.add = MagicMock()
        return session

    @pytest.fixture
    def service(self, db):
        from app.services.lead_service import LeadService
        return LeadService(db)

    # ── create_lead ──────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_create_lead_raises_on_missing_tenant_id(self, service):
        with pytest.raises(ValueError, match="tenant_id is required"):
            await service.create_lead(
                tenant_id=None, customer_phone="+1234567890"
            )

    @pytest.mark.asyncio
    async def test_create_lead_raises_on_empty_phone(self, service):
        with pytest.raises(ValueError, match="customer_phone is required"):
            await service.create_lead(
                tenant_id=uuid.uuid4(), customer_phone=""
            )

    @pytest.mark.asyncio
    async def test_create_lead_creates_new_when_no_duplicate(self, service, db):
        tenant_id = uuid.uuid4()
        no_result = MagicMock()
        no_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=no_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.create_lead(
            tenant_id=tenant_id, customer_phone="+1234567890"
        )

        db.add.assert_called_once()
        db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_create_lead_updates_existing_on_duplicate_phone(self, service, db):
        from app.models.lead import Lead

        tenant_id = uuid.uuid4()
        existing_lead = Lead(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            customer_phone="+1234567890",
            qualification_status="new",
        )

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = existing_lead
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        result = await service.create_lead(
            tenant_id=tenant_id,
            customer_phone="+1234567890",
            customer_name="John Updated",
            qualification_status="qualified",
        )

        db.add.assert_not_called()  # Should update, not add
        assert existing_lead.customer_name == "John Updated"
        assert existing_lead.qualification_status == "qualified"

    # ── get_lead ─────────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_get_lead_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.get_lead(uuid.uuid4(), uuid.uuid4())
        assert result is None

    @pytest.mark.asyncio
    async def test_get_lead_returns_lead_when_found(self, service, db):
        from app.models.lead import Lead

        tenant_id = uuid.uuid4()
        lead = Lead(id=uuid.uuid4(), tenant_id=tenant_id, customer_phone="+1234567890")
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = lead
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.get_lead(lead.id, tenant_id)
        assert result is lead

    # ── list_leads ───────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_list_leads_returns_list(self, service, db):
        from app.models.lead import Lead

        tenant_id = uuid.uuid4()
        leads = [Lead(id=uuid.uuid4(), tenant_id=tenant_id) for _ in range(3)]
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = leads
        mock_result.scalars.return_value = mock_scalars
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.list_leads(tenant_id=tenant_id)
        assert len(result) == 3

    # ── update_lead ──────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_update_lead_raises_on_invalid_status(self, service):
        with pytest.raises(ValueError, match="Invalid qualification_status"):
            await service.update_lead(
                lead_id=uuid.uuid4(),
                tenant_id=uuid.uuid4(),
                qualification_status="unknown",
            )

    @pytest.mark.asyncio
    async def test_update_lead_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.update_lead(
            lead_id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
            customer_name="New Name",
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_update_lead_updates_fields(self, service, db):
        from app.models.lead import Lead

        tenant_id = uuid.uuid4()
        lead = Lead(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            customer_phone="+1234567890",
            customer_name="Old Name",
        )
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = lead
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.update_lead(
            lead_id=lead.id,
            tenant_id=tenant_id,
            customer_name="New Name",
            customer_email="new@example.com",
            qualification_status="qualified",
        )

        assert lead.customer_name == "New Name"
        assert lead.customer_email == "new@example.com"
        assert lead.qualification_status == "qualified"

    # ── delete_lead ──────────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_delete_lead_returns_false_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.delete_lead(uuid.uuid4(), uuid.uuid4())
        assert result is False

    @pytest.mark.asyncio
    async def test_delete_lead_returns_true_and_deletes(self, service, db):
        from app.models.lead import Lead

        tenant_id = uuid.uuid4()
        lead = Lead(id=uuid.uuid4(), tenant_id=tenant_id, customer_phone="+1234567890")
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = lead
        db.execute = AsyncMock(return_value=mock_result)
        db.delete = AsyncMock()
        db.commit = AsyncMock()

        result = await service.delete_lead(lead.id, tenant_id)
        assert result is True
        db.delete.assert_called_once_with(lead)
        db.commit.assert_called_once()

    # ── count_leads_by_status ────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_count_leads_by_status(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one.return_value = 7
        db.execute = AsyncMock(return_value=mock_result)

        count = await service.count_leads_by_status(
            tenant_id=uuid.uuid4(), qualification_status="qualified"
        )
        assert count == 7


# ── AppointmentService ───────────────────────────────────────────────────────


class TestAppointmentServiceMocked:
    """Unit tests for AppointmentService using a mocked AsyncSession."""

    @pytest.fixture
    def db(self):
        session = AsyncMock()
        session.add = MagicMock()
        return session

    @pytest.fixture
    def service(self, db):
        from app.services.appointment_service import AppointmentService
        return AppointmentService(db)

    @pytest.fixture
    def future_times(self):
        start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1)
        end = start + timedelta(hours=1)
        return start, end

    # ── create_appointment validation ────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_create_raises_on_missing_tenant_id(self, service, future_times):
        start, end = future_times
        with pytest.raises(ValueError, match="tenant_id is required"):
            await service.create_appointment(
                tenant_id=None,
                customer_name="John",
                customer_phone="+1234567890",
                start_time=start,
                end_time=end,
            )

    @pytest.mark.asyncio
    async def test_create_raises_on_empty_customer_name(self, service, future_times):
        start, end = future_times
        with pytest.raises(ValueError, match="customer_name is required"):
            await service.create_appointment(
                tenant_id=uuid.uuid4(),
                customer_name="   ",
                customer_phone="+1234567890",
                start_time=start,
                end_time=end,
            )

    @pytest.mark.asyncio
    async def test_create_raises_when_start_after_end(self, service, future_times):
        start, end = future_times
        with pytest.raises(ValueError, match="start_time must be before end_time"):
            await service.create_appointment(
                tenant_id=uuid.uuid4(),
                customer_name="John",
                customer_phone="+1234567890",
                start_time=end,  # reversed
                end_time=start,
            )

    @pytest.mark.asyncio
    async def test_create_raises_for_past_appointment(self, service):
        past_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)
        past_end = past_start + timedelta(hours=1)
        with pytest.raises(ValueError, match="Cannot create appointments in the past"):
            await service.create_appointment(
                tenant_id=uuid.uuid4(),
                customer_name="John",
                customer_phone="+1234567890",
                start_time=past_start,
                end_time=past_end,
            )

    @pytest.mark.asyncio
    async def test_create_appointment_without_calendar(self, service, db, future_times):
        from app.models.business import Business

        start, end = future_times
        tenant_id = uuid.uuid4()

        # Business hours not configured (None) — skip validation
        business_hours_result = MagicMock()
        business_hours_result.scalar_one_or_none.return_value = None  # no business hours

        # Business without calendar
        business = Business(id=tenant_id, name="Test Biz")
        business.calendar_provider = None
        business.calendar_access_token = None
        business_result = MagicMock()
        business_result.scalar_one_or_none.return_value = business

        db.execute = AsyncMock(side_effect=[business_hours_result, business_result])
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.create_appointment(
            tenant_id=tenant_id,
            customer_name="John",
            customer_phone="+1234567890",
            start_time=start,
            end_time=end,
            create_calendar_event=True,
        )

        db.add.assert_called_once()
        db.commit.assert_called_once()

    # ── _validate_business_hours ─────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_validate_business_hours_skips_when_not_configured(self, service, db, future_times):
        """When no business hours are configured, no error is raised."""
        start, end = future_times
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        # Should not raise
        await service._validate_business_hours(uuid.uuid4(), start, end)

    @pytest.mark.asyncio
    async def test_validate_business_hours_raises_when_closed_day(self, service, db):
        """Raises ValueError when appointment is on a closed day."""
        # Monday 09:00 - 17:00
        business_hours = {
            "monday": {"open": "09:00", "close": "17:00"},
        }
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = business_hours
        db.execute = AsyncMock(return_value=mock_result)

        # Find a Sunday (closed day since only monday is listed)
        base = datetime(2025, 1, 12, 10, 0)  # Sunday
        end = base + timedelta(hours=1)

        with pytest.raises(ValueError, match="closed on"):
            await service._validate_business_hours(uuid.uuid4(), base, end)

    @pytest.mark.asyncio
    async def test_validate_business_hours_raises_when_before_open(self, service, db):
        """Raises ValueError when appointment starts before business opens."""
        business_hours = {
            "monday": {"open": "09:00", "close": "17:00"},
        }
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = business_hours
        db.execute = AsyncMock(return_value=mock_result)

        # Monday at 07:00
        base = datetime(2025, 1, 13, 7, 0)  # Monday
        end = base + timedelta(hours=1)

        with pytest.raises(ValueError, match="before business opens"):
            await service._validate_business_hours(uuid.uuid4(), base, end)

    @pytest.mark.asyncio
    async def test_validate_business_hours_raises_when_after_close(self, service, db):
        """Raises ValueError when appointment ends after business closes."""
        business_hours = {
            "monday": {"open": "09:00", "close": "17:00"},
        }
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = business_hours
        db.execute = AsyncMock(return_value=mock_result)

        # Monday at 16:30 - 17:30 (ends after close)
        base = datetime(2025, 1, 13, 16, 30)  # Monday
        end = base + timedelta(hours=1)

        with pytest.raises(ValueError, match="after business closes"):
            await service._validate_business_hours(uuid.uuid4(), base, end)

    # ── get_appointment ──────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_get_appointment_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.get_appointment(uuid.uuid4(), uuid.uuid4())
        assert result is None

    # ── update_appointment_status ─────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_update_appointment_status_raises_on_invalid(self, service):
        with pytest.raises(ValueError, match="Invalid status"):
            await service.update_appointment_status(
                appointment_id=uuid.uuid4(),
                tenant_id=uuid.uuid4(),
                status="flying",
            )

    @pytest.mark.asyncio
    async def test_update_appointment_status_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.update_appointment_status(
            appointment_id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
            status="confirmed",
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_update_appointment_status_updates(self, service, db):
        from app.models.appointment import Appointment

        tenant_id = uuid.uuid4()
        appt = Appointment(id=uuid.uuid4(), tenant_id=tenant_id, status="pending")
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = appt
        db.execute = AsyncMock(return_value=mock_result)
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.update_appointment_status(
            appointment_id=appt.id,
            tenant_id=tenant_id,
            status="confirmed",
        )

        assert appt.status == "confirmed"

    # ── delete_appointment ────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_delete_appointment_returns_false_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.delete_appointment(uuid.uuid4(), uuid.uuid4())
        assert result is False

    @pytest.mark.asyncio
    async def test_delete_appointment_returns_true_and_deletes(self, service, db):
        from app.models.appointment import Appointment

        tenant_id = uuid.uuid4()
        appt = Appointment(id=uuid.uuid4(), tenant_id=tenant_id)
        appt.calendar_event_id = None  # No calendar to cancel
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = appt
        db.execute = AsyncMock(return_value=mock_result)
        db.delete = AsyncMock()
        db.commit = AsyncMock()

        result = await service.delete_appointment(appt.id, tenant_id)
        assert result is True
        db.delete.assert_called_once_with(appt)

    # ── list_appointments ─────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_list_appointments_returns_list(self, service, db):
        from app.models.appointment import Appointment

        tenant_id = uuid.uuid4()
        appointments = [Appointment(id=uuid.uuid4(), tenant_id=tenant_id) for _ in range(2)]
        mock_result = MagicMock()
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = appointments
        mock_result.scalars.return_value = mock_scalars
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.list_appointments(tenant_id=tenant_id)
        assert len(result) == 2

    # ── check_calendar_availability ───────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_check_calendar_availability_raises_when_business_not_found(self, service, db, future_times):
        start, end = future_times
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        with pytest.raises(ValueError, match="not found"):
            await service.check_calendar_availability(
                tenant_id=uuid.uuid4(),
                start_time=start,
                end_time=end,
            )

    @pytest.mark.asyncio
    async def test_check_calendar_availability_returns_true_when_no_calendar(self, service, db, future_times):
        from app.models.business import Business

        start, end = future_times
        business = Business(id=uuid.uuid4(), name="No Calendar Biz")
        business.calendar_provider = None
        business.calendar_access_token = None
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = business
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.check_calendar_availability(
            tenant_id=business.id,
            start_time=start,
            end_time=end,
        )
        assert result is True

    # ── count_appointments_by_status ──────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_count_appointments_by_status(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one.return_value = 3
        db.execute = AsyncMock(return_value=mock_result)

        count = await service.count_appointments_by_status(
            tenant_id=uuid.uuid4(), status="confirmed"
        )
        assert count == 3

    # ── update_appointment ────────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_update_appointment_returns_none_when_not_found(self, service, db):
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        db.execute = AsyncMock(return_value=mock_result)

        result = await service.update_appointment(
            appointment_id=uuid.uuid4(),
            tenant_id=uuid.uuid4(),
            customer_name="New Name",
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_update_appointment_raises_on_invalid_status(self, service, db, future_times):
        from app.models.appointment import Appointment

        start, end = future_times
        tenant_id = uuid.uuid4()
        appt = Appointment(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            start_time=start,
            end_time=end,
            status="pending",
        )
        appt.calendar_event_id = None
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = appt
        db.execute = AsyncMock(return_value=mock_result)

        with pytest.raises(ValueError, match="Invalid status"):
            await service.update_appointment(
                appointment_id=appt.id,
                tenant_id=tenant_id,
                status="unknown_status",
            )

    @pytest.mark.asyncio
    async def test_update_appointment_updates_fields(self, service, db, future_times):
        from app.models.appointment import Appointment

        start, end = future_times
        tenant_id = uuid.uuid4()
        appt = Appointment(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            customer_name="Old",
            start_time=start,
            end_time=end,
            status="pending",
        )
        appt.calendar_event_id = None

        business_hours_result = MagicMock()
        business_hours_result.scalar_one_or_none.return_value = None

        appt_result = MagicMock()
        appt_result.scalar_one_or_none.return_value = appt

        db.execute = AsyncMock(side_effect=[appt_result, business_hours_result])
        db.commit = AsyncMock()
        db.refresh = AsyncMock()

        await service.update_appointment(
            appointment_id=appt.id,
            tenant_id=tenant_id,
            customer_name="New",
            status="confirmed",
            start_time=start,
            end_time=end,
        )

        assert appt.customer_name == "New"
        assert appt.status == "confirmed"
