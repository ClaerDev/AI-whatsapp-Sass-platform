"""Application configuration"""

from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List


class Settings(BaseSettings):
    """Application settings from environment variables"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    APP_NAME: str = "AI Receptionist Platform"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = True
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist"
    DATABASE_POOL_SIZE: int = 20
    DATABASE_MAX_OVERFLOW: int = 10

    # Security
    SECRET_KEY: str = "dev-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # CORS — comma-separated list of allowed origins, e.g.
    # ALLOWED_ORIGINS=https://app.example.com,https://dashboard.example.com
    # Falls back to localhost origins for local development.
    CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:3001"]
    ALLOWED_ORIGINS: List[str] = ["http://localhost:3000", "http://localhost:3001"]

    # OpenAI
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4-turbo-preview"
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"

    # WhatsApp
    WHATSAPP_API_URL: str = "https://graph.facebook.com/v18.0"
    WHATSAPP_WEBHOOK_VERIFY_TOKEN: str = ""
    WHATSAPP_APP_SECRET: str = ""

    # Google Calendar
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/v1/businesses/me/calendar/callback"

    # Vector Search
    VECTOR_DIMENSION: int = 1536
    VECTOR_SIMILARITY_THRESHOLD: float = 0.7
    VECTOR_TOP_K: int = 5

    # AI Agent
    AI_TEMPERATURE: float = 0.7
    AI_MAX_TOKENS: int = 1000
    AI_HANDOVER_CONFIDENCE_THRESHOLD: float = 0.6

    # Audit Logging
    AUDIT_LOG_RETENTION_DAYS: int = 90  # Entries older than this are eligible for deletion

    # Redis / Task Queue (Requirements: 19.1, 19.3)
    REDIS_URL: str = "redis://localhost:6379"
    # Cache TTL settings (Requirements: 15.3)
    CACHE_BUSINESS_CONFIG_TTL: int = 300  # 5 minutes
    CACHE_WHATSAPP_PHONE_TENANT_TTL: int = 600  # 10 minutes
    # Maximum number of retry attempts for failed background jobs before
    # they are considered permanently failed.
    JOB_MAX_RETRIES: int = 3
    # Base delay in seconds used for exponential backoff between retries.
    # Actual delay = JOB_RETRY_DELAY_SECONDS * (2 ** attempt).
    JOB_RETRY_DELAY_SECONDS: int = 60
    # Conversations idle for this many hours without a new message will be
    # eligible for the archival background job.
    CONVERSATION_IDLE_TIMEOUT_HOURS: int = 24
    # How many hours before an appointment to send the reminder notification.
    APPOINTMENT_REMINDER_HOURS_BEFORE: int = 24

    # Rate Limiting
    RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_PER_HOUR: int = 1000

    # File Upload
    MAX_UPLOAD_SIZE_MB: int = 10
    ALLOWED_DOCUMENT_TYPES: List[str] = ["pdf", "txt", "docx", "md"]

    # Per-request processing timeout (Requirements: 15.1, 15.4)
    # Controls the maximum wall-clock budget (in seconds) allowed for a single
    # HTTP request to complete end-to-end.  Requests that exceed this limit
    # receive a 503 response.  Set to 0 to disable enforcement (e.g. local
    # development or integration tests that exercise slow paths).
    # This is separate from external-service timeouts (ServiceTimeouts in
    # app.utils.retry), which govern individual outbound calls to OpenAI,
    # WhatsApp, and Google Calendar.
    REQUEST_TIMEOUT_SECONDS: int = 60

    # Security — TLS / HTTPS enforcement (Requirement 16.1)
    # Set FORCE_HTTPS=True in production to redirect all HTTP to HTTPS and
    # inject HSTS headers.  Leave False for local development.
    FORCE_HTTPS: bool = False

    # Encryption (Requirement 16.2)
    # ENCRYPTION_KEY_ITERATIONS controls PBKDF2 iteration count for deriving
    # the AES encryption key from SECRET_KEY.  Higher = more CPU per encrypt/
    # decrypt call but harder to brute-force.  100 000 is the NIST minimum.
    ENCRYPTION_KEY_ITERATIONS: int = 100_000


settings = Settings()
