import base64
import hashlib
import io
import json
import re
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError

# Cap pixel count to prevent decompression-bomb DoS attacks.
Image.MAX_IMAGE_PIXELS = 24_000_000

MAX_IMAGE_WIDTH = 1600
SAFE_FILENAME_RE = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")

FORMAT_MAP = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}


class MediaValidationError(ValueError):
    """Raised when an uploaded file fails image security or size checks."""


def _process_image_bytes(raw_bytes: bytes, max_bytes: int) -> tuple[bytes, str, str, int, int]:
    """Verify real magic bytes, strip EXIF/GPS metadata, resize <=1600px, and re-encode."""
    if not raw_bytes:
        raise MediaValidationError("Uploaded file is empty.")
    if len(raw_bytes) > max_bytes:
        limit_mb = max_bytes // (1024 * 1024)
        raise MediaValidationError(f"Image exceeds the {limit_mb} MB size limit.")

    # Quick rejection for SVG / XML / HTML payloads before Pillow touches them
    head = raw_bytes[:512].lstrip().lower()
    if head.startswith(b"<svg") or head.startswith(b"<?xml") or b"<script" in head or head.startswith(b"<!doctype"):
        raise MediaValidationError("SVG, XML, and HTML files are not allowed.")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as probe:
            fmt = (probe.format or "").upper()
            if fmt not in FORMAT_MAP:
                raise MediaValidationError("Only JPEG, PNG, and WEBP images are allowed.")
            probe.verify()
    except MediaValidationError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise MediaValidationError("Uploaded file is not a valid or safe image.") from exc

    ext, mime_type = FORMAT_MAP[fmt]

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)

            # Resize down if wider than MAX_IMAGE_WIDTH while preserving aspect ratio
            if img.width > MAX_IMAGE_WIDTH:
                ratio = MAX_IMAGE_WIDTH / float(img.width)
                new_height = max(1, int(img.height * ratio))
                img = img.resize((MAX_IMAGE_WIDTH, new_height), Image.Resampling.LANCZOS)

            if fmt == "JPEG":
                if img.mode not in {"RGB", "L"}:
                    img = img.convert("RGB")
                save_kwargs = {"format": "JPEG", "quality": 85, "optimize": True}
            elif fmt == "PNG":
                if img.mode not in {"RGB", "RGBA", "L", "LA", "P"}:
                    img = img.convert("RGBA")
                save_kwargs = {"format": "PNG", "optimize": True}
            else:
                if img.mode not in {"RGB", "RGBA"}:
                    img = img.convert("RGBA" if "A" in img.mode else "RGB")
                save_kwargs = {"format": "WEBP", "quality": 84, "method": 4}

            # Saving into a fresh buffer strips EXIF/GPS/XMP metadata completely
            out = io.BytesIO()
            img.save(out, **save_kwargs)
            clean_bytes = out.getvalue()
            width, height = img.size
    except (Image.DecompressionBombError, OSError) as exc:
        raise MediaValidationError("Could not process uploaded image safely.") from exc

    return clean_bytes, ext, mime_type, width, height


def _parse_cloudinary_config() -> dict | None:
    c_url = (current_app.config.get("CLOUDINARY_URL") or "").strip()
    if c_url.startswith("cloudinary://"):
        parsed = urllib.parse.urlparse(c_url)
        if parsed.hostname and parsed.username and parsed.password:
            return {
                "cloud_name": parsed.hostname,
                "api_key": parsed.username,
                "api_secret": parsed.password,
            }
    cloud_name = (current_app.config.get("CLOUDINARY_CLOUD_NAME") or "").strip()
    api_key = (current_app.config.get("CLOUDINARY_API_KEY") or "").strip()
    api_secret = (current_app.config.get("CLOUDINARY_API_SECRET") or "").strip()
    if cloud_name and api_key and api_secret:
        return {
            "cloud_name": cloud_name,
            "api_key": api_key,
            "api_secret": api_secret,
        }
    return None


def _upload_to_cloudinary(clean_bytes: bytes, mime_type: str, filename: str, cfg: dict) -> dict | None:
    timestamp = str(int(time.time()))
    public_id = f"inkwell/{Path(filename).stem}"
    to_sign = f"public_id={public_id}&timestamp={timestamp}{cfg['api_secret']}"
    signature = hashlib.sha1(to_sign.encode("utf-8")).hexdigest()

    data_uri = f"data:{mime_type};base64,{base64.b64encode(clean_bytes).decode('ascii')}"
    payload = urllib.parse.urlencode(
        {
            "file": data_uri,
            "api_key": cfg["api_key"],
            "timestamp": timestamp,
            "public_id": public_id,
            "signature": signature,
        }
    ).encode("utf-8")

    endpoint = f"https://api.cloudinary.com/v1_1/{cfg['cloud_name']}/image/upload"
    req = urllib.request.Request(endpoint, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
            secure_url = doc.get("secure_url")
            if secure_url and str(secure_url).startswith("https://"):
                return {
                    "storage_backend": "cloudinary",
                    "filename_or_key": doc.get("public_id") or public_id,
                    "public_url": secure_url,
                }
    except Exception:
        current_app.logger.warning("Cloudinary upload failed; falling back to local storage.")
    return None


def save_uploaded_image(file_storage) -> dict:
    """Validate, re-encode, and store an uploaded image locally or on Cloudinary."""
    if file_storage is None:
        raise MediaValidationError("No image file provided.")

    max_bytes = int(current_app.config.get("MAX_IMAGE_UPLOAD_BYTES", 5 * 1024 * 1024))
    raw_bytes = file_storage.read(max_bytes + 1)
    clean_bytes, ext, mime_type, width, height = _process_image_bytes(raw_bytes, max_bytes)
    filename = f"{uuid.uuid4().hex}.{ext}"

    cloudinary_cfg = _parse_cloudinary_config()
    if cloudinary_cfg:
        cloud_result = _upload_to_cloudinary(clean_bytes, mime_type, filename, cloudinary_cfg)
        if cloud_result is not None:
            return {
                **cloud_result,
                "mime_type": mime_type,
                "width": width,
                "height": height,
                "size_bytes": len(clean_bytes),
            }

    upload_dir = Path(current_app.config["UPLOAD_DIR"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    target = upload_dir / filename
    target.write_bytes(clean_bytes)

    return {
        "storage_backend": "local",
        "filename_or_key": filename,
        "public_url": f"/media/{filename}",
        "mime_type": mime_type,
        "width": width,
        "height": height,
        "size_bytes": len(clean_bytes),
    }


def delete_stored_image(storage_backend: str, filename_or_key: str) -> None:
    """Remove a local image file from disk when a MediaAsset is deleted."""
    if storage_backend != "local":
        return
    if not SAFE_FILENAME_RE.match(filename_or_key or ""):
        return
    upload_dir = Path(current_app.config["UPLOAD_DIR"])
    target = upload_dir / filename_or_key
    try:
        if target.exists() and target.is_file():
            target.unlink()
    except OSError:
        current_app.logger.warning("Failed to delete local media file %s", filename_or_key)
