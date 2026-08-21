"""Question answering workflow with LangGraph

This workflow handles customer questions by:
1. Classifying the intent of the question
2. Retrieving relevant knowledge from the business's knowledge base
3. Generating a contextual answer using OpenAI
4. Handling fallback scenarios when knowledge is not found
5. Sending the response to the customer

The workflow implements tenant-aware knowledge retrieval and maintains
conversation state across multiple turns.  Handover detection runs after
intent classification and after knowledge retrieval so that explicit customer
requests and out-of-scope queries both trigger an immediate escalation.
"""

import logging
import uuid
from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import StateGraph, END
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.handover_detector import HandoverDetector
from app.agents.state import ConversationState, update_conversation_state
from app.core.config import settings
from app.services.conversation_service import ConversationService
from app.services.knowledge_base.retriever import RetrieverService
from app.services.openai_client import OpenAIClient, get_openai_client
from app.services.message_service import MessageService

logger = logging.getLogger(__name__)


# Intent classification prompts
INTENT_CLASSIFICATION_SYSTEM_PROMPT = """You are an intent classifier for an AI receptionist system.
Classify the customer's message into one of these categories:

- "question": Customer is asking about services, pricing, hours, or general information
- "booking": Customer wants to schedule, reschedule, or cancel an appointment
- "lead_qualification": Customer is expressing interest but needs to provide more information
- "human_request": Customer explicitly asks to speak to a human
- "complaint": Customer is expressing dissatisfaction or a problem
- "other": Message doesn't fit other categories

Respond with ONLY the category name, nothing else."""

ANSWER_GENERATION_SYSTEM_PROMPT = """You are a helpful AI receptionist for {business_name}.
Use the provided knowledge base context to answer the customer's question accurately and professionally.

Guidelines:
- Be concise but complete
- Use the knowledge base information to provide accurate answers
- If the knowledge base doesn't contain enough information, acknowledge this
- Maintain a friendly, professional tone
- If you're uncertain, say so rather than making up information

Knowledge Base Context:
{knowledge_context}

Conversation History:
{conversation_history}

Current Question: {current_question}

Provide a helpful response:"""

FALLBACK_RESPONSE_SYSTEM_PROMPT = """You are an AI receptionist for {business_name}.
The knowledge base doesn't contain information to answer the customer's question.

Provide a professional fallback response that:
- Acknowledges you don't have the specific information
- Offers to connect them with a human team member
- Maintains a helpful, apologetic tone

Customer's question: {current_question}

Provide your response:"""


async def classify_intent_node(
    state: ConversationState,
    openai_client: OpenAIClient,
) -> ConversationState:
    """
    Classify the intent of the customer's last message.
    
    Uses OpenAI to determine what type of request or question the customer
    is making. This helps route to the appropriate workflow or response strategy.
    
    Args:
        state: Current conversation state
        openai_client: OpenAI client for API calls
    
    Returns:
        Updated state with current_intent set
    """
    logger.info(f"Classifying intent for conversation {state['conversation_id']}")
    
    # Get the last customer message
    last_message = state["messages"][-1] if state["messages"] else None
    
    if not last_message or not isinstance(last_message, HumanMessage):
        logger.warning("No customer message to classify")
        return update_conversation_state(state, intent="other")
    
    try:
        # Call OpenAI to classify intent
        tenant_id = uuid.UUID(state["tenant_id"])
        
        response_content, metadata = await openai_client.create_chat_completion_with_system_prompt(
            system_prompt=INTENT_CLASSIFICATION_SYSTEM_PROMPT,
            user_message=last_message.content,
            tenant_id=tenant_id,
            temperature=0.3,  # Lower temperature for more consistent classification
            max_tokens=50,
        )
        
        # Extract intent from response
        intent = response_content.strip().lower()
        
        # Validate intent
        valid_intents = {"question", "booking", "lead_qualification", "human_request", "complaint", "other"}
        if intent not in valid_intents:
            logger.warning(f"Invalid intent '{intent}', defaulting to 'question'")
            intent = "question"
        
        logger.info(f"Classified intent as '{intent}' for conversation {state['conversation_id']}")
        
        return update_conversation_state(state, intent=intent)
    
    except Exception as e:
        logger.error(f"Error classifying intent: {e}")
        # Default to question on error
        return update_conversation_state(state, intent="question")


async def retrieve_knowledge_node(
    state: ConversationState,
    db: AsyncSession,
    retriever: RetrieverService,
) -> ConversationState:
    """
    Retrieve relevant knowledge from the business's knowledge base.
    
    Performs RAG-based similarity search to find relevant information
    that can help answer the customer's question. Results are tenant-filtered
    to ensure complete data isolation.
    
    Args:
        state: Current conversation state
        db: Database session
        retriever: RAG retriever service
    
    Returns:
        Updated state with knowledge_context populated
    """
    logger.info(f"Retrieving knowledge for conversation {state['conversation_id']}")
    
    # Get the last customer message
    last_message = state["messages"][-1] if state["messages"] else None
    
    if not last_message or not isinstance(last_message, HumanMessage):
        logger.warning("No customer message for knowledge retrieval")
        return update_conversation_state(state, knowledge_context=[])
    
    try:
        tenant_id = uuid.UUID(state["tenant_id"])
        
        # Retrieve relevant knowledge chunks
        results = await retriever.retrieve(
            db=db,
            tenant_id=tenant_id,
            query=last_message.content,
            top_k=settings.VECTOR_TOP_K,
            similarity_threshold=settings.VECTOR_SIMILARITY_THRESHOLD,
        )
        
        # Extract chunk text for context
        knowledge_context = [result.chunk_text for result in results]
        
        logger.info(
            f"Retrieved {len(knowledge_context)} knowledge chunks "
            f"for conversation {state['conversation_id']}"
        )
        
        # Reset low confidence counter if we found knowledge
        return update_conversation_state(
            state,
            knowledge_context=knowledge_context,
            reset_low_confidence=len(knowledge_context) > 0,
        )
    
    except Exception as e:
        logger.error(f"Error retrieving knowledge: {e}")
        # Return empty context on error
        return update_conversation_state(state, knowledge_context=[])


async def generate_answer_node(
    state: ConversationState,
    openai_client: OpenAIClient,
    db: AsyncSession,
) -> ConversationState:
    """
    Generate an answer using OpenAI based on retrieved knowledge.
    
    Creates a contextual response that incorporates the retrieved knowledge
    chunks and conversation history. The response is saved to the database.
    
    Args:
        state: Current conversation state
        openai_client: OpenAI client for API calls
        db: Database session for saving message
    
    Returns:
        Updated state with AI response message added
    """
    logger.info(f"Generating answer for conversation {state['conversation_id']}")
    
    try:
        tenant_id = uuid.UUID(state["tenant_id"])
        conversation_id = uuid.UUID(state["conversation_id"])
        
        # Get last customer message
        last_message = state["messages"][-1] if state["messages"] else None
        if not last_message:
            raise ValueError("No message to answer")
        
        # Format knowledge context
        knowledge_text = "\n\n".join(
            f"[{i+1}] {chunk}"
            for i, chunk in enumerate(state["knowledge_context"])
        ) if state["knowledge_context"] else "No specific information found in knowledge base."
        
        # Format conversation history (last 5 messages for context)
        history_messages = state["messages"][-6:-1] if len(state["messages"]) > 1 else []
        conversation_history = "\n".join(
            f"{'Customer' if isinstance(msg, HumanMessage) else 'AI'}: {msg.content}"
            for msg in history_messages
        )
        
        # Create system prompt with context
        system_prompt = ANSWER_GENERATION_SYSTEM_PROMPT.format(
            business_name=state["metadata"].get("business_name", "our business"),
            knowledge_context=knowledge_text,
            conversation_history=conversation_history or "No previous messages",
            current_question=last_message.content,
        )
        
        # Generate response
        response_content, metadata = await openai_client.create_chat_completion(
            messages=[
                SystemMessage(content=system_prompt),
                HumanMessage(content=last_message.content),
            ],
            tenant_id=tenant_id,
            temperature=settings.AI_TEMPERATURE,
            max_tokens=settings.AI_MAX_TOKENS,
        )
        
        logger.info(
            f"Generated answer for conversation {state['conversation_id']}: "
            f"{len(response_content)} characters, {metadata['total_tokens']} tokens"
        )
        
        # Save AI response to database
        message_service = MessageService(db)
        await message_service.create_message(
            conversation_id=conversation_id,
            sender_type="ai",
            content=response_content,
            message_type="text",
        )
        
        # Create AI message
        ai_message = AIMessage(content=response_content)
        
        # Update state with response
        return update_conversation_state(
            state,
            new_message=ai_message,
            reset_low_confidence=True,
        )
    
    except Exception as e:
        logger.error(f"Error generating answer: {e}")
        # Create error fallback message
        error_message = AIMessage(
            content="I apologize, but I'm having trouble generating a response right now. "
                   "Let me connect you with someone who can help."
        )
        return update_conversation_state(
            state,
            new_message=error_message,
            requires_handover=True,
        )


async def fallback_response_node(
    state: ConversationState,
    openai_client: OpenAIClient,
    db: AsyncSession,
) -> ConversationState:
    """
    Generate a fallback response when knowledge is not found.
    
    Provides a professional response acknowledging the lack of specific
    information and offering to escalate to a human.
    
    Args:
        state: Current conversation state
        openai_client: OpenAI client for API calls
        db: Database session for saving message
    
    Returns:
        Updated state with fallback response message added
    """
    logger.info(f"Generating fallback response for conversation {state['conversation_id']}")
    
    try:
        tenant_id = uuid.UUID(state["tenant_id"])
        conversation_id = uuid.UUID(state["conversation_id"])
        
        # Get last customer message
        last_message = state["messages"][-1] if state["messages"] else None
        if not last_message:
            raise ValueError("No message to respond to")
        
        # Create fallback prompt
        system_prompt = FALLBACK_RESPONSE_SYSTEM_PROMPT.format(
            business_name=state["metadata"].get("business_name", "our business"),
            current_question=last_message.content,
        )
        
        # Generate fallback response
        response_content, metadata = await openai_client.create_chat_completion(
            messages=[
                SystemMessage(content=system_prompt),
                HumanMessage(content=last_message.content),
            ],
            tenant_id=tenant_id,
            temperature=settings.AI_TEMPERATURE,
            max_tokens=settings.AI_MAX_TOKENS,
        )
        
        logger.info(f"Generated fallback response for conversation {state['conversation_id']}")
        
        # Save fallback response to database
        message_service = MessageService(db)
        await message_service.create_message(
            conversation_id=conversation_id,
            sender_type="ai",
            content=response_content,
            message_type="text",
        )
        
        # Create AI message
        ai_message = AIMessage(content=response_content)
        
        # Increment low confidence counter since we had no knowledge
        return update_conversation_state(
            state,
            new_message=ai_message,
            increment_low_confidence=True,
        )
    
    except Exception as e:
        logger.error(f"Error generating fallback response: {e}")
        # Create simple fallback
        fallback_message = AIMessage(
            content="I don't have specific information about that. "
                   "Would you like me to connect you with our team?"
        )
        return update_conversation_state(
            state,
            new_message=fallback_message,
            increment_low_confidence=True,
        )


async def send_response_node(
    state: ConversationState,
    db: AsyncSession,
) -> ConversationState:
    """
    Final node that marks the response as ready to send.
    
    In production, this node would integrate with the WhatsApp service
    to actually send the message to the customer. For now, it marks
    the workflow as complete.
    
    Args:
        state: Current conversation state
        db: Database session
    
    Returns:
        Final conversation state
    """
    logger.info(f"Response ready to send for conversation {state['conversation_id']}")
    
    # Update metadata to indicate response is ready
    return update_conversation_state(
        state,
        metadata_updates={"response_sent": True},
    )


def should_handover_after_classify(state: ConversationState) -> Literal["handover", "retrieve"]:
    """
    Conditional edge after classify_intent.

    Triggers handover immediately when:
    - The customer explicitly requested a human (intent == "human_request")
    - The ``requires_handover`` flag is already set in state
    - The consecutive low-confidence counter has reached the threshold

    Intentionally does NOT check ``knowledge_context`` here because retrieval
    has not yet run at this point in the workflow.

    Otherwise proceeds to knowledge retrieval.
    """
    if state.get("requires_handover", False):
        logger.info(
            "should_handover_after_classify: requires_handover flag set "
            "(conversation=%s)",
            state.get("conversation_id"),
        )
        return "handover"

    if state.get("current_intent") == "human_request":
        logger.info(
            "should_handover_after_classify: human_request intent detected "
            "(conversation=%s)",
            state.get("conversation_id"),
        )
        return "handover"

    # Check explicit keyword and low-confidence threshold, but NOT empty knowledge
    _detector = HandoverDetector(check_empty_knowledge=False)
    if _detector.should_escalate(state):
        logger.info(
            "should_handover_after_classify: handover condition met after classify "
            "(conversation=%s, intent=%s)",
            state.get("conversation_id"),
            state.get("current_intent"),
        )
        return "handover"

    return "retrieve"


def should_handover_after_retrieve(state: ConversationState) -> Literal["handover", "generate", "fallback"]:
    """
    Three-way conditional edge after retrieve_knowledge.

    - "handover" when handover should be triggered (e.g. empty knowledge + low confidence)
    - "generate" when knowledge was found
    - "fallback" when no knowledge was found but handover is not yet warranted
    """
    # Only escalate on empty knowledge when the confidence counter is high enough;
    # a single empty-knowledge turn is handled by the fallback node which also
    # increments the counter.  The HandoverDetector's out-of-scope check uses the
    # current state, so once the counter reaches the threshold it fires.
    #
    # We deliberately avoid calling should_escalate_to_human here with the default
    # detector (which treats ANY empty knowledge context as handover) because the
    # fallback node is meant to handle the first miss gracefully.  Instead we check
    # only the explicit flag and the confidence counter.
    if state.get("requires_handover", False):
        logger.info(
            "should_handover_after_retrieve: handover flag set "
            "(conversation=%s)",
            state.get("conversation_id"),
        )
        return "handover"

    if state.get("consecutive_low_confidence", 0) >= 3:
        logger.info(
            "should_handover_after_retrieve: consecutive_low_confidence=%d >= 3 "
            "(conversation=%s)",
            state.get("consecutive_low_confidence", 0),
            state.get("conversation_id"),
        )
        return "handover"

    if state.get("knowledge_context"):
        return "generate"
    return "fallback"


async def handover_node(
    state: ConversationState,
    db: AsyncSession,
    trigger_reason: str = "other",
) -> ConversationState:
    """
    Workflow node that marks the conversation for human handover.

    Updates conversation status to ``waiting_for_human`` in the database,
    saves a handover message, records a HandoverMetric row, and sets
    ``requires_handover=True`` in state so the orchestrator can send the
    WhatsApp notification.

    Requirements: 14.2, 14.3, 14.4, 14.7
    """
    logger.info(
        "handover_node: triggering handover for conversation=%s",
        state.get("conversation_id"),
    )

    # Update DB status
    try:
        conversation_service = ConversationService(db)
        tenant_id = uuid.UUID(state["tenant_id"])
        conversation_id = uuid.UUID(state["conversation_id"])

        await conversation_service.update_conversation_status(
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            new_status="waiting_for_human",
        )
        logger.info(
            "handover_node: conversation %s status → waiting_for_human",
            conversation_id,
        )
    except Exception as e:
        logger.error(
            "handover_node: failed to update conversation status for %s: %s",
            state.get("conversation_id"),
            e,
            exc_info=True,
        )

    # Record handover metric
    try:
        from app.services.handover_metrics_service import HandoverMetricsService

        tenant_id_uuid = uuid.UUID(state["tenant_id"])
        conversation_id_uuid = uuid.UUID(state["conversation_id"])

        # Determine trigger reason from state
        detected_reason = "other"
        if state.get("current_intent") == "human_request":
            detected_reason = "explicit_request"
        elif state.get("consecutive_low_confidence", 0) >= 3:
            detected_reason = "low_confidence"
        elif not state.get("knowledge_context"):
            detected_reason = "out_of_scope"
        elif state.get("current_intent") in {
            "complaint", "refund", "complex_issue", "human_request", "legal",
            "billing_dispute"
        }:
            detected_reason = "complex_intent"
        else:
            detected_reason = trigger_reason

        metrics_service = HandoverMetricsService(db)
        await metrics_service.record_handover_event(
            tenant_id=tenant_id_uuid,
            conversation_id=conversation_id_uuid,
            trigger_reason=detected_reason,
        )
        logger.info(
            "handover_node: HandoverMetric recorded for conversation %s "
            "(reason=%s)",
            conversation_id_uuid,
            detected_reason,
        )
    except Exception as e:
        logger.error(
            "handover_node: failed to record HandoverMetric for %s: %s",
            state.get("conversation_id"),
            e,
            exc_info=True,
        )

    # Build and persist handover message
    handover_text = (
        "I'm connecting you with one of our team members who will be with you shortly. "
        "Thank you for your patience!"
    )

    try:
        message_service = MessageService(db)
        await message_service.create_message(
            conversation_id=uuid.UUID(state["conversation_id"]),
            tenant_id=uuid.UUID(state["tenant_id"]),
            sender_type="ai",
            content=handover_text,
            message_type="text",
        )
    except Exception as e:
        logger.error(
            "handover_node: failed to persist handover message for %s: %s",
            state.get("conversation_id"),
            e,
            exc_info=True,
        )

    ai_message = AIMessage(content=handover_text)

    return update_conversation_state(
        state,
        new_message=ai_message,
        requires_handover=True,
        metadata_updates={
            "conversation_status": "waiting_for_human",
            "handover_triggered": True,
        },
    )


def should_generate_answer(state: ConversationState) -> Literal["generate", "fallback"]:
    """
    Conditional edge function to determine if we should generate an answer or use fallback.
    
    Checks if relevant knowledge was found. If yes, generate a contextual answer.
    If no, use the fallback response path.
    
    Args:
        state: Current conversation state
    
    Returns:
        "generate" if knowledge was found, "fallback" otherwise
    """
    has_knowledge = len(state.get("knowledge_context", [])) > 0
    
    if has_knowledge:
        logger.debug(f"Knowledge found, proceeding to generate answer")
        return "generate"
    else:
        logger.debug(f"No knowledge found, proceeding to fallback")
        return "fallback"


def create_qa_workflow(
    db: AsyncSession,
    openai_client: OpenAIClient | None = None,
    retriever: RetrieverService | None = None,
) -> StateGraph:
    """
    Create and compile the question answering workflow graph.
    
    The workflow follows this flow:
    1. classify_intent: Determine what the customer is asking
    2. retrieve_knowledge: Find relevant information from knowledge base
    3. Conditional: Check if knowledge was found
       - If yes: generate_answer with context
       - If no: fallback_response
    4. send_response: Finalize and send response
    
    Args:
        db: Database session for all database operations
        openai_client: OpenAI client instance (creates new if not provided)
        retriever: RAG retriever instance (creates new if not provided)
    
    Returns:
        Compiled StateGraph ready for execution
    """
    # Initialize services if not provided
    if openai_client is None:
        openai_client = get_openai_client()

    if retriever is None:
        retriever = RetrieverService()

    # Create workflow graph
    workflow = StateGraph(ConversationState)

    # Add workflow nodes with dependency injection
    async def _classify_intent(state):
        return await classify_intent_node(state, openai_client)

    async def _retrieve_knowledge(state):
        return await retrieve_knowledge_node(state, db, retriever)

    async def _generate_answer(state):
        return await generate_answer_node(state, openai_client, db)

    async def _fallback_response(state):
        return await fallback_response_node(state, openai_client, db)

    async def _send_response(state):
        return await send_response_node(state, db)

    async def _handover(state):
        return await handover_node(state, db)
    workflow.add_node("classify_intent", _classify_intent)
    workflow.add_node("retrieve_knowledge", _retrieve_knowledge)
    workflow.add_node("generate_answer", _generate_answer)
    workflow.add_node("fallback_response", _fallback_response)
    workflow.add_node("send_response", _send_response)
    workflow.add_node("handover", _handover)

    # Define workflow edges
    workflow.set_entry_point("classify_intent")

    # After classification: go to handover if human_request intent, otherwise retrieve
    workflow.add_conditional_edges(
        "classify_intent",
        should_handover_after_classify,
        {
            "handover": "handover",
            "retrieve": "retrieve_knowledge",
        },
    )

    # After knowledge retrieval: handover if escalation condition met,
    # generate if knowledge found, fallback otherwise
    workflow.add_conditional_edges(
        "retrieve_knowledge",
        should_handover_after_retrieve,
        {
            "handover": "handover",
            "generate": "generate_answer",
            "fallback": "fallback_response",
        },
    )

    workflow.add_edge("generate_answer", "send_response")
    workflow.add_edge("fallback_response", "send_response")
    workflow.add_edge("handover", "send_response")
    workflow.add_edge("send_response", END)

    logger.info("Question answering workflow created successfully")

    return workflow.compile()


async def execute_qa_workflow(
    state: ConversationState,
    db: AsyncSession,
    openai_client: OpenAIClient | None = None,
    retriever: RetrieverService | None = None,
) -> ConversationState:
    """
    Execute the question answering workflow on a conversation state.
    
    This is a convenience function that creates and executes the workflow
    in one call. For better performance in production, create the workflow
    once and reuse it for multiple executions.
    
    Args:
        state: Initial conversation state with customer message
        db: Database session
        openai_client: Optional OpenAI client instance
        retriever: Optional RAG retriever instance
    
    Returns:
        Final conversation state after workflow execution
    """
    logger.info(f"Executing QA workflow for conversation {state['conversation_id']}")
    
    # Create workflow
    workflow = create_qa_workflow(db, openai_client, retriever)
    
    # Execute workflow
    final_state = await workflow.ainvoke(state)
    
    logger.info(f"QA workflow completed for conversation {state['conversation_id']}")
    
    return final_state
