"""Unit tests for conversation service layer

Tests conversation creation, retrieval, status updates, and multi-tenancy isolation.
"""

import pytest

# These tests use the integration db_session fixture and require a live PostgreSQL database.
pytestmark = pytest.mark.skip(reason="Requires live PostgreSQL database (integration test)")

import uuid
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.conversation import Conversation
from app.services.conversation_service import ConversationService


class TestConversationCreation:
    """Tests for conversation creation"""
    
    @pytest.fixture
    async def sample_business(self, db_session: AsyncSession) -> Business:
        """Create a sample business for testing"""
        business = Business(
            name="Test Conversation Business",
            whatsapp_phone_number="+1234567890",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)
        return business
    
    @pytest.mark.asyncio
    async def test_create_conversation_success(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test successful conversation creation"""
        service = ConversationService(db_session)
        
        conversation = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555123456",
            customer_name="John Doe",
        )
        
        assert conversation is not None
        assert conversation.id is not None
        assert conversation.tenant_id == sample_business.id
        assert conversation.customer_phone_number == "+1555123456"
        assert conversation.customer_name == "John Doe"
        assert conversation.status == "active"
        assert conversation.last_message_at is not None
        assert conversation.archived_at is None
    
    @pytest.mark.asyncio
    async def test_create_conversation_prevents_duplicates(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test that duplicate active conversations are prevented"""
        service = ConversationService(db_session)
        
        # Create first conversation
        conv1 = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555999888",
            customer_name="Jane Smith",
        )
        
        # Attempt to create duplicate conversation
        conv2 = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555999888",
            customer_name="Jane Smith Updated",
        )
        
        # Should return the same conversation
        assert conv1.id == conv2.id
        assert conv1.customer_name == conv2.customer_name  # Original name preserved
    
    @pytest.mark.asyncio
    async def test_create_conversation_strips_whitespace(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test that phone numbers and names are stripped of whitespace"""
        service = ConversationService(db_session)
        
        conversation = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="  +1555777666  ",
            customer_name="  Alice Johnson  ",
        )
        
        assert conversation.customer_phone_number == "+1555777666"
        assert conversation.customer_name == "Alice Johnson"
    
    @pytest.mark.asyncio
    async def test_create_conversation_without_name(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test creating conversation without customer name"""
        service = ConversationService(db_session)
        
        conversation = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555444333",
        )
        
        assert conversation.customer_name is None
    
    @pytest.mark.asyncio
    async def test_create_conversation_invalid_tenant(self, db_session: AsyncSession):
        """Test that invalid tenant_id raises ValueError"""
        service = ConversationService(db_session)
        
        with pytest.raises(ValueError, match="tenant_id is required"):
            await service.create_conversation(
                tenant_id=None,
                customer_phone="+1555111222",
            )
    
    @pytest.mark.asyncio
    async def test_create_conversation_empty_phone(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test that empty phone number raises ValueError"""
        service = ConversationService(db_session)
        
        with pytest.raises(ValueError, match="customer_phone is required"):
            await service.create_conversation(
                tenant_id=sample_business.id,
                customer_phone="   ",
            )


class TestConversationRetrieval:
    """Tests for conversation retrieval"""
    
    @pytest.fixture
    async def sample_business(self, db_session: AsyncSession) -> Business:
        """Create a sample business for testing"""
        business = Business(
            name="Test Retrieval Business",
            whatsapp_phone_number="+1987654321",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)
        return business
    
    @pytest.mark.asyncio
    async def test_get_conversation_success(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test retrieving a conversation by ID"""
        service = ConversationService(db_session)
        
        # Create conversation
        created = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555000111",
        )
        
        # Retrieve conversation
        retrieved = await service.get_conversation(
            conversation_id=created.id,
            tenant_id=sample_business.id,
        )
        
        assert retrieved is not None
        assert retrieved.id == created.id
        assert retrieved.tenant_id == sample_business.id
    
    @pytest.mark.asyncio
    async def test_get_conversation_wrong_tenant(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test that conversation cannot be accessed with wrong tenant_id"""
        service = ConversationService(db_session)
        
        # Create conversation
        created = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555222333",
        )
        
        # Try to retrieve with wrong tenant_id
        wrong_tenant_id = uuid.uuid4()
        retrieved = await service.get_conversation(
            conversation_id=created.id,
            tenant_id=wrong_tenant_id,
        )
        
        assert retrieved is None
    
    @pytest.mark.asyncio
    async def test_get_conversation_nonexistent(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test retrieving nonexistent conversation returns None"""
        service = ConversationService(db_session)
        
        nonexistent_id = uuid.uuid4()
        retrieved = await service.get_conversation(
            conversation_id=nonexistent_id,
            tenant_id=sample_business.id,
        )
        
        assert retrieved is None


class TestConversationListing:
    """Tests for listing conversations"""
    
    @pytest.fixture
    async def sample_business(self, db_session: AsyncSession) -> Business:
        """Create a sample business for testing"""
        business = Business(
            name="Test Listing Business",
            whatsapp_phone_number="+1555666777",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)
        return business
    
    @pytest.mark.asyncio
    async def test_list_conversations_all(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test listing all conversations for a tenant"""
        service = ConversationService(db_session)
        
        # Create multiple conversations
        await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555100200",
        )
        await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555100201",
        )
        await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555100202",
        )
        
        # List all conversations
        conversations = await service.list_conversations(tenant_id=sample_business.id)
        
        assert len(conversations) == 3
    
    @pytest.mark.asyncio
    async def test_list_conversations_by_status(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test filtering conversations by status"""
        service = ConversationService(db_session)
        
        # Create conversations with different statuses
        conv1 = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555300400",
        )
        conv2 = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555300401",
        )
        
        # Update one to waiting_for_human
        await service.update_conversation_status(
            conversation_id=conv2.id,
            tenant_id=sample_business.id,
            new_status="waiting_for_human",
        )
        
        # List only active conversations
        active_conversations = await service.list_conversations(
            tenant_id=sample_business.id,
            status="active",
        )
        
        assert len(active_conversations) == 1
        assert active_conversations[0].id == conv1.id
        
        # List only waiting_for_human conversations
        waiting_conversations = await service.list_conversations(
            tenant_id=sample_business.id,
            status="waiting_for_human",
        )
        
        assert len(waiting_conversations) == 1
        assert waiting_conversations[0].id == conv2.id
    
    @pytest.mark.asyncio
    async def test_list_conversations_pagination(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test pagination of conversation list"""
        service = ConversationService(db_session)
        
        # Create multiple conversations
        for i in range(5):
            await service.create_conversation(
                tenant_id=sample_business.id,
                customer_phone=f"+155550{i:04d}",
            )
        
        # Get first page
        page1 = await service.list_conversations(
            tenant_id=sample_business.id,
            limit=2,
            offset=0,
        )
        
        assert len(page1) == 2
        
        # Get second page
        page2 = await service.list_conversations(
            tenant_id=sample_business.id,
            limit=2,
            offset=2,
        )
        
        assert len(page2) == 2
        assert page1[0].id != page2[0].id
    
    @pytest.mark.asyncio
    async def test_list_conversations_empty(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test listing conversations when none exist"""
        service = ConversationService(db_session)
        
        conversations = await service.list_conversations(tenant_id=sample_business.id)
        
        assert len(conversations) == 0


class TestConversationStatusUpdate:
    """Tests for conversation status updates"""
    
    @pytest.fixture
    async def sample_business(self, db_session: AsyncSession) -> Business:
        """Create a sample business for testing"""
        business = Business(
            name="Test Status Business",
            whatsapp_phone_number="+1555888999",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)
        return business
    
    @pytest.mark.asyncio
    async def test_update_status_to_waiting_for_human(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test updating conversation status to waiting_for_human"""
        service = ConversationService(db_session)
        
        conversation = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555600700",
        )
        
        updated = await service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=sample_business.id,
            new_status="waiting_for_human",
        )
        
        assert updated is not None
        assert updated.status == "waiting_for_human"
    
    @pytest.mark.asyncio
    async def test_update_status_to_resolved(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test updating conversation status to resolved"""
        service = ConversationService(db_session)
        
        conversation = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555600701",
        )
        
        updated = await service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=sample_business.id,
            new_status="resolved",
        )
        
        assert updated.status == "resolved"
    
    @pytest.mark.asyncio
    async def test_update_status_to_archived_sets_timestamp(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test that archiving sets archived_at timestamp"""
        service = ConversationService(db_session)
        
        conversation = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555600702",
        )
        
        assert conversation.archived_at is None
        
        updated = await service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=sample_business.id,
            new_status="archived",
        )
        
        assert updated.status == "archived"
        assert updated.archived_at is not None
    
    @pytest.mark.asyncio
    async def test_update_status_invalid(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test that invalid status raises ValueError"""
        service = ConversationService(db_session)
        
        conversation = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555600703",
        )
        
        with pytest.raises(ValueError, match="Invalid status"):
            await service.update_conversation_status(
                conversation_id=conversation.id,
                tenant_id=sample_business.id,
                new_status="invalid_status",
            )
    
    @pytest.mark.asyncio
    async def test_update_status_wrong_tenant(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test that status update fails with wrong tenant_id"""
        service = ConversationService(db_session)
        
        conversation = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555600704",
        )
        
        wrong_tenant_id = uuid.uuid4()
        updated = await service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=wrong_tenant_id,
            new_status="resolved",
        )
        
        assert updated is None


class TestConversationCount:
    """Tests for conversation counting"""
    
    @pytest.fixture
    async def sample_business(self, db_session: AsyncSession) -> Business:
        """Create a sample business for testing"""
        business = Business(
            name="Test Count Business",
            whatsapp_phone_number="+1555777888",
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)
        return business
    
    @pytest.mark.asyncio
    async def test_count_all_conversations(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test counting all conversations for a tenant"""
        service = ConversationService(db_session)
        
        # Create conversations
        await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555700800",
        )
        await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555700801",
        )
        
        count = await service.count_conversations_by_status(tenant_id=sample_business.id)
        
        assert count == 2
    
    @pytest.mark.asyncio
    async def test_count_conversations_by_status(
        self, db_session: AsyncSession, sample_business: Business
    ):
        """Test counting conversations filtered by status"""
        service = ConversationService(db_session)
        
        # Create conversations
        conv1 = await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555700900",
        )
        await service.create_conversation(
            tenant_id=sample_business.id,
            customer_phone="+1555700901",
        )
        
        # Update one status
        await service.update_conversation_status(
            conversation_id=conv1.id,
            tenant_id=sample_business.id,
            new_status="resolved",
        )
        
        # Count active
        active_count = await service.count_conversations_by_status(
            tenant_id=sample_business.id,
            status="active",
        )
        
        # Count resolved
        resolved_count = await service.count_conversations_by_status(
            tenant_id=sample_business.id,
            status="resolved",
        )
        
        assert active_count == 1
        assert resolved_count == 1


class TestMultiTenancyIsolation:
    """Tests for multi-tenancy data isolation"""
    
    @pytest.fixture
    async def two_businesses(self, db_session: AsyncSession) -> tuple[Business, Business]:
        """Create two separate businesses for testing isolation"""
        business1 = Business(
            name="Business One",
            whatsapp_phone_number="+1111111111",
        )
        business2 = Business(
            name="Business Two",
            whatsapp_phone_number="+1222222222",
        )
        db_session.add(business1)
        db_session.add(business2)
        await db_session.commit()
        await db_session.refresh(business1)
        await db_session.refresh(business2)
        return business1, business2
    
    @pytest.mark.asyncio
    async def test_conversations_isolated_between_tenants(
        self, db_session: AsyncSession, two_businesses: tuple[Business, Business]
    ):
        """Test that conversations are isolated between different tenants"""
        business1, business2 = two_businesses
        service = ConversationService(db_session)
        
        # Create conversations for each business
        await service.create_conversation(
            tenant_id=business1.id,
            customer_phone="+1555800900",
        )
        await service.create_conversation(
            tenant_id=business1.id,
            customer_phone="+1555800901",
        )
        await service.create_conversation(
            tenant_id=business2.id,
            customer_phone="+1555800902",
        )
        
        # List conversations for business1
        business1_conversations = await service.list_conversations(tenant_id=business1.id)
        
        # List conversations for business2
        business2_conversations = await service.list_conversations(tenant_id=business2.id)
        
        # Each business should only see their own conversations
        assert len(business1_conversations) == 2
        assert len(business2_conversations) == 1
        
        # Verify all conversations belong to correct tenant
        for conv in business1_conversations:
            assert conv.tenant_id == business1.id
        
        for conv in business2_conversations:
            assert conv.tenant_id == business2.id
    
    @pytest.mark.asyncio
    async def test_cannot_access_another_tenants_conversation(
        self, db_session: AsyncSession, two_businesses: tuple[Business, Business]
    ):
        """Test that a tenant cannot access another tenant's conversation"""
        business1, business2 = two_businesses
        service = ConversationService(db_session)
        
        # Create conversation for business1
        conv1 = await service.create_conversation(
            tenant_id=business1.id,
            customer_phone="+1555900111",
        )
        
        # Try to access business1's conversation with business2's tenant_id
        retrieved = await service.get_conversation(
            conversation_id=conv1.id,
            tenant_id=business2.id,
        )
        
        # Should return None (access denied)
        assert retrieved is None
    
    @pytest.mark.asyncio
    async def test_cannot_update_another_tenants_conversation_status(
        self, db_session: AsyncSession, two_businesses: tuple[Business, Business]
    ):
        """Test that a tenant cannot update another tenant's conversation status"""
        business1, business2 = two_businesses
        service = ConversationService(db_session)
        
        # Create conversation for business1
        conv1 = await service.create_conversation(
            tenant_id=business1.id,
            customer_phone="+1555900222",
        )
        
        # Try to update business1's conversation using business2's tenant_id
        updated = await service.update_conversation_status(
            conversation_id=conv1.id,
            tenant_id=business2.id,
            new_status="resolved",
        )
        
        # Should return None (access denied)
        assert updated is None
        
        # Verify original conversation status unchanged
        original = await service.get_conversation(
            conversation_id=conv1.id,
            tenant_id=business1.id,
        )
        assert original.status == "active"
