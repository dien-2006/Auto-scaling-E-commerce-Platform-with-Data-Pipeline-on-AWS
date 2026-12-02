#!/usr/bin/env bash
# Owner-run backend-only release. No application startup or database operation.
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/lib/common.sh"
require_command terraform
require_command docker
check_aws_account
(( $# <= 1 )) || { echo 'Usage: bash scripts/aws/build-push-backend-dev.sh [NEW_TAG]' >&2; exit 1; }
COCO_BACKEND_TAG="${1:-dev-backend-$(date -u +%Y%m%d%H%M%S)}"
[[ "$COCO_BACKEND_TAG" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]] || { echo 'Invalid image tag' >&2; exit 1; }
COCO_BACKEND_REPOSITORY="$(terraform -chdir="$COCO_TERRAFORM_DEV" output -raw ecr_backend_url)"
COCO_BACKEND_REGISTRY=858525799322.dkr.ecr.ap-southeast-1.amazonaws.com
[[ "$COCO_BACKEND_REPOSITORY" == "$COCO_BACKEND_REGISTRY/ecommerce/dev/backend" ]] || { echo 'Unexpected backend repository' >&2; exit 1; }
COCO_BACKEND_EXISTING="$(aws ecr list-images --region "$AWS_REGION" \
  --repository-name ecommerce/dev/backend --filter tagStatus=TAGGED \
  --query "imageIds[?imageTag=='$COCO_BACKEND_TAG'].imageTag" --output text)"
[[ -z "$COCO_BACKEND_EXISTING" ]] || { echo 'Immutable tag already exists; choose a new tag' >&2; exit 1; }
docker build --platform linux/amd64 -t "$COCO_BACKEND_REPOSITORY:$COCO_BACKEND_TAG" "$COCO_REPO_ROOT/backend"
aws ecr get-login-password --region "$AWS_REGION" |
  docker login --username AWS --password-stdin "$COCO_BACKEND_REGISTRY"
docker push --platform linux/amd64 "$COCO_BACKEND_REPOSITORY:$COCO_BACKEND_TAG"
aws ecr describe-images --region "$AWS_REGION" --repository-name ecommerce/dev/backend \
  --image-ids "imageTag=$COCO_BACKEND_TAG" --query 'imageDetails[0].{Digest:imageDigest,Tags:imageTags}' --output json
printf '\nPublished backend-only tag: %s\n' "$COCO_BACKEND_TAG"
