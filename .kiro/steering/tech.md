# Technology Stack

## Core Technology Decisions

| Area              | Technology                                      | Notes |
|-------------------|--------------------------------------------------|-------|
| Frontend          | React + Next.js (App Router) + TypeScript        | Preferred UI framework |
| Backend           | Python + FastAPI                                 | Async preferred |
| AI / Agent        | OpenAI API + Agent/Workflow architecture         | LangGraph or equivalent recommended |
| Database          | PostgreSQL                                       | Primary database |
| Knowledge Base    | RAG + Vector Search                              | pgvector or dedicated vector DB |
| Messaging         | WhatsApp Business Platform (Cloud API)           | Official Meta API |
| Calendar          | Google Calendar API                              | Or alternative booking provider |
| Infrastructure    | AWS / managed cloud services                     | Prefer managed services |
| Deployment        | Docker + Cloud deployment                        | Docker Compose for local development |
| Monitoring        | Application + AI Observability                   | Logs, metrics, tracing |

## Recommended Libraries

### Backend
- FastAPI
- SQLAlchemy / SQLModel
- Alembic
- Pydantic
- python-dotenv
- httpx
- openai
- langchain / langgraph (for agent orchestration)
- python-multipart

### Frontend
- Next.js (App Router)
- TypeScript
- Tailwind CSS
- shadcn/ui (or similar)
- TanStack Query
- Zustand (optional)
- NextAuth.js or equivalent for authentication

### Knowledge Base & AI
- pgvector (if using PostgreSQL for vectors)
- Or external vector database (Qdrant, Weaviate, Pinecone, etc.)

## Architecture Principles
- Strong multi-tenancy (complete data isolation per business)
- Clear separation of concerns:
  - Frontend Dashboard (Next.js)
  - Backend API (FastAPI)
  - AI Agent / Orchestration layer
  - Knowledge Base service
- All external integrations (WhatsApp, Google Calendar, OpenAI) must go through dedicated service layers
- Prefer async Python
- Keep the system modular so each milestone can be built independently

## Development Environment
- Node.js 20+
- Python 3.11+
- Docker & Docker Compose
- PostgreSQL 15+

## Notes for Kiro
- Always follow the technologies listed above.
- Do not introduce major new frameworks unless explicitly requested.
- Prefer clean, modular, and production-oriented code.