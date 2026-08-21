"""Pydantic schemas for API request/response validation.

All public schema classes are re-exported here so callers can import from
``app.schemas`` without knowing which sub-module each class lives in.
"""

from app.schemas.errors import (
    ErrorResponse,
    ValidationErrorDetail,
)

from app.schemas.auth import (
    UserCreate,
    UserLogin,
    Token,
    TokenRefresh,
    UserResponse,
    LoginResponse,
    RegisterResponse,
)

from app.schemas.business import (
    BusinessHoursDay,
    BusinessHours,
    AIConfiguration,
    BusinessResponse,
    BusinessUpdate,
    WhatsAppConnectionUpdate,
    CalendarConnectionUpdate,
)

from app.schemas.conversation import (
    MessageResponse,
    MessageListResponse,
    HumanMessageCreate,
    ConversationResponse,
    ConversationListResponse,
    ConversationStatusUpdate,
)

from app.schemas.lead import (
    LeadCreate,
    LeadUpdate,
    LeadResponse,
    LeadListResponse,
)

from app.schemas.appointment import (
    AppointmentCreate,
    AppointmentUpdate,
    AppointmentResponse,
    AppointmentListResponse,
)

from app.schemas.knowledge import (
    KnowledgeDocumentResponse,
    KnowledgeDocumentListResponse,
    DocumentUploadResponse,
    DocumentDeleteResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    SearchResultItem,
)

from app.schemas.handover_metrics import (
    HandoverMetricResponse,
    TenantHandoverMetricsResponse,
    HandoverMetricsListResponse,
)

from app.schemas.webhook import (
    WhatsAppWebhookPayload,
    WhatsAppVerificationRequest,
    WhatsAppMessage,
    WhatsAppContact,
    WhatsAppEntry,
    WhatsAppValue,
    WhatsAppChange,
    WhatsAppTextMessage,
    WhatsAppMediaMessage,
)

__all__ = [
    # Errors
    "ErrorResponse",
    "ValidationErrorDetail",
    # Auth
    "UserCreate",
    "UserLogin",
    "Token",
    "TokenRefresh",
    "UserResponse",
    "LoginResponse",
    "RegisterResponse",
    # Business
    "BusinessHoursDay",
    "BusinessHours",
    "AIConfiguration",
    "BusinessResponse",
    "BusinessUpdate",
    "WhatsAppConnectionUpdate",
    "CalendarConnectionUpdate",
    # Conversation
    "MessageResponse",
    "MessageListResponse",
    "HumanMessageCreate",
    "ConversationResponse",
    "ConversationListResponse",
    "ConversationStatusUpdate",
    # Lead
    "LeadCreate",
    "LeadUpdate",
    "LeadResponse",
    "LeadListResponse",
    # Appointment
    "AppointmentCreate",
    "AppointmentUpdate",
    "AppointmentResponse",
    "AppointmentListResponse",
    # Knowledge
    "KnowledgeDocumentResponse",
    "KnowledgeDocumentListResponse",
    "DocumentUploadResponse",
    "DocumentDeleteResponse",
    "KnowledgeSearchRequest",
    "KnowledgeSearchResponse",
    "SearchResultItem",
    # Handover metrics
    "HandoverMetricResponse",
    "TenantHandoverMetricsResponse",
    "HandoverMetricsListResponse",
    # Webhook
    "WhatsAppWebhookPayload",
    "WhatsAppVerificationRequest",
    "WhatsAppMessage",
    "WhatsAppContact",
    "WhatsAppEntry",
    "WhatsAppValue",
    "WhatsAppChange",
    "WhatsAppTextMessage",
    "WhatsAppMediaMessage",
]
