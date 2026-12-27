import json
import time
from typing import Any

from cachelib import SimpleCache
from flask import current_app


class CacheService:
    """Redis-backed cache with versioned feed keys, 3s timeouts, and SimpleCache fallback."""

    FEED_VERSION_KEY = "inkwell:feed:version"
    POST_TTL = 300
    FEED_TTL = 120
    FAILURE_COOLDOWN_SECONDS = 15.0

    def __init__(self) -> None:
        self._memory = SimpleCache(threshold=512, default_timeout=self.POST_TTL)
        self._redis_client = None
        self._redis_url: str | None = None
        self._last_backend: str = "simple"
        self._retry_after: float = 0.0

    def _get_redis(self):
        redis_url = (current_app.config.get("CACHE_REDIS_URL") or "").strip()
        if not redis_url or current_app.config.get("CACHE_TYPE") != "RedisCache":
            self._last_backend = "simple"
            return None
        if time.monotonic() < self._retry_after:
            self._last_backend = "simple"
            return None
        if self._redis_client is not None and self._redis_url == redis_url:
            return self._redis_client
        try:
            import redis

            client = redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=3,
                socket_timeout=3,
            )
            self._redis_client = client
            self._redis_url = redis_url
            self._last_backend = "redis"
            return client
        except Exception:
            self._mark_redis_failure()
            return None

    def _mark_redis_failure(self) -> None:
        self._last_backend = "simple"
        self._retry_after = time.monotonic() + self.FAILURE_COOLDOWN_SECONDS

    def backend_label(self) -> str:
        """Return active backend name without issuing an extra network ping."""
        redis_url = (current_app.config.get("CACHE_REDIS_URL") or "").strip()
        if not redis_url or current_app.config.get("CACHE_TYPE") != "RedisCache":
            return "simple"
        if time.monotonic() < self._retry_after:
            return "simple"
        return self._last_backend if self._redis_client is not None else "redis"

    def active_backend(self) -> str:
        """Actively ping Redis if configured and return 'redis' or 'simple'."""
        client = self._get_redis()
        if client is None:
            return "simple"
        try:
            client.ping()
            self._last_backend = "redis"
            return "redis"
        except Exception:
            self._mark_redis_failure()
            return "simple"

    def get_json(self, key: str) -> Any | None:
        client = self._get_redis()
        if client is not None:
            try:
                raw = client.get(key)
                self._last_backend = "redis"
                if raw is not None:
                    return json.loads(raw)
                return None
            except Exception:
                self._mark_redis_failure()
        return self._memory.get(key)

    def set_json(self, key: str, value: Any, ttl: int) -> None:
        client = self._get_redis()
        if client is not None:
            try:
                client.setex(key, ttl, json.dumps(value))
                self._last_backend = "redis"
                return
            except Exception:
                self._mark_redis_failure()
        self._memory.set(key, value, timeout=ttl)

    def delete(self, key: str) -> None:
        client = self._get_redis()
        if client is not None:
            try:
                client.delete(key)
                self._last_backend = "redis"
            except Exception:
                self._mark_redis_failure()
        self._memory.delete(key)

    def get_feed_version(self) -> int:
        client = self._get_redis()
        if client is not None:
            try:
                raw = client.get(self.FEED_VERSION_KEY)
                self._last_backend = "redis"
                if raw is None:
                    client.set(self.FEED_VERSION_KEY, "1")
                    return 1
                return int(raw)
            except Exception:
                self._mark_redis_failure()
        ver = self._memory.get(self.FEED_VERSION_KEY)
        if ver is None:
            self._memory.set(self.FEED_VERSION_KEY, 1, timeout=0)
            return 1
        return int(ver)

    def bump_feed_version(self) -> int:
        client = self._get_redis()
        if client is not None:
            try:
                new_ver = int(client.incr(self.FEED_VERSION_KEY))
                self._last_backend = "redis"
                return new_ver
            except Exception:
                self._mark_redis_failure()
        ver = self.get_feed_version() + 1
        self._memory.set(self.FEED_VERSION_KEY, ver, timeout=0)
        return ver

    def post_key(self, slug: str) -> str:
        return f"post:{slug}"

    def feed_key(self, limit: int, tag: str | None, sort: str) -> str:
        ver = self.get_feed_version()
        tag_part = (tag or "").strip().lower() or "all"
        return f"feed:v{ver}:{limit}:{tag_part}:{sort}"

    def invalidate_post(self, *slugs: str | None) -> None:
        for slug in slugs:
            if slug:
                self.delete(self.post_key(slug))
        self.bump_feed_version()


cache_service = CacheService()
