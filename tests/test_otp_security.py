from unittest.mock import patch

from app.extensions import db
from app.models import User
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
