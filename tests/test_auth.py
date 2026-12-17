from pathlib import Path

from itsdangerous import URLSafeTimedSerializer

from internbridge.models import User
from .conftest import emailed_token, login, make_client, register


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
    data = {"role": "student", "email": "a@example.com", "name": "Student",
            "password": "Passw0rd!", "confirm": "Passw0rd!", "consent": "1"}
    first = client.post("/register", data=data)
    duplicate = make_client(client.application).post("/register", data=data)
    assert first.status_code == duplicate.status_code == 200
    assert first.data == duplicate.data
    assert b"already exists" not in duplicate.data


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


def test_registration_verification_is_required_and_token_is_bound_to_account(app, client):
    response = client.post("/register", data={
        "role": "student", "email": "new-user@example.invalid", "name": "Student",
        "password": "Passw0rd!", "confirm": "Passw0rd!", "consent": "1",
    }, headers={"Host": "attacker.example"})
    assert response.status_code == 200 and b"Check your e-mail" in response.data
    outbox = Path(app.config["OUTBOX_FILE"]).read_text(encoding="utf-8")
    assert app.config["PUBLIC_BASE_URL"] in outbox
    assert "attacker.example" not in outbox
    assert client.post("/login", data={
        "email": "new-user@example.invalid", "password": "Passw0rd!",
    }).status_code == 403

    token = emailed_token(app, "new-user@example.invalid", "Verify your e-mail", "verify-email")
    assert token
    assert client.get("/verify-email/invalid").status_code == 302

    with app.app_context():
        user = User.query.filter_by(email="new-user@example.invalid").one()
        forged = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="email-verification").dumps(
            {"user_id": user.id, "email": "other-user@example.invalid"}
        )
    assert client.post(f"/verify-email/{forged}").status_code == 302
    with app.app_context():
        assert User.query.filter_by(email="new-user@example.invalid").one().email_verified is False

    path = f"/verify-email/{token}"
    assert client.get(path).status_code == 200
    assert client.post(path).status_code == 302
    with app.app_context():
        assert User.query.filter_by(email="new-user@example.invalid").one().email_verified is True
    assert b"My applications" in login(client, "new-user@example.invalid").data


def test_expired_verification_token_is_rejected(app, client):
    response = client.post("/register", data={
        "role": "student", "email": "expired-user@example.invalid", "name": "Student",
        "password": "Passw0rd!", "confirm": "Passw0rd!", "consent": "1",
    })
    assert response.status_code == 200
    token = emailed_token(app, "expired-user@example.invalid", "Verify your e-mail", "verify-email")
    app.config["EMAIL_VERIFICATION_TOKEN_MAX_AGE"] = -1
    assert client.get(f"/verify-email/{token}").status_code == 302
    with app.app_context():
        assert User.query.filter_by(email="expired-user@example.invalid").one().email_verified is False


def test_resend_verification_does_not_disclose_email_existence(app):
    registration = make_client(app)
    registration.post("/register", data={
        "role": "student", "email": "resend-user@example.invalid", "name": "Student",
        "password": "Passw0rd!", "confirm": "Passw0rd!", "consent": "1",
    })
    known = make_client(app).post("/resend-verification", data={"email": "resend-user@example.invalid"})
    unknown = make_client(app).post("/resend-verification", data={"email": "missing-user@example.invalid"})
    assert known.status_code == unknown.status_code == 200
    assert known.data == unknown.data

    token = emailed_token(app, "resend-user@example.invalid", "Verify your e-mail", "verify-email")
    path = f"/verify-email/{token}"
    assert known.status_code == 200
    assert make_client(app).get(path).status_code == 200
    assert make_client(app).post(path).status_code == 302
    with app.app_context():
        assert User.query.filter_by(email="resend-user@example.invalid").one().email_verified is True


def test_password_reset_is_generic_validates_and_updates_password(app):
    register(make_client(app), "student", "reset-user@example.invalid", "Student")
    requester = make_client(app)
    unknown_requester = make_client(app)
    known = requester.post("/forgot-password", data={"email": "reset-user@example.invalid"})
    unknown = unknown_requester.post("/forgot-password", data={"email": "missing-user@example.invalid"})
    assert known.status_code == unknown.status_code == 200
    assert known.data == unknown.data

    token = emailed_token(app, "reset-user@example.invalid", "Reset your password", "reset-password")
    assert token
    path = f"/reset-password/{token}"
    assert requester.get(path).status_code == 200
    invalid = requester.post(path, data={"password": "short", "confirm": "different"})
    assert invalid.status_code == 400
    with app.app_context():
        user = User.query.filter_by(email="reset-user@example.invalid").one()
        assert user.check_password("Passw0rd!")

    updated = requester.post(path, data={"password": "NewPass123", "confirm": "NewPass123"})
    assert updated.status_code == 302
    assert b"My applications" in login(
        requester, "reset-user@example.invalid", "NewPass123"
    ).data


def test_password_reset_expiration_and_token_account_binding(app):
    register(make_client(app), "student", "owner-user@example.invalid", "Student")
    requester = make_client(app)
    requester.post("/forgot-password", data={"email": "owner-user@example.invalid"})
    token = emailed_token(app, "owner-user@example.invalid", "Reset your password", "reset-password")
    app.config["PASSWORD_RESET_TOKEN_MAX_AGE"] = -1
    assert requester.get(f"/reset-password/{token}").status_code == 302

    with app.app_context():
        user = User.query.filter_by(email="owner-user@example.invalid").one()
        forged = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="password-reset").dumps(
            {"user_id": user.id, "email": "other-user@example.invalid"}
        )
    app.config["PASSWORD_RESET_TOKEN_MAX_AGE"] = 3600
    assert requester.post(f"/reset-password/{forged}", data={
        "password": "NewPass123", "confirm": "NewPass123",
    }).status_code == 302
    with app.app_context():
        assert User.query.filter_by(email="owner-user@example.invalid").one().check_password("Passw0rd!")


def test_verification_and_password_reset_posts_require_csrf(app):
    app.config["WTF_CSRF_ENABLED"] = True
    client = app.test_client()
    assert client.post("/verify-email/invalid").status_code == 400
    assert client.post("/reset-password/invalid").status_code == 400


def test_registration_rate_limit_returns_429_after_ten_posts(client):
    invalid_data = {
        "role": "student", "email": "invalid", "name": "", "password": "short",
        "confirm": "short", "consent": "1",
    }
    for _ in range(10):
        assert client.post("/register", data=invalid_data).status_code == 400
    limited = client.post("/register", data=invalid_data)
    assert limited.status_code == 429


def test_role_protection(world):
    assert world["student"].get("/industry/dashboard").status_code == 403
    assert world["company"].get("/admin/").status_code == 403
    assert make_client(world["student"].application).get("/student/dashboard").status_code == 302
    assert make_client(world["student"].application).post(
        "/applications/1/messages", data={"body": "Hello"}
    ).status_code == 302


def test_security_headers_and_csrf(app):
    app.config["WTF_CSRF_ENABLED"] = True
    c = app.test_client()
    r = c.post("/login", data={"email": "x", "password": "y"})
    assert r.status_code == 400  # missing CSRF token
    assert c.get("/").headers["X-Frame-Options"] == "DENY"
