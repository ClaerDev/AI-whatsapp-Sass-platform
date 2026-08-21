# AI Agent Orchestration Module

This module contains the LangGraph-based AI orchestration system for the AI Receptionist Platform.

## Overview

The AI agent orchestration system uses LangGraph to define stateful workflows that handle complex multi-turn conversations. Each conversation maintains state across message exchanges, allowing the AI to:

- Remember conversation history
- Track extracted customer information
- Maintain context from knowledge base retrieval
- Route between different workflow types
- Detect when human assistance is needed

## Module Structure

```
app/agents/
├── __init__.py              # Module exports
├── state.py                 # Conversation state management
├── orchestrator.py          # Main orchestrator (to be implemented)
└── workflows/               # Workflow definitions
    ├── __init__.py
    ├── question_answering.py
    ├── lead_qualification.py
    ├── appointment_booking.py
    └── human_handover.py
```

## Conversation State

The `ConversationState` TypedDict is the core data structure passed through all workflows:

```python
from app.agents import ConversationState

state = {
    "tenant_id": str,                    # Multi-tenancy isolation
    "conversation_id": str,              # Database conversation reference
    "customer_phone": str,               # Customer identifier
    "messages": list[BaseMessage],       # LangChain message history
    "current_intent": Optional[str],     # Classified intent
    "extracted_info": dict,              # Customer information
    "knowledge_context": list[str],      # RAG retrieved context
    "requires_handover": bool,           # Human escalation flag
    "workflow_type": str,                # Workflow routing
    "last_updated_at": str,              # ISO 8601 timestamp
    "consecutive_low_confidence": int,   # Low confidence counter
    "metadata": dict,                    # Additional workflow data
}
```

## Quick Start

### Creating a New State

```python
from app.agents import create_initial_state
import uuid

state = create_initial_state(
    tenant_id=uuid.uuid4(),
    conversation_id=uuid.uuid4(),
    customer_phone="+1234567890",
    initial_message="Hello, I need help",
)
```

### Loading State from Database

```python
from app.agents import load_state_from_conversation

state = await load_state_from_conversation(
    db=db_session,
    tenant_id=business_id,
    conversation_id=conversation_id,
    max_history_messages=50,  # Limit history for context window
)
```

### Updating State

```python
from app.agents import update_conversation_state
from langchain_core.messages import AIMessage

# Add a new message
updated_state = update_conversation_state(
    state=state,
    new_message=AIMessage(content="How can I help you?"),
)

# Update intent and extracted info
updated_state = update_conversation_state(
    state=state,
    intent="appointment_booking",
    extracted_info={"customer_name": "John", "email": "john@example.com"},
)

# Add knowledge context
updated_state = update_conversation_state(
    state=state,
    knowledge_context=[
        "Business hours: Monday-Friday 9AM-5PM",
        "We offer three service packages",
    ],
)
```

### Checking for Handover

```python
from app.agents import should_trigger_handover

if should_trigger_handover(state):
    # Escalate to human agent
    await escalate_conversation(state)
```

### Working with Messages

```python
from app.agents import get_recent_messages, get_customer_messages

# Get last 5 messages for LLM context
recent = get_recent_messages(state, count=5)

# Get only customer messages for information extraction
customer_msgs = get_customer_messages(state)
```

## State Management Best Practices

### 1. Immutable Updates

Always use `update_conversation_state()` to create new state copies:

```python
# ✓ Correct - creates new state
new_state = update_conversation_state(state, intent="greeting")

# ✗ Wrong - mutates existing state
state["intent"] = "greeting"  # Don't do this
```

### 2. Multi-Tenancy

Always include `tenant_id` in database operations:

```python
# ✓ Correct - tenant filtering
state = await load_state_from_conversation(
    db=db_session,
    tenant_id=tenant_id,  # Required
    conversation_id=conversation_id,
)

# ✗ Wrong - no tenant filtering
conversation = await db.get(Conversation, conversation_id)  # Security risk
```

### 3. Context Window Management

Limit message history to avoid token limits:

```python
# Load with reasonable history limit
state = await load_state_from_conversation(
    db=db_session,
    tenant_id=tenant_id,
    conversation_id=conversation_id,
    max_history_messages=50,  # Adjust based on model limits
)

# Use recent messages for LLM calls
recent = get_recent_messages(state, count=10)
```

### 4. Low Confidence Tracking

Track AI confidence to trigger handovers:

```python
# Increment on low confidence response
if confidence < threshold:
    state = update_conversation_state(
        state,
        increment_low_confidence=True,
    )
else:
    # Reset on successful response
    state = update_conversation_state(
        state,
        reset_low_confidence=True,
    )

# Check for handover threshold
if should_trigger_handover(state):
    await initiate_handover(state)
```

### 5. Metadata Usage

Store workflow-specific data in metadata:

```python
# Store appointment booking progress
state = update_conversation_state(
    state,
    metadata_updates={
        "booking_step": "collect_datetime",
        "proposed_times": ["2024-03-15T10:00:00", "2024-03-15T14:00:00"],
        "service_type": "consultation",
    },
)
```

## Handover Detection

Handovers are triggered automatically when:

1. **Explicit flag set**: `requires_handover=True`
2. **Low confidence threshold**: 3 consecutive low-confidence responses
3. **Complex intents**: complaint, refund, complex_issue, human_request

```python
from app.agents import should_trigger_handover

# Manual trigger
state = update_conversation_state(state, requires_handover=True)

# Automatic detection
if should_trigger_handover(state):
    # Update conversation status
    await conversation_service.update_conversation_status(
        conversation_id=uuid.UUID(state["conversation_id"]),
        tenant_id=uuid.UUID(state["tenant_id"]),
        new_status="waiting_for_human",
    )
```

## Testing

Comprehensive tests are available in `tests/test_conversation_state.py`:

```bash
# Run state management tests
poetry run pytest tests/test_conversation_state.py -v

# Run with coverage
poetry run pytest tests/test_conversation_state.py --cov=app.agents.state
```

## Integration with LangGraph

The ConversationState is designed to work seamlessly with LangGraph:

```python
from langgraph.graph import StateGraph
from app.agents import ConversationState

# Define workflow
workflow = StateGraph(ConversationState)

# Add nodes
workflow.add_node("classify_intent", classify_intent_node)
workflow.add_node("retrieve_knowledge", retrieve_knowledge_node)
workflow.add_node("generate_response", generate_response_node)

# Add edges
workflow.set_entry_point("classify_intent")
workflow.add_edge("classify_intent", "retrieve_knowledge")
workflow.add_edge("retrieve_knowledge", "generate_response")

# Compile
app = workflow.compile()

# Run with state
result = await app.ainvoke(state)
```

## API Reference

### State Creation

- **`create_initial_state(tenant_id, conversation_id, customer_phone, initial_message=None)`**  
  Create new state for fresh conversations

- **`load_state_from_conversation(db, tenant_id, conversation_id, include_system_message=True, max_history_messages=50)`**  
  Load state from database with message history

### State Updates

- **`update_conversation_state(state, **kwargs)`**  
  Update state immutably with new information
  
  Supported kwargs:
  - `new_message`: BaseMessage to append
  - `intent`: Update current_intent
  - `extracted_info`: Dict to merge into extracted_info
  - `knowledge_context`: List of knowledge chunks
  - `requires_handover`: Boolean flag
  - `workflow_type`: Workflow routing
  - `increment_low_confidence`: Increment counter
  - `reset_low_confidence`: Reset counter to 0
  - `metadata_updates`: Dict to merge into metadata

### State Persistence

- **`save_state_to_conversation(db, state)`**  
  Persist state updates to database (status updates)

### Helper Functions

- **`get_recent_messages(state, count=5)`**  
  Get N most recent messages

- **`get_customer_messages(state)`**  
  Extract only customer (HumanMessage) messages

- **`should_trigger_handover(state)`**  
  Check if handover should be triggered

- **`format_state_summary(state)`**  
  Generate human-readable state summary

## Next Steps

1. **Implement Workflows**: Create workflow definitions in `workflows/`
2. **Build Orchestrator**: Create main orchestrator entry point
3. **Integrate Services**: Connect to knowledge base, calendar, etc.
4. **Add Monitoring**: Implement logging and metrics for workflows

## Related Documentation

- [LangGraph Documentation](https://python.langchain.com/docs/langgraph)
- [Design Document](../../../../.kiro/specs/platform-architecture/design.md)
- [Requirements Document](../../../../.kiro/specs/platform-architecture/requirements.md)
