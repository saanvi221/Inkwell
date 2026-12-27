import re
import secrets
from urllib.parse import urlparse

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import or_, select

from app.extensions import db, limiter
from app.models import User, utcnow
from app.services.auth_utils import get_client_ip, get_current_user, login_required, record_audit_log
from app.services.otp import (
    canonicalize_email,
    clear_password_failures,
    is_password_locked,
    issue_otp,
    record_password_failure,
    validate_phone_e164,
    verify_otp,
)

auth_bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_-]{3,32}$")


def _is_safe_next_url(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/") and not target.startswith("//")


def _generate_unique_username(seed: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9_-]+", "_", seed).strip("_")[:24] or "inkwell_user"
    candidate = base
    while db.session.scalar(select(User.id).where(User.username == candidate)) is not None:
        candidate = f"{base[:20]}_{secrets.token_hex(2)}"
    return candidate


def _start_user_session(user: User) -> None:
    session.clear()
    session.permanent = True
    session["user_id"] = user.id
    g.current_user = user


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def register():
    if get_current_user() is not None:
        return redirect(url_for("posts.index"))

    errors: dict[str, str] = {}
    form_data = {"username": "", "display_name": "", "email": ""}

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        display_name = (request.form.get("display_name") or "").strip()
        raw_email = (request.form.get("email") or "").strip()
        password = request.form.get("password") or ""
        form_data = {
            "username": username,
            "display_name": display_name,
            "email": raw_email,
        }

        if not USERNAME_RE.match(username):
            errors["username"] = "Username must be 3–32 characters (letters, numbers, _ or -)."
        if len(display_name) < 2 or len(display_name) > 100:
            errors["display_name"] = "Display name must be between 2 and 100 characters."

        normalized_email = ""
        canonical_email = ""
        try:
            normalized_email, canonical_email = canonicalize_email(raw_email)
        except ValueError as exc:
            errors["email"] = str(exc)

        if len(password) < 10:
            errors["password"] = "Password must be at least 10 characters."

        raw_phone = (request.form.get("phone") or "").strip()
        phone_e164 = None
        if raw_phone:
            try:
                phone_e164 = validate_phone_e164(raw_phone)
            except ValueError as exc:
                errors["phone"] = str(exc)

        if not errors:
            dup_filters = [
                User.username == username,
                User.email == normalized_email,
                User.email_canonical == canonical_email,
            ]
            if phone_e164:
                dup_filters.append(User.phone_e164 == phone_e164)
            existing = db.session.scalar(select(User).where(or_(*dup_filters)))
            if existing is not None:
                if existing.username == username:
                    errors["username"] = "That username is already taken."
                if existing.email == normalized_email or existing.email_canonical == canonical_email:
                    errors["email"] = "An account with that email already exists."
                if phone_e164 and existing.phone_e164 == phone_e164:
                    errors["phone"] = "An account with that phone number already exists."

        if not errors:
            # Always force default role 'user'; never trust client role input.
            user = User(
                username=username,
                display_name=display_name,
                email=normalized_email,
                email_canonical=canonical_email,
                phone_e164=phone_e164,
                role="user",
                is_active=True,
            )
            user.set_password(password)
            db.session.add(user)
            db.session.flush()
            record_audit_log(
                action="user.register",
                target_type="user",
                target_id=user.id,
                details=f"Registered user account {user.username}",
                actor_id=user.id,
            )
            db.session.commit()

            _start_user_session(user)
            flash(f"Welcome to Inkwell, {user.display_name}.", "success")
            return redirect(url_for("posts.index"))

    return render_template("auth/register.html", errors=errors, form_data=form_data)


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    if get_current_user() is not None:
        return redirect(url_for("posts.index"))

    error: str | None = None
    identifier = ""
    next_url = request.args.get("next") or request.form.get("next") or ""
    active_tab = (request.args.get("tab") or "password").strip().lower()
    if active_tab not in {"password", "email", "phone"}:
        active_tab = "password"

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""
        ip = get_client_ip()

        if not identifier or not password:
            error = "Enter your email/username and password."
        elif is_password_locked(identifier, ip):
            error = "Too many failed attempts. Please wait 15 minutes or use OTP sign-in."
            return (
                render_template(
                    "auth/login.html",
                    error=error,
                    identifier=identifier,
                    active_tab="password",
                    next_url=next_url if _is_safe_next_url(next_url) else "",
                ),
                429,
            )
        else:
            lookup_email = identifier.lower()
            canon_email = None
            if "@" in lookup_email:
                try:
                    lookup_email, canon_email = canonicalize_email(lookup_email)
                except ValueError:
                    canon_email = None

            filters = [User.email == lookup_email, User.username == identifier]
            if canon_email:
                filters.append(User.email_canonical == canon_email)

            user = db.session.scalar(select(User).where(or_(*filters)))
            if user is None or not user.check_password(password):
                record_password_failure(identifier, ip)
                error = "Invalid credentials. Please check your details and try again."
            elif not user.is_active:
                error = "This account has been deactivated."
            else:
                clear_password_failures(identifier, ip)
                _start_user_session(user)
                record_audit_log(
                    action="user.login",
                    target_type="user",
                    target_id=user.id,
                    details=f"Signed in as {user.username} (password)",
                    actor_id=user.id,
                )
                db.session.commit()
                flash(f"Signed in as {user.display_name}.", "success")
                if _is_safe_next_url(next_url):
                    return redirect(next_url)
                return redirect(url_for("posts.index"))

    return render_template(
        "auth/login.html",
        error=error,
        identifier=identifier,
        active_tab=active_tab,
        next_url=next_url if _is_safe_next_url(next_url) else "",
    )


@auth_bp.post("/auth/otp/request")
@limiter.limit("3 per minute")
def otp_request():
    """Request a 6-digit OTP via email or phone (anti-enumeration response)."""
    data = request.get_json(silent=True) or request.form
    channel = (data.get("channel") or "").strip().lower()
    raw_identifier = (data.get("identifier") or "").strip()

    if channel not in {"email", "phone"}:
        return jsonify({"error": "Channel must be 'email' or 'phone'."}), 400

    try:
        if channel == "email":
            normalized, canonical = canonicalize_email(raw_identifier)
            target = normalized
            otp_id = canonical
        else:
            target = validate_phone_e164(raw_identifier)
            otp_id = target
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    result = issue_otp(channel, otp_id)
    if result["cooldown"]:
        return jsonify({"error": result["error"]}), 429
    if not result["ok"]:
        return jsonify({"error": result["error"]}), 503

    # Anti-enumeration: identical message whether the account already exists or not
    payload = {
        "ok": True,
        "channel": channel,
        "identifier": target,
        "message": "If this contact is eligible, a 6-digit verification code has been sent.",
        "cooldown_seconds": 60,
    }
    if result.get("dev_code"):
        payload["dev_code"] = result["dev_code"]
        payload["message"] = (
            f"Local dev mode (no email/SMS API key configured). Your code is: {result['dev_code']}"
        )
    return jsonify(payload), 200


@auth_bp.post("/auth/otp/verify")
@limiter.limit("10 per minute")
def otp_verify():
    """Verify a 6-digit OTP, rotate session, and sign in or create a 'user' account."""
    data = request.get_json(silent=True) or request.form
    channel = (data.get("channel") or "").strip().lower()
    raw_identifier = (data.get("identifier") or "").strip()
    code = (data.get("code") or "").strip()
    next_url = (data.get("next") or "").strip()

    if channel not in {"email", "phone"}:
        return jsonify({"error": "Channel must be 'email' or 'phone'."}), 400

    try:
        if channel == "email":
            normalized, canonical = canonicalize_email(raw_identifier)
            otp_id = canonical
        else:
            normalized = validate_phone_e164(raw_identifier)
            canonical = None
            otp_id = normalized
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    ok, err_msg = verify_otp(channel, otp_id, code)
    if not ok:
        return jsonify({"error": err_msg}), 400

    now = utcnow()
    if channel == "email":
        user = db.session.scalar(
            select(User).where(
                or_(User.email_canonical == canonical, User.email == normalized)
            )
        )
        if user is None:
            local_part = normalized.split("@", 1)[0]
            user = User(
                username=_generate_unique_username(local_part),
                display_name=local_part.replace(".", " ").replace("_", " ").title()[:100] or "Inkwell Reader",
                email=normalized,
                email_canonical=canonical,
                email_verified_at=now,
                role="user",
                is_active=True,
            )
            user.set_password(secrets.token_urlsafe(24))
            db.session.add(user)
            db.session.flush()
            action = "user.otp_register_email"
        else:
            if not user.is_active:
                return jsonify({"error": "This account has been deactivated."}), 403
            user.email_canonical = canonical
            user.email_verified_at = now
            action = "user.otp_login_email"
    else:
        user = db.session.scalar(select(User).where(User.phone_e164 == normalized))
        if user is None:
            suffix = normalized[-4:]
            placeholder_email = f"phone_{secrets.token_hex(6)}@users.inkwell.local"
            user = User(
                username=_generate_unique_username(f"member_{suffix}"),
                display_name=f"Member {suffix}",
                email=placeholder_email,
                email_canonical=placeholder_email,
                phone_e164=normalized,
                phone_verified_at=now,
                role="user",
                is_active=True,
            )
            user.set_password(secrets.token_urlsafe(24))
            db.session.add(user)
            db.session.flush()
            action = "user.otp_register_phone"
        else:
            if not user.is_active:
                return jsonify({"error": "This account has been deactivated."}), 403
            user.phone_verified_at = now
            action = "user.otp_login_phone"

    record_audit_log(
        action=action,
        target_type="user",
        target_id=user.id,
        details=f"Verified {channel} OTP for @{user.username}",
        actor_id=user.id,
    )
    db.session.commit()

    _start_user_session(user)
    redirect_to = next_url if _is_safe_next_url(next_url) else url_for("posts.index")
    return jsonify({"ok": True, "redirect": redirect_to}), 200


@auth_bp.post("/logout")
def logout():
    user = get_current_user()
    if user is not None:
        record_audit_log(
            action="user.logout",
            target_type="user",
            target_id=user.id,
            details=f"Signed out {user.username}",
            actor_id=user.id,
        )
        db.session.commit()
    session.clear()
    flash("You have been signed out.", "info")
    return redirect(url_for("posts.index"))


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = get_current_user()
    assert user is not None
    errors: dict[str, str] = {}

    if request.method == "POST":
        display_name = (request.form.get("display_name") or "").strip()
        bio = (request.form.get("bio") or "").strip()
        if len(display_name) < 2 or len(display_name) > 100:
            errors["display_name"] = "Display name must be between 2 and 100 characters."
        elif len(bio) > 500:
            errors["bio"] = "Bio must be 500 characters or fewer."
        else:
            user.display_name = display_name
            user.bio = bio or None
            record_audit_log(
                action="user.update_profile",
                target_type="user",
                target_id=user.id,
                details=f"Updated profile for {user.username}",
                actor_id=user.id,
            )
            db.session.commit()
            flash("Profile updated.", "success")
            return redirect(url_for("auth.profile"))

    return render_template("auth/profile.html", user=user, errors=errors)
