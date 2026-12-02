#!/usr/bin/env python3
"""Owner-run targeted Terraform reconciliation for dev image CORS only.

Default is plan/preview. --apply applies a freshly validated saved plan and
verifies S3 readback. Never uploads objects, opens a bucket, or runs SQL.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
TF = ROOT / "terraform/environments/dev"
ACCOUNT = "858525799322"
REGION = "ap-southeast-1"
BUCKET = f"ecommerce-dev-product-images-{ACCOUNT}-{REGION}"
TARGET = "module.storage.aws_s3_bucket_cors_configuration.images[0]"


def run(command, *, capture=False):
    return subprocess.run(
        command, check=True, text=True,
        stdout=subprocess.PIPE if capture else None,
        timeout=600,
    ).stdout


def aws(*args):
    return json.loads(run([
        "aws", *args, "--region", REGION, "--output", "json", "--no-cli-pager",
    ], capture=True))


def origin(value):
    if not isinstance(value, str) or "*" in value or any(c.isspace() for c in value):
        raise ValueError("CORS requires exact origins, without wildcards")
    parsed = urlsplit(value)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
            or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise ValueError("CORS origin must contain only scheme, host and optional port")
    # Also reject malformed ports before invoking Terraform.
    _ = parsed.port
    return value


def planned_values(module):
    for resource in module.get("resources", []):
        if resource.get("address") == TARGET:
            return resource.get("values")
    for child in module.get("child_modules", []):
        found = planned_values(child)
        if found is not None:
            return found
    return None


def validate_plan(plan, required_origins):
    changed = False
    for resource in plan.get("resource_changes", []):
        if resource.get("mode") == "data":
            continue
        actions = resource.get("change", {}).get("actions", [])
        if actions == ["no-op"]:
            continue
        if resource.get("address") != TARGET or actions not in (["update"], ["create"]):
            raise ValueError("Plan includes changes outside image CORS; no apply performed")
        changed = True
    values = planned_values(plan.get("planned_values", {}).get("root_module", {}))
    if not values or values.get("bucket") != BUCKET:
        raise ValueError("Missing or unexpected image bucket in plan; no apply performed")
    rules = values.get("cors_rule", [])
    if len(rules) != 1:
        raise ValueError("Expected one managed browser-image-upload CORS rule")
    rule = rules[0]
    origins = rule.get("allowed_origins", [])
    if not origins or len(origins) > 30:
        raise ValueError("Missing or excessive upload origins")
    for value in origins:
        origin(value)
    if not set(required_origins).issubset(origins):
        raise ValueError("Plan omits configured web origins; no apply performed")
    if (rule.get("id") != "browser-image-upload"
            or set(rule.get("allowed_methods", [])) != {"POST", "GET", "HEAD"}
            or set(rule.get("allowed_headers", [])) != {"content-type"}
            or set(rule.get("expose_headers", [])) != {"ETag"}
            or rule.get("max_age_seconds") != 3600):
        raise ValueError("Unexpected CORS policy; no apply performed")
    return changed, rule


def verify_readback(actual, expected):
    rules = actual.get("CORSRules", [])
    if len(rules) != 1:
        raise ValueError("S3 readback does not match the managed CORS rule")
    rule = rules[0]
    for actual_key, expected_key in (
        ("AllowedOrigins", "allowed_origins"), ("AllowedMethods", "allowed_methods"),
        ("AllowedHeaders", "allowed_headers"), ("ExposeHeaders", "expose_headers"),
    ):
        if set(rule.get(actual_key, [])) != set(expected[expected_key]):
            raise ValueError("S3 CORS readback differs from the validated Terraform plan")
    if rule.get("ID") != expected["id"] or rule.get("MaxAgeSeconds") != 3600:
        raise ValueError("S3 CORS readback differs from the validated Terraform plan")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        configured = json.loads((ROOT / "k8s/overlays/dev/web-origins.json").read_text())
        if not isinstance(configured, list) or not 1 <= len(configured) <= 10:
            raise ValueError("Supply an explicit dev origin list")
        for value in configured:
            origin(value)
        if aws("sts", "get-caller-identity").get("Account") != ACCOUNT:
            raise ValueError("Wrong AWS account")
        prefix = ["terraform", "-chdir=" + str(TF)]
        if run([*prefix, "workspace", "show"], capture=True).strip() != "default":
            raise ValueError("Expected the default dev Terraform workspace")
        # Plan files can contain state secrets. Keep them private and ephemeral;
        # never print or persist the JSON representation.
        previous_umask = os.umask(0o077)
        try:
            with tempfile.TemporaryDirectory(prefix="coco-image-cors-") as directory:
                saved = str(Path(directory) / "image-cors.tfplan")
                print("Planning dev image CORS only...", flush=True)
                run([*prefix, "plan", "-input=false", "-target=" + TARGET, "-out=" + saved])
                plan = json.loads(run([*prefix, "show", "-json", saved], capture=True))
                changed, rule = validate_plan(plan, configured)
                print("Upload origins: " + json.dumps(sorted(rule["allowed_origins"])))
                if not args.apply:
                    print("Preview only. Re-run with --apply to reconcile image CORS.")
                    return 0
                if changed:
                    run([*prefix, "apply", "-input=false", saved])
                verify_readback(aws("s3api", "get-bucket-cors", "--bucket", BUCKET), rule)
                print("Image CORS is synchronized and verified. No objects or DB data changed.")
        finally:
            os.umask(previous_umask)
        return 0
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        # Avoid printing captured state/plan JSON on command failure.
        if isinstance(exc, subprocess.SubprocessError):
            print("Image CORS sync stopped: AWS/Terraform command failed; inspect preceding output.",
                  file=sys.stderr)
        else:
            print("Image CORS sync stopped: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
