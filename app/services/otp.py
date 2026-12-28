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


def hash_otp(identifier: str, code: str) -> str:
    """Compute an HMAC-SHA256 digest for an email OTP code (never store plaintext OTPs)."""
    secret = str(current_app.config.get("SECRET_KEY") or "dev-fallback").encode("utf-8")
    msg = f"email:{identifier}:{code}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def verify_otp_hash(identifier: str, expected_hash: str, code: str) -> bool:
    candidate = hash_otp(identifier, code)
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


def send_email_otp(
    recipient_email: str, code: str, *, display_name: str | None = None
) -> tuple[bool, str]:
    return _mail_send_email_otp(
        recipient_email,
        code,
        display_name=display_name,
        expiry_seconds=otp_ttl_seconds(),
    )


def _otp_key(canonical_email: str) -> str:
    digest = hashlib.sha256(f"email:{canonical_email}".encode("utf-8")).hexdigest()[:24]
    return f"inkwell:otp:{digest}"


def _cooldown_key(canonical_email: str) -> str:
    digest = hashlib.sha256(f"email:{canonical_email}".encode("utf-8")).hexdigest()[:24]
    return f"inkwell:otp_cd:{digest}"


def issue_email_otp(normalized_email: str, canonical_email: str) -> dict:
    """Create, hash, store, and send a 6-digit email OTP for passwordless /login."""
    if _is_production_without_redis():
        return {
            "ok": False,
            "cooldown": False,
            "error": "OTP service is temporarily unavailable.",
        }

    cd_secs = otp_cooldown_seconds()
    ttl_secs = otp_ttl_seconds()
    cd_key = _cooldown_key(canonical_email)
    if _store_get(cd_key) is not None:
        return {
            "ok": False,
            "cooldown": True,
            "error": f"Please wait {cd_secs} seconds before requesting another code.",
        }

    code = generate_otp_code()
    record = json.dumps({"hash": hash_otp(canonical_email, code), "attempts": 0})
    _store_setex(_otp_key(canonical_email), ttl_secs, record)
    _store_setex(cd_key, cd_secs, "1")

    try:
        sent, provider = send_email_otp(normalized_email, code)
    except Exception as exc:
        current_app.logger.warning(
            "Email OTP delivery failed (otp/request): %s: %s", type(exc).__name__, str(exc)
        )
        sent, provider = False, "smtp-exception"
    if not sent:
        # Do not penalize the user with a 60s resend cooldown when delivery failed.
        _store_delete(cd_key)
        _store_delete(_otp_key(canonical_email))
        return {
            "ok": False,
            "cooldown": False,
            "provider": provider,
            "error": "Could not send verification email. Please check email configuration or try again later.",
        }

    return {"ok": True, "cooldown": False, "provider": provider, "error": None}


def verify_email_otp(canonical_email: str, code: str) -> tuple[bool, str | None]:
    """Verify a 6-digit email OTP with constant-time compare, attempt lockout, and single-use deletion."""
    raw_code = (code or "").strip()
    if not OTP_CODE_RE.match(raw_code):
        return False, "Enter the 6-digit verification code."

    key = _otp_key(canonical_email)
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
    if not verify_otp_hash(canonical_email, expected_hash, raw_code):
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
