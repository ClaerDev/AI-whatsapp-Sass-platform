# =============================================================================
# Input Variables
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# All configurable parameters for the infrastructure. Sensible defaults are
# provided for most variables; required variables (certificate_arn) must be
# supplied via terraform.tfvars or environment variables.

# ---------------------------------------------------------------------------
# General
# ---------------------------------------------------------------------------

variable "aws_region" {
  description = "AWS region where all resources will be created"
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Deployment environment name (e.g. production, staging)"
  type        = string
  default     = "production"

  validation {
    condition     = contains(["production", "staging", "development"], var.environment)
    error_message = "environment must be one of: production, staging, development"
  }
}

variable "project_name" {
  description = "Short project identifier used as a prefix in resource names"
  type        = string
  default     = "ai-receptionist"
}

# ---------------------------------------------------------------------------
# Networking
# ---------------------------------------------------------------------------

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for the public subnets (one per AZ). Used by the ALB."
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]
}

variable "private_subnet_cidrs" {
  description = "CIDR blocks for the private subnets (one per AZ). Used by ECS tasks and RDS."
  type        = list(string)
  default     = ["10.0.10.0/24", "10.0.11.0/24"]
}

# ---------------------------------------------------------------------------
# Database (RDS)
# ---------------------------------------------------------------------------

variable "db_instance_class" {
  description = "RDS instance class"
  type        = string
  default     = "db.t3.medium"
}

variable "db_name" {
  description = "Name of the initial database to create inside the RDS instance"
  type        = string
  default     = "ai_receptionist"
}

variable "db_username" {
  description = "Master username for the RDS PostgreSQL instance"
  type        = string
  default     = "postgres"
}

# ---------------------------------------------------------------------------
# ECS Task Sizing
# ---------------------------------------------------------------------------

variable "api_cpu" {
  description = "CPU units for the API Fargate task (1 vCPU = 1024 units)"
  type        = number
  default     = 512
}

variable "api_memory" {
  description = "Memory (MiB) for the API Fargate task"
  type        = number
  default     = 1024
}

variable "web_cpu" {
  description = "CPU units for the Web (Next.js) Fargate task"
  type        = number
  default     = 256
}

variable "web_memory" {
  description = "Memory (MiB) for the Web (Next.js) Fargate task"
  type        = number
  default     = 512
}

variable "worker_cpu" {
  description = "CPU units for the background worker Fargate task"
  type        = number
  default     = 256
}

variable "worker_memory" {
  description = "Memory (MiB) for the background worker Fargate task"
  type        = number
  default     = 512
}

# ---------------------------------------------------------------------------
# ECS Service Scaling
# ---------------------------------------------------------------------------

variable "api_desired_count" {
  description = "Desired number of API ECS service tasks"
  type        = number
  default     = 2
}

variable "web_desired_count" {
  description = "Desired number of Web ECS service tasks"
  type        = number
  default     = 2
}

# ---------------------------------------------------------------------------
# TLS / DNS
# ---------------------------------------------------------------------------

variable "certificate_arn" {
  description = "ARN of the ACM certificate to use for HTTPS on the ALB. Must exist in the same region."
  type        = string
}

variable "domain_name" {
  description = "Optional custom domain name. If provided, a Route53 A record will be created pointing to the ALB."
  type        = string
  default     = ""
}
