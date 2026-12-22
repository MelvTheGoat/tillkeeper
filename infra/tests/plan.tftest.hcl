# Checks the plan without an account: `make infra`. Every answer from Amazon is made up here.

mock_provider "aws" {
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{}" }
  }
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a"] }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/made-up" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:us-east-1:123456789012:made-up" }
  }
}

variables {
  domain = "tillkeeper.example"
  email  = "ada@example.com"
}

run "a_safe_server" {
  command = plan

  assert {
    condition     = toset([for rule in aws_vpc_security_group_ingress_rule.web : rule.from_port]) == toset([80, 443])
    error_message = "Only web traffic may come in."
  }
  assert {
    condition     = aws_ebs_volume.data.encrypted && aws_instance.server.root_block_device[0].encrypted
    error_message = "Both disks must be encrypted."
  }
  assert {
    condition     = aws_ebs_volume.data.tags["backup"] == aws_dlm_lifecycle_policy.backups.policy_details[0].target_tags["backup"]
    error_message = "The data disk must be in the backups."
  }
  assert {
    condition = alltrue([
      aws_instance.server.metadata_options[0].http_tokens == "required",
      aws_instance.server.metadata_options[0].http_put_response_hop_limit == 1,
    ])
    error_message = "A container must not get the rights of the machine."
  }
}

run "only_main_can_deploy" {
  command = plan

  assert {
    condition = alltrue([
      for condition in data.aws_iam_policy_document.only_main.statement[0].condition :
      condition.test == "StringEquals" && !strcontains(join("", condition.values), "*")
    ])
    error_message = "No other branch or repo may deploy."
  }
  assert {
    condition     = strcontains(aws_ssm_document.deploy.content, "merge-base --is-ancestor")
    error_message = "The server must check itself that a commit is on main."
  }
}

run "another_region" {
  command = plan
  variables {
    region = "eu-central-1"
  }

  assert {
    condition     = toset(keys(aws_sns_topic.alerts)) == toset(["eu-central-1", "us-east-1"])
    error_message = "An alarm can only use a topic of its own region."
  }
}
