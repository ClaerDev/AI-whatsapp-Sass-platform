# WhatsApp Service Module

This module provides comprehensive WhatsApp Business Platform integration for the AI Receptionist Platform.

## Components

### 1. WhatsApp Client (`client.py`)
Handles outbound message sending to WhatsApp Business API.

**Features:**
- Send text messages
- Send image messages with captions
- Send document messages
- Async/await support
- Automatic credential retrieval per tenant
- Comprehensive error handling and logging

**Usage:**
```python
from app.services.whatsapp import WhatsAppClient

async with WhatsAppClient() as client:
    await client.send_text_message(
        db=db_session,
        tenant_id=business_id,
        to_phone_number="+1234567890",
        text="Hello from AI Receptionist!"
    )
```

### 2. Webhook Handler (`webhook_handler.py`)
Processes incoming webhook events from WhatsApp Business Platform.

**Features:**
- HMAC-SHA256 signature verification
- Multi-message-type parsing (text, image, document, audio, video, location, contacts)
- Tenant mapping from business phone numbers
- Automatic conversation creation/retrieval
- Message storage with metadata
- Event routing (messages, status updates)

**Usage:**
```python
from app.services.whatsapp import WhatsAppWebhookHandler

handler = WhatsAppWebhookHandler(db_session)

# Verify signature
is_valid = WhatsAppWebhookHandler.verify_webhook_signature(
    payload=raw_body_bytes,
    signature=request.headers["X-Hub-Signature-256"]
)

# Process incoming message
result = await handler.process_incoming_message(webhook_data)
# Returns: {
#     "success": True,
#     "conversation_id": UUID,
#     "message_id": UUID,
#     "tenant_id": UUID,
#     "customer_phone": "+1234567890",
#     "message_type": "text"
# }
```

## WhatsApp Webhook Flow

```
┌─────────────────────────────────────────────────────────────────┐
│                    WhatsApp Business Platform                    │
│                                                                   │
│  Customer sends message to business WhatsApp number              │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             │ POST webhook with signature
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                  FastAPI Webhook Endpoint                        │
│                  /api/v1/webhooks/whatsapp                       │
│                                                                   │
│  1. Extract X-Hub-Signature-256 header                          │
│  2. Read raw request body                                       │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│           WhatsAppWebhookHandler.verify_webhook_signature()     │
│                                                                   │
│  • Compute HMAC-SHA256(body, app_secret)                        │
│  • Compare with signature (constant-time)                       │
│  • Return True/False                                            │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             │ If valid
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│         WhatsAppWebhookHandler.parse_message_from_webhook()     │
│                                                                   │
│  Extract:                                                        │
│  • customer_phone: Sender's phone number                        │
│  • business_phone: Recipient's phone number                     │
│  • message_type: text/image/document/etc.                       │
│  • content: Message text or media description                   │
│  • whatsapp_message_id: WhatsApp's message ID                   │
│  • metadata: Type-specific data (media IDs, MIME types, etc.)   │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│      WhatsAppWebhookHandler.get_tenant_id_by_business_phone()   │
│                                                                   │
│  Query: SELECT id FROM businesses                                │
│         WHERE whatsapp_phone_number = business_phone             │
│                                                                   │
│  Returns: tenant_id (UUID) or None                              │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             │ If tenant found
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│        ConversationService.create_conversation()                 │
│                                                                   │
│  • Check for existing active conversation                       │
│  • If exists: return existing                                   │
│  • If not: create new conversation                              │
│  • Filter by tenant_id + customer_phone                         │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│              MessageService.create_message()                     │
│                                                                   │
│  • Store message in database                                    │
│  • Link to conversation_id                                      │
│  • Set sender_type = "customer"                                 │
│  • Store message_type and metadata                              │
│  • Update conversation.last_message_at                          │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Return Success Response                       │
│                                                                   │
│  {                                                               │
│    "success": true,                                             │
│    "conversation_id": "uuid",                                   │
│    "message_id": "uuid",                                        │
│    "tenant_id": "uuid"                                          │
│  }                                                               │
└─────────────────────────────────────────────────────────────────┘
```

## Message Type Handling

### Text Messages
```json
{
  "type": "text",
  "text": {
    "body": "Hello, I need an appointment"
  }
}
```
**Stored as:**
- `content`: "Hello, I need an appointment"
- `message_type`: "text"
- `metadata`: `{"text_type": "plain"}`

### Image Messages
```json
{
  "type": "image",
  "image": {
    "id": "media123",
    "mime_type": "image/jpeg",
    "caption": "Check this out",
    "sha256": "abc123..."
  }
}
```
**Stored as:**
- `content`: "Check this out"
- `message_type`: "image"
- `metadata`: `{"media_id": "media123", "mime_type": "image/jpeg", "sha256": "abc123..."}`

### Document Messages
```json
{
  "type": "document",
  "document": {
    "id": "media456",
    "filename": "invoice.pdf",
    "mime_type": "application/pdf",
    "caption": "Payment invoice",
    "sha256": "def456..."
  }
}
```
**Stored as:**
- `content`: "[Document: invoice.pdf] - Payment invoice"
- `message_type`: "document"
- `metadata`: `{"media_id": "media456", "filename": "invoice.pdf", "mime_type": "application/pdf", ...}`

## Multi-Tenancy Enforcement

Every operation enforces tenant isolation:

1. **Tenant Mapping**: Business phone → tenant_id lookup
2. **Conversation Lookup**: Filtered by tenant_id + customer_phone
3. **Message Storage**: Validated against conversation's tenant_id
4. **Service Calls**: All service methods require tenant_id parameter

**Example:**
```python
# Business A: +111111111 → tenant_id_A
# Business B: +222222222 → tenant_id_B

# Message to +111111111 from customer +999999999
# → Maps to tenant_id_A
# → Creates/retrieves conversation for tenant_id_A + +999999999
# → Stores message linked to that conversation
# → Business B cannot access this data
```

## Security

### Signature Verification
WhatsApp signs every webhook with HMAC-SHA256:
```python
expected_signature = HMAC-SHA256(app_secret, request_body)
provided_signature = request.headers["X-Hub-Signature-256"]

if not constant_time_compare(expected_signature, provided_signature):
    raise 401 Unauthorized
```

### Why It's Important:
- Prevents spoofed webhooks from unauthorized sources
- Ensures webhooks actually come from WhatsApp
- Protects against replay attacks (with timestamp validation)
- Required for production deployment

### Configuration:
```env
# Get from Meta Developer Console → WhatsApp → Configuration
WHATSAPP_APP_SECRET=your_app_secret_here
```

## Error Handling

### Custom Exceptions

**`WebhookVerificationError`**
- Raised when signature verification fails
- HTTP 401 should be returned

**`WebhookParsingError`**
- Raised when webhook payload is malformed
- HTTP 400 should be returned

**`TenantMappingError`**
- Raised when business phone cannot be mapped to tenant
- Indicates business not configured for WhatsApp
- HTTP 404 or 400 should be returned

### Example Error Handling:
```python
try:
    result = await handler.process_incoming_message(webhook_data)
except TenantMappingError as e:
    logger.error(f"Business not found: {e}")
    return JSONResponse(
        status_code=404,
        content={"error": "Business not configured"}
    )
except WebhookParsingError as e:
    logger.error(f"Invalid webhook: {e}")
    return JSONResponse(
        status_code=400,
        content={"error": "Invalid webhook payload"}
    )
```

## Testing

### Unit Tests
Located in `tests/test_whatsapp_webhook_handler.py`

**Test Coverage:**
- Signature verification (valid, invalid, missing)
- Message parsing (text, image, document, audio, video, location)
- Tenant mapping (found, not found)
- Complete message processing workflow
- Event handling (messages, status updates, unknown)

**Run tests:**
```bash
pytest tests/test_whatsapp_webhook_handler.py -v
```

### Integration Testing
For webhook endpoint integration tests, see `tests/integration/test_whatsapp_webhook_endpoint.py` (Task 13.3)

## Configuration

### Required Environment Variables:

```env
# WhatsApp API Configuration
WHATSAPP_API_URL=https://graph.facebook.com/v18.0
WHATSAPP_APP_SECRET=your_app_secret_from_meta_console

# Database (for tenant mapping and message storage)
DATABASE_URL=postgresql+asyncpg://...
```

### Business Setup:
Each business must have:
- `whatsapp_phone_number`: Their WhatsApp Business number
- `whatsapp_business_account_id`: Meta Business Account ID
- `whatsapp_access_token`: WhatsApp API access token

## Production Considerations

### 1. Signature Verification
- **ALWAYS** verify signatures in production
- Use environment variable for `WHATSAPP_APP_SECRET`
- Never commit secrets to repository

### 2. Webhook Reliability
- WhatsApp expects 200 OK response within 20 seconds
- Consider background job queue for long-running processing
- Implement idempotency using `whatsapp_message_id`

### 3. Rate Limiting
- WhatsApp has rate limits per business
- Implement rate limiting per tenant_id
- Monitor webhook volume per business

### 4. Monitoring
- Log all signature verification failures
- Track message processing success/failure rates
- Alert on TenantMappingError (indicates misconfiguration)
- Monitor webhook latency

### 5. Media Handling
- Future enhancement: Download media files from WhatsApp
- Store media in object storage (S3)
- Generate presigned URLs for dashboard access

## Future Enhancements

1. **Media Download**: Download images/documents from WhatsApp API
2. **Message Status Tracking**: Store delivered/read/failed status
3. **Webhook Queue**: Redis/Celery for async processing
4. **Retry Logic**: Automatic retry for failed operations
5. **Duplicate Detection**: Advanced deduplication beyond message ID
6. **Webhook Validation**: Schema validation with Pydantic models

## References

- [WhatsApp Business Platform Documentation](https://developers.facebook.com/docs/whatsapp)
- [Webhook Integration Guide](https://developers.facebook.com/docs/whatsapp/webhooks)
- [Cloud API Reference](https://developers.facebook.com/docs/whatsapp/cloud-api/reference)
