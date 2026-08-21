"""AI Agent orchestration module

This module contains the LangGraph-based AI orchestration system for the
AI Receptionist Platform. It includes:

- Conversation state management (state.py)
- Workflow definitions (workflows/)
- Agent orchestrator (orchestrator.py)
- Handover detection (handover_detector.py)

The AI orchestrator routes incoming messages to appropriate workflows based on
conversation context and maintains state across multi-turn interactions.
"""

from app.agents.handover_detector import (
    DEFAULT_COMPLEX_INTENTS,
    DEFAULT_HANDOVER_KEYWORDS,
    DEFAULT_LOW_CONFIDENCE_THRESHOLD,
    HandoverDetector,
    should_escalate_to_human,
)
from app.agents.orchestrator import AIOrchestrator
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

__all__ = [
    # Orchestrator
    "AIOrchestrator",
    # State
    "ConversationState",
    "create_initial_state",
    "load_state_from_conversation",
    "save_state_to_conversation",
    "update_conversation_state",
    "get_recent_messages",
    "get_customer_messages",
    "should_trigger_handover",
    "format_state_summary",
    # Handover detection
    "HandoverDetector",
    "should_escalate_to_human",
    "DEFAULT_HANDOVER_KEYWORDS",
    "DEFAULT_LOW_CONFIDENCE_THRESHOLD",
    "DEFAULT_COMPLEX_INTENTS",
]
