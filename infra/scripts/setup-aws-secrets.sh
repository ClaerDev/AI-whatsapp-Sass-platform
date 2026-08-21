#!/usr/bin/env bash
# =============================================================================
# setup-aws-secrets.sh
# Creates all required AWS Secrets Manager secrets for the AI Receptionist
# Platform with placeholder values. Run this once per environment, then update
# each secret with its real value using the instructions printed at the end.
#
# Usage:
#   ./infra/scripts/setup-aws-secrets.sh [OPTIONS]
#
# Options:
#   --region REGION          AWS region (default: us-east-1)
#   --environment ENV        Deployment environment (default: production)
#   --project PROJECT        Project name prefix (default: ai-receptionist)
#   --dry-run                Print commands without executing them
#   -h, --help               Show this help message
#
# Requirements:
#   - AWS CLI v2 installed and configured
#   - Caller must have secretsmanager:CreateSecret and
#     secretsmanager:PutSecretValue permissions
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
REGION="us-east-1"
ENVIRONMENT="production"
PROJECT="ai-receptionist"
DRY_RUN=false

# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
RESET='\033[0m'

info()    { echo -e "${CYAN}[INFO]${RESET}  $*"; }
success() { echo -e "${GREEN}[OK]${RESET}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${RESET}  $*"; }
error()   { echo -e "${RED}[ERROR]${RESET} $*" >&2; }

# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
while [[ $# -gt 0 ]]; do
  case "$1" in
    --region)
      REGION="$2"; shift 2 ;;
    --environment)
      ENVIRONMENT="$2"; shift 2 ;;
    --project)
      PROJECT="$2"; shift 2 ;;
    --dry-run)
      DRY_RUN=true; shift ;;
    -h|--help)
      sed -n '/^# Usage/,/^# Requirements/p' "$0" | sed 's/^# //' | sed 's/^#//'
      exit 0 ;;
    *)
      error "Unknown argument: $1"
      exit 1 ;;
  esac
done

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
PREFIX="${PROJECT}/${ENVIRONMENT}"

# run_aws [args...]
# Executes an AWS CLI command, or prints it when --dry-run is set.
run_aws() {
  if [[ "${DRY_RUN}" == true ]]; then
    echo -e "${YELLOW}[DRY-RUN]${RESET} aws $*"
  else
    aws "$@"
  fi
}

# secret_exists NAME
# Returns 0 if the secret already exists in Secrets Manager, 1 otherwise.
secret_exists() {
  local name="$1"
  aws secretsmanager describe-secret \
    --secret-id "${name}" \
    --region "${REGION}" \
    --output text \
    --query "Name" \
    2>/dev/null | grep -q "^${name}$"
}

# create_or_update_secret NAME DESCRIPTION PLACEHOLDER
# Creates the secret if it does not exist; updates the placeholder value if
# it already exists (idempotent). In dry-run mode only prints the commands.
create_or_update_secret() {
  local name="$1"
  local description="$2"
  local placeholder="${3:-PLACEHOLDER_REPLACE_ME}"

  if [[ "${DRY_RUN}" == true ]]; then
    run_aws secretsmanager create-secret \
      --name "${name}" \
      --description "${description}" \
      --secret-string "${placeholder}" \
      --region "${REGION}"
    return
  fi

  if secret_exists "${name}"; then
    warn "Secret '${name}' already exists — updating placeholder value."
    run_aws secretsmanager put-secret-value \
      --secret-id "${name}" \
      --secret-string "${placeholder}" \
      --region "${REGION}" > /dev/null
    success "Updated: ${name}"
  else
    run_aws secretsmanager create-secret \
      --name "${name}" \
      --description "${description}" \
      --secret-string "${placeholder}" \
      --region "${REGION}" > /dev/null
    success "Created: ${name}"
  fi
}

# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------
if [[ "${DRY_RUN}" == false ]]; then
  if ! command -v aws &>/dev/null; then
    error "AWS CLI not found. Install from https://aws.amazon.com/cli/"
    exit 1
  fi

  # Verify credentials are available
  if ! aws sts get-caller-identity --region "${REGION}" &>/dev/null; then
    error "AWS credentials not configured or not valid. Run 'aws configure'."
    exit 1
  fi
fi

# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------
echo ""
echo -e "${CYAN}=================================================${RESET}"
echo -e "${CYAN}  AI Receptionist Platform — Secrets Bootstrap  ${RESET}"
echo -e "${CYAN}=================================================${RESET}"
echo -e "  Project     : ${PROJECT}"
echo -e "  Environment : ${ENVIRONMENT}"
echo -e "  Region      : ${REGION}"
echo -e "  Dry run     : ${DRY_RUN}"
echo -e "  Secret path : ${PREFIX}/<name>"
echo ""

if [[ "${DRY_RUN}" == true ]]; then
  warn "DRY-RUN mode: no changes will be made to AWS."
  echo ""
fi

# ---------------------------------------------------------------------------
# Secret definitions
# ---------------------------------------------------------------------------
info "Creating/verifying secrets in AWS Secrets Manager..."
echo ""

create_or_update_secret \
  "${PREFIX}/secret-key" \
  "JWT signing and AES encryption key for the API service. Generate with: openssl rand -hex 32" \
  "PLACEHOLDER_REPLACE_ME"

create_or_update_secret \
  "${PREFIX}/database-url" \
  "Full PostgreSQL connection string including credentials. Format: postgresql+asyncpg://USER:PASS@RDS_ENDPOINT:5432/ai_receptionist" \
  "PLACEHOLDER_REPLACE_ME"

create_or_update_secret \
  "${PREFIX}/redis-url" \
  "Redis/ElastiCache connection string with TLS and optional AUTH token. Format: rediss://ELASTICACHE_ENDPOINT:6379" \
  "PLACEHOLDER_REPLACE_ME"

create_or_update_secret \
  "${PREFIX}/openai-api-key" \
  "OpenAI API key used by the AI agent service for LLM completions and embeddings." \
  "PLACEHOLDER_REPLACE_ME"

create_or_update_secret \
  "${PREFIX}/whatsapp-app-secret" \
  "WhatsApp Business Platform app secret used to verify webhook payload signatures." \
  "PLACEHOLDER_REPLACE_ME"

create_or_update_secret \
  "${PREFIX}/whatsapp-webhook-verify-token" \
  "Verification token used during the WhatsApp webhook setup handshake." \
  "PLACEHOLDER_REPLACE_ME"

create_or_update_secret \
  "${PREFIX}/google-client-id" \
  "Google OAuth 2.0 client ID for Google Calendar API integration." \
  "PLACEHOLDER_REPLACE_ME"

create_or_update_secret \
  "${PREFIX}/google-client-secret" \
  "Google OAuth 2.0 client secret for Google Calendar API integration." \
  "PLACEHOLDER_REPLACE_ME"

create_or_update_secret \
  "${PREFIX}/nextauth-secret" \
  "NextAuth.js session encryption secret for the web dashboard. Generate with: openssl rand -hex 32" \
  "PLACEHOLDER_REPLACE_ME"

echo ""
# ---------------------------------------------------------------------------
# Post-creation instructions
# ---------------------------------------------------------------------------
echo -e "${GREEN}=================================================${RESET}"
echo -e "${GREEN}  All secrets created/verified successfully.     ${RESET}"
echo -e "${GREEN}=================================================${RESET}"
echo ""
echo -e "Next steps — update each secret with its real value:"
echo ""
echo -e "  ${YELLOW}aws secretsmanager put-secret-value \\${RESET}"
echo -e "  ${YELLOW}  --secret-id \"${PREFIX}/secret-key\" \\${RESET}"
echo -e "  ${YELLOW}  --secret-string \"\$(openssl rand -hex 32)\" \\${RESET}"
echo -e "  ${YELLOW}  --region ${REGION}${RESET}"
echo ""
echo "Repeat the command above for each secret, substituting the secret-id"
echo "and --secret-string with the real value:"
echo ""

SECRETS=(
  "${PREFIX}/secret-key                         | openssl rand -hex 32"
  "${PREFIX}/database-url                       | postgresql+asyncpg://user:pass@rds-endpoint:5432/ai_receptionist"
  "${PREFIX}/redis-url                          | rediss://elasticache-endpoint:6379"
  "${PREFIX}/openai-api-key                     | sk-... (from platform.openai.com)"
  "${PREFIX}/whatsapp-app-secret                | (from Meta Developer Console)"
  "${PREFIX}/whatsapp-webhook-verify-token      | (choose a random string)"
  "${PREFIX}/google-client-id                   | (from Google Cloud Console)"
  "${PREFIX}/google-client-secret               | (from Google Cloud Console)"
  "${PREFIX}/nextauth-secret                    | openssl rand -hex 32"
)

for entry in "${SECRETS[@]}"; do
  echo -e "  ${CYAN}${entry}${RESET}"
done

echo ""
echo "See infra/secrets-management.md for full details on ECS task definition"
echo "integration, secret rotation, and IAM permissions."
echo ""
