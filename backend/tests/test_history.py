from decimal import Decimal
from unittest.mock import Mock

from app.services.history import audit


def test_audit_allowlist_excludes_credentials_and_personal_details():
    session = Mock()
    session.execute.return_value.scalar_one.return_value = 123
    audit(
        session, 7, "users", 8, "UPDATE",
        {"user_status": "ACTIVE", "password_hash": "old-secret"},
        {"user_status": "LOCKED", "password_hash": "new-secret", "email": "private@example.com"},
    )
    details = session.execute.call_args.args[1]
    assert details == [{
        "audit_id": 123, "column_name": "user_status",
        "old_value": "ACTIVE", "new_value": "LOCKED",
    }]
    session.commit.assert_not_called()


def test_noop_does_not_write_and_money_is_exact_in_json():
    session = Mock()
    audit(session, 1, "products", 2, "UPDATE", {"price": Decimal("12.30")},
          {"price": Decimal("12.30"), "password": "never-record"})
    session.execute.assert_not_called()
    session.execute.return_value.scalar_one.return_value = 3
    audit(session, 1, "products", 2, "UPDATE", {"price": Decimal("12.30")},
          {"price": Decimal("13.40")})
    assert session.execute.call_args.args[1][0]["old_value"] == "12.30"
    assert session.execute.call_args.args[1][0]["new_value"] == "13.40"
