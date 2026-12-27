from app.extensions import db
from app.models import AuditLog, Post, User


def test_register_defaults_to_reader_and_ignores_role_tampering(client, app):
    resp = client.post(
        "/register",
        data={
            "username": "new_reader",
            "display_name": "New Reader",
            "email": "new_reader@example.com",
            "password": "StrongPassword!1",
            "role": "admin",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    with app.app_context():
        user = db.session.query(User).filter_by(username="new_reader").one()
        assert user.role == "reader"
        assert user.check_password("StrongPassword!1")
        assert user.password_hash.startswith("scrypt:")


def test_login_logout_and_wrong_password(client, make_user):
    make_user("alice", role="reader", password="CorrectPassword!1")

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


def test_reader_blocked_from_studio_and_admin(client, make_user, login_as):
    make_user("reader_one", role="reader")
    login_as("reader_one")

    assert client.get("/studio").status_code == 403
    assert client.get("/studio/new").status_code == 403
    assert client.get("/admin").status_code == 403


def test_enable_author_mode_writes_audit_log(client, app, make_user, login_as):
    make_user("reader_upgrade", role="reader")
    login_as("reader_upgrade")

    resp = client.post(
        "/profile",
        data={"intent": "enable_author"},
        follow_redirects=False,
    )
    assert resp.status_code == 302

    with app.app_context():
        user = db.session.query(User).filter_by(username="reader_upgrade").one()
        assert user.role == "author"
        log = (
            db.session.query(AuditLog)
            .filter_by(actor_id=user.id, action="user.enable_author")
            .first()
        )
        assert log is not None


def test_author_cannot_edit_or_delete_another_authors_post(client, make_user, login_as):
    make_user("author_a", role="author")
    make_user("author_b", role="author")

    login_as("author_a")
    create_resp = client.post(
        "/api/posts",
        json={
            "title": "Author A Exclusive Post",
            "body_markdown": "Protected essay body.",
            "status": "published",
        },
    )
    assert create_resp.status_code == 201
    post_id = create_resp.get_json()["id"]
    client.post("/logout")

    login_as("author_b")
    assert client.get(f"/studio/{post_id}/edit").status_code == 403
    assert (
        client.put(f"/api/posts/{post_id}", json={"title": "Hijacked Title"}).status_code == 403
    )
    assert client.delete(f"/api/posts/{post_id}").status_code == 403


def test_admin_can_moderate_post_and_self_demotion_is_blocked(client, app, make_user, login_as):
    admin = make_user("site_admin", role="admin")
    author = make_user("writer_one", role="author")
    admin_id = admin.id

    with app.app_context():
        post = Post(
            author_id=author.id,
            title="Moderated Essay",
            slug="moderated-essay",
            body_markdown="Original content.",
            body_html="<p>Original content.</p>",
            status="draft",
            reading_time_minutes=1,
        )
        db.session.add(post)
        db.session.commit()
        post_id = post.id

    login_as("site_admin")
    assert client.get("/admin").status_code == 200

    mod_resp = client.post(
        f"/admin/posts/{post_id}/status",
        data={"action": "published"},
        follow_redirects=False,
    )
    assert mod_resp.status_code == 302
    with app.app_context():
        assert db.session.get(Post, post_id).status == "published"

    demote_resp = client.post(
        f"/admin/users/{admin_id}/role",
        data={"role": "reader", "is_active": "true"},
        follow_redirects=True,
    )
    assert demote_resp.status_code == 200
    assert b"Self-demotion guard" in demote_resp.data
    with app.app_context():
        assert db.session.get(User, admin_id).role == "admin"
