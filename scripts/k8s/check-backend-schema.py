#!/usr/bin/env python3
"""Run inside a backend pod. Metadata/model verification with zero returned rows.

No table creation, migrations, application mutations, or customer data output.
"""
import json
import sys

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.db.base import Base
from app.db.session import Database
from app.models.compat import LEGACY_SCHEMA


def main():
    db = Database(Settings())
    checks = []
    try:
        if db.engine is None:
            print(json.dumps({"passed": False, "error": "DATABASE_NOT_CONFIGURED"}))
            return 1
        for table in Base.metadata.sorted_tables:
            try:
                with db.engine.connect() as conn:
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                    conn.execute(select(table).limit(0))
                checks.append({"table": table.fullname, "ok": True})
            except DBAPIError as exc:
                checks.append({"table": table.fullname, "ok": False,
                               "sqlstate": getattr(exc.orig, "sqlstate", None),
                               "error_type": type(exc.orig).__name__})
        passed = bool(checks) and all(check["ok"] for check in checks)
        print(json.dumps({"legacy_schema": LEGACY_SCHEMA, "checks": checks, "passed": passed}))
        return 0 if passed else 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
