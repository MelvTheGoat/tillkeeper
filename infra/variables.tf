variable "domain" {
  description = "The address of the website. The API gets api. in front of it."
  type        = string
}

variable "email" {
  description = "Who hears about problems and costs."
  type        = string
}

variable "monthly_budget_usd" {
  description = "We send a warning at 80% of this, and when the month looks like it will cost more. It does not stop anything."
  type        = number
  default     = 60
}

variable "region" {
  description = "Where the server stands."
  type        = string
  default     = "us-east-1"
}

variable "machine" {
  description = "The type of machine. It needs 4 GB of memory."
  type        = string
  default     = "t3.medium"
}

variable "repository" {
  description = "The GitHub repo that the server runs. Only its branch main can deploy."
  type        = string
  default     = "MelvTheGoat/tillkeeper"
}
