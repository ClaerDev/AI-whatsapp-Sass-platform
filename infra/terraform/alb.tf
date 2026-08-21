# =============================================================================
# Application Load Balancer
# AI Receptionist Platform - AWS Infrastructure
# =============================================================================
#
# A single internet-facing ALB handles all HTTPS traffic and routes by path:
#
#   /api/*   → API target group (FastAPI, port 8000)
#   /health* → API target group (FastAPI health check)
#   /*       → Web target group (Next.js, port 3000)  [default]
#
# HTTP (port 80) is permanently redirected to HTTPS (301).

# ---------------------------------------------------------------------------
# Application Load Balancer
# ---------------------------------------------------------------------------

resource "aws_lb" "main" {
  name               = "${local.name_prefix}-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = aws_subnet.public[*].id

  enable_deletion_protection = true
  enable_http2               = true

  access_logs {
    bucket  = ""   # Set to an S3 bucket name to enable access logging
    enabled = false
  }

  tags = {
    Name = "${local.name_prefix}-alb"
  }
}

# ---------------------------------------------------------------------------
# Target Group: API (FastAPI on port 8000)
# ---------------------------------------------------------------------------

resource "aws_lb_target_group" "api" {
  name        = "${local.name_prefix}-api-tg"
  port        = 8000
  protocol    = "HTTP"
  vpc_id      = aws_vpc.main.id
  target_type = "ip" # Required for Fargate (awsvpc network mode)

  health_check {
    enabled             = true
    path                = "/health"
    port                = "traffic-port"
    protocol            = "HTTP"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  deregistration_delay = 30

  tags = {
    Name    = "${local.name_prefix}-api-tg"
    Service = "api"
  }
}

# ---------------------------------------------------------------------------
# Target Group: Web (Next.js on port 3000)
# ---------------------------------------------------------------------------

resource "aws_lb_target_group" "web" {
  name        = "${local.name_prefix}-web-tg"
  port        = 3000
  protocol    = "HTTP"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"

  health_check {
    enabled             = true
    path                = "/"
    port                = "traffic-port"
    protocol            = "HTTP"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  deregistration_delay = 30

  tags = {
    Name    = "${local.name_prefix}-web-tg"
    Service = "web"
  }
}

# ---------------------------------------------------------------------------
# HTTP Listener (port 80) → permanent redirect to HTTPS
# ---------------------------------------------------------------------------

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"

    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }

  tags = {
    Name = "${local.name_prefix}-http-listener"
  }
}

# ---------------------------------------------------------------------------
# HTTPS Listener (port 443) — routes by path prefix
# ---------------------------------------------------------------------------

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.main.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.certificate_arn

  # Default action: forward to the web (Next.js) target group
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.web.arn
  }

  tags = {
    Name = "${local.name_prefix}-https-listener"
  }
}

# ---------------------------------------------------------------------------
# Listener Rules — path-based routing on the HTTPS listener
# ---------------------------------------------------------------------------

# Route /api/* to the FastAPI backend
resource "aws_lb_listener_rule" "api" {
  listener_arn = aws_lb_listener.https.arn
  priority     = 100

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }

  condition {
    path_pattern {
      values = ["/api/*"]
    }
  }

  tags = {
    Name = "${local.name_prefix}-api-rule"
  }
}

# Route /health and /health/* to the FastAPI backend
resource "aws_lb_listener_rule" "health" {
  listener_arn = aws_lb_listener.https.arn
  priority     = 90

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }

  condition {
    path_pattern {
      values = ["/health", "/health/*"]
    }
  }

  tags = {
    Name = "${local.name_prefix}-health-rule"
  }
}
