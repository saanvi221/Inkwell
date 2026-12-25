from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from app.extensions import db

health_bp = Blueprint("health", __name__)


def _detect_cache_backend() -> tuple[str, str]:
    cache_type = current_app.config.get("CACHE_TYPE", "SimpleCache")
    if cache_type == "RedisCache":
        redis_url = current_app.config.get("CACHE_REDIS_URL")
        if redis_url:
            try:
                import redis

                client = redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
                client.ping()
                return "redis", "up"
            except Exception:
                return "redis", "degraded"
        return "redis", "unconfigured"
    return "simple", "up"


@health_bp.get("/health")
def health_check():
    """Verify database connectivity and report cache backend status."""
    cache_backend, cache_status = _detect_cache_backend()
    try:
        db.session.execute(text("SELECT 1"))
        return (
            jsonify(
                {
                    "status": "ok",
                    "db": "up",
                    "cache": cache_status,
                    "cache_backend": cache_backend,
                }
            ),
            200,
        )
    except Exception:
        return (
            jsonify(
                {
                    "status": "error",
                    "db": "down",
                    "cache": cache_status,
                    "cache_backend": cache_backend,
                }
            ),
            503,
        )
