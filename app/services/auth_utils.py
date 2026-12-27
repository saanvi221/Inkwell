from functools import wraps

from flask import abort, g, jsonify, redirect, request, url_for

from app.extensions import db
from app.models import AuditLog, MediaAsset, Post, User


def get_current_user() -> User | None:
    return getattr(g, "current_user", None)


def is_post_owner_or_admin(user: User | None, post: Post) -> bool:
    """Enforce strict ownership or admin privilege to prevent IDOR."""
    if user is None or not user.is_active:
        return False
    return post.author_id == user.id or user.role == "admin"


def is_media_owner_or_admin(user: User | None, asset: MediaAsset) -> bool:
    """Enforce strict media ownership or admin privilege."""
    if user is None or not user.is_active:
        return False
    return asset.owner_id == user.id or user.role == "admin"


def get_client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    return forwarded.split(",")[0].strip() if forwarded else (request.remote_addr or "unknown")


def record_audit_log(
    action: str,
    target_type: str,
    target_id: int | None = None,
    details: str | None = None,
    actor_id: int | None = None,
) -> None:
    """Append an AuditLog entry inside the current database transaction."""
    if actor_id is None:
        user = get_current_user()
        actor_id = user.id if user is not None else None
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details,
        ip_address=get_client_ip(),
    )
    db.session.add(entry)


def login_required(view):
    """Require an authenticated active user session."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if get_current_user() is None:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required", "status": 401}), 401
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def roles_required(*roles: str):
    """Require an authenticated user whose role is in roles (returns 403 otherwise)."""

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if user is None or user.role not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator
