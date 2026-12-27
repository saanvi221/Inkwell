import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
import ssl
import time
import urllib.request
from email.message import EmailMessage

from email_validator import EmailNotValidError, validate_email
from flask import current_app

from app.services.cache import cache_service

E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
OTP_CODE_RE = re.compile(r"^\d{6}$")

OTP_TTL_SECONDS = 300
OTP_COOLDOWN_SECONDS = 60
OTP_MAX_ATTEMPTS = 5
PW_FAIL_WINDOW_SECONDS = 900
PW_MAX_FAILURES = 5

# Non-production in-memory fallback store (key -> (expires_at, value))
_MEMORY_STORE: dict[str, tuple[float, str]] = {}


def reset_memory_otp_store() -> None:
    """Clear the in-memory OTP/lockout fallback store (used by tests)."""
    _MEMORY_STORE.clear()


def _store_get(key: str) -> str | None:
    client = cache_service._get_redis()
    if client is not None:
        try:
            return client.get(key)
        except Exception:
            pass
    entry = _MEMORY_STORE.get(key)
    if entry is None:
        return None
    expires_at, value = entry
    if expires_at < time.time():
        _MEMORY_STORE.pop(key, None)
        return None
    return value


def _store_setex(key: str, ttl_seconds: int, value: str) -> None:
    client = cache_service._get_redis()
    if client is not None:
        try:
            client.setex(key, ttl_seconds, value)
            return
        except Exception:
            pass
    _MEMORY_STORE[key] = (time.time() + ttl_seconds, value)


def _store_delete(key: str) -> None:
    client = cache_service._get_redis()
    if client is not None:
        try:
            client.delete(key)
        except Exception:
            pass
    _MEMORY_STORE.pop(key, None)


def _is_non_production() -> bool:
    if current_app.testing or current_app.debug:
        return True
    env_name = (os.environ.get("FLASK_ENV") or "").strip().lower()
    return env_name in {"", "development", "dev", "local"}


def _is_production_without_redis() -> bool:
    if _is_non_production():
        return False
    return cache_service._get_redis() is None


def canonicalize_email(raw_email: str) -> tuple[str, str]:
    """Validate and canonicalize an email address.

    For Gmail/Googlemail, lowercases, strips dots in the local part, and removes +tags.
    Returns (normalized_email, canonical_email).
    """
    check_deliv = bool(current_app.config.get("CHECK_EMAIL_DELIVERABILITY", False))
    allow_only_gmail = bool(current_app.config.get("ALLOW_ONLY_GMAIL", False))

    try:
        info = validate_email((raw_email or "").strip(), check_deliverability=check_deliv)
    except EmailNotValidError as exc:
        raise ValueError("Please enter a valid email address.") from exc

    normalized = info.normalized.lower()
    local, domain = normalized.split("@", 1)

    is_gmail = domain in {"gmail.com", "googlemail.com"}
    if allow_only_gmail and not is_gmail:
        raise ValueError("Only Gmail addresses are allowed right now.")

    if is_gmail:
        local_canon = local.split("+", 1)[0].replace(".", "")
        canonical = f"{local_canon}@gmail.com"
    else:
        canonical = normalized
    return normalized, canonical


def validate_phone_e164(raw_phone: str) -> str:
    """Validate phone number in strict E.164 format (e.g. +919876543210)."""
    cleaned = re.sub(r"[\s\-()]", "", (raw_phone or "").strip())
    if not E164_RE.match(cleaned):
        raise ValueError("Enter a valid phone number in E.164 format (e.g. +919876543210).")
    return cleaned


def _hash_otp(channel: str, identifier: str, code: str) -> str:
    secret = str(current_app.config.get("SECRET_KEY") or "dev-fallback").encode("utf-8")
    msg = f"{channel}:{identifier}:{code}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def _otp_key(channel: str, identifier: str) -> str:
    digest = hashlib.sha256(f"{channel}:{identifier}".encode("utf-8")).hexdigest()[:24]
    return f"inkwell:otp:{digest}"


def _cooldown_key(channel: str, identifier: str) -> str:
    digest = hashlib.sha256(f"{channel}:{identifier}".encode("utf-8")).hexdigest()[:24]
    return f"inkwell:otp_cd:{digest}"


def send_email_otp(recipient_email: str, code: str) -> tuple[bool, str]:
    """Deliver an OTP via Resend HTTPS API, SMTP SSL fallback, or dev logger."""
    resend_key = current_app.config.get("RESEND_API_KEY") or ""
    mail_from = current_app.config.get("MAIL_FROM") or "Inkwell <no-reply@inkwell.local>"

    subject = f"Your Inkwell verification code: {code}"
    text_body = (
        f"Your 6-digit Inkwell sign-in code is: {code}\n\n"
        f"This code expires in 5 minutes and can only be used once.\n"
        f"If you did not request it, you can ignore this message."
    )

    if resend_key:
        payload = json.dumps(
            {
                "from": mail_from,
                "to": [recipient_email],
                "subject": subject,
                "text": text_body,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={
                "Authorization": f"Bearer {resend_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                if 200 <= resp.status < 300:
                    return True, "resend"
        except Exception:
            current_app.logger.warning("Resend email delivery failed; checking SMTP fallback.")

    smtp_host = current_app.config.get("SMTP_HOST") or ""
    smtp_port = int(current_app.config.get("SMTP_PORT") or 465)
    smtp_user = current_app.config.get("SMTP_USER") or ""
    smtp_password = current_app.config.get("SMTP_PASSWORD") or ""
    if smtp_host and smtp_user and smtp_password:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = mail_from
        msg["To"] = recipient_email
        msg.set_content(text_body)
        try:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=8, context=ctx) as server:
                server.login(smtp_user, smtp_password)
                server.send_message(msg)
            return True, "smtp"
        except Exception:
            current_app.logger.warning("SMTP email delivery failed.")

    if _is_non_production():
        msg = f"[DEV EMAIL OTP] to={recipient_email} code={code}"
        current_app.logger.info(msg)
        print(msg, flush=True)
        return True, "dev-log"

    return False, "unconfigured"


def send_sms_otp(phone_e164: str, code: str) -> tuple[bool, str]:
    """SMS OTP delivery adapter (logs outside production; graceful error in production)."""
    provider = current_app.config.get("SMS_PROVIDER") or ""
    api_key = current_app.config.get("SMS_API_KEY") or ""
    if provider and api_key:
        # Provider webhook integration point (Twilio Verify / MSG91) with 8s timeout
        current_app.logger.info("SMS provider '%s' configured for %s.", provider, phone_e164[-4:])
        return False, "provider-adapter-pending"

    if _is_non_production():
        msg = f"[DEV SMS OTP] to={phone_e164} code={code}"
        current_app.logger.info(msg)
        print(msg, flush=True)
        return True, "dev-log"

    return False, "unconfigured"


def issue_otp(channel: str, identifier: str) -> dict:
    """Create and store an HMAC-hashed 6-digit OTP enforcing cooldown and TTL.

    Returns dict: {"ok": bool, "cooldown": bool, "sent": bool, "provider": str, "error": str|None}
    """
    if _is_production_without_redis():
        return {
            "ok": False,
            "cooldown": False,
            "sent": False,
            "provider": "unavailable",
            "error": "OTP service is temporarily unavailable.",
        }

    cd_key = _cooldown_key(channel, identifier)
    if _store_get(cd_key) is not None:
        return {
            "ok": False,
            "cooldown": True,
            "sent": False,
            "provider": "cooldown",
            "error": "Please wait 60 seconds before requesting another code.",
        }

    code = f"{secrets.randbelow(1_000_000):06d}"
    record = json.dumps(
        {
            "hash": _hash_otp(channel, identifier, code),
            "attempts": 0,
        }
    )
    _store_setex(_otp_key(channel, identifier), OTP_TTL_SECONDS, record)
    _store_setex(cd_key, OTP_COOLDOWN_SECONDS, "1")

    if channel == "email":
        sent, provider = send_email_otp(identifier, code)
    else:
        sent, provider = send_sms_otp(identifier, code)

    if not sent:
        return {
            "ok": False,
            "cooldown": False,
            "sent": False,
            "provider": provider,
            "error": "OTP delivery provider is not configured for this environment.",
        }

    result = {
        "ok": True,
        "cooldown": False,
        "sent": True,
        "provider": provider,
        "error": None,
    }
    if provider == "dev-log" and _is_non_production():
        result["dev_code"] = code
    return result


def verify_otp(channel: str, identifier: str, code: str) -> tuple[bool, str | None]:
    """Verify a 6-digit OTP with constant-time compare, attempt lockout, and single-use deletion."""
    raw_code = (code or "").strip()
    if not OTP_CODE_RE.match(raw_code):
        return False, "Enter the 6-digit verification code."

    key = _otp_key(channel, identifier)
    raw_record = _store_get(key)
    if not raw_record:
        return False, "Verification code is invalid or expired."

    try:
        record = json.loads(raw_record)
    except Exception:
        _store_delete(key)
        return False, "Verification code is invalid or expired."

    attempts = int(record.get("attempts", 0))
    if attempts >= OTP_MAX_ATTEMPTS:
        _store_delete(key)
        return False, "Too many invalid attempts. Please request a new code."

    expected_hash = str(record.get("hash") or "")
    candidate_hash = _hash_otp(channel, identifier, raw_code)

    if not hmac.compare_digest(expected_hash, candidate_hash):
        attempts += 1
        if attempts >= OTP_MAX_ATTEMPTS:
            _store_delete(key)
            return False, "Too many invalid attempts. Please request a new code."
        record["attempts"] = attempts
        _store_setex(key, OTP_TTL_SECONDS, json.dumps(record))
        return False, "Invalid verification code."

    # Single-use: delete immediately on successful verification
    _store_delete(key)
    return True, None


# --- Password brute-force lockout helpers ---


def _pw_fail_key(identifier: str, ip: str) -> str:
    digest = hashlib.sha256(f"{identifier.lower()}|{ip}".encode("utf-8")).hexdigest()[:24]
    return f"inkwell:pwfail:{digest}"


def is_password_locked(identifier: str, ip: str) -> bool:
    raw = _store_get(_pw_fail_key(identifier, ip))
    if not raw:
        return False
    try:
        return int(raw) >= PW_MAX_FAILURES
    except ValueError:
        return False


def record_password_failure(identifier: str, ip: str) -> int:
    key = _pw_fail_key(identifier, ip)
    raw = _store_get(key)
    count = int(raw) + 1 if raw and raw.isdigit() else 1
    _store_setex(key, PW_FAIL_WINDOW_SECONDS, str(count))
    return count


def clear_password_failures(identifier: str, ip: str) -> None:
    _store_delete(_pw_fail_key(identifier, ip))
