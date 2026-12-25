from flask import Blueprint, jsonify

from app.services.auth_utils import roles_required

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.get("")
@admin_bp.get("/")
@roles_required("admin")
def dashboard():
    """Admin console entry point (expanded in Phase 3)."""
    return jsonify({"status": "ok", "area": "admin"}), 200
