# =============================================================================
# RDS PostgreSQL
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# Provisions a production-grade RDS PostgreSQL 15 instance with:
#   - Multi-AZ for high availability
#   - Encrypted storage at rest
#   - Automated backups (7-day retention)
#   - Storage autoscaling
#   - Deletion protection
#
# NOTE: pgvector is NOT a native RDS parameter — it is an extension that must
# be enabled after the database is created by running:
#   CREATE EXTENSION IF NOT EXISTS vector;
# See the README for the full post-apply migration steps.

# ---------------------------------------------------------------------------
# Random password for the RDS master user
# Stored in Secrets Manager (see secretsmanager.tf)
# ---------------------------------------------------------------------------

resource "random_password" "db" {
  length           = 32
  special          = true
  override_special = "!#$%&*()-_=+[]{}<>:?"
}

# ---------------------------------------------------------------------------
# DB Subnet Group — RDS must be placed in the private subnets
# ---------------------------------------------------------------------------

resource "aws_db_subnet_group" "main" {
  name        = "${local.name_prefix}-db-subnet-group"
  description = "RDS subnet group for ${local.name_prefix}"
  subnet_ids  = aws_subnet.private[*].id

  tags = {
    Name = "${local.name_prefix}-db-subnet-group"
  }
}

# ---------------------------------------------------------------------------
# DB Parameter Group
#
# Uses the postgres15 family. shared_preload_libraries is set to
# pg_stat_statements for query performance monitoring.
#
# pgvector is enabled via the SQL extension command (not a kernel parameter):
#   CREATE EXTENSION IF NOT EXISTS vector;
# This is idempotent and should be included in your Alembic initial migration.
# ---------------------------------------------------------------------------

resource "aws_db_parameter_group" "main" {
  name        = "${local.name_prefix}-pg15"
  family      = "postgres15"
  description = "Custom parameter group for ${local.name_prefix} PostgreSQL 15"

  parameter {
    name  = "shared_preload_libraries"
    value = "pg_stat_statements"
  }

  tags = {
    Name = "${local.name_prefix}-pg15"
  }
}

# ---------------------------------------------------------------------------
# RDS PostgreSQL Instance
# ---------------------------------------------------------------------------

resource "aws_db_instance" "main" {
  identifier = "${local.name_prefix}-db"

  # Engine
  engine         = "postgres"
  engine_version = "15"
  instance_class = var.db_instance_class

  # Database
  db_name  = var.db_name
  username = var.db_username
  password = random_password.db.result

  # Storage — autoscaling from 20 GiB up to 100 GiB
  allocated_storage     = 20
  max_allocated_storage = 100
  storage_type          = "gp3"
  storage_encrypted     = true

  # High Availability
  multi_az = true

  # Networking
  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false

  # Parameter group
  parameter_group_name = aws_db_parameter_group.main.name

  # Backups
  backup_retention_period = 7
  backup_window           = "03:00-04:00"
  maintenance_window      = "sun:05:00-sun:06:00"

  # Snapshots & Protection
  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.name_prefix}-db-final-snapshot"

  # Performance Insights
  performance_insights_enabled          = true
  performance_insights_retention_period = 7

  tags = {
    Name = "${local.name_prefix}-db"
  }
}
