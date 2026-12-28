import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _parse_bool_env(*keys: str, default: bool) -> bool:
    """Return the first set env var parsed as a boolean, or default."""
    for key in keys:
        raw = os.environ.get(key)
        if raw is not None and raw.strip() != "":
            return raw.strip().lower() in {"true", "1", "yes"}
    return default


def normalize_database_url(raw_url: str | None) -> str:
    """Normalize Postgres URLs for SQLAlchemy + psycopg3, or fall back to SQLite."""
    if not raw_url or not raw_url.strip():
        instance_dir = BASE_DIR / "instance"
        instance_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{(instance_dir / 'inkwell.db').as_posix()}"

    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("sqlite:///") and not url.startswith("sqlite:///:memory:"):
        raw_path = url[len("sqlite:///") :]
        p = Path(raw_path)
        if not p.is_absolute():
            p = (BASE_DIR / p).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{p.as_posix()}"
    return url


def build_engine_options(db_uri: str) -> dict:
    """Configure pooler-safe keepalives and disable prepared statements on PostgreSQL only."""
    if db_uri.startswith("postgresql"):
        return {
            "pool_pre_ping": True,
            "pool_recycle": 60,
            "pool_size": 5,
            "max_overflow": 5,
            "connect_args": {
                "prepare_threshold": None,
                "connect_timeout": 10,
                "keepalives": 1,
                "keepalives_idle": 30,
                "keepalives_interval": 10,
                "keepalives_count": 5,
            },
        }
    return {}


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-insecure-fallback-change-me"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    WTF_CSRF_TIME_LIMIT = 3600
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024

    CACHE_DEFAULT_TIMEOUT = 300
    RATELIMIT_HEADERS_ENABLED = True
    RATELIMIT_SWALLOW_ERRORS = True

    UPLOAD_DIR = BASE_DIR / "instance" / "uploads"
    MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024
    TRUST_PROXY = _parse_bool_env("TRUST_PROXY", default=False)

    # Auth / OTP policy
    ALLOW_ONLY_GMAIL = _parse_bool_env("ALLOW_ONLY_GMAIL", default=False)
    CHECK_EMAIL_DELIVERABILITY = _parse_bool_env("CHECK_EMAIL_DELIVERABILITY", default=False)
    OTP_EXPIRY_SECONDS = int((os.environ.get("OTP_EXPIRY_SECONDS") or "300").strip() or "300")
    OTP_RESEND_COOLDOWN = int((os.environ.get("OTP_RESEND_COOLDOWN") or "60").strip() or "60")
    OTP_MAX_ATTEMPTS = int((os.environ.get("OTP_MAX_ATTEMPTS") or "5").strip() or "5")

    # Configurable email delivery (auto | brevo | smtp | resend; gmail alias supported for MAIL_PROVIDER)
    EMAIL_PROVIDER = (
        os.environ.get("EMAIL_PROVIDER") or os.environ.get("MAIL_PROVIDER") or "auto"
    ).strip().strip('"').strip("'").lower()
    MAIL_PROVIDER = (os.environ.get("MAIL_PROVIDER") or "gmail").strip().strip('"').strip("'").lower()
    BREVO_API_KEY = (os.environ.get("BREVO_API_KEY") or "").strip().strip('"').strip("'")
    BREVO_SENDER_EMAIL = (os.environ.get("BREVO_SENDER_EMAIL") or "").strip().strip('"').strip("'")
    BREVO_SENDER_NAME = (os.environ.get("BREVO_SENDER_NAME") or "Inkwell").strip().strip('"').strip("'") or "Inkwell"
    RESEND_API_KEY = (os.environ.get("RESEND_API_KEY") or "").strip().strip('"').strip("'")
    MAIL_FROM = (os.environ.get("MAIL_FROM") or "").strip().strip('"').strip("'")
    SMTP_HOST = (os.environ.get("SMTP_HOST") or "smtp.gmail.com").strip().strip('"').strip("'")
    SMTP_PORT = int((os.environ.get("SMTP_PORT") or "465").strip() or "465")
    SMTP_USER = (os.environ.get("SMTP_USER") or "").strip().strip('"').strip("'")
    SMTP_PASSWORD = (os.environ.get("SMTP_PASSWORD") or "").strip().strip('"').strip("'")

    # Optional Cloudinary storage adapter
    CLOUDINARY_URL = (os.environ.get("CLOUDINARY_URL") or "").strip()
    CLOUDINARY_CLOUD_NAME = (os.environ.get("CLOUDINARY_CLOUD_NAME") or "").strip()
    CLOUDINARY_API_KEY = (os.environ.get("CLOUDINARY_API_KEY") or "").strip()
    CLOUDINARY_API_SECRET = (os.environ.get("CLOUDINARY_API_SECRET") or "").strip()

    # Flask-Compress
    COMPRESS_ALGORITHM = ["br", "gzip", "deflate"]
    COMPRESS_MIN_SIZE = 500

    @staticmethod
    def _build_cache_and_limiter() -> dict:
        redis_url = (os.environ.get("REDIS_URL") or "").strip()
        if redis_url:
            return {
                "CACHE_TYPE": "RedisCache",
                "CACHE_REDIS_URL": redis_url,
                "CACHE_OPTIONS": {"socket_connect_timeout": 3, "socket_timeout": 3},
                "RATELIMIT_STORAGE_URI": redis_url,
                "RATELIMIT_STORAGE_OPTIONS": {"socket_connect_timeout": 3, "socket_timeout": 3},
            }
        return {
            "CACHE_TYPE": "SimpleCache",
            "CACHE_OPTIONS": {},
            "RATELIMIT_STORAGE_URI": "memory://",
            "RATELIMIT_STORAGE_OPTIONS": {},
        }


class DevelopmentConfig(BaseConfig):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = normalize_database_url(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_ENGINE_OPTIONS = build_engine_options(SQLALCHEMY_DATABASE_URI)
    SESSION_COOKIE_SECURE = _parse_bool_env(
        "SESSION_COOKIE_SECURE", "COOKIE_SECURE", default=False
    )
    SEND_FILE_MAX_AGE_DEFAULT = 0
    _cache_cfg = BaseConfig._build_cache_and_limiter()
    CACHE_TYPE = _cache_cfg["CACHE_TYPE"]
    CACHE_REDIS_URL = _cache_cfg.get("CACHE_REDIS_URL")
    CACHE_OPTIONS = _cache_cfg.get("CACHE_OPTIONS", {})
    RATELIMIT_STORAGE_URI = _cache_cfg["RATELIMIT_STORAGE_URI"]
    RATELIMIT_STORAGE_OPTIONS = _cache_cfg.get("RATELIMIT_STORAGE_OPTIONS", {})


class TestingConfig(BaseConfig):
    TESTING = True
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    SESSION_COOKIE_SECURE = _parse_bool_env(
        "SESSION_COOKIE_SECURE", "COOKIE_SECURE", default=False
    )
    WTF_CSRF_ENABLED = True
    CACHE_TYPE = "SimpleCache"
    CACHE_OPTIONS = {}
    RATELIMIT_STORAGE_URI = "memory://"
    RATELIMIT_STORAGE_OPTIONS = {}
    SEND_FILE_MAX_AGE_DEFAULT = 0


class ProductionConfig(BaseConfig):
    DEBUG = False
    TRUST_PROXY = _parse_bool_env("TRUST_PROXY", default=True)
    SQLALCHEMY_DATABASE_URI = normalize_database_url(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_ENGINE_OPTIONS = build_engine_options(SQLALCHEMY_DATABASE_URI)
    SESSION_COOKIE_SECURE = _parse_bool_env(
        "SESSION_COOKIE_SECURE", "COOKIE_SECURE", default=True
    )
    SEND_FILE_MAX_AGE_DEFAULT = 86400 * 7
    _cache_cfg = BaseConfig._build_cache_and_limiter()
    CACHE_TYPE = _cache_cfg["CACHE_TYPE"]
    CACHE_REDIS_URL = _cache_cfg.get("CACHE_REDIS_URL")
    CACHE_OPTIONS = _cache_cfg.get("CACHE_OPTIONS", {})
    RATELIMIT_STORAGE_URI = _cache_cfg["RATELIMIT_STORAGE_URI"]
    RATELIMIT_STORAGE_OPTIONS = _cache_cfg.get("RATELIMIT_STORAGE_OPTIONS", {})


config_by_name = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
