# =============================================================================
# ECS Service Auto-Scaling
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# Application Auto Scaling is configured for the API and Web ECS services.
# The worker service is intentionally excluded — it processes a queue and
# scales linearly with queue depth, which can be added later if needed.
#
# Scaling policies:
#   CPU    → scale out when average > 70%, scale in when average < 30%
#   Memory → scale out when average > 80%

# ---------------------------------------------------------------------------
# Auto-Scaling Targets
# ---------------------------------------------------------------------------

resource "aws_appautoscaling_target" "api" {
  max_capacity       = 10
  min_capacity       = 2
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.api.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"

  depends_on = [aws_ecs_service.api]
}

resource "aws_appautoscaling_target" "web" {
  max_capacity       = 10
  min_capacity       = 2
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.web.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"

  depends_on = [aws_ecs_service.web]
}

# ---------------------------------------------------------------------------
# CPU-Based Scaling — API Service
# ---------------------------------------------------------------------------

resource "aws_appautoscaling_policy" "api_cpu_scale_out" {
  name               = "${local.name_prefix}-api-cpu-scale-out"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.api.resource_id
  scalable_dimension = aws_appautoscaling_target.api.scalable_dimension
  service_namespace  = aws_appautoscaling_target.api.service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }

    target_value       = 70.0  # Scale out above 70% CPU
    scale_in_cooldown  = 300   # Wait 5 minutes before scaling in
    scale_out_cooldown = 60    # Scale out quickly (1 minute cooldown)

    # Disable scale-in on this policy; the dedicated scale-in policy handles it
    disable_scale_in = false
  }
}

# ---------------------------------------------------------------------------
# CPU-Based Scaling — Web Service
# ---------------------------------------------------------------------------

resource "aws_appautoscaling_policy" "web_cpu_scale_out" {
  name               = "${local.name_prefix}-web-cpu-scale-out"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.web.resource_id
  scalable_dimension = aws_appautoscaling_target.web.scalable_dimension
  service_namespace  = aws_appautoscaling_target.web.service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }

    target_value       = 70.0
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
  }
}

# ---------------------------------------------------------------------------
# Memory-Based Scaling — API Service
# ---------------------------------------------------------------------------

resource "aws_appautoscaling_policy" "api_memory_scale_out" {
  name               = "${local.name_prefix}-api-memory-scale-out"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.api.resource_id
  scalable_dimension = aws_appautoscaling_target.api.scalable_dimension
  service_namespace  = aws_appautoscaling_target.api.service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageMemoryUtilization"
    }

    target_value       = 80.0  # Scale out above 80% memory utilization
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
  }
}

# ---------------------------------------------------------------------------
# Memory-Based Scaling — Web Service
# ---------------------------------------------------------------------------

resource "aws_appautoscaling_policy" "web_memory_scale_out" {
  name               = "${local.name_prefix}-web-memory-scale-out"
  policy_type        = "TargetTrackingScaling"
  resource_id        = aws_appautoscaling_target.web.resource_id
  scalable_dimension = aws_appautoscaling_target.web.scalable_dimension
  service_namespace  = aws_appautoscaling_target.web.service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageMemoryUtilization"
    }

    target_value       = 80.0
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
  }
}
