"""WhatsApp webhook handler service for processing incoming messages"""

import hmac
import hashlib
import logging
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache_service
from app.core.config import settings
from app.models.business import Business
from app.services.conversation_service import ConversationService
from app.services.message_service import MessageService

logger = logging.getLogger(__name__)


class WebhookVerificationError(Exception):
    """Raised when webhook signature verification fails"""
    pass


class WebhookParsingError(Exception):
    """Raised when webhook payload parsing fails"""
    pass


class TenantMappingError(Exception):
    """Raised when business phone number cannot be mapped to tenant_id"""
    pass


class WhatsAppWebhookHandler:
    """
    Handler for WhatsApp webhook events.
    
    Processes incoming webhook payloads from WhatsApp Business Platform:
    - Verifies webhook signatures for security
    - Parses message data from various message types
    - Maps business phone numbers to tenant_id
    - Creates or retrieves conversations
    - Stores messages in the database
    
    **Validates: Requirements 6.2, 6.3, 1.6, 6.7**
    """

    def __init__(self, db: AsyncSession):
        self.db = db
        self.conversation_service = ConversationService(db)
        self.message_service = MessageService(db)

    @staticmethod
    def verify_webhook_signature(payload: bytes, signature: str) -> bool:
        """
        Verify WhatsApp webhook signature using HMAC-SHA256.
        
        WhatsApp sends a signature in the X-Hub-Signature-256 header.
        Format: "sha256=<signature>"
        
        Args:
            payload: Raw webhook payload bytes
            signature: Signature from X-Hub-Signature-256 header
        
        Returns:
            True if signature is valid, False otherwise
        
        **Validates: Requirement 6.2** (webhook signature verification for security)
        """
        if not settings.WHATSAPP_APP_SECRET:
            logger.warning(
                "WHATSAPP_APP_SECRET not configured. Skipping signature verification. "
                "This is INSECURE and should only be used in development!"
            )
            return True

        if not signature:
            logger.error("No signature provided in webhook request")
            return False

        # Remove "sha256=" prefix if present
        if signature.startswith("sha256="):
            signature = signature[7:]

        # Compute expected signature
        expected_signature = hmac.new(
            key=settings.WHATSAPP_APP_SECRET.encode("utf-8"),
            msg=payload,
            digestmod=hashlib.sha256,
        ).hexdigest()

        # Constant-time comparison to prevent timing attacks
        is_valid = hmac.compare_digest(expected_signature, signature)

        if not is_valid:
            logger.error("Webhook signature verification failed")

        return is_valid

    async def get_tenant_id_by_business_phone(
        self, business_phone_number: str
    ) -> Optional[UUID]:
        """
        Map incoming WhatsApp phone number to tenant_id.

        Checks the Redis cache first; falls back to the database on a miss and
        warms the cache for subsequent lookups.

        Args:
            business_phone_number: Business's WhatsApp phone number (recipient of message)

        Returns:
            tenant_id (UUID) if found, None otherwise

        **Validates: Requirements 1.6, 6.3** (map phone numbers to tenant_id)
        """
        # ---- Cache read ----
        cached_tenant_id = await cache_service.get_whatsapp_phone_tenant(business_phone_number)
        if cached_tenant_id is not None:
            logger.debug(
                "Cache HIT for WhatsApp phone→tenant mapping: %s → %s",
                business_phone_number,
                cached_tenant_id,
            )
            return UUID(cached_tenant_id)

        # ---- Database fallback ----
        result = await self.db.execute(
            select(Business).where(
                Business.whatsapp_phone_number == business_phone_number
            )
        )
        business = result.scalar_one_or_none()

        if not business:
            logger.warning(
                f"No business found with WhatsApp phone number: {business_phone_number}"
            )
            return None

        # ---- Warm the cache ----
        await cache_service.set_whatsapp_phone_tenant(
            business_phone_number, business.id
        )

        return business.id

    def parse_message_from_webhook(self, webhook_data: dict[str, Any]) -> Optional[dict[str, Any]]:
        """
        Parse incoming message data from WhatsApp webhook payload.
        
        Extracts message information from the webhook structure and handles
        different message types (text, image, document).
        
        WhatsApp webhook structure:
        {
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "customer_phone",
                            "id": "whatsapp_message_id",
                            "type": "text|image|document|...",
                            "text": {"body": "message content"} // for text
                            "image": {"id": "...", "mime_type": "...", "caption": "..."} // for image
                            "document": {"id": "...", "filename": "...", "caption": "..."} // for document
                        }],
                        "metadata": {
                            "phone_number_id": "business_phone_id",
                            "display_phone_number": "business_phone"
                        }
                    }
                }]
            }]
        }
        
        Args:
            webhook_data: Parsed JSON webhook payload from WhatsApp
        
        Returns:
            Parsed message dict with keys:
                - customer_phone: Customer's phone number
                - business_phone: Business's phone number (recipient)
                - message_type: Type of message (text, image, document)
                - content: Message content (text or media description)
                - whatsapp_message_id: WhatsApp's message ID
                - metadata: Additional metadata (media info, etc.)
            Returns None if no valid message found
        
        **Validates: Requirement 6.2** (parse incoming message payloads)
        """
        try:
            # Navigate webhook structure
            entries = webhook_data.get("entry", [])
            if not entries:
                logger.warning("No entries in webhook data")
                return None

            for entry in entries:
                changes = entry.get("changes", [])
                for change in changes:
                    value = change.get("value", {})

                    # Extract messages
                    messages = value.get("messages", [])
                    if not messages:
                        continue

                    # Process first message (typically only one per webhook)
                    message = messages[0]

                    # Extract metadata
                    metadata_obj = value.get("metadata", {})
                    business_phone = metadata_obj.get("display_phone_number")

                    # Extract customer info
                    customer_phone = message.get("from")
                    whatsapp_message_id = message.get("id")
                    message_type = message.get("type", "text")

                    # Parse content based on message type
                    content = ""
                    metadata = {}

                    if message_type == "text":
                        text_obj = message.get("text", {})
                        content = text_obj.get("body", "")
                        metadata = {"text_type": "plain"}

                    elif message_type == "image":
                        image_obj = message.get("image", {})
                        content = image_obj.get("caption", "[Image received]")
                        metadata = {
                            "media_id": image_obj.get("id"),
                            "mime_type": image_obj.get("mime_type"),
                            "sha256": image_obj.get("sha256"),
                        }

                    elif message_type == "document":
                        document_obj = message.get("document", {})
                        filename = document_obj.get("filename", "document")
                        caption = document_obj.get("caption", "")
                        content = f"[Document: {filename}]"
                        if caption:
                            content += f" - {caption}"
                        metadata = {
                            "media_id": document_obj.get("id"),
                            "filename": filename,
                            "mime_type": document_obj.get("mime_type"),
                            "sha256": document_obj.get("sha256"),
                        }

                    elif message_type == "audio":
                        audio_obj = message.get("audio", {})
                        content = "[Audio message received]"
                        metadata = {
                            "media_id": audio_obj.get("id"),
                            "mime_type": audio_obj.get("mime_type"),
                            "sha256": audio_obj.get("sha256"),
                        }

                    elif message_type == "video":
                        video_obj = message.get("video", {})
                        content = video_obj.get("caption", "[Video received]")
                        metadata = {
                            "media_id": video_obj.get("id"),
                            "mime_type": video_obj.get("mime_type"),
                            "sha256": video_obj.get("sha256"),
                        }

                    elif message_type == "location":
                        location_obj = message.get("location", {})
                        latitude = location_obj.get("latitude")
                        longitude = location_obj.get("longitude")
                        content = f"[Location: {latitude}, {longitude}]"
                        metadata = {
                            "latitude": latitude,
                            "longitude": longitude,
                            "name": location_obj.get("name"),
                            "address": location_obj.get("address"),
                        }

                    elif message_type == "contacts":
                        content = "[Contact card received]"
                        metadata = {"contacts": message.get("contacts", [])}

                    else:
                        content = f"[Unsupported message type: {message_type}]"
                        metadata = {"raw_message_type": message_type}

                    return {
                        "customer_phone": customer_phone,
                        "business_phone": business_phone,
                        "message_type": message_type,
                        "content": content,
                        "whatsapp_message_id": whatsapp_message_id,
                        "metadata": metadata,
                    }

            logger.warning("No valid messages found in webhook data")
            return None

        except Exception as e:
            logger.error(f"Error parsing webhook message: {str(e)}", exc_info=True)
            raise WebhookParsingError(f"Failed to parse webhook message: {str(e)}")

    async def process_incoming_message(
        self, webhook_data: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        """
        Process an incoming WhatsApp message from webhook.
        
        Complete workflow:
        1. Parse message from webhook payload
        2. Map business phone to tenant_id
        3. Create or retrieve conversation
        4. Store message in database
        
        Args:
            webhook_data: Parsed JSON webhook payload from WhatsApp
        
        Returns:
            Dict with processing result:
                - success: bool
                - conversation_id: UUID
                - message_id: UUID
                - tenant_id: UUID
            Returns None if message cannot be processed
        
        Raises:
            TenantMappingError: If business phone cannot be mapped to tenant
            WebhookParsingError: If webhook parsing fails
        
        **Validates: Requirements 6.2, 6.3, 1.6, 6.7**
        """
        try:
            # Parse message data
            parsed_message = self.parse_message_from_webhook(webhook_data)

            if not parsed_message:
                logger.warning("No message to process in webhook data")
                return None

            customer_phone = parsed_message["customer_phone"]
            business_phone = parsed_message["business_phone"]
            message_type = parsed_message["message_type"]
            content = parsed_message["content"]
            whatsapp_message_id = parsed_message["whatsapp_message_id"]
            metadata = parsed_message["metadata"]

            # Validate required fields
            if not customer_phone or not business_phone:
                logger.error(
                    f"Missing required fields: customer_phone={customer_phone}, "
                    f"business_phone={business_phone}"
                )
                return None

            # Map business phone to tenant_id
            tenant_id = await self.get_tenant_id_by_business_phone(business_phone)

            if not tenant_id:
                error_msg = (
                    f"No business configured for WhatsApp phone number: {business_phone}"
                )
                logger.error(error_msg)
                raise TenantMappingError(error_msg)

            logger.info(
                f"Processing message from {customer_phone} to business {tenant_id} "
                f"(phone: {business_phone})"
            )

            # Create or retrieve conversation
            conversation = await self.conversation_service.create_conversation(
                tenant_id=tenant_id,
                customer_phone=customer_phone,
                customer_name=None,  # Will be enriched later by AI agent
            )

            logger.info(
                f"Using conversation {conversation.id} for customer {customer_phone}"
            )

            # Store message in database
            message = await self.message_service.create_message(
                conversation_id=conversation.id,
                tenant_id=tenant_id,
                sender_type="customer",
                content=content,
                message_type=message_type,
                metadata=metadata,
                whatsapp_message_id=whatsapp_message_id,
            )

            if not message:
                logger.error("Failed to create message in database")
                return None

            logger.info(
                f"Successfully stored message {message.id} "
                f"(WhatsApp ID: {whatsapp_message_id})"
            )

            # Trigger AI orchestration — lazy import avoids circular imports
            from app.agents.orchestrator import AIOrchestrator
            orchestrator = AIOrchestrator(self.db)
            try:
                await orchestrator.process_message(
                    tenant_id=tenant_id,
                    conversation_id=conversation.id,
                    customer_phone=customer_phone,
                    message_content=content,
                )
            except Exception as e:
                logger.error(
                    f"AI orchestration error for conversation {conversation.id}: {e}",
                    exc_info=True,
                )
                # Don't fail the webhook — return the stored message result

            return {
                "success": True,
                "conversation_id": conversation.id,
                "message_id": message.id,
                "tenant_id": tenant_id,
                "customer_phone": customer_phone,
                "message_type": message_type,
            }

        except TenantMappingError:
            raise
        except WebhookParsingError:
            raise
        except Exception as e:
            logger.error(
                f"Unexpected error processing incoming message: {str(e)}", exc_info=True
            )
            raise

    async def handle_webhook_event(
        self, webhook_data: dict[str, Any]
    ) -> dict[str, Any]:
        """
        Handle various webhook event types from WhatsApp.
        
        WhatsApp sends different event types in webhooks:
        - messages: New incoming messages
        - message_status: Delivery/read status updates
        - Other events (we acknowledge but may not process)
        
        Args:
            webhook_data: Parsed JSON webhook payload
        
        Returns:
            Dict with handling result:
                - event_type: Type of event handled
                - processed: Whether the event was processed
                - result: Processing result (if applicable)
        """
        try:
            # Determine event type
            entries = webhook_data.get("entry", [])
            if not entries:
                return {
                    "event_type": "unknown",
                    "processed": False,
                    "message": "No entries in webhook",
                }

            # Check for messages
            for entry in entries:
                changes = entry.get("changes", [])
                for change in changes:
                    value = change.get("value", {})

                    # Handle incoming messages
                    if "messages" in value:
                        result = await self.process_incoming_message(webhook_data)
                        return {
                            "event_type": "message",
                            "processed": result is not None,
                            "result": result,
                        }

                    # Handle message status updates (delivered, read, etc.)
                    if "statuses" in value:
                        logger.info("Received message status update webhook")
                        return {
                            "event_type": "status",
                            "processed": True,
                            "message": "Status update acknowledged",
                        }

            # Unknown event type
            logger.info(f"Received unknown webhook event type: {webhook_data}")
            return {
                "event_type": "unknown",
                "processed": False,
                "message": "Unknown event type",
            }

        except Exception as e:
            logger.error(f"Error handling webhook event: {str(e)}", exc_info=True)
            return {
                "event_type": "error",
                "processed": False,
                "error": str(e),
            }
