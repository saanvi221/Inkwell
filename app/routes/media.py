from pathlib import Path

from flask import Blueprint, abort, current_app, g, jsonify, request, send_from_directory
from flask_limiter.util import get_remote_address

from app.extensions import db, limiter
from app.models import MediaAsset
from app.services.auth_utils import (
    get_current_user,
    is_media_owner_or_admin,
    login_required,
    record_audit_log,
)
from app.services.media import (
    SAFE_FILENAME_RE,
    MediaValidationError,
    delete_stored_image,
    save_uploaded_image,
)

media_bp = Blueprint("media", __name__)


def _upload_rate_key() -> str:
    user = getattr(g, "current_user", None)
    if user is not None:
        return f"media-upload-user:{user.id}"
    return f"media-upload-ip:{get_remote_address()}"


@media_bp.post("/api/media/upload")
@login_required
@limiter.limit("15 per hour", key_func=_upload_rate_key)
def upload_media():
    """Validate, strip EXIF, resize, and store a JPEG/PNG/WEBP image."""
    user = get_current_user()
    assert user is not None

    image_file = request.files.get("image")
    if image_file is None:
        return jsonify({"error": "No image file provided (expected field 'image')."}), 400

    try:
        saved = save_uploaded_image(image_file)
    except MediaValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    asset = MediaAsset(
        owner_id=user.id,
        storage_backend=saved["storage_backend"],
        filename_or_key=saved["filename_or_key"],
        public_url=saved["public_url"],
        mime_type=saved["mime_type"],
        width=saved["width"],
        height=saved["height"],
        size_bytes=saved["size_bytes"],
    )
    db.session.add(asset)
    db.session.flush()
    record_audit_log(
        action="media.upload",
        target_type="media",
        target_id=asset.id,
        details=f"Uploaded {asset.mime_type} ({asset.width}x{asset.height}, {asset.size_bytes}B)",
    )
    db.session.commit()

    return (
        jsonify(
            {
                "id": asset.id,
                "url": asset.public_url,
                "mime_type": asset.mime_type,
                "width": asset.width,
                "height": asset.height,
                "size_bytes": asset.size_bytes,
                "storage_backend": asset.storage_backend,
            }
        ),
        201,
    )


@media_bp.get("/media/<string:filename>")
def serve_media(filename: str):
    """Serve locally stored uploaded images safely with strict filename validation."""
    if not SAFE_FILENAME_RE.match(filename or ""):
        abort(404)

    upload_dir = Path(current_app.config["UPLOAD_DIR"]).resolve()
    target = (upload_dir / filename).resolve()
    if upload_dir not in target.parents or not target.is_file():
        abort(404)

    response = send_from_directory(upload_dir, filename)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "public, max-age=604800, immutable"
    return response


@media_bp.delete("/api/media/<int:asset_id>")
@login_required
def delete_media(asset_id: int):
    """Delete an uploaded media asset (owner or admin only)."""
    user = get_current_user()
    assert user is not None

    asset = db.session.get(MediaAsset, asset_id)
    if asset is None:
        return jsonify({"error": "Media asset not found"}), 404

    if not is_media_owner_or_admin(user, asset):
        record_audit_log(
            action="security.idor_attempt",
            target_type="media",
            target_id=asset_id,
            details=f"Blocked unauthorized media delete by @{user.username}",
        )
        db.session.commit()
        return jsonify({"error": "Forbidden"}), 403

    backend = asset.storage_backend
    key = asset.filename_or_key
    db.session.delete(asset)
    record_audit_log(
        action="media.delete",
        target_type="media",
        target_id=asset_id,
        details=f"Deleted media {key} ({backend})",
    )
    db.session.commit()
    delete_stored_image(backend, key)

    return jsonify({"deleted": True, "id": asset_id}), 200
