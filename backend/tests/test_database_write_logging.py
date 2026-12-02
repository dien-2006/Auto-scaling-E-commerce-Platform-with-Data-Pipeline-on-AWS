import json
import logging
from types import SimpleNamespace

import pytest

from app.core.logging import JsonFormatter, log_database_write_error


@pytest.fixture(autouse=True)
def capture_database_logger(caplog):
    # App logging intentionally stops propagation at marketplace, so capture
    # this logger directly in both isolated and full-suite runs.
    logger = logging.getLogger("marketplace.database")
    logger.addHandler(caplog.handler)
    try:
        yield
    finally:
        logger.removeHandler(caplog.handler)


def test_write_diagnostic_logs_constraint_and_sqlstate_without_private_sql(caplog):
    exc = Exception("private SQL password and customer input")
    exc.orig = SimpleNamespace(
        sqlstate="23505", diag=SimpleNamespace(constraint_name="products_pkey")
    )
    with caplog.at_level(logging.WARNING, logger="marketplace.database"):
        log_database_write_error(exc, "test-request-id")
    record = caplog.records[-1]
    result = json.loads(JsonFormatter().format(record))
    assert result["event"] == "database_write_failed"
    assert result["sqlstate"] == "23505" and result["constraint_name"] == "products_pkey"
    assert result["request_id"] == "test-request-id"
    assert "private SQL" not in json.dumps(result)


def test_unexpected_database_metadata_is_not_logged(caplog):
    exc = Exception("private DSN")
    exc.orig = SimpleNamespace(
        sqlstate="private", diag=SimpleNamespace(constraint_name="bad\nsecret")
    )
    with caplog.at_level(logging.WARNING, logger="marketplace.database"):
        log_database_write_error(exc, "test-request-id")
    result = json.loads(JsonFormatter().format(caplog.records[-1]))
    assert result["sqlstate"] is None and result["constraint_name"] is None
    assert "private" not in json.dumps(result) and "secret" not in json.dumps(result)
