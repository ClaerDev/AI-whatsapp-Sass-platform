# Design Document: AI Receptionist Platform

## Overview

The AI Receptionist Platform is a multi-tenant SaaS system built with a modern three-tier architecture. The system enables businesses to deploy AI-powered receptionists that communicate with customers primarily through WhatsApp, leveraging RAG-based knowledge retrieval, workflow-driven AI orchestration, and seamless integration with external services.

### Architecture Philosophy

- **Multi-tenancy first**: Complete data isolation at every layer using Tenant_ID
- **Service-oriented**: External APIs abstracted behind service layers
- **Async-first**: Non-blocking I/O for scalability
- **Workflow-driven AI**: LangGraph-based orchestration for complex interactions
- **Security by design**: Authentication, encryption, and audit logging throughout

### High-Level System Components

```mermaid
graph TB
    Customer[Customer WhatsApp]
    Dashboard[Next.js Dashboard]
    API[FastAPI Service]
    DB[(PostgreSQL + pgvector)]
    WhatsApp[WhatsApp Business API]
    Calendar[Google Calendar API]
    OpenAI[OpenAI API]
    
    Customer -->|Messages| WhatsApp
    WhatsApp -->|Webhooks| API
    Dashboard -->|REST API| API
    API -->|Queries| DB
    API -->|Send Messages| WhatsApp
    API -->|Manage Events| Calendar
    API -->|AI Inference| OpenAI
    
    subgraph "Backend Services"
        API
    end
    
    subgraph "External Services"
        WhatsApp
        Calendar
        OpenAI
    end
```

### Technology Stack

- **Frontend**: Next.js 14+ (App Router), React, TypeScript, Tailwind CSS, shadcn/ui
- **Backend**: Python 3.11+, FastAPI, SQLAlchemy, Pydantic
- **Database**: PostgreSQL 15+ with pgvector extension
- **AI**: OpenAI API, LangGraph for orchestration
- **External APIs**: WhatsApp Business Platform (Cloud API), Google Calendar API
- **Infrastructure**: Docker, AWS managed services
- **Monitoring**: Structured logging, Prometheus metrics, distributed tracing


## Architecture

### System Architecture Overview

The platform follows a three-tier architecture with clear separation of concerns:

1. **Presentation Layer**: Next.js Dashboard for Business Owners
2. **Application Layer**: FastAPI backend with service-oriented design
3. **Data Layer**: PostgreSQL with pgvector for relational and vector data

```mermaid
graph LR
    subgraph "Presentation Tier"
        WEB[Next.js Dashboard]
    end
    
    subgraph "Application Tier"
        ROUTER[API Routers]
        SERVICE[Service Layer]
        AGENT[AI Orchestrator]
    end
    
    subgraph "Data Tier"
        DB[(PostgreSQL)]
        VECTOR[(pgvector)]
    end
    
    WEB --> ROUTER
    ROUTER --> SERVICE
    SERVICE --> AGENT
    SERVICE --> DB
    AGENT --> VECTOR
```

### Multi-Tenancy Architecture

Every business is assigned a unique `tenant_id` (UUID) at creation. This ID is the cornerstone of data isolation:

**Enforcement Points:**

1. **Authentication Layer**: JWT tokens contain `tenant_id`
2. **API Layer**: All queries automatically include `tenant_id` filter
3. **Database Layer**: Row-level security policies enforce tenant isolation
4. **Vector Store**: Similarity searches filtered by `tenant_id` before ranking
5. **Service Layer**: All external service calls scoped to tenant

**Data Flow with Tenant Isolation:**

```mermaid
sequenceDiagram
    participant User
    participant API
    participant Service
    participant DB
    
    User->>API: Request with JWT
    API->>API: Extract tenant_id from JWT
    API->>Service: Call with tenant_id
    Service->>DB: Query WHERE tenant_id = ?
    DB->>Service: Tenant-filtered results
    Service->>API: Response
    API->>User: Response
```


### Three-Tier Pattern Implementation

**API Routers** (`app/api/v1/`)
- Handle HTTP requests/responses
- Validate input with Pydantic schemas
- Extract authentication context
- Minimal business logic

**Service Layer** (`app/services/`)
- Core business logic
- Orchestrate multiple data operations
- Call external services
- Transaction management
- Tenant-aware operations

**Data Access Layer** (`app/repositories/` or within services)
- Database queries
- ORM operations
- Always include `tenant_id` filter
- Connection pooling management

Example flow:
```
POST /api/v1/conversations
  ↓
conversation_router.create_conversation()
  ↓
conversation_service.create(tenant_id, customer_phone)
  ↓
db.query(Conversation).filter(tenant_id=tenant_id).add(...)
```


## Components and Interfaces

### Dashboard (Next.js Frontend)

**Purpose**: Web-based interface for Business Owners to manage their AI receptionist

**Key Pages:**
- `/login` - Authentication
- `/dashboard` - Overview with metrics
- `/conversations` - Real-time conversation monitoring
- `/leads` - Lead management and qualification
- `/appointments` - Calendar and booking management
- `/knowledge` - Document upload and management
- `/settings` - Business configuration and integrations

**Component Structure:**
```
apps/web/
├── app/
│   ├── (auth)/
│   │   ├── login/
│   │   └── register/
│   ├── (dashboard)/
│   │   ├── layout.tsx          # Protected layout with nav
│   │   ├── page.tsx            # Dashboard home
│   │   ├── conversations/
│   │   ├── leads/
│   │   ├── appointments/
│   │   ├── knowledge/
│   │   └── settings/
├── components/
│   ├── ui/                     # shadcn/ui components
│   ├── conversations/
│   ├── leads/
│   └── shared/
├── lib/
│   ├── api-client.ts          # API communication
│   ├── auth.ts                # NextAuth config
│   └── utils.ts
└── hooks/
    ├── useConversations.ts
    ├── useLeads.ts
    └── useAuth.ts
```

**API Communication:**
- Uses TanStack Query for data fetching
- HTTP client with interceptors for JWT injection
- Automatic retry and error handling
- Real-time updates via polling or WebSocket (future)


### API Service (FastAPI Backend)

**Purpose**: Core application server handling all business logic and orchestration

**Module Structure:**
```
apps/api/
├── app/
│   ├── main.py                    # FastAPI app initialization
│   ├── core/
│   │   ├── config.py              # Settings from environment
│   │   ├── security.py            # JWT, password hashing
│   │   └── deps.py                # Dependency injection
│   ├── db/
│   │   ├── session.py             # Database connection
│   │   └── base.py                # Base model
│   ├── models/                    # SQLAlchemy models
│   │   ├── business.py
│   │   ├── user.py
│   │   ├── conversation.py
│   │   ├── message.py
│   │   ├── lead.py
│   │   ├── appointment.py
│   │   ├── knowledge_document.py
│   │   └── vector_embedding.py
│   ├── schemas/                   # Pydantic schemas
│   │   ├── business.py
│   │   ├── conversation.py
│   │   ├── message.py
│   │   └── ...
│   ├── api/v1/                    # API routers
│   │   ├── auth.py
│   │   ├── businesses.py
│   │   ├── conversations.py
│   │   ├── messages.py
│   │   ├── leads.py
│   │   ├── appointments.py
│   │   ├── knowledge.py
│   │   └── webhooks.py            # WhatsApp webhooks
│   ├── services/
│   │   ├── conversation_service.py
│   │   ├── lead_service.py
│   │   ├── appointment_service.py
│   │   ├── knowledge_base/
│   │   │   ├── document_processor.py
│   │   │   ├── embedder.py
│   │   │   └── retriever.py
│   │   ├── whatsapp/
│   │   │   ├── client.py
│   │   │   ├── webhook_handler.py
│   │   │   └── message_sender.py
│   │   ├── calendar/
│   │   │   ├── google_client.py
│   │   │   └── availability.py
│   │   └── openai_client.py
│   ├── agents/                    # LangGraph workflows
│   │   ├── orchestrator.py
│   │   ├── workflows/
│   │   │   ├── question_answering.py
│   │   │   ├── lead_qualification.py
│   │   │   ├── appointment_booking.py
│   │   │   └── human_handover.py
│   │   └── state.py               # Conversation state
│   └── utils/
│       ├── logging.py
│       └── tracing.py
├── alembic/                       # Database migrations
└── tests/
```


### API Endpoints Specification

All endpoints under `/api/v1` namespace. Protected endpoints require JWT Bearer token.

**Authentication:**
- `POST /api/v1/auth/register` - Register new business
- `POST /api/v1/auth/login` - Login and get JWT token
- `POST /api/v1/auth/refresh` - Refresh JWT token
- `POST /api/v1/auth/logout` - Invalidate session

**Businesses:**
- `GET /api/v1/businesses/me` - Get current business profile
- `PUT /api/v1/businesses/me` - Update business settings
- `POST /api/v1/businesses/me/connect-whatsapp` - Connect WhatsApp Business Account
- `POST /api/v1/businesses/me/connect-calendar` - Initiate Google OAuth flow

**Conversations:**
- `GET /api/v1/conversations` - List conversations (paginated, filterable by status)
- `GET /api/v1/conversations/{id}` - Get conversation details
- `GET /api/v1/conversations/{id}/messages` - Get conversation messages
- `PUT /api/v1/conversations/{id}/status` - Update conversation status (e.g., escalate to human)
- `POST /api/v1/conversations/{id}/messages` - Send message as human

**Leads:**
- `GET /api/v1/leads` - List leads (paginated, filterable by qualification status)
- `GET /api/v1/leads/{id}` - Get lead details
- `PUT /api/v1/leads/{id}` - Update lead information
- `DELETE /api/v1/leads/{id}` - Delete lead

**Appointments:**
- `GET /api/v1/appointments` - List appointments (paginated, filterable by status/date)
- `GET /api/v1/appointments/{id}` - Get appointment details
- `PUT /api/v1/appointments/{id}` - Update appointment
- `DELETE /api/v1/appointments/{id}` - Cancel appointment

**Knowledge Base:**
- `GET /api/v1/knowledge/documents` - List documents
- `POST /api/v1/knowledge/documents` - Upload document
- `DELETE /api/v1/knowledge/documents/{id}` - Delete document
- `POST /api/v1/knowledge/search` - Test knowledge retrieval

**Webhooks (Unauthenticated but verified):**
- `POST /api/v1/webhooks/whatsapp` - Receive WhatsApp messages
- `GET /api/v1/webhooks/whatsapp` - WhatsApp webhook verification


## Data Models

### Database Schema Design

**Core Principles:**
- All business-specific tables include `tenant_id` foreign key
- Use UUIDs for primary keys to prevent enumeration attacks
- Timestamps (`created_at`, `updated_at`) on all tables
- Soft deletes where appropriate (`deleted_at`)
- Indexes on foreign keys and frequently queried columns

### Complete Schema

**businesses**
```sql
CREATE TABLE businesses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    whatsapp_phone_number VARCHAR(20) UNIQUE,
    whatsapp_business_account_id VARCHAR(255),
    whatsapp_access_token TEXT,
    calendar_provider VARCHAR(50),
    calendar_access_token TEXT,
    calendar_refresh_token TEXT,
    calendar_token_expiry TIMESTAMP,
    business_hours JSONB,
    ai_configuration JSONB,
    greeting_message TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_businesses_whatsapp_phone ON businesses(whatsapp_phone_number);
```

**users**
```sql
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    email VARCHAR(255) NOT NULL UNIQUE,
    hashed_password VARCHAR(255) NOT NULL,
    full_name VARCHAR(255),
    role VARCHAR(50) NOT NULL DEFAULT 'business_owner',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_users_tenant ON users(tenant_id);
CREATE INDEX idx_users_email ON users(email);
```


**conversations**
```sql
CREATE TABLE conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    customer_phone_number VARCHAR(20) NOT NULL,
    customer_name VARCHAR(255),
    status VARCHAR(50) NOT NULL DEFAULT 'active',
    last_message_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    archived_at TIMESTAMP
);

CREATE INDEX idx_conversations_tenant ON conversations(tenant_id);
CREATE INDEX idx_conversations_status ON conversations(status);
CREATE INDEX idx_conversations_customer_phone ON conversations(customer_phone_number);
CREATE UNIQUE INDEX idx_conversations_tenant_customer 
    ON conversations(tenant_id, customer_phone_number) 
    WHERE archived_at IS NULL;
```

**messages**
```sql
CREATE TABLE messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    sender_type VARCHAR(20) NOT NULL,
    content TEXT NOT NULL,
    message_type VARCHAR(50) DEFAULT 'text',
    metadata JSONB,
    whatsapp_message_id VARCHAR(255),
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_messages_conversation ON messages(conversation_id);
CREATE INDEX idx_messages_created_at ON messages(created_at);
```

**leads**
```sql
CREATE TABLE leads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
    customer_name VARCHAR(255),
    customer_phone VARCHAR(20) NOT NULL,
    customer_email VARCHAR(255),
    service_interest TEXT,
    qualification_status VARCHAR(50) DEFAULT 'new',
    notes TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_leads_tenant ON leads(tenant_id);
CREATE INDEX idx_leads_status ON leads(qualification_status);
CREATE UNIQUE INDEX idx_leads_tenant_phone 
    ON leads(tenant_id, customer_phone);
```


**appointments**
```sql
CREATE TABLE appointments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
    lead_id UUID REFERENCES leads(id) ON DELETE SET NULL,
    customer_name VARCHAR(255) NOT NULL,
    customer_phone VARCHAR(20) NOT NULL,
    customer_email VARCHAR(255),
    service_type VARCHAR(255),
    start_time TIMESTAMP NOT NULL,
    end_time TIMESTAMP NOT NULL,
    status VARCHAR(50) DEFAULT 'pending',
    calendar_event_id VARCHAR(255),
    notes TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_appointments_tenant ON appointments(tenant_id);
CREATE INDEX idx_appointments_status ON appointments(status);
CREATE INDEX idx_appointments_start_time ON appointments(start_time);
CREATE INDEX idx_appointments_calendar_event ON appointments(calendar_event_id);
```

**knowledge_documents**
```sql
CREATE TABLE knowledge_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL,
    content TEXT NOT NULL,
    file_type VARCHAR(50),
    file_size INTEGER,
    chunk_count INTEGER DEFAULT 0,
    processing_status VARCHAR(50) DEFAULT 'pending',
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_knowledge_docs_tenant ON knowledge_documents(tenant_id);
CREATE INDEX idx_knowledge_docs_status ON knowledge_documents(processing_status);
```

**vector_embeddings**
```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE vector_embeddings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    chunk_text TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    embedding vector(1536),
    metadata JSONB,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_vector_embeddings_tenant ON vector_embeddings(tenant_id);
CREATE INDEX idx_vector_embeddings_document ON vector_embeddings(document_id);
CREATE INDEX idx_vector_embeddings_embedding ON vector_embeddings 
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```


### Entity Relationships

```mermaid
erDiagram
    BUSINESSES ||--o{ USERS : has
    BUSINESSES ||--o{ CONVERSATIONS : owns
    BUSINESSES ||--o{ LEADS : owns
    BUSINESSES ||--o{ APPOINTMENTS : owns
    BUSINESSES ||--o{ KNOWLEDGE_DOCUMENTS : owns
    
    CONVERSATIONS ||--o{ MESSAGES : contains
    CONVERSATIONS ||--o| LEADS : generates
    CONVERSATIONS ||--o| APPOINTMENTS : schedules
    
    KNOWLEDGE_DOCUMENTS ||--o{ VECTOR_EMBEDDINGS : has
    
    BUSINESSES {
        uuid id PK
        string name
        string whatsapp_phone_number
        jsonb ai_configuration
        timestamp created_at
    }
    
    USERS {
        uuid id PK
        uuid tenant_id FK
        string email
        string role
        timestamp created_at
    }
    
    CONVERSATIONS {
        uuid id PK
        uuid tenant_id FK
        string customer_phone_number
        string status
        timestamp created_at
    }
    
    MESSAGES {
        uuid id PK
        uuid conversation_id FK
        string sender_type
        text content
        timestamp created_at
    }
    
    LEADS {
        uuid id PK
        uuid tenant_id FK
        uuid conversation_id FK
        string customer_phone
        string qualification_status
        timestamp created_at
    }
    
    APPOINTMENTS {
        uuid id PK
        uuid tenant_id FK
        uuid conversation_id FK
        timestamp start_time
        string status
        timestamp created_at
    }
    
    KNOWLEDGE_DOCUMENTS {
        uuid id PK
        uuid tenant_id FK
        string title
        text content
        timestamp created_at
    }
    
    VECTOR_EMBEDDINGS {
        uuid id PK
        uuid tenant_id FK
        uuid document_id FK
        text chunk_text
        vector embedding
        timestamp created_at
    }
```


### SQLAlchemy Models Example

```python
# app/models/conversation.py
from sqlalchemy import Column, String, DateTime, ForeignKey, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.base import Base
import uuid
from datetime import datetime

class Conversation(Base):
    __tablename__ = "conversations"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id"), nullable=False)
    customer_phone_number = Column(String(20), nullable=False)
    customer_name = Column(String(255))
    status = Column(String(50), nullable=False, default="active")
    last_message_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    archived_at = Column(DateTime)
    
    # Relationships
    business = relationship("Business", back_populates="conversations")
    messages = relationship("Message", back_populates="conversation", cascade="all, delete-orphan")
    leads = relationship("Lead", back_populates="conversation")
    appointments = relationship("Appointment", back_populates="conversation")
```


## AI Agent Orchestration

### LangGraph Architecture

The AI orchestration system uses LangGraph to define stateful workflows that handle complex multi-turn conversations. Each conversation maintains state across message exchanges.

**Core Concepts:**
- **State**: Conversation context, history, and collected information
- **Nodes**: Processing steps (retrieve knowledge, classify intent, generate response)
- **Edges**: Transitions between nodes based on conditions
- **Workflows**: Complete interaction patterns (Q&A, lead qualification, booking)

### Conversation State

```python
from typing import TypedDict, List, Optional
from langchain_core.messages import BaseMessage

class ConversationState(TypedDict):
    tenant_id: str
    conversation_id: str
    customer_phone: str
    messages: List[BaseMessage]
    current_intent: Optional[str]
    extracted_info: dict
    knowledge_context: List[str]
    requires_handover: bool
    workflow_type: str
```

### Agent Workflows

**1. Question Answering Workflow**

```mermaid
graph TD
    START[Customer Message] --> CLASSIFY[Classify Intent]
    CLASSIFY --> RETRIEVE[Retrieve Knowledge]
    RETRIEVE --> CHECK{Knowledge Found?}
    CHECK -->|Yes| GENERATE[Generate Answer]
    CHECK -->|No| FALLBACK[Fallback Response]
    GENERATE --> RESPOND[Send Response]
    FALLBACK --> ESCALATE{Should Escalate?}
    ESCALATE -->|Yes| HANDOVER[Human Handover]
    ESCALATE -->|No| RESPOND
    HANDOVER --> END
    RESPOND --> END
```

Implementation:
```python
# app/agents/workflows/question_answering.py
from langgraph.graph import StateGraph, END
from app.agents.state import ConversationState

def create_qa_workflow():
    workflow = StateGraph(ConversationState)
    
    workflow.add_node("classify_intent", classify_intent_node)
    workflow.add_node("retrieve_knowledge", retrieve_knowledge_node)
    workflow.add_node("generate_answer", generate_answer_node)
    workflow.add_node("fallback_response", fallback_response_node)
    workflow.add_node("send_response", send_response_node)
    
    workflow.set_entry_point("classify_intent")
    workflow.add_edge("classify_intent", "retrieve_knowledge")
    workflow.add_conditional_edges(
        "retrieve_knowledge",
        should_generate_answer,
        {
            "generate": "generate_answer",
            "fallback": "fallback_response"
        }
    )
    workflow.add_edge("generate_answer", "send_response")
    workflow.add_edge("fallback_response", "send_response")
    workflow.add_edge("send_response", END)
    
    return workflow.compile()
```


**2. Lead Qualification Workflow**

```mermaid
graph TD
    START[Customer Message] --> HAS_INFO{Has Complete Info?}
    HAS_INFO -->|No| ASK[Ask Next Question]
    HAS_INFO -->|Yes| QUALIFY[Qualify Lead]
    ASK --> EXTRACT[Extract Info from Response]
    EXTRACT --> SAVE[Save to Lead Record]
    SAVE --> HAS_INFO
    QUALIFY --> STORE[Store Qualified Lead]
    STORE --> RESPOND[Send Confirmation]
    RESPOND --> END
```

**3. Appointment Booking Workflow**

```mermaid
graph TD
    START[Booking Request] --> CHECK_AUTH[Check Calendar Connected]
    CHECK_AUTH -->|No| NOTIFY[Notify Setup Needed]
    CHECK_AUTH -->|Yes| COLLECT{Has DateTime?}
    COLLECT -->|No| ASK_TIME[Ask Preferred Time]
    COLLECT -->|Yes| CHECK_AVAIL[Check Availability]
    CHECK_AVAIL -->|Available| BOOK[Book Appointment]
    CHECK_AVAIL -->|Busy| SUGGEST[Suggest Alternatives]
    BOOK --> CONFIRM[Send Confirmation]
    SUGGEST --> ASK_TIME
    CONFIRM --> END
    NOTIFY --> END
```

**4. Human Handover Detection**

Triggers for handover:
- Explicit customer request ("I want to speak to someone")
- AI confidence below threshold (3 consecutive times)
- Query outside knowledge base scope
- Emotional distress detected
- Complex multi-step request

```python
def should_escalate_to_human(state: ConversationState) -> bool:
    """Determine if conversation should be escalated to human"""
    
    # Explicit request
    if any(keyword in state.messages[-1].content.lower() 
           for keyword in ["human", "person", "agent", "representative"]):
        return True
    
    # Low confidence threshold
    if state.get("consecutive_low_confidence", 0) >= 3:
        return True
    
    # No relevant knowledge found
    if not state.get("knowledge_context"):
        return True
    
    # Complex intent detected
    if state.get("current_intent") in ["complaint", "refund", "complex_issue"]:
        return True
    
    return False
```

