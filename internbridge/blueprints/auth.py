from datetime import timedelta
from urllib.parse import urlparse

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ..extensions import db, limiter
from ..models import IndustryProfile, Role, StudentProfile, User, utcnow
from ..services import audit, send_email
from ..utils import clean, home_endpoint, password_errors, valid_email

bp = Blueprint("auth", __name__)
_VERIFICATION_SALT = "email-verification"
_RESET_SALT = "password-reset"


def _safe_next(target):
    if not target or not target.startswith("/") or target.startswith("//"):
        return None
    parsed = urlparse(target)
    return None if parsed.scheme or parsed.netloc else target


def _action_serializer(salt):
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=salt)


def _send_action_email(user, endpoint, salt, subject, message):
    token = _action_serializer(salt).dumps({"user_id": user.id, "email": user.email})
    link = current_app.config["PUBLIC_BASE_URL"] + url_for(endpoint, token=token)
    send_email(user.email, subject, f"{message}\n\n{link}")


def _token_user(token, salt, max_age):
    try:
        payload = _action_serializer(salt).loads(token, max_age=max_age)
    except BadSignature:
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("user_id"), int):
        return None
    user = db.session.get(User, payload["user_id"])
    if not user or user.email != payload.get("email") or not user.is_active_account:
        return None
    return user


@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for(home_endpoint(current_user)))
    role = request.values.get("role", Role.STUDENT)
    if role not in (Role.STUDENT, Role.INDUSTRY):
        role = Role.STUDENT
    if request.method == "POST":
        email = clean(request.form.get("email"), 254).lower()
        name = clean(request.form.get("name"), 160)
        password = request.form.get("password", "")
        errors = []
        if not name:
            errors.append("Please enter your " + ("full name." if role == Role.STUDENT else "company name."))
        if not valid_email(email):
            errors.append("Enter a valid e-mail address.")
        errors += password_errors(password)
        if password != request.form.get("confirm", ""):
            errors.append("The two passwords do not match.")
        if not request.form.get("consent"):
            errors.append("You must accept the Privacy Notice to create an account.")
        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("auth/register.html", role=role, email=email, name=name), 400
        if (current_app.config["RENDER"] and not current_app.config["MAIL_SERVER"]
                and not current_app.config["DEMO_AUTO_VERIFY"]):
            current_app.logger.error(
                "Registration is unavailable because MAIL_SERVER is not configured."
            )
            flash("Registration is temporarily unavailable. Please try again later.", "error")
            return render_template("auth/register.html", role=role, email=email, name=name), 503
        if User.query.filter_by(email=email).first():
            return render_template(
                "auth/check_email.html",
                demo_auto_verify=current_app.config["DEMO_AUTO_VERIFY"],
            )
        user = User(
            email=email,
            role=role,
            email_verified=current_app.config["DEMO_AUTO_VERIFY"],
            consented_at=utcnow(),
        )
        user.set_password(password)
        if role == Role.STUDENT:
            user.student = StudentProfile(full_name=name)
        else:
            user.industry = IndustryProfile(company_name=name)
        db.session.add(user)
        audit("register", f"role={role}", user)
        db.session.commit()
        if not user.email_verified:
            _send_action_email(
                user, "auth.verify_email", _VERIFICATION_SALT, "Verify your e-mail",
                "Use this link within 24 hours to verify your e-mail address.",
            )
        return render_template(
            "auth/check_email.html",
            demo_auto_verify=current_app.config["DEMO_AUTO_VERIFY"],
        )
    return render_template("auth/register.html", role=role, email="", name="")


@bp.route("/verify-email/<token>", methods=["GET", "POST"])
def verify_email(token):
    user = _token_user(token, _VERIFICATION_SALT,
                       current_app.config["EMAIL_VERIFICATION_TOKEN_MAX_AGE"])
    if not user:
        flash("That verification link is invalid or has expired.", "error")
        return redirect(url_for("auth.resend_verification"))
    if request.method == "POST":
        if not user.email_verified:
            user.email_verified = True
            audit("email_verified", "", user)
            db.session.commit()
        flash("E-mail verified. Sign in to continue.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/verify_email.html", already_verified=user.email_verified)


@bp.route("/resend-verification", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def resend_verification():
    if request.method == "POST":
        email = clean(request.form.get("email"), 254).lower()
        user = User.query.filter_by(email=email).first() if valid_email(email) else None
        if user and user.is_active_account and not user.email_verified:
            _send_action_email(
                user, "auth.verify_email", _VERIFICATION_SALT, "Verify your e-mail",
                "Use this link within 24 hours to verify your e-mail address.",
            )
        return render_template("auth/check_email.html")
    return render_template("auth/resend_verification.html", email="")


@bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def forgot_password():
    if request.method == "POST":
        email = clean(request.form.get("email"), 254).lower()
        user = User.query.filter_by(email=email).first() if valid_email(email) else None
        if user and user.is_active_account:
            _send_action_email(
                user, "auth.reset_password", _RESET_SALT, "Reset your password",
                "Use this link within one hour to reset your password.",
            )
        return render_template("auth/password_reset_sent.html")
    return render_template("auth/forgot_password.html", email="")


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def reset_password(token):
    user = _token_user(token, _RESET_SALT, current_app.config["PASSWORD_RESET_TOKEN_MAX_AGE"])
    if not user:
        flash("That password reset link is invalid or has expired.", "error")
        return redirect(url_for("auth.forgot_password"))
    if request.method == "POST":
        password = request.form.get("password", "")
        errors = password_errors(password)
        if password != request.form.get("confirm", ""):
            errors.append("The two passwords do not match.")
        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("auth/reset_password.html", token=token), 400
        user.set_password(password)
        user.email_verified = True
        audit("password_reset", "", user)
        db.session.commit()
        flash("Password updated. Sign in with your new password.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", token=token)


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for(home_endpoint(current_user)))
    if request.method == "POST":
        email = clean(request.form.get("email"), 254).lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        cfg = current_app.config
        if user and user.locked_until and user.locked_until > utcnow():
            flash("Too many failed attempts. Try again in a few minutes.", "error")
            return render_template("auth/login.html", email=email), 429
        if not user or not user.check_password(password):
            if user:
                user.failed_logins += 1
                if user.failed_logins >= cfg["MAX_FAILED_LOGINS"]:
                    user.locked_until = utcnow() + timedelta(minutes=cfg["LOCKOUT_MINUTES"])
                    user.failed_logins = 0
                    audit("account_locked", "too many failed logins", user)
                db.session.commit()
            flash("Incorrect e-mail or password.", "error")
            return render_template("auth/login.html", email=email), 401
        if not user.is_active_account:
            flash("This account has been deactivated. Contact support.", "error")
            return render_template("auth/login.html", email=email), 403
        if not user.email_verified:
            flash("Verify your e-mail address before signing in.", "error")
            return render_template("auth/login.html", email=email), 403
        user.failed_logins, user.locked_until, user.last_login_at = 0, None, utcnow()
        audit("login", "", user)
        db.session.commit()
        login_user(user)
        return redirect(_safe_next(request.args.get("next")) or url_for(home_endpoint(user)))
    return render_template("auth/login.html", email="")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    audit("logout", "", current_user)
    db.session.commit()
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("main.index"))
