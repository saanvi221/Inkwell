import os
import secrets

from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template, request, session

from app.config import config_by_name
from app.extensions import cache, csrf, db, limiter, migrate


def _ensure_secret_key() -> None:
    """Populate SECRET_KEY into process env if missing or blank, without printing it."""
    if (os.environ.get("SECRET_KEY") or "").strip():
        return
    os.environ["SECRET_KEY"] = secrets.token_hex(32)


def create_app(config_name: str | None = None, test_config: dict | None = None) -> Flask:
    """Application factory for Inkwell."""
    load_dotenv()

    env_name = (config_name or os.environ.get("FLASK_ENV") or "development").strip().lower()
    if env_name not in config_by_name:
        env_name = "development"

    if env_name != "testing":
        _ensure_secret_key()

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_by_name[env_name])

    if config_name == "testing":
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    migrate.init_app(app, db)
    cache.init_app(app)
    limiter.init_app(app)
    csrf.init_app(app)

    from app import models  # noqa: F401
    from app.routes.admin import admin_bp
    from app.routes.api import api_bp
    from app.routes.auth import auth_bp
    from app.routes.benchmarks import benchmarks_bp
    from app.routes.health import health_bp
    from app.routes.posts import posts_bp
    from app.services.telemetry import init_telemetry

    init_telemetry(app)

    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(posts_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(benchmarks_bp)

    @app.before_request
    def _setup_request_context() -> None:
        g.csp_nonce = secrets.token_urlsafe(16)
        g.current_user = None
        user_id = session.get("user_id")
        if user_id is not None:
            user = db.session.get(models.User, user_id)
            if user is not None and user.is_active:
                g.current_user = user
            else:
                session.pop("user_id", None)

    @app.context_processor
    def _inject_template_globals() -> dict:
        def has_endpoint(endpoint_name: str) -> bool:
            return endpoint_name in app.view_functions

        return {
            "csp_nonce": getattr(g, "csp_nonce", ""),
            "current_user": getattr(g, "current_user", None),
            "has_endpoint": has_endpoint,
        }

    @app.after_request
    def _apply_security_headers(response):
        nonce = getattr(g, "csp_nonce", "")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        csp = (
            "default-src 'self'; "
            f"script-src 'self' 'nonce-{nonce}'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' https: data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'"
        )
        response.headers.setdefault("Content-Security-Policy", csp)
        return response

    def _register_error_handler(code: int, template_name: str, default_title: str) -> None:
        @app.errorhandler(code)
        def _handle_error(error):
            if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
                return jsonify({"error": default_title, "status": code}), code
            return render_template(template_name, error=error), code

    _register_error_handler(403, "errors/403.html", "Forbidden")
    _register_error_handler(404, "errors/404.html", "Not Found")
    _register_error_handler(429, "errors/429.html", "Too Many Requests")
    _register_error_handler(500, "errors/500.html", "Internal Server Error")

    return app
