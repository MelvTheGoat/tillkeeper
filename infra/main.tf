# One small server that runs the website and a sandbox, on test money. Nothing here has been created
# yet: `make infra` only checks these files. See docs/operations.md.

terraform {
  required_version = ">= 1.7"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "tillkeeper" }
  }
}

data "aws_caller_identity" "me" {}

data "aws_availability_zones" "open" {
  state = "available"
}

data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

# The network. Only web traffic comes in. There is no SSH: people log in through Session Manager.

resource "aws_vpc" "main" {
  cidr_block           = "10.40.0.0/24"
  enable_dns_hostnames = true
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
}

resource "aws_subnet" "main" {
  vpc_id            = aws_vpc.main.id
  cidr_block        = "10.40.0.0/26"
  availability_zone = data.aws_availability_zones.open.names[0]
}

resource "aws_route_table" "main" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
}

resource "aws_route_table_association" "main" {
  subnet_id      = aws_subnet.main.id
  route_table_id = aws_route_table.main.id
}

resource "aws_security_group" "web" {
  name        = "tillkeeper-web"
  description = "Web traffic in, everything out"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each          = toset(["80", "443"])
  security_group_id = aws_security_group.web.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = tonumber(each.key)
  to_port           = tonumber(each.key)
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.web.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

# The machine, and a disk of its own for everything that must not be lost.

resource "aws_instance" "server" {
  ami                    = data.aws_ssm_parameter.ubuntu.value
  instance_type          = var.machine
  subnet_id              = aws_subnet.main.id
  vpc_security_group_ids = [aws_security_group.web.id]
  iam_instance_profile   = aws_iam_instance_profile.server.name
  user_data = templatefile("${path.module}/first_start.sh", {
    disk       = replace(aws_ebs_volume.data.id, "-", "")
    domain     = var.domain
    email      = var.email
    region     = var.region
    repository = var.repository
    secret     = aws_secretsmanager_secret.keys.name
  })

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
    volume_size = 20
  }

  # The rights of the machine are for the machine. With one hop, no container can ask for them.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  # A newer system image must not replace a running server. Do that on purpose, with `-replace`.
  lifecycle {
    ignore_changes = [ami, user_data]
  }
}

resource "aws_eip" "server" {
  instance = aws_instance.server.id
  domain   = "vpc"
}

resource "aws_ebs_volume" "data" {
  availability_zone = aws_subnet.main.availability_zone
  size              = 40
  type              = "gp3"
  encrypted         = true
  tags              = { backup = "tillkeeper" }

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_volume_attachment" "data" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.data.id
  instance_id = aws_instance.server.id
}

# Backups: a picture of the whole disk every 6 hours, kept for a week.

resource "aws_dlm_lifecycle_policy" "backups" {
  description        = "Tillkeeper every 6 hours"
  execution_role_arn = aws_iam_role.backups.arn

  policy_details {
    resource_types = ["VOLUME"]
    target_tags    = { backup = "tillkeeper" }
    schedule {
      name      = "every 6 hours"
      copy_tags = true
      create_rule {
        interval      = 6
        interval_unit = "HOURS"
      }
      retain_rule {
        count = 28
      }
    }
  }
}

resource "aws_iam_role" "backups" {
  name               = "tillkeeper-backups"
  assume_role_policy = data.aws_iam_policy_document.may_be["dlm.amazonaws.com"].json
}

resource "aws_iam_role_policy_attachment" "backups" {
  role       = aws_iam_role.backups.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"
}

# The keys. The server makes them when it first starts, so nobody ever sees them and they are not in
# the files that Terraform writes.

resource "aws_secretsmanager_secret" "keys" {
  name                    = "tillkeeper"
  description             = "Keys and passwords of the server. Made by infra/start.sh"
  recovery_window_in_days = 30
}

# What the server may do in this account: read and first write its keys, send two numbers, and let
# people log in through Session Manager.

data "aws_iam_policy_document" "may_be" {
  for_each = toset(["ec2.amazonaws.com", "dlm.amazonaws.com"])
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = [each.key]
    }
  }
}

data "aws_iam_policy_document" "server" {
  statement {
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:ListSecretVersionIds",
      "secretsmanager:PutSecretValue",
    ]
    resources = [aws_secretsmanager_secret.keys.arn]
  }
  statement {
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["Tillkeeper"]
    }
  }
}

resource "aws_iam_role" "server" {
  name               = "tillkeeper-server"
  assume_role_policy = data.aws_iam_policy_document.may_be["ec2.amazonaws.com"].json
}

resource "aws_iam_role_policy" "server" {
  role   = aws_iam_role.server.name
  policy = data.aws_iam_policy_document.server.json
}

resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.server.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "server" {
  name = "tillkeeper-server"
  role = aws_iam_role.server.name
}
