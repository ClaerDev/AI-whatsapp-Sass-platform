# Project Structure

## Recommended High-Level Structure

ai-receptionist-platform/
├── apps/
│   ├── web/                    # Next.js Business Dashboard
│   └── api/                    # FastAPI Backend
├── packages/                   # Shared packages (optional)
├── services/                   # Optional microservices later
├── infra/                      # Docker, Terraform, deployment configs
├── docs/                       # Documentation
├── .kiro/                      # Kiro specs and steering
│   ├── steering/
│   └── specs/
├── docker-compose.yml
└── README.md

## Backend Structure (apps/api)

apps/api/
├── app/
│   ├── main.py
│   ├── core/                   # Config, security, settings
│   ├── db/                     # Database models & session
│   ├── models/                 # SQLAlchemy / SQLModel models
│   ├── schemas/                # Pydantic schemas
│   ├── api/                    # API routers
│   │   ├── v1/
│   │   │   ├── auth.py
│   │   │   ├── businesses.py
│   │   │   ├── conversations.py
│   │   │   ├── leads.py
│   │   │   ├── appointments.py
│   │   │   └── ...
│   ├── services/               # Business logic
│   │   ├── ai_agent/
│   │   ├── knowledge_base/
│   │   ├── whatsapp/
│   │   ├── calendar/
│   │   └── ...
│   ├── agents/                 # AI agent workflows
│   └── utils/
├── alembic/
├── tests/
└── requirements.txt / pyproject.toml

## Frontend Structure (apps/web)

## Key Architectural Rules
- Every business must have completely isolated data (multi-tenancy)
- AI agent must always retrieve knowledge only from the correct business knowledge base
- WhatsApp conversations must be linked to the correct business
- Prefer service layer pattern (routers → services → repositories)
- Keep AI orchestration logic separate from regular API logic
- All external APIs (OpenAI, WhatsApp, Google Calendar) must be abstracted behind services

## Naming Conventions
- Use snake_case for Python
- Use camelCase / PascalCase for TypeScript/React
- Use clear, descriptive names
- Prefer explicit over clever code