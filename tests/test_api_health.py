import io
import json
import logging

import pytest
from sqlalchemy.exc import SQLAlchemyError

from internbridge import JsonLogFormatter
from internbridge.extensions import db
from internbridge.models import User
from .conftest import make_client, post_listing


def test_health_endpoint_checks_database_and_returns_request_id(client):
    response = client.get("/health", headers={"X-Request-ID": "trace-123"})
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}
    assert response.headers["X-Request-ID"] == "trace-123"
    assert b"SECRET_KEY" not in response.data
    assert b"DATABASE_URL" not in response.data
    assert b"sqlite" not in response.data.lower()


def test_health_reports_database_failure(app, client, monkeypatch):
    def fail_query(*args, **kwargs):
        raise SQLAlchemyError("database unavailable")

    with app.app_context():
        monkeypatch.setattr(db.session, "execute", fail_query)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.get_json() == {"status": "unhealthy", "dependency": "database"}


def test_api_lists_filtered_paginated_public_listings(world, client):
    post_listing(world["company"], title="Remote Analyst", mode="remote")
    response = client.get("/api/v1/internships?mode=remote&per_page=1")
    assert response.status_code == 200
    body = response.get_json()
    assert body["pagination"] == {
        "page": 1, "per_page": 1, "total": 1, "pages": 1, "has_next": False, "has_prev": False,
    }
    assert body["data"][0]["title"] == "Remote Analyst"
    assert body["data"][0]["company"]["sector"] == "Manufacturing"
    assert b"Remote Analyst" in client.get("/internships?mode=remote").data


def test_api_filters_match_website_and_pagination(world, client):
    post_listing(world["company"], title="Remote Listing", location="Remote", mode="remote",
                 stipend="0", duration_weeks="12")
    filters = (
        "?q=Analyst", "?location=Chennai", "?sector=Manufacturing", "?mode=remote",
        "?min_weeks=12", "?max_weeks=8", "?paid=yes", "?paid=no", "?sort=deadline", "?sort=stipend",
    )
    for query in filters:
        api_response = client.get(f"/api/v1/internships{query}")
        html_response = client.get(f"/internships{query}")
        assert api_response.status_code == html_response.status_code == 200
        api_titles = [item["title"] for item in api_response.get_json()["data"]]
        assert all(title.encode() in html_response.data for title in api_titles)
        assert len(api_titles) == html_response.data.count(b'class="listing"')
        positions = [html_response.data.index(title.encode()) for title in api_titles]
        assert positions == sorted(positions)

    page_one = client.get("/api/v1/internships?per_page=1")
    page_two = client.get("/api/v1/internships?per_page=1&page=2")
    assert page_one.get_json()["pagination"]["total"] == 2
    assert page_one.get_json()["pagination"]["has_next"] is True
    assert page_two.get_json()["pagination"]["has_prev"] is True
    assert page_one.get_json()["data"][0]["id"] != page_two.get_json()["data"][0]["id"]
    expected_fields = {
        "id", "title", "company", "description", "requirements", "location", "mode",
        "duration_weeks", "stipend", "openings", "deadline", "created_at",
    }
    assert set(page_one.get_json()["data"][0]) == expected_fields
    assert set(page_one.get_json()["data"][0]["company"]) == {"name", "sector"}


def test_api_validates_pagination_and_hides_non_public_listing(world, client):
    assert client.get("/api/v1/internships?page=0").status_code == 400
    assert client.get("/api/v1/internships?per_page=51").status_code == 400
    assert client.get("/api/v1/internships?per_page=invalid").status_code == 400

    detail = client.get("/api/v1/internships/1")
    assert detail.status_code == 200
    assert detail.get_json()["data"]["id"] == 1
    assert client.get("/api/v1/internships/999").status_code == 404

    world["company"].post("/industry/internships/1/toggle")
    hidden = client.get("/api/v1/internships/1")
    assert hidden.status_code == 404
    assert hidden.get_json() == {"error": "Internship not found"}
    assert all(item["id"] != 1 for item in client.get("/api/v1/internships").get_json()["data"])


@pytest.mark.parametrize("state", ["removed", "closed", "expired", "deactivated"])
def test_api_detail_hides_unavailable_listings(app, world, client, state):
    from datetime import date, timedelta

    from internbridge.models import Internship

    with app.app_context():
        listing = db.session.get(Internship, 1)
        if state in ("removed", "closed"):
            listing.status = state
        elif state == "expired":
            listing.deadline = date.today() - timedelta(days=1)
        else:
            listing.company.user.is_active_account = False
        db.session.commit()
    assert client.get("/api/v1/internships/1").status_code == 404


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
@pytest.mark.parametrize("path", ["/api/v1/internships", "/api/v1/internships/1"])
def test_api_endpoints_reject_state_changing_methods(client, method, path):
    assert client.open(path, method=method).status_code == 405


def test_api_never_exposes_applicant_or_account_data(app, world):
    world["student"].post("/student/apply/1", data={"cover_note": "Private application note"})
    with app.app_context():
        student_email = User.query.filter_by(role="student").one().email
    client = make_client(app)
    for path in ("/api/v1/internships", "/api/v1/internships/1"):
        response = client.get(path)
        assert response.status_code == 200
        body = response.get_data(as_text=True).lower()
        assert student_email.lower() not in body
        assert "private application note" not in body
        payload = response.get_json()
        serialized = json.dumps(payload).lower()
        for field in ('"applicant"', '"email"', '"resume"', '"cover_note"', '"student"'):
            assert field not in serialized


def test_request_id_is_sanitized_and_logs_are_json(app, client):
    response = client.get("/health", headers={"X-Request-ID": "bad value"})
    request_id = response.headers["X-Request-ID"]
    assert request_id and request_id != "bad value"
    assert request_id.isalnum()

    record = logging.LogRecord("internbridge", logging.INFO, "", 0, "http_request", (), None)
    record.request_id = request_id
    record.method = "GET"
    record.route = "/health"
    record.status_code = 200
    record.duration_ms = 1.0
    formatted = JsonLogFormatter().format(record)
    payload = json.loads(formatted)
    assert payload["request_id"] == request_id
    assert payload["route"] == "/health"
    assert payload["status_code"] == 200
    assert app.logger.handlers[0].formatter.__class__ is JsonLogFormatter


def test_request_id_header_matches_the_json_log_for_each_response(app, client):
    output = io.StringIO()
    handler = app.logger.handlers[0]
    original_stream = handler.stream
    handler.setStream(output)
    try:
        responses = [
            client.get("/health", headers={"X-Request-ID": "trace-health"}),
            client.get("/api/v1/internships?page=0", headers={"X-Request-ID": "trace-invalid"}),
            client.get("/missing", headers={"X-Request-ID": "trace-not-found"}),
        ]
    finally:
        handler.setStream(original_stream)
    log_lines = [json.loads(line) for line in output.getvalue().splitlines()]
    assert len(log_lines) == len(responses)
    for response, log_line in zip(responses, log_lines):
        assert response.headers["X-Request-ID"] == log_line["request_id"]
        assert log_line["status_code"] == response.status_code


def test_csrf_rejection_before_request_setup_has_request_id_and_log(app):
    app.config["WTF_CSRF_ENABLED"] = True
    output = io.StringIO()
    handler = app.logger.handlers[0]
    original_stream = handler.stream
    handler.setStream(output)
    try:
        response = app.test_client().post("/login", data={"email": "invalid"})
    finally:
        handler.setStream(original_stream)
    log_line = json.loads(output.getvalue().strip())
    assert response.status_code == 400
    assert response.headers["X-Request-ID"] == log_line["request_id"]
    assert log_line["status_code"] == 400


def test_health_and_api_pages_are_read_only(client):
    for path in ("/health", "/api/v1/internships", "/api/v1/internships/1"):
        assert client.post(path).status_code == 405
