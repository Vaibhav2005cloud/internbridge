import io
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from internbridge import create_app
from internbridge.config import TestConfig
from internbridge.extensions import db
from internbridge.models import Internship, Role, User, utcnow

PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"


@pytest.fixture()
def app(tmp_path):
    class Cfg(TestConfig):
        UPLOAD_FOLDER = str(tmp_path / "uploads")
        OUTBOX_FILE = str(tmp_path / "outbox.log")
    app = create_app(Cfg)
    with app.app_context():
        db.create_all()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def make_client(app):
    return app.test_client()


def register(client, role, email, name, password="Passw0rd!"):
    response = client.post("/register", data={"role": role, "email": email, "name": name,
                                              "password": password, "confirm": password,
                                              "consent": "1"})
    assert response.status_code == 200
    token = emailed_token(client.application, email, "Verify your e-mail", "verify-email")
    assert token
    path = f"/verify-email/{token}"
    assert client.get(path).status_code == 200
    assert client.post(path).status_code == 302
    login(client, email, password)
    profile_url = "/student/profile" if role == "student" else "/industry/profile"
    return client.get(profile_url)


def emailed_token(app, email, subject, route):
    outbox = Path(app.config["OUTBOX_FILE"]).read_text(encoding="utf-8")
    for message in reversed(outbox.split("---")):
        if f"To: {email} | {subject}" not in message:
            continue
        match = re.search(rf"/{re.escape(route)}/([A-Za-z0-9._-]+)", message)
        if match:
            return match.group(1)
    return None


def login(client, email, password="Passw0rd!"):
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=True)


def complete_student(client):
    return client.post("/student/profile", data={
        "full_name": "Asha Rao", "phone": "9999999999", "college": "Test Institute", "degree": "B.Tech AI&DS",
        "graduation_year": "2027", "location": "Chennai", "skills": "Python, SQL", "bio": "Keen learner",
        "resume": (io.BytesIO(PDF), "resume.pdf")}, content_type="multipart/form-data", follow_redirects=True)


def complete_company(client):
    return client.post("/industry/profile", data={
        "company_name": "Acme Robotics", "sector": "Manufacturing", "location": "Chennai",
        "website": "https://acme.example", "description": "We build robots."}, follow_redirects=True)


def post_listing(client, **overrides):
    data = {"title": "Data Analyst Intern", "description": "Analyse data.", "requirements": "SQL",
            "location": "Chennai", "mode": "hybrid", "duration_weeks": "8", "stipend": "10000",
            "openings": "2", "deadline": (date.today() + timedelta(days=30)).isoformat()}
    data.update(overrides)
    return client.post("/industry/internships/new", data=data, follow_redirects=True)


@pytest.fixture()
def world(app):
    """A company with one open listing, one complete student, one admin; returns clients."""
    company, student, admin = make_client(app), make_client(app), make_client(app)
    register(company, "industry", "hr@acme.example", "Acme Robotics")
    complete_company(company)
    post_listing(company)
    register(student, "student", "asha@example.com", "Asha Rao")
    complete_student(student)
    with app.app_context():
        user = User(email="admin@example.com", role=Role.ADMIN, email_verified=True,
                    consented_at=utcnow())
        user.set_password("Passw0rd!")
        db.session.add(user)
        db.session.commit()
    login(admin, "admin@example.com")
    return {"company": company, "student": student, "admin": admin}
