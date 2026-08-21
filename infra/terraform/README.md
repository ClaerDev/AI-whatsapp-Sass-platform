# AI Receptionist Platform — AWS Terraform Infrastructure

This directory contains the complete Terraform configuration to deploy the AI Receptionist Platform on AWS using ECS Fargate, RDS PostgreSQL, ElastiCache Redis, and an Application Load Balancer.

## Architecture Overview

```
Internet
   │
   ▼
┌──────────────────────┐
│  Application Load    │  ← Public subnets (2 AZs)
│  Balancer (HTTPS)    │
└──────────┬───────────┘
           │
    ┌──────┴──────┐
    ▼             ▼
┌────────┐  ┌────────┐   ← Private subnets (2 AZs)
│  Web   │  │  API   │
│ Next.js│  │FastAPI │
│ :3000  │  │ :8000  │
└────────┘  └────┬───┘
                 │         Worker (ARQ)
            ┌────┴────┐        │
            ▼         ▼        ▼
         ┌─────┐  ┌───────┐
         │ RDS │  │ Redis │  ← Private subnets
         │ PG15│  │  7.x  │
         └─────┘  └───────┘
```

## Prerequisites

| Tool | Minimum Version |
|------|----------------|
| [Terraform](https://developer.hashicorp.com/terraform/downloads) | 1.5+ |
| [AWS CLI](https://aws.amazon.com/cli/) | 2.x (configured with appropriate credentials) |
| [Docker](https://www.docker.com/) | 24+ |
| ACM Certificate | Must exist in the **same region** you are deploying to |

### Required before first apply

1. **ACM Certificate** — Create or import a certificate in AWS Certificate Manager for your domain. The `certificate_arn` variable must point to it.
2. **S3 State Bucket** — Create an S3 bucket and DynamoDB table for Terraform state locking, then uncomment the `backend "s3"` block in `main.tf`.

## Configuration

Create a `terraform.tfvars` file (do **not** commit to version control):

```hcl
aws_region      = "us-east-1"
environment     = "production"
project_name    = "ai-receptionist"
certificate_arn = "arn:aws:acm:us-east-1:123456789012:certificate/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
domain_name     = "app.yourdomain.com"   # optional

# Scale up for production workloads
api_cpu    = 1024
api_memory = 2048
```

## Initialization

```bash
# 1. Configure the S3 backend in main.tf, then:
terraform init \
  -backend-config="bucket=your-tf-state-bucket" \
  -backend-config="key=ai-receptionist/terraform.tfstate" \
  -backend-config="region=us-east-1" \
  -backend-config="dynamodb_table=your-tf-lock-table"

# 2. Review the execution plan
terraform plan -out=tfplan

# 3. Apply (this takes ~15-20 minutes for a fresh deployment)
terraform apply tfplan
```

## Pushing Docker Images to ECR

After `terraform apply` completes, push your application images:

```bash
# Retrieve outputs
API_ECR=$(terraform output -raw api_ecr_url)
WEB_ECR=$(terraform output -raw web_ecr_url)
AWS_REGION=$(terraform output -raw aws_region 2>/dev/null || echo "us-east-1")
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

# Authenticate Docker to ECR
aws ecr get-login-password --region $AWS_REGION \
  | docker login --username AWS --password-stdin \
    "${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

# Build and push API image
docker build -t $API_ECR:latest -f infra/Dockerfile.api apps/api/
docker push $API_ECR:latest

# Build and push Web image
docker build -t $WEB_ECR:latest -f infra/Dockerfile.web apps/web/
docker push $WEB_ECR:latest

# Force ECS services to pick up the new images
aws ecs update-service \
  --cluster ai-receptionist-production-cluster \
  --service ai-receptionist-production-api-service \
  --force-new-deployment

aws ecs update-service \
  --cluster ai-receptionist-production-cluster \
  --service ai-receptionist-production-web-service \
  --force-new-deployment

aws ecs update-service \
  --cluster ai-receptionist-production-cluster \
  --service ai-receptionist-production-worker-service \
  --force-new-deployment
```

## Running Initial Database Migrations

Once the API service is healthy, run Alembic migrations through ECS Exec:

```bash
CLUSTER="ai-receptionist-production-cluster"
SERVICE="ai-receptionist-production-api-service"

# Find a running task
TASK_ARN=$(aws ecs list-tasks \
  --cluster $CLUSTER \
  --service-name $SERVICE \
  --query 'taskArns[0]' \
  --output text)

# Run migrations via ECS Exec (requires enable-execute-command on the service)
aws ecs execute-command \
  --cluster $CLUSTER \
  --task $TASK_ARN \
  --container api \
  --interactive \
  --command "alembic upgrade head"
```

> **Note:** ECS Exec requires the `AmazonSSMManagedInstanceCore` policy on the task role and the `--enable-execute-command` flag on the ECS service. Add this to `ecs.tf` if you need it.

## Populating Secrets

After `terraform apply`, update the placeholder secrets with real values:

```bash
# Example: populate the OpenAI API key
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist-production/openai-api-key" \
  --secret-string '{"value":"sk-your-actual-key"}'

# Generate and set the JWT secret key
SECRET=$(openssl rand -hex 32)
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist-production/secret-key" \
  --secret-string "{\"value\":\"${SECRET}\"}"

# Generate and set the NextAuth secret
NEXTAUTH=$(openssl rand -hex 32)
aws secretsmanager put-secret-value \
  --secret-id "ai-receptionist-production/nextauth-secret" \
  --secret-string "{\"value\":\"${NEXTAUTH}\"}"
```

Secrets that need manual population:

| Secret path | Source |
|-------------|--------|
| `.../secret-key` | `openssl rand -hex 32` |
| `.../openai-api-key` | [platform.openai.com/api-keys](https://platform.openai.com/api-keys) |
| `.../whatsapp-app-secret` | Meta Developer Portal |
| `.../whatsapp-webhook-verify-token` | Any random string you configure in Meta Portal |
| `.../google-client-id` | Google Cloud Console OAuth 2.0 Client |
| `.../google-client-secret` | Google Cloud Console OAuth 2.0 Client |
| `.../nextauth-secret` | `openssl rand -hex 32` |

The `db-credentials` secret is **automatically populated** by Terraform with the generated RDS password.

## Enabling pgvector

The `pgvector` extension is not a kernel parameter — it is enabled with a SQL command after the database is created. It is included in the Alembic initial migration, but you can also run it manually:

```sql
-- Connect to your RDS instance and run:
CREATE EXTENSION IF NOT EXISTS vector;
```

Confirm pgvector is available on RDS PostgreSQL 15 in your region by checking the [AWS RDS extensions list](https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-extensions.html).

## Tearing Down

```bash
# Remove deletion protection from RDS first (or Terraform will error)
aws rds modify-db-instance \
  --db-instance-identifier ai-receptionist-production-db \
  --no-deletion-protection \
  --apply-immediately

# Remove ALB deletion protection
aws elbv2 modify-load-balancer-attributes \
  --load-balancer-arn $(terraform output -raw alb_arn 2>/dev/null) \
  --attributes Key=deletion_protection.enabled,Value=false

terraform destroy
```

## Security Notes

- **No secrets in state files** — RDS password is stored in Secrets Manager; the state file contains only a reference.
- **Private subnets** — ECS tasks and RDS are never exposed to the public internet.
- **Security group least privilege** — each component only accepts traffic from the components that need to reach it.
- **Encryption in transit and at rest** — TLS 1.3 on the ALB (ELBSecurityPolicy-TLS13-1-2-2021-06), RDS storage encryption, Redis in-transit and at-rest encryption.
- **Multi-AZ** — RDS and Redis are both deployed across two Availability Zones for high availability.
- **`terraform.tfvars` should never be committed** — add it to `.gitignore`.
