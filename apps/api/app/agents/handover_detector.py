"""Handover detection module for AI Receptionist Platform.

Provides logic for determining when a conversation should be escalated from
the AI agent to a human operator.

Four escalation triggers are implemented (Requirements 14.1, 14.2):

1. **Explicit customer request** — the customer's last message contains a
   keyword such as "human", "agent", "person", or "representative".

2. **Consecutive AI failures** — the ``consecutive_low_confidence`` counter
   in the conversation state reaches or exceeds a configurable threshold
   (default: 3).  Each time the knowledge base returns no results the
   orchestrator increments this counter; when the counter crosses the
   threshold the conversation is considered unserviceable by the AI.

3. **Out-of-scope query** — the ``knowledge_context`` list in the state is
   empty, meaning the RAG retrieval step could not find relevant information.
   This acts as an *immediate* per-turn signal independently of the failure
   counter.

4. **Complex intent** — the classified ``current_intent`` belongs to a
   configured set of intents that require human judgment (e.g., "complaint",
   "refund", "complex_issue", "human_request").

The module exposes two interfaces:

- ``HandoverDetector`` — a class with configurable keywords, thresholds, and
  complex-intent sets.  Useful when different tenants need different settings.

- ``should_escalate_to_human(state)`` — a module-level convenience function
  that uses a shared default detector instance.  This signature matches the
  reference implementation in the design document.

Requirements: 14.1, 14.2
"""

from __future__ import annotations

import logging
from typing import Optional

from langchain_core.messages import HumanMessage

from app.agents.state import ConversationState

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Default configuration constants
# ---------------------------------------------------------------------------

#: Keywords whose presence in the customer's message triggers an immediate
#: handover.  Comparison is case-insensitive and uses substring matching.
DEFAULT_HANDOVER_KEYWORDS: frozenset[str] = frozenset(
    {
        "human",
        "person",
        "agent",
        "representative",
        "speak to someone",
        "talk to someone",
        "real person",
        "customer service",
        "support team",
    }
)

#: Number of consecutive low-confidence AI turns that trigger handover.
DEFAULT_LOW_CONFIDENCE_THRESHOLD: int = 3

#: Intent labels that are considered too complex for the AI to handle alone.
DEFAULT_COMPLEX_INTENTS: frozenset[str] = frozenset(
    {
        "complaint",
        "refund",
        "complex_issue",
        "human_request",
        "legal",
        "billing_dispute",
    }
)


# ---------------------------------------------------------------------------
# HandoverDetector
# ---------------------------------------------------------------------------


class HandoverDetector:
    """
    Detects whether a conversation should be escalated to a human operator.

    All four trigger conditions are evaluated independently; the first that
    returns ``True`` short-circuits the remaining checks.

    Args:
        handover_keywords: Iterable of lower-case substrings to search for in
            the customer's latest message.  Defaults to
            ``DEFAULT_HANDOVER_KEYWORDS``.
        low_confidence_threshold: Number of consecutive turns where the AI
            had low confidence before triggering handover.  Defaults to
            ``DEFAULT_LOW_CONFIDENCE_THRESHOLD`` (3).
        complex_intents: Set of intent labels that should always escalate to
            a human.  Defaults to ``DEFAULT_COMPLEX_INTENTS``.
        check_empty_knowledge: When ``True`` (the default), an empty
            ``knowledge_context`` triggers handover immediately.  Set to
            ``False`` to rely solely on the low-confidence counter instead.
    """

    def __init__(
        self,
        handover_keywords: Optional[frozenset[str]] = None,
        low_confidence_threshold: int = DEFAULT_LOW_CONFIDENCE_THRESHOLD,
        complex_intents: Optional[frozenset[str]] = None,
        check_empty_knowledge: bool = True,
    ) -> None:
        self.handover_keywords: frozenset[str] = (
            handover_keywords
            if handover_keywords is not None
            else DEFAULT_HANDOVER_KEYWORDS
        )
        self.low_confidence_threshold: int = low_confidence_threshold
        self.complex_intents: frozenset[str] = (
            complex_intents if complex_intents is not None else DEFAULT_COMPLEX_INTENTS
        )
        self.check_empty_knowledge: bool = check_empty_knowledge

    # ------------------------------------------------------------------
    # Primary evaluation entry point
    # ------------------------------------------------------------------

    def should_escalate(self, state: ConversationState) -> bool:
        """
        Return ``True`` if the conversation should be handed over to a human.

        Checks, in priority order:

        1. ``requires_handover`` flag already set on the state.
        2. Explicit keyword match in the customer's last message.
        3. Consecutive low-confidence threshold exceeded.
        4. Empty knowledge context (out-of-scope query), if enabled.
        5. Complex intent detected.

        Args:
            state: The current ``ConversationState`` for the conversation.

        Returns:
            ``True`` if any escalation condition is met, ``False`` otherwise.
        """
        # ── 1. Handover already flagged ────────────────────────────────
        if state.get("requires_handover", False):
            logger.debug(
                "Handover: requires_handover flag is already set "
                "(conversation=%s)", state.get("conversation_id")
            )
            return True

        # ── 2. Explicit customer request ───────────────────────────────
        if self._explicit_request_detected(state):
            logger.info(
                "Handover: explicit customer request detected "
                "(conversation=%s)", state.get("conversation_id")
            )
            return True

        # ── 3. Consecutive low-confidence threshold ────────────────────
        if self._low_confidence_threshold_exceeded(state):
            logger.info(
                "Handover: consecutive_low_confidence=%d >= threshold=%d "
                "(conversation=%s)",
                state.get("consecutive_low_confidence", 0),
                self.low_confidence_threshold,
                state.get("conversation_id"),
            )
            return True

        # ── 4. Out-of-scope / empty knowledge context ──────────────────
        if self.check_empty_knowledge and self._out_of_scope_query(state):
            logger.info(
                "Handover: empty knowledge_context detected "
                "(conversation=%s)", state.get("conversation_id")
            )
            return True

        # ── 5. Complex intent ──────────────────────────────────────────
        if self._complex_intent_detected(state):
            logger.info(
                "Handover: complex intent '%s' detected "
                "(conversation=%s)",
                state.get("current_intent"),
                state.get("conversation_id"),
            )
            return True

        return False

    # ------------------------------------------------------------------
    # Individual trigger checks (public for selective use by callers)
    # ------------------------------------------------------------------

    def explicit_request_detected(self, state: ConversationState) -> bool:
        """
        Return ``True`` if the customer's last message explicitly requests a
        human.

        Only the most recent message is inspected.  If the message list is
        empty, or the last message is not from the customer, returns ``False``.

        Args:
            state: Current ``ConversationState``.

        Returns:
            ``True`` when a handover keyword is found.
        """
        return self._explicit_request_detected(state)

    def low_confidence_threshold_exceeded(self, state: ConversationState) -> bool:
        """
        Return ``True`` when ``consecutive_low_confidence`` reaches the
        configured threshold.

        Args:
            state: Current ``ConversationState``.

        Returns:
            ``True`` when the threshold is met or exceeded.
        """
        return self._low_confidence_threshold_exceeded(state)

    def out_of_scope_query(self, state: ConversationState) -> bool:
        """
        Return ``True`` when no knowledge context was retrieved for the current
        turn.

        Args:
            state: Current ``ConversationState``.

        Returns:
            ``True`` when ``knowledge_context`` is empty or absent.
        """
        return self._out_of_scope_query(state)

    def complex_intent_detected(self, state: ConversationState) -> bool:
        """
        Return ``True`` when the current intent belongs to the complex-intent
        set.

        Args:
            state: Current ``ConversationState``.

        Returns:
            ``True`` when the intent requires human handling.
        """
        return self._complex_intent_detected(state)

    # ------------------------------------------------------------------
    # Private implementation helpers
    # ------------------------------------------------------------------

    def _explicit_request_detected(self, state: ConversationState) -> bool:
        """Check the customer's latest message for handover keywords."""
        messages = state.get("messages", [])
        if not messages:
            return False

        last_message = messages[-1]
        if not isinstance(last_message, HumanMessage):
            return False

        content_lower = str(last_message.content).lower()
        matched = any(keyword in content_lower for keyword in self.handover_keywords)

        if matched:
            logger.debug(
                "_explicit_request_detected: keyword match in '%s'",
                content_lower[:100],
            )
        return matched

    def _low_confidence_threshold_exceeded(
        self, state: ConversationState
    ) -> bool:
        """Check whether consecutive_low_confidence has reached the threshold."""
        count = state.get("consecutive_low_confidence", 0)
        return count >= self.low_confidence_threshold

    def _out_of_scope_query(self, state: ConversationState) -> bool:
        """Check whether the knowledge context is empty."""
        return not state.get("knowledge_context")

    def _complex_intent_detected(self, state: ConversationState) -> bool:
        """Check whether the current intent belongs to the complex-intent set."""
        intent = state.get("current_intent")
        if intent is None:
            return False
        return intent in self.complex_intents


# ---------------------------------------------------------------------------
# Module-level default instance and convenience function
# ---------------------------------------------------------------------------

#: Shared default detector used by the module-level convenience function.
_default_detector: HandoverDetector = HandoverDetector()


def should_escalate_to_human(state: ConversationState) -> bool:
    """
    Convenience wrapper around the default ``HandoverDetector``.

    Matches the reference implementation in the design document.  Uses the
    module-level ``_default_detector`` instance with default keywords,
    thresholds, and complex-intent sets.

    Args:
        state: Current ``ConversationState``.

    Returns:
        ``True`` if the conversation should be escalated to a human.

    Example::

        from app.agents.handover_detector import should_escalate_to_human

        if should_escalate_to_human(state):
            await orchestrator.handle_handover(...)

    Requirements: 14.1, 14.2
    """
    return _default_detector.should_escalate(state)
