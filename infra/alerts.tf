# Everything that tells a person about a problem, by e-mail.

locals {
  # Amazon counts its uptime checks in this region only, wherever the server stands.
  uptime_region = "us-east-1"
  checks = {
    website = { host = var.domain, path = "/" }
    api     = { host = "api.${var.domain}", path = "/health" }
  }
}

resource "aws_sns_topic" "alerts" {
  for_each = toset([var.region, local.uptime_region])
  region   = each.key
  name     = "tillkeeper-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  for_each  = aws_sns_topic.alerts
  region    = each.key
  topic_arn = each.value.arn
  protocol  = "email"
  endpoint  = var.email
}

# From outside: do the website and the API answer?

resource "aws_route53_health_check" "up" {
  for_each          = local.checks
  type              = "HTTPS"
  fqdn              = each.value.host
  port              = 443
  resource_path     = each.value.path
  request_interval  = 30
  failure_threshold = 3
  tags              = { Name = "tillkeeper ${each.key}" }
}

resource "aws_cloudwatch_metric_alarm" "down" {
  for_each            = local.checks
  region              = local.uptime_region
  alarm_name          = "tillkeeper ${each.key} is down"
  alarm_description   = "https://${each.value.host}${each.value.path} does not answer. See docs/runbook.md"
  namespace           = "AWS/Route53"
  metric_name         = "HealthCheckStatus"
  dimensions          = { HealthCheckId = aws_route53_health_check.up[each.key].id }
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 2
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts[local.uptime_region].arn]
  ok_actions          = [aws_sns_topic.alerts[local.uptime_region].arn]
}

# From inside: infra/watch.sh sends these numbers every 5 minutes. No news is bad news.

resource "aws_cloudwatch_metric_alarm" "inside" {
  for_each = {
    AlertsFiring = { most = 0, says = "An alert is on. Look at the dashboards and docs/runbook.md" }
    DiskUsed     = { most = 80, says = "The data disk is more than 80% full" }
  }
  alarm_name          = "tillkeeper ${each.key}"
  alarm_description   = each.value.says
  namespace           = "Tillkeeper"
  metric_name         = each.key
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 3
  comparison_operator = "GreaterThanThreshold"
  threshold           = each.value.most
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts[var.region].arn]
  ok_actions          = [aws_sns_topic.alerts[var.region].arn]
}

# If the hardware under the server fails, move it to another one.

resource "aws_cloudwatch_metric_alarm" "hardware" {
  alarm_name          = "tillkeeper hardware"
  alarm_description   = "The machine under the server failed. It is moved by itself"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = { InstanceId = aws_instance.server.id }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  alarm_actions = [
    "arn:aws:automate:${var.region}:ec2:recover",
    aws_sns_topic.alerts[var.region].arn,
  ]
}

resource "aws_budgets_budget" "month" {
  name         = "tillkeeper"
  budget_type  = "COST"
  time_unit    = "MONTHLY"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"

  dynamic "notification" {
    for_each = { ACTUAL = 80, FORECASTED = 100 }
    content {
      notification_type          = notification.key
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      comparison_operator        = "GREATER_THAN"
      subscriber_email_addresses = [var.email]
    }
  }
}
