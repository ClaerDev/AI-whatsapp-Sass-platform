"""API v1 router initialization"""

from fastapi import APIRouter
from app.api.v1 import (
    audit_logs,
    auth,
    businesses,
    conversations,
    handover_metrics,
    health,
    jobs,
    knowledge,
    leads,
    appointments,
    webhooks,
)

api_router = APIRouter()

# Include authentication routes
api_router.include_router(auth.router, prefix="/auth", tags=["authentication"])

# Include business configuration routes
api_router.include_router(businesses.router)

# Include conversation management routes
api_router.include_router(conversations.router)

# Include knowledge base routes
api_router.include_router(knowledge.router)

# Include background job status routes
api_router.include_router(jobs.router)

# Include lead management routes
api_router.include_router(leads.router)

# Include appointment management routes
api_router.include_router(appointments.router)

# Include handover metrics routes
api_router.include_router(handover_metrics.router)

# Include audit log routes
api_router.include_router(audit_logs.router)

# Include health check routes (unauthenticated — used by container orchestration)
api_router.include_router(health.router)

# Include webhook routes (unauthenticated but signature-verified)
api_router.include_router(webhooks.router)
