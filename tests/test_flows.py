import csv
import io
from datetime import date, timedelta

from internbridge.extensions import db
from internbridge.models import Application, Bookmark, Internship, Message, Notification
from .conftest import PDF, complete_student, login, make_client, post_listing, register


def test_public_browse_and_filters(world, client):
    post_listing(world["company"], title="Remote UI Intern", mode="remote", stipend="0", duration_weeks="20",
                 location="Remote")
    assert b"Data Analyst Intern" in client.get("/internships").data
    r = client.get("/internships?mode=remote")
    assert b"Remote UI Intern" in r.data and b"Data Analyst Intern" not in r.data
    assert b"Remote UI Intern" not in client.get("/internships?paid=yes").data
    assert b"Remote UI Intern" in client.get("/internships?min_weeks=15").data
    assert b"Data Analyst Intern" in client.get("/internships?q=analyst&location=chen").data
    assert b"No internships match" in client.get("/internships?q=zzzz").data


def test_student_bookmarks_and_listing_skill_match(app, world):
    student = world["student"]
    listings = student.get("/internships")
    assert b"50% skills match" in listings.data
    detail = student.get("/internships/1")
    assert b"50% skills match" in detail.data and b"Save internship" in detail.data
    assert b"100%" in student.get("/student/dashboard").data

    saved = student.post("/student/bookmarks/1")
    assert saved.status_code == 302
    assert b"Remove bookmark" in student.get("/internships/1").data
    assert b"Data Analyst Intern" in student.get("/student/bookmarks").data
    with app.app_context():
        assert Bookmark.query.count() == 1

    removed = student.post("/student/bookmarks/1")
    assert removed.status_code == 302
    assert b"Save internship" in student.get("/internships/1").data
    with app.app_context():
        assert Bookmark.query.count() == 0

    assert student.post("/student/bookmarks/999").status_code == 404
    assert world["company"].get("/student/bookmarks").status_code == 403
    assert make_client(app).get("/student/bookmarks").status_code == 302


def test_bookmarks_require_csrf(app, world):
    app.config["WTF_CSRF_ENABLED"] = True
    assert world["student"].post("/student/bookmarks/1").status_code == 400


def test_skill_match_phrase_boundaries_and_empty_skills():
    from internbridge.utils import skill_match_percentage

    assert skill_match_percentage(["SQL", "Power BI", "C++"], "SQL, Excel, C++ or Power BI.") == 100
    assert skill_match_percentage(["Java"], "JavaScript") == 0
    assert skill_match_percentage([], "SQL") is None


def test_apply_and_track(app, world):
    student = world["student"]
    r = student.post("/student/apply/1", data={"cover_note": "Please consider me"}, follow_redirects=True)
    assert b"Application submitted" in r.data and b"Data Analyst Intern" in r.data
    again = student.post("/student/apply/1", follow_redirects=True)
    assert b"already applied" in again.data
    with app.app_context():
        assert Application.query.count() == 1
        assert Notification.query.filter(Notification.message.like("New application%")).count() == 1


def test_apply_requires_complete_profile(app):
    company, student = make_client(app), make_client(app)
    register(company, "industry", "h@x.example", "X Corp")
    from .conftest import complete_company
    complete_company(company)
    post_listing(company)
    register(student, "student", "s@x.example", "Sam")
    r = student.post("/student/apply/1", follow_redirects=True)
    assert b"Complete your profile" in r.data


def test_cannot_apply_after_deadline_or_close(app, world):
    with app.app_context():
        item = db.session.get(Internship, 1)
        item.deadline = date.today() - timedelta(days=1)
        db.session.commit()
    r = world["student"].post("/student/apply/1", follow_redirects=True)
    assert b"no longer accepting" in r.data
    assert b"Data Analyst Intern" not in make_client(app).get("/internships").data


def test_industry_review_status_and_interview(app, world):
    world["student"].post("/student/apply/1", data={"cover_note": "Hi"})
    company = world["company"]
    assert b"Asha Rao" in company.get("/industry/internships/1/applicants").data
    resume = company.get("/industry/applications/1/resume")
    assert resume.data.startswith(b"%PDF")
    resume.close()
    r = company.post("/industry/applications/1", data={"action": "status", "status": "shortlisted"},
                     follow_redirects=True)
    assert b"candidate was notified" in r.data
    r = company.post("/industry/applications/1", data={
        "action": "interview", "interview_at": "2030-01-15T10:30", "interview_mode": "online",
        "interview_where": "https://meet.example/abc"}, follow_redirects=True)
    assert b"Interview scheduled" in r.data
    page = world["student"].get("/student/applications/1").data
    assert b"Interview details" in page and b"meet.example" in page
    with app.app_context():
        assert Application.query.one().status == "interview"
        assert Notification.query.filter(Notification.message.like("%interview%")).count() == 1
    assert b"Interview scheduled" in world["student"].get("/student/dashboard").data
    # e-mail outbox receives the notification text
    with open(app.config["OUTBOX_FILE"], encoding="utf-8") as outbox:
        assert "Interview invitation" in outbox.read()


def test_applicants_csv_export_and_ownership(app, world):
    world["student"].post("/student/apply/1", data={"cover_note": "=1+1"})
    response = world["company"].get("/industry/internships/1/applicants.csv")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert "attachment;" in response.headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))
    assert rows[0][0:3] == ["Candidate", "E-mail", "Phone"]
    assert "'=1+1" in rows[1]

    other_company = make_client(app)
    register(other_company, "industry", "other-owner@example.invalid", "Employer")
    assert other_company.get("/industry/internships/1/applicants.csv").status_code == 404
    assert make_client(app).get("/industry/internships/1/applicants.csv").status_code == 302
    assert world["student"].get("/industry/internships/1/applicants.csv").status_code == 403


def test_applicant_list_is_paginated(app, world):
    app.config["APPLICANTS_PER_PAGE"] = 1
    world["student"].post("/student/apply/1")

    second_student = make_client(app)
    register(second_student, "student", "second-student@example.invalid", "Student")
    complete_student(second_student)
    second_student.post("/student/apply/1")

    first_page = world["company"].get("/industry/internships/1/applicants?status=applied")
    second_page = world["company"].get("/industry/internships/1/applicants?status=applied&page=2")
    assert first_page.status_code == second_page.status_code == 200
    assert b"Page 1 of 2" in first_page.data
    assert b"Page 2 of 2" in second_page.data
    assert first_page.data.count(b"<tbody>") == second_page.data.count(b"<tbody>") == 1


def test_company_logo_upload_signature_size_and_public_serving(app, world):
    png = b"\x89PNG\r\n\x1a\n" + b"test-image"
    profile = {
        "company_name": "Company", "sector": "Manufacturing", "location": "City",
        "website": "", "description": "Company description",
    }
    valid = world["company"].post(
        "/industry/profile",
        data={**profile, "logo": (io.BytesIO(png), "logo.png")},
        content_type="multipart/form-data",
    )
    assert valid.status_code == 302
    logo = make_client(app).get("/industry/company-logo/1")
    assert logo.status_code == 200
    assert logo.mimetype == "image/png" and logo.data == png
    logo.close()

    jpg = b"\xff\xd8\xff" + b"test-image"
    valid_jpg = world["company"].post(
        "/industry/profile",
        data={**profile, "logo": (io.BytesIO(jpg), "logo.jpg")},
        content_type="multipart/form-data",
    )
    assert valid_jpg.status_code == 302
    logo = make_client(app).get("/industry/company-logo/1")
    assert logo.status_code == 200
    assert logo.mimetype == "image/jpeg" and logo.data == jpg
    logo.close()

    invalid_signature = world["company"].post(
        "/industry/profile",
        data={**profile, "logo": (io.BytesIO(b"not an image"), "logo.png")},
        content_type="multipart/form-data",
    )
    invalid_extension = world["company"].post(
        "/industry/profile",
        data={**profile, "logo": (io.BytesIO(png), "logo.gif")},
        content_type="multipart/form-data",
    )
    too_large = world["company"].post(
        "/industry/profile",
        data={**profile, "logo": (io.BytesIO(png + b"x" * (1024 * 1024)), "large.png")},
        content_type="multipart/form-data",
    )
    assert invalid_signature.status_code == invalid_extension.status_code == too_large.status_code == 400
    assert b"valid PNG or JPG" in invalid_signature.data
    assert b"PNG or JPG" in invalid_extension.data
    assert b"no larger than 1 MB" in too_large.data
    assert make_client(app).get("/industry/company-logo/999").status_code == 404
    assert world["student"].post(
        "/industry/profile", data=profile
    ).status_code == 403


def test_invalid_interview_rejected(world):
    world["student"].post("/student/apply/1")
    r = world["company"].post("/industry/applications/1", data={"action": "interview"}, follow_redirects=True)
    assert b"Enter the interview date" in r.data


def test_companies_cannot_see_each_others_data(app, world):
    world["student"].post("/student/apply/1")
    other = make_client(app)
    register(other, "industry", "o@x.example", "Other Co")
    assert other.get("/industry/applications/1").status_code == 404
    assert other.get("/industry/applications/1/resume").status_code == 404
    assert other.get("/industry/internships/1/applicants").status_code == 404
    assert other.get("/applications/1/messages").status_code == 404


def test_withdraw_and_reapply(app, world):
    s = world["student"]
    s.post("/student/apply/1")
    assert b"Application withdrawn" in s.post("/student/applications/1/withdraw", follow_redirects=True).data
    assert b"Application submitted" in s.post("/student/apply/1", follow_redirects=True).data


def test_messaging(app, world):
    world["student"].post("/student/apply/1")
    world["student"].post("/applications/1/messages", data={"body": "Hello team"})
    world["company"].post("/applications/1/messages", data={"body": "Hello Asha"})
    assert b"Hello Asha" in world["student"].get("/applications/1/messages").data
    assert b"Asha Rao: Data Analyst Intern" in world["company"].get("/messages").data
    with app.app_context():
        assert Notification.query.filter(Notification.message.like("New message%")).count() == 2
    assert b"Write a message" in world["student"].post("/applications/1/messages", data={"body": " "},
                                                       follow_redirects=True).data


def test_messaging_is_rate_limited(app, world):
    world["student"].post("/student/apply/1")
    for index in range(30):
        response = world["student"].post(
            "/applications/1/messages", data={"body": f"Message {index}"}
        )
        assert response.status_code == 302
    limited = world["student"].post("/applications/1/messages", data={"body": "One too many"})
    assert limited.status_code == 429
    with app.app_context():
        assert Message.query.count() == 30


def test_resume_validation(app):
    c = make_client(app)
    register(c, "student", "s@x.example", "Sam")
    bad_ext = c.post("/student/profile", data={"full_name": "Sam", "resume": (io.BytesIO(b"x"), "a.exe")},
                     content_type="multipart/form-data")
    assert bad_ext.status_code == 400
    fake_pdf = c.post("/student/profile", data={"full_name": "Sam", "resume": (io.BytesIO(b"not a pdf"), "a.pdf")},
                      content_type="multipart/form-data")
    assert fake_pdf.status_code == 400 and b"valid PDF" in fake_pdf.data


def test_listing_validation_and_edit(app, world):
    r = post_listing(world["company"], duration_weeks="0", deadline="bad")
    assert b"Duration must be" in r.data and b"valid application deadline" in r.data
    assert b"value=\"Data Analyst Intern\"" in world["company"].get("/industry/internships/1/edit").data
    world["company"].post("/industry/internships/1/edit", data={
        "title": "Senior Analyst Intern", "description": "d", "requirements": "r", "location": "Pune",
        "mode": "remote", "duration_weeks": "6", "stipend": "0", "openings": "1",
        "deadline": (date.today() + timedelta(days=9)).isoformat()})
    assert b"Senior Analyst Intern" in make_client(app).get("/internships/1").data
    world["company"].post("/industry/internships/1/toggle")
    assert b"Senior Analyst Intern" not in make_client(app).get("/internships").data


def test_xss_is_escaped(app, world):
    post_listing(world["company"], title="<script>alert(1)</script>")
    page = make_client(app).get("/internships").data
    assert b"<script>alert(1)</script>" not in page and b"&lt;script&gt;" in page
