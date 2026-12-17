"""InternBridge: a web platform connecting students with industry internships."""
import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import click
from flask import Flask, g, has_request_context, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import Config
from .extensions import csrf, db, limiter, login_manager, migrate


class JsonLogFormatter(logging.Formatter):
    """Format application and request logs as structured JSON."""

    def format(self, record):
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("request_id", "method", "route", "status_code", "duration_ms"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if "request_id" not in payload and has_request_context():
            payload["request_id"] = getattr(g, "request_id", None)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def create_app(config_object=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)
    proxy_count = app.config["TRUSTED_PROXY_COUNT"]
    if not isinstance(proxy_count, int) or proxy_count < 0:
        raise ValueError("TRUSTED_PROXY_COUNT must be zero or greater.")
    if proxy_count:
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=proxy_count,
            x_proto=proxy_count,
            x_host=proxy_count,
            x_port=proxy_count,
        )
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    limiter.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    if not app.logger.handlers:
        app.logger.addHandler(logging.StreamHandler())
    for handler in app.logger.handlers:
        handler.setFormatter(JsonLogFormatter())
    app.logger.setLevel(logging.INFO)
    app.logger.propagate = False

    if app.config["RENDER"] and not app.config["MAIL_SERVER"]:
        if app.config["DEMO_AUTO_VERIFY"]:
            app.logger.warning(
                "MAIL_SERVER is not configured; account verification is bypassed for demo use, "
                "but password reset and outbound notification e-mails cannot be delivered."
            )
        else:
            app.logger.warning(
                "MAIL_SERVER is not configured; verification and password-reset e-mails cannot "
                "be delivered, and new account registration is disabled."
            )

    from .models import Notification, User

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        return user if user and user.is_active_account else None

    from .blueprints import admin, auth, industry, main, student
    for module in (main, auth, student, industry, admin):
        app.register_blueprint(module.bp)
    app.register_blueprint(main.api)

    @app.context_processor
    def inject_globals():
        from flask_login import current_user
        unread = 0
        if current_user.is_authenticated:
            unread = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
        return {"unread_count": unread}

    @app.template_filter("dt")
    def format_dt(value, fmt="%d %b %Y, %H:%M"):
        return value.strftime(fmt) if value else ""

    @app.context_processor
    def inject_template_helpers():
        from .utils import skill_match_percentage
        return {"skill_match_percentage": skill_match_percentage}

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
            "form-action 'self'; frame-ancestors 'none'")
        return response

    @app.before_request
    def assign_request_id():
        incoming_id = request.headers.get("X-Request-ID", "")
        g.request_id = incoming_id if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", incoming_id) else uuid.uuid4().hex
        g.request_started_at = time.perf_counter()

    @app.after_request
    def log_request(response):
        request_id = getattr(g, "request_id", None) or uuid.uuid4().hex
        g.request_id = request_id
        started_at = getattr(g, "request_started_at", None)
        duration_ms = round((time.perf_counter() - started_at) * 1000, 2) if started_at else 0
        response.headers["X-Request-ID"] = request_id
        app.logger.info(
            "http_request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "route": request.url_rule.rule if request.url_rule else "unmatched",
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response

    for code, title, text in (
        (403, "Access denied", "You do not have permission to view this page."),
        (404, "Page not found", "The page you are looking for does not exist."),
        (413, "File too large", "Uploads are limited to 2 MB."),
        (500, "Something went wrong", "An unexpected error occurred. Please try again."),
    ):
        app.register_error_handler(
            code, lambda e, c=code, t=title, x=text: (render_template("error.html", code=c, title=t, text=x), c))

    register_cli(app)
    return app


def register_cli(app: Flask):
    @app.cli.command("init-db")
    def init_db():
        """Apply database migrations."""
        from flask_migrate import upgrade
        upgrade()
        click.echo("Database migrations applied.")

    @app.cli.command("create-admin")
    @click.option("--email", prompt=True)
    @click.password_option()
    def create_admin(email, password):
        """Create an administrator account."""
        from .models import Role, User, utcnow
        from .utils import password_errors, valid_email
        email = email.strip().lower()
        problems = password_errors(password) + ([] if valid_email(email) else ["Invalid e-mail."])
        if problems:
            raise click.ClickException(" ".join(problems))
        if User.query.filter_by(email=email).first():
            raise click.ClickException("That e-mail is already registered.")
        user = User(email=email, role=Role.ADMIN, email_verified=True, consented_at=utcnow())
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo(f"Administrator {email} created.")

    @app.cli.command("seed-demo")
    def seed_demo():
        """Load demo companies, students and internships (password: Demo@12345)."""
        from .seed import seed
        click.echo(seed())
