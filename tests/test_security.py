from app import create_app
from app.extensions import db, limiter
from app.models import User


def test_nh3_strips_xss_in_preview_and_saved_post(client, make_user, login_as):
    make_user("sec_user", role="user")
    login_as("sec_user")

    payload = (
        "# Safe Title\n\n"
        "<script>alert('xss')</script>\n\n"
        "<img src=x onerror=alert(1)>\n\n"
        "[Click me](javascript:alert(2))\n\n"
        "[Safe link](https://example.com)"
    )

    prev = client.post("/api/preview", json={"markdown": payload})
    assert prev.status_code == 200
    html = prev.get_json()["html"]
    assert "<script" not in html.lower()
    assert "onerror" not in html.lower()
    assert "javascript:" not in html.lower()
    assert "nofollow ugc" in html

    saved = client.post(
        "/api/posts",
        json={"title": "XSS Guard Test", "body_markdown": payload, "status": "published"},
    )
    assert saved.status_code == 201
    slug = saved.get_json()["slug"]
    page = client.get(f"/posts/{slug}")
    assert page.status_code == 200
    body = page.data.decode("utf-8").lower()
    assert "alert('xss')" not in body
    assert "onerror=" not in body


def test_cover_url_rejects_non_http_schemes(client, make_user, login_as):
    make_user("cover_user", role="user")
    login_as("cover_user")

    resp = client.post(
        "/api/posts",
        json={
            "title": "Bad Cover Test",
            "body_markdown": "Valid body.",
            "cover_url": "javascript:alert(1)",
            "status": "draft",
        },
    )
    assert resp.status_code == 400


def test_csrf_blocks_missing_token_when_enabled():
    app = create_app(
        "testing",
        test_config={
            "TESTING": True,
            "WTF_CSRF_ENABLED": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "RATELIMIT_ENABLED": False,
        },
    )
    with app.app_context():
        db.create_all()
        client = app.test_client()
        assert client.post("/login", data={"identifier": "x", "password": "y"}).status_code == 400
        db.drop_all()


def test_rate_limiter_triggers_429_on_rapid_login():
    app = create_app(
        "testing",
        test_config={
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "RATELIMIT_ENABLED": True,
            "RATELIMIT_STORAGE_URI": "memory://",
        },
    )
    with app.app_context():
        db.create_all()
        if getattr(limiter, "_storage", None) is not None:
            limiter.reset()
        u = User(
            username="rl_user",
            display_name="RL User",
            email="rl@example.com",
            email_canonical="rl@example.com",
            role="user",
            is_active=True,
        )
        u.set_password("StrongPass!123")
        db.session.add(u)
        db.session.commit()

        client = app.test_client()
        statuses = [
            client.post("/login", data={"identifier": "rl_user", "password": "wrong"}).status_code
            for _ in range(6)
        ]
        assert 429 in statuses
        db.drop_all()


def test_health_is_minimal_benchmarks_404_and_telemetry_hidden_for_non_admin(client, make_user, login_as):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json() == {"status": "ok"}

    assert client.get("/benchmarks").status_code == 404

    anon = client.get("/")
    assert anon.status_code == 200
    assert "X-Cache" not in anon.headers
    assert "X-Query-Mode" not in anon.headers
    assert "X-Response-Time-Ms" not in anon.headers
    assert "Content-Security-Policy" in anon.headers
    assert "nonce-" in anon.headers["Content-Security-Policy"]
    assert anon.headers.get("X-Frame-Options") == "DENY"
    assert anon.headers.get("X-Content-Type-Options") == "nosniff"
    assert b"telemetry-pill" not in anon.data

    make_user("plain_user", role="user")
    login_as("plain_user")
    user_home = client.get("/")
    assert "X-Cache" not in user_home.headers
    assert b"telemetry-pill" not in user_home.data
