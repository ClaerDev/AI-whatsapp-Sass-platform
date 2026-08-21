"""WhatsApp Business Cloud API client service"""

import logging
from typing import Any, Literal, Optional
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.business import Business
from app.utils.retry import ServiceTimeouts, with_retry

logger = logging.getLogger(__name__)


class WhatsAppAPIError(Exception):
    """Base exception for WhatsApp API errors"""

    def __init__(self, message: str, status_code: Optional[int] = None, error_data: Optional[dict] = None):
        self.message = message
        self.status_code = status_code
        self.error_data = error_data or {}
        super().__init__(self.message)


class WhatsAppClient:
    """
    Async client for WhatsApp Business Cloud API.
    
    Handles sending messages (text, images, documents) with proper error handling,
    timeout management, and tenant-specific credentials retrieval.
    """

    def __init__(self, timeout: float = 30.0):
        """
        Initialize WhatsApp client.

        Args:
            timeout: HTTP request timeout in seconds (default: 30s).
                     When set to the default value the client will also apply
                     the structured :class:`~app.utils.retry.ServiceTimeouts`
                     configuration which provides separate connect / read /
                     write limits. Pass a custom *float* to override the total
                     timeout for all phases (useful in tests).
        """
        self.base_url = settings.WHATSAPP_API_URL
        self.timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    def _make_http_timeout(self) -> httpx.Timeout:
        """Return the httpx.Timeout to use for the underlying HTTP client.

        Uses structured per-phase timeouts from ServiceTimeouts when the
        caller has not overridden the default.  If a custom scalar timeout was
        supplied at construction time it takes precedence (preserves backward-
        compat and makes unit tests predictable).
        """
        if self.timeout == 30.0:
            return ServiceTimeouts.for_service("whatsapp")
        return httpx.Timeout(self.timeout)

    async def __aenter__(self) -> "WhatsAppClient":
        """Async context manager entry"""
        self._client = httpx.AsyncClient(timeout=self._make_http_timeout())
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit"""
        if self._client:
            await self._client.aclose()

    def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client"""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._make_http_timeout())
        return self._client

    async def close(self):
        """Close the HTTP client"""
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _get_business_credentials(
        self, db: AsyncSession, tenant_id: UUID
    ) -> tuple[str, str, str]:
        """
        Retrieve WhatsApp credentials for a specific business.
        
        Args:
            db: Database session
            tenant_id: Business/tenant UUID
            
        Returns:
            Tuple of (phone_number_id, access_token, business_account_id)
            
        Raises:
            WhatsAppAPIError: If business not found or WhatsApp not configured
        """
        from sqlalchemy import select

        result = await db.execute(select(Business).where(Business.id == tenant_id))
        business = result.scalar_one_or_none()

        if not business:
            raise WhatsAppAPIError(f"Business with tenant_id {tenant_id} not found")

        if not business.whatsapp_phone_number or not business.whatsapp_access_token:
            raise WhatsAppAPIError(
                f"WhatsApp not configured for business {business.name}. "
                "Please connect WhatsApp Business Account first."
            )

        # Phone number ID is typically the WhatsApp phone number ID from Meta
        # For now, we use the stored phone number field
        phone_number_id = business.whatsapp_phone_number
        access_token = business.whatsapp_access_token
        business_account_id = business.whatsapp_business_account_id or ""

        return phone_number_id, access_token, business_account_id

    def _parse_error_response(self, response: httpx.Response) -> str:
        """
        Parse WhatsApp API error response.
        
        Args:
            response: HTTP response object
            
        Returns:
            Human-readable error message
        """
        try:
            error_data = response.json()
            if "error" in error_data:
                error = error_data["error"]
                message = error.get("message", "Unknown error")
                error_code = error.get("code", "unknown")
                error_type = error.get("type", "unknown")
                return f"WhatsApp API Error [{error_type}/{error_code}]: {message}"
            return f"WhatsApp API Error: {response.text}"
        except Exception:
            return f"WhatsApp API Error (HTTP {response.status_code}): {response.text[:200]}"

    async def send_text_message(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        to_phone_number: str,
        text: str,
        preview_url: bool = False,
    ) -> dict[str, Any]:
        """
        Send a text message via WhatsApp.
        
        Args:
            db: Database session
            tenant_id: Business/tenant UUID
            to_phone_number: Recipient phone number (E.164 format, e.g., +1234567890)
            text: Message text content (max 4096 characters)
            preview_url: Whether to show URL preview (default: False)
            
        Returns:
            Response dict with message_id and other metadata
            
        Raises:
            WhatsAppAPIError: If message sending fails
        """
        phone_number_id, access_token, _ = await self._get_business_credentials(db, tenant_id)

        url = f"{self.base_url}/{phone_number_id}/messages"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone_number,
            "type": "text",
            "text": {"preview_url": preview_url, "body": text},
        }

        try:
            client = self._get_client()

            @with_retry(service_name="whatsapp")
            async def _post() -> httpx.Response:
                return await client.post(url, json=payload, headers=headers)

            response = await _post()

            if response.status_code != 200:
                error_msg = self._parse_error_response(response)
                logger.error(
                    f"Failed to send WhatsApp text message to {to_phone_number}: {error_msg}"
                )
                raise WhatsAppAPIError(
                    error_msg, status_code=response.status_code, error_data=response.json()
                )

            response_data = response.json()
            logger.info(
                f"Sent WhatsApp text message to {to_phone_number}, "
                f"message_id: {response_data.get('messages', [{}])[0].get('id', 'unknown')}"
            )
            return response_data

        except WhatsAppAPIError:
            raise
        except httpx.TimeoutException:
            error_msg = f"Timeout sending WhatsApp message to {to_phone_number}"
            logger.error(error_msg)
            raise WhatsAppAPIError(error_msg)
        except httpx.RequestError as e:
            error_msg = f"Request error sending WhatsApp message: {str(e)}"
            logger.error(error_msg)
            raise WhatsAppAPIError(error_msg)

    async def send_image_message(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        to_phone_number: str,
        image_url: str,
        caption: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        Send an image message via WhatsApp.
        
        Args:
            db: Database session
            tenant_id: Business/tenant UUID
            to_phone_number: Recipient phone number (E.164 format)
            image_url: Publicly accessible URL of the image or Media ID
            caption: Optional image caption
            
        Returns:
            Response dict with message_id and other metadata
            
        Raises:
            WhatsAppAPIError: If message sending fails
        """
        phone_number_id, access_token, _ = await self._get_business_credentials(db, tenant_id)

        url = f"{self.base_url}/{phone_number_id}/messages"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

        image_payload: dict[str, Any] = {"link": image_url}
        if caption:
            image_payload["caption"] = caption

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone_number,
            "type": "image",
            "image": image_payload,
        }

        try:
            client = self._get_client()

            @with_retry(service_name="whatsapp")
            async def _post() -> httpx.Response:
                return await client.post(url, json=payload, headers=headers)

            response = await _post()

            if response.status_code != 200:
                error_msg = self._parse_error_response(response)
                logger.error(
                    f"Failed to send WhatsApp image message to {to_phone_number}: {error_msg}"
                )
                raise WhatsAppAPIError(
                    error_msg, status_code=response.status_code, error_data=response.json()
                )

            response_data = response.json()
            logger.info(
                f"Sent WhatsApp image message to {to_phone_number}, "
                f"message_id: {response_data.get('messages', [{}])[0].get('id', 'unknown')}"
            )
            return response_data

        except WhatsAppAPIError:
            raise
        except httpx.TimeoutException:
            error_msg = f"Timeout sending WhatsApp image to {to_phone_number}"
            logger.error(error_msg)
            raise WhatsAppAPIError(error_msg)
        except httpx.RequestError as e:
            error_msg = f"Request error sending WhatsApp image: {str(e)}"
            logger.error(error_msg)
            raise WhatsAppAPIError(error_msg)

    async def send_document_message(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        to_phone_number: str,
        document_url: str,
        filename: Optional[str] = None,
        caption: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        Send a document message via WhatsApp.
        
        Args:
            db: Database session
            tenant_id: Business/tenant UUID
            to_phone_number: Recipient phone number (E.164 format)
            document_url: Publicly accessible URL of the document or Media ID
            filename: Optional filename to display
            caption: Optional document caption
            
        Returns:
            Response dict with message_id and other metadata
            
        Raises:
            WhatsAppAPIError: If message sending fails
        """
        phone_number_id, access_token, _ = await self._get_business_credentials(db, tenant_id)

        url = f"{self.base_url}/{phone_number_id}/messages"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        }

        document_payload: dict[str, Any] = {"link": document_url}
        if filename:
            document_payload["filename"] = filename
        if caption:
            document_payload["caption"] = caption

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone_number,
            "type": "document",
            "document": document_payload,
        }

        try:
            client = self._get_client()

            @with_retry(service_name="whatsapp")
            async def _post() -> httpx.Response:
                return await client.post(url, json=payload, headers=headers)

            response = await _post()

            if response.status_code != 200:
                error_msg = self._parse_error_response(response)
                logger.error(
                    f"Failed to send WhatsApp document message to {to_phone_number}: {error_msg}"
                )
                raise WhatsAppAPIError(
                    error_msg, status_code=response.status_code, error_data=response.json()
                )

            response_data = response.json()
            logger.info(
                f"Sent WhatsApp document message to {to_phone_number}, "
                f"message_id: {response_data.get('messages', [{}])[0].get('id', 'unknown')}"
            )
            return response_data

        except WhatsAppAPIError:
            raise
        except httpx.TimeoutException:
            error_msg = f"Timeout sending WhatsApp document to {to_phone_number}"
            logger.error(error_msg)
            raise WhatsAppAPIError(error_msg)
        except httpx.RequestError as e:
            error_msg = f"Request error sending WhatsApp document: {str(e)}"
            logger.error(error_msg)
            raise WhatsAppAPIError(error_msg)

    async def send_message(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        to_phone_number: str,
        message_type: Literal["text", "image", "document"],
        content: str,
        **kwargs,
    ) -> dict[str, Any]:
        """
        Unified interface to send messages of different types.
        
        Args:
            db: Database session
            tenant_id: Business/tenant UUID
            to_phone_number: Recipient phone number (E.164 format)
            message_type: Type of message ("text", "image", or "document")
            content: Message content (text for text messages, URL for images/documents)
            **kwargs: Additional parameters specific to message type
                - For text: preview_url (bool)
                - For image: caption (str)
                - For document: filename (str), caption (str)
            
        Returns:
            Response dict with message_id and other metadata
            
        Raises:
            WhatsAppAPIError: If message sending fails
            ValueError: If message_type is invalid
        """
        if message_type == "text":
            return await self.send_text_message(
                db=db,
                tenant_id=tenant_id,
                to_phone_number=to_phone_number,
                text=content,
                preview_url=kwargs.get("preview_url", False),
            )
        elif message_type == "image":
            return await self.send_image_message(
                db=db,
                tenant_id=tenant_id,
                to_phone_number=to_phone_number,
                image_url=content,
                caption=kwargs.get("caption"),
            )
        elif message_type == "document":
            return await self.send_document_message(
                db=db,
                tenant_id=tenant_id,
                to_phone_number=to_phone_number,
                document_url=content,
                filename=kwargs.get("filename"),
                caption=kwargs.get("caption"),
            )
        else:
            raise ValueError(f"Invalid message_type: {message_type}. Must be 'text', 'image', or 'document'")
