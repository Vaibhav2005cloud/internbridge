from flask import jsonify, request, url_for

from internbridge import create_app
from internbridge.config import TestConfig
from internbridge.extensions import db
from internbridge.models import AuditLog, Role, User, utcnow
from internbridge.services import audit
from internbridge.utils import client_ip


def test_render_proxy_defaults_and_environment_overrides(monkeypatch):
    from internbridge.config import _trusted_proxy_count

    monkeypatch.delenv("TRUSTED_PROXY_COUNT", raising=False)
    monkeypatch.setenv("RENDER", "true")
    assert _trusted_proxy_count() == 1

    monkeypatch.setenv("RENDER", "false")
    assert _trusted_proxy_count() == 0

    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "2")
    assert _trusted_proxy_count() == 2


def test_negative_proxy_count_is_rejected(monkeypatch):
    import pytest

    from internbridge.config import _trusted_proxy_count

    monkeypatch.setenv("TRUSTED_PROXY_COUNT", "-1")
    with pytest.raises(ValueError, match="zero or greater"):
        _trusted_proxy_count()


def test_render_url_and_limiter_storage_defaults(monkeypatch):
    from internbridge.config import _public_base_url, _ratelimit_storage_uri

    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://internbridge.example.onrender.com/")
    assert _public_base_url() == "https://internbridge.example.onrender.com"

    monkeypatch.setenv("PUBLIC_BASE_URL", "https://custom.example/")
    assert _public_base_url() == "https://custom.example"

    monkeypatch.delenv("RATELIMIT_STORAGE_URI", raising=False)
    assert _ratelimit_storage_uri() == "memory://"
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "redis://localhost:6379/0")
    assert _ratelimit_storage_uri() == "redis://localhost:6379/0"


def test_demo_auto_verify_requires_explicit_one(monkeypatch):
    from internbridge.config import _demo_auto_verify

    monkeypatch.delenv("DEMO_AUTO_VERIFY", raising=False)
    assert _demo_auto_verify() is False
    monkeypatch.setenv("DEMO_AUTO_VERIFY", "true")
    assert _demo_auto_verify() is False
    monkeypatch.setenv("DEMO_AUTO_VERIFY", "1")
    assert _demo_auto_verify() is True


def test_proxy_fix_applies_real_ip_scheme_host_and_rate_limit_key(tmp_path):
    class ProxyConfig(TestConfig):
        TRUSTED_PROXY_COUNT = 1
        SESSION_COOKIE_SECURE = True
        UPLOAD_FOLDER = str(tmp_path / "uploads")
        OUTBOX_FILE = str(tmp_path / "outbox.log")

    app = create_app(ProxyConfig)
    with app.app_context():
        db.create_all()
        admin = User(
            email="proxy-admin@example.invalid",
            role=Role.ADMIN,
            email_verified=True,
            consented_at=utcnow(),
        )
        admin.set_password("Passw0rd!")
        db.session.add(admin)
        db.session.commit()

    @app.get("/proxy-test")
    def proxy_test():
        audit("proxy_test")
        db.session.commit()
        return jsonify({
            "client_ip": client_ip(),
            "scheme": request.scheme,
            "url": url_for("main.index", _external=True),
        })

    client = app.test_client()
    forwarded = {
        "X-Forwarded-For": "192.0.2.20, 198.51.100.8",
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "internbridge.example",
        "X-Forwarded-Port": "443",
    }
    response = client.get("/proxy-test", headers=forwarded)
    assert response.get_json() == {
        "client_ip": "198.51.100.8",
        "scheme": "https",
        "url": "https://internbridge.example/",
    }
    with app.app_context():
        assert AuditLog.query.filter_by(action="proxy_test").one().ip == "198.51.100.8"

    login_response = client.post(
        "/login",
        data={"email": "proxy-admin@example.invalid", "password": "Passw0rd!"},
        headers=forwarded,
    )
    assert login_response.status_code == 302
    assert "Secure" in login_response.headers["Set-Cookie"]
    assert client.post("/logout", headers=forwarded).status_code == 302

    invalid_registration = {
        "role": "student",
        "email": "invalid",
        "name": "",
        "password": "short",
        "confirm": "short",
        "consent": "1",
    }
    for _ in range(10):
        result = client.post("/register", data=invalid_registration, headers=forwarded)
        assert result.status_code == 400
    limited = client.post("/register", data=invalid_registration, headers=forwarded)
    assert limited.status_code == 429
    different_ip = client.post(
        "/register",
        data=invalid_registration,
        headers={**forwarded, "X-Forwarded-For": "198.51.100.9"},
    )
    assert different_ip.status_code == 400

    with app.app_context():
        db.session.remove()
        db.drop_all()


def test_zero_proxy_count_ignores_forwarded_headers(tmp_path):
    class DirectConfig(TestConfig):
        TRUSTED_PROXY_COUNT = 0
        UPLOAD_FOLDER = str(tmp_path / "uploads")
        OUTBOX_FILE = str(tmp_path / "outbox.log")

    app = create_app(DirectConfig)
    with app.app_context():
        db.create_all()

    @app.get("/proxy-test")
    def proxy_test():
        return jsonify({"client_ip": client_ip(), "scheme": request.scheme})

    response = app.test_client().get(
        "/proxy-test",
        headers={"X-Forwarded-For": "198.51.100.8", "X-Forwarded-Proto": "https"},
    )
    assert response.get_json() == {"client_ip": "127.0.0.1", "scheme": "http"}
    with app.app_context():
        db.session.remove()
        db.drop_all()
