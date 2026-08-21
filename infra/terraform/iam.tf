# =============================================================================
# IAM Roles and Policies
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# Two IAM roles are created for ECS:
#
#   Task Execution Role — used by the ECS agent to:
#     • Pull images from ECR
#     • Write logs to CloudWatch
#     • Retrieve secrets from Secrets Manager (injected as env vars)
#
#   Task Role — assumed by the running container to:
#     • Write logs and traces to CloudWatch / X-Ray
#     • Read objects from S3 (reserved for future document storage)

# ---------------------------------------------------------------------------
# ECS Task Execution Role
# ---------------------------------------------------------------------------

data "aws_iam_policy_document" "ecs_task_execution_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ecs_task_execution" {
  name               = "${local.name_prefix}-ecs-task-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_task_execution_assume.json

  tags = {
    Name = "${local.name_prefix}-ecs-task-execution"
  }
}

# Attach the AWS-managed policy covering ECR pull + CloudWatch logs
resource "aws_iam_role_policy_attachment" "ecs_task_execution_managed" {
  role       = aws_iam_role.ecs_task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# Inline policy to allow reading the specific Secrets Manager secrets
data "aws_iam_policy_document" "ecs_task_execution_secrets" {
  statement {
    sid    = "ReadSecretsManager"
    effect = "Allow"

    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:DescribeSecret",
    ]

    resources = [
      aws_secretsmanager_secret.db_credentials.arn,
      aws_secretsmanager_secret.redis_url.arn,
      aws_secretsmanager_secret.secret_key.arn,
      aws_secretsmanager_secret.openai_api_key.arn,
      aws_secretsmanager_secret.whatsapp_app_secret.arn,
      aws_secretsmanager_secret.whatsapp_webhook_verify_token.arn,
      aws_secretsmanager_secret.google_client_id.arn,
      aws_secretsmanager_secret.google_client_secret.arn,
      aws_secretsmanager_secret.nextauth_secret.arn,
    ]
  }
}

resource "aws_iam_role_policy" "ecs_task_execution_secrets" {
  name   = "${local.name_prefix}-ecs-secrets-read"
  role   = aws_iam_role.ecs_task_execution.id
  policy = data.aws_iam_policy_document.ecs_task_execution_secrets.json
}

# ---------------------------------------------------------------------------
# ECS Task Role (assumed by the running application container)
# ---------------------------------------------------------------------------

data "aws_iam_policy_document" "ecs_task_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ecs_task" {
  name               = "${local.name_prefix}-ecs-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_task_assume.json

  tags = {
    Name = "${local.name_prefix}-ecs-task"
  }
}

data "aws_iam_policy_document" "ecs_task_permissions" {
  # CloudWatch Logs — application containers write their own logs
  statement {
    sid    = "CloudWatchLogs"
    effect = "Allow"

    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
    ]

    resources = ["arn:aws:logs:${var.aws_region}:*:log-group:/ecs/${local.name_prefix}*"]
  }

  # X-Ray tracing — for distributed tracing via OpenTelemetry
  statement {
    sid    = "XRayWrite"
    effect = "Allow"

    actions = [
      "xray:PutTraceSegments",
      "xray:PutTelemetryRecords",
      "xray:GetSamplingRules",
      "xray:GetSamplingTargets",
    ]

    resources = ["*"]
  }

  # S3 Read — reserved for future document storage / knowledge base uploads
  statement {
    sid    = "S3ReadFuture"
    effect = "Allow"

    actions = [
      "s3:GetObject",
      "s3:ListBucket",
    ]

    # Restrict to project-namespaced buckets when created
    resources = [
      "arn:aws:s3:::${local.name_prefix}-*",
      "arn:aws:s3:::${local.name_prefix}-*/*",
    ]
  }
}

resource "aws_iam_role_policy" "ecs_task" {
  name   = "${local.name_prefix}-ecs-task-policy"
  role   = aws_iam_role.ecs_task.id
  policy = data.aws_iam_policy_document.ecs_task_permissions.json
}
