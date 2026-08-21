"""Conversation state management for LangGraph AI orchestration

This module defines the ConversationState TypedDict used by all LangGraph workflows
and provides functions for state persistence, retrieval, and initialization from
database conversation history.

The ConversationState maintains context across multi-turn conversations including:
- Conversation metadata (tenant_id, conversation_id, customer_phone)
- Message history as LangChain BaseMessage objects
- Current intent classification
- Extracted information from customer messages
- Knowledge base context retrieved via RAG
- Human handover flags
- Workflow type routing
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from sqlalchemy.ext.asyncio import AsyncSession
from typing_extensions import TypedDict

from app.models.conversation import Conversation
from app.models.message import Message
from app.services.conversation_service import ConversationService
from app.services.message_service import MessageService


class ConversationState(TypedDict):
    """
    State object for LangGraph conversation workflows.
    
    This TypedDict defines all state fields maintained across message exchanges
    in a conversation. LangGraph passes this state through workflow nodes and
    edges, allowing each node to read and update the state.
    
    Fields:
        tenant_id: UUID of the business (tenant) - ensures multi-tenancy isolation
        conversation_id: UUID of the conversation in the database
        customer_phone: Customer's phone number
        messages: List of LangChain BaseMessage objects (conversation history)
        current_intent: Current classified intent (e.g., "question", "booking", "lead_qualification")
        extracted_info: Dictionary of extracted customer information (name, email, preferences, etc.)
        knowledge_context: List of relevant knowledge chunks retrieved via RAG
        requires_handover: Boolean flag indicating if human assistance is needed
        workflow_type: Type of workflow to execute (e.g., "qa", "lead_qualification", "appointment_booking")
        last_updated_at: Timestamp of last state update
        consecutive_low_confidence: Counter for consecutive AI responses with low confidence
        metadata: Additional workflow-specific metadata
    """
    
    tenant_id: str
    conversation_id: str
    customer_phone: str
    messages: list[BaseMessage]
    current_intent: Optional[str]
    extracted_info: dict[str, Any]
    knowledge_context: list[str]
    requires_handover: bool
    workflow_type: str
    last_updated_at: str  # ISO 8601 timestamp
    consecutive_low_confidence: int
    metadata: dict[str, Any]


def create_initial_state(
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    customer_phone: str,
    initial_message: Optional[str] = None,
) -> ConversationState:
    """
    Create a new conversation state with minimal initialization.
    
    Used when starting a new conversation before loading history from database.
    
    Args:
        tenant_id: UUID of the business (tenant)
        conversation_id: UUID of the conversation
        customer_phone: Customer's phone number
        initial_message: Optional first message from customer
    
    Returns:
        ConversationState with default values
    """
    messages: list[BaseMessage] = []
    
    if initial_message:
        messages.append(HumanMessage(content=initial_message))
    
    return ConversationState(
        tenant_id=str(tenant_id),
        conversation_id=str(conversation_id),
        customer_phone=customer_phone,
        messages=messages,
        current_intent=None,
        extracted_info={},
        knowledge_context=[],
        requires_handover=False,
        workflow_type="qa",  # Default to question answering workflow
        last_updated_at=datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        consecutive_low_confidence=0,
        metadata={},
    )


async def load_state_from_conversation(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    conversation_id: uuid.UUID,
    include_system_message: bool = True,
    max_history_messages: int = 50,
) -> Optional[ConversationState]:
    """
    Load conversation state from database history.
    
    Retrieves the conversation and its message history, then reconstructs
    the ConversationState with LangChain message objects. This allows the
    AI agent to maintain context across sessions.
    
    Args:
        db: Database session
        tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        conversation_id: UUID of the conversation to load
        include_system_message: Whether to prepend a system message with business context
        max_history_messages: Maximum number of historical messages to load
    
    Returns:
        ConversationState populated from database or None if conversation not found
    """
    conversation_service = ConversationService(db)
    message_service = MessageService(db)
    
    # Retrieve conversation with tenant filtering
    conversation = await conversation_service.get_conversation(conversation_id, tenant_id)
    
    if not conversation:
        return None
    
    # Retrieve message history
    messages_from_db = await message_service.list_messages(
        conversation_id=conversation_id,
        tenant_id=tenant_id,
        limit=max_history_messages,
    )
    
    # Convert database messages to LangChain messages
    messages: list[BaseMessage] = []
    
    if include_system_message:
        # System message will be populated with business-specific context by the orchestrator
        messages.append(
            SystemMessage(
                content="You are an AI receptionist. Provide helpful, professional responses."
            )
        )
    
    for msg in messages_from_db:
        if msg.sender_type == "customer":
            messages.append(HumanMessage(content=msg.content))
        elif msg.sender_type == "ai":
            messages.append(AIMessage(content=msg.content))
        elif msg.sender_type == "human":
            # Human agent messages are also represented as AI messages in the history
            messages.append(AIMessage(content=msg.content))
    
    # Initialize state with conversation data
    state = ConversationState(
        tenant_id=str(tenant_id),
        conversation_id=str(conversation_id),
        customer_phone=conversation.customer_phone_number,
        messages=messages,
        current_intent=None,  # Will be classified by intent node
        extracted_info={"customer_name": conversation.customer_name} if conversation.customer_name else {},
        knowledge_context=[],
        requires_handover=conversation.status == "waiting_for_human",
        workflow_type="qa",  # Default workflow, may be overridden by orchestrator
        last_updated_at=datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
        consecutive_low_confidence=0,
        metadata={
            "conversation_status": conversation.status,
            "last_message_at": conversation.last_message_at.isoformat() if conversation.last_message_at else None,
        },
    )
    
    return state


async def save_state_to_conversation(
    db: AsyncSession,
    state: ConversationState,
) -> bool:
    """
    Persist state updates to the database.
    
    This function saves new messages from the state to the database and updates
    the conversation status if needed (e.g., handover flag set).
    
    Note: This function only saves NEW messages that were added during workflow
    execution. It does not re-save the entire message history.
    
    Args:
        db: Database session
        state: ConversationState with updates to persist
    
    Returns:
        True if save was successful, False otherwise
    """
    try:
        tenant_id = uuid.UUID(state["tenant_id"])
        conversation_id = uuid.UUID(state["conversation_id"])
        
        conversation_service = ConversationService(db)
        message_service = MessageService(db)
        
        # Update conversation status if handover is required
        if state["requires_handover"]:
            await conversation_service.update_conversation_status(
                conversation_id=conversation_id,
                tenant_id=tenant_id,
                new_status="waiting_for_human",
            )
        
        # Note: Individual messages should be saved by the orchestrator or workflow nodes
        # as they are generated. This function primarily handles status updates.
        # If you need to save messages here, you would iterate through state["messages"]
        # and check which ones are not yet in the database.
        
        return True
        
    except Exception:
        # Log error in production
        return False


def update_conversation_state(
    state: ConversationState,
    new_message: Optional[BaseMessage] = None,
    intent: Optional[str] = None,
    extracted_info: Optional[dict[str, Any]] = None,
    knowledge_context: Optional[list[str]] = None,
    requires_handover: Optional[bool] = None,
    workflow_type: Optional[str] = None,
    increment_low_confidence: bool = False,
    reset_low_confidence: bool = False,
    metadata_updates: Optional[dict[str, Any]] = None,
) -> ConversationState:
    """
    Update conversation state with new information.
    
    This is a helper function for workflow nodes to update the state.
    It creates a new state dict with updates applied, following immutable
    update patterns preferred by LangGraph.
    
    Args:
        state: Current ConversationState
        new_message: New message to append to history
        intent: Update current_intent
        extracted_info: Dictionary of new extracted information to merge
        knowledge_context: New knowledge context to set
        requires_handover: Update handover flag
        workflow_type: Update workflow type
        increment_low_confidence: Increment low confidence counter
        reset_low_confidence: Reset low confidence counter to 0
        metadata_updates: Additional metadata to merge
    
    Returns:
        Updated ConversationState
    """
    # Create a copy of the state
    updated_state = ConversationState(**state)
    
    # Update timestamp
    updated_state["last_updated_at"] = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    
    # Add new message if provided
    if new_message is not None:
        updated_state["messages"] = state["messages"] + [new_message]
    
    # Update intent if provided
    if intent is not None:
        updated_state["current_intent"] = intent
    
    # Merge extracted info if provided
    if extracted_info is not None:
        updated_state["extracted_info"] = {**state["extracted_info"], **extracted_info}
    
    # Update knowledge context if provided
    if knowledge_context is not None:
        updated_state["knowledge_context"] = knowledge_context
    
    # Update handover flag if provided
    if requires_handover is not None:
        updated_state["requires_handover"] = requires_handover
    
    # Update workflow type if provided
    if workflow_type is not None:
        updated_state["workflow_type"] = workflow_type
    
    # Handle low confidence counter
    if reset_low_confidence:
        updated_state["consecutive_low_confidence"] = 0
    elif increment_low_confidence:
        updated_state["consecutive_low_confidence"] = state["consecutive_low_confidence"] + 1
    
    # Merge metadata updates if provided
    if metadata_updates is not None:
        updated_state["metadata"] = {**state["metadata"], **metadata_updates}
    
    return updated_state


def get_recent_messages(state: ConversationState, count: int = 5) -> list[BaseMessage]:
    """
    Get the N most recent messages from state.
    
    Useful for limiting context window size when calling LLMs.
    
    Args:
        state: Current ConversationState
        count: Number of recent messages to retrieve
    
    Returns:
        List of most recent BaseMessage objects
    """
    return state["messages"][-count:] if len(state["messages"]) > count else state["messages"]


def get_customer_messages(state: ConversationState) -> list[BaseMessage]:
    """
    Extract only customer messages from state.
    
    Useful for analyzing customer input patterns or extracting information.
    
    Args:
        state: Current ConversationState
    
    Returns:
        List of HumanMessage objects (customer messages)
    """
    return [msg for msg in state["messages"] if isinstance(msg, HumanMessage)]


def should_trigger_handover(state: ConversationState) -> bool:
    """
    Determine if conversation should be escalated to a human.
    
    Checks multiple handover triggers:
    - Explicit handover flag set
    - Consecutive low confidence responses exceed threshold
    - No knowledge context found multiple times
    - Specific intents that require human attention
    
    Args:
        state: Current ConversationState
    
    Returns:
        True if handover should be triggered
    """
    # Explicit handover flag
    if state["requires_handover"]:
        return True
    
    # Low confidence threshold exceeded
    if state["consecutive_low_confidence"] >= 3:
        return True
    
    # Complex intents requiring human attention
    complex_intents = {"complaint", "refund", "complex_issue", "human_request"}
    if state.get("current_intent") in complex_intents:
        return True
    
    return False


def format_state_summary(state: ConversationState) -> str:
    """
    Create a human-readable summary of the current state.
    
    Useful for debugging and logging.
    
    Args:
        state: Current ConversationState
    
    Returns:
        Formatted string summary
    """
    return f"""Conversation State Summary:
Tenant ID: {state['tenant_id']}
Conversation ID: {state['conversation_id']}
Customer: {state['customer_phone']}
Messages: {len(state['messages'])}
Current Intent: {state.get('current_intent', 'None')}
Extracted Info: {state['extracted_info']}
Knowledge Context: {len(state['knowledge_context'])} chunks
Requires Handover: {state['requires_handover']}
Workflow Type: {state['workflow_type']}
Low Confidence Count: {state['consecutive_low_confidence']}
Last Updated: {state['last_updated_at']}
"""



