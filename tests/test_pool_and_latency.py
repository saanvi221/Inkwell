from unittest.mock import patch

from sqlalchemy import event

from app.config import build_engine_options
from app.extensions import db
from app.models import User


def test_postgres_engine_options_hardened_and_sqlite_empty():
    pg_opts = build_engine_options("postgresql+psycopg://u:p@ep-pooler.neon.tech/db")
    assert pg_opts["pool_pre_ping"] is True
    assert pg_opts["pool_recycle"] == 60
    assert pg_opts["pool_size"] == 5
    assert pg_opts["max_overflow"] == 5
    ca = pg_opts["connect_args"]
    assert ca["prepare_threshold"] is None
    assert ca["connect_timeout"] == 10
    assert ca["keepalives"] == 1
    assert ca["keepalives_idle"] == 30
    assert ca["keepalives_interval"] == 10
    assert ca["keepalives_count"] == 5

    assert build_engine_options("sqlite:///:memory:") == {}
    assert build_engine_options("sqlite:///instance/local_dev.db") == {}


def test_register_skips_dns_mx_lookup_by_default(client, app):
    with patch("app.services.otp.validate_email", wraps=__import__("email_validator").validate_email) as spy, patch(
        "app.routes.auth.send_email_otp", return_value=(True, "gmail-smtp")
    ), patch("app.routes.auth.send_sms_otp", return_value=(True, "msg91")):
        resp = client.post(
            "/register",
            data={
                "display_name": "Fast User",
                "email": "fast.user@example.com",
                "phone": "+919876543211",
                "password": "StrongPassword!123",
                "confirm_password": "StrongPassword!123",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert spy.called
        _, kwargs = spy.call_args
        assert kwargs.get("check_deliverability") is False


def test_register_checks_duplicate_email_username_phone_in_single_select(client, app):
    with app.app_context():
        u = User(
            username="existing_one",
            display_name="Existing One",
            email="existing@example.com",
            email_canonical="existing@example.com",
            phone_e164="+919876543210",
            role="user",
            is_active=True,
        )
        u.set_password("StrongPassword!123")
        db.session.add(u)
        db.session.commit()

        select_count = 0

        def count_selects(conn, cursor, statement, parameters, context, executemany):
            nonlocal select_count
            if statement.lstrip().upper().startswith("SELECT"):
                select_count += 1

        event.listen(db.engine, "before_cursor_execute", count_selects)
        try:
            resp = client.post(
                "/register",
                data={
                    "display_name": "Dup User",
                    "email": "existing@example.com",
                    "phone": "+919876543210",
                    "password": "StrongPassword!123",
                    "confirm_password": "StrongPassword!123",
                },
                follow_redirects=True,
            )
            assert resp.status_code == 200
            assert b"Unable to start registration" in resp.data
            assert select_count == 1
        finally:
            event.remove(db.engine, "before_cursor_execute", count_selects)
