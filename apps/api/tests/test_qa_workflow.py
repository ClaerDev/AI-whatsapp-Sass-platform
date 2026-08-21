"""Unit tests for question answering workflow

Tests the LangGraph-based question answering workflow including:
- Intent classification
- Knowledge retrieval integration
- Answer generation
- Fallback responses
- Workflow execution end-to-end
"""

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage

from app.agents.state import ConversationState, create_initial_state
from app.agents.workflows.question_answering import (
    classify_intent_node,
    retrieve_knowledge_node,
    generate_answer_node,
    fallback_response_node,
    send_response_node,
    should_generate_answer,
    create_qa_workflow,
    execute_qa_workflow,
)
from app.services.knowledge_base.retriever import RetrievalResult
from app.services.openai_client import OpenAIClient


@pytest.fixture
def mock_openai_client():
    """Create a mock OpenAI client for testing"""
    client = MagicMock(spec=OpenAIClient)
    
    # Default responses
    client.create_chat_completion_with_system_prompt = AsyncMock(
        return_value=("question", {"total_tokens": 100})
    )
    client.create_chat_completion = AsyncMock(
        return_value=(
            "Here's the answer to your question based on our knowledge base.",
            {"total_tokens": 150, "finish_reason": "stop"}
        )
    )
    
    return client


@pytest.fixture
def mock_retriever():
    """Create a mock retriever service for testing"""
    retriever = MagicMock()
    
    # Default: return some knowledge results
    retriever.retrieve = AsyncMock(return_value=[
        RetrievalResult(
            chunk_text="Our business hours are Monday to Friday, 9 AM to 5 PM.",
            similarity_score=0.85,
            document_title="Business Information",
            document_id=uuid.uuid4(),
            chunk_index=0,
        ),
    ])
    
    return retriever


@pytest.fixture
def mock_db_session():
    """Create a mock database session"""
    session = AsyncMock()
    return session


@pytest.fixture
def sample_state():
    """Create a sample conversation state for testing"""
    tenant_id = uuid.uuid4()
    conversation_id = uuid.uuid4()
    
    state = create_initial_state(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        customer_phone="+1234567890",
        initial_message="What are your business hours?",
    )
    
    # Add some metadata
    state["metadata"]["business_name"] = "Test Business"
    
    return state


class TestClassifyIntentNode:
    """Tests for intent classification node"""
    
    @pytest.mark.asyncio
    async def test_classify_question_intent(self, sample_state, mock_openai_client):
        """Test that question intent is correctly classified"""
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = (
            "question",
            {"total_tokens": 50}
        )
        
        result = await classify_intent_node(sample_state, mock_openai_client)
        
        assert result["current_intent"] == "question"
        mock_openai_client.create_chat_completion_with_system_prompt.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_classify_booking_intent(self, sample_state, mock_openai_client):
        """Test that booking intent is correctly classified"""
        sample_state["messages"][-1] = HumanMessage(
            content="I'd like to book an appointment for tomorrow"
        )
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = (
            "booking",
            {"total_tokens": 50}
        )
        
        result = await classify_intent_node(sample_state, mock_openai_client)
        
        assert result["current_intent"] == "booking"
    
    @pytest.mark.asyncio
    async def test_classify_human_request_intent(self, sample_state, mock_openai_client):
        """Test that human request intent is correctly classified"""
        sample_state["messages"][-1] = HumanMessage(
            content="Can I speak to a real person?"
        )
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = (
            "human_request",
            {"total_tokens": 50}
        )
        
        result = await classify_intent_node(sample_state, mock_openai_client)
        
        assert result["current_intent"] == "human_request"
    
    @pytest.mark.asyncio
    async def test_classify_invalid_intent_defaults_to_question(self, sample_state, mock_openai_client):
        """Test that invalid intent is normalized to 'question'"""
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = (
            "invalid_intent",
            {"total_tokens": 50}
        )
        
        result = await classify_intent_node(sample_state, mock_openai_client)
        
        assert result["current_intent"] == "question"
    
    @pytest.mark.asyncio
    async def test_classify_handles_error(self, sample_state, mock_openai_client):
        """Test that errors are handled gracefully with default intent"""
        mock_openai_client.create_chat_completion_with_system_prompt.side_effect = Exception(
            "API Error"
        )
        
        result = await classify_intent_node(sample_state, mock_openai_client)
        
        assert result["current_intent"] == "question"


class TestRetrieveKnowledgeNode:
    """Tests for knowledge retrieval node"""
    
    @pytest.mark.asyncio
    async def test_retrieve_with_results(self, sample_state, mock_db_session, mock_retriever):
        """Test knowledge retrieval with results found"""
        result = await retrieve_knowledge_node(sample_state, mock_db_session, mock_retriever)
        
        assert len(result["knowledge_context"]) == 1
        assert "Monday to Friday" in result["knowledge_context"][0]
        assert result["consecutive_low_confidence"] == 0  # Reset on success
        mock_retriever.retrieve.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_retrieve_with_no_results(self, sample_state, mock_db_session, mock_retriever):
        """Test knowledge retrieval with no results found"""
        mock_retriever.retrieve.return_value = []
        
        result = await retrieve_knowledge_node(sample_state, mock_db_session, mock_retriever)
        
        assert len(result["knowledge_context"]) == 0
        # Low confidence not reset when no knowledge found
        assert result.get("consecutive_low_confidence", 0) >= 0
    
    @pytest.mark.asyncio
    async def test_retrieve_filters_by_tenant(self, sample_state, mock_db_session, mock_retriever):
        """Test that retrieval correctly filters by tenant_id"""
        tenant_id = uuid.UUID(sample_state["tenant_id"])
        
        await retrieve_knowledge_node(sample_state, mock_db_session, mock_retriever)
        
        # Verify tenant_id was passed to retriever
        call_args = mock_retriever.retrieve.call_args
        assert call_args.kwargs["tenant_id"] == tenant_id
    
    @pytest.mark.asyncio
    async def test_retrieve_handles_error(self, sample_state, mock_db_session, mock_retriever):
        """Test that retrieval errors are handled gracefully"""
        mock_retriever.retrieve.side_effect = Exception("Database error")
        
        result = await retrieve_knowledge_node(sample_state, mock_db_session, mock_retriever)
        
        assert len(result["knowledge_context"]) == 0


class TestGenerateAnswerNode:
    """Tests for answer generation node"""
    
    @pytest.mark.asyncio
    async def test_generate_answer_with_knowledge(
        self, sample_state, mock_openai_client, mock_db_session
    ):
        """Test answer generation with knowledge context"""
        sample_state["knowledge_context"] = [
            "Our business hours are Monday to Friday, 9 AM to 5 PM."
        ]
        
        # Mock message service
        with patch("app.agents.workflows.question_answering.MessageService") as mock_msg_service:
            mock_service = MagicMock()
            mock_service.create_message = AsyncMock()
            mock_msg_service.return_value = mock_service
            
            result = await generate_answer_node(
                sample_state, mock_openai_client, mock_db_session
            )
        
        # Verify AI message was added to state
        assert len(result["messages"]) > len(sample_state["messages"])
        last_message = result["messages"][-1]
        assert isinstance(last_message, AIMessage)
        
        # Verify low confidence was reset
        assert result["consecutive_low_confidence"] == 0
        
        # Verify message was saved to database
        mock_service.create_message.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_generate_answer_without_knowledge(
        self, sample_state, mock_openai_client, mock_db_session
    ):
        """Test answer generation without knowledge context"""
        sample_state["knowledge_context"] = []
        
        with patch("app.agents.workflows.question_answering.MessageService") as mock_msg_service:
            mock_service = MagicMock()
            mock_service.create_message = AsyncMock()
            mock_msg_service.return_value = mock_service
            
            result = await generate_answer_node(
                sample_state, mock_openai_client, mock_db_session
            )
        
        # Should still generate an answer
        assert len(result["messages"]) > len(sample_state["messages"])
        last_message = result["messages"][-1]
        assert isinstance(last_message, AIMessage)
    
    @pytest.mark.asyncio
    async def test_generate_answer_handles_error(
        self, sample_state, mock_openai_client, mock_db_session
    ):
        """Test that generation errors result in handover"""
        mock_openai_client.create_chat_completion.side_effect = Exception("API error")
        
        with patch("app.agents.workflows.question_answering.MessageService"):
            result = await generate_answer_node(
                sample_state, mock_openai_client, mock_db_session
            )
        
        # Error should trigger handover
        assert result["requires_handover"] is True
        # Error message should still be added
        assert len(result["messages"]) > len(sample_state["messages"])


class TestFallbackResponseNode:
    """Tests for fallback response node"""
    
    @pytest.mark.asyncio
    async def test_fallback_response_generation(
        self, sample_state, mock_openai_client, mock_db_session
    ):
        """Test fallback response when no knowledge is found"""
        mock_openai_client.create_chat_completion.return_value = (
            "I don't have specific information about that. Would you like me to connect you with our team?",
            {"total_tokens": 100}
        )
        
        with patch("app.agents.workflows.question_answering.MessageService") as mock_msg_service:
            mock_service = MagicMock()
            mock_service.create_message = AsyncMock()
            mock_msg_service.return_value = mock_service
            
            result = await fallback_response_node(
                sample_state, mock_openai_client, mock_db_session
            )
        
        # Verify fallback message was added
        assert len(result["messages"]) > len(sample_state["messages"])
        last_message = result["messages"][-1]
        assert isinstance(last_message, AIMessage)
        
        # Verify low confidence was incremented
        assert result["consecutive_low_confidence"] > sample_state.get("consecutive_low_confidence", 0)
    
    @pytest.mark.asyncio
    async def test_fallback_handles_error(
        self, sample_state, mock_openai_client, mock_db_session
    ):
        """Test that fallback errors still produce a response"""
        mock_openai_client.create_chat_completion.side_effect = Exception("API error")
        
        with patch("app.agents.workflows.question_answering.MessageService"):
            result = await fallback_response_node(
                sample_state, mock_openai_client, mock_db_session
            )
        
        # Should still have a fallback message
        assert len(result["messages"]) > len(sample_state["messages"])
        last_message = result["messages"][-1]
        assert isinstance(last_message, AIMessage)


class TestSendResponseNode:
    """Tests for send response node"""
    
    @pytest.mark.asyncio
    async def test_send_response_marks_complete(self, sample_state, mock_db_session):
        """Test that send response node marks workflow as complete"""
        result = await send_response_node(sample_state, mock_db_session)
        
        assert result["metadata"]["response_sent"] is True


class TestConditionalEdge:
    """Tests for conditional edge logic"""
    
    def test_should_generate_with_knowledge(self, sample_state):
        """Test conditional returns 'generate' when knowledge is found"""
        sample_state["knowledge_context"] = ["Some knowledge"]
        
        result = should_generate_answer(sample_state)
        
        assert result == "generate"
    
    def test_should_fallback_without_knowledge(self, sample_state):
        """Test conditional returns 'fallback' when no knowledge is found"""
        sample_state["knowledge_context"] = []
        
        result = should_generate_answer(sample_state)
        
        assert result == "fallback"


class TestWorkflowIntegration:
    """Integration tests for complete workflow"""
    
    @pytest.mark.asyncio
    async def test_create_qa_workflow(self, mock_db_session):
        """Test that workflow can be created successfully"""
        with patch("app.agents.workflows.question_answering.get_openai_client") as mock_get_client, \
             patch("app.agents.workflows.question_answering.RetrieverService") as mock_retriever_cls:
            mock_get_client.return_value = MagicMock(spec=OpenAIClient)
            mock_retriever_cls.return_value = MagicMock()
            workflow = create_qa_workflow(mock_db_session)
        
        # Verify workflow is compiled
        assert workflow is not None
    
    @pytest.mark.asyncio
    async def test_execute_qa_workflow_with_knowledge(
        self, sample_state, mock_db_session, mock_openai_client, mock_retriever
    ):
        """Test complete workflow execution with knowledge found"""
        # Mock services
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = (
            "question",
            {"total_tokens": 50}
        )
        mock_openai_client.create_chat_completion.return_value = (
            "Our hours are 9 AM to 5 PM, Monday through Friday.",
            {"total_tokens": 100, "finish_reason": "stop"}
        )
        
        with patch("app.agents.workflows.question_answering.MessageService") as mock_msg_service:
            mock_service = MagicMock()
            mock_service.create_message = AsyncMock()
            mock_msg_service.return_value = mock_service
            
            result = await execute_qa_workflow(
                sample_state,
                mock_db_session,
                mock_openai_client,
                mock_retriever,
            )
        
        # Verify workflow completed successfully
        assert result["metadata"]["response_sent"] is True
        assert result["current_intent"] == "question"
        assert len(result["knowledge_context"]) > 0
        
        # Verify AI response was added
        ai_messages = [msg for msg in result["messages"] if isinstance(msg, AIMessage)]
        assert len(ai_messages) > 0
    
    @pytest.mark.asyncio
    async def test_execute_qa_workflow_without_knowledge(
        self, sample_state, mock_db_session, mock_openai_client, mock_retriever
    ):
        """Test complete workflow execution with no knowledge found (fallback path)"""
        # No knowledge results
        mock_retriever.retrieve.return_value = []
        
        # Mock services
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = (
            "question",
            {"total_tokens": 50}
        )
        mock_openai_client.create_chat_completion.return_value = (
            "I don't have information about that. Let me connect you with our team.",
            {"total_tokens": 100, "finish_reason": "stop"}
        )
        
        with patch("app.agents.workflows.question_answering.MessageService") as mock_msg_service:
            mock_service = MagicMock()
            mock_service.create_message = AsyncMock()
            mock_msg_service.return_value = mock_service
            
            result = await execute_qa_workflow(
                sample_state,
                mock_db_session,
                mock_openai_client,
                mock_retriever,
            )
        
        # Verify workflow completed with fallback
        assert result["metadata"]["response_sent"] is True
        assert len(result["knowledge_context"]) == 0
        
        # Low confidence should be incremented
        assert result["consecutive_low_confidence"] > 0
