variable "region" {
  description = "AWS region for the bucket and key"
  type        = string
  default     = "eu-west-1"
}

variable "bucket_name" {
  description = "Globally unique bucket name"
  type        = string
  default     = "example-scan-reports"
}

variable "retention_days" {
  description = "Days before a report expires"
  type        = number
  default     = 365

  validation {
    condition     = var.retention_days >= 30
    error_message = "Keep reports for at least 30 days."
  }
}
