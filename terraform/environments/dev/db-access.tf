# Dedicated DBeaver/SSM jump host; not a Kubernetes node and not an ASG member.
data "aws_ami" "db_access" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-kernel-6.1-x86_64"]
  }
  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

resource "aws_iam_role" "db_access" {
  name = "${local.name_prefix}-db-access-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
  tags = local.common_tags
}

# The host can register with SSM; it does not receive RDS password/secret access.
resource "aws_iam_role_policy_attachment" "db_access_ssm" {
  role       = aws_iam_role.db_access.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "db_access" {
  name = "${local.name_prefix}-db-access-profile"
  role = aws_iam_role.db_access.name
}

resource "aws_security_group" "db_access" {
  name        = "${local.name_prefix}-db-access-sg"
  description = "Dedicated database access host"
  vpc_id      = module.network.vpc_id
  tags        = merge(local.common_tags, { Name = "${local.name_prefix}-db-access-sg" })
}

resource "aws_vpc_security_group_ingress_rule" "db_access_ssh" {
  for_each          = toset(var.db_access_ssh_cidrs)
  security_group_id = aws_security_group.db_access.id
  description       = "SSH from an approved team IP"
  cidr_ipv4         = each.value
  from_port         = 22
  to_port           = 22
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "db_access_https" {
  security_group_id = aws_security_group.db_access.id
  description       = "SSM HTTPS connectivity"
  cidr_ipv4         = "0.0.0.0/0"
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}

resource "aws_vpc_security_group_egress_rule" "db_access_postgres" {
  security_group_id            = aws_security_group.db_access.id
  referenced_security_group_id = module.security.rds_sg_id
  from_port                   = 5432
  to_port                     = 5432
  ip_protocol                 = "tcp"
}

resource "aws_vpc_security_group_ingress_rule" "rds_db_access" {
  security_group_id            = module.security.rds_sg_id
  referenced_security_group_id = aws_security_group.db_access.id
  description                 = "PostgreSQL from the dedicated database access host"
  from_port                   = 5432
  to_port                     = 5432
  ip_protocol                 = "tcp"
}

resource "aws_instance" "db_access" {
  ami                         = data.aws_ami.db_access.id
  instance_type               = var.db_access_instance_type
  subnet_id                   = module.network.public_subnet_ids[0]
  associate_public_ip_address = true
  vpc_security_group_ids      = [aws_security_group.db_access.id]
  iam_instance_profile        = aws_iam_instance_profile.db_access.name
  key_name                    = var.db_access_key_name

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = 8
    encrypted             = true
    delete_on_termination = true
  }

  user_data = <<-USERDATA
    #!/bin/bash
    set -euo pipefail
    systemctl enable --now amazon-ssm-agent
  USERDATA

  tags = merge(local.common_tags, {
    Name = "${local.name_prefix}-db-access"
    Role = "database-access"
  })

  depends_on = [aws_iam_role_policy_attachment.db_access_ssm]

  lifecycle {
    precondition {
      condition     = length(var.db_access_ssh_cidrs) == 0 || var.db_access_key_name != null
      error_message = "SSH requires an existing EC2 key pair name; leave CIDRs empty for SSM-only access."
    }
  }
}
