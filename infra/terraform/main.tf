# =============================================================================
# Main Terraform Configuration
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# This root module configures the AWS provider, Terraform backend, and common
# resource tagging. It ties together all child modules (networking, compute,
# data stores, security, etc.).

terraform {
  required_version = ">= 1.5"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }

  # ---------------------------------------------------------------------------
  # S3 Backend Configuration (uncomment and fill in before running in production)
  # ---------------------------------------------------------------------------
  # backend "s3" {
  #   bucket         = "<your-terraform-state-bucket>"
  #   key            = "ai-receptionist/terraform.tfstate"
  #   region         = "us-east-1"
  #   dynamodb_table = "<your-terraform-lock-table>"
  #   encrypt        = true
  # }
}

# ---------------------------------------------------------------------------
# AWS Provider
# ---------------------------------------------------------------------------
provider "aws" {
  region = var.aws_region

  default_tags {
    tags = local.tags
  }
}

# ---------------------------------------------------------------------------
# Common resource tags applied to all resources via provider default_tags
# ---------------------------------------------------------------------------
locals {
  tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "terraform"
    Repository  = "ai-receptionist-platform"
  }

  # Naming prefix used consistently across all resources
  name_prefix = "${var.project_name}-${var.environment}"
}
