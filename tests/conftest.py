import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.config import normalize_database_url  # noqa: E402
from app.extensions import db, limiter  # noqa: E402
from app.models import (  # noqa: E402
    AuditLog,
    Bookmark,
    MediaAsset,
    PendingRegistration,
    Post,
    PostLink,
    PostTag,
    Tag,
    User,
    ensure_postgres_fts_index,
)
from app.services.cache import cache_service  # noqa: E402
from app.services.otp import reset_memory_otp_store  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    """Create an isolated Flask app using TEST_DATABASE_URL (CI) or SQLite :memory: (local)."""
    test_db_url = (os.environ.get("TEST_DATABASE_URL") or "").strip()
    test_redis_url = (os.environ.get("TEST_REDIS_URL") or "").strip()
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    overrides: dict = {
        "TESTING": True,
        "DEBUG": False,
        "SECRET_KEY": "pytest-secret-key",
        "WTF_CSRF_ENABLED": False,
        "SESSION_COOKIE_SECURE": False,
        "RATELIMIT_ENABLED": False,
        "RATELIMIT_STORAGE_URI": "memory://",
        "CACHE_TYPE": "SimpleCache",
        "CACHE_REDIS_URL": None,
        "UPLOAD_DIR": upload_dir,
        "ALLOW_ONLY_GMAIL": False,
        "CHECK_EMAIL_DELIVERABILITY": False,
        "CLOUDINARY_URL": "",
        "CLOUDINARY_CLOUD_NAME": "",
        "RESEND_API_KEY": "",
        "SMTP_HOST": "",
    }

    if test_db_url:
        overrides["SQLALCHEMY_DATABASE_URI"] = normalize_database_url(test_db_url)
    else:
        overrides["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

    if test_redis_url:
        overrides["CACHE_TYPE"] = "RedisCache"
        overrides["CACHE_REDIS_URL"] = test_redis_url
        overrides["RATELIMIT_STORAGE_URI"] = test_redis_url

    flask_app = create_app("testing", test_config=overrides)

    with flask_app.app_context():
        cache_service._memory.clear()
        cache_service._redis_client = None
        reset_memory_otp_store()
        if test_db_url:
            db.create_all()
            ensure_postgres_fts_index(db.engine)
            for model in (Bookmark, PostLink, MediaAsset, PostTag, Post, Tag, AuditLog, PendingRegistration, User):
                db.session.query(model).delete()
            db.session.commit()
        else:
            db.create_all()

        if getattr(limiter, "_storage", None) is not None:
            limiter.reset()
        yield flask_app

        db.session.remove()
        if test_db_url:
            for model in (Bookmark, PostLink, MediaAsset, PostTag, Post, Tag, AuditLog, PendingRegistration, User):
                db.session.query(model).delete()
            db.session.commit()
        else:
            db.drop_all()
        cache_service._memory.clear()
        reset_memory_otp_store()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def make_user(app):
    def _create(username: str, role: str = "user", password: str = "StrongPass!123"):
        email = f"{username}@example.com"
        user = User(
            username=username,
            display_name=username.replace("_", " ").title(),
            email=email,
            email_canonical=email.lower(),
            role=role,
            is_active=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        return user

    return _create


@pytest.fixture()
def login_as(client):
    def _login(identifier: str, password: str = "StrongPass!123"):
        return client.post(
            "/login",
            data={"identifier": identifier, "password": password},
            follow_redirects=False,
        )

    return _login


def extract_csrf_token(html_text: str) -> str:
    match = re.search(r'<meta name="csrf-token" content="([^"]+)"', html_text)
    assert match, "CSRF meta token not found in HTML"
    return match.group(1)
