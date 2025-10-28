# Kubiya Incident Analyzer — Terraform demo
# Purpose: create a private S3 bucket for artifacts with safe defaults.
# Scope: minimal and secure-by-default; no KMS to keep complexity/cost low.
# Assumptions:
#   - Local state is OK for the demo.
#   - Region is configurable; default us-east-1.
# Notes:
#   - Bucket name is globally unique due to random hex suffix.
#   - Public access is fully blocked.
#   - SSE-S3 is enabled (AES256) to avoid extra KMS setup.
#   - Versioning is enabled for simple rollback of uploaded artifacts.
#   - TLS-only access enforced via bucket policy.

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0, < 6.0" # pin to a safe range while allowing patch/minor updates
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.5.1"
    }
  }
}

# Providers

provider "aws" {
  region = var.region

  # Optional default tags help trace resources from CI/runs.
  default_tags {
    tags = {
      Project     = var.project
      Terraform   = "true"
      Environment = var.env
      Owner       = var.owner
    }
  }
}

provider "random" {}

# Inputs

variable "region" {
  type        = string
  description = "AWS region to deploy demo resources into."
  default     = "us-east-1"
}

variable "project" {
  type        = string
  description = "Project prefix for resource naming."
  default     = "kubiya-incident-analyzer"
}

variable "env" {
  type        = string
  description = "Environment label for tagging (e.g., demo, dev, prod)."
  default     = "demo"
}

variable "owner" {
  type        = string
  description = "Owner tag for traceability."
  default     = "kubiya-fde"
}

variable "force_destroy" {
  type        = bool
  description = "Allow deleting non-empty bucket on destroy (demo safety: defaults to false)."
  default     = false
}

# Randomized suffix for global uniqueness

resource "random_id" "suffix" {
  byte_length = 2 # 4 hex chars is enough to avoid collisions for the demo
}

# S3 bucket for artifacts (private, SSE, versioned)

resource "aws_s3_bucket" "artifacts" {
  bucket        = "${var.project}-artifacts-${random_id.suffix.hex}"
  force_destroy = var.force_destroy
}

# Ownership controls (modern S3 best-practice)
resource "aws_s3_bucket_ownership_controls" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Block all forms of public access
resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Enable server-side encryption (SSE-S3)
resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Enforce TLS-only access (defense-in-depth)
resource "aws_s3_bucket_policy" "enforce_tls" {
  bucket = aws_s3_bucket.artifacts.id
  policy = jsonencode({
    Version = "2012-10-17",
    Statement = [{
      Sid       = "DenyInsecureTransport",
      Effect    = "Deny",
      Principal = "*",
      Action    = "s3:*",
      Resource = [
        aws_s3_bucket.artifacts.arn,
        "${aws_s3_bucket.artifacts.arn}/*"
      ],
      Condition = {
        Bool = { "aws:SecureTransport" = "false" }
      }
    }]
  })
}

# Enable versioning for basic safety/rollback
resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  versioning_configuration {
    status = "Enabled"
  }
}

# Outputs

output "bucket_name" {
  description = "Artifact bucket name."
  value       = aws_s3_bucket.artifacts.bucket
}

output "bucket_arn" {
  description = "Artifact bucket ARN."
  value       = aws_s3_bucket.artifacts.arn
}
