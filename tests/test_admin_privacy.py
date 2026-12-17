from internbridge.extensions import db
from internbridge.models import Application, AuditLog, Report, User
from .conftest import login, make_client


def test_admin_dashboard_and_lists(world):
    a = world["admin"]
    for path in ("/admin/", "/admin/users", "/admin/users?q=acme&role=industry", "/admin/internships",
                 "/admin/reports", "/admin/activity", "/admin/activity?action=register",
                 "/admin/analytics"):
        assert a.get(path).status_code == 200, path


def test_admin_analytics_counts_weekly_applications_and_industries(app, world):
    world["student"].post("/student/apply/1")
    response = world["admin"].get("/admin/analytics")
    assert response.status_code == 200
    assert b"Applications per week" in response.data
    assert b"Top industries by applications" in response.data
    assert b"Week of" in response.data and b"1</strong>" in response.data
    assert b"Manufacturing" in response.data
    assert b"<progress" in response.data
    assert world["student"].get("/admin/analytics").status_code == 403
    assert make_client(app).get("/admin/analytics").status_code == 302


def test_report_and_resolution(app, world):
    world["student"].post("/report", data={"target_type": "internship", "target_id": "1",
                                           "reason": "Fraud or scam", "details": "Asks for fees"})
    page = world["admin"].get("/admin/reports").data
    assert b"Fraud or scam" in page and b"Data Analyst Intern" in page
    world["admin"].post("/admin/reports/1", data={"decision": "resolved", "note": "Listing removed"})
    world["admin"].post("/admin/internships/1/moderate", data={"action": "remove"})
    assert world["student"].get("/internships/1").status_code == 404
    with app.app_context():
        assert Report.query.one().status == "resolved"
        assert AuditLog.query.filter_by(action="moderate_internship").count() == 1
    assert world["student"].post("/report", data={"target_type": "x", "target_id": "1", "reason": "y"}).status_code == 400


def test_admin_deactivates_user(app, world):
    world["admin"].post("/admin/users/1/toggle")  # company user
    with app.app_context():
        assert db.session.get(User, 1).is_active_account is False
    r = login(make_client(app), "hr@acme.example")
    assert b"deactivated" in r.data
    assert b"Data Analyst Intern" not in make_client(app).get("/internships").data


def test_admin_cannot_deactivate_self(app, world):
    with app.app_context():
        admin_id = User.query.filter_by(role="admin").one().id
    assert b"cannot deactivate your own" in world["admin"].post(f"/admin/users/{admin_id}/toggle",
                                                                 follow_redirects=True).data


def test_data_export(world):
    world["student"].post("/student/apply/1", data={"cover_note": "Hello"})
    r = world["student"].get("/account/export")
    assert r.mimetype == "application/json"
    body = r.get_json()
    assert body["account"]["email"] == "asha@example.com" and body["applications"][0]["cover_note"] == "Hello"


def test_account_deletion_erases_everything(app, world):
    world["student"].post("/student/apply/1")
    world["student"].post("/applications/1/messages", data={"body": "hi"})
    bad = world["student"].post("/account/delete", data={"password": "nope"}, follow_redirects=True)
    assert b"not deleted" in bad.data
    world["student"].post("/account/delete", data={"password": "Passw0rd!"}, follow_redirects=True)
    with app.app_context():
        assert User.query.filter_by(email="asha@example.com").count() == 0
        assert Application.query.count() == 0
    import os
    assert os.listdir(app.config["UPLOAD_FOLDER"]) == []


def test_company_deletion_removes_listings(app, world):
    world["student"].post("/student/apply/1")
    world["company"].post("/account/delete", data={"password": "Passw0rd!"})
    with app.app_context():
        assert Application.query.count() == 0


def test_static_pages(client):
    assert client.get("/").status_code == 200
    assert b"Privacy notice" in client.get("/privacy").data
    assert client.get("/nope").status_code == 404
    assert client.get("/static/css/style.css").status_code == 200


def test_seed_demo(app):
    from internbridge.seed import seed
    with app.app_context():
        assert "loaded" in seed()
        assert "already" in seed()
    c = make_client(app)
    assert b"Backend Developer Intern" in c.get("/internships").data
