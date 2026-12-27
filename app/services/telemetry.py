import time

from flask import Flask, g

from app.services.cache import cache_service


def _should_expose_telemetry(app: Flask) -> bool:
    if app.debug:
        return True
    user = getattr(g, "current_user", None)
    return user is not None and user.role == "admin"


def init_telemetry(app: Flask) -> None:
    """Attach internal telemetry headers only in DEBUG mode or for admin users."""

    @app.before_request
    def _telemetry_start() -> None:
        g._telemetry_start = time.perf_counter()
        g.cache_status = "BYPASS"
        g.query_mode = "NONE"

    @app.after_request
    def _telemetry_headers(response):
        if _should_expose_telemetry(app):
            start = getattr(g, "_telemetry_start", None)
            elapsed_ms = (time.perf_counter() - start) * 1000 if start is not None else 0.0
            response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.2f}"
            response.headers["X-Cache"] = getattr(g, "cache_status", "BYPASS")
            response.headers["X-Query-Mode"] = getattr(g, "query_mode", "NONE")
        return response

    @app.context_processor
    def _inject_telemetry_flags() -> dict:
        expose = _should_expose_telemetry(app)
        return {
            "show_telemetry_pill": expose,
            "cache_backend_name": cache_service.backend_label() if expose else "",
        }
