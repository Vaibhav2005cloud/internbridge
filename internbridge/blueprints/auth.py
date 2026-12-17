from datetime import timedelta
from urllib.parse import urlparse

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db
from ..models import IndustryProfile, Role, StudentProfile, User, utcnow
from ..services import audit
from ..utils import clean, home_endpoint, password_errors, valid_email

bp = Blueprint("auth", __name__)


def _safe_next(target):
    if not target or not target.startswith("/") or target.startswith("//"):
        return None
    parsed = urlparse(target)
    return None if parsed.scheme or parsed.netloc else target


@bp.route("/register", methods=["GET", "POST"])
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
        if not errors and User.query.filter_by(email=email).first():
            errors.append("An account with this e-mail already exists. Try signing in.")
        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("auth/register.html", role=role, email=email, name=name), 400
        user = User(email=email, role=role, consented_at=utcnow())
        user.set_password(password)
        if role == Role.STUDENT:
            user.student = StudentProfile(full_name=name)
        else:
            user.industry = IndustryProfile(company_name=name)
        db.session.add(user)
        audit("register", f"role={role}", user)
        db.session.commit()
        login_user(user)
        flash("Welcome to InternBridge. Complete your profile to get started.", "success")
        return redirect(url_for("student.profile" if role == Role.STUDENT else "industry.profile"))
    return render_template("auth/register.html", role=role, email="", name="")


@bp.route("/login", methods=["GET", "POST"])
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
