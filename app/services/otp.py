import hashlib
import hmac
import json
import os
import re
import secrets
import time

from email_validator import EmailNotValidError, validate_email
from flask import current_app

from app.services.cache import cache_service
from app.services.mail import send_email_otp as _mail_send_email_otp
from app.services.sms import send_sms_otp as _sms_send_sms_otp

E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
INDIAN_E164_RE = re.compile(r"^\+91[6-9]\d{9}$")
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


def otp_ttl_seconds() -> int:
    return int(current_app.config.get("OTP_EXPIRY_SECONDS", OTP_TTL_SECONDS))


def otp_cooldown_seconds() -> int:
    return int(current_app.config.get("OTP_RESEND_COOLDOWN", OTP_COOLDOWN_SECONDS))


def otp_max_attempts() -> int:
    return int(current_app.config.get("OTP_MAX_ATTEMPTS", OTP_MAX_ATTEMPTS))


def _is_non_production() -> bool:
    if current_app.testing or current_app.debug:
        return True
    env_name = (os.environ.get("FLASK_ENV") or "").strip().lower()
    return env_name in {"", "development", "dev", "local"}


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


def _is_production_without_redis() -> bool:
    if _is_non_production():
        return False
    return cache_service._get_redis() is None


def generate_otp_code() -> str:
    """Generate a cryptographically secure 6-digit OTP code."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp(channel: str, identifier: str, code: str) -> str:
    """Compute an HMAC-SHA256 digest for an OTP code (never store plaintext OTPs)."""
    secret = str(current_app.config.get("SECRET_KEY") or "dev-fallback").encode("utf-8")
    msg = f"{channel}:{identifier}:{code}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def verify_otp_hash(channel: str, identifier: str, expected_hash: str, code: str) -> bool:
    candidate = hash_otp(channel, identifier, code)
    return hmac.compare_digest(expected_hash or "", candidate)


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


def validate_indian_phone_e164(raw_phone: str) -> str:
    """Validate an Indian mobile number in strict +91XXXXXXXXXX E.164 format."""
    cleaned = re.sub(r"[\s\-()]", "", (raw_phone or "").strip())
    if not INDIAN_E164_RE.match(cleaned):
        raise ValueError("Enter a valid Indian mobile number in +91XXXXXXXXXX format.")
    return cleaned


def send_email_otp(recipient_email: str, code: str, *, display_name: str | None = None) -> tuple[bool, str]:
    return _mail_send_email_otp(
        recipient_email,
        code,
        display_name=display_name,
        expiry_seconds=otp_ttl_seconds(),
    )


def send_sms_otp(phone_e164: str, code: str) -> tuple[bool, str]:
    return _sms_send_sms_otp(phone_e164, code)


def _otp_key(channel: str, identifier: str) -> str:
    digest = hashlib.sha256(f"{channel}:{identifier}".encode("utf-8")).hexdigest()[:24]
    return f"inkwell:otp:{digest}"


def _cooldown_key(channel: str, identifier: str) -> str:
    digest = hashlib.sha256(f"{channel}:{identifier}".encode("utf-8")).hexdigest()[:24]
    return f"inkwell:otp_cd:{digest}"


def issue_otp(channel: str, identifier: str) -> dict:
    """Create and store an HMAC-hashed 6-digit OTP for passwordless /login."""
    if _is_production_without_redis():
        return {
            "ok": False,
            "cooldown": False,
            "sent": False,
            "provider": "unavailable",
            "error": "OTP service is temporarily unavailable.",
        }

    cd_secs = otp_cooldown_seconds()
    ttl_secs = otp_ttl_seconds()
    cd_key = _cooldown_key(channel, identifier)
    if _store_get(cd_key) is not None:
        return {
            "ok": False,
            "cooldown": True,
            "sent": False,
            "provider": "cooldown",
            "error": f"Please wait {cd_secs} seconds before requesting another code.",
        }

    code = generate_otp_code()
    record = json.dumps({"hash": hash_otp(channel, identifier, code), "attempts": 0})
    _store_setex(_otp_key(channel, identifier), ttl_secs, record)
    _store_setex(cd_key, cd_secs, "1")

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
    if provider == "dev-mock" and _is_non_production():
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

    max_att = otp_max_attempts()
    attempts = int(record.get("attempts", 0))
    if attempts >= max_att:
        _store_delete(key)
        return False, "Too many invalid attempts. Please request a new code."

    expected_hash = str(record.get("hash") or "")
    if not verify_otp_hash(channel, identifier, expected_hash, raw_code):
        attempts += 1
        if attempts >= max_att:
            _store_delete(key)
            return False, "Too many invalid attempts. Please request a new code."
        record["attempts"] = attempts
        _store_setex(key, otp_ttl_seconds(), json.dumps(record))
        return False, "Invalid verification code."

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
