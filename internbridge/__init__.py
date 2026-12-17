"""InternBridge: a web platform connecting students with industry internships."""
from pathlib import Path

import click
from flask import Flask, render_template

from .config import Config
from .extensions import csrf, db, limiter, login_manager, migrate


def create_app(config_object=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    limiter.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    from .models import Notification, User

    @login_manager.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id))
        return user if user and user.is_active_account else None

    from .blueprints import admin, auth, industry, main, student
    for module in (main, auth, student, industry, admin):
        app.register_blueprint(module.bp)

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
