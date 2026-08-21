# Implementation Plan: AI Receptionist Platform Architecture

## Overview

This implementation plan breaks down the AI Receptionist Platform into discrete, actionable coding tasks. The system follows a three-tier architecture with Next.js frontend, FastAPI backend, and PostgreSQL database with pgvector extension. Each task builds incrementally toward a fully functional multi-tenant SaaS platform supporting WhatsApp communication, AI orchestration, RAG-based knowledge retrieval, and calendar integration.

## Tasks

- [x] 1. Initialize project structure and development environment
  - Create monorepo structure with apps/web (Next.js), apps/api (FastAPI), and infra directories
  - Set up Docker Compose with PostgreSQL 15+, pgvector extension, and development containers
  - Configure environment variable templates (.env.example) for both frontend and backend
  - Initialize Python project with pyproject.toml and Next.js project with TypeScript
  - Set up pre-commit hooks and code formatting (Black, Ruff, Prettier, ESLint)
  - _Requirements: 2.1, 10.1, 10.2, 10.3_

- [x] 1.1 Write integration tests for development environment setup
  - Test Docker Compose brings up all services
  - Test database connectivity and pgvector extension availability
  - _Requirements: 20.2_

- [x] 2. Implement database schema and migrations
  - [x] 2.1 Create SQLAlchemy base configuration and database session management
    - Implement database connection with async SQLAlchemy
    - Configure connection pooling with appropriate settings
    - Create base model class with common fields (id, created_at, updated_at)
    - _Requirements: 2.3, 3.1, 9.7_
  
  - [x] 2.2 Define all SQLAlchemy models for core tables
    - Create models for: businesses, users, conversations, messages, leads, appointments, knowledge_documents, vector_embeddings
    - Implement proper foreign key relationships and cascade rules
    - Add indexes on tenant_id, foreign keys, and frequently queried columns
    - Configure pgvector vector type for embeddings table
    - _Requirements: 3.2, 3.3, 3.4, 3.5_
  
  - [x] 2.3 Create Alembic migrations for initial schema
    - Initialize Alembic with async support
    - Generate initial migration with all tables, indexes, and constraints
    - Add migration for enabling pgvector extension
    - Test migration up and down operations
    - _Requirements: 3.7_
  
  - [x] 2.4 Write property tests for multi-tenancy data isolation
    - **Property 1: Tenant isolation in queries**
    - **Validates: Requirements 1.1, 1.2, 20.3**
    - Generate arbitrary tenant_id and verify queries never return cross-tenant data

- [x] 3. Checkpoint - Database foundation complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Implement authentication and authorization system
  - [x] 4.1 Create JWT authentication infrastructure
    - Implement JWT token generation with tenant_id in payload
    - Implement JWT verification and token refresh logic
    - Create password hashing utilities using bcrypt
    - Implement OAuth2 password bearer dependency for FastAPI
    - _Requirements: 8.1, 8.2, 8.3, 8.6_
  
  - [x] 4.2 Create Pydantic schemas for authentication
    - Define schemas for: UserCreate, UserLogin, Token, TokenRefresh, UserResponse
    - Add validation rules for email format, password strength
    - _Requirements: 9.3_
  
  - [x] 4.3 Implement authentication API endpoints
    - Create POST /api/v1/auth/register endpoint with business and user creation
    - Create POST /api/v1/auth/login endpoint returning JWT with tenant_id
    - Create POST /api/v1/auth/refresh endpoint for token renewal
    - Implement tenant_id extraction dependency for protected routes
    - _Requirements: 8.4, 8.5_
  
  - [x] 4.4 Write unit tests for authentication flows
    - Test user registration, login, token refresh, and invalid credentials
    - Test tenant_id binding and extraction from JWT
    - _Requirements: 20.1_

- [x] 5. Implement business configuration management
  - [x] 5.1 Create business service layer
    - Implement business profile retrieval filtered by tenant_id
    - Implement business settings update with validation
    - Create encrypted storage for OAuth tokens using AES-256
    - _Requirements: 17.1, 17.2, 8.7_
  
  - [x] 5.2 Create business API endpoints
    - Create GET /api/v1/businesses/me endpoint
    - Create PUT /api/v1/businesses/me endpoint
    - Add Pydantic schemas for BusinessResponse and BusinessUpdate
    - _Requirements: 17.3, 17.6_
  
  - [x] 5.3 Write unit tests for business configuration
    - Test profile retrieval, settings update, and validation
    - _Requirements: 20.1_

- [x] 6. Implement knowledge base document processing
  - [x] 6.1 Create document processor service
    - Implement document upload handler supporting text files and PDFs
    - Create text chunking logic with configurable chunk size and overlap
    - Implement document parsing for different file types
    - Store document metadata in knowledge_documents table
    - _Requirements: 5.1, 19.2_
  
  - [x] 6.2 Implement embedding generation service
    - Create OpenAI API client abstraction for embeddings
    - Implement batch embedding generation for document chunks
    - Store embeddings in vector_embeddings table with tenant_id
    - Handle embedding failures with retry logic
    - _Requirements: 5.2, 19.3_
  
  - [x] 6.3 Create knowledge base API endpoints
    - Create POST /api/v1/knowledge/documents endpoint for upload
    - Create GET /api/v1/knowledge/documents endpoint for listing
    - Create DELETE /api/v1/knowledge/documents/{id} endpoint
    - Implement asynchronous background job for embedding generation
    - _Requirements: 19.1, 19.4_
  
  - [x] 6.4 Write unit tests for document processing
    - Test chunking logic, file parsing, and error handling
    - Mock OpenAI API calls
    - _Requirements: 20.4_

- [x] 7. Checkpoint - Knowledge base ingestion complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Implement RAG retrieval system
  - [x] 8.1 Create vector similarity search service
    - Implement pgvector cosine similarity search with tenant_id filtering
    - Add configurable top-K and similarity threshold parameters
    - Return ranked results with similarity scores
    - _Requirements: 5.3, 5.4, 5.5_
  
  - [x] 8.2 Create knowledge retrieval API and integration
    - Create POST /api/v1/knowledge/search endpoint for testing
    - Implement retrieval formatting for AI context injection
    - Handle empty result sets gracefully
    - _Requirements: 5.6, 5.7_
  
  - [x] 8.3 Write property tests for RAG tenant isolation
    - **Property 2: Vector search tenant filtering**
    - **Validates: Requirements 1.3, 1.4, 20.5**
    - Generate arbitrary tenant_id and queries, verify results never cross tenant boundaries
  
  - [x] 8.4 Write property tests for embedding round-trip consistency
    - **Property 3: Embedding storage and retrieval consistency**
    - **Validates: Requirements 5.1, 5.2, 20.6**
    - Generate arbitrary text chunks, verify stored embeddings match retrieval

- [x] 9. Implement conversation and message management
  - [x] 9.1 Create conversation service layer
    - Implement conversation creation with tenant_id and customer phone
    - Implement conversation retrieval with status filtering
    - Implement conversation status updates (active, waiting_for_human, resolved, archived)
    - Prevent duplicate active conversations per customer and tenant
    - _Requirements: 12.1, 12.4, 12.5_
  
  - [x] 9.2 Create message service layer
    - Implement message creation linked to conversations
    - Implement message retrieval ordered chronologically
    - Store message metadata (sender_type, message_type, whatsapp_message_id)
    - _Requirements: 12.2, 12.3_
  
  - [x] 9.3 Create conversation and message API endpoints
    - Create GET /api/v1/conversations endpoint with pagination and filtering
    - Create GET /api/v1/conversations/{id} endpoint
    - Create GET /api/v1/conversations/{id}/messages endpoint
    - Create PUT /api/v1/conversations/{id}/status endpoint
    - Create POST /api/v1/conversations/{id}/messages endpoint for human responses
    - Add appropriate Pydantic schemas for all endpoints
    - _Requirements: 12.7_
  
  - [x] 9.4 Write unit tests for conversation management
    - Test conversation creation, status updates, duplicate prevention
    - Test message ordering and retrieval
    - _Requirements: 20.2_

- [x] 10. Implement lead management system
  - [x] 10.1 Create lead service layer
    - Implement lead creation with tenant_id and conversation reference
    - Implement lead update with duplicate phone number prevention
    - Add lead retrieval with filtering by qualification status
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5_
  
  - [x] 10.2 Create lead API endpoints
    - Create GET /api/v1/leads endpoint with pagination and filtering
    - Create GET /api/v1/leads/{id} endpoint
    - Create PUT /api/v1/leads/{id} endpoint
    - Create DELETE /api/v1/leads/{id} endpoint
    - Add Pydantic schemas for LeadResponse, LeadCreate, LeadUpdate
    - _Requirements: 13.6, 13.7_
  
  - [x] 10.3 Write unit tests for lead management
    - Test lead creation, updates, duplicate prevention, filtering
    - _Requirements: 20.1_

- [x] 11. Implement appointment management system
  - [x] 11.1 Create appointment service layer
    - Implement appointment creation with tenant_id, conversation, and lead references
    - Implement appointment status management (pending, confirmed, completed, canceled, rescheduled)
    - Add appointment retrieval with filtering by status and date range
    - Validate appointment times against business hours
    - _Requirements: 18.1, 18.2, 18.3, 18.5_
  
  - [x] 11.2 Create appointment API endpoints
    - Create GET /api/v1/appointments endpoint with pagination and filtering
    - Create GET /api/v1/appointments/{id} endpoint
    - Create PUT /api/v1/appointments/{id} endpoint
    - Create DELETE /api/v1/appointments/{id} endpoint for cancellation
    - Add Pydantic schemas for AppointmentResponse, AppointmentCreate, AppointmentUpdate
    - _Requirements: 18.6, 18.7_
  
  - [x] 11.3 Write unit tests for appointment management
    - Test appointment creation, status transitions, time validation, filtering
    - _Requirements: 20.2_

- [x] 12. Checkpoint - Core data management complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 13. Implement WhatsApp Business Platform integration
  - [x] 13.1 Create WhatsApp API client service
    - Implement httpx-based async client for WhatsApp Cloud API
    - Create message sending methods for text, images, and documents
    - Implement timeout handling and error response parsing
    - Add tenant-specific phone number and access token retrieval
    - _Requirements: 6.1, 6.4, 9.5, 9.6_
  
  - [x] 13.2 Create WhatsApp webhook handler
    - Implement webhook signature verification for security
    - Parse incoming message payloads and extract message data
    - Map incoming phone numbers to tenant_id based on business configuration
    - Create or retrieve conversation for incoming messages
    - Store incoming messages in database
    - _Requirements: 6.2, 6.3, 1.6, 6.7_
  
  - [x] 13.3 Create WhatsApp webhook endpoint
    - Create POST /api/v1/webhooks/whatsapp for message reception
    - Create GET /api/v1/webhooks/whatsapp for webhook verification
    - Implement async message processing to avoid webhook timeouts
    - _Requirements: 6.5_
  
  - [x] 13.4 Write integration tests for WhatsApp service
    - Mock WhatsApp API responses
    - Test message sending, webhook verification, signature validation
    - _Requirements: 20.4_

- [x] 14. Implement Google Calendar integration
  - [x] 14.1 Create Google Calendar API client service
    - Implement OAuth2 flow for Google Calendar authorization
    - Create calendar availability checking method
    - Implement event creation with confirmation
    - Implement event cancellation method
    - Store and manage OAuth tokens with automatic refresh
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6_
  
  - [x] 14.2 Create calendar connection endpoints
    - Create POST /api/v1/businesses/me/connect-calendar endpoint to initiate OAuth
    - Create callback endpoint to handle OAuth redirect and store tokens
    - Integrate calendar operations with appointment service
    - Handle calendar API failures with structured errors
    - _Requirements: 7.7, 18.4_
  
  - [x] 14.3 Write integration tests for calendar service
    - Mock Google Calendar API responses
    - Test availability checking, event creation, cancellation, token refresh
    - _Requirements: 20.4_

- [x] 15. Implement AI orchestration with LangGraph
  - [x] 15.1 Create conversation state management
    - Define ConversationState TypedDict with all required fields
    - Implement state persistence and retrieval across message exchanges
    - Create state initialization from database conversation history
    - _Requirements: 4.4_
  
  - [x] 15.2 Create OpenAI API client service
    - Implement async OpenAI client with API key management
    - Create chat completion methods with streaming support
    - Implement error handling and retry logic
    - Add token usage tracking per tenant
    - _Requirements: 4.5, 11.3_
  
  - [x] 15.3 Implement question answering workflow with LangGraph
    - Create workflow nodes: classify_intent, retrieve_knowledge, generate_answer, fallback_response, send_response
    - Define workflow edges and conditional transitions
    - Integrate knowledge base retrieval into workflow
    - Compile and test workflow execution
    - _Requirements: 4.1, 4.2, 4.6_
  
  - [x] 15.4 Implement lead qualification workflow
    - Create workflow for collecting customer information progressively
    - Define required fields: name, email, service interest
    - Implement information extraction from responses
    - Create lead record upon completion
    - _Requirements: 4.2_
  
  - [x] 15.5 Implement appointment booking workflow
    - Create workflow for collecting date/time preferences
    - Integrate calendar availability checking
    - Implement appointment creation upon confirmation
    - Handle booking conflicts and suggest alternatives
    - _Requirements: 4.2, 4.7_
  
  - [x] 15.6 Create AI orchestrator entry point
    - Implement workflow router based on conversation context and intent
    - Create main orchestration loop for incoming messages
    - Integrate all workflows with unified state management
    - Connect orchestrator to WhatsApp webhook handler
    - _Requirements: 4.3_
  
  - [x] 15.7 Write unit tests for AI workflows
    - Mock OpenAI API responses
    - Test each workflow with sample conversations
    - Test workflow routing and state transitions
    - _Requirements: 20.4_

- [x] 16. Checkpoint - AI orchestration complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 17. Implement human handover detection and management
  - [x] 17.1 Create handover detection logic
    - Implement explicit customer request detection (keywords: human, person, agent)
    - Create confidence tracking for consecutive AI failures
    - Implement out-of-scope query detection based on empty knowledge retrieval
    - Add complex intent detection for escalation triggers
    - _Requirements: 14.1, 14.2_
  
  - [x] 17.2 Integrate handover into workflows
    - Add handover detection to all workflow nodes
    - Update conversation status to waiting_for_human when triggered
    - Send handover message to customer explaining human will respond
    - Implement conversation resolution and return to AI handling
    - _Requirements: 14.3, 14.4, 14.5, 14.6_
  
  - [x] 17.3 Add handover metrics tracking
    - Track handover rate, response time, and resolution time per tenant
    - Store metrics in database or time-series store
    - Expose metrics through monitoring endpoints
    - _Requirements: 14.7_
  
  - [x] 17.4 Write unit tests for handover detection
    - Test all handover trigger conditions
    - Test conversation status transitions
    - _Requirements: 20.1_

- [x] 18. Implement API request validation and error handling
  - [x] 18.1 Create comprehensive Pydantic schemas
    - Define request and response schemas for all endpoints
    - Add field validators for email, phone numbers, dates
    - Implement custom validation for business hours and AI configuration
    - _Requirements: 9.3_
  
  - [x] 18.2 Implement standardized error responses
    - Create error response schema with status code, error code, and message
    - Implement global exception handlers for FastAPI
    - Add validation error formatting
    - Return appropriate HTTP status codes for different error types
    - _Requirements: 9.4_
  
  - [x] 18.3 Add timeout and retry handling
    - Implement timeout configuration for all external service calls
    - Add exponential backoff retry logic for transient failures
    - Log all timeout and retry events
    - _Requirements: 9.6, 19.4_

- [x] 19. Implement frontend Next.js dashboard foundation
  - [x] 19.1 Set up Next.js project structure
    - Initialize Next.js 14+ with App Router and TypeScript
    - Configure Tailwind CSS and shadcn/ui component library
    - Set up route structure: (auth) and (dashboard) groups
    - Create protected layout with authentication check
    - _Requirements: 2.1_
  
  - [x] 19.2 Create API client and authentication utilities
    - Implement httpx-based API client with JWT interceptor
    - Configure NextAuth.js or similar for session management
    - Create useAuth hook for authentication state
    - Implement automatic token refresh
    - _Requirements: 2.2, 8.1, 8.2_
  
  - [x] 19.3 Implement authentication pages
    - Create /login page with email/password form
    - Create /register page for new business signup
    - Add form validation and error display
    - Redirect authenticated users to dashboard
    - _Requirements: 8.3_
  
  - [x] 19.4 Write integration tests for authentication flow
    - Test login, registration, token storage, and protected route access
    - _Requirements: 20.2_

- [x] 20. Implement dashboard conversation monitoring UI
  - [x] 20.1 Create conversations list page
    - Implement /dashboard/conversations page with TanStack Query
    - Display conversations with status badges, customer info, and timestamps
    - Add filtering by status and search by customer
    - Implement pagination controls
    - _Requirements: 12.7_
  
  - [x] 20.2 Create conversation detail view
    - Implement /dashboard/conversations/[id] page
    - Display full message history with sender indicators
    - Add real-time polling or WebSocket for message updates
    - Show conversation metadata and status controls
    - _Requirements: 12.3_
  
  - [x] 20.3 Add human response interface
    - Create message input form for Business Owners to respond
    - Implement conversation status update controls (resolve, escalate)
    - Add message sending with optimistic UI updates
    - _Requirements: 14.5, 14.6_

- [x] 21. Implement dashboard lead management UI
  - [x] 21.1 Create leads list page
    - Implement /dashboard/leads page with TanStack Query
    - Display leads with qualification status, contact info, and timestamps
    - Add filtering by status and date range
    - Implement search and pagination
    - _Requirements: 13.6_
  
  - [x] 21.2 Create lead detail and edit view
    - Implement lead detail modal or page
    - Add form for editing lead information
    - Implement lead status update controls
    - Link to related conversation and appointments
    - _Requirements: 13.7_

- [x] 22. Implement dashboard appointment management UI
  - [x] 22.1 Create appointments list page
    - Implement /dashboard/appointments page with calendar view
    - Display appointments with status, customer, and time
    - Add filtering by status and date range
    - Implement day/week/month view toggles
    - _Requirements: 18.6_
  
  - [x] 22.2 Create appointment detail and management view
    - Implement appointment detail modal
    - Add controls for confirming, rescheduling, and canceling
    - Display customer information and service details
    - Link to related conversation and lead
    - _Requirements: 18.7_

- [x] 23. Implement dashboard knowledge base management UI
  - [x] 23.1 Create knowledge base page
    - Implement /dashboard/knowledge page
    - Display uploaded documents with title, status, and upload date
    - Add document upload interface with drag-and-drop
    - Show processing status for pending embeddings
    - Implement document deletion with confirmation
    - _Requirements: 17.2_
  
  - [x] 23.2 Add knowledge search testing interface
    - Create search input to test knowledge retrieval
    - Display retrieved chunks with similarity scores
    - Help Business Owners validate their knowledge base
    - _Requirements: 5.5_

- [x] 24. Implement dashboard settings and configuration UI
  - [x] 24.1 Create business settings page
    - Implement /dashboard/settings page
    - Add form for business profile (name, phone, greeting message)
    - Add business hours configuration interface
    - Implement AI configuration controls (temperature, response length, formality)
    - _Requirements: 17.1, 17.2, 17.5, 17.6_
  
  - [x] 24.2 Add external service connection UI
    - Create WhatsApp connection interface with instructions
    - Implement Google Calendar OAuth flow with connect button
    - Display connection status for each service
    - _Requirements: 17.7_

- [x] 25. Checkpoint - Core dashboard UI complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 26. Implement observability and monitoring infrastructure
  - [x] 26.1 Set up structured logging
    - Implement correlation ID generation for all requests
    - Configure structured JSON logging with appropriate log levels
    - Add context fields: tenant_id, user_id, endpoint, duration
    - Log all AI interactions with prompts and responses
    - _Requirements: 11.1, 11.2_
  
  - [x] 26.2 Implement metrics collection
    - Create Prometheus metrics for request latency, error rates, and AI token usage
    - Add business metrics: active conversations, leads, appointments per tenant
    - Expose /metrics endpoint for Prometheus scraping
    - _Requirements: 11.3_
  
  - [x] 26.3 Add distributed tracing
    - Implement OpenTelemetry for distributed tracing
    - Add trace context propagation across service calls
    - Instrument key operations: API requests, database queries, external API calls
    - _Requirements: 11.5_
  
  - [x] 26.4 Implement health check endpoints
    - Create /health endpoint for container orchestration
    - Add /health/ready endpoint checking database and external service connectivity
    - Implement graceful shutdown handling
    - _Requirements: 10.7_
  
  - [x] 26.5 Write tests for logging and monitoring
    - Test correlation ID propagation
    - Test metrics collection and exposure
    - _Requirements: 20.1_

- [x] 27. Implement security hardening
  - [x] 27.1 Add input validation and sanitization
    - Implement SQL injection prevention through parameterized queries
    - Add XSS protection in API responses
    - Validate all user inputs against expected patterns
    - Implement rate limiting per tenant and IP
    - _Requirements: 16.3, 15.6_
  
  - [x] 27.2 Implement data encryption
    - Configure TLS 1.2+ for all API endpoints
    - Implement AES-256 encryption for sensitive fields (OAuth tokens, API keys)
    - Enable PostgreSQL encryption at rest
    - _Requirements: 16.1, 16.2_
  
  - [x] 27.3 Add CORS and security headers
    - Configure CORS policies for frontend dashboard origin
    - Add security headers: HSTS, X-Content-Type-Options, X-Frame-Options
    - Implement CSP headers for frontend
    - _Requirements: 16.4_
  
  - [x] 27.4 Implement audit logging
    - Log all data access and modification operations
    - Store audit logs with timestamp, user, tenant_id, action, and resource
    - Implement audit log retention policy
    - _Requirements: 16.6_
  
  - [x] 27.5 Write security integration tests
    - Test authentication bypass attempts
    - Test cross-tenant access prevention
    - Test input validation and injection prevention
    - _Requirements: 20.3_

- [x] 28. Implement background job processing system
  - [x] 28.1 Set up task queue infrastructure
    - Choose and configure task queue system (Celery, ARQ, or similar)
    - Configure Redis or message broker for queue backend
    - Implement worker process for background job execution
    - _Requirements: 19.1, 19.3_
  
  - [x] 28.2 Create background jobs
    - Implement document embedding job with progress tracking
    - Create appointment reminder job with scheduling
    - Implement conversation archival job for idle conversations
    - Add retry logic with exponential backoff
    - _Requirements: 19.2, 19.4, 12.6_
  
  - [x] 28.3 Add job monitoring and status tracking
    - Store job status in database or cache
    - Expose job status through API endpoints
    - Display job progress in dashboard UI
    - Log permanent job failures for admin notification
    - _Requirements: 19.5, 19.6_
  
  - [x] 28.4 Write integration tests for background jobs
    - Test job execution, retry logic, and failure handling
    - Test job queue integration
    - _Requirements: 20.2_

- [x] 29. Implement performance optimizations
  - [x] 29.1 Add caching layer
    - Implement Redis cache for business configuration
    - Cache frequently accessed data with appropriate TTLs
    - Add cache invalidation on configuration updates
    - _Requirements: 15.3_
  
  - [x] 29.2 Optimize database queries
    - Add database indexes identified through query analysis
    - Implement query result pagination for all list endpoints
    - Use select_related and joinedload for related data
    - Optimize vector search with appropriate pgvector index (HNSW or IVFFlat)
    - _Requirements: 15.2, 15.5_
  
  - [x] 29.3 Implement concurrent request handling
    - Ensure all I/O operations use async/await patterns
    - Configure appropriate database connection pool size
    - Implement request timeout middleware
    - _Requirements: 15.1, 15.4_
  
  - [x] 29.4 Write performance tests
    - Test API latency under load
    - Test concurrent conversation processing
    - Measure P95 latency for key endpoints
    - _Requirements: 15.7_

- [x] 30. Checkpoint - Production readiness features complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 31. Create deployment configurations
  - [x] 31.1 Create production Docker configurations
    - Write optimized Dockerfiles for frontend and backend
    - Create multi-stage builds to minimize image size
    - Configure proper health checks in Docker Compose
    - _Requirements: 10.1_
  
  - [x] 31.2 Create AWS deployment infrastructure
    - Write infrastructure-as-code for AWS deployment (CloudFormation or Terraform)
    - Configure managed PostgreSQL (RDS) with pgvector
    - Set up container orchestration (ECS or EKS)
    - Configure load balancers and auto-scaling
    - _Requirements: 10.3, 10.5, 10.6_
  
  - [x] 31.3 Configure production environment variables
    - Create production environment variable templates
    - Document all required configuration values
    - Implement secrets management for sensitive values
    - _Requirements: 10.4_

- [x] 32. Create comprehensive documentation
  - [x] 32.1 Write API documentation
    - Generate OpenAPI/Swagger documentation from FastAPI
    - Add endpoint descriptions, request/response examples
    - Document authentication and authorization requirements
    - _Requirements: 9.1_
  
  - [x] 32.2 Create deployment guide
    - Document local development setup steps
    - Write production deployment instructions
    - Create troubleshooting guide
    - _Requirements: 10.2, 10.3_
  
  - [x] 32.3 Write business owner user guide
    - Document dashboard features and workflows
    - Create guide for connecting WhatsApp and Calendar
    - Explain knowledge base management
    - _Requirements: 17.2, 17.7_

- [x] 33. Run comprehensive test suite and final validation
- [x] 33.1 Execute all unit and integration tests
    - Run complete test suite with coverage reporting
    - Verify minimum 80% code coverage achieved
    - Fix any failing tests
    - _Requirements: 20.1, 20.2_
  
  - [x] 33.2 Perform end-to-end testing
    - Test complete user journeys: registration, configuration, conversation handling
    - Test WhatsApp message flow with test account
    - Test appointment booking with test calendar
    - Validate multi-tenancy isolation with multiple test businesses
    - _Requirements: 20.3, 20.4_
  
  - [x] 33.3 Conduct security review
    - Review authentication and authorization implementation
    - Verify input validation and sanitization
    - Test cross-tenant access prevention
    - Review secrets management and encryption
    - _Requirements: 16.1, 16.2, 16.3, 16.4_

- [x] 34. Final checkpoint - System ready for deployment
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional test-related sub-tasks that can be skipped for faster MVP delivery
- Each task references specific requirements from requirements.md for traceability
- The system uses Python/FastAPI for backend and TypeScript/Next.js for frontend as specified in the design
- Property-based tests validate critical invariants: multi-tenancy isolation, RAG tenant filtering, and embedding consistency
- Checkpoints ensure incremental validation at logical breakpoints
- All external services (OpenAI, WhatsApp, Google Calendar) are abstracted behind service layers
- Multi-tenancy enforcement is validated at multiple layers: authentication, service, and database
- Background job processing enables async document embedding and reminder scheduling
- Observability infrastructure provides comprehensive monitoring, logging, and tracing
- Security hardening includes encryption, input validation, audit logging, and rate limiting
- The implementation plan builds incrementally from foundation (database, auth) through core features (AI, integrations) to production readiness (monitoring, deployment)

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2"] },
    { "id": 3, "tasks": ["2.3", "2.4"] },
    { "id": 4, "tasks": ["4.1", "4.2"] },
    { "id": 5, "tasks": ["4.3", "4.4", "5.1"] },
    { "id": 6, "tasks": ["5.2", "5.3"] },
    { "id": 7, "tasks": ["6.1"] },
    { "id": 8, "tasks": ["6.2"] },
    { "id": 9, "tasks": ["6.3", "6.4"] },
    { "id": 10, "tasks": ["8.1"] },
    { "id": 11, "tasks": ["8.2", "8.3", "8.4"] },
    { "id": 12, "tasks": ["9.1", "9.2"] },
    { "id": 13, "tasks": ["9.3", "9.4"] },
    { "id": 14, "tasks": ["10.1"] },
    { "id": 15, "tasks": ["10.2", "10.3"] },
    { "id": 16, "tasks": ["11.1"] },
    { "id": 17, "tasks": ["11.2", "11.3"] },
    { "id": 18, "tasks": ["13.1"] },
    { "id": 19, "tasks": ["13.2"] },
    { "id": 20, "tasks": ["13.3", "13.4"] },
    { "id": 21, "tasks": ["14.1"] },
    { "id": 22, "tasks": ["14.2", "14.3"] },
    { "id": 23, "tasks": ["15.1", "15.2"] },
    { "id": 24, "tasks": ["15.3", "15.4", "15.5"] },
    { "id": 25, "tasks": ["15.6", "15.7"] },
    { "id": 26, "tasks": ["17.1"] },
    { "id": 27, "tasks": ["17.2"] },
    { "id": 28, "tasks": ["17.3", "17.4"] },
    { "id": 29, "tasks": ["18.1", "18.2", "18.3"] },
    { "id": 30, "tasks": ["19.1"] },
    { "id": 31, "tasks": ["19.2"] },
    { "id": 32, "tasks": ["19.3", "19.4"] },
    { "id": 33, "tasks": ["20.1", "21.1", "22.1", "23.1"] },
    { "id": 34, "tasks": ["20.2", "21.2", "22.2", "23.2"] },
    { "id": 35, "tasks": ["20.3", "24.1"] },
    { "id": 36, "tasks": ["24.2"] },
    { "id": 37, "tasks": ["26.1", "26.2", "26.3", "26.4"] },
    { "id": 38, "tasks": ["26.5"] },
    { "id": 39, "tasks": ["27.1", "27.2", "27.3", "27.4"] },
    { "id": 40, "tasks": ["27.5"] },
    { "id": 41, "tasks": ["28.1"] },
    { "id": 42, "tasks": ["28.2"] },
    { "id": 43, "tasks": ["28.3", "28.4"] },
    { "id": 44, "tasks": ["29.1", "29.2", "29.3"] },
    { "id": 45, "tasks": ["29.4"] },
    { "id": 46, "tasks": ["31.1", "31.2", "31.3"] },
    { "id": 47, "tasks": ["32.1", "32.2", "32.3"] },
    { "id": 48, "tasks": ["33.1"] },
    { "id": 49, "tasks": ["33.2", "33.3"] }
  ]
}
```
