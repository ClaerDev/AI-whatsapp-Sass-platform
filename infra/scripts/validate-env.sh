#!/usr/bin/env bash
# =============================================================================
# validate-env.sh
# Validates a .env file against the list of required production variables.
# Reports missing variables and variables still set to CHANGE_ME_* placeholders.
#
# Usage:
#   ./infra/scripts/validate-env.sh <path-to-env-file>
#   ./infra/scripts/validate-env.sh apps/api/.env.production
#
# Exit codes:
#   0 — all required variables are present and have non-placeholder values
#   1 — one or more required variables are missing or still use a placeholder
#
# Intended use in CI (e.g. GitHub Actions):
#   - name: Validate API env file
#     run: ./infra/scripts/validate-env.sh apps/api/.env.production
# =============================================================================

set -euo pipefail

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
# Usage
# ---------------------------------------------------------------------------
usage() {
  echo "Usage: $0 <path-to-env-file>"
  echo ""
  echo "Validates that all required production environment variables are present"
  echo "in the given .env file and not set to CHANGE_ME_* placeholder values."
  echo ""
  echo "Examples:"
  echo "  $0 apps/api/.env.production"
  echo "  $0 apps/web/.env.production"
  echo ""
  echo "Exit code 0 = all required vars present and valid."
  echo "Exit code 1 = one or more vars missing or still using a placeholder."
  exit 0
}

if [[ $# -lt 1 || "$1" == "-h" || "$1" == "--help" ]]; then
  usage
fi

ENV_FILE="$1"

# ---------------------------------------------------------------------------
# Required variable lists
# ---------------------------------------------------------------------------
# These lists match the production environment templates:
#   apps/api/.env.production.example
#   apps/web/.env.production.example
#
# Variables are split by service so the same script can validate either file.
# The script auto-detects which list to use based on the variables present in
# the file, or you can target a specific list with --service api|web.

# API required variables — must be set and non-placeholder
API_REQUIRED_VARS=(
  # Application
  "ENVIRONMENT"
  "SECRET_KEY"
  "ALGORITHM"
  "ACCESS_TOKEN_EXPIRE_MINUTES"
  # Database
  "DATABASE_URL"
  "DATABASE_POOL_SIZE"
  "DATABASE_MAX_OVERFLOW"
  # Redis
  "REDIS_URL"
  # OpenAI
  "OPENAI_API_KEY"
  "OPENAI_MODEL"
  "OPENAI_EMBEDDING_MODEL"
  # WhatsApp
  "WHATSAPP_API_URL"
  "WHATSAPP_WEBHOOK_VERIFY_TOKEN"
  "WHATSAPP_APP_SECRET"
  # Google Calendar
  "GOOGLE_CLIENT_ID"
  "GOOGLE_CLIENT_SECRET"
  "GOOGLE_REDIRECT_URI"
  # CORS
  "CORS_ORIGINS"
  # Security
  "FORCE_HTTPS"
  "ENCRYPTION_KEY_ITERATIONS"
  # Vector Search
  "VECTOR_DIMENSION"
  "VECTOR_SIMILARITY_THRESHOLD"
  "VECTOR_TOP_K"
  # AI Agent
  "AI_TEMPERATURE"
  "AI_MAX_TOKENS"
  "AI_HANDOVER_CONFIDENCE_THRESHOLD"
  # Rate Limiting
  "RATE_LIMIT_PER_MINUTE"
  "RATE_LIMIT_PER_HOUR"
  # File Upload
  "MAX_UPLOAD_SIZE_MB"
  "ALLOWED_DOCUMENT_TYPES"
  # Job queue
  "JOB_MAX_RETRIES"
  "JOB_RETRY_DELAY_SECONDS"
)

# Web (Next.js) required variables
WEB_REQUIRED_VARS=(
  "NODE_ENV"
  "NEXT_PUBLIC_API_URL"
  "NEXT_PUBLIC_API_VERSION"
  "NEXTAUTH_URL"
  "NEXTAUTH_SECRET"
)

# ---------------------------------------------------------------------------
# Parse --service flag (optional — auto-detect if not provided)
# ---------------------------------------------------------------------------
SERVICE=""
if [[ $# -ge 2 ]]; then
  case "$2" in
    --service)
      SERVICE="$3" ;;
    --service=*)
      SERVICE="${2#--service=}" ;;
  esac
fi

# ---------------------------------------------------------------------------
# Validate the file exists
# ---------------------------------------------------------------------------
if [[ ! -f "${ENV_FILE}" ]]; then
  error "File not found: ${ENV_FILE}"
  exit 1
fi

# ---------------------------------------------------------------------------
# Load the env file into an associative array
# Skip blank lines and comment lines (# ...)
# ---------------------------------------------------------------------------
declare -A ENV_VARS

while IFS= read -r line || [[ -n "${line}" ]]; do
  # Skip blank lines and comments
  [[ -z "${line}" || "${line}" =~ ^[[:space:]]*# ]] && continue

  # Only process KEY=VALUE lines
  if [[ "${line}" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
    key="${BASH_REMATCH[1]}"
    value="${BASH_REMATCH[2]}"
    # Strip surrounding quotes if present
    value="${value#\"}"
    value="${value%\"}"
    value="${value#\'}"
    value="${value%\'}"
    ENV_VARS["${key}"]="${value}"
  fi
done < "${ENV_FILE}"

# ---------------------------------------------------------------------------
# Auto-detect service type
# ---------------------------------------------------------------------------
if [[ -z "${SERVICE}" ]]; then
  if [[ -v ENV_VARS["NEXTAUTH_SECRET"] || -v ENV_VARS["NEXT_PUBLIC_API_URL"] ]]; then
    SERVICE="web"
  else
    SERVICE="api"
  fi
  info "Auto-detected service type: ${SERVICE}"
fi

case "${SERVICE}" in
  api)
    REQUIRED_VARS=("${API_REQUIRED_VARS[@]}") ;;
  web)
    REQUIRED_VARS=("${WEB_REQUIRED_VARS[@]}") ;;
  *)
    error "Unknown service type '${SERVICE}'. Use 'api' or 'web'."
    exit 1 ;;
esac

# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------
echo ""
echo -e "${CYAN}=================================================${RESET}"
echo -e "${CYAN}  Environment Variable Validator                 ${RESET}"
echo -e "${CYAN}=================================================${RESET}"
info "File    : ${ENV_FILE}"
info "Service : ${SERVICE}"
info "Vars    : checking ${#REQUIRED_VARS[@]} required variables"
echo ""

# ---------------------------------------------------------------------------
# Validation pass
# ---------------------------------------------------------------------------
MISSING=()
PLACEHOLDER=()

for var in "${REQUIRED_VARS[@]}"; do
  if [[ ! -v ENV_VARS["${var}"] ]]; then
    MISSING+=("${var}")
  else
    val="${ENV_VARS[${var}]}"
    # Flag empty values and any value that starts with CHANGE_ME
    if [[ -z "${val}" || "${val}" == CHANGE_ME* ]]; then
      PLACEHOLDER+=("${var}=${val:-<empty>}")
    fi
  fi
done

# ---------------------------------------------------------------------------
# Report results
# ---------------------------------------------------------------------------
FAILED=false

if [[ ${#MISSING[@]} -gt 0 ]]; then
  FAILED=true
  echo -e "${RED}MISSING variables (not present in the file):${RESET}"
  for var in "${MISSING[@]}"; do
    echo -e "  ${RED}✗${RESET} ${var}"
  done
  echo ""
fi

if [[ ${#PLACEHOLDER[@]} -gt 0 ]]; then
  FAILED=true
  echo -e "${YELLOW}PLACEHOLDER values (must be replaced before deployment):${RESET}"
  for entry in "${PLACEHOLDER[@]}"; do
    echo -e "  ${YELLOW}!${RESET} ${entry}"
  done
  echo ""
fi

if [[ "${FAILED}" == true ]]; then
  # Print a summary of variables that passed for context
  PASSED=$(( ${#REQUIRED_VARS[@]} - ${#MISSING[@]} - ${#PLACEHOLDER[@]} ))
  error "Validation FAILED: ${#MISSING[@]} missing, ${#PLACEHOLDER[@]} placeholder(s) found."
  echo ""
  echo -e "  Total required : ${#REQUIRED_VARS[@]}"
  echo -e "  ${GREEN}Passed         : ${PASSED}${RESET}"
  echo -e "  ${RED}Missing        : ${#MISSING[@]}${RESET}"
  echo -e "  ${YELLOW}Placeholder    : ${#PLACEHOLDER[@]}${RESET}"
  echo ""
  echo "See apps/api/.env.production.example (or apps/web/.env.production.example)"
  echo "for the full list of required variables and their documentation."
  echo "See infra/secrets-management.md for how to populate secrets."
  exit 1
fi

# ---------------------------------------------------------------------------
# All checks passed
# ---------------------------------------------------------------------------
success "All ${#REQUIRED_VARS[@]} required variables are present and have non-placeholder values."
echo ""
echo -e "${GREEN}=================================================${RESET}"
echo -e "${GREEN}  Validation PASSED — safe to deploy.           ${RESET}"
echo -e "${GREEN}=================================================${RESET}"
echo ""
