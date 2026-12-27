from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import desc, select

from app.extensions import db
from app.models import AuditLog, MediaAsset, Post, User, utcnow
from app.services.auth_utils import get_current_user, record_audit_log, roles_required
from app.services.cache import cache_service
from app.services.media import delete_stored_image

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

VALID_ROLES = {"user", "admin"}
VALID_MOD_STATUSES = {"draft", "published", "archived"}


@admin_bp.get("")
@admin_bp.get("/")
@roles_required("admin")
def dashboard():
    """Render tabbed Admin Console for posts, users, uploaded media, and audit logs."""
    tab = (request.args.get("tab") or "posts").strip().lower()
    if tab not in {"posts", "users", "media", "audit"}:
        tab = "posts"

    posts = []
    users = []
    media_assets = []
    audit_logs = []

    if tab == "posts":
        posts = list(
            db.session.scalars(
                select(Post).order_by(desc(Post.updated_at), desc(Post.id)).limit(100)
            )
            .unique()
            .all()
        )
    elif tab == "users":
        users = list(
            db.session.scalars(
                select(User).order_by(desc(User.created_at), desc(User.id)).limit(100)
            ).all()
        )
    elif tab == "media":
        media_assets = list(
            db.session.scalars(
                select(MediaAsset).order_by(desc(MediaAsset.created_at), desc(MediaAsset.id)).limit(100)
            ).all()
        )
    else:
        audit_logs = list(
            db.session.scalars(
                select(AuditLog).order_by(desc(AuditLog.created_at), desc(AuditLog.id)).limit(100)
            ).all()
        )

    return render_template(
        "admin/dashboard.html",
        active_tab=tab,
        posts=posts,
        users=users,
        media_assets=media_assets,
        audit_logs=audit_logs,
    )


@admin_bp.post("/posts/<int:post_id>/status")
@roles_required("admin")
def moderate_post(post_id: int):
    """Update any post's moderation status or featured flag and invalidate cache."""
    post = db.session.get(Post, post_id)
    if post is None:
        flash("Post not found.", "error")
        return redirect(url_for("admin.dashboard", tab="posts"))

    action = (request.form.get("action") or "").strip().lower()
    old_slug = post.slug

    if action == "toggle_featured":
        post.is_featured = not post.is_featured
        record_audit_log(
            action="admin.feature_post",
            target_type="post",
            target_id=post.id,
            details=f"Set is_featured={post.is_featured} on '{post.title}'",
        )
        db.session.commit()
        cache_service.invalidate_post(old_slug)
        flash("Updated featured status.", "success")
    elif action == "delete":
        title = post.title
        db.session.delete(post)
        record_audit_log(
            action="admin.delete_post",
            target_type="post",
            target_id=post_id,
            details=f"Deleted post '{title}' ({old_slug})",
        )
        db.session.commit()
        cache_service.invalidate_post(old_slug)
        flash(f"Deleted '{title}'.", "info")
    elif action in VALID_MOD_STATUSES:
        post.status = action
        if action == "published" and post.published_at is None:
            post.published_at = utcnow()
        record_audit_log(
            action="admin.moderate_post",
            target_type="post",
            target_id=post.id,
            details=f"Set status={action} on '{post.title}'",
        )
        db.session.commit()
        cache_service.invalidate_post(old_slug)
        flash(f"Post status updated to {action}.", "success")
    else:
        flash("Invalid moderation action.", "error")

    return redirect(url_for("admin.dashboard", tab="posts"))


@admin_bp.post("/users/<int:user_id>/role")
@roles_required("admin")
def update_user_role(user_id: int):
    """Update a user's RBAC role (user <-> admin) with self-demotion guard."""
    actor = get_current_user()
    assert actor is not None

    target = db.session.get(User, user_id)
    if target is None:
        flash("User not found.", "error")
        return redirect(url_for("admin.dashboard", tab="users"))

    new_role = (request.form.get("role") or target.role).strip().lower()
    active_raw = request.form.get("is_active")

    if new_role not in VALID_ROLES:
        flash("Invalid role specified.", "error")
        return redirect(url_for("admin.dashboard", tab="users"))

    if target.id == actor.id and new_role != "admin":
        flash("Self-demotion guard: you cannot remove your own admin role.", "error")
        return redirect(url_for("admin.dashboard", tab="users"))

    if target.id == actor.id and active_raw == "false":
        flash("Self-demotion guard: you cannot deactivate your own account.", "error")
        return redirect(url_for("admin.dashboard", tab="users"))

    old_role = target.role
    target.role = new_role
    if active_raw in {"true", "false"}:
        target.is_active = active_raw == "true"

    record_audit_log(
        action="admin.update_user",
        target_type="user",
        target_id=target.id,
        details=f"Updated {target.username}: role {old_role} -> {target.role}, active={target.is_active}",
    )
    db.session.commit()
    flash(f"Updated @{target.username}.", "success")
    return redirect(url_for("admin.dashboard", tab="users"))


@admin_bp.post("/media/<int:asset_id>/delete")
@roles_required("admin")
def delete_media_asset(asset_id: int):
    """Allow admins to remove any unsafe uploaded media asset."""
    asset = db.session.get(MediaAsset, asset_id)
    if asset is None:
        flash("Media asset not found.", "error")
        return redirect(url_for("admin.dashboard", tab="media"))

    backend = asset.storage_backend
    key = asset.filename_or_key
    db.session.delete(asset)
    record_audit_log(
        action="admin.delete_media",
        target_type="media",
        target_id=asset_id,
        details=f"Admin deleted media {key} ({backend})",
    )
    db.session.commit()
    delete_stored_image(backend, key)
    flash("Media asset deleted.", "info")
    return redirect(url_for("admin.dashboard", tab="media"))
