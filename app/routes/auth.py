import re
from urllib.parse import urlparse

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import or_, select

from app.extensions import db, limiter
from app.models import User
from app.services.auth_utils import get_current_user, login_required, record_audit_log

auth_bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_safe_next_url(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/") and not target.startswith("//")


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
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        form_data = {
            "username": username,
            "display_name": display_name,
            "email": email,
        }

        if not USERNAME_RE.match(username):
            errors["username"] = "Username must be 3–32 characters (letters, numbers, _ or -)."
        if len(display_name) < 2 or len(display_name) > 100:
            errors["display_name"] = "Display name must be between 2 and 100 characters."
        if not EMAIL_RE.match(email) or len(email) > 255:
            errors["email"] = "Enter a valid email address."
        if len(password) < 8:
            errors["password"] = "Password must be at least 8 characters."

        if not errors:
            existing = db.session.scalar(
                select(User).where(or_(User.username == username, User.email == email))
            )
            if existing is not None:
                if existing.username == username:
                    errors["username"] = "That username is already taken."
                if existing.email == email:
                    errors["email"] = "An account with that email already exists."

        if not errors:
            # Always default public signups to 'reader'; never trust client role input.
            user = User(
                username=username,
                display_name=display_name,
                email=email,
                role="reader",
                is_active=True,
            )
            user.set_password(password)
            db.session.add(user)
            db.session.flush()
            record_audit_log(
                action="user.register",
                target_type="user",
                target_id=user.id,
                details=f"Registered reader account {user.username}",
                actor_id=user.id,
            )
            db.session.commit()

            session.clear()
            session["user_id"] = user.id
            g.current_user = user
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

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""

        if not identifier or not password:
            error = "Enter your email/username and password."
        else:
            user = db.session.scalar(
                select(User).where(
                    or_(User.email == identifier.lower(), User.username == identifier)
                )
            )
            if user is None or not user.check_password(password):
                error = "Invalid credentials. Please check your details and try again."
            elif not user.is_active:
                error = "This account has been deactivated."
            else:
                session.clear()
                session["user_id"] = user.id
                g.current_user = user
                record_audit_log(
                    action="user.login",
                    target_type="user",
                    target_id=user.id,
                    details=f"Signed in as {user.username}",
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
        next_url=next_url if _is_safe_next_url(next_url) else "",
    )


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
        intent = (request.form.get("intent") or "update_profile").strip()
        if intent == "enable_author":
            if user.role == "reader":
                user.role = "author"
                record_audit_log(
                    action="user.enable_author",
                    target_type="user",
                    target_id=user.id,
                    details=f"{user.username} enabled author mode",
                    actor_id=user.id,
                )
                db.session.commit()
                flash("Author mode enabled. You can now publish essays.", "success")
            else:
                flash("Your account already has authoring permissions.", "info")
            return redirect(url_for("auth.profile"))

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
