"""Full backend suite against the reviewed 25-table SQL in disposable PostgreSQL16."""

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--history-only", action="store_true",
    help="Run history, inventory, order and CRUD regressions on the existing schema",
)
args = parser.parse_args()
root = Path(__file__).resolve().parents[2]
docker = os.environ.get("E2E_DOCKER", "docker")
name = "marketplace-schema25-" + uuid4().hex[:10]
label = "schema25-reference"
env = {k: v for k, v in os.environ.items() if not k.startswith(("MARKETPLACE_", "AWS_"))}
if os.environ.get("MARKETPLACE_LEGACY_SCHEMA") == "true":
    env["MARKETPLACE_LEGACY_SCHEMA"] = "true"
env["POSTGRES_PASSWORD"] = secrets.token_urlsafe(32)
created = False


def cli(*args):
    return subprocess.check_output([docker, *args], text=True, timeout=45).strip()


def docker_error(result):
    output = result.stderr or result.stdout or "Docker returned no error details"
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    return output.replace(env["POSTGRES_PASSWORD"], "[REDACTED]").strip()[-4000:]


try:
    print("Checking Docker Engine for isolated PostgreSQL test (timeout: 30s)...", flush=True)
    try:
        engine = subprocess.run(
            [docker, "info", "--format", "{{.ServerVersion}}"],
            env=env, capture_output=True, timeout=30,
        )
    except subprocess.TimeoutExpired:
        raise SystemExit("Docker Engine did not respond within 30s; no DB test started") from None
    except FileNotFoundError:
        raise SystemExit("Docker executable not found; check Docker Desktop/WSL integration") from None
    if engine.returncode:
        raise SystemExit("Docker Engine is unavailable:\n" + docker_error(engine))
    print("Starting disposable PostgreSQL 16 (launch timeout: 60s)...", flush=True)
    launched = subprocess.run(
        [
            docker,
            "run",
            "-d",
            "--name",
            name,
            "--label",
            "marketplace.test=" + label,
            "--network",
            "bridge",
            "--tmpfs",
            "/var/lib/postgresql/data:rw,size=512m",
            "-p",
            "127.0.0.1::5432",
            "-e",
            "POSTGRES_PASSWORD",
            "-e",
            "POSTGRES_USER=marketplace_test",
            "-e",
            "POSTGRES_DB=marketplace_test",
            "postgres:16",
        ],
        env=env,
        capture_output=True,
        timeout=60,
    )
    if launched.returncode:
        raise SystemExit("Isolated test DB launch failed:\n" + docker_error(launched))
    created = True
    for _ in range(100):
        if (
            subprocess.run(
                [
                    docker,
                    "exec",
                    name,
                    "pg_isready",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "marketplace_test",
                ],
                capture_output=True,
            ).returncode
            == 0
        ):
            break
        time.sleep(0.2)
    sql = (root / "backend/tests/fixtures/marketplace_25.sql").read_text(encoding="utf-8")
    if os.environ.get("MARKETPLACE_LEGACY_SCHEMA") != "true":
        sql += "\n" + (
            root / "backend/migrations/proposals/20261115_checkout_options.sql"
        ).read_text(encoding="utf-8")
    result = subprocess.run(
        [
            docker,
            "exec",
            "-i",
            name,
            "psql",
            "-U",
            "marketplace_test",
            "-d",
            "marketplace_test",
            "-v",
            "ON_ERROR_STOP=1",
        ],
        input=sql,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, "Reviewed 25-table SQL failed in isolated DB"
    port = json.loads(cli("inspect", name))[0]["NetworkSettings"]["Ports"]["5432/tcp"][0][
        "HostPort"
    ]
    for prefix in ["MARKETPLACE_TEST_DB_", "MARKETPLACE_AUDIT_DB_"]:
        env.update(
            {
                prefix + "HOST": "127.0.0.1",
                prefix + "PORT": port,
                prefix + "NAME": "marketplace_test",
                prefix + "USER": "marketplace_test",
                prefix + "PASSWORD": env["POSTGRES_PASSWORD"],
            }
        )
    selected = [
        "tests/test_history.py", "tests/test_history_postgres.py",
        "tests/test_coupon_conditions_postgres.py",
        "tests/test_profile_phone.py", "tests/test_profile_phone_postgres.py",
        "tests/test_database_write_logging.py", "tests/test_product_images_postgres.py",
        "tests/test_storage_images.py",
        "tests/test_inventory_postgres.py", "tests/test_checkout_postgres.py",
        "tests/test_seller_orders_postgres.py", "tests/test_seller_buyer_orders_postgres.py",
        "tests/test_seller_crud_postgres.py", "tests/test_seller_products_postgres.py",
        "tests/test_admin_shops_postgres.py", "tests/test_admin_users_postgres.py",
        "tests/test_admin_products_postgres.py",
    ] if args.history_only else []
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=short", *selected],
        cwd=root / "backend",
        env=env,
    )
    assert result.returncode == 0, "Backend/reference schema tests failed"
finally:
    if created:
        assert (
            json.loads(cli("inspect", name))[0]["Config"]["Labels"].get("marketplace.test") == label
        )
        cli("rm", "-f", name)
        print("Removed only owned schema25 test DB; production database never used")
    else:
        print("Test DB startup did not complete; production database never used")
