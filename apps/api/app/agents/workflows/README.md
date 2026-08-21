# LangGraph Workflows

This directory contains LangGraph-based workflows for AI agent orchestration in the AI Receptionist Platform.

## Overview

Workflows define stateful, multi-step conversational patterns that the AI agent uses to handle customer interactions. Each workflow is built with LangGraph, which provides:

- **State Management**: Maintain conversation context across message exchanges
- **Node-based Processing**: Individual steps for classification, retrieval, generation, etc.
- **Conditional Routing**: Dynamic flow based on context (e.g., knowledge found vs. not found)
- **Tenant Isolation**: All operations filtered by `tenant_id` for multi-tenancy

## Question Answering Workflow

Location: `question_answering.py`

### Purpose

Handles customer questions by retrieving relevant knowledge from the business's knowledge base and generating contextual answers using OpenAI.

### Workflow Flow

```
classify_intent
     ↓
retrieve_knowledge
     ↓
[Conditional Check: Knowledge Found?]
     ↓                  ↓
   Yes                No
     ↓                  ↓
generate_answer   fallback_response
     ↓                  ↓
     └──────→ send_response ←──────┘
```

### Nodes

#### 1. `classify_intent_node`
- **Purpose**: Classify the customer's message intent
- **Inputs**: Customer message from state
- **Outputs**: `current_intent` (question, booking, lead_qualification, human_request, complaint, other)
- **Dependencies**: OpenAI API

#### 2. `retrieve_knowledge_node`
- **Purpose**: Find relevant information from the knowledge base
- **Inputs**: Customer query
- **Outputs**: `knowledge_context` (list of relevant text chunks)
- **Dependencies**: RAG retriever service, PostgreSQL with pgvector
- **Multi-tenancy**: Filters by `tenant_id` before similarity search

#### 3. `generate_answer_node`
- **Purpose**: Generate a contextual answer using retrieved knowledge
- **Inputs**: Customer query, knowledge context, conversation history
- **Outputs**: AI-generated response message
- **Dependencies**: OpenAI API, message service (for saving to DB)
- **Side Effects**: Saves AI message to database, resets low confidence counter

#### 4. `fallback_response_node`
- **Purpose**: Provide a professional response when no knowledge is found
- **Inputs**: Customer query
- **Outputs**: Fallback response message
- **Dependencies**: OpenAI API, message service
- **Side Effects**: Saves message to database, increments low confidence counter

#### 5. `send_response_node`
- **Purpose**: Mark response as ready to send
- **Inputs**: Final state with response
- **Outputs**: State with `response_sent` metadata
- **Future**: Will integrate with WhatsApp service to send message

### Conditional Edges

#### `should_generate_answer`
- **Condition**: Checks if `knowledge_context` has results
- **Routes**:
  - `"generate"` → Proceed to `generate_answer_node` (knowledge found)
  - `"fallback"` → Proceed to `fallback_response_node` (no knowledge)

### State Structure

The workflow operates on `ConversationState` which includes:

```python
{
    "tenant_id": str,                    # Business UUID for multi-tenancy
    "conversation_id": str,              # Conversation UUID
    "customer_phone": str,               # Customer phone number
    "messages": list[BaseMessage],       # LangChain message history
    "current_intent": Optional[str],     # Classified intent
    "extracted_info": dict,              # Extracted customer data
    "knowledge_context": list[str],      # Retrieved knowledge chunks
    "requires_handover": bool,           # Human escalation flag
    "workflow_type": str,                # Workflow identifier
    "last_updated_at": str,              # ISO timestamp
    "consecutive_low_confidence": int,   # Handover trigger counter
    "metadata": dict,                    # Additional context
}
```

## Usage

### Basic Execution

```python
from app.agents.workflows import execute_qa_workflow
from app.agents.state import create_initial_state

# Create initial state
state = create_initial_state(
    tenant_id=business_id,
    conversation_id=conversation_id,
    customer_phone="+1234567890",
    initial_message="What are your business hours?",
)

# Execute workflow
final_state = await execute_qa_workflow(
    state=state,
    db=db_session,
)

# Access the response
ai_messages = [msg for msg in final_state["messages"] if isinstance(msg, AIMessage)]
response = ai_messages[-1].content
```

### Reusable Workflow Graph

For better performance, create the workflow once and reuse it:

```python
from app.agents.workflows import create_qa_workflow

# Create workflow graph (do this once at startup)
qa_workflow = create_qa_workflow(db=db_session)

# Reuse for multiple executions
final_state = await qa_workflow.ainvoke(state)
```

### Custom Services

You can inject custom OpenAI client or retriever instances:

```python
from app.services.openai_client import OpenAIClient
from app.services.knowledge_base.retriever import RetrieverService

# Custom services
openai_client = OpenAIClient(temperature=0.5, max_tokens=500)
retriever = RetrieverService(top_k=3, similarity_threshold=0.8)

# Execute with custom services
final_state = await execute_qa_workflow(
    state=state,
    db=db_session,
    openai_client=openai_client,
    retriever=retriever,
)
```

## Multi-Tenancy

The workflow enforces multi-tenancy at every step:

1. **Knowledge Retrieval**: `retriever.retrieve()` filters by `tenant_id`
2. **Message Storage**: Messages are saved with correct `conversation_id` (which is tenant-scoped)
3. **State Validation**: `tenant_id` is carried through the entire workflow

Example of tenant filtering in retrieval:

```python
# Inside retrieve_knowledge_node
tenant_id = uuid.UUID(state["tenant_id"])

results = await retriever.retrieve(
    db=db,
    tenant_id=tenant_id,  # ← Ensures only this tenant's knowledge is searched
    query=last_message.content,
)
```

## Error Handling

The workflow handles errors gracefully:

- **OpenAI API Failures**: Retry logic in `OpenAIClient`, fallback responses on exhaustion
- **Database Errors**: Empty results returned, error logged
- **Knowledge Retrieval Failures**: Falls back to empty context, triggers fallback response
- **Unexpected Errors**: Sets `requires_handover` flag for human assistance

## Testing

### Unit Tests

Location: `tests/test_qa_workflow.py`

Tests cover:
- Individual node functions with mocked dependencies
- Conditional edge logic
- State updates and transformations
- Error handling scenarios
- End-to-end workflow execution

Run tests:
```bash
pytest tests/test_qa_workflow.py -v
```

### Manual Verification

Location: `tests/test_qa_workflow_manual.py`

Verifies workflow components without requiring full test infrastructure:
```bash
python tests/test_qa_workflow_manual.py
```

## Future Workflows

Planned workflows to be added:

- **Lead Qualification Workflow** (`lead_qualification.py`)
  - Collect customer information progressively
  - Extract data from responses
  - Create lead records when complete

- **Appointment Booking Workflow** (`appointment_booking.py`)
  - Check calendar availability
  - Handle date/time preferences
  - Create calendar events
  - Send confirmations

- **Human Handover Workflow** (`human_handover.py`)
  - Detect escalation triggers
  - Update conversation status
  - Notify business owners
  - Handle conversation resumption

## Configuration

Workflow behavior is configured via settings in `app/core/config.py`:

```python
# AI Agent Settings
AI_TEMPERATURE = 0.7              # OpenAI temperature for generation
AI_MAX_TOKENS = 1000              # Max tokens in responses
AI_HANDOVER_CONFIDENCE_THRESHOLD = 0.6  # Confidence threshold for handover

# Vector Search Settings
VECTOR_TOP_K = 5                  # Number of knowledge chunks to retrieve
VECTOR_SIMILARITY_THRESHOLD = 0.7 # Minimum similarity score
```

## Architecture Principles

### Separation of Concerns

- **Nodes**: Pure functions that transform state
- **Services**: Reusable business logic (OpenAI, retrieval, database)
- **State**: Immutable data structure passed through workflow

### Async First

All operations are async to support:
- Concurrent workflow execution
- Non-blocking I/O for database and API calls
- Scalable request handling

### Dependency Injection

Nodes receive services as parameters, enabling:
- Easy testing with mocks
- Configuration flexibility
- Service reuse across workflows

## Debugging

Enable debug logging to trace workflow execution:

```python
import logging

logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger("app.agents.workflows")
```

Logs include:
- Node entry/exit with conversation ID
- Intent classification results
- Knowledge retrieval counts and scores
- Token usage per API call
- Error details with stack traces

## Performance Considerations

### Workflow Reuse

Create workflow graphs once and reuse them:
```python
# At application startup
qa_workflow = create_qa_workflow(db)

# In request handlers
final_state = await qa_workflow.ainvoke(state)
```

### Token Usage

Monitor token consumption via `OpenAIClient.get_token_usage(tenant_id)`:
```python
from app.services.openai_client import token_tracker

usage = token_tracker.get_usage(tenant_id)
# Returns: {"prompt_tokens": X, "completion_tokens": Y, "total_tokens": Z, "request_count": N}
```

### Database Connections

Workflows use the same `AsyncSession` passed in, ensuring:
- Connection pooling efficiency
- Transaction consistency
- Proper cleanup

## Integration Points

### WhatsApp Webhook Handler

The workflow will be triggered by incoming WhatsApp messages:

```python
# In webhook_handler.py (future integration)
from app.agents.workflows import execute_qa_workflow

async def handle_incoming_message(webhook_data):
    # Create/retrieve conversation
    # Load state from database
    state = await load_state_from_conversation(db, tenant_id, conversation_id)
    
    # Execute workflow
    final_state = await execute_qa_workflow(state, db)
    
    # Send response via WhatsApp
    await whatsapp_client.send_message(
        to=customer_phone,
        text=final_state["messages"][-1].content,
    )
```

### Dashboard API

Business owners can trigger workflows manually via API:

```python
# In conversations endpoint
@router.post("/conversations/{conversation_id}/respond")
async def respond_to_conversation(conversation_id: UUID, db: AsyncSession):
    # Load state
    state = await load_state_from_conversation(db, tenant_id, conversation_id)
    
    # Execute workflow
    final_state = await execute_qa_workflow(state, db)
    
    return {"status": "success", "response": final_state["messages"][-1].content}
```

## Requirements Validation

Task 15.3 requirements:

✅ **Create workflow nodes**: classify_intent, retrieve_knowledge, generate_answer, fallback_response, send_response
✅ **Define workflow edges and conditional transitions**: Implemented with LangGraph StateGraph
✅ **Integrate knowledge base retrieval**: RAG retriever integrated with tenant filtering
✅ **Compile and test workflow execution**: Workflow compiled and tested
✅ **Requirements 4.1, 4.2, 4.6**: LangGraph orchestration, workflow support, RAG integration

## References

- Design Document: `.kiro/specs/platform-architecture/design.md`
- Requirements: `.kiro/specs/platform-architecture/requirements.md` (Requirements 4.1, 4.2, 4.6)
- LangGraph Documentation: https://python.langchain.com/docs/langgraph
- State Management: `app/agents/state.py`
- OpenAI Client: `app/services/openai_client.py`
- RAG Retriever: `app/services/knowledge_base/retriever.py`
