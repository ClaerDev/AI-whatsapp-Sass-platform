"""Appointment booking workflow with LangGraph

This workflow handles appointment booking requests by:
1. Checking if the business has a calendar connected
2. Collecting date/time and service preferences from the customer
3. Extracting datetime information from natural language responses
4. Checking calendar availability for the requested slot
5. Booking the appointment or suggesting alternative times on conflict
6. Sending confirmation to the customer

Handover detection is integrated after ``check_has_datetime``.  If the customer
triggers an explicit request or the low-confidence threshold is reached while the
booking workflow is in progress, the conversation is escalated to a human.

Workflow structure:
  START → check_calendar_connected
    "not_connected" → notify_setup_needed → END
    "connected"     → check_has_datetime
      "handover"       → handover_node → END
      "needs_datetime" → ask_datetime_preference → send_response → END
      "has_datetime"   → check_availability
        "available"  → book_appointment → send_confirmation → END
        "conflict"   → suggest_alternatives → ask_datetime_preference → send_response → END

Requirements: 4.2, 4.7, 14.1, 14.2, 14.3, 14.4
"""

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.handover_detector import HandoverDetector
from app.agents.state import ConversationState, update_conversation_state
from app.core.config import settings
from app.models.business import Business
from app.services.appointment_service import AppointmentService
from app.services.calendar import GoogleCalendarAPIError
from app.services.conversation_service import ConversationService
from app.services.message_service import MessageService
from app.services.openai_client import OpenAIClient, get_openai_client

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Default appointment duration when not specified by the customer
DEFAULT_APPOINTMENT_DURATION_MINUTES = 60

# Number of alternative slots to suggest when the requested slot is busy
NUM_ALTERNATIVE_SLOTS = 3

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

EXTRACT_DATETIME_SYSTEM_PROMPT = """You are a date/time extractor for an appointment booking system.
From the customer's message, extract appointment preferences.

Today's date and time (UTC): {now}

Extract the following fields if present:
- preferred_date: Date in YYYY-MM-DD format
- preferred_time: Time in HH:MM (24-hour) format
- service_type: The service or treatment the customer wants
- duration_minutes: Duration of the appointment in minutes (if mentioned)
- notes: Any special requests or notes

Return a JSON object with only the fields that were clearly stated or implied.
If a relative date is mentioned (e.g., "tomorrow", "next Monday"), resolve it against today's date.
Examples:
  "tomorrow at 3pm" → {{"preferred_date": "{tomorrow}", "preferred_time": "15:00"}}
  "next Monday afternoon" → calculate the next Monday and use 14:00 as default afternoon time
  "I want a haircut on Friday at 10am" → {{"preferred_date": "<next Friday>", "preferred_time": "10:00", "service_type": "haircut"}}

If no date/time information is present, return: {{}}

Customer message: {message}"""

ASK_DATETIME_SYSTEM_PROMPT = """You are a friendly AI receptionist handling an appointment booking.

You need to ask the customer for their preferred date and time for an appointment.
{context_hint}

Keep the question short, friendly, and conversational.
Ask for: date, time, and the type of service they need (if not already known).

Previous conversation:
{conversation_context}

Generate only the question to ask the customer."""

BOOKING_CONFIRMATION_SYSTEM_PROMPT = """You are a friendly AI receptionist.
An appointment has been successfully booked. Write a warm, professional confirmation message.

Appointment details:
- Customer name: {customer_name}
- Service: {service_type}
- Date: {date}
- Time: {time}
- Duration: {duration} minutes

Keep the message concise and include all relevant details."""

SUGGEST_ALTERNATIVES_SYSTEM_PROMPT = """You are a friendly AI receptionist.
The customer's requested time slot is not available. Suggest the following alternative slots in a friendly way.

Requested slot: {requested_slot}
Available alternatives:
{alternatives}

Ask the customer to choose one of these alternatives or propose a different time.
Keep the message friendly and helpful."""

NOTIFY_SETUP_SYSTEM_PROMPT = """You are a friendly AI receptionist.
The business has not yet connected their calendar, so you cannot check availability or book appointments automatically.

Apologize for the inconvenience, explain that the calendar is not set up yet, and suggest that the customer
contact the business directly to schedule an appointment. Be warm and professional.

Business name: {business_name}"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_last_human_message(state: ConversationState) -> Optional[HumanMessage]:
    """Return the most recent HumanMessage from state, or None."""
    for msg in reversed(state["messages"]):
        if isinstance(msg, HumanMessage):
            return msg
    return None


def _build_conversation_context(state: ConversationState, count: int = 4) -> str:
    """Build a short string of recent conversation for prompts."""
    recent = state["messages"][-count:] if len(state["messages"]) >= count else state["messages"]
    lines = []
    for m in recent:
        if isinstance(m, HumanMessage):
            lines.append(f"Customer: {m.content}")
        elif isinstance(m, AIMessage):
            lines.append(f"AI: {m.content}")
    return "\n".join(lines) or "No prior conversation."


def _has_booking_datetime(state: ConversationState) -> bool:
    """Return True if extracted_info contains enough datetime info to attempt booking."""
    info = state.get("extracted_info", {})
    return bool(info.get("preferred_date") and info.get("preferred_time"))


def _build_appointment_datetimes(
    state: ConversationState,
) -> tuple[datetime, datetime]:
    """
    Parse extracted_info into start/end datetime objects.

    Returns:
        (start_time, end_time) as naive UTC datetimes
    
    Raises:
        ValueError: If date or time cannot be parsed
    """
    info = state.get("extracted_info", {})
    date_str = info.get("preferred_date", "")
    time_str = info.get("preferred_time", "")

    try:
        start_time = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    except ValueError as e:
        raise ValueError(f"Cannot parse appointment datetime from '{date_str} {time_str}': {e}")

    duration = int(info.get("duration_minutes", DEFAULT_APPOINTMENT_DURATION_MINUTES))
    end_time = start_time + timedelta(minutes=duration)

    return start_time, end_time


def _generate_alternative_slots(
    start_time: datetime, count: int = NUM_ALTERNATIVE_SLOTS
) -> list[tuple[datetime, datetime]]:
    """
    Generate candidate alternative time slots around a requested time.

    Strategy: try the next same-hour slot on the same day, then the following
    two business days at the same time.

    Args:
        start_time: The originally requested start time
        count: Number of alternatives to generate

    Returns:
        List of (start, end) tuples
    """
    duration_default = timedelta(minutes=DEFAULT_APPOINTMENT_DURATION_MINUTES)
    alternatives: list[tuple[datetime, datetime]] = []

    # +2 hours same day
    slot = start_time + timedelta(hours=2)
    alternatives.append((slot, slot + duration_default))

    # Next day, same time
    slot = start_time + timedelta(days=1)
    alternatives.append((slot, slot + duration_default))

    # Day after, same time
    slot = start_time + timedelta(days=2)
    alternatives.append((slot, slot + duration_default))

    return alternatives[:count]


# ---------------------------------------------------------------------------
# Node: check_calendar_connected
# ---------------------------------------------------------------------------

async def check_calendar_connected_node(
    state: ConversationState,
    db: AsyncSession,
) -> ConversationState:
    """
    Check whether the business has a Google Calendar connected.

    Sets metadata["calendar_connected"] to True/False so the conditional
    edge can branch correctly.

    Requirements: 4.7
    """
    logger.info(
        f"check_calendar_connected_node for conversation {state['conversation_id']}"
    )

    tenant_id = uuid.UUID(state["tenant_id"])

    try:
        result = await db.execute(
            select(Business).where(Business.id == tenant_id)
        )
        business: Optional[Business] = result.scalar_one_or_none()

        if not business:
            logger.warning(
                f"Business not found for tenant {tenant_id}, "
                f"treating calendar as not connected"
            )
            connected = False
            business_name = "the business"
        else:
            connected = bool(
                business.calendar_provider == "google"
                and business.calendar_access_token
            )
            business_name = business.name or "the business"

    except Exception as e:
        logger.error(
            f"check_calendar_connected_node: error fetching business "
            f"for tenant {tenant_id}: {e}",
            exc_info=True,
        )
        connected = False
        business_name = "the business"

    logger.debug(
        f"check_calendar_connected_node: connected={connected} "
        f"for tenant {tenant_id}"
    )

    return update_conversation_state(
        state,
        metadata_updates={
            "calendar_connected": connected,
            "business_name": business_name,
        },
    )


def calendar_connected_edge(
    state: ConversationState,
) -> Literal["connected", "not_connected"]:
    """Conditional edge: branch on whether calendar is connected."""
    connected = state.get("metadata", {}).get("calendar_connected", False)
    return "connected" if connected else "not_connected"


# ---------------------------------------------------------------------------
# Node: notify_setup_needed
# ---------------------------------------------------------------------------

async def notify_setup_needed_node(
    state: ConversationState,
    openai_client: OpenAIClient,
    db: AsyncSession,
) -> ConversationState:
    """
    Inform the customer that the calendar is not connected yet.

    Generates a polite apology and suggests contacting the business directly.

    Requirements: 4.7
    """
    logger.info(
        f"notify_setup_needed_node for conversation {state['conversation_id']}"
    )

    business_name = state.get("metadata", {}).get("business_name", "the business")
    tenant_id = uuid.UUID(state["tenant_id"])
    conversation_id = uuid.UUID(state["conversation_id"])

    notification_text: str

    try:
        system_prompt = NOTIFY_SETUP_SYSTEM_PROMPT.format(business_name=business_name)

        response_content, _ = await openai_client.create_chat_completion_with_system_prompt(
            system_prompt=system_prompt,
            user_message="Generate the calendar not connected message.",
            tenant_id=tenant_id,
            temperature=settings.AI_TEMPERATURE,
            max_tokens=200,
        )
        notification_text = response_content.strip()

    except Exception as e:
        logger.error(
            f"notify_setup_needed_node: OpenAI error for conversation "
            f"{state['conversation_id']}: {e}",
            exc_info=True,
        )
        notification_text = (
            f"I'm sorry, but I'm currently unable to book appointments automatically "
            f"as our calendar system isn't set up yet. Please contact {business_name} "
            "directly to schedule your appointment. We apologize for the inconvenience!"
        )

    # Persist message
    try:
        message_service = MessageService(db)
        await message_service.create_message(
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            sender_type="ai",
            content=notification_text,
            message_type="text",
        )
    except Exception as e:
        logger.error(
            f"notify_setup_needed_node: failed to save message for "
            f"conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )

    ai_message = AIMessage(content=notification_text)

    return update_conversation_state(
        state,
        new_message=ai_message,
        metadata_updates={"response_sent": True},
    )


# ---------------------------------------------------------------------------
# Node: check_has_datetime
# ---------------------------------------------------------------------------

async def check_has_datetime_node(
    state: ConversationState,
    openai_client: OpenAIClient,
) -> ConversationState:
    """
    Attempt to extract date/time info from the latest customer message.

    If the customer just sent a message we haven't parsed yet (detected when
    the last message is a HumanMessage), we run extraction and merge results
    into extracted_info.

    Then records whether we have enough datetime info in
    metadata["has_datetime"].

    Requirements: 4.2
    """
    logger.info(
        f"check_has_datetime_node for conversation {state['conversation_id']}"
    )

    last_msg = _get_last_human_message(state)

    # If there is an unparsed customer message, try to extract datetime info
    if last_msg:
        tenant_id = uuid.UUID(state["tenant_id"])
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")

        try:
            system_prompt = EXTRACT_DATETIME_SYSTEM_PROMPT.format(
                now=now.strftime("%Y-%m-%d %H:%M"),
                tomorrow=tomorrow,
                message=last_msg.content,
            )

            response_content, _ = await openai_client.create_chat_completion_with_system_prompt(
                system_prompt=system_prompt,
                user_message=last_msg.content,
                tenant_id=tenant_id,
                temperature=0.1,
                max_tokens=200,
            )

            raw = response_content.strip()
            # Strip markdown code fences if present
            if raw.startswith("```"):
                raw = "\n".join(
                    line
                    for line in raw.splitlines()
                    if not line.strip().startswith("```")
                ).strip()

            extracted: dict[str, Any] = {}
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    for field in (
                        "preferred_date",
                        "preferred_time",
                        "service_type",
                        "duration_minutes",
                        "notes",
                    ):
                        if field in parsed and parsed[field]:
                            extracted[field] = str(parsed[field]).strip()
            except json.JSONDecodeError:
                logger.warning(
                    f"check_has_datetime_node: could not parse JSON: {raw!r}"
                )

            if extracted:
                state = update_conversation_state(state, extracted_info=extracted)
                logger.info(
                    f"check_has_datetime_node: extracted {list(extracted.keys())} "
                    f"for conversation {state['conversation_id']}"
                )

        except Exception as e:
            logger.error(
                f"check_has_datetime_node: extraction error for conversation "
                f"{state['conversation_id']}: {e}",
                exc_info=True,
            )

    has_datetime = _has_booking_datetime(state)

    logger.debug(
        f"check_has_datetime_node: has_datetime={has_datetime} "
        f"for conversation {state['conversation_id']}"
    )

    return update_conversation_state(
        state,
        metadata_updates={"has_datetime": has_datetime},
    )


def has_datetime_edge(
    state: ConversationState,
) -> Literal["handover", "has_datetime", "needs_datetime"]:
    """
    Three-way conditional edge after check_has_datetime.

    - "handover"      — explicit customer request or low-confidence threshold reached
    - "has_datetime"  — date/time info already collected; proceed to availability check
    - "needs_datetime"— not enough info yet; ask the customer

    Requirements: 4.2, 14.1
    """
    # Handover detection — skip the empty-knowledge check (not used in booking workflow)
    _detector = HandoverDetector(check_empty_knowledge=False)
    if _detector.should_escalate(state):
        logger.info(
            "has_datetime_edge: handover triggered for conversation=%s",
            state.get("conversation_id"),
        )
        return "handover"

    if state.get("metadata", {}).get("has_datetime", False):
        return "has_datetime"
    return "needs_datetime"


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
        "handover_node (appointment_booking): triggering handover for conversation=%s",
        state.get("conversation_id"),
    )

    # Update DB status
    try:
        conversation_service = ConversationService(db)
        await conversation_service.update_conversation_status(
            conversation_id=uuid.UUID(state["conversation_id"]),
            tenant_id=uuid.UUID(state["tenant_id"]),
            new_status="waiting_for_human",
        )
        logger.info(
            "handover_node (appointment_booking): conversation %s → waiting_for_human",
            state["conversation_id"],
        )
    except Exception as e:
        logger.error(
            "handover_node (appointment_booking): failed to update status for %s: %s",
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
            "handover_node (appointment_booking): failed to persist handover message for %s: %s",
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
# Node: ask_datetime_preference
# ---------------------------------------------------------------------------

async def ask_datetime_preference_node(
    state: ConversationState,
    openai_client: OpenAIClient,
    db: AsyncSession,
) -> ConversationState:
    """
    Ask the customer for their preferred appointment date, time, and service.

    If alternatives were suggested in a previous step, provides that context
    so the AI asks the customer to choose rather than re-asking from scratch.

    Requirements: 4.2
    """
    logger.info(
        f"ask_datetime_preference_node for conversation {state['conversation_id']}"
    )

    tenant_id = uuid.UUID(state["tenant_id"])
    conversation_id = uuid.UUID(state["conversation_id"])

    # Build context hint — used when re-asking after a conflict
    alternatives_text = state.get("metadata", {}).get("alternatives_text", "")
    context_hint = (
        f"The customer's previous slot was unavailable. You already suggested these alternatives:\n{alternatives_text}"
        if alternatives_text
        else "This is the first time asking for their preferred time."
    )

    conversation_context = _build_conversation_context(state)

    question_text: str

    try:
        system_prompt = ASK_DATETIME_SYSTEM_PROMPT.format(
            context_hint=context_hint,
            conversation_context=conversation_context,
        )

        response_content, _ = await openai_client.create_chat_completion_with_system_prompt(
            system_prompt=system_prompt,
            user_message="Ask the customer for their preferred appointment time.",
            tenant_id=tenant_id,
            temperature=settings.AI_TEMPERATURE,
            max_tokens=150,
        )
        question_text = response_content.strip()

    except Exception as e:
        logger.error(
            f"ask_datetime_preference_node: OpenAI error for conversation "
            f"{state['conversation_id']}: {e}",
            exc_info=True,
        )
        question_text = (
            "I'd be happy to help you book an appointment! "
            "Could you please let me know your preferred date, time, and the service you're looking for?"
        )

    # Persist AI message
    try:
        message_service = MessageService(db)
        await message_service.create_message(
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            sender_type="ai",
            content=question_text,
            message_type="text",
        )
    except Exception as e:
        logger.error(
            f"ask_datetime_preference_node: failed to save message for "
            f"conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )

    ai_message = AIMessage(content=question_text)

    return update_conversation_state(
        state,
        new_message=ai_message,
    )


# ---------------------------------------------------------------------------
# Node: check_availability
# ---------------------------------------------------------------------------

async def check_availability_node(
    state: ConversationState,
    db: AsyncSession,
) -> ConversationState:
    """
    Query Google Calendar to check whether the requested slot is free.

    Sets metadata["slot_available"] to True/False and stores the parsed
    start/end times in metadata so downstream nodes don't re-parse them.

    Requirements: 4.7, 7.2
    """
    logger.info(
        f"check_availability_node for conversation {state['conversation_id']}"
    )

    tenant_id = uuid.UUID(state["tenant_id"])

    try:
        start_time, end_time = _build_appointment_datetimes(state)
    except ValueError as e:
        logger.error(
            f"check_availability_node: could not build datetimes for "
            f"conversation {state['conversation_id']}: {e}"
        )
        # Treat as unavailable so we re-ask for a valid time
        return update_conversation_state(
            state,
            metadata_updates={
                "slot_available": False,
                "requested_slot_text": "the requested time",
                "alternatives_text": "",
            },
        )

    try:
        appointment_service = AppointmentService(db)
        available = await appointment_service.check_calendar_availability(
            tenant_id=tenant_id,
            start_time=start_time,
            end_time=end_time,
        )

        logger.info(
            f"check_availability_node: available={available} for "
            f"{start_time} – {end_time}, conversation {state['conversation_id']}"
        )

        return update_conversation_state(
            state,
            metadata_updates={
                "slot_available": available,
                "start_time_iso": start_time.isoformat(),
                "end_time_iso": end_time.isoformat(),
                "requested_slot_text": start_time.strftime("%A, %B %d at %I:%M %p"),
            },
        )

    except GoogleCalendarAPIError as e:
        logger.error(
            f"check_availability_node: calendar API error for "
            f"conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )
        # On API error, optimistically treat as available so we attempt the booking;
        # the booking step will surface any real conflict.
        return update_conversation_state(
            state,
            metadata_updates={
                "slot_available": True,
                "start_time_iso": start_time.isoformat(),
                "end_time_iso": end_time.isoformat(),
                "requested_slot_text": start_time.strftime("%A, %B %d at %I:%M %p"),
            },
        )

    except Exception as e:
        logger.error(
            f"check_availability_node: unexpected error for "
            f"conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )
        return update_conversation_state(
            state,
            metadata_updates={
                "slot_available": False,
                "requested_slot_text": "the requested time",
                "alternatives_text": "",
            },
        )


def slot_available_edge(
    state: ConversationState,
) -> Literal["available", "conflict"]:
    """Conditional edge: branch on whether the requested slot is available."""
    if state.get("metadata", {}).get("slot_available", False):
        return "available"
    return "conflict"


# ---------------------------------------------------------------------------
# Node: suggest_alternatives
# ---------------------------------------------------------------------------

async def suggest_alternatives_node(
    state: ConversationState,
    openai_client: OpenAIClient,
    db: AsyncSession,
) -> ConversationState:
    """
    The requested slot is busy — generate and suggest alternative time slots.

    Builds 3 candidate alternatives and checks each one for availability,
    then asks the customer to pick one or propose another time.

    Requirements: 4.2, 4.7
    """
    logger.info(
        f"suggest_alternatives_node for conversation {state['conversation_id']}"
    )

    tenant_id = uuid.UUID(state["tenant_id"])
    conversation_id = uuid.UUID(state["conversation_id"])

    meta = state.get("metadata", {})
    requested_slot_text = meta.get("requested_slot_text", "the requested time")

    # Parse the originally requested start time to generate nearby alternatives
    start_time_iso = meta.get("start_time_iso")
    alternatives: list[tuple[datetime, datetime]] = []

    if start_time_iso:
        try:
            requested_start = datetime.fromisoformat(start_time_iso)
            candidates = _generate_alternative_slots(requested_start)

            # Check availability for each candidate
            appointment_service = AppointmentService(db)
            for slot_start, slot_end in candidates:
                try:
                    available = await appointment_service.check_calendar_availability(
                        tenant_id=tenant_id,
                        start_time=slot_start,
                        end_time=slot_end,
                    )
                    if available:
                        alternatives.append((slot_start, slot_end))
                    if len(alternatives) >= NUM_ALTERNATIVE_SLOTS:
                        break
                except Exception:
                    # Skip this slot on error and continue
                    continue

        except (ValueError, TypeError) as e:
            logger.warning(
                f"suggest_alternatives_node: could not parse start_time_iso "
                f"'{start_time_iso}': {e}"
            )

    # Fall back to raw candidates if none passed availability check
    if not alternatives and start_time_iso:
        try:
            requested_start = datetime.fromisoformat(start_time_iso)
            alternatives = _generate_alternative_slots(requested_start)
        except Exception:
            pass

    # Format alternatives for the prompt
    if alternatives:
        alt_lines = []
        for i, (s, e) in enumerate(alternatives, 1):
            alt_lines.append(
                f"{i}. {s.strftime('%A, %B %d at %I:%M %p')} "
                f"(until {e.strftime('%I:%M %p')})"
            )
        alternatives_text = "\n".join(alt_lines)
    else:
        alternatives_text = "No specific alternatives identified — ask the customer for their preferred time."

    suggestion_text: str

    try:
        system_prompt = SUGGEST_ALTERNATIVES_SYSTEM_PROMPT.format(
            requested_slot=requested_slot_text,
            alternatives=alternatives_text,
        )

        response_content, _ = await openai_client.create_chat_completion_with_system_prompt(
            system_prompt=system_prompt,
            user_message="Generate the alternatives suggestion message.",
            tenant_id=tenant_id,
            temperature=settings.AI_TEMPERATURE,
            max_tokens=300,
        )
        suggestion_text = response_content.strip()

    except Exception as e:
        logger.error(
            f"suggest_alternatives_node: OpenAI error for conversation "
            f"{state['conversation_id']}: {e}",
            exc_info=True,
        )
        suggestion_text = (
            f"I'm sorry, {requested_slot_text} is not available. "
            "Could you suggest another date and time that works for you?"
        )

    # Persist AI message
    try:
        message_service = MessageService(db)
        await message_service.create_message(
            conversation_id=conversation_id,
            tenant_id=tenant_id,
            sender_type="ai",
            content=suggestion_text,
            message_type="text",
        )
    except Exception as e:
        logger.error(
            f"suggest_alternatives_node: failed to save message for "
            f"conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )

    ai_message = AIMessage(content=suggestion_text)

    # Clear previously extracted datetime so the next customer reply is re-parsed
    updated_state = update_conversation_state(
        state,
        new_message=ai_message,
        metadata_updates={
            "alternatives_text": alternatives_text,
            "has_datetime": False,
        },
    )
    # Clear datetime fields so the workflow re-collects them on the next turn
    updated_state["extracted_info"] = {
        k: v
        for k, v in updated_state["extracted_info"].items()
        if k not in ("preferred_date", "preferred_time")
    }

    return updated_state


# ---------------------------------------------------------------------------
# Node: book_appointment
# ---------------------------------------------------------------------------

async def book_appointment_node(
    state: ConversationState,
    db: AsyncSession,
) -> ConversationState:
    """
    Create the appointment in the database (and Google Calendar via AppointmentService).

    On success, stores the appointment ID and formatted confirmation details
    in metadata for the confirmation node to use.

    Requirements: 4.2, 4.7, 7.3, 18.1
    """
    logger.info(
        f"book_appointment_node for conversation {state['conversation_id']}"
    )

    tenant_id = uuid.UUID(state["tenant_id"])
    conversation_id = uuid.UUID(state["conversation_id"])
    info = state.get("extracted_info", {})
    meta = state.get("metadata", {})

    # Resolve start/end from metadata (already validated by check_availability)
    start_time_iso = meta.get("start_time_iso")
    end_time_iso = meta.get("end_time_iso")

    if start_time_iso and end_time_iso:
        try:
            start_time = datetime.fromisoformat(start_time_iso)
            end_time = datetime.fromisoformat(end_time_iso)
        except ValueError:
            start_time, end_time = _build_appointment_datetimes(state)
    else:
        try:
            start_time, end_time = _build_appointment_datetimes(state)
        except ValueError as e:
            logger.error(
                f"book_appointment_node: cannot parse datetimes for "
                f"conversation {state['conversation_id']}: {e}"
            )
            return update_conversation_state(
                state,
                metadata_updates={"booking_error": str(e), "booking_success": False},
            )

    # Resolve customer details — fall back to conversation metadata
    customer_name = (
        info.get("name")
        or state.get("extracted_info", {}).get("customer_name")
        or "Customer"
    )
    service_type = info.get("service_type") or "Appointment"
    notes = info.get("notes")
    customer_email = info.get("email") or info.get("customer_email")

    try:
        appointment_service = AppointmentService(db)
        appointment = await appointment_service.create_appointment(
            tenant_id=tenant_id,
            customer_name=customer_name,
            customer_phone=state["customer_phone"],
            start_time=start_time,
            end_time=end_time,
            customer_email=customer_email,
            service_type=service_type,
            status="confirmed",
            conversation_id=conversation_id,
            notes=notes,
            create_calendar_event=True,
        )

        logger.info(
            f"book_appointment_node: appointment {appointment.id} created for "
            f"conversation {state['conversation_id']}"
        )

        return update_conversation_state(
            state,
            metadata_updates={
                "booking_success": True,
                "appointment_id": str(appointment.id),
                "appointment_customer_name": customer_name,
                "appointment_service_type": service_type,
                "appointment_date": start_time.strftime("%A, %B %d, %Y"),
                "appointment_time": start_time.strftime("%I:%M %p"),
                "appointment_duration": int(
                    (end_time - start_time).total_seconds() / 60
                ),
            },
        )

    except ValueError as e:
        # Business hours validation or other input error
        logger.warning(
            f"book_appointment_node: validation error for "
            f"conversation {state['conversation_id']}: {e}"
        )
        return update_conversation_state(
            state,
            metadata_updates={"booking_error": str(e), "booking_success": False},
        )

    except Exception as e:
        logger.error(
            f"book_appointment_node: unexpected error for "
            f"conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )
        return update_conversation_state(
            state,
            metadata_updates={
                "booking_error": str(e),
                "booking_success": False,
            },
        )


# ---------------------------------------------------------------------------
# Node: send_confirmation
# ---------------------------------------------------------------------------

async def send_confirmation_node(
    state: ConversationState,
    openai_client: OpenAIClient,
    db: AsyncSession,
) -> ConversationState:
    """
    Send a confirmation (or failure notice) to the customer after the booking attempt.

    On success: generates a warm appointment confirmation.
    On failure: generates an apologetic message and suggests contacting the business.

    Requirements: 4.2
    """
    logger.info(
        f"send_confirmation_node for conversation {state['conversation_id']}"
    )

    tenant_id = uuid.UUID(state["tenant_id"])
    conversation_id = uuid.UUID(state["conversation_id"])
    meta = state.get("metadata", {})

    confirmation_text: str

    if meta.get("booking_success"):
        customer_name = meta.get("appointment_customer_name", "there")
        service_type = meta.get("appointment_service_type", "Appointment")
        date = meta.get("appointment_date", "")
        time_str = meta.get("appointment_time", "")
        duration = meta.get("appointment_duration", DEFAULT_APPOINTMENT_DURATION_MINUTES)

        try:
            system_prompt = BOOKING_CONFIRMATION_SYSTEM_PROMPT.format(
                customer_name=customer_name,
                service_type=service_type,
                date=date,
                time=time_str,
                duration=duration,
            )

            response_content, _ = await openai_client.create_chat_completion_with_system_prompt(
                system_prompt=system_prompt,
                user_message="Generate the booking confirmation message.",
                tenant_id=tenant_id,
                temperature=settings.AI_TEMPERATURE,
                max_tokens=200,
            )
            confirmation_text = response_content.strip()

        except Exception as e:
            logger.error(
                f"send_confirmation_node: OpenAI error for conversation "
                f"{state['conversation_id']}: {e}",
                exc_info=True,
            )
            confirmation_text = (
                f"Your appointment has been confirmed! "
                f"We look forward to seeing you, {customer_name}, "
                f"on {date} at {time_str} for your {service_type}. "
                "You'll receive a calendar invitation shortly."
            )

    else:
        booking_error = meta.get("booking_error", "")
        business_name = meta.get("business_name", "the business")

        # Distinguish business-hours validation errors from generic failures
        if any(
            phrase in booking_error.lower()
            for phrase in ("before business opens", "after business closes", "closed on")
        ):
            confirmation_text = (
                f"I'm sorry, but that time falls outside our business hours. "
                "Could you please choose a time during our regular hours? "
                "I'll be happy to check availability for you."
            )
        else:
            confirmation_text = (
                "I'm sorry, I encountered an issue while trying to book your appointment. "
                f"Please contact {business_name} directly to complete your booking. "
                "We apologize for the inconvenience!"
            )

    # Persist AI message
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
            f"send_confirmation_node: failed to save message for "
            f"conversation {state['conversation_id']}: {e}",
            exc_info=True,
        )

    ai_message = AIMessage(content=confirmation_text)

    return update_conversation_state(
        state,
        new_message=ai_message,
        metadata_updates={"response_sent": True},
    )


# ---------------------------------------------------------------------------
# Node: send_response
# ---------------------------------------------------------------------------

async def send_response_node(
    state: ConversationState,
    db: AsyncSession,
) -> ConversationState:
    """
    Terminal node that marks the response as ready to be delivered.

    In production this is where the WhatsApp delivery would be triggered.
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

def create_appointment_booking_workflow(
    db: AsyncSession,
    openai_client: Optional[OpenAIClient] = None,
):
    """
    Create and compile the appointment booking LangGraph workflow.

    Graph structure:
      START → check_calendar_connected
        "not_connected" → notify_setup_needed → send_response → END
        "connected"     → check_has_datetime
          "needs_datetime" → ask_datetime_preference → send_response → END
          "has_datetime"   → check_availability
            "available" → book_appointment → send_confirmation → END
            "conflict"  → suggest_alternatives → ask_datetime_preference → send_response → END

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

    # ── Nodes ──────────────────────────────────────────────────────────────
    async def _check_calendar_connected(state):
        return await check_calendar_connected_node(state, db)

    async def _notify_setup_needed(state):
        return await notify_setup_needed_node(state, openai_client, db)

    async def _check_has_datetime(state):
        return await check_has_datetime_node(state, openai_client)

    async def _ask_datetime_preference(state):
        return await ask_datetime_preference_node(state, openai_client, db)

    async def _check_availability(state):
        return await check_availability_node(state, db)

    async def _suggest_alternatives(state):
        return await suggest_alternatives_node(state, openai_client, db)

    async def _book_appointment(state):
        return await book_appointment_node(state, db)

    async def _send_confirmation(state):
        return await send_confirmation_node(state, openai_client, db)

    async def _send_response(state):
        return await send_response_node(state, db)

    async def _handover(state):
        return await handover_node(state, db)

    workflow.add_node("check_calendar_connected", _check_calendar_connected)
    workflow.add_node("notify_setup_needed", _notify_setup_needed)
    workflow.add_node("check_has_datetime", _check_has_datetime)
    workflow.add_node("ask_datetime_preference", _ask_datetime_preference)
    workflow.add_node("check_availability", _check_availability)
    workflow.add_node("suggest_alternatives", _suggest_alternatives)
    workflow.add_node("book_appointment", _book_appointment)
    workflow.add_node("send_confirmation", _send_confirmation)
    workflow.add_node("send_response", _send_response)
    workflow.add_node("handover", _handover)

    # ── Entry point ────────────────────────────────────────────────────────
    workflow.set_entry_point("check_calendar_connected")

    # ── Edges ──────────────────────────────────────────────────────────────
    # Calendar connected check
    workflow.add_conditional_edges(
        "check_calendar_connected",
        calendar_connected_edge,
        {
            "connected": "check_has_datetime",
            "not_connected": "notify_setup_needed",
        },
    )

    # Calendar not connected path → done
    workflow.add_edge("notify_setup_needed", "send_response")
    workflow.add_edge("send_response", END)

    # Check whether we already have date/time info (now three-way with handover)
    workflow.add_conditional_edges(
        "check_has_datetime",
        has_datetime_edge,
        {
            "handover": "handover",
            "needs_datetime": "ask_datetime_preference",
            "has_datetime": "check_availability",
        },
    )

    # Ask for datetime → done (wait for next customer message)
    workflow.add_edge("ask_datetime_preference", "send_response")

    # Availability check branching
    workflow.add_conditional_edges(
        "check_availability",
        slot_available_edge,
        {
            "available": "book_appointment",
            "conflict": "suggest_alternatives",
        },
    )

    # Conflict path: suggest alternatives, then ask again
    workflow.add_edge("suggest_alternatives", "ask_datetime_preference")

    # Happy path: book then confirm
    workflow.add_edge("book_appointment", "send_confirmation")
    workflow.add_edge("send_confirmation", END)

    # Handover path
    workflow.add_edge("handover", "send_response")

    logger.info("Appointment booking workflow created successfully")

    return workflow.compile()


async def execute_appointment_booking_workflow(
    state: ConversationState,
    db: AsyncSession,
    openai_client: Optional[OpenAIClient] = None,
) -> ConversationState:
    """
    Convenience function to create and run the appointment booking workflow.

    For better performance in hot paths, prefer creating the workflow once
    with create_appointment_booking_workflow() and reusing it.

    Args:
        state: Current ConversationState (must include the latest customer message).
        db: Async database session.
        openai_client: Optional pre-configured OpenAI client.

    Returns:
        Final ConversationState after workflow execution.
    """
    logger.info(
        f"Executing appointment booking workflow for conversation {state['conversation_id']}"
    )

    compiled_workflow = create_appointment_booking_workflow(db, openai_client)
    final_state = await compiled_workflow.ainvoke(state)

    logger.info(
        f"Appointment booking workflow completed for conversation {state['conversation_id']}"
    )

    return final_state

