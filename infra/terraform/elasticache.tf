# =============================================================================
# ElastiCache Redis
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# Provisions a Redis 7 replication group for:
#   - ARQ background task queue
#   - Application-level caching (business config, session data)
#
# The replication group provides automatic failover with a primary and one
# replica for high availability.

# ---------------------------------------------------------------------------
# ElastiCache Subnet Group — Redis must be placed in the private subnets
# ---------------------------------------------------------------------------

resource "aws_elasticache_subnet_group" "main" {
  name        = "${local.name_prefix}-redis-subnet-group"
  description = "ElastiCache subnet group for ${local.name_prefix}"
  subnet_ids  = aws_subnet.private[*].id

  tags = {
    Name = "${local.name_prefix}-redis-subnet-group"
  }
}

# ---------------------------------------------------------------------------
# Redis Replication Group
#
# Two cache nodes (primary + replica) with:
#   - Automatic failover enabled
#   - Encryption at rest and in transit
#   - Redis 7.x engine
# ---------------------------------------------------------------------------

resource "aws_elasticache_replication_group" "main" {
  replication_group_id = "${local.name_prefix}-redis"
  description          = "Redis replication group for ${local.name_prefix}"

  # Engine
  engine               = "redis"
  engine_version       = "7.0"
  node_type            = "cache.t3.micro"
  parameter_group_name = "default.redis7"
  port                 = 6379

  # Cluster configuration — single shard with a replica
  num_cache_clusters         = 2
  automatic_failover_enabled = true
  multi_az_enabled           = true

  # Networking
  subnet_group_name  = aws_elasticache_subnet_group.main.name
  security_group_ids = [aws_security_group.redis.id]

  # Security
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true

  # Maintenance
  maintenance_window       = "sun:06:00-sun:07:00"
  snapshot_retention_limit = 3
  snapshot_window          = "04:00-05:00"

  apply_immediately = false

  tags = {
    Name = "${local.name_prefix}-redis"
  }
}
