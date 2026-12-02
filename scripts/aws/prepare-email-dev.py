#!/usr/bin/env python3
"""Owner-run email configuration update, preserving all non-email settings.

Default: private local file only. --store reads the current SSM value and
updates it, without Kubernetes deployment, email delivery or database access.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("email_release", ROOT / "scripts/aws/prepare-dev-release.py")
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)
PARAMETER = "/ecommerce/dev/application/backend-env"


def parse_env(content):
    return dict(line.split("=", 1) for line in content.splitlines() if line and not line.startswith("#"))


def merge_email(current, source):
    result = dict(current)
    email = release.email_settings(source)
    for key in tuple(result):
        if key.startswith("MARKETPLACE_SMTP_") or key in {
            "MARKETPLACE_BREVO_API_KEY", "MARKETPLACE_OTP_AWS_REGION", "MARKETPLACE_OTP_SMS_PROVIDER"
        }:
            del result[key]
    result.update(email)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--store", action="store_true", help="Update SSM; does not deploy")
    args = parser.parse_args()
    try:
        source = release.env_values(ROOT / ".env")
        release.email_settings(source)
        path = ROOT / "artifacts/deploy/dev/backend-secret.env"
        if args.store:
            account = json.loads(release.command([
                "aws", "sts", "get-caller-identity", "--output", "json", "--no-cli-pager"
            ]))["Account"]
            if account != "858525799322":
                raise ValueError("Wrong AWS account")
            current = parse_env(release.command([
                "aws", "ssm", "get-parameter", "--region", "ap-southeast-1",
                "--name", PARAMETER, "--with-decryption", "--query", "Parameter.Value",
                "--output", "text", "--no-cli-pager",
            ]))
        else:
            if not path.is_file():
                raise ValueError("Missing existing backend-secret.env")
            current = release.env_values(path)
        if not all(current.get(key) for key in (
            "MARKETPLACE_JWT_SECRET", "MARKETPLACE_PROXY_SECRET", "MARKETPLACE_DB_PASSWORD"
        )):
            raise ValueError("Existing backend configuration is incomplete")
        values = merge_email(current, source)
        content = "".join(key + "=" + value + "\n" for key, value in values.items())
        if len(content.encode()) > 4096:
            raise ValueError("Backend parameter exceeds Standard size")
        path.parent.mkdir(parents=True, exist_ok=True)
        release.write_private(path, content)
        if args.store:
            key = release.command([
                "terraform", "-chdir=" + str(ROOT / "terraform/environments/dev"),
                "output", "-raw", "deployment_secret_kms_key_arn",
            ]).strip()
            if not key:
                raise ValueError("Missing deployment KMS key")
            release.command([
                "aws", "ssm", "put-parameter", "--region", "ap-southeast-1", "--name", PARAMETER,
                "--type", "SecureString", "--tier", "Standard", "--key-id", key,
                "--value", "file://" + str(path), "--overwrite", "--no-cli-pager",
            ])
        print("Prepared email configuration privately" + (" and updated SSM." if args.store else "."))
        print("No secrets printed; no pod, email or database operation performed.")
        return 0
    except release.ConfigurationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("Email preparation stopped: check private .env, existing SSM/config, account and tools. No secrets printed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
