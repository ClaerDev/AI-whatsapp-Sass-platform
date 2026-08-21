# AI Receptionist Platform — API Reference

**Version:** 0.1.0  
**Base URL:** `http://localhost:8000/api/v1` (local development)  
**Interactive docs:** `/docs` (Swagger UI) · `/redoc` (ReDoc)  
**OpenAPI schema:** `/openapi.json`

---

## Overview

The AI Receptionist Platform API is a multi-tenant RESTful API built with FastAPI. It powers the Business Dashboard and the AI receptionist backend. Every request is scoped to a single business (tenant) through JWT-based authentication.

### Standard Error Envelope

All errors return a consistent JSON structure regardless of the error source:

```json
{
  "status_code": 404,
  "error_code": "not_found",
  "message": "Conversation not found",
  "details": null
}
```

Validation errors include per-field details:

```json
{
  "status_code": 422,
  "error_code": "validation_error",
  "message": "Request validation failed",
  "details": [
    {
      "field": "body.email",
      "message": "value is not a valid email address",
      "invalid_value": "not-an-email"
    }
  ]
}
```

---

## Authentication

### Overview

The API uses **JWT Bearer tokens** for authentication. All protected endpoints require the token in the `Authorization` header:

```
Authorization: Bearer <access_token>
```

The JWT payload contains:

| Claim | Description |
|-------|-------------|
| `sub` | User UUID |
| `tenant_id` | Business UUID — scopes all requests to this tenant |
| `email` | User email |
| `role` | User role (`business_owner`) |

### Authentication Flow

```
1. POST /api/v1/auth/register    → Create business + user → access_token + refresh_token
   OR
   POST /api/v1/auth/login       → Authenticate → access_token + refresh_token

2. Use access_token in Authorization: Bearer <token> header

3. When access_token expires (default: 30 min):
   POST /api/v1/auth/refresh     → New access_token + refresh_token
```

### Endpoints

#### `POST /auth/register` — Register a new business

Creates a tenant (business) and owner user account in one request.

**Request body:**

```json
{
  "business_name": "Sunshine Dental Clinic",
  "email": "owner@sunshine-dental.com",
  "password": "SecurePass123",
  "full_name": "Jane Smith"
}
```

**Password requirements:** minimum 8 characters, at least one uppercase letter, one lowercase letter, one digit.

**Response `201`:**

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer",
  "expires_in": 1800,
  "user": {
    "id": "123e4567-e89b-12d3-a456-426614174000",
    "email": "owner@sunshine-dental.com",
    "full_name": "Jane Smith",
    "role": "business_owner",
    "is_active": true,
    "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
    "created_at": "2024-01-15T09:00:00Z"
  },
  "business_id": "223e4567-e89b-12d3-a456-426614174001",
  "business_name": "Sunshine Dental Clinic"
}
```

#### `POST /auth/login` — Login

**Request body:**

```json
{
  "email": "owner@sunshine-dental.com",
  "password": "SecurePass123"
}
```

**Response `200`:** same structure as register (without `business_id` / `business_name`).

**Error responses:** `401 Unauthorized` for wrong credentials, `403 Forbidden` for inactive account.

#### `POST /auth/refresh` — Refresh access token

**Request body:**

```json
{
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
}
```

**Response `200`:** new token pair (same structure as login).

---

## Business Configuration

All endpoints require authentication. Operations are automatically scoped to the authenticated tenant.

### `GET /businesses/me`

Return the current business profile including connection status for WhatsApp and Google Calendar. OAuth tokens are **never** returned in responses.

**Response `200`:**

```json
{
  "id": "223e4567-e89b-12d3-a456-426614174001",
  "name": "Sunshine Dental Clinic",
  "whatsapp_phone_number": "+1234567890",
  "whatsapp_business_account_id": "1234567890",
  "whatsapp_connected": true,
  "calendar_provider": "google",
  "calendar_connected": true,
  "business_hours": {
    "monday": {"open": "09:00", "close": "17:00", "is_closed": false},
    "timezone": "America/Chicago"
  },
  "ai_configuration": {
    "temperature": 0.7,
    "formality": "professional",
    "max_response_length": 500
  },
  "greeting_message": "Welcome to Sunshine Dental! How can we help you today?",
  "created_at": "2024-01-15T09:00:00Z",
  "updated_at": "2024-06-01T14:30:00Z"
}
```

### `PUT /businesses/me`

Update the business profile. All fields are optional.

**Request body:**

```json
{
  "name": "Sunshine Dental Clinic",
  "greeting_message": "Welcome! How can we help you today?",
  "business_hours": {
    "monday": {"open": "09:00", "close": "17:00", "is_closed": false},
    "saturday": {"open": "10:00", "close": "14:00", "is_closed": false},
    "sunday": {"open": "00:00", "close": "23:59", "is_closed": true},
    "timezone": "America/Chicago"
  },
  "ai_configuration": {
    "temperature": 0.6,
    "formality": "professional",
    "max_response_length": 400
  }
}
```

**AI configuration fields:**

| Field | Type | Range | Description |
|-------|------|-------|-------------|
| `temperature` | float | 0.0–2.0 | Creativity level (0 = deterministic) |
| `max_response_length` | int | 50–2000 | Maximum response tokens |
| `formality` | string | casual/professional/formal | Response tone |
| `response_style` | string | max 500 chars | Additional style instructions |

### `POST /businesses/me/connect-whatsapp`

Store WhatsApp Business Platform credentials (AES-256 encrypted at rest).

```json
{
  "phone_number": "+1234567890",
  "business_account_id": "1234567890",
  "access_token": "EAAxxxxxxx"
}
```

### `GET /businesses/me/calendar/authorize`

Redirect to Google OAuth consent screen. Use this to start the calendar connection flow from the dashboard.

### `GET /businesses/me/calendar/callback`

Called automatically by Google after OAuth authorization. Exchanges the code for tokens and stores them encrypted.

---

## Conversations

### `GET /conversations`

List conversations ordered by last message time (most recent first).

**Query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `status` | string | Filter: `active`, `waiting_for_human`, `resolved`, `archived` |
| `limit` | int | Page size (1–100, default 50) |
| `offset` | int | Pagination offset (default 0) |

**Response `200`:**

```json
{
  "conversations": [
    {
      "id": "aaa00000-e89b-12d3-a456-426614174000",
      "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
      "customer_phone_number": "+1987654321",
      "customer_name": "Alice Johnson",
      "status": "waiting_for_human",
      "last_message_at": "2024-06-15T10:30:00Z",
      "created_at": "2024-06-15T10:00:00Z",
      "updated_at": "2024-06-15T10:30:00Z"
    }
  ],
  "total": 42,
  "limit": 50,
  "offset": 0
}
```

### `GET /conversations/{conversation_id}`

Return full details for a single conversation.

### `GET /conversations/{conversation_id}/messages`

Return conversation messages in chronological order (oldest first).

**Sender types:**

| Value | Description |
|-------|-------------|
| `customer` | Message from the WhatsApp customer |
| `ai` | AI-generated response |
| `human` | Response from the business owner via dashboard |

### `PUT /conversations/{conversation_id}/status`

Update conversation status. 

**Request body:**

```json
{ "status": "resolved" }
```

**Valid status values:** `active`, `waiting_for_human`, `resolved`, `archived`

### `POST /conversations/{conversation_id}/messages`

Send a human response into a conversation.

```json
{
  "content": "Hi, I've checked our schedule and have availability Thursday at 2 PM.",
  "message_type": "text"
}
```

---

## Leads

### `GET /leads`

List leads ordered by creation date (newest first).

**Query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `qualification_status` | string | Filter: `new`, `qualified`, `contacted`, `converted`, `lost` |
| `search` | string | Search by name, phone, or email |
| `limit` | int | Page size (1–100, default 50) |
| `offset` | int | Pagination offset |

### `GET /leads/{lead_id}`

Return a single lead by ID.

### `POST /leads`

Create a lead. If a lead with the same phone number exists, updates it instead (upsert).

```json
{
  "customer_phone": "+1987654321",
  "customer_name": "Alice Johnson",
  "customer_email": "alice@example.com",
  "service_interest": "Teeth whitening consultation",
  "qualification_status": "new",
  "notes": "Interested in next month"
}
```

### `PUT /leads/{lead_id}`

Update lead information. All fields optional.

```json
{
  "qualification_status": "qualified",
  "notes": "Called back, very interested. Scheduled appointment."
}
```

### `DELETE /leads/{lead_id}`

Permanently delete a lead. Returns `204 No Content`.

---

## Appointments

### `GET /appointments`

List appointments ordered by start time (upcoming first).

**Query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `status` | string | Filter: `pending`, `confirmed`, `completed`, `canceled`, `rescheduled` |
| `start_date` | datetime | ISO 8601 — appointments starting after this date |
| `end_date` | datetime | ISO 8601 — appointments starting before this date |
| `limit` | int | Page size (1–100, default 50) |
| `offset` | int | Pagination offset |

### `GET /appointments/{appointment_id}`

Return a single appointment by ID.

### `POST /appointments`

Create an appointment.

```json
{
  "customer_name": "Alice Johnson",
  "customer_phone": "+1987654321",
  "customer_email": "alice@example.com",
  "service_type": "Teeth whitening consultation",
  "start_time": "2024-07-01T14:00:00Z",
  "end_time": "2024-07-01T15:00:00Z",
  "status": "pending",
  "conversation_id": "aaa00000-e89b-12d3-a456-426614174000",
  "notes": "First visit"
}
```

**Validation:** `start_time` must be before `end_time` and not in the past. Must fall within configured business hours.

### `PUT /appointments/{appointment_id}`

Update an appointment. All fields optional.

### `DELETE /appointments/{appointment_id}`

Permanently delete an appointment. Returns `204 No Content`. To retain history, prefer setting `status: canceled` via `PUT`.

### `GET /appointments/availability/check`

Check Google Calendar availability for a time slot.

**Query parameters:** `start_time` and `end_time` (ISO 8601, required)

**Response `200`:**

```json
{
  "available": true,
  "start_time": "2024-07-01T14:00:00Z",
  "end_time": "2024-07-01T15:00:00Z"
}
```

---

## Knowledge Base

### `POST /knowledge/documents`

Upload a knowledge base document (`multipart/form-data`).

**Form fields:**

| Field | Required | Description |
|-------|----------|-------------|
| `file` | yes | Document file (`.txt` or `.pdf`) |
| `title` | no | Display title (defaults to filename) |

**Response `201`:**

```json
{
  "id": "doc00000-e89b-12d3-a456-426614174000",
  "title": "Service Menu 2024",
  "processing_status": "pending",
  "message": "Document uploaded successfully. Embeddings are being generated in the background."
}
```

After upload, poll `GET /jobs/document/{document_id}` for embedding progress.

### `GET /knowledge/documents`

List documents with processing status.

**Query parameters:** `page` (default 1), `page_size` (default 50, max 100)

### `DELETE /knowledge/documents/{document_id}`

Delete a document and all its embeddings (cascade).

### `POST /knowledge/search`

Test RAG retrieval — search the knowledge base with vector similarity.

**Request body:**

```json
{
  "query": "What teeth whitening options do you offer?",
  "top_k": 5,
  "similarity_threshold": 0.7
}
```

**Response `200`:**

```json
{
  "query": "What teeth whitening options do you offer?",
  "total_results": 1,
  "results": [
    {
      "chunk_text": "Teeth whitening: in-office Zoom whitening ($299), take-home kit ($149).",
      "similarity_score": 0.92,
      "document_title": "Service Menu 2024",
      "document_id": "doc00000-e89b-12d3-a456-426614174000",
      "chunk_index": 3,
      "metadata": {}
    }
  ],
  "formatted_context": "From 'Service Menu 2024':\nTeeth whitening: in-office Zoom whitening..."
}
```

---

## Background Jobs

### `GET /jobs/document/{document_id}`

Poll the embedding job status for a knowledge document.

**Response `200`:**

```json
{
  "job_id": "doc00000-e89b-12d3-a456-426614174000",
  "status": "complete",
  "function": "generate_embeddings",
  "enqueue_time": "2024-06-01T09:00:00Z",
  "start_time": "2024-06-01T09:00:01Z",
  "finish_time": "2024-06-01T09:01:30Z",
  "result": null,
  "error": null
}
```

**Status values:** `queued`, `in_progress`, `complete`, `failed`, `not_found`

### `GET /jobs/{job_id}`

Poll any background job by ARQ job ID.

---

## Handover Metrics

### `GET /handover-metrics`

Aggregate handover statistics for the authenticated business.

**Query parameters:** `since` and `until` (ISO 8601, optional)

**Response `200`:**

```json
{
  "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
  "total_conversations": 150,
  "total_handovers": 12,
  "handover_rate": 0.08,
  "avg_response_seconds": 187.5,
  "avg_resolution_seconds": 3420.0,
  "trigger_breakdown": {
    "explicit_request": 5,
    "low_confidence": 4,
    "out_of_scope": 3
  }
}
```

### `GET /handover-metrics/events`

List individual handover events with lifecycle timestamps.

---

## Webhooks

These endpoints are **unauthenticated** and are called directly by the WhatsApp Business Platform.

### `GET /webhooks/whatsapp`

Webhook verification endpoint called by Meta during webhook setup.

**Required query parameters:** `hub.mode`, `hub.verify_token`, `hub.challenge`

Echoes back `hub.challenge` if the verify token matches `WHATSAPP_WEBHOOK_VERIFY_TOKEN`.

### `POST /webhooks/whatsapp`

Receives incoming WhatsApp messages and status updates.

**Security:** Every request is verified against the `X-Hub-Signature-256` HMAC-SHA256 header using `WHATSAPP_APP_SECRET`.

Always returns `200 OK` to prevent WhatsApp retries. Non-critical errors are included as warnings:

```json
{ "status": "ok", "warning": "business_not_configured" }
```

---

## Health Checks

### `GET /health`

Liveness probe — returns `200 OK` immediately without external I/O. Used by Docker/Kubernetes liveness checks.

```json
{
  "status": "alive",
  "app": "AI Receptionist Platform",
  "version": "0.1.0",
  "environment": "production",
  "uptime_seconds": 3600.0
}
```

### `GET /health/ready`

Readiness probe — checks database connectivity and pgvector extension availability. Returns `200 OK` when all checks pass, `503 Service Unavailable` otherwise.

```json
{
  "status": "ready",
  "checks": {
    "database": {"status": "ok", "latency_ms": 2.1},
    "pgvector": {"status": "ok", "latency_ms": 1.8}
  }
}
```

---

## Audit Logs

### `GET /audit-logs`

Return paginated audit log entries for the authenticated business. Records all mutating operations (POST, PUT, PATCH, DELETE) with timestamp, user, resource, and action.

---

## Pagination

All list endpoints use **limit/offset pagination** (except `/knowledge/documents` which uses `page`/`page_size`):

| Parameter | Default | Maximum | Description |
|-----------|---------|---------|-------------|
| `limit` | 50 | 100 | Items per page |
| `offset` | 0 | — | Number of items to skip |

The response always includes a `total` field for building page controls.

---

## Rate Limiting

Requests are rate-limited per IP address. When the limit is exceeded:

- **HTTP status:** `429 Too Many Requests`
- **Error code:** `rate_limit_exceeded`

---

## Multi-Tenancy

Every API request is **strictly scoped to the authenticated business**. The `tenant_id` from the JWT token is automatically applied to all database queries — it is not possible to access another business's data through the API. This is enforced at the authentication, service, and database layers.

---

## Development Setup

Start the API server locally:

```bash
cd apps/api
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Then open:
- **Swagger UI:** http://localhost:8000/docs
- **ReDoc:** http://localhost:8000/redoc
- **OpenAPI JSON:** http://localhost:8000/openapi.json
