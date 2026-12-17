"""Notifications, e-mail delivery and audit logging."""
import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from flask import current_app

from .extensions import db
from .models import AuditLog, Notification
from .utils import client_ip


def send_email(to: str, subject: str, body: str) -> bool:
    """Send via SMTP; use the local outbox only outside Render."""
    cfg = current_app.config
    if not cfg["MAIL_SERVER"]:
        if cfg.get("RENDER"):
            current_app.logger.warning(
                "E-mail delivery skipped because MAIL_SERVER is not configured."
            )
            return False
        try:
            path = Path(cfg["OUTBOX_FILE"])
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] To: {to} | {subject}\n{body}\n---\n")
        except OSError:
            current_app.logger.warning("Could not write to outbox file")
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["MAIL_SENDER"], to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=10) as smtp:
            if cfg["MAIL_USE_TLS"]:
                smtp.starttls()
            if cfg["MAIL_USERNAME"]:
                smtp.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
            smtp.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException):
        current_app.logger.exception("E-mail delivery failed")
        return False


def notify(user, message: str, link: str = None, subject: str = None):
    """Create an in-app notification and send a matching e-mail. Caller commits."""
    db.session.add(Notification(user_id=user.id, message=message[:300], link=link))
    send_email(user.email, subject or "InternBridge update", message)


def audit(action: str, detail: str = "", user=None):
    """Record an activity entry. Caller commits."""
    db.session.add(AuditLog(user_id=getattr(user, "id", None), action=action,
                            detail=detail[:300], ip=client_ip()))
