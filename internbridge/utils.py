"""Shared helpers: validation, authorisation decorators and resume storage."""
import re
import uuid
from datetime import date, datetime
from functools import wraps
from pathlib import Path

from flask import abort, current_app, redirect, request, url_for
from flask_login import current_user

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SECTORS = ["Information Technology", "Manufacturing", "Healthcare", "Finance & Banking",
           "Education", "Energy & Utilities", "Retail & E-commerce", "Media & Design",
           "Logistics & Supply Chain", "Consulting", "Other"]
MODES = [("onsite", "On-site"), ("remote", "Remote"), ("hybrid", "Hybrid")]
REPORT_REASONS = ["Fraud or scam", "Fake company or profile", "Inappropriate content",
                  "Harassment", "Unpaid work presented as paid", "Other"]
_SIGNATURES = {"pdf": (b"%PDF",), "docx": (b"PK\x03\x04",), "doc": (b"\xd0\xcf\x11\xe0",)}
_LOGO_SIGNATURES = {
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}


def clean(value, max_len=255) -> str:
    return (value or "").strip()[:max_len]


def valid_email(email: str) -> bool:
    return bool(EMAIL_RE.match(email)) and len(email) <= 254


def password_errors(password: str) -> list:
    errors = []
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        errors.append("Password must contain at least one letter and one number.")
    return errors


def skill_match_percentage(skills, requirements: str):
    """Return the share of profile skills mentioned as whole phrases in requirements."""
    normalized = {re.sub(r"\s+", " ", skill.strip()).casefold() for skill in skills if skill.strip()}
    if not normalized:
        return None
    requirement_text = re.sub(r"\s+", " ", requirements or "").casefold()
    matched = sum(
        bool(re.search(r"(?<![a-z0-9])" + re.escape(skill) + r"(?![a-z0-9])", requirement_text))
        for skill in normalized
    )
    return round(matched / len(normalized) * 100)


def to_int(value, lo=None, hi=None):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    if (lo is not None and number < lo) or (hi is not None and number > hi):
        return None
    return number


def parse_date(value):
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        return None


def parse_datetime(value):
    try:
        return datetime.strptime((value or "").strip(), "%Y-%m-%dT%H:%M")
    except ValueError:
        return None


def client_ip() -> str:
    return (request.remote_addr or "")[:45]


def home_endpoint(user) -> str:
    return {"student": "student.dashboard", "industry": "industry.dashboard",
            "admin": "admin.dashboard"}.get(user.role, "main.index")


def role_required(*roles):
    """Restrict a view to authenticated users with one of the given roles."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return current_app.login_manager.unauthorized()
            if current_user.role not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def save_resume(file_storage, user_id: int):
    """Validate and store an uploaded resume. Returns (stored_name, original_name)."""
    original = Path(file_storage.filename or "").name
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if ext not in current_app.config["ALLOWED_RESUME_EXTENSIONS"]:
        raise ValueError("Resume must be a PDF, DOC or DOCX file.")
    head = file_storage.read(8)
    file_storage.seek(0)
    if not any(head.startswith(sig) for sig in _SIGNATURES[ext]):
        raise ValueError("The uploaded file does not look like a valid " + ext.upper() + " document.")
    folder = Path(current_app.config["UPLOAD_FOLDER"])
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{user_id}_{uuid.uuid4().hex}.{ext}"
    file_storage.save(folder / stored)
    return stored, original[:200]


def delete_resume(stored_name):
    if stored_name:
        (Path(current_app.config["UPLOAD_FOLDER"]) / stored_name).unlink(missing_ok=True)


def save_company_logo(file_storage):
    """Validate and store a small PNG or JPEG company logo."""
    original = Path(file_storage.filename or "").name
    extension = Path(original).suffix.lower()
    signature = _LOGO_SIGNATURES.get(extension)
    if not signature:
        raise ValueError("Company logo must be a PNG or JPG image.")
    content = file_storage.stream.read(current_app.config["MAX_LOGO_SIZE"] + 1)
    if len(content) > current_app.config["MAX_LOGO_SIZE"]:
        raise ValueError("Company logo must be no larger than 1 MB.")
    if not content.startswith(signature):
        raise ValueError("The uploaded file does not look like a valid PNG or JPG image.")
    file_storage.stream.seek(0)
    folder = Path(current_app.config["UPLOAD_FOLDER"])
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"company_{uuid.uuid4().hex}{extension}"
    file_storage.save(folder / stored)
    return stored


def redirect_home():
    return redirect(url_for(home_endpoint(current_user)))
