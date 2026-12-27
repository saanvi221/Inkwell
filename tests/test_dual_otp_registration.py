from datetime import timedelta
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import PendingRegistration, User, utcnow
from app.services.mail import send_email_otp


def _start_pending(client, email="aarav@example.com", name="Aarav Sharma"):
    sent = {}

    def fake_email(to, code, display_name=None):
        sent["email_to"] = to
        sent["email_code"] = code
        return True, "gmail-smtp"

    with patch("app.routes.auth.send_email_otp", side_effect=fake_email):
        resp = client.post(
            "/register",
            data={
                "display_name": name,
                "email": email,
                "password": "StrongPassword!123",
                "confirm_password": "StrongPassword!123",
            },
            follow_redirects=False,
        )
    return resp, sent


def test_gmail_smtp_mocked_delivery_sends_html_email(app):
    with app.app_context():
        app.config.update(
            MAIL_PROVIDER="gmail",
            SMTP_HOST="smtp.gmail.com",
            SMTP_PORT=465,
            SMTP_USER="sender@gmail.com",
            SMTP_PASSWORD="app-password-placeholder",
            MAIL_FROM="Inkwell <sender@gmail.com>",
        )
        mock_server = MagicMock()
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_server
        with patch("app.services.mail.smtplib.SMTP_SSL", return_value=mock_ctx) as smtp_cls:
            ok, provider = send_email_otp("recipient@otherdomain.org", "123456", display_name="Priya")
            assert ok is True
            assert provider == "gmail-smtp"
            smtp_cls.assert_called_once()
            mock_server.login.assert_called_once()
            mock_server.send_message.assert_called_once()
            sent_msg = mock_server.send_message.call_args[0][0]
            assert sent_msg["To"] == "recipient@otherdomain.org"
            assert "123456" in str(sent_msg)


def test_email_otp_activates_account_and_unverified_cannot_login(client, app):
    resp, sent = _start_pending(client)
    assert resp.status_code == 302
    assert "/register/verify" in resp.headers["Location"]

    # Unverified account cannot log in
    bad_login = client.post(
        "/login",
        data={"identifier": "aarav@example.com", "password": "StrongPassword!123"},
        follow_redirects=True,
    )
    assert b"Invalid credentials" in bad_login.data

    with app.app_context():
        assert db.session.query(User).filter_by(email="aarav@example.com").first() is None
        assert db.session.query(PendingRegistration).count() == 1

    # Verify email -> permanent user created, pending removed
    e_resp = client.post("/register/verify/email", json={"code": sent["email_code"]})
    assert e_resp.status_code == 200
    assert e_resp.get_json()["complete"] is True
    with app.app_context():
        user = db.session.query(User).filter_by(email="aarav@example.com").one()
        assert user.role == "user"
        assert user.email_verified_at is not None
        assert db.session.query(PendingRegistration).count() == 0

    # Reuse fails because pending registration is gone
    reuse = client.post("/register/verify/email", json={"code": sent["email_code"]})
    assert reuse.status_code == 400


def test_incorrect_and_expired_email_otp_rejected(client, app):
    _, sent = _start_pending(client)

    wrong_code = "000000" if sent["email_code"] != "000000" else "999999"
    assert client.post("/register/verify/email", json={"code": wrong_code}).status_code == 400

    with app.app_context():
        p = db.session.query(PendingRegistration).one()
        p.email_otp_expires_at = utcnow() - timedelta(minutes=1)
        db.session.commit()
    exp = client.post("/register/verify/email", json={"code": sent["email_code"]})
    assert exp.status_code == 400
    assert "expired" in exp.get_json()["error"].lower()


def test_resend_cooldown_and_max_attempts_lockout(client):
    _, sent = _start_pending(client)

    cd = client.post("/register/resend", json={})
    assert cd.status_code == 429

    wrong = "111111" if sent["email_code"] != "111111" else "222222"
    for _ in range(5):
        assert client.post("/register/verify/email", json={"code": wrong}).status_code == 400

    locked = client.post("/register/verify/email", json={"code": sent["email_code"]})
    assert locked.status_code == 429


def test_duplicate_email_registration_generic_response(client, make_user):
    existing = make_user("dup_check", role="user")

    r_email = client.post(
        "/register",
        data={
            "display_name": "Someone",
            "email": existing.email,
            "password": "StrongPassword!123",
            "confirm_password": "StrongPassword!123",
        },
        follow_redirects=True,
    )
    assert b"Unable to start registration" in r_email.data


def test_email_provider_failure_preserves_pending_registration(client, app):
    with patch("app.routes.auth.send_email_otp", return_value=(False, "smtp-error")):
        resp = client.post(
            "/register",
            data={
                "display_name": "Retry User",
                "email": "retry@example.com",
                "password": "StrongPassword!123",
                "confirm_password": "StrongPassword!123",
            },
            follow_redirects=False,
        )
    assert resp.status_code == 302
    assert "/register/verify" in resp.headers["Location"]

    with app.app_context():
        p = db.session.query(PendingRegistration).filter_by(email="retry@example.com").one()
        assert p.email_verified_at is None
        assert db.session.query(User).filter_by(email="retry@example.com").first() is None
