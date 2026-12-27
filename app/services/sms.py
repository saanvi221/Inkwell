import json
import os
import urllib.error
import urllib.parse
import urllib.request

from flask import current_app


def _is_non_production() -> bool:
    if current_app.testing or current_app.debug:
        return True
    env_name = (os.environ.get("FLASK_ENV") or "").strip().lower()
    return env_name in {"", "development", "dev", "local"}


def send_via_msg91(phone_e164: str, code: str) -> tuple[bool, str]:
    """Send an Indian DLT-compliant OTP SMS via the official MSG91 v5 OTP API.

    Docs: https://docs.msg91.com/p/tf9GTextN/e/Irz7-Qv95/MSG91
    Requires MSG91_AUTH_KEY, MSG91_TEMPLATE_ID, MSG91_SENDER_ID, and MSG91_ENTITY_ID.
    Never logs OTP codes or auth keys.
    """
    auth_key = (current_app.config.get("MSG91_AUTH_KEY") or "").strip()
    template_id = (current_app.config.get("MSG91_TEMPLATE_ID") or "").strip()
    sender_id = (current_app.config.get("MSG91_SENDER_ID") or "").strip()
    entity_id = (current_app.config.get("MSG91_ENTITY_ID") or "").strip()

    if not auth_key or not template_id or not sender_id or not entity_id:
        return False, "msg91-unconfigured"

    # MSG91 expects mobile digits without leading '+' (e.g. 919876543210)
    mobile_digits = phone_e164.lstrip("+")
    expiry_minutes = max(1, int(current_app.config.get("OTP_EXPIRY_SECONDS", 300)) // 60)

    query = urllib.parse.urlencode(
        {
            "template_id": template_id,
            "mobile": mobile_digits,
            "otp": code,
            "otp_expiry": expiry_minutes,
            "sender": sender_id,
        }
    )
    url = f"https://control.msg91.com/api/v5/otp?{query}"
    payload = json.dumps(
        {
            "DLT_TE_ID": template_id,
            "DLT_PE_ID": entity_id,
            "sender": sender_id,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "authkey": auth_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body_raw = resp.read().decode("utf-8", errors="ignore")
            try:
                data = json.loads(body_raw) if body_raw else {}
            except json.JSONDecodeError:
                data = {}
            if 200 <= resp.status < 300 and str(data.get("type", "success")).lower() != "error":
                return True, "msg91"
            current_app.logger.warning("MSG91 API returned non-success status=%s", resp.status)
            return False, "msg91-error"
    except (urllib.error.URLError, TimeoutError, OSError):
        current_app.logger.warning("MSG91 SMS delivery request failed.")
        return False, "msg91-error"


def send_sms_otp(phone_e164: str, code: str) -> tuple[bool, str]:
    """Dispatch an OTP SMS via configured provider (msg91 | mock).

    Never claims real SMS delivery when credentials/DLT config are missing.
    """
    provider = (current_app.config.get("SMS_PROVIDER") or "msg91").strip().lower()

    if provider == "msg91":
        ok, status = send_via_msg91(phone_e164, code)
        if ok:
            return True, status
        if status == "msg91-error":
            return False, status
    elif provider == "mock" and _is_non_production():
        msg = f"[DEV SMS OTP] to={phone_e164} code={code}"
        current_app.logger.info(msg)
        print(msg, flush=True)
        return True, "dev-mock"

    # Non-production mock ONLY when MSG91 credentials/DLT IDs are not configured
    if _is_non_production():
        msg = f"[DEV SMS OTP] to={phone_e164} code={code}"
        current_app.logger.info(msg)
        print(msg, flush=True)
        return True, "dev-mock"

    return False, "unconfigured"
