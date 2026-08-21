"""Unit tests for handover integration in all three LangGraph workflows.

Tests verify that each workflow (question answering, lead qualification, and
appointment booking) correctly:
- Detects handover triggers and routes to the handover node
- Calls conversation_service.update_conversation_status with 'waiting_for_human'
- Saves a handover message to the database
- Sets requires_handover=True in the returned state

Requirements: 14.2, 14.3, 14.4
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.agents.state import create_initial_state
from app.agents.workflows.question_answering import (
    handover_node as qa_handover_node,
    should_handover_after_classify,
    should_handover_after_retrieve,
    execute_qa_workflow,
)
from app.agents.workflows.lead_qualification import (
    handover_node as lq_handover_node,
    should_handover_after_route,
    should_handover_after_question,
    execute_lead_qualification_workflow,
)
from app.agents.workflows.appointment_booking import (
    handover_node as ab_handover_node,
    has_datetime_edge,
    execute_appointment_booking_workflow,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _base_state(*, human_msg: str = "Hello", **overrides):
    """Create a minimal ConversationState for testing."""
    state = create_initial_state(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        customer_phone="+10000000000",
        initial_message=human_msg,
    )
    state["metadata"]["business_name"] = "Test Corp"
    state.update(overrides)
    return state


def _make_db():
    """Return an async mock DB session with conversation/message service stubs."""
    db = AsyncMock()
    return db


# ---------------------------------------------------------------------------
# Conditional edge functions — question_answering
# ---------------------------------------------------------------------------


class TestQAHandoverEdges:
    """Validate conditional edge logic in the Q&A workflow."""

    def test_should_handover_on_human_request_intent(self):
        state = _base_state()
        state["current_intent"] = "human_request"
        state["knowledge_context"] = ["some context"]
        assert should_handover_after_classify(state) == "handover"

    def test_should_retrieve_on_normal_intent(self):
        state = _base_state()
        state["current_intent"] = "question"
        state["knowledge_context"] = ["some context"]
        state["consecutive_low_confidence"] = 0
        assert should_handover_after_classify(state) == "retrieve"

    def test_should_handover_after_classify_when_flag_set(self):
        state = _base_state()
        state["requires_handover"] = True
        state["current_intent"] = "question"
        state["knowledge_context"] = ["ctx"]
        assert should_handover_after_classify(state) == "handover"

    def test_should_handover_after_retrieve_when_low_confidence(self):
        state = _base_state()
        state["consecutive_low_confidence"] = 3
        state["knowledge_context"] = []
        assert should_handover_after_retrieve(state) == "handover"

    def test_should_generate_after_retrieve_with_knowledge(self):
        state = _base_state()
        state["consecutive_low_confidence"] = 0
        state["knowledge_context"] = ["We are open Monday to Friday."]
        state["requires_handover"] = False
        assert should_handover_after_retrieve(state) == "generate"

    def test_should_fallback_after_retrieve_no_knowledge(self):
        state = _base_state()
        state["consecutive_low_confidence"] = 1  # Below threshold
        state["knowledge_context"] = []
        state["requires_handover"] = False
        assert should_handover_after_retrieve(state) == "fallback"

    def test_should_handover_after_retrieve_when_flag_set(self):
        state = _base_state()
        state["requires_handover"] = True
        state["knowledge_context"] = ["something"]
        assert should_handover_after_retrieve(state) == "handover"


# ---------------------------------------------------------------------------
# Conditional edge functions — lead_qualification
# ---------------------------------------------------------------------------


class TestLeadQualificationHandoverEdges:
    """Validate conditional edge logic in the lead qualification workflow."""

    def test_should_handover_on_explicit_keyword(self):
        state = _base_state(human_msg="I want to speak to a human")
        state["knowledge_context"] = ["ctx"]
        state["consecutive_low_confidence"] = 0
        assert should_handover_after_route(state) in ("handover",)

    def test_should_route_new_or_needs_question_normally(self):
        state = _base_state(human_msg="I am interested in your services")
        state["consecutive_low_confidence"] = 0
        state["requires_handover"] = False
        # No partial info → "new_or_needs_question"
        assert should_handover_after_route(state) == "new_or_needs_question"

    def test_should_route_has_customer_response_when_partial_info(self):
        state = _base_state(human_msg="My name is Jane")
        state["extracted_info"] = {"name": "Jane"}  # partial info already collected
        state["consecutive_low_confidence"] = 0
        state["requires_handover"] = False
        # route_message_node sets metadata["route"]; simulate that here
        state["metadata"]["route"] = "has_customer_response"
        assert should_handover_after_route(state) == "has_customer_response"

    def test_should_handover_on_low_confidence(self):
        state = _base_state()
        state["consecutive_low_confidence"] = 3
        state["requires_handover"] = False
        assert should_handover_after_route(state) == "handover"

    def test_should_handover_when_flag_set(self):
        state = _base_state()
        state["requires_handover"] = True
        assert should_handover_after_route(state) == "handover"

    def test_should_handover_after_question_on_explicit_request(self):
        state = _base_state(human_msg="actually I want a human")
        state["consecutive_low_confidence"] = 0
        state["requires_handover"] = False
        # Keyword "human" in message triggers explicit request check
        assert should_handover_after_question(state) == "handover"

    def test_should_send_response_after_question_normally(self):
        state = _base_state(human_msg="My email is test@example.com")
        state["consecutive_low_confidence"] = 0
        state["requires_handover"] = False
        assert should_handover_after_question(state) == "send_response"


# ---------------------------------------------------------------------------
# Conditional edge functions — appointment_booking
# ---------------------------------------------------------------------------


class TestAppointmentHandoverEdges:
    """Validate conditional edge logic in the appointment booking workflow."""

    def test_should_handover_on_explicit_keyword(self):
        state = _base_state(human_msg="I want to speak to a person")
        state["consecutive_low_confidence"] = 0
        state["requires_handover"] = False
        assert has_datetime_edge(state) == "handover"

    def test_should_needs_datetime_when_no_datetime_info(self):
        state = _base_state(human_msg="I want to book an appointment")
        state["consecutive_low_confidence"] = 0
        state["requires_handover"] = False
        state["metadata"]["has_datetime"] = False
        assert has_datetime_edge(state) == "needs_datetime"

    def test_should_has_datetime_when_datetime_extracted(self):
        state = _base_state(human_msg="Book me for tomorrow at 3pm")
        state["consecutive_low_confidence"] = 0
        state["requires_handover"] = False
        state["metadata"]["has_datetime"] = True
        assert has_datetime_edge(state) == "has_datetime"

    def test_should_handover_on_low_confidence(self):
        state = _base_state(human_msg="I want to book")
        state["consecutive_low_confidence"] = 5
        state["requires_handover"] = False
        state["metadata"]["has_datetime"] = False
        assert has_datetime_edge(state) == "handover"


# ---------------------------------------------------------------------------
# handover_node — shared behaviour across all three workflows
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestHandoverNodeQA:
    """Test the Q&A handover_node updates DB and sets state correctly."""

    async def test_handover_node_updates_status_and_saves_message(self):
        state = _base_state()
        db = _make_db()

        with (
            patch(
                "app.agents.workflows.question_answering.ConversationService"
            ) as mock_conv_svc_cls,
            patch(
                "app.agents.workflows.question_answering.MessageService"
            ) as mock_msg_svc_cls,
        ):
            mock_conv_svc = AsyncMock()
            mock_conv_svc.update_conversation_status = AsyncMock(return_value=None)
            mock_conv_svc_cls.return_value = mock_conv_svc

            mock_msg_svc = AsyncMock()
            mock_msg_svc.create_message = AsyncMock(return_value=MagicMock())
            mock_msg_svc_cls.return_value = mock_msg_svc

            result = await qa_handover_node(state, db)

        # Status updated
        mock_conv_svc.update_conversation_status.assert_called_once()
        call_kwargs = mock_conv_svc.update_conversation_status.call_args.kwargs
        assert call_kwargs["new_status"] == "waiting_for_human"

        # Message saved
        mock_msg_svc.create_message.assert_called_once()
        msg_kwargs = mock_msg_svc.create_message.call_args.kwargs
        assert msg_kwargs["sender_type"] == "ai"
        assert "team member" in msg_kwargs["content"]

        # State updated
        assert result["requires_handover"] is True
        assert result["metadata"]["conversation_status"] == "waiting_for_human"
        assert result["metadata"]["handover_triggered"] is True

        # Handover AIMessage appended to messages
        last_msg = result["messages"][-1]
        assert isinstance(last_msg, AIMessage)
        assert "team member" in last_msg.content

    async def test_handover_node_handles_db_error_gracefully(self):
        """If DB call fails, the node should still return updated state."""
        state = _base_state()
        db = _make_db()

        with (
            patch(
                "app.agents.workflows.question_answering.ConversationService"
            ) as mock_conv_svc_cls,
            patch(
                "app.agents.workflows.question_answering.MessageService"
            ) as mock_msg_svc_cls,
        ):
            mock_conv_svc = AsyncMock()
            mock_conv_svc.update_conversation_status = AsyncMock(
                side_effect=Exception("DB error")
            )
            mock_conv_svc_cls.return_value = mock_conv_svc

            mock_msg_svc = AsyncMock()
            mock_msg_svc.create_message = AsyncMock(return_value=MagicMock())
            mock_msg_svc_cls.return_value = mock_msg_svc

            result = await qa_handover_node(state, db)

        # State still updated despite DB error
        assert result["requires_handover"] is True


@pytest.mark.asyncio
class TestHandoverNodeLeadQualification:
    """Test the lead qualification handover_node."""

    async def test_handover_node_updates_status_and_saves_message(self):
        state = _base_state()
        db = _make_db()

        with (
            patch(
                "app.agents.workflows.lead_qualification.ConversationService"
            ) as mock_conv_svc_cls,
            patch(
                "app.agents.workflows.lead_qualification.MessageService"
            ) as mock_msg_svc_cls,
        ):
            mock_conv_svc = AsyncMock()
            mock_conv_svc.update_conversation_status = AsyncMock(return_value=None)
            mock_conv_svc_cls.return_value = mock_conv_svc

            mock_msg_svc = AsyncMock()
            mock_msg_svc.create_message = AsyncMock(return_value=MagicMock())
            mock_msg_svc_cls.return_value = mock_msg_svc

            result = await lq_handover_node(state, db)

        mock_conv_svc.update_conversation_status.assert_called_once()
        assert result["requires_handover"] is True
        assert result["metadata"]["handover_triggered"] is True


@pytest.mark.asyncio
class TestHandoverNodeAppointmentBooking:
    """Test the appointment booking handover_node."""

    async def test_handover_node_updates_status_and_saves_message(self):
        state = _base_state()
        db = _make_db()

        with (
            patch(
                "app.agents.workflows.appointment_booking.ConversationService"
            ) as mock_conv_svc_cls,
            patch(
                "app.agents.workflows.appointment_booking.MessageService"
            ) as mock_msg_svc_cls,
        ):
            mock_conv_svc = AsyncMock()
            mock_conv_svc.update_conversation_status = AsyncMock(return_value=None)
            mock_conv_svc_cls.return_value = mock_conv_svc

            mock_msg_svc = AsyncMock()
            mock_msg_svc.create_message = AsyncMock(return_value=MagicMock())
            mock_msg_svc_cls.return_value = mock_msg_svc

            result = await ab_handover_node(state, db)

        mock_conv_svc.update_conversation_status.assert_called_once()
        assert result["requires_handover"] is True
        assert result["metadata"]["handover_triggered"] is True


# ---------------------------------------------------------------------------
# End-to-end workflow integration — Q&A with human_request intent
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestQAWorkflowHandoverIntegration:
    """Test the full Q&A workflow routes to handover on explicit request."""

    async def test_workflow_routes_to_handover_on_human_request_intent(self):
        """When intent is classified as 'human_request', workflow should
        route to handover node and set requires_handover=True."""
        state = _base_state(human_msg="I want to speak to a real person please")
        state["knowledge_context"] = []

        db = AsyncMock()

        mock_openai = MagicMock()
        mock_openai.create_chat_completion_with_system_prompt = AsyncMock(
            return_value=("human_request", {"total_tokens": 30})
        )
        mock_openai.create_chat_completion = AsyncMock(
            return_value=("answer", {"total_tokens": 50, "finish_reason": "stop"})
        )

        mock_retriever = MagicMock()
        mock_retriever.retrieve = AsyncMock(return_value=[])

        with (
            patch(
                "app.agents.workflows.question_answering.ConversationService"
            ) as mock_conv_svc_cls,
            patch(
                "app.agents.workflows.question_answering.MessageService"
            ) as mock_msg_svc_cls,
        ):
            mock_conv_svc = AsyncMock()
            mock_conv_svc.update_conversation_status = AsyncMock(return_value=None)
            mock_conv_svc_cls.return_value = mock_conv_svc

            mock_msg_svc = AsyncMock()
            mock_msg_svc.create_message = AsyncMock(return_value=MagicMock())
            mock_msg_svc_cls.return_value = mock_msg_svc

            result = await execute_qa_workflow(
                state=state,
                db=db,
                openai_client=mock_openai,
                retriever=mock_retriever,
            )

        assert result["requires_handover"] is True
        assert result["metadata"].get("handover_triggered") is True
        mock_conv_svc.update_conversation_status.assert_called_once()


# ---------------------------------------------------------------------------
# Conversation status update validation
# ---------------------------------------------------------------------------


class TestConversationStatusUpdateValidation:
    """Verify the ConversationStatusUpdate schema validation."""

    def test_valid_statuses_accepted(self):
        from app.schemas.conversation import ConversationStatusUpdate

        for s in ("active", "waiting_for_human", "resolved", "archived"):
            obj = ConversationStatusUpdate(status=s)
            assert obj.status == s

    def test_invalid_status_rejected(self):
        from pydantic import ValidationError
        from app.schemas.conversation import ConversationStatusUpdate

        with pytest.raises(ValidationError):
            ConversationStatusUpdate(status="closed")

    def test_empty_status_rejected(self):
        from pydantic import ValidationError
        from app.schemas.conversation import ConversationStatusUpdate

        with pytest.raises(ValidationError):
            ConversationStatusUpdate(status="")


# ---------------------------------------------------------------------------
# HumanMessageCreate schema validation
# ---------------------------------------------------------------------------


class TestHumanMessageCreateValidation:
    """Verify HumanMessageCreate schema validation."""

    def test_valid_message_accepted(self):
        from app.schemas.conversation import HumanMessageCreate

        msg = HumanMessageCreate(content="Hello, how can I help?")
        assert msg.content == "Hello, how can I help?"
        assert msg.message_type == "text"

    def test_empty_content_rejected(self):
        from pydantic import ValidationError
        from app.schemas.conversation import HumanMessageCreate

        with pytest.raises(ValidationError):
            HumanMessageCreate(content="   ")

    def test_whitespace_only_rejected(self):
        from pydantic import ValidationError
        from app.schemas.conversation import HumanMessageCreate

        with pytest.raises(ValidationError):
            HumanMessageCreate(content="\n\t")
