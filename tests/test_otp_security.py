from unittest.mock import patch

from app.extensions import db
from app.models import User
from app.services.otp import canonicalize_email, validate_phone_e164


def test_gmail_canonicalization_and_allow_only_gmail_flag(app):
    with app.app_context():
        app.config["ALLOW_ONLY_GMAIL"] = False
        norm, canon = canonicalize_email("Alice.Smith+news@googlemail.com")
        assert canon == "alicesmith@gmail.com"
        norm_corp, canon_corp = canonicalize_email("recruiter@company.io")
        assert norm_corp == canon_corp == "recruiter@company.io"

        app.config["ALLOW_ONLY_GMAIL"] = True
        try:
            canonicalize_email("recruiter@company.io")
            assert False, "Expected ValueError for non-Gmail when ALLOW_ONLY_GMAIL=True"
        except ValueError as exc:
            assert "Gmail" in str(exc)


def test_phone_e164_validation():
    assert validate_phone_e164("+91 98765-43210") == "+919876543210"
    try:
        validate_phone_e164("9876543210")
        assert False, "Expected ValueError for missing + country code"
    except ValueError:
        pass


def test_email_otp_full_lifecycle_cooldown_and_single_use(client, app):
    captured = {}

    def fake_send(email, code):
        captured["email"] = email
        captured["code"] = code
        return True, "test-mock"

    with patch("app.services.otp.send_email_otp", side_effect=fake_send):
        r1 = client.post("/auth/otp/request", json={"channel": "email", "identifier": "j.doe+tag@gmail.com"})
        assert r1.status_code == 200
        assert "eligible" in r1.get_json()["message"]

        # 60s cooldown blocks immediate resend
        r_cd = client.post("/auth/otp/request", json={"channel": "email", "identifier": "jdoe@gmail.com"})
        assert r_cd.status_code == 429

        # Valid code signs in & verifies email
        v1 = client.post(
            "/auth/otp/verify",
            json={"channel": "email", "identifier": "jdoe@gmail.com", "code": captured["code"]},
        )
        assert v1.status_code == 200
        assert v1.get_json()["ok"] is True

        # Replay of same code fails (single-use)
        client.post("/logout")
        v_replay = client.post(
            "/auth/otp/verify",
            json={"channel": "email", "identifier": "jdoe@gmail.com", "code": captured["code"]},
        )
        assert v_replay.status_code == 400

    with app.app_context():
        user = db.session.query(User).filter_by(email_canonical="jdoe@gmail.com").one()
        assert user.role == "user"
        assert user.email_verified_at is not None


def test_otp_lockout_after_five_wrong_attempts(client):
    captured = {}

    def fake_send(phone, code):
        captured["code"] = code
        return True, "test-mock"

    with patch("app.services.otp.send_sms_otp", side_effect=fake_send):
        r = client.post("/auth/otp/request", json={"channel": "phone", "identifier": "+919876543210"})
        assert r.status_code == 200

        for _ in range(5):
            bad = client.post(
                "/auth/otp/verify",
                json={"channel": "phone", "identifier": "+919876543210", "code": "000000" if captured["code"] != "000000" else "999999"},
            )
            assert bad.status_code == 400

        # Even the real code is rejected after lockout
        locked = client.post(
            "/auth/otp/verify",
            json={"channel": "phone", "identifier": "+919876543210", "code": captured["code"]},
        )
        assert locked.status_code == 400
