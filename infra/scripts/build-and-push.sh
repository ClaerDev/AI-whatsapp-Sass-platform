#!/usr/bin/env bash
# =============================================================================
# build-and-push.sh
# Builds the API and Web Docker images, pushes them to ECR, and forces new
# ECS deployments for all three services (api, web, worker).
#
# Usage:
#   ./infra/scripts/build-and-push.sh [OPTIONS]
#
# Options:
#   --environment  ENV       staging|production (required)
#   --region       REGION    AWS region (default: us-east-1)
#   --tag          TAG       Image tag (default: current git SHA)
#   --project      NAME      Project name prefix (default: ai-receptionist)
#   --dry-run                Print commands without executing them
#   --skip-deploy            Build and push only — do not trigger ECS deployments
#   -h, --help               Show this help message
#
# Prerequisites:
#   - AWS CLI v2 installed and configured with appropriate credentials
#   - Docker daemon running
#   - git (for default tag from SHA)
#   - Caller needs ecr:GetAuthorizationToken, ecr:BatchCheckLayerAvailability,
#     ecr:PutImage, ecs:UpdateService, ecs:DescribeServices permissions
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
ENVIRONMENT=""
REGION="us-east-1"
TAG=""
PROJECT="ai-receptionist"
DRY_RUN=false
SKIP_DEPLOY=false

# Resolve project root (two levels above this script: infra/scripts/ → root)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
RESET='\033[0m'

info()    { echo -e "${CYAN}[INFO]${RESET}  $*"; }
success() { echo -e "${GREEN}[OK]${RESET}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${RESET}  $*"; }
error()   { echo -e "${RED}[ERROR]${RESET} $*" >&2; }
step()    { echo -e "\n${BOLD}▶  $*${RESET}"; }

# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
while [[ $# -gt 0 ]]; do
  case "$1" in
    --environment)
      ENVIRONMENT="$2"; shift 2 ;;
    --region)
      REGION="$2"; shift 2 ;;
    --tag)
      TAG="$2"; shift 2 ;;
    --project)
      PROJECT="$2"; shift 2 ;;
    --dry-run)
      DRY_RUN=true; shift ;;
    --skip-deploy)
      SKIP_DEPLOY=true; shift ;;
    -h|--help)
      sed -n '/^# Usage/,/^# Prerequisites/p' "$0" | sed 's/^# //' | sed 's/^#//'
      exit 0 ;;
    *)
      error "Unknown argument: $1"
      exit 1 ;;
  esac
done

# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
if [[ -z "${ENVIRONMENT}" ]]; then
  error "--environment is required (staging|production)"
  exit 1
fi

if [[ "${ENVIRONMENT}" != "staging" && "${ENVIRONMENT}" != "production" ]]; then
  error "--environment must be 'staging' or 'production', got: ${ENVIRONMENT}"
  exit 1
fi

# Default tag to git SHA if not provided
if [[ -z "${TAG}" ]]; then
  if command -v git &>/dev/null && git -C "${PROJECT_ROOT}" rev-parse --short HEAD &>/dev/null; then
    TAG="$(git -C "${PROJECT_ROOT}" rev-parse --short HEAD)"
    info "Using git SHA as image tag: ${TAG}"
  else
    error "--tag is required when git is not available"
    exit 1
  fi
fi

# ---------------------------------------------------------------------------
# Pre-flight checks (skipped in dry-run mode)
# ---------------------------------------------------------------------------
if [[ "${DRY_RUN}" == false ]]; then
  if ! command -v aws &>/dev/null; then
    error "AWS CLI not found. Install from https://aws.amazon.com/cli/"
    exit 1
  fi

  if ! command -v docker &>/dev/null; then
    error "Docker not found. Install from https://www.docker.com/"
    exit 1
  fi

  # Verify AWS credentials are available
  if ! aws sts get-caller-identity --region "${REGION}" &>/dev/null; then
    error "AWS credentials not configured or not valid. Run 'aws configure'."
    exit 1
  fi
fi

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
CLUSTER="${PROJECT}-${ENVIRONMENT}-cluster"

# run CMD [args...]
# Executes a shell command, or prints it in dry-run mode.
run() {
  if [[ "${DRY_RUN}" == true ]]; then
    echo -e "${YELLOW}[DRY-RUN]${RESET} $*"
  else
    eval "$@"
  fi
}

# run_aws [args...]
# Thin wrapper around run() for aws CLI calls.
run_aws() {
  run "aws $*"
}

# run_docker [args...]
run_docker() {
  run "docker $*"
}

# ---------------------------------------------------------------------------
# Resolve ECR repository URLs from Terraform outputs (or fall back to a
# deterministic naming convention so the script can work without Terraform).
# ---------------------------------------------------------------------------
resolve_ecr_url() {
  local service="$1"  # api | web

  local tf_dir="${PROJECT_ROOT}/infra/terraform"
  local output_name="${service}_ecr_url"

  if [[ "${DRY_RUN}" == false ]] && command -v terraform &>/dev/null && [[ -f "${tf_dir}/.terraform/environment" || -f "${tf_dir}/terraform.tfstate" ]]; then
    local url
    url=$(terraform -chdir="${tf_dir}" output -raw "${output_name}" 2>/dev/null || true)
    if [[ -n "${url}" ]]; then
      echo "${url}"
      return
    fi
  fi

  # Fallback: construct URL from account ID + region + conventional repo name
  local account_id
  if [[ "${DRY_RUN}" == false ]]; then
    account_id=$(aws sts get-caller-identity --query Account --output text --region "${REGION}")
  else
    account_id="ACCOUNT_ID"
  fi
  echo "${account_id}.dkr.ecr.${REGION}.amazonaws.com/${PROJECT}-${service}"
}

# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------
echo ""
echo -e "${CYAN}=================================================${RESET}"
echo -e "${CYAN}  AI Receptionist Platform — Build & Push       ${RESET}"
echo -e "${CYAN}=================================================${RESET}"
echo -e "  Project     : ${PROJECT}"
echo -e "  Environment : ${ENVIRONMENT}"
echo -e "  Region      : ${REGION}"
echo -e "  Tag         : ${TAG}"
echo -e "  Dry run     : ${DRY_RUN}"
echo -e "  Skip deploy : ${SKIP_DEPLOY}"
echo ""

if [[ "${DRY_RUN}" == true ]]; then
  warn "DRY-RUN mode: no changes will be made."
  echo ""
fi

# ---------------------------------------------------------------------------
# Step 1 — Authenticate Docker to ECR
# ---------------------------------------------------------------------------
step "Authenticating Docker to ECR (${REGION})"

if [[ "${DRY_RUN}" == false ]]; then
  ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text --region "${REGION}")
  ECR_REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"
  info "ECR registry: ${ECR_REGISTRY}"
  aws ecr get-login-password --region "${REGION}" \
    | docker login --username AWS --password-stdin "${ECR_REGISTRY}"
  success "Docker authenticated to ECR"
else
  run "aws ecr get-login-password --region ${REGION} | docker login --username AWS --password-stdin ACCOUNT_ID.dkr.ecr.${REGION}.amazonaws.com"
  ECR_REGISTRY="ACCOUNT_ID.dkr.ecr.${REGION}.amazonaws.com"
fi

# ---------------------------------------------------------------------------
# Step 2 — Resolve ECR repository URLs
# ---------------------------------------------------------------------------
step "Resolving ECR repository URLs"

API_ECR=$(resolve_ecr_url "api")
WEB_ECR=$(resolve_ecr_url "web")

info "API ECR  : ${API_ECR}"
info "Web ECR  : ${WEB_ECR}"

# ---------------------------------------------------------------------------
# Step 3 — Build and push API image
# ---------------------------------------------------------------------------
step "Building API image (tag: ${TAG})"

run_docker "build \
  -t ${API_ECR}:${TAG} \
  -t ${API_ECR}:latest \
  -f ${PROJECT_ROOT}/infra/Dockerfile.api \
  ${PROJECT_ROOT}/apps/api"

step "Pushing API image"
run_docker "push ${API_ECR}:${TAG}"
run_docker "push ${API_ECR}:latest"
success "API image pushed: ${API_ECR}:${TAG}"

# ---------------------------------------------------------------------------
# Step 4 — Build and push Web image
# ---------------------------------------------------------------------------
step "Building Web image (tag: ${TAG})"

run_docker "build \
  -t ${WEB_ECR}:${TAG} \
  -t ${WEB_ECR}:latest \
  -f ${PROJECT_ROOT}/infra/Dockerfile.web \
  ${PROJECT_ROOT}/apps/web"

step "Pushing Web image"
run_docker "push ${WEB_ECR}:${TAG}"
run_docker "push ${WEB_ECR}:latest"
success "Web image pushed: ${WEB_ECR}:${TAG}"

# ---------------------------------------------------------------------------
# Step 5 — Force new ECS deployments
# ---------------------------------------------------------------------------
if [[ "${SKIP_DEPLOY}" == true ]]; then
  warn "--skip-deploy set: skipping ECS service updates."
  echo ""
  echo -e "${GREEN}=================================================${RESET}"
  echo -e "${GREEN}  Build and push complete.                      ${RESET}"
  echo -e "${GREEN}=================================================${RESET}"
  exit 0
fi

step "Forcing new ECS deployments on cluster: ${CLUSTER}"

for SERVICE_SUFFIX in "api-service" "web-service" "worker-service"; do
  SERVICE_NAME="${PROJECT}-${ENVIRONMENT}-${SERVICE_SUFFIX}"
  info "Updating service: ${SERVICE_NAME}"
  run_aws "ecs update-service \
    --cluster ${CLUSTER} \
    --service ${SERVICE_NAME} \
    --force-new-deployment \
    --region ${REGION} \
    --output json > /dev/null"
  success "Triggered: ${SERVICE_NAME}"
done

# ---------------------------------------------------------------------------
# Wait for stability (optional — only in non-dry-run mode)
# ---------------------------------------------------------------------------
if [[ "${DRY_RUN}" == false ]]; then
  echo ""
  info "Waiting for services to reach steady state (this may take a few minutes)..."
  for SERVICE_SUFFIX in "api-service" "web-service" "worker-service"; do
    SERVICE_NAME="${PROJECT}-${ENVIRONMENT}-${SERVICE_SUFFIX}"
    info "Waiting for: ${SERVICE_NAME}"
    aws ecs wait services-stable \
      --cluster "${CLUSTER}" \
      --services "${SERVICE_NAME}" \
      --region "${REGION}" \
      && success "${SERVICE_NAME} is stable" \
      || warn "${SERVICE_NAME} did not reach stable state within the wait period — check the ECS console"
  done
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo ""
echo -e "${GREEN}=================================================${RESET}"
echo -e "${GREEN}  Deployment complete.                          ${RESET}"
echo -e "${GREEN}=================================================${RESET}"
echo ""
echo -e "  API image : ${API_ECR}:${TAG}"
echo -e "  Web image : ${WEB_ECR}:${TAG}"
echo -e "  Cluster   : ${CLUSTER}"
echo -e "  Tag       : ${TAG}"
echo ""
echo "To run Alembic migrations on the new deployment, see infra/terraform/README.md"
echo "(ECS Exec section)."
echo ""
