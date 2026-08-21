# Secrets Management Guide

## Overview

The platform uses a two-tier approach to secrets management:

- **Local development**: Secrets are stored in `.env` files on disk. These files are never committed to version control. Each developer copies the relevant `.env.example` template and fills in values manually.
- **Production (AWS)**: Secrets are stored in AWS Secrets Manager. ECS task definitions reference Secrets Manager ARNs directly in their `secrets:` block, so values are injected as environment variables at container startup — no secrets ever touch the filesystem or container image layers.

This means the application code reads the same environment variable names in both environments. The only difference is where those values come from.

---

## Secret Inventory

| Secret Name                  | Description                                      | Where Used         | Dev Storage         | Prod Storage                    |
|------------------------------|--------------------------------------------------|--------------------|---------------------|---------------------------------|
| `SECRET_KEY`                 | JWT signing key and AES encryption key           | API (auth, crypto) | `.env` file         | AWS Secrets Manager             |
| `DATABASE_URL`               | Full PostgreSQL connection string (incl. password) | API (SQLAlchemy) | `.env` file         | AWS Secrets Manager             |
| `REDIS_URL`                  | Redis connection string (may include AUTH token) | API (task queue)   | `.env` file         | AWS Secrets Manager             |
| `OPENAI_API_KEY`             | OpenAI API key for LLM and embeddings calls      | API (AI agent)     | `.env` file         | AWS Secrets Manager             |
| `WHATSAPP_APP_SECRET`        | WhatsApp app secret for webhook signature verify | API (WhatsApp)     | `.env` file         | AWS Secrets Manager             |
| `WHATSAPP_WEBHOOK_VERIFY_TOKEN` | Token used to verify WhatsApp webhook setup   | API (WhatsApp)     | `.env` file         | AWS Secrets Manager             |
| `GOOGLE_CLIENT_ID`           | Google OAuth 2.0 client ID                       | API (Calendar)     | `.env` file         | AWS Secrets Manager             |
| `GOOGLE_CLIENT_SECRET`       | Google OAuth 2.0 client secret                   | API (Calendar)     | `.env` file         | AWS Secrets Manager             |
| `NEXTAUTH_SECRET`            | NextAuth.js session encryption secret            | Web (auth)         | `.env` file         | AWS Secrets Manager             |

---

## Local Development

1. Copy the example files:

   ```bash
   cp apps/api/.env.example apps/api/.env
   cp apps/web/.env.example apps/web/.env
   ```

2. Fill in real values in each `.env` file. Ask a team member or check the shared secrets vault for development credentials.

3. Never commit `.env` files. The `.gitignore` at the project root already excludes them.

> All files matching `.env` or `.env.production` are ignored by git. Only `.env.example` and `.env.*.example` files are tracked.

---

## Production (AWS Secrets Manager)

### How Secrets Are Structured in AWS

Secrets follow the naming convention:

```
{project}/{environment}/{secret-name}
```

Examples:
- `ai-receptionist/production/secret-key`
- `ai-receptionist/production/openai-api-key`
- `ai-receptionist/production/database-url`

Each secret is stored as a **plaintext string** (not JSON) unless otherwise noted. This keeps the ECS integration straightforward — each secret maps 1:1 to an environment variable.

### How ECS Task Definitions Reference Secrets

In an ECS task definition, use the `secrets` block to inject Secrets Manager values as environment variables:

```json
{
  "containerDefinitions": [
    {
      "name": "api",
      "image": "your-account.dkr.ecr.us-east-1.amazonaws.com/ai-receptionist-api:latest",
      "environment": [
        { "name": "ENVIRONMENT", "value": "production" },
        { "name": "DEBUG", "value": "False" },
        { "name": "LOG_LEVEL", "value": "WARNING" },
        { "name": "AWS_REGION", "value": "us-east-1" },
        { "name": "AWS_SECRETS_MANAGER_ENABLED", "value": "True" }
      ],
      "secrets": [
        {
          "name": "SECRET_KEY",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/secret-key"
        },
        {
          "name": "DATABASE_URL",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/database-url"
        },
        {
          "name": "REDIS_URL",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/redis-url"
        },
        {
          "name": "OPENAI_API_KEY",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/openai-api-key"
        },
        {
          "name": "WHATSAPP_APP_SECRET",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/whatsapp-app-secret"
        },
        {
          "name": "WHATSAPP_WEBHOOK_VERIFY_TOKEN",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/whatsapp-webhook-verify-token"
        },
        {
          "name": "GOOGLE_CLIENT_ID",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/google-client-id"
        },
        {
          "name": "GOOGLE_CLIENT_SECRET",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/google-client-secret"
        },
        {
          "name": "NEXTAUTH_SECRET",
          "valueFrom": "arn:aws:secretsmanager:us-east-1:ACCOUNT_ID:secret:ai-receptionist/production/nextauth-secret"
        }
      ]
    }
  ]
}
```

The ECS task execution role must have `secretsmanager:GetSecretValue` permission on these ARNs.

### Creating Secrets via AWS CLI

Use the helper script to create all secrets at once:

```bash
chmod +x infra/scripts/setup-aws-secrets.sh

# Dry run first to review what will be created
./infra/scripts/setup-aws-secrets.sh --dry-run

# Create secrets (with placeholder values)
./infra/scripts/setup-aws-secrets.sh --region us-east-1 --environment production
```

After creation, update each secret with its real value:

```bash
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/openai-api-key" \
  --secret-string "sk-your-real-key" \
  --region us-east-1
```

### Rotating Secrets

AWS Secrets Manager supports automatic rotation via Lambda. For manual rotation:

1. Generate the new secret value.
2. Update the secret:
   ```bash
   aws secretsmanager put-secret-value \
     --secret-id "ai-receptionist/production/secret-key" \
     --secret-string "new-value" \
     --region us-east-1
   ```
3. Force a new ECS deployment so tasks pick up the updated value:
   ```bash
   aws ecs update-service \
     --cluster ai-receptionist-production \
     --service api \
     --force-new-deployment \
     --region us-east-1
   ```
4. Verify the new deployment is healthy before terminating old tasks.

---

## Security Rules

- **Never commit `.env` files.** The `.gitignore` must exclude all `.env` and `.env.production` files. Only `.env.example` and `.env.*.example` are tracked.
- **Never log secret values.** Structured logging must redact any field whose key contains `key`, `secret`, `password`, `token`, or `url` (connection strings may contain passwords).
- **Least-privilege IAM.** The ECS task execution role should only have `GetSecretValue` on the specific secret ARNs it needs — not a wildcard on the entire account.
- **Separate secrets per environment.** Use distinct secret paths for `staging` and `production` so a staging credential can never access production resources.
- **Rotate secrets regularly.** See the rotation checklist below. Prefer automatic rotation where available (RDS, ElastiCache support native Secrets Manager rotation).
- **Audit access.** Enable CloudTrail and set up alerts on `GetSecretValue` calls from unexpected principals or at unusual times.

### .gitignore Patterns

Ensure the project root `.gitignore` contains:

```gitignore
# Environment variable files (never commit secrets)
.env
.env.local
.env.*.local
apps/**/.env
apps/**/.env.local
apps/**/.env.production
# Allow example templates
!.env.example
!.env.*.example
!apps/**/.env.example
!apps/**/.env.*.example
```

---

## Secret Rotation Checklist

### `SECRET_KEY` (JWT signing / AES encryption key)
- [ ] Generate a new random 64-character hex string: `openssl rand -hex 32`
- [ ] Update the secret in AWS Secrets Manager
- [ ] Force a new ECS deployment
- [ ] Note: rotating this key invalidates all existing JWT tokens — users will be logged out

### `DATABASE_URL` / Database password
- [ ] Generate a new strong password
- [ ] Update the RDS user password: `ALTER USER app_user PASSWORD 'new-password';`
- [ ] Update the secret in AWS Secrets Manager
- [ ] Force a new ECS deployment
- [ ] Verify connection pool reconnects successfully

### `REDIS_URL` / ElastiCache AUTH token
- [ ] Generate a new AUTH token
- [ ] Add the new token to ElastiCache (supports up to 2 tokens during rotation)
- [ ] Update the secret in AWS Secrets Manager
- [ ] Force a new ECS deployment
- [ ] Remove the old token from ElastiCache after confirming the new deployment is healthy

### `OPENAI_API_KEY`
- [ ] Create a new API key in the OpenAI dashboard
- [ ] Update the secret in AWS Secrets Manager
- [ ] Force a new ECS deployment
- [ ] Delete the old API key in the OpenAI dashboard after confirming the new deployment is healthy

### `WHATSAPP_APP_SECRET` / `WHATSAPP_WEBHOOK_VERIFY_TOKEN`
- [ ] Rotate in the Meta Developer Console
- [ ] Update the secret in AWS Secrets Manager
- [ ] Force a new ECS deployment
- [ ] Verify webhook signature validation still passes

### `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`
- [ ] Create new OAuth 2.0 credentials in Google Cloud Console
- [ ] Update secrets in AWS Secrets Manager
- [ ] Force a new ECS deployment
- [ ] Update the authorized redirect URIs in Google Cloud Console if needed
- [ ] Delete the old credentials after confirming the new deployment is healthy

### `NEXTAUTH_SECRET`
- [ ] Generate a new random 64-character hex string: `openssl rand -hex 32`
- [ ] Update the secret in AWS Secrets Manager
- [ ] Force a new ECS deployment for the web service
- [ ] Note: rotating this key invalidates all existing NextAuth sessions — users will be logged out
