from unittest.mock import patch

from app.extensions import db
from app.models import AuditLog, PendingRegistration, Post, User


def test_register_forces_user_role_and_10_char_password(client, app):
    short = client.post(
        "/register",
        data={
            "display_name": "Short Pw",
            "email": "short@example.com",
            "phone": "+919876543210",
            "password": "short",
            "confirm_password": "short",
        },
        follow_redirects=True,
    )
    assert short.status_code == 200
    assert b"at least 10 characters" in short.data

    sent = {}

    def fake_email(to, code, display_name=None):
        sent["email_code"] = code
        return True, "gmail-smtp"

    def fake_sms(phone, code):
        sent["phone_code"] = code
        return True, "msg91"

    with patch("app.routes.auth.send_email_otp", side_effect=fake_email), patch(
        "app.routes.auth.send_sms_otp", side_effect=fake_sms
    ):
        resp = client.post(
            "/register",
            data={
                "username": "new_member",
                "display_name": "New Member",
                "email": "new.member+test@gmail.com",
                "phone": "+919876543210",
                "password": "StrongPassword!123",
                "confirm_password": "StrongPassword!123",
                "role": "admin",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "/register/verify" in resp.headers["Location"]

    # Not yet in active users until BOTH OTPs verified
    with app.app_context():
        assert db.session.query(User).filter_by(username="new_member").first() is None
        assert db.session.query(PendingRegistration).filter_by(username="new_member").count() == 1

    assert client.post("/register/verify/email", json={"code": sent["email_code"]}).status_code == 200
    assert client.post("/register/verify/phone", json={"code": sent["phone_code"]}).get_json()["complete"] is True

    with app.app_context():
        user = db.session.query(User).filter_by(username="new_member").one()
        assert user.role == "user"
        assert user.email_canonical == "newmember@gmail.com"
        assert user.email_verified_at is not None
        assert user.phone_verified_at is not None
        assert user.password_hash.startswith("scrypt:")


def test_login_logout_and_wrong_password(client, make_user):
    make_user("alice", role="user", password="CorrectPassword!1")

    bad = client.post(
        "/login",
        data={"identifier": "alice", "password": "WrongPassword!9"},
        follow_redirects=True,
    )
    assert bad.status_code == 200
    assert b"Invalid credentials" in bad.data

    ok = client.post(
        "/login",
        data={"identifier": "alice", "password": "CorrectPassword!1"},
        follow_redirects=False,
    )
    assert ok.status_code == 302

    out = client.post("/logout", follow_redirects=False)
    assert out.status_code == 302


def test_user_can_access_studio_immediately_and_is_blocked_from_admin(client, make_user, login_as):
    make_user("regular_user", role="user")
    login_as("regular_user")

    assert client.get("/studio").status_code == 200
    assert client.get("/studio/new").status_code == 200
    assert client.get("/admin").status_code == 403


def test_user_cannot_edit_or_delete_another_users_post_logs_idor(client, app, make_user, login_as):
    make_user("user_a", role="user")
    user_b = make_user("user_b", role="user")

    login_as("user_a")
    create_resp = client.post(
        "/api/posts",
        json={
            "title": "User A Exclusive Post",
            "body_markdown": "Protected essay body.",
            "status": "published",
        },
    )
    assert create_resp.status_code == 201
    post_id = create_resp.get_json()["id"]
    client.post("/logout")

    login_as("user_b")
    assert client.get(f"/studio/{post_id}/edit").status_code == 403
    assert client.put(f"/api/posts/{post_id}", json={"title": "Hijacked"}).status_code == 403
    assert client.delete(f"/api/posts/{post_id}").status_code == 403

    with app.app_context():
        attempts = (
            db.session.query(AuditLog)
            .filter_by(actor_id=user_b.id, action="security.idor_attempt", target_id=post_id)
            .count()
        )
        assert attempts == 3


def test_admin_can_moderate_any_post_and_self_demotion_is_blocked(client, app, make_user, login_as):
    admin = make_user("site_admin", role="admin")
    writer = make_user("writer_one", role="user")
    admin_id = admin.id

    with app.app_context():
        post = Post(
            author_id=writer.id,
            title="Moderated Essay",
            slug="moderated-essay",
            body_markdown="Original content.",
            body_html="<p>Original content.</p>",
            status="published",
            reading_time_minutes=1,
        )
        db.session.add(post)
        db.session.commit()
        post_id = post.id

    login_as("site_admin")
    assert client.get("/admin").status_code == 200
    assert client.put(f"/api/posts/{post_id}", json={"title": "Admin Edited Title"}).status_code == 200

    mod_resp = client.post(
        f"/admin/posts/{post_id}/status",
        data={"action": "draft"},
        follow_redirects=False,
    )
    assert mod_resp.status_code == 302
    with app.app_context():
        assert db.session.get(Post, post_id).status == "draft"

    demote_resp = client.post(
        f"/admin/users/{admin_id}/role",
        data={"role": "user", "is_active": "true"},
        follow_redirects=True,
    )
    assert demote_resp.status_code == 200
    assert b"Self-demotion guard" in demote_resp.data
    with app.app_context():
        assert db.session.get(User, admin_id).role == "admin"
