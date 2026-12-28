import json
import urllib.error
from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models import User
from app.services.mail import send_email_otp as mail_send_email_otp
from app.services.otp import canonicalize_email


def test_gmail_canonicalization_and_allow_only_gmail_flag(app):
    with app.app_context():
        app.config["ALLOW_ONLY_GMAIL"] = False
        _, canon = canonicalize_email("Alice.Smith+news@googlemail.com")
        assert canon == "alicesmith@gmail.com"
        norm_corp, canon_corp = canonicalize_email("recruiter@company.io")
        assert norm_corp == canon_corp == "recruiter@company.io"

        app.config["ALLOW_ONLY_GMAIL"] = True
        try:
            canonicalize_email("recruiter@company.io")
            assert False, "Expected ValueError for non-Gmail when ALLOW_ONLY_GMAIL=True"
        except ValueError as exc:
            assert "Gmail" in str(exc)


def test_email_otp_login_lifecycle_cooldown_and_single_use(client, app):
    captured = {}

    def fake_send(email, code, display_name=None):
        captured["email"] = email
        captured["code"] = code
        return True, "gmail-smtp"

    with patch("app.services.otp.send_email_otp", side_effect=fake_send):
        r1 = client.post("/auth/otp/request", json={"identifier": "j.doe+tag@gmail.com"})
        assert r1.status_code == 200
        assert "eligible" in r1.get_json()["message"]
        assert "dev_code" not in r1.get_json()

        r_cd = client.post("/auth/otp/request", json={"identifier": "jdoe@gmail.com"})
        assert r_cd.status_code == 429

        v1 = client.post(
            "/auth/otp/verify",
            json={"identifier": "jdoe@gmail.com", "code": captured["code"]},
        )
        assert v1.status_code == 200
        assert v1.get_json()["ok"] is True

        client.post("/logout")
        v_replay = client.post(
            "/auth/otp/verify",
            json={"identifier": "jdoe@gmail.com", "code": captured["code"]},
        )
        assert v_replay.status_code == 400

    with app.app_context():
        user = db.session.query(User).filter_by(email_canonical="jdoe@gmail.com").one()
        assert user.role == "user"
        assert user.email_verified_at is not None


def test_email_otp_login_lockout_after_five_wrong_attempts(client):
    captured = {}

    def fake_send(email, code, display_name=None):
        captured["code"] = code
        return True, "gmail-smtp"

    with patch("app.services.otp.send_email_otp", side_effect=fake_send):
        r = client.post("/auth/otp/request", json={"identifier": "lockout@example.com"})
        assert r.status_code == 200

        wrong = "000000" if captured["code"] != "000000" else "999999"
        for _ in range(5):
            assert (
                client.post(
                    "/auth/otp/verify",
                    json={"identifier": "lockout@example.com", "code": wrong},
                ).status_code
                == 400
            )

        assert (
            client.post(
                "/auth/otp/verify",
                json={"identifier": "lockout@example.com", "code": captured["code"]},
            ).status_code
            == 400
        )


def test_email_provider_smtp_overrides_stale_resend_key_and_strips_app_password(app):
    with app.app_context():
        app.config.update(
            EMAIL_PROVIDER="smtp",
            RESEND_API_KEY="re_stale_key_should_be_ignored",
            SMTP_HOST="smtp.gmail.com",
            SMTP_PORT=465,
            SMTP_USER="sender@gmail.com",
            SMTP_PASSWORD="abcd efgh ijkl mnop",
            MAIL_FROM="onboarding@resend.dev",
        )
        mock_server = MagicMock()
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_server

        with (
            patch("app.services.mail.smtplib.SMTP_SSL", return_value=mock_ctx) as ssl_cls,
            patch("app.services.mail.urllib.request.urlopen") as resend_call,
        ):
            ok, provider = mail_send_email_otp("user@gmail.com", "654321")
            assert ok is True
            assert provider == "gmail-smtp"
            ssl_cls.assert_called_once()
            resend_call.assert_not_called()
            # App password spaces stripped before login
            mock_server.login.assert_called_once_with("sender@gmail.com", "abcdefghijklmnop")
            # Resend sandbox sender falls back to SMTP_USER
            sent_msg = mock_server.send_message.call_args[0][0]
            assert sent_msg["From"] == "Inkwell <sender@gmail.com>"


def test_smtp_port_587_uses_starttls_and_blank_from_uses_smtp_user(app):
    with app.app_context():
        app.config.update(
            EMAIL_PROVIDER="smtp",
            SMTP_HOST="smtp.gmail.com",
            SMTP_PORT=587,
            SMTP_USER="sender@gmail.com",
            SMTP_PASSWORD="  qrst uvwx yzab cdef  ",
            MAIL_FROM="",
        )
        mock_server = MagicMock()
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_server

        with (
            patch("app.services.mail.smtplib.SMTP", return_value=mock_ctx) as smtp_cls,
            patch("app.services.mail.smtplib.SMTP_SSL") as ssl_cls,
        ):
            ok, provider = mail_send_email_otp("reader@example.com", "112233")
            assert ok is True
            assert provider == "gmail-smtp"
            smtp_cls.assert_called_once()
            ssl_cls.assert_not_called()
            mock_server.starttls.assert_called_once()
            mock_server.login.assert_called_once_with("sender@gmail.com", "qrstuvwxyzabcdef")
            sent_msg = mock_server.send_message.call_args[0][0]
            assert sent_msg["From"] == "Inkwell <sender@gmail.com>"


def test_dotted_gmail_canonical_otp_end_to_end(client, app):
    captured = {}

    def fake_send(email, code, display_name=None):
        captured["email"] = email
        captured["code"] = code
        return True, "gmail-smtp"

    dotted = "saanvimishra.x.c.10156@gmail.com"
    with patch("app.services.otp.send_email_otp", side_effect=fake_send):
        req_resp = client.post("/auth/otp/request", json={"identifier": dotted})
        assert req_resp.status_code == 200
        # Real dotted email is used for delivery
        assert captured["email"] == dotted

        ver_resp = client.post(
            "/auth/otp/verify",
            json={"identifier": dotted, "code": captured["code"]},
        )
        assert ver_resp.status_code == 200
        assert ver_resp.get_json()["ok"] is True

    with app.app_context():
        user = (
            db.session.query(User)
            .filter_by(email_canonical="saanvimishraxc10156@gmail.com")
            .one()
        )
        assert user.email == dotted
        assert user.email_verified_at is not None


def test_register_verify_shows_pending_badge_and_clears_cooldown_on_send_failure(client, caplog):
    # First POST /register fails to deliver email
    with patch("app.routes.auth.send_email_otp", side_effect=RuntimeError("smtp timeout")):
        reg_resp = client.post(
            "/register",
            data={
                "display_name": "Retry Tester",
                "email": "retry.tester@gmail.com",
                "password": "StrongPassword!123",
                "confirm_password": "StrongPassword!123",
            },
            follow_redirects=True,
        )
    assert reg_resp.status_code == 200
    html = reg_resp.data.decode("utf-8")
    # Must NOT show premature Verified badge before OTP verification
    assert "✓ Verified" not in html
    assert "Pending verification" in html
    # Cooldown must be 0 so Resend Email OTP button is immediately unlocked
    assert 'data-cooldown="0"' in html
    assert "Resend Email OTP" in html
    assert "Email OTP delivery failed (register): RuntimeError: smtp timeout" in caplog.text

    # Immediate retry succeeds because cooldown was cleared on failure
    captured = {}

    def fake_send(email, code, display_name=None):
        captured["email"] = email
        captured["code"] = code
        return True, "gmail-smtp"

    with patch("app.routes.auth.send_email_otp", side_effect=fake_send):
        resend_resp = client.post("/register/resend", json={})
        assert resend_resp.status_code == 200
        assert resend_resp.get_json()["ok"] is True
        assert captured["email"] == "retry.tester@gmail.com"

        ver_resp = client.post("/register/verify/email", json={"code": captured["code"]})
        assert ver_resp.status_code == 200
        assert ver_resp.get_json()["complete"] is True


def test_otp_request_failure_clears_cooldown_for_immediate_retry(client, caplog):
    with patch("app.services.otp.send_email_otp", side_effect=RuntimeError("temp error")):
        r1 = client.post("/auth/otp/request", json={"identifier": "retry.login@gmail.com"})
        assert r1.status_code == 503
        assert "Email OTP delivery failed (otp/request): RuntimeError: temp error" in caplog.text

    # Immediate retry should NOT return 429 cooldown
    with patch("app.services.otp.send_email_otp", return_value=(True, "gmail-smtp")):
        r2 = client.post("/auth/otp/request", json={"identifier": "retry.login@gmail.com"})
        assert r2.status_code == 200
        assert r2.get_json()["ok"] is True


def test_ping_is_db_free_redis_free_and_exempt_from_rate_limit(client):
    with (
        patch("app.routes.health.db.session.execute", side_effect=AssertionError("DB must not be called")),
        patch("app.services.cache.cache_service._get_redis", side_effect=AssertionError("Redis must not be called")),
    ):
        for _ in range(10):
            r_get = client.get("/ping")
            assert r_get.status_code == 200
            assert r_get.data == b"ok"
            assert r_get.content_type.startswith("text/plain")

            r_head = client.head("/ping")
            assert r_head.status_code == 200
            assert r_head.data == b""


def test_email_provider_brevo_posts_expected_payload_and_headers(app):
    with app.app_context():
        app.config.update(
            EMAIL_PROVIDER="brevo",
            BREVO_API_KEY="xkeysib-fake-test-key",
            BREVO_SENDER_EMAIL="Inkwell Team <noreply@inkwell.test>",
            BREVO_SENDER_NAME="Inkwell",
        )
        fake_resp = MagicMock()
        fake_resp.status = 201
        fake_ctx = MagicMock()
        fake_ctx.__enter__.return_value = fake_resp

        with patch("app.services.mail.urllib.request.urlopen", return_value=fake_ctx) as mock_open:
            ok, provider = mail_send_email_otp("reader@example.com", "246810", display_name="Priya")
            assert ok is True
            assert provider == "brevo"
            mock_open.assert_called_once()
            req = mock_open.call_args[0][0]
            assert req.full_url == "https://api.brevo.com/v3/smtp/email"
            assert req.get_header("Api-key") == "xkeysib-fake-test-key"
            assert req.get_header("Content-type") == "application/json"
            assert req.get_header("Accept") == "application/json"
            assert req.get_header("User-agent") == "Inkwell/1.0"
            body = json.loads(req.data.decode("utf-8"))
            assert body["sender"] == {"name": "Inkwell", "email": "noreply@inkwell.test"}
            assert body["to"] == [{"email": "reader@example.com"}]
            assert "246810" in body["textContent"]
            assert "246810" in body["htmlContent"]


def test_brevo_error_is_sanitized_and_clears_resend_cooldown(client, app, caplog):
    secret_key = "xkeysib-super-secret-value-never-log"
    with app.app_context():
        app.config.update(
            EMAIL_PROVIDER="brevo",
            BREVO_API_KEY=secret_key,
            BREVO_SENDER_EMAIL="noreply@inkwell.test",
            BREVO_SENDER_NAME="Inkwell",
        )

    http_err = urllib.error.HTTPError(
        url="https://api.brevo.com/v3/smtp/email",
        code=401,
        msg="Unauthorized",
        hdrs=None,
        fp=None,
    )
    with patch("app.services.mail.urllib.request.urlopen", side_effect=http_err):
        r1 = client.post(
            "/register",
            data={
                "display_name": "Brevo Retry",
                "email": "brevo.retry@example.com",
                "password": "StrongPassword!123",
                "confirm_password": "StrongPassword!123",
            },
            follow_redirects=True,
        )
    assert r1.status_code == 200
    assert 'data-cooldown="0"' in r1.data.decode("utf-8")
    assert "HTTP 401" in caplog.text
    assert secret_key not in caplog.text

    fake_resp = MagicMock()
    fake_resp.status = 201
    fake_ctx = MagicMock()
    fake_ctx.__enter__.return_value = fake_resp
    with patch("app.services.mail.urllib.request.urlopen", return_value=fake_ctx):
        r2 = client.post("/register/resend", json={})
        assert r2.status_code == 200
        assert r2.get_json()["ok"] is True


def test_email_provider_smtp_beats_brevo_and_auto_picks_brevo(app):
    with app.app_context():
        app.config.update(
            EMAIL_PROVIDER="smtp",
            BREVO_API_KEY="xkeysib-present-but-ignored",
            BREVO_SENDER_EMAIL="noreply@inkwell.test",
            SMTP_HOST="smtp.gmail.com",
            SMTP_PORT=465,
            SMTP_USER="sender@gmail.com",
            SMTP_PASSWORD="abcd efgh ijkl mnop",
            MAIL_FROM="",
        )
        mock_server = MagicMock()
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_server

        with (
            patch("app.services.mail.smtplib.SMTP_SSL", return_value=mock_ctx) as ssl_cls,
            patch("app.services.mail.urllib.request.urlopen") as http_call,
        ):
            ok, provider = mail_send_email_otp("user@gmail.com", "135791")
            assert ok is True
            assert provider == "gmail-smtp"
            ssl_cls.assert_called_once()
            http_call.assert_not_called()

        # Now EMAIL_PROVIDER=auto picks Brevo when BREVO_API_KEY is set
        app.config["EMAIL_PROVIDER"] = "auto"
        fake_resp = MagicMock()
        fake_resp.status = 201
        fake_http_ctx = MagicMock()
        fake_http_ctx.__enter__.return_value = fake_resp
        with (
            patch("app.services.mail.smtplib.SMTP_SSL") as ssl_cls2,
            patch("app.services.mail.urllib.request.urlopen", return_value=fake_http_ctx) as http_call2,
        ):
            ok, provider = mail_send_email_otp("user@gmail.com", "975310")
            assert ok is True
            assert provider == "brevo"
            http_call2.assert_called_once()
            ssl_cls2.assert_not_called()
