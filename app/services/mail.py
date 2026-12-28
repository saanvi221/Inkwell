import json
import os
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage

from flask import current_app, render_template


def _clean_env_str(value: str | None) -> str:
    """Strip surrounding whitespace and quotes from config strings."""
    return (value or "").strip().strip('"').strip("'").strip()


def _is_non_production() -> bool:
    if current_app.testing or current_app.debug:
        return True
    env_name = (os.environ.get("FLASK_ENV") or "").strip().lower()
    return env_name in {"", "development", "dev", "local"}


def _render_otp_email(
    code: str, display_name: str | None = None, expiry_seconds: int = 300
) -> tuple[str, str]:
    expiry_minutes = max(1, expiry_seconds // 60)
    text_body = (
        f"Your 6-digit Inkwell verification code is: {code}\n\n"
        f"This code expires in {expiry_minutes} minutes and can only be used once.\n"
        f"Security notice: Do not share this code with anyone. "
        f"If you did not request it, you can safely ignore this email."
    )
    html_body = render_template(
        "email/otp_verification.html",
        code=code,
        display_name=display_name,
        expiry_minutes=expiry_minutes,
    )
    return text_body, html_body


def send_via_gmail_smtp(
    recipient_email: str, subject: str, text_body: str, html_body: str
) -> tuple[bool, str]:
    """Send an email using Gmail SMTP (SSL 465 or STARTTLS 587) with a Google App Password."""
    smtp_host = _clean_env_str(current_app.config.get("SMTP_HOST")) or "smtp.gmail.com"
    smtp_port = int(current_app.config.get("SMTP_PORT") or 465)
    smtp_user = _clean_env_str(current_app.config.get("SMTP_USER"))
    # Google displays App Passwords in 4-char groups with spaces; strip quotes and all whitespace.
    raw_password = _clean_env_str(current_app.config.get("SMTP_PASSWORD"))
    smtp_password = "".join(raw_password.split())
    raw_from = _clean_env_str(current_app.config.get("MAIL_FROM"))

    if not smtp_host or not smtp_user or not smtp_password:
        return False, "smtp-unconfigured"

    # Prevent Gmail rejecting/spoof-flagging blank or Resend sandbox sender addresses.
    if not raw_from or "resend.dev" in raw_from.lower():
        mail_from = f"Inkwell <{smtp_user}>"
    else:
        mail_from = raw_from

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = recipient_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        ctx = ssl.create_default_context()
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10, context=ctx) as server:
                server.ehlo()
                server.login(smtp_user, smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                server.ehlo()
                server.starttls(context=ctx)
                server.ehlo()
                server.login(smtp_user, smtp_password)
                server.send_message(msg)
        return True, "gmail-smtp"
    except smtplib.SMTPAuthenticationError as exc:
        current_app.logger.warning(
            "Email OTP delivery failed: %s: %s", type(exc).__name__, str(exc)
        )
        return False, "smtp-auth-error"
    except (smtplib.SMTPException, OSError) as exc:
        current_app.logger.warning(
            "Email OTP delivery failed: %s: %s", type(exc).__name__, str(exc)
        )
        return False, "smtp-error"


def send_via_resend(
    recipient_email: str, subject: str, text_body: str, html_body: str
) -> tuple[bool, str]:
    """Send an email via Resend HTTPS API (drop-in replacement after domain verification)."""
    resend_key = _clean_env_str(current_app.config.get("RESEND_API_KEY"))
    mail_from = _clean_env_str(current_app.config.get("MAIL_FROM")) or "Inkwell <onboarding@resend.dev>"
    if not resend_key:
        return False, "resend-unconfigured"

    payload = json.dumps(
        {
            "from": mail_from,
            "to": [recipient_email],
            "subject": subject,
            "text": text_body,
            "html": html_body,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        headers={
            "Authorization": f"Bearer {resend_key}",
            "Content-Type": "application/json",
            "User-Agent": "Inkwell/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if 200 <= resp.status < 300:
                return True, "resend"
    except Exception as exc:
        current_app.logger.warning(
            "Resend API email delivery failed: %s: %s", type(exc).__name__, str(exc)
        )
    return False, "resend-error"


def _resolve_email_provider() -> str:
    """Select active email provider honoring EMAIL_PROVIDER (auto | smtp | resend)."""
    explicit = _clean_env_str(current_app.config.get("EMAIL_PROVIDER")).lower()
    if explicit in {"smtp", "gmail"}:
        return "smtp"
    if explicit == "resend":
        return "resend"

    # Legacy MAIL_PROVIDER fallback only if EMAIL_PROVIDER is unset/auto
    legacy = _clean_env_str(current_app.config.get("MAIL_PROVIDER")).lower()
    resend_key = _clean_env_str(current_app.config.get("RESEND_API_KEY"))
    smtp_ready = all(
        [
            _clean_env_str(current_app.config.get("SMTP_HOST")),
            _clean_env_str(current_app.config.get("SMTP_USER")),
            "".join(_clean_env_str(current_app.config.get("SMTP_PASSWORD")).split()),
        ]
    )

    if explicit == "auto":
        if smtp_ready and not resend_key:
            return "smtp"
        if resend_key:
            return "resend"
        if smtp_ready:
            return "smtp"
        return "none"

    if legacy == "resend":
        return "resend"
    if smtp_ready:
        return "smtp"
    if resend_key:
        return "resend"
    return "none"


def send_email_otp(
    recipient_email: str,
    code: str,
    *,
    display_name: str | None = None,
    expiry_seconds: int | None = None,
) -> tuple[bool, str]:
    """Dispatch an HTML + text OTP email via configured provider (auto | smtp | resend).

    Never logs OTP codes or email credentials in production.
    """
    ttl = int(expiry_seconds or current_app.config.get("OTP_EXPIRY_SECONDS", 300))
    provider = _resolve_email_provider()
    subject = "Verify your Inkwell email address"
    text_body, html_body = _render_otp_email(code, display_name=display_name, expiry_seconds=ttl)

    if provider == "resend":
        return send_via_resend(recipient_email, subject, text_body, html_body)
    if provider == "smtp":
        return send_via_gmail_smtp(recipient_email, subject, text_body, html_body)
    if _is_non_production():
        current_app.logger.info("[DEV EMAIL OTP] No email provider configured for %s", recipient_email)
        return True, "dev-log"
    return False, "email-unconfigured"
