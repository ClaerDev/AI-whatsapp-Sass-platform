# AI Receptionist Platform — Deployment Guide

This guide covers everything you need to get the platform running, from a local development setup to a production deployment on AWS.

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Local Development Setup](#local-development-setup)
   - [Clone the Repository](#1-clone-the-repository)
   - [Configure Environment Variables](#2-configure-environment-variables)
   - [Start with Docker Compose](#3-start-with-docker-compose)
   - [Run Database Migrations](#4-run-database-migrations)
   - [Verify the Setup](#5-verify-the-setup)
3. [Manual Setup (Without Docker)](#manual-setup-without-docker)
4. [Environment Variable Reference](#environment-variable-reference)
   - [Backend (API)](#backend-api)
   - [Frontend (Web)](#frontend-web)
5. [Running Tests](#running-tests)
6. [Production Deployment on AWS](#production-deployment-on-aws)
   - [Architecture Overview](#architecture-overview)
   - [Step 1: Prerequisites](#step-1-prerequisites)
   - [Step 2: Provision Infrastructure with Terraform](#step-2-provision-infrastructure-with-terraform)
   - [Step 3: Create AWS Secrets](#step-3-create-aws-secrets)
   - [Step 4: Build and Push Docker Images to ECR](#step-4-build-and-push-docker-images-to-ecr)
   - [Step 5: Run Database Migrations](#step-5-run-database-migrations)
   - [Step 6: Verify the Deployment](#step-6-verify-the-deployment)
   - [Step 7: Configure SSL Certificate](#step-7-configure-ssl-certificate)
   - [Step 8: Auto-Scaling Configuration](#step-8-auto-scaling-configuration)
7. [Updating a Deployment](#updating-a-deployment)
8. [Troubleshooting](#troubleshooting)
   - [Database Connection Issues](#database-connection-issues)
   - [pgvector Extension](#pgvector-extension)
   - [WhatsApp Webhook Setup](#whatsapp-webhook-setup)
   - [Google OAuth / Calendar](#google-oauth--calendar)
   - [Redis / Background Worker](#redis--background-worker)
   - [Container / Docker Issues](#container--docker-issues)
9. [Useful Commands Reference](#useful-commands-reference)

---

## Prerequisites

Ensure the following tools are installed before proceeding.

### Local Development

| Tool | Minimum Version | Installation |
|------|-----------------|--------------|
| Docker | 24+ | https://www.docker.com/get-started |
| Docker Compose | 2.x (bundled with Docker Desktop) | https://docs.docker.com/compose/install/ |
| Node.js | 20+ | https://nodejs.org/ |
| Python | 3.11+ | https://www.python.org/downloads/ |
| Poetry | 1.7+ | `curl -sSL https://install.python-poetry.org \| python3 -` |
| Git | 2.x | https://git-scm.com/ |

### Production Deployment (Additional)

| Tool | Minimum Version | Notes |
|------|-----------------|-------|
| AWS CLI | 2.x | https://aws.amazon.com/cli/ |
| Terraform | 1.5+ | https://developer.hashicorp.com/terraform/downloads |
| AWS Account | — | With appropriate IAM permissions |
| ACM Certificate | — | For your domain (same region as deployment) |

---

## Local Development Setup

### 1. Clone the Repository

```bash
git clone <repository-url>
cd ai-receptionist-platform
```

### 2. Configure Environment Variables

Copy the example files and fill in real values:

```bash
# Backend
cp apps/api/.env.example apps/api/.env

# Frontend
cp apps/web/.env.example apps/web/.env
```

The minimum variables you need to set for local development are:

**`apps/api/.env`** — the defaults work as-is except for:
```env
OPENAI_API_KEY=sk-your-openai-api-key-here
```

Everything else in the dev template (database URL, Redis URL, secret key) is pre-configured to match the Docker Compose service names and ports.

**`apps/web/.env`** — defaults work without changes for local development.

> See the [Environment Variable Reference](#environment-variable-reference) section for a full breakdown of every variable.

### 3. Start with Docker Compose

```bash
# Start all services in the background
docker-compose up -d

# Follow logs (optional)
docker-compose logs -f
```

This starts five services:

| Service | Port | Description |
|---------|------|-------------|
| `postgres` | 5432 | PostgreSQL 15 with pgvector |
| `redis` | 6379 | Redis 7 (task queue) |
| `api` | 8000 | FastAPI backend |
| `worker` | — | ARQ background worker |
| `web` | 3000 | Next.js dashboard |

The services start with health checks. The API waits for Postgres and Redis to be healthy before starting, and the web service waits for the API.

### 4. Run Database Migrations

Once the API container is healthy, run the Alembic migrations to create all tables:

```bash
# Run inside the running API container
docker-compose exec api alembic upgrade head
```

You should see output like:
```
INFO  [alembic.runtime.migration] Running upgrade  -> 001, Initial schema
```

To verify migrations applied successfully:
```bash
docker-compose exec api alembic current
# Expected output: 001 (head)
```

### 5. Verify the Setup

| Check | URL |
|-------|-----|
| API health | http://localhost:8000/health |
| API readiness | http://localhost:8000/health/ready |
| Swagger docs | http://localhost:8000/docs |
| ReDoc | http://localhost:8000/redoc |
| Dashboard | http://localhost:3000 |

```bash
# Quick health check
curl http://localhost:8000/health
# Expected: {"status": "healthy"}

curl http://localhost:8000/health/ready
# Expected: {"status": "ready", "database": "ok", "redis": "ok"}
```

---

## Manual Setup (Without Docker)

If you prefer to run services directly on your machine:

### Backend

```bash
cd apps/api

# Install dependencies
poetry install

# Ensure PostgreSQL 15+ is running locally with pgvector installed
# Then create the database:
createdb ai_receptionist
psql ai_receptionist -c "CREATE EXTENSION IF NOT EXISTS vector;"

# Update DATABASE_URL in apps/api/.env to point to your local instance:
# DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist

# Run migrations
poetry run alembic upgrade head

# Start API server
poetry run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Start background worker (in a separate terminal)
poetry run python worker_main.py
```

### Frontend

```bash
cd apps/web

# Install dependencies
npm install

# Start dev server
npm run dev
```

---

## Environment Variable Reference

### Backend (API)

Full template: `apps/api/.env.example` (dev) and `apps/api/.env.production.example` (prod).

#### Core Application

| Variable | Default (dev) | Description |
|----------|---------------|-------------|
| `ENVIRONMENT` | `development` | `development` or `production` |
| `DEBUG` | `True` | Set to `False` in production |
| `SECRET_KEY` | *(must set)* | JWT signing key and AES encryption key. Generate with `openssl rand -hex 32` |
| `ALGORITHM` | `HS256` | JWT signing algorithm |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | JWT token lifetime |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `FORCE_HTTPS` | `False` | Set to `True` in production to enforce HTTPS redirects |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated list of allowed origins |

#### Database

| Variable | Default (dev) | Description |
|----------|---------------|-------------|
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@postgres:5432/ai_receptionist` | Full async PostgreSQL connection string |
| `DATABASE_POOL_SIZE` | `20` | SQLAlchemy connection pool size |
| `DATABASE_MAX_OVERFLOW` | `10` | Maximum overflow connections |

#### Redis

| Variable | Default (dev) | Description |
|----------|---------------|-------------|
| `REDIS_URL` | `redis://redis:6379` | Redis connection string. Use `rediss://` in production for TLS |
| `JOB_MAX_RETRIES` | `3` | Max retries before a background job is permanently failed |
| `JOB_RETRY_DELAY_SECONDS` | `60` | Base delay (seconds) for exponential backoff between retries |

#### OpenAI

| Variable | Default (dev) | Description |
|----------|---------------|-------------|
| `OPENAI_API_KEY` | *(must set)* | OpenAI API key for LLM and embeddings |
| `OPENAI_MODEL` | `gpt-4-turbo-preview` | Chat completion model |
| `OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | Embeddings model (1536 dimensions) |

#### WhatsApp Business Platform

| Variable | Default (dev) | Description |
|----------|---------------|-------------|
| `WHATSAPP_API_URL` | `https://graph.facebook.com/v18.0` | WhatsApp Cloud API base URL |
| `WHATSAPP_WEBHOOK_VERIFY_TOKEN` | *(must set)* | Token you configure in the Meta Developer Console for webhook verification |
| `WHATSAPP_APP_SECRET` | *(must set)* | App secret from the Meta Developer Console, used to verify webhook signatures |

#### Google Calendar API

| Variable | Default (dev) | Description |
|----------|---------------|-------------|
| `GOOGLE_CLIENT_ID` | *(must set)* | Google OAuth 2.0 client ID |
| `GOOGLE_CLIENT_SECRET` | *(must set)* | Google OAuth 2.0 client secret |
| `GOOGLE_REDIRECT_URI` | `http://localhost:8000/api/v1/auth/google/callback` | OAuth redirect URI. Change to your domain in production |

#### AI / Vector Search

| Variable | Default | Description |
|----------|---------|-------------|
| `VECTOR_DIMENSION` | `1536` | Embedding dimension (must match the OpenAI model) |
| `VECTOR_SIMILARITY_THRESHOLD` | `0.7` | Minimum cosine similarity for RAG retrieval |
| `VECTOR_TOP_K` | `5` | Maximum number of chunks returned by similarity search |
| `AI_TEMPERATURE` | `0.7` | OpenAI temperature (0.0–1.0) |
| `AI_MAX_TOKENS` | `1000` | Maximum tokens per AI response |
| `AI_HANDOVER_CONFIDENCE_THRESHOLD` | `0.6` | Below this confidence, the AI triggers human handover |

#### Rate Limiting and File Upload

| Variable | Default | Description |
|----------|---------|-------------|
| `RATE_LIMIT_PER_MINUTE` | `60` | Max API requests per minute per client |
| `RATE_LIMIT_PER_HOUR` | `1000` | Max API requests per hour per client |
| `MAX_UPLOAD_SIZE_MB` | `10` | Maximum document upload size in MB |
| `ALLOWED_DOCUMENT_TYPES` | `pdf,txt,docx,md` | Accepted file extensions for knowledge base uploads |

#### Observability

| Variable | Default | Description |
|----------|---------|-------------|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | — | OpenTelemetry collector endpoint (e.g. `http://localhost:4318`) |
| `AUDIT_LOG_RETENTION_DAYS` | `90` | Days to retain audit log entries |

---

### Frontend (Web)

Full template: `apps/web/.env.example` (dev) and `apps/web/.env.production.example` (prod).

| Variable | Default (dev) | Description |
|----------|---------------|-------------|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Backend API base URL. Must be publicly accessible in production |
| `NEXT_PUBLIC_API_VERSION` | `v1` | API version prefix |
| `NEXTAUTH_URL` | `http://localhost:3000` | Full URL of the Next.js app. Used by NextAuth for redirects |
| `NEXTAUTH_SECRET` | *(must set)* | Session encryption secret. Generate with `openssl rand -hex 32` |
| `NODE_ENV` | `development` | Set to `production` in production builds |
| `NEXT_PUBLIC_ENABLE_ANALYTICS` | `false` | Enable/disable analytics |

---

## Running Tests

### Backend Tests

```bash
cd apps/api

# Run all tests
poetry run pytest

# Run with coverage report
poetry run pytest --cov=app --cov-report=term-missing

# Run a specific test file
poetry run pytest tests/test_auth.py -v

# Run unit tests only (skip integration)
poetry run pytest tests/unit/ -v

# Run with verbose output
poetry run pytest -v --tb=short
```

### Frontend Tests

```bash
cd apps/web

# Run all tests
npm test

# Run in watch mode
npm run test:watch

# Run with coverage
npm run test -- --coverage
```

### Linting and Type Checking

```bash
# Backend
cd apps/api
poetry run black .           # format
poetry run ruff check .      # lint
poetry run mypy app          # type check

# Frontend
cd apps/web
npm run lint                 # ESLint
```

---

## Production Deployment on AWS

### Architecture Overview

```
Internet
   │
   ▼
Application Load Balancer (HTTPS — TLS 1.2/1.3)
   │
   ├── /api/*  ──→  ECS Fargate: FastAPI (api-service)
   └── /*      ──→  ECS Fargate: Next.js (web-service)

ECS Fargate: ARQ Worker (worker-service)
   │
   ├── RDS PostgreSQL 15 (Multi-AZ, private subnet, pgvector enabled)
   └── ElastiCache Redis 7 (Multi-AZ, private subnet, TLS)

AWS Secrets Manager  ──→  ECS task definitions (secrets injection)
ECR                  ──→  Docker image registry
CloudWatch Logs      ──→  Log aggregation
```

All ECS tasks and RDS run in **private subnets**. Only the ALB is in public subnets. No database or service port is exposed to the internet.

---

### Step 1: Prerequisites

1. **AWS CLI configured**:
   ```bash
   aws configure
   # Enter Access Key ID, Secret Access Key, region, and output format
   aws sts get-caller-identity  # verify it works
   ```

2. **ACM certificate** for your domain:
   - Go to AWS Certificate Manager → Request Certificate
   - Choose a public certificate, enter your domain (e.g. `app.yourdomain.com`)
   - Complete DNS or email validation
   - Copy the resulting ARN — you'll need it for Terraform

3. **Terraform S3 backend** (for state storage):
   ```bash
   # Create the S3 bucket for Terraform state
   aws s3 mb s3://your-tf-state-bucket --region us-east-1

   # Enable versioning
   aws s3api put-bucket-versioning \
     --bucket your-tf-state-bucket \
     --versioning-configuration Status=Enabled

   # Create DynamoDB table for state locking
   aws dynamodb create-table \
     --table-name your-tf-lock-table \
     --attribute-definitions AttributeName=LockID,AttributeType=S \
     --key-schema AttributeName=LockID,KeyType=HASH \
     --billing-mode PAY_PER_REQUEST \
     --region us-east-1
   ```

---

### Step 2: Provision Infrastructure with Terraform

```bash
cd infra/terraform

# Copy and edit the variables file
cp terraform.tfvars.example terraform.tfvars
```

Edit `terraform.tfvars` with your values:

```hcl
# Required
certificate_arn = "arn:aws:acm:us-east-1:123456789012:certificate/your-cert-id"
domain_name     = "app.yourdomain.com"

# General
aws_region   = "us-east-1"
environment  = "production"
project_name = "ai-receptionist"

# Sizing (scale as needed)
api_cpu    = 1024   # 1 vCPU
api_memory = 2048   # 2 GB
web_cpu    = 512
web_memory = 1024

api_desired_count = 2
web_desired_count = 2
```

Uncomment the S3 backend block in `main.tf` and fill in your bucket/table names, then initialize:

```bash
terraform init \
  -backend-config="bucket=your-tf-state-bucket" \
  -backend-config="key=ai-receptionist/terraform.tfstate" \
  -backend-config="region=us-east-1" \
  -backend-config="dynamodb_table=your-tf-lock-table"

# Review the plan
terraform plan -out=tfplan

# Apply (takes ~15–20 minutes on a fresh account)
terraform apply tfplan
```

Save the outputs — you'll need the ECR URLs and cluster name:

```bash
terraform output
```

---

### Step 3: Create AWS Secrets

Run the bootstrap script to create all required secrets in AWS Secrets Manager:

```bash
chmod +x infra/scripts/setup-aws-secrets.sh

# Dry run to preview what will be created
./infra/scripts/setup-aws-secrets.sh --dry-run --environment production

# Create secrets with placeholder values
./infra/scripts/setup-aws-secrets.sh --environment production --region us-east-1
```

Then populate each secret with its real value:

```bash
# JWT / AES key (generate a random 64-char hex string)
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/secret-key" \
  --secret-string "$(openssl rand -hex 32)" \
  --region us-east-1

# Database URL (Terraform outputs the RDS endpoint — substitute below)
RDS_ENDPOINT=$(cd infra/terraform && terraform output -raw rds_endpoint)
DB_PASSWORD=$(cd infra/terraform && terraform output -raw db_password 2>/dev/null || echo "check_secrets_manager")
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/database-url" \
  --secret-string "postgresql+asyncpg://postgres:${DB_PASSWORD}@${RDS_ENDPOINT}:5432/ai_receptionist" \
  --region us-east-1

# Redis URL (Terraform outputs the ElastiCache endpoint)
REDIS_ENDPOINT=$(cd infra/terraform && terraform output -raw redis_endpoint)
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/redis-url" \
  --secret-string "rediss://${REDIS_ENDPOINT}:6379" \
  --region us-east-1

# OpenAI API key
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/openai-api-key" \
  --secret-string "sk-your-actual-openai-key" \
  --region us-east-1

# WhatsApp credentials (from Meta Developer Console)
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/whatsapp-app-secret" \
  --secret-string "your-whatsapp-app-secret" \
  --region us-east-1

aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/whatsapp-webhook-verify-token" \
  --secret-string "your-chosen-verify-token" \
  --region us-east-1

# Google OAuth credentials (from Google Cloud Console)
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/google-client-id" \
  --secret-string "your-google-client-id.apps.googleusercontent.com" \
  --region us-east-1

aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/google-client-secret" \
  --secret-string "your-google-client-secret" \
  --region us-east-1

# NextAuth secret
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist/production/nextauth-secret" \
  --secret-string "$(openssl rand -hex 32)" \
  --region us-east-1
```

For a full explanation of how secrets are injected into ECS containers, see `infra/secrets-management.md`.

---

### Step 4: Build and Push Docker Images to ECR

Use the provided build script for the full workflow:

```bash
chmod +x infra/scripts/build-and-push.sh

# Dry run to preview commands
./infra/scripts/build-and-push.sh --environment production --dry-run

# Build, push, and deploy
./infra/scripts/build-and-push.sh --environment production --region us-east-1
```

The script will:
1. Authenticate Docker to ECR
2. Build the API image (`infra/Dockerfile.api`)
3. Build the Web image (`infra/Dockerfile.web`)
4. Push both images to ECR with the current git SHA as the tag
5. Force new ECS deployments for `api-service`, `web-service`, and `worker-service`
6. Wait for all services to reach a stable state

To build and push without triggering a deployment (e.g. just to pre-stage an image):

```bash
./infra/scripts/build-and-push.sh --environment production --skip-deploy
```

---

### Step 5: Run Database Migrations

After the API service is healthy, run Alembic migrations using ECS Exec:

```bash
CLUSTER="ai-receptionist-production-cluster"
SERVICE="ai-receptionist-production-api-service"
REGION="us-east-1"

# Find a running task
TASK_ARN=$(aws ecs list-tasks \
  --cluster $CLUSTER \
  --service-name $SERVICE \
  --query 'taskArns[0]' \
  --output text \
  --region $REGION)

echo "Running migrations on task: $TASK_ARN"

# Execute alembic inside the running container
aws ecs execute-command \
  --cluster $CLUSTER \
  --task $TASK_ARN \
  --container api \
  --interactive \
  --command "alembic upgrade head" \
  --region $REGION
```

> If ECS Exec fails with "execute-command is not enabled", the `ecs.tf` Terraform config needs `enable_execute_command = true` on the service. See `infra/terraform/README.md` for details.

Verify migrations ran:

```bash
aws ecs execute-command \
  --cluster $CLUSTER \
  --task $TASK_ARN \
  --container api \
  --interactive \
  --command "alembic current" \
  --region $REGION
# Expected: 001 (head)
```

---

### Step 6: Verify the Deployment

```bash
# Get the ALB DNS name from Terraform
ALB_DNS=$(cd infra/terraform && terraform output -raw alb_dns_name)

# Health check
curl https://$ALB_DNS/health
# Expected: {"status": "healthy"}

curl https://$ALB_DNS/health/ready
# Expected: {"status": "ready", "database": "ok", "redis": "ok"}

# Check ECS service status
aws ecs describe-services \
  --cluster ai-receptionist-production-cluster \
  --services \
    ai-receptionist-production-api-service \
    ai-receptionist-production-web-service \
    ai-receptionist-production-worker-service \
  --query 'services[*].{Name:serviceName,Running:runningCount,Desired:desiredCount,Status:status}' \
  --output table \
  --region us-east-1
```

All three services should show `Running == Desired` and `Status == ACTIVE`.

---

### Step 7: Configure SSL Certificate

The ALB is configured to use your ACM certificate for TLS termination. The Nginx reverse proxy (when using the Docker Compose production override) enforces TLS 1.2+ and HSTS.

If you want to use Let's Encrypt instead of ACM for self-hosted setups:

```bash
# Generate DH parameters (one-time, takes a few minutes)
openssl dhparam -out infra/nginx/certs/dhparam.pem 4096

# Use Certbot to obtain a certificate
docker run -it --rm \
  -v "$(pwd)/infra/nginx/certs:/etc/letsencrypt" \
  -v "$(pwd)/certbot-webroot:/var/www/certbot" \
  certbot/certbot certonly \
  --webroot --webroot-path=/var/www/certbot \
  -d your-domain.com \
  --email your@email.com \
  --agree-tos
```

---

### Step 8: Auto-Scaling Configuration

Auto-scaling is defined in `infra/terraform/autoscaling.tf`. By default, the API and Web services scale based on CPU utilization:

- **Scale out**: when average CPU > 70% for 2 consecutive minutes
- **Scale in**: when average CPU < 30% for 5 consecutive minutes
- **Min tasks**: 1 (to keep costs low when idle)
- **Max tasks**: 4 per service

To adjust scaling thresholds after deployment:

```bash
# Update via Terraform (recommended — keeps state in sync)
cd infra/terraform
# Edit autoscaling.tf, then:
terraform apply

# Or update directly with AWS CLI
aws application-autoscaling put-scaling-policy \
  --service-namespace ecs \
  --scalable-dimension ecs:service:DesiredCount \
  --resource-id service/ai-receptionist-production-cluster/ai-receptionist-production-api-service \
  --policy-name cpu-tracking-policy \
  --policy-type TargetTrackingScaling \
  --target-tracking-scaling-policy-configuration '{
    "TargetValue": 70.0,
    "PredefinedMetricSpecification": {
      "PredefinedMetricType": "ECSServiceAverageCPUUtilization"
    },
    "ScaleOutCooldown": 120,
    "ScaleInCooldown": 300
  }' \
  --region us-east-1
```

---

## Updating a Deployment

For a code change, the process is:

```bash
# 1. Build and push new images, then trigger ECS rolling update
./infra/scripts/build-and-push.sh --environment production

# 2. If the update includes a database schema change, run migrations
#    after the new tasks are running (ECS Exec — see Step 5 above)
```

The ECS service uses a rolling deployment strategy: new tasks are started before old ones are stopped, ensuring zero downtime.

---

## Troubleshooting

### Database Connection Issues

**Symptom**: `could not connect to server` or `connection refused`

**Local:**
```bash
# Check if the Postgres container is healthy
docker-compose ps postgres
docker-compose logs postgres

# Test the connection directly
docker-compose exec postgres pg_isready -U postgres

# Restart if stuck
docker-compose restart postgres
```

**Production (RDS):**
- Verify the ECS task's security group has an outbound rule to port 5432 on the RDS security group.
- Verify the RDS security group has an inbound rule on port 5432 from the ECS task security group.
- Both must be in the same VPC.
- Check CloudWatch Logs for the API container for the exact connection error.

```bash
# View recent API container logs
aws logs tail /ecs/ai-receptionist-production/api --follow --region us-east-1
```

---

### pgvector Extension

**Symptom**: `extension "vector" does not exist` during migrations

**Local:**

The `docker-compose.yml` uses `pgvector/pgvector:pg15` as the Postgres image, which has pgvector pre-installed. If you get this error locally, ensure you're using that image and not a plain `postgres:15` image:

```bash
# Check which image is running
docker-compose ps postgres

# Force recreation with the correct image
docker-compose down
docker-compose up -d postgres
```

**Production (RDS):**

pgvector must be enabled as a PostgreSQL extension after the database is created. The Alembic initial migration does this automatically:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

If the migration fails, verify pgvector is available on your RDS instance:
```bash
# Connect to the RDS instance
psql "postgresql://postgres:<password>@<rds-endpoint>:5432/ai_receptionist"

-- Check available extensions
SELECT * FROM pg_available_extensions WHERE name = 'vector';
```

pgvector is available on AWS RDS for PostgreSQL 15 in all major regions. If it's not showing up, confirm you're using a PostgreSQL 15+ instance class. See the [AWS RDS extensions documentation](https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-extensions.html).

---

### WhatsApp Webhook Setup

**Symptom**: Meta Developer Console shows webhook verification failed

The webhook verification endpoint expects a `GET` request with three query parameters from Meta. The flow is:

1. In the Meta Developer Console, set your webhook URL to `https://your-domain.com/api/v1/webhooks/whatsapp`
2. Set the **Verify Token** to the same value as `WHATSAPP_WEBHOOK_VERIFY_TOKEN` in your environment
3. Meta sends a `GET` request with `hub.mode=subscribe`, `hub.verify_token=<your-token>`, and `hub.challenge=<random>`
4. The API responds with the challenge value if the token matches

**Verify the endpoint is reachable:**
```bash
# Replace with your actual token and domain
curl "https://your-domain.com/api/v1/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=your-token&hub.challenge=test123"
# Expected: test123
```

**Common issues:**
- `WHATSAPP_WEBHOOK_VERIFY_TOKEN` in your environment doesn't match what you entered in the Meta Console
- The webhook URL is HTTP instead of HTTPS (Meta requires HTTPS)
- A firewall or load balancer is blocking the GET request

**Symptom**: Incoming messages not being processed

Check the webhook signature verification. Messages arrive as `POST` requests. The API uses `WHATSAPP_APP_SECRET` to verify the `X-Hub-Signature-256` header. Verify this secret matches the one in your Meta App Settings → Basic → App Secret.

---

### Google OAuth / Calendar

**Symptom**: Google OAuth callback returns `redirect_uri_mismatch`

The `GOOGLE_REDIRECT_URI` in your environment must exactly match one of the **Authorized redirect URIs** configured in Google Cloud Console:

1. Go to Google Cloud Console → APIs & Services → Credentials
2. Open your OAuth 2.0 Client ID
3. Add your production redirect URI: `https://your-domain.com/api/v1/auth/google/callback`
4. Save, then update `GOOGLE_REDIRECT_URI` in your environment to match

**Symptom**: Calendar API returns `insufficient permission` or `403`

The Google Calendar API must be enabled in your Google Cloud project:

1. Google Cloud Console → APIs & Services → Library
2. Search for "Google Calendar API" and enable it
3. Ensure the OAuth consent screen is configured and the Calendar scope is included

**Symptom**: Token refresh fails after some time

OAuth tokens expire. The application stores and uses refresh tokens automatically. If refresh fails, the business owner will need to re-connect their calendar through the Dashboard → Settings → Integrations page.

---

### Redis / Background Worker

**Symptom**: Worker not processing jobs / jobs stuck in queue

```bash
# Check worker logs
docker-compose logs worker

# Local: connect to Redis and check queues
docker-compose exec redis redis-cli info keyspace

# Check if the worker process is alive
docker-compose ps worker
```

**Production:**
```bash
# Check worker ECS task logs
aws logs tail /ecs/ai-receptionist-production/worker --follow --region us-east-1
```

**Symptom**: `Connection refused` to Redis on `localhost` in production

The `REDIS_URL` must point to the ElastiCache endpoint, not `localhost`. In production, the URL format is:

```
rediss://your-elasticache-endpoint.cache.amazonaws.com:6379
```

Note the `rediss://` (double-s) prefix for TLS connections to ElastiCache.

---

### Container / Docker Issues

**Symptom**: `port is already allocated` when starting Docker Compose

```bash
# Find what's using the port
# Windows (PowerShell):
netstat -ano | findstr ":5432"
netstat -ano | findstr ":8000"
netstat -ano | findstr ":3000"

# macOS/Linux:
lsof -i :5432
lsof -i :8000
lsof -i :3000
```

Stop the conflicting process or change the host port in `docker-compose.yml`.

**Symptom**: API container restarts repeatedly

Check the container logs for the startup error:

```bash
docker-compose logs api --tail=50
```

Common causes:
- `DATABASE_URL` is wrong or Postgres is not yet ready (the container has a health check dependency, but timing can vary)
- A required environment variable (`OPENAI_API_KEY`, `SECRET_KEY`) is missing or blank

**Symptom**: Next.js build fails in Docker

```bash
# Check the web service logs
docker-compose logs web --tail=100
```

Ensure `NEXT_PUBLIC_API_URL` is set correctly. For production builds, this value is baked into the JavaScript bundle at build time, so it must be set before running `npm run build`.

---

## Useful Commands Reference

### Docker Compose

```bash
# Start all services
docker-compose up -d

# Stop all services
docker-compose down

# Rebuild and restart a specific service
docker-compose up -d --build api

# View logs for a service
docker-compose logs -f api

# Open a shell in a running container
docker-compose exec api bash
docker-compose exec postgres psql -U postgres -d ai_receptionist

# Remove all volumes (full reset — deletes all data)
docker-compose down -v
```

### Database Migrations

```bash
# Apply all pending migrations
poetry run alembic upgrade head

# Roll back the last migration
poetry run alembic downgrade -1

# Roll back all migrations (clean database)
poetry run alembic downgrade base

# Create a new migration from model changes
poetry run alembic revision --autogenerate -m "add_new_table"

# View current migration version
poetry run alembic current

# View full migration history
poetry run alembic history
```

### AWS / Production

```bash
# List running ECS tasks
aws ecs list-tasks \
  --cluster ai-receptionist-production-cluster \
  --service-name ai-receptionist-production-api-service \
  --region us-east-1

# Force a new deployment (pick up latest image)
aws ecs update-service \
  --cluster ai-receptionist-production-cluster \
  --service ai-receptionist-production-api-service \
  --force-new-deployment \
  --region us-east-1

# View a secret value
aws secretsmanager get-secret-value \
  --secret-id "ai-receptionist/production/secret-key" \
  --region us-east-1

# View recent CloudWatch logs
aws logs tail /ecs/ai-receptionist-production/api --follow --region us-east-1

# Validate production environment variables before deploying
./infra/scripts/validate-env.sh apps/api/.env.production
```

### Pre-commit Hooks

```bash
# Install hooks (run once after cloning)
pip install pre-commit
pre-commit install

# Run all hooks manually
pre-commit run --all-files
```
