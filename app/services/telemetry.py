import time

from flask import Flask, g

from app.services.cache import cache_service


def init_telemetry(app: Flask) -> None:
    """Attach request timing, cache status, and query-mode response headers."""

    @app.before_request
    def _telemetry_start() -> None:
        g._telemetry_start = time.perf_counter()
        g.cache_status = "BYPASS"
        g.query_mode = "NONE"

    @app.after_request
    def _telemetry_headers(response):
        start = getattr(g, "_telemetry_start", None)
        elapsed_ms = (time.perf_counter() - start) * 1000 if start is not None else 0.0
        response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.2f}"
        response.headers["X-Cache"] = getattr(g, "cache_status", "BYPASS")
        response.headers["X-Query-Mode"] = getattr(g, "query_mode", "NONE")
        return response

    @app.context_processor
    def _inject_cache_backend() -> dict:
        return {"cache_backend_name": cache_service.backend_label()}
