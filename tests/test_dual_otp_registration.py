import io
import json
from datetime import timedelta
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import PendingRegistration, User, utcnow
from app.services.mail import send_via_gmail_smtp
from app.services.sms import send_via_msg91


def _start_pending(client, email="aarav@example.com", phone="+919876543210", name="Aarav Sharma"):
    sent = {}

    def fake_email(to, code, display_name=None):
        sent["email_to"] = to
        sent["email_code"] = code
        return True, "gmail-smtp"

    def fake_sms(mobile, code):
        sent["phone_to"] = mobile
        sent["phone_code"] = code
        return True, "msg91"

    with patch("app.routes.auth.send_email_otp", side_effect=fake_email), patch(
        "app.routes.auth.send_sms_otp", side_effect=fake_sms
    ):
        resp = client.post(
            "/register",
            data={
                "display_name": name,
                "email": email,
                "phone": phone,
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
            from app.services.mail import send_email_otp

            ok, provider = send_email_otp("recipient@otherdomain.org", "123456", display_name="Priya")
            assert ok is True
            assert provider == "gmail-smtp"
            smtp_cls.assert_called_once()
            mock_server.login.assert_called_once()
            mock_server.send_message.assert_called_once()
            sent_msg = mock_server.send_message.call_args[0][0]
            assert sent_msg["To"] == "recipient@otherdomain.org"
            assert "123456" in str(sent_msg)


def test_msg91_sms_mocked_api_sends_dlt_payload(app):
    with app.app_context():
        app.config.update(
            SMS_PROVIDER="msg91",
            MSG91_AUTH_KEY="test-auth-key",
            MSG91_TEMPLATE_ID="dlt-template-id",
            MSG91_SENDER_ID="INKWLL",
            MSG91_ENTITY_ID="dlt-entity-id",
        )
        fake_resp = MagicMock()
        fake_resp.status = 200
        fake_resp.read.return_value = json.dumps({"type": "success", "request_id": "abc"}).encode("utf-8")
        fake_resp.__enter__.return_value = fake_resp

        with patch("app.services.sms.urllib.request.urlopen", return_value=fake_resp) as mock_open:
            ok, provider = send_via_msg91("+919876543210", "654321")
            assert ok is True
            assert provider == "msg91"
            req_obj = mock_open.call_args[0][0]
            assert "control.msg91.com/api/v5/otp" in req_obj.full_url
            assert "mobile=919876543210" in req_obj.full_url
            assert "template_id=dlt-template-id" in req_obj.full_url
            assert req_obj.headers.get("Authkey") == "test-auth-key"


def test_dual_otp_activates_only_after_both_verified_and_unverified_cannot_login(client, app):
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

    # Verify email only -> account STILL NOT created
    e_resp = client.post("/register/verify/email", json={"code": sent["email_code"]})
    assert e_resp.status_code == 200
    assert e_resp.get_json()["complete"] is False
    with app.app_context():
        assert db.session.query(User).filter_by(email="aarav@example.com").first() is None
        assert db.session.query(PendingRegistration).count() == 1

    # Verify phone -> BOTH verified -> permanent user created, pending removed
    p_resp = client.post("/register/verify/phone", json={"code": sent["phone_code"]})
    assert p_resp.status_code == 200
    assert p_resp.get_json()["complete"] is True
    with app.app_context():
        user = db.session.query(User).filter_by(email="aarav@example.com").one()
        assert user.role == "user"
        assert user.email_verified_at is not None
        assert user.phone_verified_at is not None
        assert db.session.query(PendingRegistration).count() == 0


def test_incorrect_expired_and_reused_otp_rejected(client, app):
    _, sent = _start_pending(client)

    # Incorrect OTP
    wrong_code = "000000" if sent["email_code"] != "000000" else "999999"
    bad = client.post("/register/verify/email", json={"code": wrong_code})
    assert bad.status_code == 400

    # Expired OTP
    with app.app_context():
        p = db.session.query(PendingRegistration).one()
        p.email_otp_expires_at = utcnow() - timedelta(minutes=1)
        db.session.commit()
    exp = client.post("/register/verify/email", json={"code": sent["email_code"]})
    assert exp.status_code == 400
    assert "expired" in exp.get_json()["error"].lower()

    # Valid phone verification clears phone_otp_hash (single-use / no reuse)
    assert client.post("/register/verify/phone", json={"code": sent["phone_code"]}).status_code == 200
    reuse = client.post("/register/verify/phone", json={"code": sent["phone_code"]})
    assert reuse.status_code == 200  # idempotent already_verified response
    with app.app_context():
        p = db.session.query(PendingRegistration).one()
        assert p.phone_otp_hash is None


def test_resend_cooldown_and_max_attempts_lockout(client, app):
    _, sent = _start_pending(client)

    # Immediate resend blocked by 60s cooldown
    cd = client.post("/register/resend", json={"channel": "email"})
    assert cd.status_code == 429

    # 5 wrong attempts lock out the OTP
    wrong = "111111" if sent["email_code"] != "111111" else "222222"
    for idx in range(5):
        r = client.post("/register/verify/email", json={"code": wrong})
        assert r.status_code == 400

    locked = client.post("/register/verify/email", json={"code": sent["email_code"]})
    assert locked.status_code == 429


def test_duplicate_email_and_phone_registration_generic_response(client, make_user):
    existing = make_user("dup_check", role="user")
    existing.phone_e164 = "+919876543299"
    db.session.commit()

    r_email = client.post(
        "/register",
        data={
            "display_name": "Someone",
            "email": existing.email,
            "phone": "+919876543200",
            "password": "StrongPassword!123",
            "confirm_password": "StrongPassword!123",
        },
        follow_redirects=True,
    )
    assert b"Unable to start registration" in r_email.data

    r_phone = client.post(
        "/register",
        data={
            "display_name": "Someone Else",
            "email": "unique_person@example.com",
            "phone": "+919876543299",
            "password": "StrongPassword!123",
            "confirm_password": "StrongPassword!123",
        },
        follow_redirects=True,
    )
    assert b"Unable to start registration" in r_phone.data


def test_provider_failures_preserve_pending_registration_without_marking_verified(client, app):
    with patch("app.routes.auth.send_email_otp", return_value=(False, "smtp-error")), patch(
        "app.routes.auth.send_sms_otp", return_value=(False, "msg91-error")
    ):
        resp = client.post(
            "/register",
            data={
                "display_name": "Retry User",
                "email": "retry@example.com",
                "phone": "+919876543255",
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
        assert p.phone_verified_at is None
        assert db.session.query(User).filter_by(email="retry@example.com").first() is None
