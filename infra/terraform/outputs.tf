# =============================================================================
# Outputs
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# Key values emitted after `terraform apply`. These are used when configuring
# the application (e.g. connecting ECS tasks to RDS, pushing images to ECR).

output "alb_dns_name" {
  description = "Public DNS name of the Application Load Balancer. Use this as the base URL for the platform."
  value       = aws_lb.main.dns_name
}

output "alb_arn" {
  description = "ARN of the Application Load Balancer."
  value       = aws_lb.main.arn
}

output "aws_region" {
  description = "AWS region where resources are deployed."
  value       = var.aws_region
}

output "rds_endpoint" {
  description = "Connection endpoint for the RDS PostgreSQL instance (host:port)."
  value       = aws_db_instance.main.endpoint
  sensitive   = true
}

output "rds_database_name" {
  description = "Name of the PostgreSQL database created inside the RDS instance."
  value       = aws_db_instance.main.db_name
}

output "api_ecr_url" {
  description = "ECR repository URL for the API (FastAPI) Docker image."
  value       = aws_ecr_repository.api.repository_url
}

output "web_ecr_url" {
  description = "ECR repository URL for the Web (Next.js) Docker image."
  value       = aws_ecr_repository.web.repository_url
}

output "ecs_cluster_name" {
  description = "Name of the ECS cluster running the platform services."
  value       = aws_ecs_cluster.main.name
}

output "redis_endpoint" {
  description = "Primary endpoint of the Redis ElastiCache replication group."
  value       = aws_elasticache_replication_group.main.primary_endpoint_address
  sensitive   = true
}

output "vpc_id" {
  description = "ID of the VPC created for the platform."
  value       = aws_vpc.main.id
}

output "private_subnet_ids" {
  description = "IDs of the private subnets (ECS tasks, RDS)."
  value       = aws_subnet.private[*].id
}

output "public_subnet_ids" {
  description = "IDs of the public subnets (ALB)."
  value       = aws_subnet.public[*].id
}
