# =============================================================================
# AWS Secrets Manager
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# Secrets are provisioned here as named resources so that:
#   1. ECS task definitions can reference them by ARN (injected as env vars)
#   2. The IAM task role grants can be scoped to specific ARNs
#
# IMPORTANT: Only the DB credentials secret is populated automatically from
# the `random_password` resource. All other secrets contain placeholder values
# that MUST be updated manually before the first deployment:
#
#   aws secretsmanager put-secret-value \
#     --secret-id <secret-name> \
#     --secret-string '{"value":"<actual-secret>"}'

# ---------------------------------------------------------------------------
# Database Credentials (auto-populated)
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "db_credentials" {
  name                    = "${local.name_prefix}/db-credentials"
  description             = "RDS PostgreSQL master credentials"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-db-credentials"
  }
}

resource "aws_secretsmanager_secret_version" "db_credentials" {
  secret_id = aws_secretsmanager_secret.db_credentials.id

  secret_string = jsonencode({
    username = var.db_username
    password = random_password.db.result
    host     = aws_db_instance.main.address
    port     = aws_db_instance.main.port
    dbname   = aws_db_instance.main.db_name
    # Full connection URL for convenience (used directly by SQLAlchemy)
    database_url = "postgresql+asyncpg://${var.db_username}:${random_password.db.result}@${aws_db_instance.main.address}:${aws_db_instance.main.port}/${aws_db_instance.main.db_name}"
  })
}

# ---------------------------------------------------------------------------
# App Secret Key (for JWT signing)
# POPULATE MANUALLY: generate with `openssl rand -hex 32`
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "secret_key" {
  name                    = "${local.name_prefix}/secret-key"
  description             = "JWT signing secret key — POPULATE MANUALLY before first deploy"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-secret-key"
  }
}

resource "aws_secretsmanager_secret_version" "secret_key" {
  secret_id     = aws_secretsmanager_secret.secret_key.id
  secret_string = jsonencode({ value = "REPLACE_ME_generate_with_openssl_rand_-hex_32" })

  # Prevent Terraform from reverting manual changes to this secret
  lifecycle {
    ignore_changes = [secret_string]
  }
}

# ---------------------------------------------------------------------------
# OpenAI API Key
# POPULATE MANUALLY: https://platform.openai.com/api-keys
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "openai_api_key" {
  name                    = "${local.name_prefix}/openai-api-key"
  description             = "OpenAI API key — POPULATE MANUALLY before first deploy"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-openai-api-key"
  }
}

resource "aws_secretsmanager_secret_version" "openai_api_key" {
  secret_id     = aws_secretsmanager_secret.openai_api_key.id
  secret_string = jsonencode({ value = "REPLACE_ME" })

  lifecycle {
    ignore_changes = [secret_string]
  }
}

# ---------------------------------------------------------------------------
# WhatsApp App Secret
# POPULATE MANUALLY: from Meta Developer Portal
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "whatsapp_app_secret" {
  name                    = "${local.name_prefix}/whatsapp-app-secret"
  description             = "WhatsApp Business Platform app secret — POPULATE MANUALLY"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-whatsapp-app-secret"
  }
}

resource "aws_secretsmanager_secret_version" "whatsapp_app_secret" {
  secret_id     = aws_secretsmanager_secret.whatsapp_app_secret.id
  secret_string = jsonencode({ value = "REPLACE_ME" })

  lifecycle {
    ignore_changes = [secret_string]
  }
}

# ---------------------------------------------------------------------------
# WhatsApp Webhook Verify Token
# POPULATE MANUALLY: any random string you configure in the Meta Portal
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "whatsapp_webhook_verify_token" {
  name                    = "${local.name_prefix}/whatsapp-webhook-verify-token"
  description             = "WhatsApp webhook verification token — POPULATE MANUALLY"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-whatsapp-webhook-verify-token"
  }
}

resource "aws_secretsmanager_secret_version" "whatsapp_webhook_verify_token" {
  secret_id     = aws_secretsmanager_secret.whatsapp_webhook_verify_token.id
  secret_string = jsonencode({ value = "REPLACE_ME" })

  lifecycle {
    ignore_changes = [secret_string]
  }
}

# ---------------------------------------------------------------------------
# Google OAuth Credentials
# POPULATE MANUALLY: from Google Cloud Console OAuth 2.0 Client
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "google_client_id" {
  name                    = "${local.name_prefix}/google-client-id"
  description             = "Google OAuth 2.0 client ID — POPULATE MANUALLY"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-google-client-id"
  }
}

resource "aws_secretsmanager_secret_version" "google_client_id" {
  secret_id     = aws_secretsmanager_secret.google_client_id.id
  secret_string = jsonencode({ value = "REPLACE_ME" })

  lifecycle {
    ignore_changes = [secret_string]
  }
}

resource "aws_secretsmanager_secret" "google_client_secret" {
  name                    = "${local.name_prefix}/google-client-secret"
  description             = "Google OAuth 2.0 client secret — POPULATE MANUALLY"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-google-client-secret"
  }
}

resource "aws_secretsmanager_secret_version" "google_client_secret" {
  secret_id     = aws_secretsmanager_secret.google_client_secret.id
  secret_string = jsonencode({ value = "REPLACE_ME" })

  lifecycle {
    ignore_changes = [secret_string]
  }
}

# ---------------------------------------------------------------------------
# Redis URL (auto-populated from ElastiCache endpoint)
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "redis_url" {
  name                    = "${local.name_prefix}/redis-url"
  description             = "Redis connection URL for ARQ and caching"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-redis-url"
  }
}

resource "aws_secretsmanager_secret_version" "redis_url" {
  secret_id = aws_secretsmanager_secret.redis_url.id

  # TLS is enabled on the ElastiCache cluster, so use rediss:// (TLS scheme)
  secret_string = jsonencode({
    value = "rediss://${aws_elasticache_replication_group.main.primary_endpoint_address}:6379"
  })
}

# ---------------------------------------------------------------------------
# NextAuth Secret (for the Next.js frontend)
# POPULATE MANUALLY: generate with `openssl rand -hex 32`
# ---------------------------------------------------------------------------

resource "aws_secretsmanager_secret" "nextauth_secret" {
  name                    = "${local.name_prefix}/nextauth-secret"
  description             = "NextAuth.js session secret — POPULATE MANUALLY"
  recovery_window_in_days = 7

  tags = {
    Name = "${local.name_prefix}-nextauth-secret"
  }
}

resource "aws_secretsmanager_secret_version" "nextauth_secret" {
  secret_id     = aws_secretsmanager_secret.nextauth_secret.id
  secret_string = jsonencode({ value = "REPLACE_ME_generate_with_openssl_rand_-hex_32" })

  lifecycle {
    ignore_changes = [secret_string]
  }
}
