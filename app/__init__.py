import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config import config_by_name
from app.extensions import cache, compress, csrf, db, limiter, migrate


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

    if env_name == "production":
        raw_secret = (os.environ.get("SECRET_KEY") or "").strip()
        if not raw_secret or len(raw_secret) < 32 or "change-me" in raw_secret.lower():
            raise RuntimeError(
                "SECRET_KEY must be set to a strong value (32+ characters) when FLASK_ENV=production."
            )
    elif env_name != "testing":
        _ensure_secret_key()

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_by_name[env_name])

    if config_name == "testing":
        app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    if test_config:
        app.config.update(test_config)

    if not app.testing and app.config.get("TRUST_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)

    if env_name == "production":
        has_cloudinary = bool(app.config.get("CLOUDINARY_URL")) or all(
            [
                app.config.get("CLOUDINARY_CLOUD_NAME"),
                app.config.get("CLOUDINARY_API_KEY"),
                app.config.get("CLOUDINARY_API_SECRET"),
            ]
        )
        if not has_cloudinary:
            app.logger.warning(
                "Cloudinary is not configured in production; local disk uploads under "
                "instance/uploads/ will not persist across container restarts."
            )

    db.init_app(app)
    migrate.init_app(app, db)
    cache.init_app(app)
    limiter.init_app(app)
    csrf.init_app(app)
    compress.init_app(app)

    from app import models  # noqa: F401
    from app.routes.admin import admin_bp
    from app.routes.api import api_bp
    from app.routes.auth import auth_bp
    from app.routes.health import health_bp
    from app.routes.media import media_bp
    from app.routes.posts import posts_bp
    from app.services.telemetry import init_telemetry

    init_telemetry(app)

    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(posts_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(media_bp)
    app.register_blueprint(admin_bp)

    @app.before_request
    def _setup_request_context() -> None:
        g.csp_nonce = ""
        g.current_user = None
        if request.path == "/ping":
            return
        g.csp_nonce = secrets.token_urlsafe(16)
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

        def asset_url(filename: str) -> str:
            static_path = Path(app.static_folder or "") / filename
            version = ""
            try:
                if static_path.exists():
                    version = str(int(static_path.stat().st_mtime))
            except OSError:
                version = ""
            if version:
                return url_for("static", filename=filename, v=version)
            return url_for("static", filename=filename)

        return {
            "csp_nonce": getattr(g, "csp_nonce", ""),
            "current_user": getattr(g, "current_user", None),
            "has_endpoint": has_endpoint,
            "asset_url": asset_url,
            "allow_only_gmail": bool(app.config.get("ALLOW_ONLY_GMAIL", False)),
        }

    @app.after_request
    def _apply_security_headers(response):
        nonce = getattr(g, "csp_nonce", "")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        csp = (
            "default-src 'self'; "
            f"script-src 'self' 'nonce-{nonce}'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' https: data: blob:; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "frame-ancestors 'none'"
        )
        response.headers.setdefault("Content-Security-Policy", csp)
        if app.config.get("SESSION_COOKIE_SECURE"):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    def _register_error_handler(code: int, template_name: str, default_title: str) -> None:
        @app.errorhandler(code)
        def _handle_error(error):
            if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
                return jsonify({"error": default_title, "status": code}), code
            return render_template(template_name, error=error), code

    from sqlalchemy.exc import OperationalError

    @app.errorhandler(OperationalError)
    def _handle_db_operational_error(error):
        db.session.rollback()
        if app.debug:
            raise error
        if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
            return jsonify({"error": "Service temporarily unavailable", "status": 503}), 503
        return render_template("errors/500.html", error=error), 503

    _register_error_handler(403, "errors/403.html", "Forbidden")
    _register_error_handler(404, "errors/404.html", "Not Found")
    _register_error_handler(429, "errors/429.html", "Too Many Requests")
    _register_error_handler(500, "errors/500.html", "Internal Server Error")

    return app
