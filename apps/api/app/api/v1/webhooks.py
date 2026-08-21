"""WhatsApp webhook endpoints for receiving messages and verification.

These endpoints are **unauthenticated** (no JWT required) but secured via:
- `GET /webhooks/whatsapp` — token-based verification during webhook setup
- `POST /webhooks/whatsapp` — HMAC-SHA256 signature verification on every request

Requirements: 6.2, 6.3, 6.5, 1.6, 6.7
"""

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db
from app.schemas.errors import ErrorResponse
from app.services.whatsapp import (
    WhatsAppWebhookHandler,
    WebhookVerificationError,
    WebhookParsingError,
    TenantMappingError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.get(
    "/whatsapp",
    status_code=status.HTTP_200_OK,
    summary="WhatsApp webhook verification",
    description=(
        "One-time verification endpoint called by Meta/WhatsApp during webhook registration.\n\n"
        "WhatsApp sends a GET request with three query parameters:\n"
        "- `hub.mode` — always `subscribe`\n"
        "- `hub.verify_token` — must match the `WHATSAPP_WEBHOOK_VERIFY_TOKEN` env var\n"
        "- `hub.challenge` — a random string to echo back\n\n"
        "On success: echoes back `hub.challenge` (200 OK) to complete verification.\n"
        "On failure: returns `403 Forbidden`.\n\n"
        "**This endpoint is not called by your application code — it is called by Meta "
        "when you configure the webhook URL in the Meta Developer Portal.**"
    ),
    responses={
        200: {
            "description": "Verification successful — challenge echoed back",
            "content": {"application/json": {"example": 1234567890}},
        },
        403: {"model": ErrorResponse, "description": "Invalid verify token"},
        500: {"model": ErrorResponse, "description": "Webhook verify token not configured"},
    },
)
async def verify_whatsapp_webhook(
    hub_mode: str = Query(alias="hub.mode", description="Webhook mode, should be 'subscribe'"),
    hub_verify_token: str = Query(
        alias="hub.verify_token", description="Verification token to match against server config"
    ),
    hub_challenge: str = Query(alias="hub.challenge", description="Challenge string to echo back"),
) -> Any:
    """
    Verify WhatsApp webhook during setup.

    **Requirements: 6.5**
    """
    logger.info(
        "Webhook verification request: mode=%s, token=%s...",
        hub_mode, hub_verify_token[:5],
    )

    if not settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN:
        logger.error("WHATSAPP_WEBHOOK_VERIFY_TOKEN not configured")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook verify token not configured",
        )

    if (
        hub_mode == "subscribe"
        and hub_verify_token == settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN
    ):
        logger.info("Webhook verification successful")
        return int(hub_challenge) if hub_challenge.isdigit() else hub_challenge

    logger.warning(
        "Webhook verification failed: mode=%s, token_match=%s",
        hub_mode, hub_verify_token == settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN,
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Webhook verification failed",
    )


@router.post(
    "/whatsapp",
    status_code=status.HTTP_200_OK,
    summary="Receive WhatsApp messages",
    description=(
        "Webhook endpoint for receiving incoming WhatsApp messages and status updates.\n\n"
        "**Security:** Every request is verified against the `X-Hub-Signature-256` header "
        "(HMAC-SHA256 of the raw request body using `WHATSAPP_APP_SECRET`). "
        "Requests with missing or invalid signatures are rejected with `401 Unauthorized`.\n\n"
        "**Processing:** Messages are processed synchronously but efficiently. "
        "The endpoint returns `200 OK` within WhatsApp's 20-second timeout window. "
        "Non-critical errors (unknown business phone, unknown message type) are logged "
        "but still return `200 OK` to prevent WhatsApp from retrying.\n\n"
        "**Message routing:** Incoming phone numbers are matched to a tenant using the "
        "business's configured WhatsApp phone number. Unrecognized phone numbers return "
        "`200 OK` with a `warning: business_not_configured` field."
    ),
    responses={
        200: {
            "description": "Webhook acknowledged (always returned to prevent retries)",
            "content": {
                "application/json": {
                    "examples": {
                        "success": {"value": {"status": "ok"}},
                        "warning": {"value": {"status": "ok", "warning": "business_not_configured"}},
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Invalid JSON payload"},
        401: {"model": ErrorResponse, "description": "Invalid HMAC-SHA256 signature"},
        500: {"model": ErrorResponse, "description": "Critical request parsing failure"},
    },
)
async def receive_whatsapp_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """
    Receive and process incoming WhatsApp messages.

    **Requirements: 6.5, 6.2, 6.3**
    """
    try:
        raw_body = await request.body()
        signature = request.headers.get("X-Hub-Signature-256", "")

        if not WhatsAppWebhookHandler.verify_webhook_signature(raw_body, signature):
            logger.error("Webhook signature verification failed")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid webhook signature",
            )

        try:
            webhook_data = await request.json()
        except Exception as e:
            logger.error("Failed to parse webhook JSON: %s", e, exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid JSON payload",
            )

        logger.info("Received WhatsApp webhook: %s", webhook_data)

        handler = WhatsAppWebhookHandler(db)

        try:
            result = await handler.handle_webhook_event(webhook_data)

            if result.get("processed"):
                logger.info("Webhook processed: %s", result.get("event_type"))
            else:
                logger.warning("Webhook acknowledged, not processed: %s", result.get("event_type"))

            return {"status": "ok"}

        except TenantMappingError as e:
            logger.error("Tenant mapping error (returning 200 to WhatsApp): %s", e)
            return {"status": "ok", "warning": "business_not_configured"}

        except WebhookParsingError as e:
            logger.error("Webhook parsing error (returning 200 to WhatsApp): %s", e)
            return {"status": "ok", "warning": "parsing_error"}

        except Exception as e:
            logger.error(
                "Unexpected error processing webhook (returning 200 to WhatsApp): %s",
                e, exc_info=True,
            )
            return {"status": "ok", "warning": "processing_error"}

    except HTTPException:
        raise

    except Exception as e:
        logger.error("Critical error in webhook endpoint: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error",
        )
