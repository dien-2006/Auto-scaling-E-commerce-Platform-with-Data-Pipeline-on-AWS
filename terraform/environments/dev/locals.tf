
locals {
  project_name = "ecommerce"
  environment  = "dev"

  # Shared by the ASG and its low-capacity alarm.
  worker_min_size = 2

  name_prefix = "${local.project_name}-${local.environment}"

  common_tags = {
    Project     = local.project_name
    Environment = local.environment
    ManagedBy   = "Terraform"
  }
}
