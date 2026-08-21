"""AI Orchestrator — main entry point for processing incoming messages.

This module implements the AIOrchestrator class which:
1. Loads (or creates) conversation state from the database
2. Performs a fast keyword-based pre-classification to choose the workflow
3. Routes the message to the correct LangGraph workflow:
   - appointment_booking  → when booking intent is detected
   - lead_qualification   → when lead-gathering intent is detected
   - qa                   → default question-answering workflow
4. Sends the AI response back to the customer via WhatsApp
5. Persists state changes to the database

The orchestrator is called synchronously from within the WhatsApp webhook
handler so that every incoming message receives an AI reply in the same
request lifecycle.  All operations are async/await throughout.

Requirements: 4.3
"""

import logging
import uuid
from typing import Any, Optional

from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.state import (
    ConversationState,
    create_initial_state,
    load_state_from_conversation,
    save_state_to_conversation,
    should_trigger_handover,
    update_conversation_state,
)
from app.agents.workflows import (
    execute_appointment_booking_workflow,
    execute_lead_qualification_workflow,
    execute_qa_workflow,
)
from app.services.conversation_service import ConversationService
from app.services.handover_metrics_service import HandoverMetricsService
from app.services.message_service import MessageService

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Keyword sets used for fast pre-classification
# (all lower-case — comparison is done after .lower())
# ---------------------------------------------------------------------------

_BOOKING_KEYWORDS: frozenset[str] = frozenset(
    {"book", "appointment", "schedule", "reschedule", "cancel appointment", "booking"}
)

_LEAD_KEYWORDS: frozenset[str] = frozenset(
    {"interested", "quote", "pricing", "price", "prices", "services", "contact", "info"}
)

_HANDOVER_KEYWORDS: frozenset[str] = frozenset(
    {"human", "person", "agent", "representative", "speak to", "talk to", "call me"}
)

# Statuses that mean the conversation is being handled by a human
_HUMAN_STATUSES: frozenset[str] = frozenset({"waiting_for_human"})


# ---------------------------------------------------------------------------
# AIOrchestrator
# ---------------------------------------------------------------------------


class AIOrchestrator:
    """
    Central orchestrator that dispatches incoming customer messages to the
    appropriate LangGraph workflow and delivers the AI response via WhatsApp.

    Usage::

        orchestrator = AIOrchestrator(db)
        final_state = await orchestrator.process_message(
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            customer_phone=customer_phone,
            message_content=content,
        )
    """

    def __init__(self, db: AsyncSession) -> None:
        """
        Args:
            db: Active async SQLAlchemy session. The caller is responsible for
                lifecycle management (commit / rollback / close).
        """
        self.db = db
        self.conversation_service = ConversationService(db)
        self.message_service = MessageService(db)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def process_message(
        self,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        customer_phone: str,
        message_content: str,
    ) -> ConversationState:
        """
        Main orchestration loop for a single incoming customer message.

        Steps
        -----
        1. Load existing conversation state from DB, or create a fresh one.
        2. Add the customer HumanMessage to state (skip if already present).
        3. Enrich state metadata with business info.
        4. Short-circuit if the conversation is already waiting for a human.
        5. Check for handover conditions; if triggered, hand over and return.
        6. Classify intent with a fast keyword pre-classifier.
        7. Execute the matching LangGraph workflow.
        8. Send the last AI response via WhatsApp.
        9. Persist state back to DB.
        10. Return the final state.

        Args:
            tenant_id: UUID of the business (tenant).
            conversation_id: UUID of the target conversation.
            customer_phone: Customer's phone number (E.164 format).
            message_content: Raw text of the incoming message.

        Returns:
            Final ConversationState after workflow execution.
        """
        logger.info(
            f"process_message: tenant={tenant_id}, conversation={conversation_id}, "
            f"phone={customer_phone}"
        )

        # ── 1. Load or create state ────────────────────────────────────────
        state = await load_state_from_conversation(
            db=self.db,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
        )

        if state is None:
            logger.info(
                f"No existing state found for conversation {conversation_id}; "
                "creating initial state."
            )
            state = create_initial_state(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                customer_phone=customer_phone,
                initial_message=message_content,
            )
        else:
            # ── 2. Append customer message if not already the last one ─────
            state = self._append_customer_message_if_needed(state, message_content)

        # ── 3. Enrich metadata with business info ─────────────────────────
        business_info = await self._get_business_info(tenant_id)
        state = update_conversation_state(
            state,
            metadata_updates={
                "business_name": business_info.get("name", ""),
                "greeting_message": business_info.get("greeting_message", ""),
                "ai_configuration": business_info.get("ai_configuration", {}),
            },
        )

        # ── 4. Short-circuit if conversation is waiting for human ─────────
        conversation_status = state.get("metadata", {}).get("conversation_status", "")
        if conversation_status in _HUMAN_STATUSES or state.get("requires_handover"):
            logger.info(
                f"Conversation {conversation_id} is waiting for human; "
                "skipping AI processing."
            )
            return state

        # ── 5. Explicit handover check ─────────────────────────────────────
        if should_trigger_handover(state):
            logger.info(
                f"Handover condition met for conversation {conversation_id}."
            )
            state = await self.handle_handover(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                customer_phone=customer_phone,
                state=state,
            )
            return state

        # ── 6. Intent classification / workflow routing ────────────────────
        workflow_type = self._classify_workflow(message_content, state)

        # Explicit handover via keyword
        if workflow_type == "handover":
            logger.info(
                f"Human-request keyword detected for conversation {conversation_id}."
            )
            state = await self.handle_handover(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                customer_phone=customer_phone,
                state=state,
            )
            return state

        state = update_conversation_state(state, workflow_type=workflow_type)

        logger.info(
            f"Routing conversation {conversation_id} to '{workflow_type}' workflow."
        )

        # ── 7. Execute workflow ────────────────────────────────────────────
        try:
            state = await self._execute_workflow(state, workflow_type)
        except Exception as e:
            logger.error(
                f"Workflow execution error for conversation {conversation_id}: {e}",
                exc_info=True,
            )
            # Send a graceful error message so the customer is not left hanging
            fallback_text = (
                "I'm sorry, I encountered an issue while processing your message. "
                "Please try again in a moment."
            )
            state = await self._send_whatsapp_response(
                tenant_id=tenant_id,
                customer_phone=customer_phone,
                text=fallback_text,
                state=state,
                conversation_id=conversation_id,
            )
            await save_state_to_conversation(self.db, state)
            return state

        # ── 8. Send last AI response via WhatsApp ─────────────────────────
        last_response = self._get_last_ai_response(state)
        if last_response:
            state = await self._send_whatsapp_response(
                tenant_id=tenant_id,
                customer_phone=customer_phone,
                text=last_response,
                state=state,
                conversation_id=conversation_id,
            )
        else:
            logger.warning(
                f"No AI response found in state after workflow execution "
                f"for conversation {conversation_id}."
            )

        # ── 9. Persist state ───────────────────────────────────────────────
        saved = await save_state_to_conversation(self.db, state)
        if not saved:
            logger.warning(
                f"Failed to save state for conversation {conversation_id}."
            )

        logger.info(
            f"process_message complete for conversation {conversation_id}, "
            f"workflow='{workflow_type}'."
        )
        return state

    async def handle_handover(
        self,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        customer_phone: str,
        state: ConversationState,
    ) -> ConversationState:
        """
        Transition the conversation to human-handover mode.

        1. Updates conversation status to ``waiting_for_human`` in the DB.
        2. Sends a friendly handover message to the customer via WhatsApp.
        3. Persists the handover message to the DB.
        4. Updates state metadata to reflect the handover.

        Args:
            tenant_id: UUID of the business (tenant).
            conversation_id: UUID of the conversation.
            customer_phone: Customer's phone number.
            state: Current ConversationState.

        Returns:
            Updated ConversationState with handover metadata set.
        """
        logger.info(
            f"handle_handover: conversation={conversation_id}, tenant={tenant_id}"
        )

        # Update conversation status in DB
        try:
            await self.conversation_service.update_conversation_status(
                conversation_id=conversation_id,
                tenant_id=tenant_id,
                new_status="waiting_for_human",
            )
            logger.info(
                f"Conversation {conversation_id} status set to 'waiting_for_human'."
            )
        except Exception as e:
            logger.error(
                f"handle_handover: failed to update conversation status "
                f"for {conversation_id}: {e}",
                exc_info=True,
            )

        # Record handover metric — non-fatal so a metrics failure never blocks the handover.
        try:
            trigger_reason = self._derive_trigger_reason(state)
            metrics_service = HandoverMetricsService(self.db)
            await metrics_service.record_handover_event(
                tenant_id=tenant_id,
                conversation_id=conversation_id,
                trigger_reason=trigger_reason,
            )
            logger.info(
                "Handover metric recorded for conversation %s (reason=%s)",
                conversation_id,
                trigger_reason,
            )
        except Exception as exc:
            logger.warning(
                "handle_handover: failed to record handover metric for "
                "conversation %s: %s",
                conversation_id,
                exc,
            )

        handover_text = (
            "I'm connecting you with one of our team members who will be with you shortly. "
            "Thank you for your patience!"
        )

        # Send to customer via WhatsApp
        state = await self._send_whatsapp_response(
            tenant_id=tenant_id,
            customer_phone=customer_phone,
            text=handover_text,
            state=state,
            conversation_id=conversation_id,
        )

        # Persist handover message to DB
        try:
            await self.message_service.create_message(
                conversation_id=conversation_id,
                tenant_id=tenant_id,
                sender_type="ai",
                content=handover_text,
                message_type="text",
            )
        except Exception as e:
            logger.error(
                f"handle_handover: failed to save handover message "
                f"for conversation {conversation_id}: {e}",
                exc_info=True,
            )

        # Update state
        state = update_conversation_state(
            state,
            requires_handover=True,
            metadata_updates={
                "conversation_status": "waiting_for_human",
                "handover_triggered": True,
            },
        )

        await save_state_to_conversation(self.db, state)

        return state

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _derive_trigger_reason(state: ConversationState) -> str:
        """Derive the handover trigger_reason label from conversation state."""
        from app.agents.handover_detector import (
            DEFAULT_HANDOVER_KEYWORDS,
            DEFAULT_LOW_CONFIDENCE_THRESHOLD,
            DEFAULT_COMPLEX_INTENTS,
        )
        from langchain_core.messages import HumanMessage as _HumanMessage

        messages = state.get("messages", [])
        last_msg = messages[-1] if messages else None

        # 1. Explicit keyword request
        if last_msg and isinstance(last_msg, _HumanMessage):
            content_lower = str(last_msg.content).lower()
            if any(kw in content_lower for kw in DEFAULT_HANDOVER_KEYWORDS):
                return "explicit_request"

        # 2. Low-confidence counter threshold
        if state.get("consecutive_low_confidence", 0) >= DEFAULT_LOW_CONFIDENCE_THRESHOLD:
            return "low_confidence"

        # 3. Empty knowledge context (out of scope)
        if not state.get("knowledge_context"):
            return "out_of_scope"

        # 4. Complex intent
        intent = state.get("current_intent")
        if intent and intent in DEFAULT_COMPLEX_INTENTS:
            return "complex_intent"

        return "other"

    async def _get_business_info(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        """
        Fetch business metadata for context enrichment.

        Args:
            tenant_id: UUID of the business.

        Returns:
            Dict with keys ``name``, ``greeting_message``, ``ai_configuration``.
            Falls back to empty/default values on any error.
        """
        from app.models.business import Business  # local import to avoid circular deps

        try:
            result = await self.db.execute(
                select(Business).where(Business.id == tenant_id)
            )
            business = result.scalar_one_or_none()

            if not business:
                logger.warning(
                    f"_get_business_info: no business found for tenant {tenant_id}."
                )
                return {"name": "", "greeting_message": None, "ai_configuration": {}}

            return {
                "name": business.name or "",
                "greeting_message": business.greeting_message,
                "ai_configuration": business.ai_configuration or {},
            }

        except Exception as e:
            logger.error(
                f"_get_business_info: error fetching business for tenant {tenant_id}: {e}",
                exc_info=True,
            )
            return {"name": "", "greeting_message": None, "ai_configuration": {}}

    def _classify_workflow(
        self, message_content: str, state: ConversationState
    ) -> str:
        """
        Fast keyword-based pre-classifier to select the target workflow.

        Checks the message text for booking, lead, handover, or general-question
        patterns and returns the corresponding workflow identifier.

        Priority order:
        1. Handover keywords  → ``"handover"``
        2. Booking keywords   → ``"appointment_booking"``
        3. Lead keywords (only when no intent yet established) → ``"lead_qualification"``
        4. Fallback           → ``"qa"``

        Args:
            message_content: Raw customer message text.
            state: Current ConversationState (used to check existing intent).

        Returns:
            One of ``"handover"``, ``"appointment_booking"``,
            ``"lead_qualification"``, or ``"qa"``.
        """
        lowered = message_content.lower()

        # 1. Handover — highest priority
        if any(kw in lowered for kw in _HANDOVER_KEYWORDS):
            logger.debug("_classify_workflow → handover (keyword match)")
            return "handover"

        # 2. Booking keywords
        if any(kw in lowered for kw in _BOOKING_KEYWORDS):
            logger.debug("_classify_workflow → appointment_booking (keyword match)")
            return "appointment_booking"

        # 3. Lead keywords — only when no intent has been established yet
        existing_intent = state.get("current_intent")
        if not existing_intent and any(kw in lowered for kw in _LEAD_KEYWORDS):
            logger.debug("_classify_workflow → lead_qualification (keyword match)")
            return "lead_qualification"

        # 4. Honour previously established workflow type if set
        existing_workflow = state.get("workflow_type", "qa")
        if existing_workflow not in ("qa", ""):
            logger.debug(
                f"_classify_workflow → '{existing_workflow}' (existing workflow preserved)"
            )
            return existing_workflow

        logger.debug("_classify_workflow → qa (default)")
        return "qa"

    async def _execute_workflow(
        self, state: ConversationState, workflow_type: str
    ) -> ConversationState:
        """
        Dispatch state to the correct LangGraph workflow and return final state.

        Args:
            state: Current ConversationState.
            workflow_type: One of ``"appointment_booking"``,
                           ``"lead_qualification"``, or ``"qa"``.

        Returns:
            Final ConversationState after workflow execution.
        """
        if workflow_type == "appointment_booking":
            return await execute_appointment_booking_workflow(
                state=state, db=self.db
            )

        if workflow_type == "lead_qualification":
            return await execute_lead_qualification_workflow(
                state=state, db=self.db
            )

        # Default: question-answering workflow
        return await execute_qa_workflow(state=state, db=self.db)

    async def _send_whatsapp_response(
        self,
        tenant_id: uuid.UUID,
        customer_phone: str,
        text: str,
        state: ConversationState,
        conversation_id: uuid.UUID,
    ) -> ConversationState:
        """
        Send ``text`` to the customer via WhatsApp and mark it in state metadata.

        Uses a lazy import of WhatsAppClient to avoid circular imports.  The
        method never raises — errors are logged and the state is returned as-is
        so the caller can decide what to do next.

        Args:
            tenant_id: UUID of the business (tenant).
            customer_phone: Recipient phone number (E.164 format).
            text: Message text to send.
            state: Current ConversationState (used for metadata update).
            conversation_id: UUID of the conversation (for logging).

        Returns:
            State with ``metadata["whatsapp_response_sent"]`` set to True on
            success, False on failure.
        """
        # Lazy import to avoid circular dependency with whatsapp service
        from app.services.whatsapp.client import WhatsAppClient, WhatsAppAPIError

        try:
            async with WhatsAppClient() as wa_client:
                await wa_client.send_text_message(
                    db=self.db,
                    tenant_id=tenant_id,
                    to_phone_number=customer_phone,
                    text=text,
                )
            logger.info(
                f"WhatsApp message sent to {customer_phone} "
                f"for conversation {conversation_id}."
            )
            return update_conversation_state(
                state,
                metadata_updates={"whatsapp_response_sent": True},
            )

        except WhatsAppAPIError as e:
            logger.error(
                f"_send_whatsapp_response: WhatsApp API error for "
                f"conversation {conversation_id}: {e}",
                exc_info=True,
            )
        except Exception as e:
            logger.error(
                f"_send_whatsapp_response: unexpected error for "
                f"conversation {conversation_id}: {e}",
                exc_info=True,
            )

        return update_conversation_state(
            state,
            metadata_updates={"whatsapp_response_sent": False},
        )

    @staticmethod
    def _get_last_ai_response(state: ConversationState) -> Optional[str]:
        """
        Return the content of the most recent AIMessage in state, or None.

        Args:
            state: Current ConversationState.

        Returns:
            Content string of the last AIMessage, or None if not found.
        """
        for msg in reversed(state["messages"]):
            if isinstance(msg, AIMessage):
                return str(msg.content)
        return None

    @staticmethod
    def _append_customer_message_if_needed(
        state: ConversationState, message_content: str
    ) -> ConversationState:
        """
        Append a HumanMessage to state only when it is not already the last message.

        Because the webhook handler saves the message to DB *before* the
        orchestrator is called, ``load_state_from_conversation`` will already
        include the new message in its reconstructed history.  This guard
        prevents an accidental duplicate.

        Args:
            state: Current ConversationState.
            message_content: The incoming customer message text.

        Returns:
            State with the HumanMessage appended if it was missing, otherwise
            the original state unchanged.
        """
        messages = state.get("messages", [])
        if messages:
            last = messages[-1]
            if isinstance(last, HumanMessage) and last.content == message_content:
                logger.debug(
                    "_append_customer_message_if_needed: message already present, skipping."
                )
                return state

        logger.debug(
            "_append_customer_message_if_needed: appending new HumanMessage."
        )
        return update_conversation_state(
            state, new_message=HumanMessage(content=message_content)
        )
