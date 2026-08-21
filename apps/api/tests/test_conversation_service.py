"""Tests for conversation service layer"""

import uuid
from datetime import datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.conversation import Conversation
from app.services.conversation_service import ConversationService


@pytest.fixture
async def business(db_session: AsyncSession) -> Business:
    """Create a test business"""
    business = Business(
        name="Test Business",
        whatsapp_phone_number="+1234567890",
    )
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    return business


@pytest.fixture
async def other_business(db_session: AsyncSession) -> Business:
    """Create another test business for multi-tenancy tests"""
    business = Business(
        name="Other Business",
        whatsapp_phone_number="+0987654321",
    )
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    return business


@pytest.fixture
def conversation_service(db_session: AsyncSession) -> ConversationService:
    """Create conversation service instance"""
    return ConversationService(db_session)


class TestCreateConversation:
    """Tests for conversation creation"""

    async def test_create_conversation_success(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test successful conversation creation"""
        customer_phone = "+11234567890"
        customer_name = "John Doe"

        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone=customer_phone,
            customer_name=customer_name,
        )

        assert conversation.id is not None
        assert conversation.tenant_id == business.id
        assert conversation.customer_phone_number == customer_phone
        assert conversation.customer_name == customer_name
        assert conversation.status == "active"
        assert conversation.last_message_at is not None
        assert conversation.archived_at is None

    async def test_create_conversation_without_name(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test conversation creation without customer name"""
        customer_phone = "+11234567890"

        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone=customer_phone,
        )

        assert conversation.id is not None
        assert conversation.customer_phone_number == customer_phone
        assert conversation.customer_name is None

    async def test_create_conversation_strips_whitespace(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test that phone and name are stripped of whitespace"""
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="  +11234567890  ",
            customer_name="  John Doe  ",
        )

        assert conversation.customer_phone_number == "+11234567890"
        assert conversation.customer_name == "John Doe"

    async def test_prevent_duplicate_active_conversation(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test that duplicate active conversations are prevented"""
        customer_phone = "+11234567890"

        # Create first conversation
        conversation1 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone=customer_phone,
            customer_name="John Doe",
        )

        # Try to create second conversation - should return existing
        conversation2 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone=customer_phone,
            customer_name="Jane Doe",  # Different name
        )

        # Should return the same conversation
        assert conversation1.id == conversation2.id
        assert conversation2.customer_name == "John Doe"  # Original name preserved

    async def test_allow_conversation_after_archive(
        self,
        conversation_service: ConversationService,
        business: Business,
        db_session: AsyncSession,
    ):
        """Test that new conversation can be created after archiving previous one"""
        customer_phone = "+11234567890"

        # Create and archive first conversation
        conversation1 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone=customer_phone,
        )
        await conversation_service.update_conversation_status(
            conversation_id=conversation1.id,
            tenant_id=business.id,
            new_status="archived",
        )

        # Create new conversation - should succeed
        conversation2 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone=customer_phone,
        )

        assert conversation1.id != conversation2.id
        assert conversation2.status == "active"

    async def test_create_conversation_invalid_tenant(
        self,
        conversation_service: ConversationService,
    ):
        """Test conversation creation with invalid tenant_id"""
        with pytest.raises(ValueError, match="tenant_id is required"):
            await conversation_service.create_conversation(
                tenant_id=None,  # type: ignore
                customer_phone="+11234567890",
            )

    async def test_create_conversation_empty_phone(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test conversation creation with empty phone number"""
        with pytest.raises(ValueError, match="customer_phone is required"):
            await conversation_service.create_conversation(
                tenant_id=business.id,
                customer_phone="   ",
            )


class TestGetConversation:
    """Tests for conversation retrieval"""

    async def test_get_conversation_success(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test successful conversation retrieval"""
        # Create conversation
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        # Retrieve it
        retrieved = await conversation_service.get_conversation(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert retrieved is not None
        assert retrieved.id == conversation.id
        assert retrieved.tenant_id == business.id

    async def test_get_conversation_wrong_tenant(
        self,
        conversation_service: ConversationService,
        business: Business,
        other_business: Business,
    ):
        """Test that conversation cannot be retrieved with wrong tenant_id"""
        # Create conversation for business 1
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        # Try to retrieve with business 2's tenant_id
        retrieved = await conversation_service.get_conversation(
            conversation_id=conversation.id,
            tenant_id=other_business.id,
        )

        assert retrieved is None  # Should not find it

    async def test_get_conversation_not_found(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test retrieval of non-existent conversation"""
        retrieved = await conversation_service.get_conversation(
            conversation_id=uuid.uuid4(),
            tenant_id=business.id,
        )

        assert retrieved is None


class TestListConversations:
    """Tests for listing conversations"""

    async def test_list_conversations_empty(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test listing conversations when none exist"""
        conversations = await conversation_service.list_conversations(
            tenant_id=business.id
        )

        assert conversations == []

    async def test_list_conversations_basic(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test listing all conversations for a tenant"""
        # Create multiple conversations
        conv1 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )
        conv2 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567891",
        )

        conversations = await conversation_service.list_conversations(
            tenant_id=business.id
        )

        assert len(conversations) == 2
        conversation_ids = {c.id for c in conversations}
        assert conv1.id in conversation_ids
        assert conv2.id in conversation_ids

    async def test_list_conversations_filtered_by_status(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test listing conversations filtered by status"""
        # Create conversations with different statuses
        conv1 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )
        conv2 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567891",
        )
        await conversation_service.update_conversation_status(
            conversation_id=conv2.id,
            tenant_id=business.id,
            new_status="waiting_for_human",
        )

        # List only active conversations
        active_convs = await conversation_service.list_conversations(
            tenant_id=business.id,
            status="active",
        )
        assert len(active_convs) == 1
        assert active_convs[0].id == conv1.id

        # List only waiting_for_human conversations
        waiting_convs = await conversation_service.list_conversations(
            tenant_id=business.id,
            status="waiting_for_human",
        )
        assert len(waiting_convs) == 1
        assert waiting_convs[0].id == conv2.id

    async def test_list_conversations_tenant_isolation(
        self,
        conversation_service: ConversationService,
        business: Business,
        other_business: Business,
    ):
        """Test that list_conversations only returns conversations for the specified tenant"""
        # Create conversations for both tenants
        conv1 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )
        conv2 = await conversation_service.create_conversation(
            tenant_id=other_business.id,
            customer_phone="+11234567891",
        )

        # List for business 1
        business1_convs = await conversation_service.list_conversations(
            tenant_id=business.id
        )
        assert len(business1_convs) == 1
        assert business1_convs[0].id == conv1.id

        # List for business 2
        business2_convs = await conversation_service.list_conversations(
            tenant_id=other_business.id
        )
        assert len(business2_convs) == 1
        assert business2_convs[0].id == conv2.id

    async def test_list_conversations_pagination(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test conversation listing with pagination"""
        # Create 5 conversations
        for i in range(5):
            await conversation_service.create_conversation(
                tenant_id=business.id,
                customer_phone=f"+1123456789{i}",
            )

        # First page (2 items)
        page1 = await conversation_service.list_conversations(
            tenant_id=business.id,
            limit=2,
            offset=0,
        )
        assert len(page1) == 2

        # Second page (2 items)
        page2 = await conversation_service.list_conversations(
            tenant_id=business.id,
            limit=2,
            offset=2,
        )
        assert len(page2) == 2

        # Third page (1 item)
        page3 = await conversation_service.list_conversations(
            tenant_id=business.id,
            limit=2,
            offset=4,
        )
        assert len(page3) == 1

        # Ensure no duplicates across pages
        all_ids = [c.id for c in page1] + [c.id for c in page2] + [c.id for c in page3]
        assert len(all_ids) == len(set(all_ids))


class TestUpdateConversationStatus:
    """Tests for conversation status updates"""

    async def test_update_status_success(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test successful status update"""
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        updated = await conversation_service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=business.id,
            new_status="waiting_for_human",
        )

        assert updated is not None
        assert updated.status == "waiting_for_human"

    async def test_update_status_all_valid_statuses(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test updating to all valid status values"""
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        valid_statuses = ["active", "waiting_for_human", "resolved", "archived"]
        for status in valid_statuses:
            updated = await conversation_service.update_conversation_status(
                conversation_id=conversation.id,
                tenant_id=business.id,
                new_status=status,
            )
            assert updated.status == status

    async def test_update_status_to_archived_sets_timestamp(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test that archiving sets archived_at timestamp"""
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        assert conversation.archived_at is None

        updated = await conversation_service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=business.id,
            new_status="archived",
        )

        assert updated.archived_at is not None
        assert isinstance(updated.archived_at, datetime)

    async def test_update_status_from_archived_clears_timestamp(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test that unarchiving clears archived_at timestamp"""
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        # Archive it
        await conversation_service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=business.id,
            new_status="archived",
        )

        # Unarchive it
        updated = await conversation_service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=business.id,
            new_status="active",
        )

        assert updated.archived_at is None

    async def test_update_status_invalid_status(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test updating to invalid status raises error"""
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        with pytest.raises(ValueError, match="Invalid status"):
            await conversation_service.update_conversation_status(
                conversation_id=conversation.id,
                tenant_id=business.id,
                new_status="invalid_status",
            )

    async def test_update_status_wrong_tenant(
        self,
        conversation_service: ConversationService,
        business: Business,
        other_business: Business,
    ):
        """Test that status cannot be updated with wrong tenant_id"""
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        updated = await conversation_service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=other_business.id,  # Wrong tenant
            new_status="waiting_for_human",
        )

        assert updated is None  # Should not find conversation

    async def test_update_status_not_found(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test updating status of non-existent conversation"""
        updated = await conversation_service.update_conversation_status(
            conversation_id=uuid.uuid4(),
            tenant_id=business.id,
            new_status="waiting_for_human",
        )

        assert updated is None


class TestUpdateLastMessageTime:
    """Tests for updating last message timestamp"""

    async def test_update_last_message_time(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test updating last_message_at timestamp"""
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        original_time = conversation.last_message_at

        # Wait a bit and update
        import asyncio
        await asyncio.sleep(0.01)

        updated = await conversation_service.update_last_message_time(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert updated is not None
        assert updated.last_message_at > original_time


class TestGetConversationWithMessages:
    """Tests for eager loading messages"""

    async def test_get_conversation_with_messages(
        self,
        conversation_service: ConversationService,
        business: Business,
        db_session: AsyncSession,
    ):
        """Test getting conversation with messages eagerly loaded"""
        from app.models.message import Message

        # Create conversation
        conversation = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        # Add messages
        message1 = Message(
            conversation_id=conversation.id,
            sender_type="customer",
            content="Hello",
        )
        message2 = Message(
            conversation_id=conversation.id,
            sender_type="ai",
            content="Hi there!",
        )
        db_session.add_all([message1, message2])
        await db_session.commit()

        # Retrieve with messages
        retrieved = await conversation_service.get_conversation_with_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert retrieved is not None
        assert len(retrieved.messages) == 2


class TestCountConversations:
    """Tests for counting conversations"""

    async def test_count_all_conversations(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test counting all conversations"""
        # Create conversations
        for i in range(3):
            await conversation_service.create_conversation(
                tenant_id=business.id,
                customer_phone=f"+1123456789{i}",
            )

        count = await conversation_service.count_conversations_by_status(
            tenant_id=business.id
        )

        assert count == 3

    async def test_count_conversations_by_status(
        self,
        conversation_service: ConversationService,
        business: Business,
    ):
        """Test counting conversations filtered by status"""
        # Create conversations
        conv1 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )
        conv2 = await conversation_service.create_conversation(
            tenant_id=business.id,
            customer_phone="+11234567891",
        )
        await conversation_service.update_conversation_status(
            conversation_id=conv2.id,
            tenant_id=business.id,
            new_status="waiting_for_human",
        )

        active_count = await conversation_service.count_conversations_by_status(
            tenant_id=business.id,
            status="active",
        )
        waiting_count = await conversation_service.count_conversations_by_status(
            tenant_id=business.id,
            status="waiting_for_human",
        )

        assert active_count == 1
        assert waiting_count == 1
