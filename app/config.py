import os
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
    return url


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-insecure-fallback-change-me"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    WTF_CSRF_TIME_LIMIT = 3600

    CACHE_DEFAULT_TIMEOUT = 300
    RATELIMIT_HEADERS_ENABLED = True
    RATELIMIT_SWALLOW_ERRORS = True

    @staticmethod
    def _build_cache_and_limiter() -> dict:
        redis_url = (os.environ.get("REDIS_URL") or "").strip()
        if redis_url:
            return {
                "CACHE_TYPE": "RedisCache",
                "CACHE_REDIS_URL": redis_url,
                "RATELIMIT_STORAGE_URI": redis_url,
            }
        return {
            "CACHE_TYPE": "SimpleCache",
            "RATELIMIT_STORAGE_URI": "memory://",
        }


class DevelopmentConfig(BaseConfig):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = normalize_database_url(os.environ.get("DATABASE_URL"))
    SESSION_COOKIE_SECURE = _parse_bool_env(
        "SESSION_COOKIE_SECURE", "COOKIE_SECURE", default=False
    )
    _cache_cfg = BaseConfig._build_cache_and_limiter()
    CACHE_TYPE = _cache_cfg["CACHE_TYPE"]
    CACHE_REDIS_URL = _cache_cfg.get("CACHE_REDIS_URL")
    RATELIMIT_STORAGE_URI = _cache_cfg["RATELIMIT_STORAGE_URI"]


class TestingConfig(BaseConfig):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SESSION_COOKIE_SECURE = _parse_bool_env(
        "SESSION_COOKIE_SECURE", "COOKIE_SECURE", default=False
    )
    WTF_CSRF_ENABLED = True
    CACHE_TYPE = "SimpleCache"
    RATELIMIT_STORAGE_URI = "memory://"


class ProductionConfig(BaseConfig):
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = normalize_database_url(os.environ.get("DATABASE_URL"))
    SESSION_COOKIE_SECURE = _parse_bool_env(
        "SESSION_COOKIE_SECURE", "COOKIE_SECURE", default=True
    )
    _cache_cfg = BaseConfig._build_cache_and_limiter()
    CACHE_TYPE = _cache_cfg["CACHE_TYPE"]
    CACHE_REDIS_URL = _cache_cfg.get("CACHE_REDIS_URL")
    RATELIMIT_STORAGE_URI = _cache_cfg["RATELIMIT_STORAGE_URI"]


config_by_name = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
