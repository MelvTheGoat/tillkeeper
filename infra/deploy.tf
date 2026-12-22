# Lets the branch main start a new version on the server, and nothing else. GitHub proves who it is
# with a token that lives for some minutes, so there is no password to steal.

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "only_main" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.repository}:ref:refs/heads/main"]
    }
  }
}

data "aws_iam_policy_document" "deploy" {
  statement {
    actions   = ["ssm:SendCommand"]
    resources = [aws_ssm_document.deploy.arn, aws_instance.server.arn]
  }
  statement {
    actions   = ["ssm:GetCommandInvocation"]
    resources = ["*"]
  }
}

resource "aws_iam_role" "deploy" {
  name               = "tillkeeper-deploy"
  assume_role_policy = data.aws_iam_policy_document.only_main.json
}

resource "aws_iam_role_policy" "deploy" {
  role   = aws_iam_role.deploy.name
  policy = data.aws_iam_policy_document.deploy.json
}

resource "aws_ssm_document" "deploy" {
  name            = "tillkeeper-deploy"
  document_type   = "Command"
  document_format = "JSON"
  content = jsonencode({
    schemaVersion = "2.2"
    description   = "Start one commit of the branch main"
    parameters = {
      commit = { type = "String", allowedPattern = "^[0-9a-f]{40}$" }
    }
    mainSteps = [{
      action = "aws:runShellScript"
      name   = "start"
      inputs = {
        timeoutSeconds = "2400"
        runCommand = [
          "set -eu",
          "cd /opt/tillkeeper",
          "git fetch --quiet origin main",
          "git merge-base --is-ancestor '{{ commit }}' origin/main",
          "git checkout --quiet --detach '{{ commit }}'",
          "exec infra/start.sh",
        ]
      }
    }]
  })
}
