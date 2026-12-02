import pytest
from pydantic import ValidationError

from app.schemas.auth import PhoneUpdateRequest


@pytest.mark.parametrize("raw,normalized", [
    ("0912345678", "0912345678"),
    (" +84 (912) 345-678 ", "+84912345678"),
])
def test_phone_normalization(raw, normalized):
    assert PhoneUpdateRequest(phone=raw).phone == normalized


@pytest.mark.parametrize("value", [None, "", "---", "123", "+1234567890123456",
                                         "0912<script>", "0912345678\n9", 912345678, True])
def test_invalid_phone(value):
    with pytest.raises(ValidationError):
        PhoneUpdateRequest(phone=value)


def test_phone_endpoint_cannot_edit_other_fields():
    for field in ["user_id", "email", "user_role", "password_hash", "full_name"]:
        with pytest.raises(ValidationError):
            PhoneUpdateRequest.model_validate({"phone": "0912345678", field: "other"})
