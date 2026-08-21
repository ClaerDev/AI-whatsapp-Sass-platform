"""WhatsApp service module"""

from app.services.whatsapp.client import WhatsAppAPIError, WhatsAppClient
from app.services.whatsapp.webhook_handler import (
    WhatsAppWebhookHandler,
    WebhookVerificationError,
    WebhookParsingError,
    TenantMappingError,
)

__all__ = [
    "WhatsAppClient",
    "WhatsAppAPIError",
    "WhatsAppWebhookHandler",
    "WebhookVerificationError",
    "WebhookParsingError",
    "TenantMappingError",
]
