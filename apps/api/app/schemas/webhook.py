"""Pydantic schemas for WhatsApp webhook payloads.

These schemas model the incoming webhook data from the WhatsApp Business Cloud API.
They are used for payload validation and parsing in the webhook handler.

Requirements: 6.2, 6.3
"""

from typing import Any, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Message-level schemas
# ---------------------------------------------------------------------------


class WhatsAppTextMessage(BaseModel):
    """Content of a WhatsApp text message."""

    body: str = Field(..., description="Plain-text content of the message")


class WhatsAppMediaMessage(BaseModel):
    """Content of a WhatsApp media message (image, document, audio, video, sticker)."""

    id: str = Field(..., description="Media object ID returned by WhatsApp")
    mime_type: Optional[str] = Field(None, description="MIME type, e.g. 'image/jpeg'")
    sha256: Optional[str] = Field(None, description="SHA-256 hash of the media file")
    caption: Optional[str] = Field(None, description="Optional caption attached to the media")


class WhatsAppMessage(BaseModel):
    """A single WhatsApp message within a webhook payload.

    The ``from_`` field is mapped from the JSON key ``"from"`` which is a
    Python reserved word.
    """

    id: str = Field(..., description="Unique WhatsApp message ID (wamid.*)")
    from_: str = Field(
        ...,
        alias="from",
        description="Sender's phone number (E.164 format, no leading +)",
    )
    timestamp: str = Field(
        ...,
        description="Unix epoch timestamp string when the message was sent",
    )
    type: str = Field(
        ...,
        description=(
            "Message type: 'text', 'image', 'document', 'audio', "
            "'video', 'sticker', 'location', 'contacts', 'interactive', 'button', 'unknown'"
        ),
    )
    text: Optional[WhatsAppTextMessage] = Field(
        None,
        description="Present when type == 'text'",
    )
    image: Optional[WhatsAppMediaMessage] = Field(
        None,
        description="Present when type == 'image'",
    )
    document: Optional[WhatsAppMediaMessage] = Field(
        None,
        description="Present when type == 'document'",
    )
    audio: Optional[WhatsAppMediaMessage] = Field(
        None,
        description="Present when type == 'audio'",
    )
    video: Optional[WhatsAppMediaMessage] = Field(
        None,
        description="Present when type == 'video'",
    )

    model_config = {"populate_by_name": True}

    def get_text_content(self) -> Optional[str]:
        """Extract the most useful text content from the message.

        For text messages returns the body.
        For media messages returns the caption (if any).
        Returns None for other message types or when no text is available.
        """
        if self.type == "text" and self.text:
            return self.text.body
        if self.type in ("image", "document", "audio", "video"):
            media = self.image or self.document or self.audio or self.video
            if media and media.caption:
                return media.caption
        return None


# ---------------------------------------------------------------------------
# Contact schema
# ---------------------------------------------------------------------------


class WhatsAppContact(BaseModel):
    """A contact entry within a WhatsApp webhook payload."""

    wa_id: str = Field(
        ...,
        description="WhatsApp ID (phone number without leading +)",
    )
    profile: Optional[dict[str, Any]] = Field(
        None,
        description="Optional profile dict; contains 'name' when available",
    )

    def get_name(self) -> Optional[str]:
        """Extract the display name from the contact profile, if present."""
        if self.profile:
            return self.profile.get("name")
        return None


# ---------------------------------------------------------------------------
# Payload structure schemas
# ---------------------------------------------------------------------------


class WhatsAppValue(BaseModel):
    """The ``value`` object inside a WhatsApp webhook change entry."""

    messaging_product: str = Field(
        ...,
        description="Always 'whatsapp' for WhatsApp Business Platform webhooks",
    )
    metadata: dict[str, Any] = Field(
        ...,
        description=(
            "Metadata for the receiving number. "
            "Contains 'display_phone_number' and 'phone_number_id'."
        ),
    )
    contacts: Optional[list[WhatsAppContact]] = Field(
        None,
        description="Sender contact information (present on incoming messages)",
    )
    messages: Optional[list[WhatsAppMessage]] = Field(
        None,
        description="Incoming messages (present on message events)",
    )
    statuses: Optional[list[dict[str, Any]]] = Field(
        None,
        description="Delivery/read status updates (present on status events)",
    )


class WhatsAppChange(BaseModel):
    """A single change entry within a WhatsApp webhook entry."""

    value: WhatsAppValue = Field(..., description="The change payload")
    field: str = Field(
        ...,
        description="The object field that changed; typically 'messages'",
    )


class WhatsAppEntry(BaseModel):
    """A top-level entry in a WhatsApp webhook payload.

    Corresponds to one WhatsApp Business Account.
    """

    id: str = Field(..., description="WhatsApp Business Account ID")
    changes: list[WhatsAppChange] = Field(
        ...,
        description="List of change objects for this account",
    )


# ---------------------------------------------------------------------------
# Top-level payload schemas
# ---------------------------------------------------------------------------


class WhatsAppWebhookPayload(BaseModel):
    """Complete WhatsApp webhook POST payload.

    Models the top-level JSON structure received on the webhook endpoint.

    Requirements: 6.2, 6.3
    """

    object: str = Field(
        ...,
        description="Always 'whatsapp_business_account' for WhatsApp webhooks",
    )
    entry: list[WhatsAppEntry] = Field(
        ...,
        description="List of webhook entries (one per WhatsApp Business Account)",
    )

    def get_all_messages(self) -> list[tuple[str, WhatsAppMessage]]:
        """Extract all incoming messages from the payload.

        Returns:
            A list of ``(receiving_phone_number, message)`` tuples, where
            ``receiving_phone_number`` is the business's WhatsApp display phone
            number that received the message.
        """
        results: list[tuple[str, WhatsAppMessage]] = []
        for entry in self.entry:
            for change in entry.changes:
                if change.field == "messages" and change.value.messages:
                    display_phone = change.value.metadata.get("display_phone_number", "")
                    for msg in change.value.messages:
                        results.append((display_phone, msg))
        return results

    model_config = {
        "json_schema_extra": {
            "example": {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "id": "1234567890",
                        "changes": [
                            {
                                "value": {
                                    "messaging_product": "whatsapp",
                                    "metadata": {
                                        "display_phone_number": "15550001234",
                                        "phone_number_id": "9876543210",
                                    },
                                    "contacts": [
                                        {
                                            "profile": {"name": "Jane Doe"},
                                            "wa_id": "15559876543",
                                        }
                                    ],
                                    "messages": [
                                        {
                                            "from": "15559876543",
                                            "id": "wamid.xxxx",
                                            "timestamp": "1700000000",
                                            "text": {"body": "Hello, I'd like to book an appointment."},
                                            "type": "text",
                                        }
                                    ],
                                },
                                "field": "messages",
                            }
                        ],
                    }
                ],
            }
        }
    }


class WhatsAppVerificationRequest(BaseModel):
    """Schema for WhatsApp webhook verification (GET request).

    WhatsApp sends this GET request when a webhook endpoint is first registered
    to verify that the endpoint is reachable and controlled by the account owner.

    Requirements: 6.2
    """

    hub_mode: str = Field(..., alias="hub.mode", description="Should be 'subscribe'")
    hub_challenge: str = Field(
        ...,
        alias="hub.challenge",
        description="Random challenge string that must be echoed back",
    )
    hub_verify_token: str = Field(
        ...,
        alias="hub.verify_token",
        description="Token that must match the configured WHATSAPP_VERIFY_TOKEN secret",
    )

    model_config = {
        "populate_by_name": True,
        "json_schema_extra": {
            "example": {
                "hub.mode": "subscribe",
                "hub.challenge": "1234567890",
                "hub.verify_token": "my_verify_token",
            }
        },
    }
