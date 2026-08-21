from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agents.state import (
    ConversationState,
    create_initial_state,
    should_trigger_handover,
    update_conversation_state,
)
from app.agents.orchestrator import AIOrchestrator
from app.agents.workflows.question_answering import (
    should_generate_answer,
    create_qa_workflow,
    execute_qa_workflow,
)
from app.agents.workflows.lead_qualification import (
    REQUIRED_FIELDS,
    _missing_fields,
    route_message_node,
    route_message_edge,
    check_info_completeness_node,
    has_complete_info,
    extract_info_node,
    ask_next_question_node,
    save_lead_node,
    execute_lead_qualification_workflow,
)
from app.agents.workflows.appointment_booking import (
    check_calendar_connected_node,
    calendar_connected_edge,
    check_has_datetime_node,
    has_datetime_edge,
    book_appointment_node,
    execute_appointment_booking_workflow,
)
from app.services.knowledge_base.retriever import RetrievalResult
from app.services.openai_client import OpenAIClient


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_id():
    return uuid.uuid4()


@pytest.fixture
def conversation_id():
    return uuid.uuid4()


@pytest.fixture
def sample_state(tenant_id, conversation_id):
    state = create_initial_state(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        customer_phone="+1234567890",
        initial_message="What are your business hours?",
    )
    state["metadata"]["business_name"] = "Test Business"
    return state


@pytest.fixture
def mock_openai_client():
    client = MagicMock(spec=OpenAIClient)
    client.create_chat_completion_with_system_prompt = AsyncMock(
        return_value=("question", {"total_tokens": 50})
    )
    client.create_chat_completion = AsyncMock(
        return_value=("Here is the answer.", {"total_tokens": 120, "finish_reason": "stop"})
    )
    return client


@pytest.fixture
def mock_db():
    return AsyncMock()


@pytest.fixture
def mock_retriever():
    retriever = MagicMock()
    retriever.retrieve = AsyncMock(
        return_value=[
            RetrievalResult(
                chunk_text="Business hours are Mon-Fri 9AM-5PM.",
                similarity_score=0.88,
                document_title="Business Info",
                document_id=uuid.uuid4(),
                chunk_index=0,
            )
        ]
    )
    return retriever


# ===========================================================================
# 1. ConversationState helpers
# ===========================================================================


class TestConversationState:
    def test_create_initial_state_with_message(self, tenant_id, conversation_id):
        state = create_initial_state(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            customer_phone="+10000000001",
            initial_message="Hello",
        )
        assert state["tenant_id"] == str(tenant_id)
        assert state["conversation_id"] == str(conversation_id)
        assert state["customer_phone"] == "+10000000001"
        assert len(state["messages"]) == 1
        assert isinstance(state["messages"][0], HumanMessage)
        assert state["messages"][0].content == "Hello"
        assert state["workflow_type"] == "qa"
        assert state["requires_handover"] is False
        assert state["consecutive_low_confidence"] == 0

    def test_create_initial_state_without_message(self, tenant_id, conversation_id):
        state = create_initial_state(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            customer_phone="+10000000002",
        )
        assert len(state["messages"]) == 0
        assert state["extracted_info"] == {}
        assert state["knowledge_context"] == []

    def test_should_trigger_handover_explicit_flag(self, sample_state):
        state = update_conversation_state(sample_state, requires_handover=True)
        assert should_trigger_handover(state) is True

    def test_should_trigger_handover_low_confidence(self, sample_state):
        sample_state["consecutive_low_confidence"] = 3
        assert should_trigger_handover(sample_state) is True

    def test_should_trigger_handover_complex_intent(self, sample_state):
        state = update_conversation_state(sample_state, intent="complaint")
        assert should_trigger_handover(state) is True

    def test_should_trigger_handover_human_request_intent(self, sample_state):
        state = update_conversation_state(sample_state, intent="human_request")
        assert should_trigger_handover(state) is True

    def test_should_not_trigger_handover_normal_state(self, sample_state):
        assert should_trigger_handover(sample_state) is False

    def test_should_not_trigger_handover_low_confidence_below_threshold(self, sample_state):
        sample_state["consecutive_low_confidence"] = 2
        assert should_trigger_handover(sample_state) is False


# ===========================================================================
# 2. AIOrchestrator keyword classifier
# ===========================================================================


class TestOrchestratorWorkflowClassifier:
    def _make_orchestrator(self):
        return AIOrchestrator(db=AsyncMock())

    def _fresh_state(self):
        return create_initial_state(
            tenant_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            customer_phone="+1000000000",
        )

    def test_classify_booking_keywords(self):
        orch = self._make_orchestrator()
        assert orch._classify_workflow("I want to book an appointment", self._fresh_state()) == "appointment_booking"

    def test_classify_booking_keyword_schedule(self):
        orch = self._make_orchestrator()
        assert orch._classify_workflow("Can I schedule a time?", self._fresh_state()) == "appointment_booking"

    def test_classify_handover_keyword_human(self):
        orch = self._make_orchestrator()
        assert orch._classify_workflow("I want to speak to a human", self._fresh_state()) == "handover"

    def test_classify_handover_keyword_agent(self):
        orch = self._make_orchestrator()
        assert orch._classify_workflow("Can I speak to an agent?", self._fresh_state()) == "handover"

    def test_classify_lead_keywords_no_existing_intent(self):
        orch = self._make_orchestrator()
        result = orch._classify_workflow("I'm interested in pricing", self._fresh_state())
        assert result == "lead_qualification"

    def test_classify_lead_keywords_with_existing_intent_preserved(self):
        orch = self._make_orchestrator()
        state = self._fresh_state()
        state = update_conversation_state(state, intent="qa", workflow_type="qa")
        result = orch._classify_workflow("I'm interested in pricing", state)
        assert result != "lead_qualification"

    def test_classify_default_qa(self):
        orch = self._make_orchestrator()
        assert orch._classify_workflow("What are your hours?", self._fresh_state()) == "qa"

    def test_handover_priority_over_booking(self):
        orch = self._make_orchestrator()
        result = orch._classify_workflow("I want to speak to a human about booking", self._fresh_state())
        assert result == "handover"


# ===========================================================================
# 3. AIOrchestrator._get_last_ai_response
# ===========================================================================


class TestOrchestratorGetLastAiResponse:
    def test_get_last_ai_response_finds_message(self):
        state = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1000000000", "Hi")
        state = update_conversation_state(state, new_message=AIMessage(content="Hello there!"))
        assert AIOrchestrator._get_last_ai_response(state) == "Hello there!"

    def test_get_last_ai_response_no_ai_messages(self):
        state = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1000000000", "Hi")
        assert AIOrchestrator._get_last_ai_response(state) is None

    def test_get_last_ai_response_empty_messages(self):
        state = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1000000000")
        assert AIOrchestrator._get_last_ai_response(state) is None

    def test_get_last_ai_response_returns_last_not_first(self):
        state = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1000000000", "Hi")
        state = update_conversation_state(state, new_message=AIMessage(content="First reply"))
        state = update_conversation_state(state, new_message=HumanMessage(content="Follow up"))
        state = update_conversation_state(state, new_message=AIMessage(content="Second reply"))
        assert AIOrchestrator._get_last_ai_response(state) == "Second reply"


# ===========================================================================
# 4. AIOrchestrator.process_message routing (mocked)
# ===========================================================================


class TestOrchestratorProcessMessage:
    def _build_state(self, message="Hello"):
        state = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1000000001", message)
        return state

    def _make_workflow_return(self, state):
        return update_conversation_state(
            state,
            new_message=AIMessage(content="AI response"),
            metadata_updates={"response_sent": True},
        )

    @pytest.mark.asyncio
    async def test_process_message_routes_to_qa(self):
        state = self._build_state("What are your hours?")
        with (
            patch("app.agents.orchestrator.load_state_from_conversation", return_value=None),
            patch("app.agents.orchestrator.create_initial_state", return_value=state),
            patch("app.agents.orchestrator.execute_qa_workflow", new_callable=AsyncMock) as mock_qa,
            patch("app.agents.orchestrator.execute_lead_qualification_workflow", new_callable=AsyncMock) as mock_lead,
            patch("app.agents.orchestrator.execute_appointment_booking_workflow", new_callable=AsyncMock) as mock_booking,
            patch("app.agents.orchestrator.save_state_to_conversation", new_callable=AsyncMock, return_value=True),
        ):
            mock_qa.return_value = self._make_workflow_return(state)
            orch = AIOrchestrator(db=AsyncMock())
            orch._get_business_info = AsyncMock(return_value={"name": "T", "greeting_message": None, "ai_configuration": {}})
            orch._send_whatsapp_response = AsyncMock(side_effect=lambda **kw: kw["state"])
            await orch.process_message(uuid.uuid4(), uuid.uuid4(), "+1000000001", "What are your hours?")
            mock_qa.assert_called_once()
            mock_lead.assert_not_called()
            mock_booking.assert_not_called()

    @pytest.mark.asyncio
    async def test_process_message_routes_to_booking(self):
        state = self._build_state("I want to book an appointment")
        with (
            patch("app.agents.orchestrator.load_state_from_conversation", return_value=None),
            patch("app.agents.orchestrator.create_initial_state", return_value=state),
            patch("app.agents.orchestrator.execute_qa_workflow", new_callable=AsyncMock) as mock_qa,
            patch("app.agents.orchestrator.execute_lead_qualification_workflow", new_callable=AsyncMock) as mock_lead,
            patch("app.agents.orchestrator.execute_appointment_booking_workflow", new_callable=AsyncMock) as mock_booking,
            patch("app.agents.orchestrator.save_state_to_conversation", new_callable=AsyncMock, return_value=True),
        ):
            mock_booking.return_value = self._make_workflow_return(state)
            orch = AIOrchestrator(db=AsyncMock())
            orch._get_business_info = AsyncMock(return_value={"name": "T", "greeting_message": None, "ai_configuration": {}})
            orch._send_whatsapp_response = AsyncMock(side_effect=lambda **kw: kw["state"])
            await orch.process_message(uuid.uuid4(), uuid.uuid4(), "+1000000001", "I want to book an appointment")
            mock_booking.assert_called_once()
            mock_qa.assert_not_called()
            mock_lead.assert_not_called()

    @pytest.mark.asyncio
    async def test_process_message_routes_to_lead(self):
        state = self._build_state("I am interested in pricing")
        with (
            patch("app.agents.orchestrator.load_state_from_conversation", return_value=None),
            patch("app.agents.orchestrator.create_initial_state", return_value=state),
            patch("app.agents.orchestrator.execute_qa_workflow", new_callable=AsyncMock) as mock_qa,
            patch("app.agents.orchestrator.execute_lead_qualification_workflow", new_callable=AsyncMock) as mock_lead,
            patch("app.agents.orchestrator.execute_appointment_booking_workflow", new_callable=AsyncMock) as mock_booking,
            patch("app.agents.orchestrator.save_state_to_conversation", new_callable=AsyncMock, return_value=True),
        ):
            mock_lead.return_value = self._make_workflow_return(state)
            orch = AIOrchestrator(db=AsyncMock())
            orch._get_business_info = AsyncMock(return_value={"name": "T", "greeting_message": None, "ai_configuration": {}})
            orch._send_whatsapp_response = AsyncMock(side_effect=lambda **kw: kw["state"])
            await orch.process_message(uuid.uuid4(), uuid.uuid4(), "+1000000001", "I am interested in pricing")
            mock_lead.assert_called_once()
            mock_qa.assert_not_called()
            mock_booking.assert_not_called()

    @pytest.mark.asyncio
    async def test_process_message_handover_keyword(self):
        state = self._build_state("I want to speak to a human")
        with (
            patch("app.agents.orchestrator.load_state_from_conversation", return_value=None),
            patch("app.agents.orchestrator.create_initial_state", return_value=state),
            patch("app.agents.orchestrator.execute_qa_workflow", new_callable=AsyncMock) as mock_qa,
            patch("app.agents.orchestrator.save_state_to_conversation", new_callable=AsyncMock, return_value=True),
        ):
            orch = AIOrchestrator(db=AsyncMock())
            orch._get_business_info = AsyncMock(return_value={"name": "T", "greeting_message": None, "ai_configuration": {}})
            orch.handle_handover = AsyncMock(return_value=update_conversation_state(state, requires_handover=True))
            await orch.process_message(uuid.uuid4(), uuid.uuid4(), "+1000000001", "I want to speak to a human")
            orch.handle_handover.assert_called_once()
            mock_qa.assert_not_called()

    @pytest.mark.asyncio
    async def test_process_message_skips_ai_when_waiting_for_human(self):
        state = self._build_state("Follow up")
        state["metadata"]["conversation_status"] = "waiting_for_human"
        with (
            patch("app.agents.orchestrator.load_state_from_conversation", return_value=state),
            patch("app.agents.orchestrator.execute_qa_workflow", new_callable=AsyncMock) as mock_qa,
            patch("app.agents.orchestrator.execute_lead_qualification_workflow", new_callable=AsyncMock) as mock_lead,
            patch("app.agents.orchestrator.execute_appointment_booking_workflow", new_callable=AsyncMock) as mock_booking,
        ):
            orch = AIOrchestrator(db=AsyncMock())
            orch._get_business_info = AsyncMock(return_value={"name": "T", "greeting_message": None, "ai_configuration": {}})
            await orch.process_message(uuid.uuid4(), uuid.uuid4(), "+1000000001", "Follow up")
            mock_qa.assert_not_called()
            mock_lead.assert_not_called()
            mock_booking.assert_not_called()

    @pytest.mark.asyncio
    async def test_process_message_handles_workflow_error_gracefully(self):
        state = self._build_state("Hello")
        with (
            patch("app.agents.orchestrator.load_state_from_conversation", return_value=None),
            patch("app.agents.orchestrator.create_initial_state", return_value=state),
            patch("app.agents.orchestrator.execute_qa_workflow", new_callable=AsyncMock, side_effect=RuntimeError("boom")),
            patch("app.agents.orchestrator.save_state_to_conversation", new_callable=AsyncMock, return_value=True),
        ):
            orch = AIOrchestrator(db=AsyncMock())
            orch._get_business_info = AsyncMock(return_value={"name": "T", "greeting_message": None, "ai_configuration": {}})
            orch._send_whatsapp_response = AsyncMock(side_effect=lambda **kw: kw["state"])
            result = await orch.process_message(uuid.uuid4(), uuid.uuid4(), "+1000000001", "Hello")
            assert result is not None


# ===========================================================================
# 5. QA workflow smoke tests
# ===========================================================================


class TestQAWorkflowSmoke:
    def test_should_generate_with_knowledge(self, sample_state):
        sample_state["knowledge_context"] = ["Some relevant chunk."]
        assert should_generate_answer(sample_state) == "generate"

    def test_should_fallback_without_knowledge(self, sample_state):
        sample_state["knowledge_context"] = []
        assert should_generate_answer(sample_state) == "fallback"

    @pytest.mark.asyncio
    async def test_create_qa_workflow_compiles(self, mock_db, mock_openai_client, mock_retriever):
        compiled = create_qa_workflow(mock_db, openai_client=mock_openai_client, retriever=mock_retriever)
        assert compiled is not None

    @pytest.mark.asyncio
    async def test_execute_qa_workflow_runs_end_to_end(self, sample_state, mock_db, mock_openai_client, mock_retriever):
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = ("question", {"total_tokens": 40})
        mock_openai_client.create_chat_completion.return_value = ("Our hours are 9AM-5PM.", {"total_tokens": 80, "finish_reason": "stop"})
        with patch("app.agents.workflows.question_answering.MessageService") as MockMS:
            mock_svc = MagicMock()
            mock_svc.create_message = AsyncMock()
            MockMS.return_value = mock_svc
            result = await execute_qa_workflow(sample_state, mock_db, mock_openai_client, mock_retriever)
        assert result["metadata"].get("response_sent") is True
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1


# ===========================================================================
# 6. Lead qualification - node tests
# ===========================================================================


class TestLeadQualificationNodes:
    def test_route_message_new_session_no_partial_info(self, sample_state):
        sample_state["extracted_info"] = {}
        result = route_message_node(sample_state)
        assert result["metadata"]["route"] == "new_or_needs_question"

    def test_route_message_has_reply_with_partial_info(self, sample_state):
        sample_state["extracted_info"] = {"name": "Alice"}
        result = route_message_node(sample_state)
        assert result["metadata"]["route"] == "has_customer_response"

    def test_route_message_edge_routes_correctly(self, sample_state):
        sample_state["metadata"]["route"] = "has_customer_response"
        assert route_message_edge(sample_state) == "has_customer_response"
        sample_state["metadata"]["route"] = "new_or_needs_question"
        assert route_message_edge(sample_state) == "new_or_needs_question"

    def test_check_completeness_all_missing(self, sample_state):
        sample_state["extracted_info"] = {}
        result = check_info_completeness_node(sample_state)
        assert set(result["metadata"]["missing_fields"]) == set(REQUIRED_FIELDS)

    def test_check_completeness_partial(self, sample_state):
        sample_state["extracted_info"] = {"name": "Bob"}
        result = check_info_completeness_node(sample_state)
        missing = result["metadata"]["missing_fields"]
        assert "name" not in missing
        assert "email" in missing
        assert "service_interest" in missing

    def test_check_completeness_complete(self, sample_state):
        sample_state["extracted_info"] = {"name": "Bob", "email": "b@b.com", "service_interest": "consulting"}
        result = check_info_completeness_node(sample_state)
        assert result["metadata"]["missing_fields"] == []

    def test_has_complete_info_edge(self, sample_state):
        sample_state["metadata"]["missing_fields"] = []
        assert has_complete_info(sample_state) == "complete"
        sample_state["metadata"]["missing_fields"] = ["email"]
        assert has_complete_info(sample_state) == "incomplete"

    def test_missing_fields_none_extracted(self, sample_state):
        sample_state["extracted_info"] = {}
        assert set(_missing_fields(sample_state)) == {"name", "email", "service_interest"}

    def test_missing_fields_all_present(self, sample_state):
        sample_state["extracted_info"] = {"name": "X", "email": "x@x.com", "service_interest": "y"}
        assert _missing_fields(sample_state) == []

    @pytest.mark.asyncio
    async def test_extract_info_from_message(self, sample_state, mock_openai_client):
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = (
            '{"name": "Alice Smith", "email": "alice@example.com"}', {"total_tokens": 30}
        )
        result = await extract_info_node(sample_state, mock_openai_client)
        assert result["extracted_info"].get("name") == "Alice Smith"
        assert result["extracted_info"].get("email") == "alice@example.com"

    @pytest.mark.asyncio
    async def test_extract_info_invalid_json_handled(self, sample_state, mock_openai_client):
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = ("not json", {"total_tokens": 10})
        result = await extract_info_node(sample_state, mock_openai_client)
        assert result["extracted_info"] == sample_state["extracted_info"]

    @pytest.mark.asyncio
    async def test_extract_info_openai_error_handled(self, sample_state, mock_openai_client):
        mock_openai_client.create_chat_completion_with_system_prompt.side_effect = RuntimeError("API down")
        result = await extract_info_node(sample_state, mock_openai_client)
        assert result is not None

    @pytest.mark.asyncio
    async def test_extract_info_no_human_message(self, sample_state, mock_openai_client):
        sample_state["messages"] = [AIMessage(content="How can I help?")]
        await extract_info_node(sample_state, mock_openai_client)
        mock_openai_client.create_chat_completion_with_system_prompt.assert_not_called()

    @pytest.mark.asyncio
    async def test_ask_next_question_name(self, sample_state, mock_openai_client, mock_db):
        sample_state["metadata"]["missing_fields"] = ["name", "email", "service_interest"]
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = ("Could you share your name?", {"total_tokens": 20})
        with patch("app.agents.workflows.lead_qualification.MessageService") as MockMS:
            mock_svc = MagicMock()
            mock_svc.create_message = AsyncMock()
            MockMS.return_value = mock_svc
            result = await ask_next_question_node(sample_state, mock_openai_client, mock_db)
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) == 1
        assert len(ai_msgs[0].content) > 0

    @pytest.mark.asyncio
    async def test_ask_next_question_openai_failure_uses_fallback(self, sample_state, mock_openai_client, mock_db):
        sample_state["metadata"]["missing_fields"] = ["name"]
        mock_openai_client.create_chat_completion_with_system_prompt.side_effect = RuntimeError("down")
        with patch("app.agents.workflows.lead_qualification.MessageService") as MockMS:
            mock_svc = MagicMock()
            mock_svc.create_message = AsyncMock()
            MockMS.return_value = mock_svc
            result = await ask_next_question_node(sample_state, mock_openai_client, mock_db)
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) == 1
        assert len(ai_msgs[0].content) > 0

    @pytest.mark.asyncio
    async def test_save_lead_node_success(self, sample_state, mock_db):
        sample_state["extracted_info"] = {"name": "Alice", "email": "a@a.com", "service_interest": "consulting"}
        mock_lead = MagicMock()
        mock_lead.id = uuid.uuid4()
        with (
            patch("app.agents.workflows.lead_qualification.LeadService") as MockLS,
            patch("app.agents.workflows.lead_qualification.MessageService") as MockMS,
        ):
            mock_ls = MagicMock()
            mock_ls.create_lead = AsyncMock(return_value=mock_lead)
            MockLS.return_value = mock_ls
            mock_ms = MagicMock()
            mock_ms.create_message = AsyncMock()
            MockMS.return_value = mock_ms
            result = await save_lead_node(sample_state, mock_db)
        assert result["metadata"].get("lead_created") is True
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) == 1

    @pytest.mark.asyncio
    async def test_save_lead_node_failure_graceful(self, sample_state, mock_db):
        sample_state["extracted_info"] = {"name": "Bob", "email": "b@b.com", "service_interest": "support"}
        with (
            patch("app.agents.workflows.lead_qualification.LeadService") as MockLS,
            patch("app.agents.workflows.lead_qualification.MessageService") as MockMS,
        ):
            mock_ls = MagicMock()
            mock_ls.create_lead = AsyncMock(side_effect=RuntimeError("DB error"))
            MockLS.return_value = mock_ls
            mock_ms = MagicMock()
            mock_ms.create_message = AsyncMock()
            MockMS.return_value = mock_ms
            result = await save_lead_node(sample_state, mock_db)
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) == 1


# ===========================================================================
# 7. Lead qualification - end-to-end
# ===========================================================================


class TestLeadQualificationWorkflowEndToEnd:
    @pytest.mark.asyncio
    async def test_workflow_asks_for_missing_info_first_turn(self, sample_state, mock_openai_client, mock_db):
        sample_state["extracted_info"] = {}
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = ("Could you please share your name?", {"total_tokens": 20})
        with patch("app.agents.workflows.lead_qualification.MessageService") as MockMS:
            mock_ms = MagicMock()
            mock_ms.create_message = AsyncMock()
            MockMS.return_value = mock_ms
            result = await execute_lead_qualification_workflow(sample_state, mock_db, mock_openai_client)
        assert result["metadata"].get("response_sent") is True
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1

    @pytest.mark.asyncio
    async def test_workflow_saves_lead_when_all_info_collected(self, sample_state, mock_openai_client, mock_db):
        sample_state["extracted_info"] = {"name": "Alice", "email": "a@a.com", "service_interest": "consulting"}
        mock_lead = MagicMock()
        mock_lead.id = uuid.uuid4()
        with (
            patch("app.agents.workflows.lead_qualification.LeadService") as MockLS,
            patch("app.agents.workflows.lead_qualification.MessageService") as MockMS,
        ):
            mock_ls = MagicMock()
            mock_ls.create_lead = AsyncMock(return_value=mock_lead)
            MockLS.return_value = mock_ls
            mock_ms = MagicMock()
            mock_ms.create_message = AsyncMock()
            MockMS.return_value = mock_ms
            result = await execute_lead_qualification_workflow(sample_state, mock_db, mock_openai_client)
        assert result["metadata"].get("lead_created") is True
        assert result["metadata"].get("response_sent") is True

    @pytest.mark.asyncio
    async def test_workflow_handles_lead_save_failure_gracefully(self, sample_state, mock_openai_client, mock_db):
        sample_state["extracted_info"] = {"name": "Alice", "email": "a@a.com", "service_interest": "consulting"}
        with (
            patch("app.agents.workflows.lead_qualification.LeadService") as MockLS,
            patch("app.agents.workflows.lead_qualification.MessageService") as MockMS,
        ):
            mock_ls = MagicMock()
            mock_ls.create_lead = AsyncMock(side_effect=RuntimeError("DB error"))
            MockLS.return_value = mock_ls
            mock_ms = MagicMock()
            mock_ms.create_message = AsyncMock()
            MockMS.return_value = mock_ms
            result = await execute_lead_qualification_workflow(sample_state, mock_db, mock_openai_client)
        assert result is not None
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1


# ===========================================================================
# 8. Appointment booking - node tests
# ===========================================================================


def _make_business_mock(connected):
    biz = MagicMock()
    biz.name = "Test Business"
    biz.calendar_provider = "google" if connected else None
    biz.calendar_access_token = "token123" if connected else None
    return biz


def _mock_db_execute(business_mock):
    db = AsyncMock()
    result_mock = MagicMock()
    result_mock.scalar_one_or_none.return_value = business_mock
    db.execute = AsyncMock(return_value=result_mock)
    return db


class TestAppointmentBookingNodes:
    @pytest.mark.asyncio
    async def test_check_calendar_connected(self, sample_state):
        db = _mock_db_execute(_make_business_mock(connected=True))
        result = await check_calendar_connected_node(sample_state, db)
        assert result["metadata"]["calendar_connected"] is True

    @pytest.mark.asyncio
    async def test_check_calendar_not_connected(self, sample_state):
        db = _mock_db_execute(_make_business_mock(connected=False))
        result = await check_calendar_connected_node(sample_state, db)
        assert result["metadata"]["calendar_connected"] is False

    @pytest.mark.asyncio
    async def test_check_calendar_business_not_found(self, sample_state):
        db = _mock_db_execute(None)
        result = await check_calendar_connected_node(sample_state, db)
        assert result["metadata"]["calendar_connected"] is False

    @pytest.mark.asyncio
    async def test_check_calendar_db_error_handled(self, sample_state):
        db = AsyncMock()
        db.execute = AsyncMock(side_effect=RuntimeError("db error"))
        result = await check_calendar_connected_node(sample_state, db)
        assert result["metadata"]["calendar_connected"] is False

    def test_calendar_connected_edge(self, sample_state):
        sample_state["metadata"]["calendar_connected"] = True
        assert calendar_connected_edge(sample_state) == "connected"
        sample_state["metadata"]["calendar_connected"] = False
        assert calendar_connected_edge(sample_state) == "not_connected"

    @pytest.mark.asyncio
    async def test_check_has_datetime_extracts_from_message(self, sample_state, mock_openai_client):
        tomorrow = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)).strftime("%Y-%m-%d")
        sample_state["messages"] = [HumanMessage(content="Tomorrow at 3pm")]
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = (
            json.dumps({"preferred_date": tomorrow, "preferred_time": "15:00"}), {"total_tokens": 30}
        )
        result = await check_has_datetime_node(sample_state, mock_openai_client)
        assert result["metadata"]["has_datetime"] is True
        assert result["extracted_info"]["preferred_date"] == tomorrow
        assert result["extracted_info"]["preferred_time"] == "15:00"

    @pytest.mark.asyncio
    async def test_check_has_datetime_missing_info(self, sample_state, mock_openai_client):
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = ("{}", {"total_tokens": 10})
        result = await check_has_datetime_node(sample_state, mock_openai_client)
        assert result["metadata"]["has_datetime"] is False

    @pytest.mark.asyncio
    async def test_check_has_datetime_openai_error_handled(self, sample_state, mock_openai_client):
        mock_openai_client.create_chat_completion_with_system_prompt.side_effect = RuntimeError("down")
        result = await check_has_datetime_node(sample_state, mock_openai_client)
        assert result is not None

    def test_has_datetime_edge(self, sample_state):
        sample_state["metadata"]["has_datetime"] = True
        assert has_datetime_edge(sample_state) == "has_datetime"
        sample_state["metadata"]["has_datetime"] = False
        assert has_datetime_edge(sample_state) == "needs_datetime"

    @pytest.mark.asyncio
    async def test_book_appointment_success(self, sample_state, mock_db):
        tomorrow = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)).strftime("%Y-%m-%d")
        sample_state["extracted_info"] = {"name": "Alice", "service_type": "Haircut", "preferred_date": tomorrow, "preferred_time": "10:00"}
        sample_state["metadata"]["start_time_iso"] = f"{tomorrow}T10:00:00"
        sample_state["metadata"]["end_time_iso"] = f"{tomorrow}T11:00:00"
        mock_appointment = MagicMock()
        mock_appointment.id = uuid.uuid4()
        with patch("app.agents.workflows.appointment_booking.AppointmentService") as MockAS:
            mock_as = MagicMock()
            mock_as.create_appointment = AsyncMock(return_value=mock_appointment)
            MockAS.return_value = mock_as
            result = await book_appointment_node(sample_state, mock_db)
        assert result["metadata"]["booking_success"] is True
        assert "appointment_id" in result["metadata"]

    @pytest.mark.asyncio
    async def test_book_appointment_failure_handled_gracefully(self, sample_state, mock_db):
        tomorrow = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)).strftime("%Y-%m-%d")
        sample_state["extracted_info"] = {"preferred_date": tomorrow, "preferred_time": "10:00"}
        sample_state["metadata"]["start_time_iso"] = f"{tomorrow}T10:00:00"
        sample_state["metadata"]["end_time_iso"] = f"{tomorrow}T11:00:00"
        with patch("app.agents.workflows.appointment_booking.AppointmentService") as MockAS:
            mock_as = MagicMock()
            mock_as.create_appointment = AsyncMock(side_effect=RuntimeError("calendar error"))
            MockAS.return_value = mock_as
            result = await book_appointment_node(sample_state, mock_db)
        assert result["metadata"]["booking_success"] is False
        assert "booking_error" in result["metadata"]

    @pytest.mark.asyncio
    async def test_book_appointment_validation_error_handled(self, sample_state, mock_db):
        tomorrow = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)).strftime("%Y-%m-%d")
        sample_state["extracted_info"] = {"preferred_date": tomorrow, "preferred_time": "10:00"}
        sample_state["metadata"]["start_time_iso"] = f"{tomorrow}T10:00:00"
        sample_state["metadata"]["end_time_iso"] = f"{tomorrow}T11:00:00"
        with patch("app.agents.workflows.appointment_booking.AppointmentService") as MockAS:
            mock_as = MagicMock()
            mock_as.create_appointment = AsyncMock(side_effect=ValueError("before business opens"))
            MockAS.return_value = mock_as
            result = await book_appointment_node(sample_state, mock_db)
        assert result["metadata"]["booking_success"] is False


# ===========================================================================
# 9. Appointment booking - end-to-end
# ===========================================================================


class TestAppointmentBookingWorkflowEndToEnd:
    @pytest.mark.asyncio
    async def test_workflow_notifies_when_calendar_not_connected(self, sample_state, mock_openai_client):
        db = _mock_db_execute(_make_business_mock(connected=False))
        mock_openai_client.create_chat_completion_with_system_prompt.return_value = ("Sorry, calendar not set up.", {"total_tokens": 30})
        with patch("app.agents.workflows.appointment_booking.MessageService") as MockMS:
            mock_ms = MagicMock()
            mock_ms.create_message = AsyncMock()
            MockMS.return_value = mock_ms
            result = await execute_appointment_booking_workflow(sample_state, db, mock_openai_client)
        assert result["metadata"].get("response_sent") is True
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1

    @pytest.mark.asyncio
    async def test_workflow_asks_for_datetime_when_missing(self, sample_state, mock_openai_client):
        db = _mock_db_execute(_make_business_mock(connected=True))
        mock_openai_client.create_chat_completion_with_system_prompt.side_effect = [
            ("{}", {"total_tokens": 10}),
            ("When would you like to schedule?", {"total_tokens": 20}),
        ]
        with patch("app.agents.workflows.appointment_booking.MessageService") as MockMS:
            mock_ms = MagicMock()
            mock_ms.create_message = AsyncMock()
            MockMS.return_value = mock_ms
            result = await execute_appointment_booking_workflow(sample_state, db, mock_openai_client)
        assert result["metadata"].get("response_sent") is True
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1

    @pytest.mark.asyncio
    async def test_workflow_books_appointment_when_info_complete(self, sample_state, mock_openai_client):
        db = _mock_db_execute(_make_business_mock(connected=True))
        tomorrow = (datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)).strftime("%Y-%m-%d")
        sample_state["extracted_info"] = {"preferred_date": tomorrow, "preferred_time": "10:00", "service_type": "Haircut"}
        mock_appointment = MagicMock()
        mock_appointment.id = uuid.uuid4()
        mock_openai_client.create_chat_completion_with_system_prompt.side_effect = [
            (json.dumps({"preferred_date": tomorrow, "preferred_time": "10:00"}), {"total_tokens": 20}),
            ("Your appointment is confirmed!", {"total_tokens": 30}),
        ]
        with (
            patch("app.agents.workflows.appointment_booking.AppointmentService") as MockAS,
            patch("app.agents.workflows.appointment_booking.MessageService") as MockMS,
        ):
            mock_as = MagicMock()
            mock_as.check_calendar_availability = AsyncMock(return_value=True)
            mock_as.create_appointment = AsyncMock(return_value=mock_appointment)
            MockAS.return_value = mock_as
            mock_ms = MagicMock()
            mock_ms.create_message = AsyncMock()
            MockMS.return_value = mock_ms
            result = await execute_appointment_booking_workflow(sample_state, db, mock_openai_client)
        assert result["metadata"].get("booking_success") is True
        ai_msgs = [m for m in result["messages"] if isinstance(m, AIMessage)]
        assert len(ai_msgs) >= 1
