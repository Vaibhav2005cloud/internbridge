"""Application configuration. All values can be overridden with environment variables."""
import os
import secrets
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = Path(os.environ.get("INSTANCE_DIR", BASE_DIR / "instance"))


def _secret_key() -> str:
    """Use SECRET_KEY from the environment, otherwise generate one once and persist it."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    key_file = INSTANCE_DIR / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
    return key_file.read_text().strip()


def _database_uri() -> str:
    """Use SQLite by default and the psycopg 3 driver for PostgreSQL URLs."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        return "sqlite:///" + (INSTANCE_DIR / "internbridge.db").as_posix()
    if url.startswith(("postgres://", "postgresql://")):
        return url.replace("postgres://", "postgresql+psycopg://", 1).replace(
            "postgresql://", "postgresql+psycopg://", 1
        )
    return url


class Config:
    SECRET_KEY = _secret_key()
    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", str(INSTANCE_DIR / "uploads"))
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB uploads
    MAX_LOGO_SIZE = 1 * 1024 * 1024
    ALLOWED_RESUME_EXTENSIONS = {"pdf", "doc", "docx"}
    APPLICANTS_PER_PAGE = 20

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    MAX_FAILED_LOGINS = 5
    LOCKOUT_MINUTES = 15
    PER_PAGE = 9

    # Outbound e-mail. When MAIL_SERVER is empty, messages are written to instance/outbox.log.
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "1") == "1"
    MAIL_SENDER = os.environ.get("MAIL_SENDER", "InternBridge <no-reply@internbridge.local>")
    OUTBOX_FILE = os.environ.get("OUTBOX_FILE", str(INSTANCE_DIR / "outbox.log"))
    EMAIL_VERIFICATION_TOKEN_MAX_AGE = 24 * 60 * 60
    PASSWORD_RESET_TOKEN_MAX_AGE = 60 * 60
    PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    WTF_CSRF_ENABLED = False
    MAIL_SERVER = ""
    LOCKOUT_MINUTES = 15
