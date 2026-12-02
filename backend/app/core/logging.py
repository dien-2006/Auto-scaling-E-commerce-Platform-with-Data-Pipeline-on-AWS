import json
import logging
import re
import sys
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Allowlist metadata; omit message interpolation, exception text, bodies and headers.
        payload = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        for field in (
            "request_id", "method", "route", "status_code", "duration_ms",
            "sqlstate", "constraint_name", "error_type",
        ):
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        return json.dumps(payload, ensure_ascii=False)


def log_database_write_error(exc: Exception, request_id: str) -> None:
    """Log identifiers only, never SQL, parameters, DSN or exception text."""
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None)
    constraint = getattr(getattr(original, "diag", None), "constraint_name", None)
    logging.getLogger("marketplace.database").warning(
        "database_write_failed",
        extra={
            "request_id": request_id,
            "sqlstate": sqlstate if isinstance(sqlstate, str)
            and re.fullmatch(r"[0-9A-Z]{5}", sqlstate) else None,
            "constraint_name": constraint if isinstance(constraint, str)
            and re.fullmatch(r"[A-Za-z0-9_]{1,128}", constraint) else None,
            "error_type": type(original if original is not None else exc).__name__,
        },
    )


def configure_logging(level: str) -> None:
    logger = logging.getLogger("marketplace")
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.propagate = False
