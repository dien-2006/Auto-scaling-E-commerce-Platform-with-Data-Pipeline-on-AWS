#!/usr/bin/env python3
"""Owner-run public auth diagnostics. Invalid payloads only: no real login,
registration, OTP delivery, SQL import, account/password change or AWS writes.
Cookies and CSRF tokens stay in memory and are never printed.
"""
import argparse
import http.cookiejar
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = "858525799322"
REGION = "ap-southeast-1"
SAFE_CODES = {
    "CSRF_FAILED", "AUTH_REQUIRED", "AUTH_NOT_CONFIGURED", "DEPENDENCY_UNAVAILABLE",
    "PROXY_NOT_CONFIGURED", "INVALID_PROXY_SIGNATURE", "VALIDATION_ERROR", "NOT_FOUND",
    "METHOD_NOT_ALLOWED", "RATE_LIMITED", "OTP_NOT_CONFIGURED", "OTP_UNAVAILABLE",
    "OTP_REQUIRED", "INTERNAL_ERROR", "INVALID_REQUEST", "FORBIDDEN",
}


def response_code(status, value):
    error = value.get("error") if isinstance(value, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) and code in SAFE_CODES else "HTTP_" + str(status)


def check_auth(request, cookie_ready):
    results = []
    status, value = request("GET", "/api/v1/auth/otp-options")
    options = {k: value[k] for k in ("enabled", "email", "sms")
               if isinstance(value, dict) and isinstance(value.get(k), bool)}
    results.append({"check": "otp-options", "http": status, "code": response_code(status, value),
                    "ok": status == 200 and len(options) == 3, "options": options})
    status, value = request("GET", "/api/v1/auth/csrf")
    data = value.get("data") if isinstance(value, dict) else None
    token = data.get("csrf_token") if isinstance(data, dict) else None
    ready = (status == 200 and isinstance(token, str) and
             re.fullmatch(r"[0-9]{1,12}\.[a-f0-9]{48}\.[a-f0-9]{64}", token) is not None and cookie_ready(token))
    results.append({"check": "csrf-cookie", "http": status, "code": response_code(status, value), "ok": bool(ready)})
    if ready:
        invalid = (
            ("login-validation", "/api/v1/auth/login", {"email": "not-an-email", "password": ""}),
            ("register-validation", "/api/v1/auth/register", {"email": "not-an-email", "password": "", "full_name": ""}),
            ("otp-validation", "/api/v1/auth/otp-request", {"purpose": "REGISTER", "target": "not-an-email"}),
        )
        for name, path, payload in invalid:
            status, value = request("POST", path, payload, token)
            code = response_code(status, value)
            results.append({"check": name, "http": status, "code": code,
                            "ok": status == 422 and code == "VALIDATION_ERROR"})
    return {"checks": results, "passed": len(results) == 5 and all(r["ok"] for r in results)}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", help="Current ALB or an explicitly configured dev website origin")
    args = parser.parse_args()
    env = {**os.environ, "AWS_REGION": REGION, "AWS_DEFAULT_REGION": REGION, "AWS_PAGER": ""}
    try:
        caller = subprocess.run(["aws", "sts", "get-caller-identity", "--region", REGION,
                                 "--output", "json", "--no-cli-pager"], env=env,
                                check=True, capture_output=True, text=True)
        if json.loads(caller.stdout)["Account"] != ACCOUNT:
            raise ValueError("Wrong AWS account")
        result = subprocess.run(["terraform", "-chdir=" + str(ROOT / "terraform/environments/dev"),
                                 "output", "-raw", "alb_dns_name"], env=env,
                                check=True, capture_output=True, text=True)
        host = result.stdout.strip()
        if not re.fullmatch(r"ecommerce-dev-alb-[a-zA-Z0-9.-]+\.ap-southeast-1\.elb\.amazonaws\.com", host):
            raise ValueError("Unexpected dev ALB")
        origin = "http://" + host
        if args.origin:
            allowed = json.loads((ROOT / "k8s/overlays/dev/web-origins.json").read_text())
            if not isinstance(allowed, list) or args.origin not in [origin, *allowed]:
                raise ValueError("Origin is not configured for dev")
            origin = args.origin
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPCookieProcessor(jar))
        def request(method, path, payload=None, token=None):
            headers = {"Accept": "application/json"}
            if method == "POST":
                headers.update({"Origin": origin, "Content-Type": "application/json", "X-CSRF-Token": token})
            req = urllib.request.Request(origin + path, data=json.dumps(payload).encode() if payload is not None else None,
                                         headers=headers, method=method)
            try:
                response = opener.open(req, timeout=20)
            except urllib.error.HTTPError as exc:
                response = exc
            except (urllib.error.URLError, OSError, TimeoutError):
                return 0, None
            with response:
                raw = response.read(65537)
                try:
                    value = json.loads(raw) if len(raw) <= 65536 else None
                except (ValueError, UnicodeError):
                    value = None
                return response.code, value
        def cookie_ready(token):
            req = urllib.request.Request(origin + "/api/v1/auth/login")
            jar.add_cookie_header(req)
            cookies = req.get_header("Cookie", "").split("; ")
            return any(c == "marketplace_csrf=" + token or c == "__Host-marketplace_csrf=" + token for c in cookies)
        report = check_auth(request, cookie_ready)
        print(json.dumps({"origin": origin, **report}, indent=2))
        print("Only invalid payloads were sent. This checks routing/CSRF/validation; it does not verify your password or SMTP delivery.")
        return 0 if report["passed"] else 1
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("Auth diagnostic stopped: check AWS credentials, Terraform outputs and local tools. No credentials printed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
