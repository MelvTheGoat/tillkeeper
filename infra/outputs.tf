output "address" {
  description = "Point your domain, and api. in front of it, to this address (an A record for each)."
  value       = aws_eip.server.public_ip
}

output "github_variables" {
  description = "Set these as variables of the GitHub repo, so that main deploys by itself."
  value = {
    DEPLOY_ROLE   = aws_iam_role.deploy.arn
    DEPLOY_REGION = var.region
    DEPLOY_SERVER = aws_instance.server.id
  }
}

output "log_in" {
  description = "Opens a shell on the server."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.server.id}"
}

output "dashboards" {
  description = "Then open http://localhost:3000."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.server.id} --document-name AWS-StartPortForwardingSession --parameters portNumber=3000,localPortNumber=3000"
}
