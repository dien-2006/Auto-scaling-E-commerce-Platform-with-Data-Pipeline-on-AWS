import io
import json
from unittest.mock import MagicMock
from urllib.error import HTTPError

import pytest

from app.core.config import Settings
from app.core.errors import APIError
from app.schemas.otp import OTPRegister, OTPVerify, normalize_target
from app.services.otp_delivery import NoRedirect, configured, deliver


def test_email_normalization_and_secret_validation():
    assert normalize_target("EMAIL", " Test@Example.com ") == "test@example.com"
    with pytest.raises(ValueError):
        normalize_target("SMS", "not-a-phone")
    with pytest.raises(ValueError):
        OTPVerify(challenge_id="11111111-1111-4111-8111-111111111111", code="abc123")
    with pytest.raises(ValueError):
        OTPRegister(
            verification_token="0" * 64,
            full_name="Test",
            password="weak",
        )


def test_unconfigured_delivery_never_calls_network(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr("app.services.otp_delivery.build_opener", client)
    with pytest.raises(APIError) as error:
        deliver(Settings(), "EMAIL", "test@example.com", "123456")
    assert error.value.code == "OTP_NOT_CONFIGURED"
    client.assert_not_called()


@pytest.mark.parametrize("provider", ["smtp", "ses"])
def test_removed_email_providers_are_rejected(provider):
    with pytest.raises(ValueError):
        Settings(otp_email_provider=provider)


def test_enabled_otp_requires_shared_redis_configuration():
    import secrets

    with pytest.raises(ValueError):
        Settings(
            otp_enabled=True,
            otp_secret=secrets.token_urlsafe(48),
            jwt_secret=secrets.token_urlsafe(48),
            public_origin="http://testserver",
        )


def test_brevo_uses_https_api_key_one_send(monkeypatch):
    opener = MagicMock()
    response = opener.open.return_value.__enter__.return_value
    response.status = 201
    response.read.return_value = b'{"messageId":"fixture-message-id"}'
    factory = MagicMock(return_value=opener)
    monkeypatch.setattr("app.services.otp_delivery.build_opener", factory)
    settings = Settings(otp_email_provider="brevo", brevo_api_key="fixture-api-key",
                        otp_from_email="sender@example.com")
    deliver(settings, "EMAIL", "recipient@example.com", "123456")
    opener.open.assert_called_once()
    request = opener.open.call_args.args[0]
    assert request.full_url == "https://api.brevo.com/v3/smtp/email"
    assert request.method == "POST"
    assert request.get_header("Api-key") == "fixture-api-key"
    assert opener.open.call_args.kwargs["timeout"] == 10
    payload = json.loads(request.data)
    assert payload["sender"]["email"] == "sender@example.com"
    assert payload["to"] == [{"email": "recipient@example.com"}]
    assert "123456" in payload["textContent"]
    assert isinstance(factory.call_args.args[0], NoRedirect)
    handler = factory.call_args.args[0]
    assert handler.redirect_request(None, None, 302, "", {}, "https://elsewhere") is None
    assert "fixture-api-key" not in repr(settings)


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500])
def test_brevo_failure_has_safe_logs_no_retry_no_fallback(monkeypatch, caplog, status):
    opener = MagicMock()
    opener.open.side_effect = HTTPError(
        "https://api.brevo.com/v3/smtp/email", status, "private response", {},
        io.BytesIO(b"private response with OTP 123456"),
    )
    monkeypatch.setattr("app.services.otp_delivery.build_opener", lambda *_: opener)
    settings = Settings(otp_email_provider="brevo", brevo_api_key="fixture-api-key",
                        otp_from_email="sender@example.com")
    with pytest.raises(APIError) as error:
        deliver(settings, "EMAIL", "recipient@example.com", "123456")
    assert error.value.code == "OTP_DELIVERY_FAILED"
    opener.open.assert_called_once()
    assert f"status={status}" in caplog.text
    for private in ("123456", "recipient@example.com", "fixture-api-key", "private response"):
        assert private not in caplog.text


def test_brevo_requires_key_and_sender():
    settings = Settings(otp_email_provider="brevo", otp_from_email="sender@example.com")
    assert not configured(settings, "EMAIL")
    assert not configured(Settings(otp_email_provider="brevo", brevo_api_key="fixture"), "EMAIL")


@pytest.mark.parametrize("body", [b"not-json", b'{}', b'{"messageId":null}'])
def test_brevo_malformed_acceptance_fails_closed(monkeypatch, body):
    opener = MagicMock()
    response = opener.open.return_value.__enter__.return_value
    response.status = 201
    response.read.return_value = body
    monkeypatch.setattr("app.services.otp_delivery.build_opener", lambda *_: opener)
    settings = Settings(otp_email_provider="brevo", brevo_api_key="fixture-api-key",
                        otp_from_email="sender@example.com")
    with pytest.raises(APIError):
        deliver(settings, "EMAIL", "recipient@example.com", "123456")
    opener.open.assert_called_once()
