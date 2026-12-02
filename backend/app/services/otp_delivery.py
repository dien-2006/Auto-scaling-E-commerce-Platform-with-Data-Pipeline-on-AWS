"""Delivery adapters; never log or return OTP codes. No provider fallback."""

import json
import logging
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.core.errors import APIError

logger = logging.getLogger(__name__)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_brevo(settings, target, body):
    # Fixed HTTPS endpoint; never forward the key to a redirect or retry a send.
    request = Request(
        "https://api.brevo.com/v3/smtp/email",
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "api-key": settings.brevo_api_key.get_secret_value(),
        },
        data=json.dumps(
            {
                "sender": {"email": str(settings.otp_from_email), "name": "COCO"},
                "to": [{"email": target}],
                "subject": "COCO - Ma xac nhan",
                "textContent": body,
            }
        ).encode(),
    )
    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        raw = response.read(65537)
        if response.status != 201 or len(raw) > 65536:
            raise ValueError("Unexpected Brevo response")
        result = json.loads(raw)
        if not isinstance(result, dict) or not isinstance(result.get("messageId"), str):
            raise ValueError("Missing Brevo message ID")


def configured(settings, channel):
    return bool(
        channel == "EMAIL"
        and settings.otp_email_provider == "brevo"
        and settings.otp_from_email
        and settings.brevo_api_key
        and settings.brevo_api_key.get_secret_value().strip()
    )


def deliver(settings, channel, target, code):
    if not configured(settings, channel):
        raise APIError(503, "OTP_NOT_CONFIGURED", "Dịch vụ gửi mã chưa được cấu hình")
    body = (
        f"Ma xac nhan COCO cua ban: {code}. Het han sau 1 phut. Khong chia se ma nay voi bat ky ai."
    )
    try:
        send_brevo(settings, target, body)
    except Exception as exc:
        # Background delivery must be diagnosable without logging recipients,
        # codes, keys, response bodies or exception messages/tracebacks.
        status = exc.code if isinstance(exc, HTTPError) else None
        logger.warning(
            "otp_delivery_failed provider=%s error_type=%s status=%s",
            settings.otp_email_provider, type(exc).__name__, status,
        )
        if isinstance(exc, HTTPError):
            exc.close()
        raise APIError(
            503, "OTP_DELIVERY_FAILED", "Chưa gửi được mã. Vui lòng thử lại sau."
        ) from exc
