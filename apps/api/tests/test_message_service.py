"""Tests for message service layer"""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.message_service import MessageService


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
async def conversation(db_session: AsyncSession, business: Business) -> Conversation:
    """Create a test conversation"""
    conversation = Conversation(
        tenant_id=business.id,
        customer_phone_number="+11234567890",
        customer_name="John Doe",
        status="active",
        last_message_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(conversation)
    await db_session.commit()
    await db_session.refresh(conversation)
    return conversation


@pytest.fixture
async def other_conversation(
    db_session: AsyncSession, other_business: Business
) -> Conversation:
    """Create a conversation for other business"""
    conversation = Conversation(
        tenant_id=other_business.id,
        customer_phone_number="+10987654321",
        customer_name="Jane Smith",
        status="active",
        last_message_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(conversation)
    await db_session.commit()
    await db_session.refresh(conversation)
    return conversation


@pytest.fixture
def message_service(db_session: AsyncSession) -> MessageService:
    """Create message service instance"""
    return MessageService(db_session)


class TestCreateMessage:
    """Tests for message creation"""

    async def test_create_message_success(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test successful message creation"""
        message = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Hello, I have a question",
        )

        assert message is not None
        assert message.id is not None
        assert message.conversation_id == conversation.id
        assert message.sender_type == "customer"
        assert message.content == "Hello, I have a question"
        assert message.message_type == "text"
        assert message.extra_metadata is None
        assert message.whatsapp_message_id is None
        assert message.created_at is not None

    async def test_create_message_all_parameters(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test message creation with all optional parameters"""
        metadata = {"key": "value", "nested": {"data": 123}}
        whatsapp_id = "wamid.HBgNMTIzNDU2Nzg5MBUCABEYEjRDQTY3QTEyMjQ5N0E5RUQA"

        message = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="ai",
            content="Here's the answer to your question",
            message_type="text",
            metadata=metadata,
            whatsapp_message_id=whatsapp_id,
        )

        assert message.sender_type == "ai"
        assert message.message_type == "text"
        assert message.extra_metadata == metadata
        assert message.whatsapp_message_id == whatsapp_id

    async def test_create_message_all_sender_types(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test creating messages with all valid sender types"""
        sender_types = ["customer", "ai", "human"]

        for sender_type in sender_types:
            message = await message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=business.id,
                sender_type=sender_type,
                content=f"Message from {sender_type}",
            )
            assert message.sender_type == sender_type

    async def test_create_message_strips_whitespace(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test that message content is stripped of leading/trailing whitespace"""
        message = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="   Hello, world!   ",
        )

        assert message.content == "Hello, world!"

    async def test_create_message_updates_conversation_timestamp(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
        db_session: AsyncSession,
    ):
        """Test that creating a message updates conversation's last_message_at"""
        original_time = conversation.last_message_at

        # Wait a bit
        import asyncio
        await asyncio.sleep(0.01)

        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Test message",
        )

        # Refresh conversation to get updated timestamp
        await db_session.refresh(conversation)
        assert conversation.last_message_at > original_time

    async def test_create_message_wrong_tenant(
        self,
        message_service: MessageService,
        conversation: Conversation,
        other_business: Business,
    ):
        """Test that message cannot be created with wrong tenant_id"""
        message = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=other_business.id,  # Wrong tenant
            sender_type="customer",
            content="Test message",
        )

        assert message is None  # Should not create message

    async def test_create_message_nonexistent_conversation(
        self,
        message_service: MessageService,
        business: Business,
    ):
        """Test creating message for non-existent conversation"""
        message = await message_service.create_message(
            conversation_id=uuid.uuid4(),
            tenant_id=business.id,
            sender_type="customer",
            content="Test message",
        )

        assert message is None

    async def test_create_message_invalid_sender_type(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test creating message with invalid sender_type"""
        with pytest.raises(ValueError, match="Invalid sender_type"):
            await message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=business.id,
                sender_type="invalid_sender",
                content="Test message",
            )

    async def test_create_message_empty_content(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test creating message with empty content"""
        with pytest.raises(ValueError, match="content is required"):
            await message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=business.id,
                sender_type="customer",
                content="   ",
            )

    async def test_create_message_missing_required_fields(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test creating message with missing required fields"""
        with pytest.raises(ValueError, match="conversation_id is required"):
            await message_service.create_message(
                conversation_id=None,  # type: ignore
                tenant_id=business.id,
                sender_type="customer",
                content="Test",
            )

        with pytest.raises(ValueError, match="tenant_id is required"):
            await message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=None,  # type: ignore
                sender_type="customer",
                content="Test",
            )


class TestGetMessage:
    """Tests for message retrieval"""

    async def test_get_message_success(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test successful message retrieval"""
        # Create message
        message = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Test message",
        )

        # Retrieve it
        retrieved = await message_service.get_message(
            message_id=message.id,
            tenant_id=business.id,
        )

        assert retrieved is not None
        assert retrieved.id == message.id
        assert retrieved.content == "Test message"

    async def test_get_message_wrong_tenant(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
        other_business: Business,
    ):
        """Test that message cannot be retrieved with wrong tenant_id"""
        # Create message for business 1
        message = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Test message",
        )

        # Try to retrieve with business 2's tenant_id
        retrieved = await message_service.get_message(
            message_id=message.id,
            tenant_id=other_business.id,
        )

        assert retrieved is None

    async def test_get_message_not_found(
        self,
        message_service: MessageService,
        business: Business,
    ):
        """Test retrieval of non-existent message"""
        retrieved = await message_service.get_message(
            message_id=uuid.uuid4(),
            tenant_id=business.id,
        )

        assert retrieved is None


class TestListMessages:
    """Tests for listing messages"""

    async def test_list_messages_empty(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test listing messages when none exist"""
        messages = await message_service.list_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert messages == []

    async def test_list_messages_chronological_order(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test that messages are listed in chronological order (oldest first)"""
        # Create messages in sequence
        msg1 = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="First message",
        )

        import asyncio
        await asyncio.sleep(0.01)

        msg2 = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="ai",
            content="Second message",
        )

        await asyncio.sleep(0.01)

        msg3 = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Third message",
        )

        # List messages
        messages = await message_service.list_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert len(messages) == 3
        assert messages[0].id == msg1.id
        assert messages[1].id == msg2.id
        assert messages[2].id == msg3.id
        assert messages[0].content == "First message"
        assert messages[2].content == "Third message"

    async def test_list_messages_tenant_isolation(
        self,
        message_service: MessageService,
        conversation: Conversation,
        other_conversation: Conversation,
        business: Business,
        other_business: Business,
    ):
        """Test that messages are properly isolated by tenant"""
        # Create messages for both conversations
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Business 1 message",
        )

        await message_service.create_message(
            conversation_id=other_conversation.id,
            tenant_id=other_business.id,
            sender_type="customer",
            content="Business 2 message",
        )

        # List messages for business 1
        messages1 = await message_service.list_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )
        assert len(messages1) == 1
        assert messages1[0].content == "Business 1 message"

        # List messages for business 2
        messages2 = await message_service.list_messages(
            conversation_id=other_conversation.id,
            tenant_id=other_business.id,
        )
        assert len(messages2) == 1
        assert messages2[0].content == "Business 2 message"

    async def test_list_messages_wrong_tenant(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
        other_business: Business,
    ):
        """Test that listing messages with wrong tenant returns empty list"""
        # Create message for business 1
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Test message",
        )

        # Try to list with wrong tenant
        messages = await message_service.list_messages(
            conversation_id=conversation.id,
            tenant_id=other_business.id,
        )

        assert messages == []

    async def test_list_messages_pagination(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test message listing with pagination"""
        # Create 5 messages
        for i in range(5):
            await message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=business.id,
                sender_type="customer",
                content=f"Message {i+1}",
            )

        # First page (2 items)
        page1 = await message_service.list_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
            limit=2,
            offset=0,
        )
        assert len(page1) == 2
        assert page1[0].content == "Message 1"
        assert page1[1].content == "Message 2"

        # Second page (2 items)
        page2 = await message_service.list_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
            limit=2,
            offset=2,
        )
        assert len(page2) == 2
        assert page2[0].content == "Message 3"
        assert page2[1].content == "Message 4"

        # Third page (1 item)
        page3 = await message_service.list_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
            limit=2,
            offset=4,
        )
        assert len(page3) == 1
        assert page3[0].content == "Message 5"


class TestCountMessages:
    """Tests for counting messages"""

    async def test_count_messages_empty(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test counting messages when none exist"""
        count = await message_service.count_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert count == 0

    async def test_count_messages_basic(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test counting messages"""
        # Create messages
        for i in range(3):
            await message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=business.id,
                sender_type="customer",
                content=f"Message {i+1}",
            )

        count = await message_service.count_messages(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert count == 3

    async def test_count_messages_wrong_tenant(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
        other_business: Business,
    ):
        """Test that counting with wrong tenant returns 0"""
        # Create message
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Test message",
        )

        # Count with wrong tenant
        count = await message_service.count_messages(
            conversation_id=conversation.id,
            tenant_id=other_business.id,
        )

        assert count == 0


class TestGetLatestMessage:
    """Tests for retrieving latest message"""

    async def test_get_latest_message_success(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test getting the latest message"""
        # Create multiple messages
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="First message",
        )

        import asyncio
        await asyncio.sleep(0.01)

        latest_msg = await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="ai",
            content="Latest message",
        )

        # Get latest
        retrieved = await message_service.get_latest_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert retrieved is not None
        assert retrieved.id == latest_msg.id
        assert retrieved.content == "Latest message"

    async def test_get_latest_message_none(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test getting latest message when none exist"""
        latest = await message_service.get_latest_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
        )

        assert latest is None

    async def test_get_latest_message_wrong_tenant(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
        other_business: Business,
    ):
        """Test getting latest message with wrong tenant"""
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Test message",
        )

        latest = await message_service.get_latest_message(
            conversation_id=conversation.id,
            tenant_id=other_business.id,
        )

        assert latest is None


class TestListMessagesBySenderType:
    """Tests for filtering messages by sender type"""

    async def test_list_messages_by_sender_type(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test filtering messages by sender type"""
        # Create messages with different sender types
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Customer message 1",
        )
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="ai",
            content="AI response 1",
        )
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            content="Customer message 2",
        )
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="human",
            content="Human agent message",
        )

        # Get customer messages
        customer_messages = await message_service.list_messages_by_sender_type(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
        )
        assert len(customer_messages) == 2
        assert all(msg.sender_type == "customer" for msg in customer_messages)

        # Get AI messages
        ai_messages = await message_service.list_messages_by_sender_type(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="ai",
        )
        assert len(ai_messages) == 1
        assert ai_messages[0].content == "AI response 1"

        # Get human messages
        human_messages = await message_service.list_messages_by_sender_type(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="human",
        )
        assert len(human_messages) == 1
        assert human_messages[0].content == "Human agent message"

    async def test_list_messages_by_sender_type_invalid(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test filtering with invalid sender type"""
        with pytest.raises(ValueError, match="Invalid sender_type"):
            await message_service.list_messages_by_sender_type(
                conversation_id=conversation.id,
                tenant_id=business.id,
                sender_type="invalid_type",
            )

    async def test_list_messages_by_sender_type_pagination(
        self,
        message_service: MessageService,
        conversation: Conversation,
        business: Business,
    ):
        """Test filtering with pagination"""
        # Create multiple customer messages
        for i in range(5):
            await message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=business.id,
                sender_type="customer",
                content=f"Customer message {i+1}",
            )

        # Get first page
        page1 = await message_service.list_messages_by_sender_type(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            limit=2,
            offset=0,
        )
        assert len(page1) == 2

        # Get second page
        page2 = await message_service.list_messages_by_sender_type(
            conversation_id=conversation.id,
            tenant_id=business.id,
            sender_type="customer",
            limit=2,
            offset=2,
        )
        assert len(page2) == 2

        # Ensure no duplicates
        page1_ids = {msg.id for msg in page1}
        page2_ids = {msg.id for msg in page2}
        assert len(page1_ids & page2_ids) == 0

