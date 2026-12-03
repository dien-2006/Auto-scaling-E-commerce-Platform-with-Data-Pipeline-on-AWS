variable "aws_region" {
  description = "The AWS region to deploy resources in."
  type        = string
  default     = "ap-southeast-1"
}

variable "image_upload_origins" {
  description = "Dev browser origins for S3 image uploads; add the HTTPS dev website when available."
  type        = list(string)
  default     = ["http://localhost:3001"]
}

variable "db_access_instance_type" {
  description = "Instance type for the dedicated database access host, outside the worker ASG."
  type        = string
  default     = "t3.micro"
}

variable "db_access_key_name" {
  description = "Existing EC2 key pair name for optional DBeaver SSH; Terraform never creates or stores a private key."
  type        = string
  default     = null
  validation {
    condition     = var.db_access_key_name == null ? true : length(trimspace(var.db_access_key_name)) > 0
    error_message = "Supply a nonempty key pair name or null for SSM-only access."
  }
}

variable "db_access_ssh_cidrs" {
  description = "Approved public IPv4 /32 addresses for SSH. Empty by default; SSM requires no inbound SSH."
  type        = list(string)
  default     = []
  validation {
    condition = alltrue([
      for cidr in var.db_access_ssh_cidrs :
      can(cidrnetmask(cidr)) && endswith(cidr, "/32")
    ])
    error_message = "Use explicit public IPv4 /32 addresses, one per team member."
  }
}
