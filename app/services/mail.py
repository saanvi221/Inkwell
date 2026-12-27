import json
import smtplib
import ssl
import urllib.request
from email.message import EmailMessage

from flask import current_app, render_template


def _render_otp_email(
    code: str, display_name: str | None = None, expiry_seconds: int = 300
) -> tuple[str, str]:
    expiry_minutes = max(1, expiry_seconds // 60)
    text_body = (
        f"Your 6-digit Inkwell verification code is: {code}\n\n"
        f"This code expires in {expiry_minutes} minutes and can only be used once.\n"
        f"Security notice: If you did not request this code, ignore this email."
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
    smtp_host = (current_app.config.get("SMTP_HOST") or "smtp.gmail.com").strip()
    smtp_port = int(current_app.config.get("SMTP_PORT") or 465)
    smtp_user = (current_app.config.get("SMTP_USER") or "").strip()
    # Google displays App Passwords in 4-char groups with spaces; strip whitespace safely.
    smtp_password = "".join((current_app.config.get("SMTP_PASSWORD") or "").split())
    mail_from = (current_app.config.get("MAIL_FROM") or smtp_user).strip()

    if not smtp_host or not smtp_user or not smtp_password:
        return False, "smtp-unconfigured"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = recipient_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        ctx = ssl.create_default_context()
        if smtp_port == 587:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                server.ehlo()
                server.starttls(context=ctx)
                server.ehlo()
                server.login(smtp_user, smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10, context=ctx) as server:
                server.ehlo()
                server.login(smtp_user, smtp_password)
                server.send_message(msg)
        return True, "gmail-smtp"
    except smtplib.SMTPAuthenticationError:
        current_app.logger.warning("Gmail SMTP authentication failed; verify SMTP_USER and App Password.")
        return False, "smtp-auth-error"
    except (smtplib.SMTPException, OSError):
        current_app.logger.warning("Gmail SMTP delivery failed.")
        return False, "smtp-error"


def send_via_resend(
    recipient_email: str, subject: str, text_body: str, html_body: str
) -> tuple[bool, str]:
    """Send an email via Resend HTTPS API (drop-in replacement after domain verification)."""
    resend_key = current_app.config.get("RESEND_API_KEY") or ""
    mail_from = current_app.config.get("MAIL_FROM") or "Inkwell <no-reply@inkwell.local>"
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
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if 200 <= resp.status < 300:
                return True, "resend"
    except Exception:
        current_app.logger.warning("Resend API email delivery failed.")
    return False, "resend-error"


def send_email_otp(
    recipient_email: str,
    code: str,
    *,
    display_name: str | None = None,
    expiry_seconds: int | None = None,
) -> tuple[bool, str]:
    """Dispatch an HTML + text OTP email via configured provider (gmail | resend).

    Never logs OTP codes or email credentials.
    """
    ttl = int(expiry_seconds or current_app.config.get("OTP_EXPIRY_SECONDS", 300))
    provider = (current_app.config.get("MAIL_PROVIDER") or "gmail").strip().lower()
    subject = "Verify your Inkwell email address"
    text_body, html_body = _render_otp_email(code, display_name=display_name, expiry_seconds=ttl)

    if provider == "resend":
        return send_via_resend(recipient_email, subject, text_body, html_body)
    return send_via_gmail_smtp(recipient_email, subject, text_body, html_body)
