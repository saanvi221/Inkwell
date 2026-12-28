from flask import Blueprint, Response, jsonify
from sqlalchemy import text

from app.extensions import csrf, db, limiter

health_bp = Blueprint("health", __name__)


@health_bp.get("/ping")
@limiter.exempt
@csrf.exempt
def ping():
    """Database-free, Redis-free keep-alive endpoint for external uptime monitors."""
    return Response("ok", status=200, content_type="text/plain; charset=utf-8")


@health_bp.get("/health")
def health_check():
    """Minimal database readiness check without exposing internal diagnostics."""
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok"}), 200
    except Exception:
        return jsonify({"status": "unavailable"}), 503
