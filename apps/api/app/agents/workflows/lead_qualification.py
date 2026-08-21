"""Lead qualification workflow with LangGraph

This workflow progressively collects customer information (name, email, service interest)
through natural conversational exchanges, then creates a qualified lead record once all
required fields have been gathered.

Handover detection is integrated at two points:
1. After the initial route_message node — explicit customer requests are caught early.
2. After ask_next_question — if the customer repeatedly has low confidence / out-of-scope
   questions while we are trying to qualify them, we escalate.

Workflow design:
  START → route_message
    "handover"              → handover_node → END
    "new_or_needs_question" → check_info_completeness
      complete   → save_lead → send_response → END
      incomplete → ask_next_question
        → (handover check) → handover_node → END
                           → send_response → END
    "has_customer_response" → extract_info → check_info_completeness
      (same branching as above)

The router distinguishes between two entry conditions:
  - A fresh qualification session (or a re-prompt) where the AI needs to ask
    the next question.
  - A customer reply that may contain extractable information, which must be
    parsed before deciding what (if anything) is still missing.

Requirements: 4.2, 13.1, 13.4, 14.1, 14.2, 14.3, 14.4
"""

import json
import logging
import uuid
from typing import Any, Literal, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.handover_detector import should_escalate_to_human
from app.agents.state import ConversationState, update_conversation_state
from app.core.config import settings
from app.services.conversation_service import ConversationService
from app.services.lead_service import LeadService
from app.services.message_service import MessageService
from app.services.openai_client import OpenAIClient, get_openai_client

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REQUIRED_FIELDS = ["name", "email", "service_interest"]

# Fallback questions used when OpenAI is unavailable
_FALLBACK_QUESTIONS: dict[str, str] = {
    "name": "Could you please share your name so I can better assist you?",
    "email": "Could you also provide your email address?",
    "service_interest": "What service or product are you interested in?",
}

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

EXTRACT_INFO_SYSTEM_PROMPT = """You are an information extractor. From the customer's message, extract any of these fields if present:
- name: The customer's full name
- email: The customer's email address
- service_interest: What service or product the customer is interested in

Return a JSON object with only the fields that were found. Example:
{{"name": "John Smith", "email": "john@example.com"}}
If nothing useful was found, return: {{}}

Customer message: {message}"""

ASK_QUESTION_SYSTEM_PROMPT = """You are a friendly AI receptionist having a conversation with a customer.
You need to ask the customer for their {field_label} in a natural, conversational way.
Keep the question short and friendly.
Previous conversation context: {context}
Generate only the question, nothing else."""

LEAD_CREATED_CONFIRMATION_PROMPT = """You are a friendly AI receptionist.
The customer has provided all the information needed. Write a short, warm confirmation message
acknowledging that you have their details and that someone will be in touch.
Customer name: {name}
Service interest: {service_interest}
Keep the message concise and professional."""


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _get_last_human_message(state: ConversationState) -> Optional[HumanMessage]:
    """Return the most recent HumanMessage from state, or None."""
    for msg in reversed(state["messages"]):
        if isinstance(msg, HumanMessage):
            return msg
    return None


def _missing_fields(state: ConversationState) -> list[str]:
    """Return the list of REQUIRED_FIELDS not yet present in extracted_info."""
    info = state.get("extracted_info", {})
    return [f for f in REQUIRED_FIELDS if not info.get(f)]


# ---------------------------------------------------------------------------
# Router node
# ---------------------------------------------------------------------------

def route_message_node(state: ConversationState) -> ConversationState:
    """
    Decide whether we need to extract information from a new customer reply
    or simply proceed to ask/check.

    Sets metadata["route"] to:
      - "has_customer_response" when the last message is a HumanMessage AND
        some qualification info has already been gathered (i.e., the workflow
        is mid-flight and the customer is replying with answers).
      - "new_or_needs_question" in all other cases.
    """
    last_msg = state["messages"][-1] if state["messages"] else None
    has_reply = isinstance(last_msg, HumanMessage)
    has_partial_info = bool(state.get("extracted_info"))

    if has_reply and has_partial_info:
        route = "has_customer_response"
    else:
        route = "new_or_needs_question"

    logger.debug(
        f"route_message_node → '{route}' "
        f"(has_reply={has_reply}, has_partial_info={has_partial_info}) "
        f"for conversation {state['conversation_id']}"
    )

    return update_conversation_state(
        state,
        metadata_updates={"route": route},
    )


def route_message_edge(state: ConversationState) -> Literal["has_customer_response", "new_or_needs_question"]:
    """Conditional edge that reads the route set by route_message_node."""
    return state.get("metadata", {}).get("route", "new_or_needs_question")


# ---------------------------------------------------------------------------
# Handover support
# ---------------------------------------------------------------------------

def should_handover_after_route(
    state: ConversationState,
) -> Literal["handover", "has_customer_response", "new_or_needs_question"]:
    """
    Three-way conditional edge after route_message_node.

    Checks for explicit handover triggers (human request keyword, low confidence
    threshold) before proceeding with the normal qualification flow.  The
    out-of-scope / empty-knowledge check is intentionally excluded here because
    the lead qualification workflow does not use the knowledge base.

    Requirements: 14.1, 14.2
    """
    # Only check explicit request and low-confidence triggers, not empty knowledge
    if state.get("requires_handover", False):
        return "handover"
    if state.get("consecutive_low_confidence", 0) >= 3:
        return "handover"

    from app.agents.handover_detector import HandoverDetector
    detector = HandoverDetector(check_empty_knowledge=False)
    if detector.should_escalate(state):
        return "handover"

    route = state.get("metadata", {}).get("route", "new_or_needs_question")
    return route  # type: ignore[return-value]


def should_handover_after_question(
    state: ConversationState,
) -> Literal["handover", "send_response"]:
    """
    Binary conditional edge after ask_next_question_node.

    If asking the next qualification question itself reveals that the customer
    needs a human (e.g. they sent a human-request keyword that was already
    processed as a reply), escalate.  Otherwise send the question.

    Requirements: 14.1
    """
    from app.agents.handover_detector import HandoverDetector
    detector = HandoverDetector(check_empty_knowledge=False)
    if detector.should_escalate(state):
        logger.info(
            "should_handover_after_question: handover triggered for conversation=%s",
            state.get("conversation_id"),
        )
        return "handover"
    return "send_response"


async def handover_node(
    state: ConversationState,
    db: AsyncSession,
) -> ConversationState:
    """
    Workflow node that transitions the conversation to human handover.

    Updates conversation status to ``waiting_for_human``, persists a
    handover message, and sets ``requires_handover=True`` in state.

    Requirements: 14.2, 14.3, 14.4
    """
    logger.info(
        "handover_node (lead_qualification): triggering handover for conversation=%s",
        state.get("conversation_id"),
    )

    # Update conversation status in DB
    try:
        conversation_service = ConversationService(db)
        await conversation_service.update_conversation_status(
            conversation_id=uuid.UUID(state["conversation_id"]),
            tenant_id=uuid.UUID(state["tenant_id"]),
            new_status="waiting_for_human",
        )
        logger.info(
            "handover_node (lead_qualification): conversation %s → waiting_for_human",
            state["conversation_id"],
        )
    except Exception as e:
        logger.error(
            "handover_node (lead_qualification): failed to update status for %s: %s",
            state.get("conversation_id"),
            e,
            exc_info=True,
        )

    # Persist handover message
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
            "handover_node (lead_qualification): failed to persist handover message for %s: %s",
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


# ---------------------------------------------------------------------------
# Node: check_info_completeness
# ---------------------------------------------------------------------------

def check_info_completeness_node(state: ConversationState) -> ConversationState:
    """
    Inspect extracted_info and record which REQUIRED_FIELDS are still missing.

    Updates metadata["missing_fields"] so downstream conditional edges can
    branch on completeness without re-computing it.
    """
    missing = _missing_fields(state)

    logger.info(
        f"check_info_completeness_node: missing={missing} "
        f"for conversation {state['conversation_id']}"
    )

    return update_conversation_state(
        state,
        metadata_updates={"missing_fields": missing},
    )


def has_complete_info(state: ConversationState) -> Literal["complete", "incomplete"]:
    """Conditional edge: 'complete' when no fields are missing."""
    missing = state.get("metadata", {}).get("missing_fields", REQUIRED_FIELDS)
    return "complete" if not missing else "incomplete"


# ---------------------------------------------------------------------------
# Node: extract_info
# ---------------------------------------------------------------------------

async def extract_info_node(
    state: ConversationState,
    openai_client: OpenAIClient,
) -> ConversationState:
    """
    Use OpenAI to extract name, email, and/or service_interest from the
    customer's latest message and merge the results into extracted_info.

    On any failure the state is returned unchanged so the workflow can still
    continue (the completeness check will simply re-ask for missing fields).
    """
    logger.info(f"extract_info_node for conversation {state['conversation_id']}")

    last_msg = _get_last_human_message(state)
    if not last_msg:
        logger.warning("extract_info_node: no HumanMessage found, skipping extraction")
        return state

    try:
        tenant_id = uuid.UUID(state["tenant_id"])

        system_prompt = EXTRACT_INFO_SYSTEM_PROMPT.format(
            message=last_msg.content,
        )

        response_content, _ = await openai_client.create_chat_completion_with_system_prompt(
            system_prompt=system_prompt,
            user_message=last_msg.content,
            tenant_id=tenant_id,
            temperature=0.1,  # Low temperature for deterministic extraction
            max_tokens=200,
        )

        # Parse JSON response
        raw = response_content.strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = "\n".join(
                line for line in raw.splitlines()
                if not line.strip().startswith("```")
            ).strip()

        extracted: dict[str, Any] = {}
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                # Keep only the fields we care about and strip whitespace
                for field in REQUIRED_FIELDS:
                    if field in parsed and parsed[field]:
                        extracted[field] = str(parsed[field]).strip()
        except json.JSONDecodeError:
            logger.warning(
                f"extract_info_node: could not parse JSON from OpenAI response: {raw!r}"
            )

        logger.info(
            f"extract_info_node extracted {list(extracted.keys())} "
            f"for conversation {state['conversation_id']}"
        )

        if extracted:
            return update_conversation_state(state, extracted_info=extracted)

        return state

    except Exception as e:
        logger.error(
            f"extract_info_node error for conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )
        # Return state unchanged so the workflow can continue
        return state


# ---------------------------------------------------------------------------
# Node: ask_next_question
# ---------------------------------------------------------------------------

async def ask_next_question_node(
    state: ConversationState,
    openai_client: OpenAIClient,
    db: AsyncSession,
) -> ConversationState:
    """
    Generate and persist a conversational question for the first missing field.

    Uses OpenAI to produce a context-aware question; falls back to the
    hardcoded _FALLBACK_QUESTIONS dict if the API call fails.
    """
    logger.info(f"ask_next_question_node for conversation {state['conversation_id']}")

    missing = state.get("metadata", {}).get("missing_fields", _missing_fields(state))
    if not missing:
        # Nothing to ask — shouldn't normally reach here
        logger.warning("ask_next_question_node called with no missing fields")
        return state

    next_field = missing[0]

    field_labels = {
        "name": "full name",
        "email": "email address",
        "service_interest": "the service or product they're interested in",
    }
    field_label = field_labels.get(next_field, next_field)

    # Build brief context from the last 3 messages
    recent = state["messages"][-3:] if len(state["messages"]) >= 3 else state["messages"]
    context_lines = []
    for m in recent:
        if isinstance(m, HumanMessage):
            context_lines.append(f"Customer: {m.content}")
        elif isinstance(m, AIMessage):
            context_lines.append(f"AI: {m.content}")
    context = "\n".join(context_lines) or "No prior conversation."

    question_text: str

    try:
        tenant_id = uuid.UUID(state["tenant_id"])

        system_prompt = ASK_QUESTION_SYSTEM_PROMPT.format(
            field_label=field_label,
            context=context,
        )

        response_content, _ = await openai_client.create_chat_completion_with_system_prompt(
            system_prompt=system_prompt,
            user_message=f"Ask the customer for their {field_label}.",
            tenant_id=tenant_id,
            temperature=settings.AI_TEMPERATURE,
            max_tokens=100,
        )
        question_text = response_content.strip()

    except Exception as e:
        logger.error(
            f"ask_next_question_node OpenAI error for conversation "
            f"{state['conversation_id']}: {e}",
            exc_info=True,
        )
        question_text = _FALLBACK_QUESTIONS.get(next_field, f"Could you please share your {field_label}?")

    # Persist AI message to database
    try:
        tenant_id_obj = uuid.UUID(state["tenant_id"])
        conversation_id_obj = uuid.UUID(state["conversation_id"])

        message_service = MessageService(db)
        await message_service.create_message(
            conversation_id=conversation_id_obj,
            tenant_id=tenant_id_obj,
            sender_type="ai",
            content=question_text,
            message_type="text",
        )
    except Exception as e:
        logger.error(
            f"ask_next_question_node failed to save message to DB "
            f"for conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )

    ai_message = AIMessage(content=question_text)

    return update_conversation_state(
        state,
        new_message=ai_message,
        metadata_updates={"last_asked_field": next_field},
    )


# ---------------------------------------------------------------------------
# Node: save_lead
# ---------------------------------------------------------------------------

async def save_lead_node(
    state: ConversationState,
    db: AsyncSession,
) -> ConversationState:
    """
    Create (or update) a Lead record in the database from extracted_info.

    On success appends a warm confirmation AI message to the state.
    On failure logs the error but still returns a graceful response so the
    customer experience is not broken.
    """
    logger.info(f"save_lead_node for conversation {state['conversation_id']}")

    info = state.get("extracted_info", {})
    tenant_id = uuid.UUID(state["tenant_id"])
    conversation_id = uuid.UUID(state["conversation_id"])

    # Build confirmation message text
    customer_name = info.get("name", "there")
    service_interest = info.get("service_interest", "the service you mentioned")

    confirmation_text = (
        f"Thank you, {customer_name}! I've noted your interest in {service_interest}. "
        "Our team will be in touch with you shortly."
    )

    lead_id: Optional[str] = None

    try:
        lead_service = LeadService(db)
        lead = await lead_service.create_lead(
            tenant_id=tenant_id,
            customer_phone=state["customer_phone"],
            customer_name=info.get("name"),
            customer_email=info.get("email"),
            service_interest=info.get("service_interest"),
            qualification_status="qualified",
            conversation_id=conversation_id,
        )
        lead_id = str(lead.id)
        logger.info(
            f"save_lead_node: created/updated lead {lead_id} "
            f"for conversation {state['conversation_id']}"
        )

    except Exception as e:
        logger.error(
            f"save_lead_node: failed to create lead "
            f"for conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )
        confirmation_text = (
            f"Thank you for sharing your details, {customer_name}! "
            "Our team will be in touch with you soon."
        )

    # Persist confirmation message to database
    try:
        message_service = MessageService(db)
        await message_service.create_message(
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            sender_type="ai",
            content=confirmation_text,
            message_type="text",
        )
    except Exception as e:
        logger.error(
            f"save_lead_node: failed to save confirmation message "
            f"for conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )

    ai_message = AIMessage(content=confirmation_text)

    metadata_updates: dict[str, Any] = {"lead_created": True}
    if lead_id:
        metadata_updates["lead_id"] = lead_id

    return update_conversation_state(
        state,
        new_message=ai_message,
        metadata_updates=metadata_updates,
    )


# ---------------------------------------------------------------------------
# Node: send_response
# ---------------------------------------------------------------------------

async def send_response_node(
    state: ConversationState,
    db: AsyncSession,
) -> ConversationState:
    """
    Final node that marks the response as ready to be delivered.

    In production this is where the WhatsApp service would be called.
    For now it simply flags metadata["response_sent"] = True.
    """
    logger.info(
        f"send_response_node: response ready for conversation {state['conversation_id']}"
    )

    return update_conversation_state(
        state,
        metadata_updates={"response_sent": True},
    )


# ---------------------------------------------------------------------------
# Factory and execute functions
# ---------------------------------------------------------------------------

def create_lead_qualification_workflow(
    db: AsyncSession,
    openai_client: Optional[OpenAIClient] = None,
):
    """
    Create and compile the lead qualification LangGraph workflow.

    Graph structure:
      START → route_message
        "new_or_needs_question" → check_info_completeness
          "complete"   → save_lead   → send_response → END
          "incomplete" → ask_next_question → send_response → END
        "has_customer_response" → extract_info → check_info_completeness
          (same branching as above)

    Args:
        db: Async database session injected into nodes that need DB access.
        openai_client: Optional pre-configured OpenAI client; a new one is
                       created if not provided.

    Returns:
        Compiled LangGraph StateGraph ready for ainvoke().
    """
    if openai_client is None:
        openai_client = get_openai_client()

    workflow = StateGraph(ConversationState)

    # ── Nodes ────────────────────────────────────────────────────────────
    async def _extract_info(state):
        return await extract_info_node(state, openai_client)

    async def _ask_next_question(state):
        return await ask_next_question_node(state, openai_client, db)

    async def _save_lead(state):
        return await save_lead_node(state, db)

    async def _send_response(state):
        return await send_response_node(state, db)

    async def _handover(state):
        return await handover_node(state, db)

    workflow.add_node("route_message", route_message_node)

    workflow.add_node("check_info_completeness", check_info_completeness_node)

    workflow.add_node("extract_info", _extract_info)

    workflow.add_node("ask_next_question", _ask_next_question)

    workflow.add_node("save_lead", _save_lead)

    workflow.add_node("send_response", _send_response)

    workflow.add_node("handover", _handover)

    # ── Entry point ──────────────────────────────────────────────────────
    workflow.set_entry_point("route_message")

    # ── Edges ────────────────────────────────────────────────────────────
    # Route dispatcher — now three-way: handover / has_customer_response / new_or_needs_question
    workflow.add_conditional_edges(
        "route_message",
        should_handover_after_route,
        {
            "handover": "handover",
            "new_or_needs_question": "check_info_completeness",
            "has_customer_response": "extract_info",
        },
    )

    # After extraction always re-check completeness
    workflow.add_edge("extract_info", "check_info_completeness")

    # After completeness check, branch on whether all fields are present
    workflow.add_conditional_edges(
        "check_info_completeness",
        has_complete_info,
        {
            "complete": "save_lead",
            "incomplete": "ask_next_question",
        },
    )

    # After asking a question, check if handover should be triggered
    workflow.add_conditional_edges(
        "ask_next_question",
        should_handover_after_question,
        {
            "handover": "handover",
            "send_response": "send_response",
        },
    )

    # Terminal paths
    workflow.add_edge("save_lead", "send_response")
    workflow.add_edge("handover", "send_response")
    workflow.add_edge("send_response", END)

    logger.info("Lead qualification workflow created successfully")

    return workflow.compile()


async def execute_lead_qualification_workflow(
    state: ConversationState,
    db: AsyncSession,
    openai_client: Optional[OpenAIClient] = None,
) -> ConversationState:
    """
    Convenience function to create and run the lead qualification workflow.

    For better performance in hot paths, prefer creating the workflow once
    with create_lead_qualification_workflow() and reusing it.

    Args:
        state: Current ConversationState (must include the latest customer message).
        db: Async database session.
        openai_client: Optional pre-configured OpenAI client.

    Returns:
        Final ConversationState after workflow execution.
    """
    logger.info(
        f"Executing lead qualification workflow for conversation {state['conversation_id']}"
    )

    compiled_workflow = create_lead_qualification_workflow(db, openai_client)
    final_state = await compiled_workflow.ainvoke(state)

    logger.info(
        f"Lead qualification workflow completed for conversation {state['conversation_id']}"
    )

    return final_state
