from internbridge.models import User
from .conftest import login, make_client, register


def test_register_login_logout(app, client):
    r = register(client, "student", "a@example.com", "Asha")
    assert b"Complete your profile" in r.data or b"My profile" in r.data
    assert client.post("/logout", follow_redirects=True).status_code == 200
    assert b"My applications" in login(client, "a@example.com").data


def test_registration_validation(client):
    r = client.post("/register", data={"role": "student", "email": "bad", "name": "", "password": "short",
                                       "confirm": "other"})
    assert r.status_code == 400
    assert b"valid e-mail" in r.data and b"at least 8" in r.data and b"Privacy Notice" in r.data


def test_duplicate_email_rejected(client):
    register(client, "student", "a@example.com", "Asha")
    client.post("/logout")
    r = register(make_client(client.application), "student", "a@example.com", "Other")
    assert b"already exists" in r.data


def test_passwords_are_hashed(app, client):
    register(client, "student", "a@example.com", "Asha")
    with app.app_context():
        user = User.query.filter_by(email="a@example.com").one()
        assert "Passw0rd!" not in user.password_hash


def test_lockout_after_repeated_failures(app, client):
    register(client, "student", "a@example.com", "Asha")
    client.post("/logout")
    for _ in range(5):
        assert client.post("/login", data={"email": "a@example.com", "password": "wrong"}).status_code == 401
    r = client.post("/login", data={"email": "a@example.com", "password": "Passw0rd!"})
    assert r.status_code == 429


def test_open_redirect_blocked(client):
    register(client, "student", "a@example.com", "Asha")
    client.post("/logout")
    r = client.post("/login?next=https://evil.example", data={"email": "a@example.com", "password": "Passw0rd!"})
    assert "evil.example" not in r.headers["Location"]


def test_role_protection(world):
    assert world["student"].get("/industry/dashboard").status_code == 403
    assert world["company"].get("/admin/").status_code == 403
    assert make_client(world["student"].application).get("/student/dashboard").status_code == 302


def test_security_headers_and_csrf(app):
    app.config["WTF_CSRF_ENABLED"] = True
    c = app.test_client()
    r = c.post("/login", data={"email": "x", "password": "y"})
    assert r.status_code == 400  # missing CSRF token
    assert c.get("/").headers["X-Frame-Options"] == "DENY"
