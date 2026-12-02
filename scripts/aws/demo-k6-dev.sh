#!/usr/bin/env bash
# Owner-run HTTP demo against the dev ALB. Does not deploy, run SQL or modify ASG settings.
set -euo pipefail
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/lib/common.sh"
COCO_K6_PROFILE="${1:-smoke}"
case "$COCO_K6_PROFILE" in
  smoke|scale|demo15|demo50) ;;
  *) printf 'Usage: bash scripts/aws/demo-k6-dev.sh [smoke|scale|demo15|demo50]\n' >&2; exit 1 ;;
esac
require_command terraform
check_aws_account
COCO_K6_ALB="$(terraform -chdir="$COCO_TERRAFORM_DEV" output -raw alb_dns_name)"
[[ "$COCO_K6_ALB" =~ ^ecommerce-dev-alb-[a-zA-Z0-9.-]+\.ap-southeast-1\.elb\.amazonaws\.com$ ]] || {
  printf 'Unexpected dev ALB hostname; refusing to send load.\n' >&2
  exit 1
}
COCO_K6_BASE="http://$COCO_K6_ALB"
COCO_K6_PEAK="${PEAK_VUS:-50}"
COCO_K6_DEFAULT_HOLD=600
if [[ "$COCO_K6_PROFILE" == demo15 ]]; then
  COCO_K6_PEAK=100
  COCO_K6_DEFAULT_HOLD=90
elif [[ "$COCO_K6_PROFILE" == demo50 ]]; then
  COCO_K6_PEAK=50
  COCO_K6_DEFAULT_HOLD=90
fi
COCO_K6_HOLD="${HOLD_SECONDS:-$COCO_K6_DEFAULT_HOLD}"
if [[ "$COCO_K6_PROFILE" == demo15 || "$COCO_K6_PROFILE" == demo50 ]]; then
  COCO_K6_HOLD=90
  printf '%s: 10 minutes of load + 5 minutes of observation in teardown; PEAK_VUS/HOLD_SECONDS overrides are ignored.\n' "$COCO_K6_PROFILE"
  if [[ "$COCO_K6_PROFILE" == demo50 ]]; then
    printf 'Schedule: 0–4m: 5/10/15/20 VUs; 4–6m: up to 25; 6–8m: up to 50; 8–10m: down to 0; 10–15m: 0 VUs.\n'
  else
    printf 'Schedule: 0–4m: 10/20/30/40 VUs; 4–6m: up to 50; 6–8m: up to 100; 8–10m: down to 0; 10–15m: 0 VUs.\n'
  fi
  printf 'At scenario elapsed 07:00: trigger the worker failure manually if desired. This script only sends HTTP requests.\n'
fi
printf 'Target: %s\nProfile: %s; peak VUs: %s; hold seconds: %s\n' \
  "$COCO_K6_BASE" "$COCO_K6_PROFILE" "$COCO_K6_PEAK" "$COCO_K6_HOLD"
printf 'UTC start: %s\n' "$(date -u +%FT%TZ)"
trap 'printf "UTC finish: %s\n" "$(date -u +%FT%TZ)"' EXIT
if command -v k6 >/dev/null 2>&1; then
  k6 run -e BASE_URL="$COCO_K6_BASE" -e PROFILE="$COCO_K6_PROFILE" \
    -e PEAK_VUS="$COCO_K6_PEAK" -e HOLD_SECONDS="$COCO_K6_HOLD" \
    "$COCO_REPO_ROOT/tests/k6/web-scaling.js"
else
  require_command docker
  require_command timeout
  printf 'Checking Docker for k6 fallback (timeout: 30s)...\n'
  if ! timeout 30s docker info >/dev/null; then
    printf 'Docker is unavailable. Restart Docker Desktop or install native k6, then retry; no load started.\n' >&2
    exit 1
  fi
  # Same pinned image already used by this repository's isolated k6 harness.
  docker run --rm -i \
    -e BASE_URL="$COCO_K6_BASE" -e PROFILE="$COCO_K6_PROFILE" \
    -e PEAK_VUS="$COCO_K6_PEAK" -e HOLD_SECONDS="$COCO_K6_HOLD" \
    grafana/k6@sha256:3d8e5c7f1d53ec59408c2ffbd9943602a0985ffcbd4a2430ec00f3ffca89796e \
    run - < "$COCO_REPO_ROOT/tests/k6/web-scaling.js"
fi
