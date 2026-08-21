"""Unit tests for conversation state management

Tests the ConversationState TypedDict and state management functions used
by the LangGraph AI orchestration system.

**Validates: Requirement 4.4** - AI Agent Orchestration
"""

import uuid
from datetime import datetime

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.agents.state import (
    ConversationState,
    create_initial_state,
    format_state_summary,
    get_customer_messages,
    get_recent_messages,
    load_state_from_conversation,
    save_state_to_conversation,
    should_trigger_handover,
    update_conversation_state,
)
from app.models.conversation import Conversation
from app.models.message import Message


class TestCreateInitialState:
    """Test initial state creation"""
    
    def test_create_initial_state_without_message(self):
        """Create initial state with no message"""
        tenant_id = uuid.uuid4()
        conversation_id = uuid.uuid4()
        customer_phone = "+1234567890"
        
        state = create_initial_state(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            customer_phone=customer_phone,
        )
        
        assert state["tenant_id"] == str(tenant_id)
        assert state["conversation_id"] == str(conversation_id)
        assert state["customer_phone"] == customer_phone
        assert len(state["messages"]) == 0
        assert state["current_intent"] is None
        assert state["extracted_info"] == {}
        assert state["knowledge_context"] == []
        assert state["requires_handover"] is False
        assert state["workflow_type"] == "qa"
        assert state["consecutive_low_confidence"] == 0
        assert state["metadata"] == {}
    
    def test_create_initial_state_with_message(self):
        """Create initial state with initial message"""
        tenant_id = uuid.uuid4()
        conversation_id = uuid.uuid4()
        customer_phone = "+1234567890"
        initial_message = "Hello, I need help"
        
        state = create_initial_state(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            customer_phone=customer_phone,
            initial_message=initial_message,
        )
        
        assert len(state["messages"]) == 1
        assert isinstance(state["messages"][0], HumanMessage)
        assert state["messages"][0].content == initial_message
    
    def test_initial_state_has_valid_timestamp(self):
        """Verify initial state has valid ISO 8601 timestamp"""
        tenant_id = uuid.uuid4()
        conversation_id = uuid.uuid4()
        
        state = create_initial_state(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            customer_phone="+1234567890",
        )
        
        # Should be able to parse the timestamp
        timestamp = datetime.fromisoformat(state["last_updated_at"])
        assert isinstance(timestamp, datetime)


class TestLoadStateFromConversation:
    """Test loading state from database"""
    
    @pytest.mark.asyncio
    async def test_load_state_from_nonexistent_conversation(self, db_session):
        """Load state for conversation that doesn't exist returns None"""
        tenant_id = uuid.uuid4()
        conversation_id = uuid.uuid4()
        
        state = await load_state_from_conversation(
            db=db_session,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
        )
        
        assert state is None
    
    @pytest.mark.asyncio
    async def test_load_state_with_empty_conversation(self, db_session, test_business):
        """Load state from conversation with no messages"""
        from app.services.conversation_service import ConversationService
        
        conversation_service = ConversationService(db_session)
        
        # Create conversation with no messages
        conversation = await conversation_service.create_conversation(
            tenant_id=test_business.id,
            customer_phone="+1234567890",
            customer_name="Test Customer",
        )
        
        state = await load_state_from_conversation(
            db=db_session,
            tenant_id=test_business.id,
            conversation_id=conversation.id,
        )
        
        assert state is not None
        assert state["tenant_id"] == str(test_business.id)
        assert state["conversation_id"] == str(conversation.id)
        assert state["customer_phone"] == "+1234567890"
        assert state["extracted_info"]["customer_name"] == "Test Customer"
        assert len(state["messages"]) == 1  # System message only
        assert isinstance(state["messages"][0], SystemMessage)
    
    @pytest.mark.asyncio
    async def test_load_state_with_message_history(self, db_session, test_business):
        """Load state from conversation with multiple messages"""
        from app.services.conversation_service import ConversationService
        from app.services.message_service import MessageService
        
        conversation_service = ConversationService(db_session)
        message_service = MessageService(db_session)
        
        # Create conversation
        conversation = await conversation_service.create_conversation(
            tenant_id=test_business.id,
            customer_phone="+1234567890",
        )
        
        # Add messages
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=test_business.id,
            sender_type="customer",
            content="Hello, can you help me?",
        )
        
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=test_business.id,
            sender_type="ai",
            content="Of course! How can I assist you today?",
        )
        
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=test_business.id,
            sender_type="customer",
            content="What are your hours?",
        )
        
        # Load state
        state = await load_state_from_conversation(
            db=db_session,
            tenant_id=test_business.id,
            conversation_id=conversation.id,
        )
        
        assert state is not None
        # System message + 3 conversation messages
        assert len(state["messages"]) == 4
        assert isinstance(state["messages"][0], SystemMessage)
        assert isinstance(state["messages"][1], HumanMessage)
        assert isinstance(state["messages"][2], AIMessage)
        assert isinstance(state["messages"][3], HumanMessage)
        assert state["messages"][1].content == "Hello, can you help me?"
        assert state["messages"][3].content == "What are your hours?"
    
    @pytest.mark.asyncio
    async def test_load_state_without_system_message(self, db_session, test_business):
        """Load state without system message when flag is False"""
        from app.services.conversation_service import ConversationService
        from app.services.message_service import MessageService
        
        conversation_service = ConversationService(db_session)
        message_service = MessageService(db_session)
        
        conversation = await conversation_service.create_conversation(
            tenant_id=test_business.id,
            customer_phone="+1234567890",
        )
        
        await message_service.create_message(
            conversation_id=conversation.id,
            tenant_id=test_business.id,
            sender_type="customer",
            content="Hello",
        )
        
        state = await load_state_from_conversation(
            db=db_session,
            tenant_id=test_business.id,
            conversation_id=conversation.id,
            include_system_message=False,
        )
        
        assert state is not None
        assert len(state["messages"]) == 1
        assert isinstance(state["messages"][0], HumanMessage)
    
    @pytest.mark.asyncio
    async def test_load_state_respects_max_history(self, db_session, test_business):
        """Load state respects max_history_messages limit"""
        from app.services.conversation_service import ConversationService
        from app.services.message_service import MessageService
        
        conversation_service = ConversationService(db_session)
        message_service = MessageService(db_session)
        
        conversation = await conversation_service.create_conversation(
            tenant_id=test_business.id,
            customer_phone="+1234567890",
        )
        
        # Add 10 messages
        for i in range(10):
            await message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=test_business.id,
                sender_type="customer",
                content=f"Message {i}",
            )
        
        state = await load_state_from_conversation(
            db=db_session,
            tenant_id=test_business.id,
            conversation_id=conversation.id,
            max_history_messages=5,
        )
        
        assert state is not None
        # System message + 5 messages (limited)
        assert len(state["messages"]) == 6
    
    @pytest.mark.asyncio
    async def test_load_state_sets_handover_flag_from_status(self, db_session, test_business):
        """Load state sets requires_handover from conversation status"""
        from app.services.conversation_service import ConversationService
        
        conversation_service = ConversationService(db_session)
        
        conversation = await conversation_service.create_conversation(
            tenant_id=test_business.id,
            customer_phone="+1234567890",
        )
        
        # Update status to waiting_for_human
        await conversation_service.update_conversation_status(
            conversation_id=conversation.id,
            tenant_id=test_business.id,
            new_status="waiting_for_human",
        )
        
        state = await load_state_from_conversation(
            db=db_session,
            tenant_id=test_business.id,
            conversation_id=conversation.id,
        )
        
        assert state is not None
        assert state["requires_handover"] is True
        assert state["metadata"]["conversation_status"] == "waiting_for_human"
    
    @pytest.mark.asyncio
    async def test_load_state_enforces_multi_tenancy(self, db_session, test_business):
        """Load state returns None when tenant_id doesn't match"""
        from app.services.conversation_service import ConversationService
        
        conversation_service = ConversationService(db_session)
        
        conversation = await conversation_service.create_conversation(
            tenant_id=test_business.id,
            customer_phone="+1234567890",
        )
        
        # Try to load with different tenant_id
        wrong_tenant_id = uuid.uuid4()
        
        state = await load_state_from_conversation(
            db=db_session,
            tenant_id=wrong_tenant_id,
            conversation_id=conversation.id,
        )
        
        assert state is None


class TestUpdateConversationState:
    """Test state update helper function"""
    
    def test_update_state_with_new_message(self):
        """Update state by adding a new message"""
        initial_state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        new_message = AIMessage(content="Hello! How can I help you?")
        
        updated_state = update_conversation_state(
            state=initial_state,
            new_message=new_message,
        )
        
        assert len(updated_state["messages"]) == 1
        assert updated_state["messages"][0] == new_message
        # Original state should be unchanged
        assert len(initial_state["messages"]) == 0
    
    def test_update_state_with_intent(self):
        """Update state with new intent"""
        initial_state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        updated_state = update_conversation_state(
            state=initial_state,
            intent="appointment_booking",
        )
        
        assert updated_state["current_intent"] == "appointment_booking"
        assert initial_state["current_intent"] is None
    
    def test_update_state_with_extracted_info(self):
        """Update state by merging extracted info"""
        initial_state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        initial_state["extracted_info"] = {"name": "John"}
        
        updated_state = update_conversation_state(
            state=initial_state,
            extracted_info={"email": "john@example.com"},
        )
        
        assert updated_state["extracted_info"]["name"] == "John"
        assert updated_state["extracted_info"]["email"] == "john@example.com"
    
    def test_update_state_with_knowledge_context(self):
        """Update state with knowledge context"""
        initial_state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        knowledge = ["Chunk 1", "Chunk 2", "Chunk 3"]
        
        updated_state = update_conversation_state(
            state=initial_state,
            knowledge_context=knowledge,
        )
        
        assert updated_state["knowledge_context"] == knowledge
    
    def test_update_state_increment_low_confidence(self):
        """Increment low confidence counter"""
        initial_state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        assert initial_state["consecutive_low_confidence"] == 0
        
        updated_state = update_conversation_state(
            state=initial_state,
            increment_low_confidence=True,
        )
        
        assert updated_state["consecutive_low_confidence"] == 1
        
        updated_state2 = update_conversation_state(
            state=updated_state,
            increment_low_confidence=True,
        )
        
        assert updated_state2["consecutive_low_confidence"] == 2
    
    def test_update_state_reset_low_confidence(self):
        """Reset low confidence counter"""
        initial_state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        initial_state["consecutive_low_confidence"] = 5
        
        updated_state = update_conversation_state(
            state=initial_state,
            reset_low_confidence=True,
        )
        
        assert updated_state["consecutive_low_confidence"] == 0
    
    def test_update_state_with_metadata(self):
        """Update state metadata"""
        initial_state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        initial_state["metadata"] = {"key1": "value1"}
        
        updated_state = update_conversation_state(
            state=initial_state,
            metadata_updates={"key2": "value2"},
        )
        
        assert updated_state["metadata"]["key1"] == "value1"
        assert updated_state["metadata"]["key2"] == "value2"
    
    def test_update_state_updates_timestamp(self):
        """Update state updates last_updated_at timestamp"""
        initial_state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        original_timestamp = initial_state["last_updated_at"]
        
        updated_state = update_conversation_state(
            state=initial_state,
            intent="test",
        )
        
        # Timestamp should be updated
        assert updated_state["last_updated_at"] != original_timestamp


class TestStateHelperFunctions:
    """Test helper functions for working with state"""
    
    def test_get_recent_messages(self):
        """Get recent messages from state"""
        state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        # Add 10 messages
        for i in range(10):
            msg = HumanMessage(content=f"Message {i}")
            state = update_conversation_state(state, new_message=msg)
        
        recent = get_recent_messages(state, count=3)
        
        assert len(recent) == 3
        assert recent[-1].content == "Message 9"
        assert recent[0].content == "Message 7"
    
    def test_get_recent_messages_with_fewer_messages(self):
        """Get recent messages when total is less than count"""
        state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        state = update_conversation_state(
            state, new_message=HumanMessage(content="Hello")
        )
        
        recent = get_recent_messages(state, count=10)
        
        assert len(recent) == 1
    
    def test_get_customer_messages(self):
        """Extract only customer messages"""
        state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        state = update_conversation_state(
            state, new_message=HumanMessage(content="Customer 1")
        )
        state = update_conversation_state(
            state, new_message=AIMessage(content="AI 1")
        )
        state = update_conversation_state(
            state, new_message=HumanMessage(content="Customer 2")
        )
        state = update_conversation_state(
            state, new_message=AIMessage(content="AI 2")
        )
        
        customer_msgs = get_customer_messages(state)
        
        assert len(customer_msgs) == 2
        assert all(isinstance(msg, HumanMessage) for msg in customer_msgs)
        assert customer_msgs[0].content == "Customer 1"
        assert customer_msgs[1].content == "Customer 2"


class TestHandoverDetection:
    """Test handover trigger detection"""
    
    def test_handover_when_flag_is_set(self):
        """Trigger handover when requires_handover is True"""
        state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        state = update_conversation_state(state, requires_handover=True)
        
        assert should_trigger_handover(state) is True
    
    def test_handover_on_low_confidence_threshold(self):
        """Trigger handover when low confidence count reaches 3"""
        state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        state["consecutive_low_confidence"] = 3
        
        assert should_trigger_handover(state) is True
    
    def test_handover_on_complex_intent(self):
        """Trigger handover for complex intents"""
        state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        complex_intents = ["complaint", "refund", "complex_issue", "human_request"]
        
        for intent in complex_intents:
            state = update_conversation_state(state, intent=intent)
            assert should_trigger_handover(state) is True
    
    def test_no_handover_on_normal_state(self):
        """Don't trigger handover for normal state"""
        state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        state = update_conversation_state(state, intent="question")
        state["consecutive_low_confidence"] = 1
        
        assert should_trigger_handover(state) is False


class TestFormatStateSummary:
    """Test state summary formatting"""
    
    def test_format_state_summary(self):
        """Format state as human-readable summary"""
        state = create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1234567890",
        )
        
        state = update_conversation_state(
            state,
            new_message=HumanMessage(content="Hello"),
            intent="greeting",
            extracted_info={"name": "John"},
        )
        
        summary = format_state_summary(state)
        
        assert state["tenant_id"] in summary
        assert state["conversation_id"] in summary
        assert "+1234567890" in summary
        assert "greeting" in summary
        assert "1" in summary  # message count
