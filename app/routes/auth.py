import re
import secrets
from datetime import timedelta, timezone
from urllib.parse import urlparse

from flask import Blueprint, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db, limiter
from app.models import PendingRegistration, User, utcnow
from app.services.auth_utils import get_client_ip, get_current_user, login_required, record_audit_log
from app.services.otp import (
    OTP_CODE_RE,
    canonicalize_email,
    clear_password_failures,
    generate_otp_code,
    hash_otp,
    is_password_locked,
    issue_email_otp,
    otp_cooldown_seconds,
    otp_max_attempts,
    otp_ttl_seconds,
    record_password_failure,
    send_email_otp,
    verify_email_otp,
    verify_otp_hash,
)

auth_bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_-]{3,32}$")
PENDING_SESSION_KEY = "pending_reg_token"
PENDING_TTL_MINUTES = 30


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


def _mask_email(email: str) -> str:
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        return f"{local[:1]}***@{domain}"
    return f"{local[:2]}***@{domain}"


def _ensure_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _get_active_pending() -> PendingRegistration | None:
    token = session.get(PENDING_SESSION_KEY)
    if not token:
        return None
    pending = db.session.scalar(
        select(PendingRegistration).where(PendingRegistration.token == token)
    )
    if pending is None:
        session.pop(PENDING_SESSION_KEY, None)
        return None
    if _ensure_utc(pending.expires_at) <= utcnow():
        db.session.delete(pending)
        db.session.commit()
        session.pop(PENDING_SESSION_KEY, None)
        return None
    return pending


def _remaining_cooldown(last_sent_at) -> int:
    if last_sent_at is None:
        return 0
    elapsed = (utcnow() - _ensure_utc(last_sent_at)).total_seconds()
    return max(0, int(round(otp_cooldown_seconds() - elapsed)))


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def register():
    if get_current_user() is not None:
        return redirect(url_for("posts.index"))

    errors: dict[str, str] = {}
    form_data = {"display_name": "", "email": ""}

    if request.method == "POST":
        display_name = (request.form.get("display_name") or "").strip()
        raw_email = (request.form.get("email") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        raw_username = (request.form.get("username") or "").strip()

        form_data = {"display_name": display_name, "email": raw_email}

        if len(display_name) < 2 or len(display_name) > 100:
            errors["display_name"] = "Full name must be between 2 and 100 characters."

        normalized_email = ""
        canonical_email = ""
        try:
            normalized_email, canonical_email = canonicalize_email(raw_email)
        except ValueError as exc:
            errors["email"] = str(exc)

        if len(password) < 10:
            errors["password"] = "Password must be at least 10 characters."
        elif password != confirm_password:
            errors["confirm_password"] = "Passwords do not match."

        if raw_username and not USERNAME_RE.match(raw_username):
            errors["display_name"] = "Username must be 3–32 characters (letters, numbers, _ or -)."

        if not errors:
            now = utcnow()
            db.session.query(PendingRegistration).filter(
                PendingRegistration.expires_at < now
            ).delete(synchronize_session=False)

            existing = db.session.scalar(
                select(User.id).where(
                    or_(
                        User.email == normalized_email,
                        User.email_canonical == canonical_email,
                    )
                )
            )
            if existing is not None:
                errors["general"] = (
                    "Unable to start registration with this email. If you already have an account, please sign in."
                )

        if not errors:
            now = utcnow()
            ttl = timedelta(seconds=otp_ttl_seconds())
            base_username = raw_username or normalized_email.split("@", 1)[0]

            db.session.query(PendingRegistration).filter(
                PendingRegistration.email_canonical == canonical_email
            ).delete(synchronize_session=False)

            temp_user = User()
            temp_user.set_password(password)
            email_code = generate_otp_code()

            pending = PendingRegistration(
                token=secrets.token_urlsafe(32),
                display_name=display_name,
                username=base_username[:60] or "member",
                email=normalized_email,
                email_canonical=canonical_email,
                password_hash=temp_user.password_hash,
                email_otp_hash=hash_otp(canonical_email, email_code),
                email_otp_expires_at=now + ttl,
                email_otp_attempts=0,
                email_last_sent_at=now,
                expires_at=now + timedelta(minutes=PENDING_TTL_MINUTES),
            )
            db.session.add(pending)
            db.session.commit()

            try:
                email_ok, email_provider = send_email_otp(
                    normalized_email, email_code, display_name=display_name
                )
            except Exception as exc:
                current_app.logger.warning(
                    "Email OTP delivery failed (register): %s: %s", type(exc).__name__, str(exc)
                )
                email_ok, email_provider = False, "smtp-exception"

            session[PENDING_SESSION_KEY] = pending.token
            session["reg_email_status"] = "sent" if email_ok else f"failed:{email_provider}"

            if not email_ok:
                # Clear resend cooldown so the user can immediately click Resend Email OTP.
                pending.email_last_sent_at = None
                db.session.commit()
                flash(
                    "Pending registration saved, but we could not send the email right now. Please retry below.",
                    "info",
                )
            else:
                flash("A 6-digit verification code has been sent to your email.", "success")
            return redirect(url_for("auth.verify_registration"))

    return render_template("auth/register.html", errors=errors, form_data=form_data)


@auth_bp.get("/register/verify")
def verify_registration():
    if get_current_user() is not None:
        return redirect(url_for("posts.index"))

    pending = _get_active_pending()
    if pending is None:
        flash("Your verification session expired. Please register again.", "info")
        return redirect(url_for("auth.register"))

    email_status = session.get("reg_email_status", "sent")
    cooldown = (
        0
        if email_status.startswith("failed:") or pending.email_last_sent_at is None
        else _remaining_cooldown(pending.email_last_sent_at)
    )
    return render_template(
        "auth/verify_registration.html",
        masked_email=_mask_email(pending.email),
        email_verified=bool(pending.email_verified_at),
        email_cooldown=cooldown,
        email_status=email_status,
    )


@auth_bp.post("/register/verify/email")
@limiter.limit("10 per minute")
def verify_registration_email():
    pending = _get_active_pending()
    if pending is None:
        return jsonify({"error": "Verification session expired. Please register again."}), 400

    data = request.get_json(silent=True) or request.form
    code = (data.get("code") or "").strip()
    if not OTP_CODE_RE.match(code):
        return jsonify({"error": "Enter the 6-digit verification code."}), 400

    now = utcnow()
    max_att = otp_max_attempts()

    if pending.email_otp_attempts >= max_att:
        pending.email_otp_hash = None
        db.session.commit()
        return jsonify({"error": "Maximum verification attempts reached. Please resend a new code."}), 429
    if not pending.email_otp_hash or not pending.email_otp_expires_at:
        return jsonify({"error": "No active email code. Please click Resend OTP."}), 400
    if _ensure_utc(pending.email_otp_expires_at) < now:
        pending.email_otp_hash = None
        db.session.commit()
        return jsonify({"error": "Email verification code expired. Please request a new code."}), 400
    if not verify_otp_hash(pending.email_canonical, pending.email_otp_hash, code):
        pending.email_otp_attempts += 1
        if pending.email_otp_attempts >= max_att:
            pending.email_otp_hash = None
        db.session.commit()
        return jsonify({"error": "Invalid verification code."}), 400

    user = User(
        username=_generate_unique_username(pending.username),
        display_name=pending.display_name,
        email=pending.email,
        email_canonical=pending.email_canonical,
        email_verified_at=now,
        password_hash=pending.password_hash,
        role="user",
        is_active=True,
    )
    try:
        db.session.add(user)
        db.session.flush()
        db.session.delete(pending)
        record_audit_log(
            action="user.register_email_otp",
            target_type="user",
            target_id=user.id,
            details=f"Activated email-OTP verified user @{user.username}",
            actor_id=user.id,
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": "An account with this email already exists. Please sign in."}), 409

    _start_user_session(user)
    return (
        jsonify(
            {
                "ok": True,
                "verified": True,
                "complete": True,
                "redirect": url_for("posts.index"),
            }
        ),
        200,
    )


@auth_bp.post("/register/resend")
@limiter.limit("3 per minute")
def resend_registration_otp():
    session.pop("_flashes", None)
    pending = _get_active_pending()
    if pending is None:
        return jsonify({"error": "Verification session expired. Please register again."}), 400

    wait = _remaining_cooldown(pending.email_last_sent_at)
    if wait > 0:
        return jsonify({"error": f"Please wait {wait}s before resending.", "retry_after": wait}), 429

    now = utcnow()
    ttl = timedelta(seconds=otp_ttl_seconds())
    code = generate_otp_code()
    pending.email_otp_hash = hash_otp(pending.email_canonical, code)
    pending.email_otp_expires_at = now + ttl
    pending.email_otp_attempts = 0
    pending.email_last_sent_at = now
    db.session.commit()

    try:
        sent, provider = send_email_otp(pending.email, code, display_name=pending.display_name)
    except Exception as exc:
        current_app.logger.warning(
            "Email OTP delivery failed (register/resend): %s: %s", type(exc).__name__, str(exc)
        )
        sent, provider = False, "smtp-exception"

    session["reg_email_status"] = "sent" if sent else f"failed:{provider}"
    if not sent:
        # Roll back cooldown so the user can retry immediately.
        pending.email_last_sent_at = None
        db.session.commit()
        return (
            jsonify(
                {
                    "error": "Email delivery failed. Please check SMTP configuration or retry shortly.",
                    "retry_after": 0,
                }
            ),
            503,
        )

    return jsonify({"ok": True, "cooldown_seconds": otp_cooldown_seconds()}), 200


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    if get_current_user() is not None:
        return redirect(url_for("posts.index"))

    error: str | None = None
    identifier = ""
    next_url = request.args.get("next") or request.form.get("next") or ""
    active_tab = (request.args.get("tab") or "password").strip().lower()
    if active_tab not in {"password", "email"}:
        active_tab = "password"

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""
        ip = get_client_ip()

        if not identifier or not password:
            error = "Enter your email/username and password."
        elif is_password_locked(identifier, ip):
            error = "Too many failed attempts. Please wait 15 minutes or use Email OTP sign-in."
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
    """Request a 6-digit Email OTP for passwordless /login (anti-enumeration)."""
    session.pop("_flashes", None)
    data = request.get_json(silent=True) or request.form
    raw_identifier = (data.get("identifier") or "").strip()

    try:
        normalized, canonical = canonicalize_email(raw_identifier)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    result = issue_email_otp(normalized, canonical)
    if result["cooldown"]:
        return jsonify({"error": result["error"]}), 429
    if not result["ok"]:
        return jsonify({"error": result["error"]}), 503

    return (
        jsonify(
            {
                "ok": True,
                "identifier": normalized,
                "message": "If this email is eligible, a 6-digit verification code has been sent.",
                "cooldown_seconds": otp_cooldown_seconds(),
            }
        ),
        200,
    )


@auth_bp.post("/auth/otp/verify")
@limiter.limit("10 per minute")
def otp_verify():
    """Verify a 6-digit Email OTP for passwordless /login."""
    data = request.get_json(silent=True) or request.form
    raw_identifier = (data.get("identifier") or "").strip()
    code = (data.get("code") or "").strip()
    next_url = (data.get("next") or "").strip()

    try:
        normalized, canonical = canonicalize_email(raw_identifier)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    ok, err_msg = verify_email_otp(canonical, code)
    if not ok:
        return jsonify({"error": err_msg}), 400

    now = utcnow()
    user = db.session.scalar(
        select(User).where(or_(User.email_canonical == canonical, User.email == normalized))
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

    record_audit_log(
        action=action,
        target_type="user",
        target_id=user.id,
        details=f"Verified email OTP for @{user.username}",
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
