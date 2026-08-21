"""Unit tests for handover detection logic.

Tests all four escalation triggers defined in Requirements 14.1 and 14.2:
1. Explicit customer request (keyword detection)
2. Consecutive low-confidence AI failures
3. Out-of-scope query (empty knowledge context)
4. Complex intent detection

**Validates: Requirements 14.1, 14.2**
"""

import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agents.handover_detector import (
    DEFAULT_COMPLEX_INTENTS,
    DEFAULT_HANDOVER_KEYWORDS,
    DEFAULT_LOW_CONFIDENCE_THRESHOLD,
    HandoverDetector,
    should_escalate_to_human,
)
from app.agents.state import create_initial_state, update_conversation_state


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_state(
    messages=None,
    current_intent=None,
    knowledge_context=None,
    consecutive_low_confidence: int = 0,
    requires_handover: bool = False,
) -> dict:
    """Create a minimal ConversationState for testing."""
    state = create_initial_state(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        customer_phone="+10000000000",
    )
    if messages is not None:
        state["messages"] = messages
    state["current_intent"] = current_intent
    state["knowledge_context"] = knowledge_context if knowledge_context is not None else []
    state["consecutive_low_confidence"] = consecutive_low_confidence
    state["requires_handover"] = requires_handover
    return state


# ---------------------------------------------------------------------------
# HandoverDetector — defaults
# ---------------------------------------------------------------------------


class TestDefaultConfiguration:
    """Verify module-level default constant values."""

    def test_default_keywords_include_core_terms(self):
        assert "human" in DEFAULT_HANDOVER_KEYWORDS
        assert "person" in DEFAULT_HANDOVER_KEYWORDS
        assert "agent" in DEFAULT_HANDOVER_KEYWORDS
        assert "representative" in DEFAULT_HANDOVER_KEYWORDS

    def test_default_low_confidence_threshold_is_three(self):
        assert DEFAULT_LOW_CONFIDENCE_THRESHOLD == 3

    def test_default_complex_intents_include_expected(self):
        assert "complaint" in DEFAULT_COMPLEX_INTENTS
        assert "refund" in DEFAULT_COMPLEX_INTENTS
        assert "complex_issue" in DEFAULT_COMPLEX_INTENTS
        assert "human_request" in DEFAULT_COMPLEX_INTENTS


# ---------------------------------------------------------------------------
# Trigger 1 — Explicit customer request
# ---------------------------------------------------------------------------


class TestExplicitCustomerRequest:
    """Requirement 14.1 — explicit customer requests trigger handover."""

    def test_keyword_human_triggers_handover(self):
        state = _make_state(
            messages=[HumanMessage(content="I want to talk to a human")],
            knowledge_context=["some context"],
        )
        detector = HandoverDetector()
        assert detector.should_escalate(state) is True

    def test_keyword_agent_triggers_handover(self):
        state = _make_state(
            messages=[HumanMessage(content="Can I speak with an agent?")],
            knowledge_context=["some context"],
        )
        assert HandoverDetector().should_escalate(state) is True

    def test_keyword_person_triggers_handover(self):
        state = _make_state(
            messages=[HumanMessage(content="Please connect me to a person")],
            knowledge_context=["some context"],
        )
        assert HandoverDetector().should_escalate(state) is True

    def test_keyword_representative_triggers_handover(self):
        state = _make_state(
            messages=[HumanMessage(content="I'd like to speak to a representative")],
            knowledge_context=["some context"],
        )
        assert HandoverDetector().should_escalate(state) is True

    def test_keyword_case_insensitive(self):
        for content in ["HUMAN", "Human", "hUmAn"]:
            state = _make_state(
                messages=[HumanMessage(content=content)],
                knowledge_context=["ctx"],
            )
            assert HandoverDetector().should_escalate(state) is True, (
                f"Expected handover for content='{content}'"
            )

    def test_keyword_as_substring(self):
        """Keyword detected even when embedded in a longer sentence."""
        state = _make_state(
            messages=[HumanMessage(content="Is there a human available right now?")],
            knowledge_context=["ctx"],
        )
        assert HandoverDetector().should_escalate(state) is True

    def test_no_keyword_does_not_trigger(self):
        state = _make_state(
            messages=[HumanMessage(content="What are your opening hours?")],
            knowledge_context=["We are open 9am-5pm Monday to Friday."],
        )
        # Ensure only keyword trigger is active — reset other conditions
        detector = HandoverDetector(check_empty_knowledge=False)
        result = detector.explicit_request_detected(state)
        assert result is False

    def test_empty_message_list_does_not_trigger(self):
        state = _make_state(messages=[])
        assert HandoverDetector().explicit_request_detected(state) is False

    def test_ai_message_as_last_not_triggered(self):
        """Keyword in an AI message should NOT trigger handover."""
        state = _make_state(
            messages=[
                HumanMessage(content="Hello"),
                AIMessage(content="I am a human-like AI."),
            ],
            knowledge_context=["ctx"],
        )
        assert HandoverDetector().explicit_request_detected(state) is False

    def test_custom_keywords_respected(self):
        custom_detector = HandoverDetector(
            handover_keywords=frozenset({"supervisor", "manager"}),
        )
        state_with_supervisor = _make_state(
            messages=[HumanMessage(content="I need to speak with a supervisor")],
            knowledge_context=["ctx"],
        )
        state_with_human = _make_state(
            messages=[HumanMessage(content="I need a human")],
            knowledge_context=["ctx"],
        )

        # Custom keyword should fire
        assert custom_detector.explicit_request_detected(state_with_supervisor) is True
        # Default keyword should NOT fire (custom set doesn't include "human")
        assert custom_detector.explicit_request_detected(state_with_human) is False


# ---------------------------------------------------------------------------
# Trigger 2 — Consecutive low-confidence threshold
# ---------------------------------------------------------------------------


class TestConsecutiveLowConfidence:
    """Requirement 14.1 — repeated AI failures trigger handover."""

    def test_threshold_exactly_met_triggers(self):
        state = _make_state(
            consecutive_low_confidence=3,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Something ordinary")],
        )
        detector = HandoverDetector(check_empty_knowledge=False)
        assert detector.low_confidence_threshold_exceeded(state) is True
        assert detector.should_escalate(state) is True

    def test_threshold_exceeded_triggers(self):
        state = _make_state(
            consecutive_low_confidence=10,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Something ordinary")],
        )
        assert HandoverDetector(check_empty_knowledge=False).should_escalate(state) is True

    def test_below_threshold_does_not_trigger(self):
        state = _make_state(
            consecutive_low_confidence=2,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Something ordinary")],
        )
        detector = HandoverDetector(check_empty_knowledge=False)
        assert detector.low_confidence_threshold_exceeded(state) is False

    def test_zero_count_does_not_trigger(self):
        state = _make_state(
            consecutive_low_confidence=0,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Hello")],
        )
        detector = HandoverDetector(check_empty_knowledge=False)
        assert detector.low_confidence_threshold_exceeded(state) is False

    def test_custom_threshold_respected(self):
        detector_strict = HandoverDetector(
            low_confidence_threshold=1, check_empty_knowledge=False
        )
        detector_lenient = HandoverDetector(
            low_confidence_threshold=5, check_empty_knowledge=False
        )
        state = _make_state(
            consecutive_low_confidence=2,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Hello")],
        )
        assert detector_strict.low_confidence_threshold_exceeded(state) is True
        assert detector_lenient.low_confidence_threshold_exceeded(state) is False


# ---------------------------------------------------------------------------
# Trigger 3 — Out-of-scope query (empty knowledge context)
# ---------------------------------------------------------------------------


class TestOutOfScopeQuery:
    """Requirement 14.1 — queries outside knowledge base trigger handover."""

    def test_empty_knowledge_context_triggers(self):
        state = _make_state(
            knowledge_context=[],
            messages=[HumanMessage(content="Something")],
        )
        assert HandoverDetector().out_of_scope_query(state) is True

    def test_absent_knowledge_context_triggers(self):
        state = _make_state(messages=[HumanMessage(content="Something")])
        # Force removal of the key to simulate missing field
        state.pop("knowledge_context", None)
        assert HandoverDetector().out_of_scope_query(state) is True

    def test_populated_knowledge_context_does_not_trigger(self):
        state = _make_state(
            knowledge_context=["We are open Monday to Friday."],
            messages=[HumanMessage(content="What are your hours?")],
        )
        assert HandoverDetector().out_of_scope_query(state) is False

    def test_empty_knowledge_escalates_via_should_escalate(self):
        state = _make_state(
            knowledge_context=[],
            messages=[HumanMessage(content="Some random question")],
        )
        assert HandoverDetector().should_escalate(state) is True

    def test_check_empty_knowledge_disabled_ignores_empty_context(self):
        state = _make_state(
            knowledge_context=[],
            messages=[HumanMessage(content="Some random question")],
            consecutive_low_confidence=0,
        )
        detector = HandoverDetector(check_empty_knowledge=False)
        # With no other triggers active, should NOT escalate
        assert detector.should_escalate(state) is False

    def test_check_empty_knowledge_flag_default_true(self):
        detector = HandoverDetector()
        assert detector.check_empty_knowledge is True


# ---------------------------------------------------------------------------
# Trigger 4 — Complex intent detection
# ---------------------------------------------------------------------------


class TestComplexIntentDetection:
    """Requirement 14.1 — complex intents trigger handover."""

    @pytest.mark.parametrize(
        "intent",
        ["complaint", "refund", "complex_issue", "human_request"],
    )
    def test_default_complex_intents_trigger(self, intent):
        state = _make_state(
            current_intent=intent,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Something")],
        )
        detector = HandoverDetector(check_empty_knowledge=False)
        assert detector.complex_intent_detected(state) is True
        assert detector.should_escalate(state) is True

    def test_non_complex_intent_does_not_trigger(self):
        for intent in ["question", "booking", "greeting", "other"]:
            state = _make_state(
                current_intent=intent,
                knowledge_context=["ctx"],
                messages=[HumanMessage(content="Something")],
            )
            detector = HandoverDetector(check_empty_knowledge=False)
            assert detector.complex_intent_detected(state) is False, (
                f"Expected no handover for intent='{intent}'"
            )

    def test_none_intent_does_not_trigger(self):
        state = _make_state(
            current_intent=None,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Hello")],
        )
        detector = HandoverDetector(check_empty_knowledge=False)
        assert detector.complex_intent_detected(state) is False

    def test_custom_complex_intents_respected(self):
        custom_detector = HandoverDetector(
            complex_intents=frozenset({"urgent", "vip_request"}),
            check_empty_knowledge=False,
        )
        state_urgent = _make_state(
            current_intent="urgent",
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Something urgent")],
        )
        state_complaint = _make_state(
            current_intent="complaint",
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="A complaint")],
        )

        assert custom_detector.complex_intent_detected(state_urgent) is True
        # "complaint" is not in the custom set
        assert custom_detector.complex_intent_detected(state_complaint) is False


# ---------------------------------------------------------------------------
# requires_handover flag (pre-existing escalation state)
# ---------------------------------------------------------------------------


class TestRequiresHandoverFlag:
    """State with requires_handover=True should always escalate immediately."""

    def test_flag_true_short_circuits(self):
        state = _make_state(
            requires_handover=True,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Something fine")],
            consecutive_low_confidence=0,
        )
        assert HandoverDetector().should_escalate(state) is True

    def test_flag_false_alone_does_not_trigger(self):
        state = _make_state(
            requires_handover=False,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="What are your hours?")],
            consecutive_low_confidence=0,
        )
        detector = HandoverDetector(check_empty_knowledge=False)
        assert detector.should_escalate(state) is False


# ---------------------------------------------------------------------------
# Convenience function — should_escalate_to_human
# ---------------------------------------------------------------------------


class TestShouldEscalateToHuman:
    """Module-level function should mirror HandoverDetector behaviour."""

    def test_explicit_keyword_triggers(self):
        state = _make_state(
            messages=[HumanMessage(content="I need to speak to a human")],
            knowledge_context=["ctx"],
        )
        assert should_escalate_to_human(state) is True

    def test_low_confidence_triggers(self):
        state = _make_state(
            consecutive_low_confidence=3,
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Hello")],
        )
        assert should_escalate_to_human(state) is True

    def test_empty_knowledge_triggers(self):
        state = _make_state(
            knowledge_context=[],
            messages=[HumanMessage(content="Hello")],
        )
        assert should_escalate_to_human(state) is True

    def test_complex_intent_triggers(self):
        state = _make_state(
            current_intent="complaint",
            knowledge_context=["ctx"],
            messages=[HumanMessage(content="Hello")],
        )
        assert should_escalate_to_human(state) is True

    def test_normal_state_does_not_trigger(self):
        """A healthy conversation with good context should not escalate."""
        state = _make_state(
            current_intent="question",
            knowledge_context=["We are open Monday to Friday, 9am–5pm."],
            consecutive_low_confidence=0,
            requires_handover=False,
            messages=[HumanMessage(content="What are your opening hours?")],
        )
        # should_escalate_to_human uses the default detector which has
        # check_empty_knowledge=True, but knowledge_context is non-empty here.
        assert should_escalate_to_human(state) is False


# ---------------------------------------------------------------------------
# Priority / interaction between triggers
# ---------------------------------------------------------------------------


class TestTriggerPriority:
    """Verify that handover fires when *any* trigger is active."""

    def test_multiple_triggers_still_escalates(self):
        """Even if only one condition is true, escalation is triggered."""
        state = _make_state(
            requires_handover=True,
            consecutive_low_confidence=5,
            current_intent="complaint",
            knowledge_context=[],
            messages=[HumanMessage(content="I need a human agent")],
        )
        assert HandoverDetector().should_escalate(state) is True

    def test_no_triggers_active_returns_false(self):
        """When all conditions are clear, no escalation should occur."""
        state = _make_state(
            requires_handover=False,
            consecutive_low_confidence=1,
            current_intent="question",
            knowledge_context=["Some relevant context here."],
            messages=[HumanMessage(content="Tell me about your services.")],
        )
        detector = HandoverDetector(check_empty_knowledge=False)
        assert detector.should_escalate(state) is False

    def test_requires_handover_checked_before_keywords(self):
        """requires_handover=True must short-circuit even with no keywords."""
        state = _make_state(
            requires_handover=True,
            messages=[HumanMessage(content="Just a normal question")],
            knowledge_context=["ctx"],
            consecutive_low_confidence=0,
        )
        assert HandoverDetector().should_escalate(state) is True
