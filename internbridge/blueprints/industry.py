import csv
import io

from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template, request,
                   send_from_directory, url_for)
from flask_login import current_user

from ..extensions import db
from ..models import Application, IndustryProfile, Internship, Status
from ..services import audit, notify
from ..utils import (SECTORS, clean, delete_resume, parse_date, parse_datetime, role_required,
                     save_company_logo, to_int)

bp = Blueprint("industry", __name__, url_prefix="/industry")


def _own_internship(internship_id):
    item = db.session.get(Internship, internship_id)
    if not item or item.company_id != current_user.industry.id:
        abort(404)
    return item


def _own_application(app_id):
    item = db.session.get(Application, app_id)
    if not item or item.internship.company_id != current_user.industry.id:
        abort(404)
    return item


@bp.route("/dashboard")
@role_required("industry")
def dashboard():
    company = current_user.industry
    listings = (Internship.query.filter(Internship.company_id == company.id,
                                        Internship.status != "removed")
                .order_by(Internship.created_at.desc()).all())
    total_apps = sum(len(i.applications) for i in listings)
    return render_template("industry/dashboard.html", company=company, listings=listings,
                           total_apps=total_apps)


@bp.route("/profile", methods=["GET", "POST"])
@role_required("industry")
def profile():
    c = current_user.industry
    if request.method == "POST":
        name = clean(request.form.get("company_name"), 160)
        sector = request.form.get("sector", "")
        website = clean(request.form.get("website"), 200)
        errors = []
        if not name:
            errors.append("Company name is required.")
        if sector not in SECTORS:
            errors.append("Choose an industry sector.")
        if website and not website.lower().startswith(("http://", "https://")):
            errors.append("Website must start with http:// or https://.")
        upload = request.files.get("logo")
        new_logo = None
        if upload and upload.filename and not errors:
            try:
                new_logo = save_company_logo(upload)
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("industry/profile.html", c=c, sectors=SECTORS), 400
        old_logo = c.logo_file
        c.company_name, c.sector, c.website = name, sector, website
        c.location = clean(request.form.get("location"), 120)
        c.description = clean(request.form.get("description"), 3000)
        if new_logo:
            c.logo_file = new_logo
        audit("profile_update", "industry", current_user)
        db.session.commit()
        if new_logo and old_logo:
            delete_resume(old_logo)
        flash("Company profile saved.", "success")
        return redirect(url_for("industry.dashboard"))
    return render_template("industry/profile.html", c=c, sectors=SECTORS)


@bp.route("/company-logo/<int:company_id>")
def company_logo(company_id):
    company = db.session.get(IndustryProfile, company_id) or abort(404)
    if not company.logo_file:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], company.logo_file,
                               as_attachment=False)


def _read_listing_form(form):
    data = {
        "title": clean(form.get("title"), 160),
        "description": clean(form.get("description"), 5000),
        "requirements": clean(form.get("requirements"), 3000),
        "location": clean(form.get("location"), 120),
        "mode": form.get("mode", ""),
        "duration_weeks": to_int(form.get("duration_weeks"), 1, 52),
        "stipend": to_int(form.get("stipend") or 0, 0, 1000000),
        "openings": to_int(form.get("openings"), 1, 500),
        "deadline": parse_date(form.get("deadline")),
    }
    errors = []
    for key, label in (("title", "title"), ("description", "description"),
                       ("requirements", "requirements"), ("location", "location")):
        if not data[key]:
            errors.append(f"Enter the internship {label}.")
    if data["mode"] not in ("onsite", "remote", "hybrid"):
        errors.append("Choose a work mode.")
    if data["duration_weeks"] is None:
        errors.append("Duration must be between 1 and 52 weeks.")
    if data["stipend"] is None:
        errors.append("Stipend must be a non-negative number.")
    if data["openings"] is None:
        errors.append("Openings must be between 1 and 500.")
    if data["deadline"] is None:
        errors.append("Enter a valid application deadline.")
    return data, errors


@bp.route("/internships/new", methods=["GET", "POST"])
@role_required("industry")
def new_internship():
    if not current_user.industry.is_complete:
        flash("Complete your company profile before posting an internship.", "error")
        return redirect(url_for("industry.profile"))
    if request.method == "POST":
        data, errors = _read_listing_form(request.form)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("industry/internship_form.html", item=request.form, editing=False), 400
        item = Internship(company_id=current_user.industry.id, **data)
        db.session.add(item)
        audit("post_internship", data["title"], current_user)
        db.session.commit()
        flash("Internship published.", "success")
        return redirect(url_for("industry.dashboard"))
    return render_template("industry/internship_form.html", item={}, editing=False)


@bp.route("/internships/<int:internship_id>/edit", methods=["GET", "POST"])
@role_required("industry")
def edit_internship(internship_id):
    item = _own_internship(internship_id)
    if item.status == "removed":
        abort(404)
    if request.method == "POST":
        data, errors = _read_listing_form(request.form)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("industry/internship_form.html", item=request.form, editing=True,
                                   internship=item), 400
        for key, value in data.items():
            setattr(item, key, value)
        audit("edit_internship", str(item.id), current_user)
        db.session.commit()
        flash("Internship updated.", "success")
        return redirect(url_for("industry.dashboard"))
    values = {k: getattr(item, k) for k in ("title", "description", "requirements", "location", "mode",
                                            "duration_weeks", "stipend", "openings")}
    values["deadline"] = item.deadline.isoformat()
    return render_template("industry/internship_form.html", item=values, editing=True, internship=item)


@bp.route("/internships/<int:internship_id>/toggle", methods=["POST"])
@role_required("industry")
def toggle_internship(internship_id):
    item = _own_internship(internship_id)
    if item.status == "removed":
        abort(404)
    item.status = "closed" if item.status == "open" else "open"
    audit("toggle_internship", f"{item.id} -> {item.status}", current_user)
    db.session.commit()
    flash("Applications are now " + ("open." if item.status == "open" else "closed."), "info")
    return redirect(url_for("industry.dashboard"))


@bp.route("/internships/<int:internship_id>/applicants")
@role_required("industry")
def applicants(internship_id):
    item = _own_internship(internship_id)
    status = request.args.get("status", "")
    query = Application.query.filter_by(internship_id=item.id)
    if status in Status.LABELS:
        query = query.filter_by(status=status)
    page = to_int(request.args.get("page"), 1) or 1
    pagination = query.order_by(Application.created_at.desc()).paginate(
        page=page, per_page=current_app.config["APPLICANTS_PER_PAGE"], error_out=False
    )
    keep = {"status": status} if status else {}
    return render_template("industry/applicants.html", item=item, apps=pagination.items,
                           pagination=pagination, status=status, keep=keep)


@bp.route("/internships/<int:internship_id>/applicants.csv")
@role_required("industry")
def applicants_csv(internship_id):
    item = _own_internship(internship_id)
    applications = (Application.query.filter_by(internship_id=item.id)
                    .order_by(Application.created_at.desc()).all())
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Candidate", "E-mail", "Phone", "College", "Degree", "Graduation year",
                     "Location", "Skills", "Status", "Applied at", "Cover note"))
    for application in applications:
        student = application.student
        writer.writerow(tuple(_csv_safe(value) for value in (
            student.full_name, student.user.email, student.phone, student.college, student.degree,
            student.graduation_year, student.location, student.skills, application.status,
            application.created_at.isoformat(), application.cover_note,
        )))
    return Response(
        output.getvalue(), mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=applicants-{item.id}.csv"},
    )


def _csv_safe(value):
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


@bp.route("/applications/<int:app_id>", methods=["GET", "POST"])
@role_required("industry")
def application_detail(app_id):
    a = _own_application(app_id)
    if request.method == "POST":
        action = request.form.get("action")
        if a.status == Status.WITHDRAWN:
            flash("The candidate withdrew this application.", "error")
            return redirect(url_for("industry.application_detail", app_id=a.id))
        link = url_for("student.application_detail", app_id=a.id)
        title = a.internship.title
        company = current_user.industry.company_name
        if action == "status":
            new_status = request.form.get("status")
            if new_status not in Status.INDUSTRY_SETTABLE:
                abort(400)
            a.status = new_status
            notify(a.student.user,
                   f"{company} updated your application for {title}: {Status.LABELS[new_status]}.",
                   link, f"Application update: {title}")
            audit("application_status", f"{a.id} -> {new_status}", current_user)
            flash("Status updated and the candidate was notified.", "success")
        elif action == "interview":
            when = parse_datetime(request.form.get("interview_at"))
            mode = request.form.get("interview_mode")
            where = clean(request.form.get("interview_where"), 300)
            if not when or mode not in ("online", "in-person") or not where:
                flash("Enter the interview date and time, mode and meeting link or address.", "error")
                return redirect(url_for("industry.application_detail", app_id=a.id))
            a.status, a.interview_at, a.interview_mode, a.interview_where = Status.INTERVIEW, when, mode, where
            a.interview_note = clean(request.form.get("interview_note"), 1000)
            notify(a.student.user,
                   f"{company} invited you to an interview for {title} on {when:%d %b %Y at %H:%M}.",
                   link, f"Interview invitation: {title}")
            audit("schedule_interview", str(a.id), current_user)
            flash("Interview scheduled and the candidate was notified.", "success")
        else:
            abort(400)
        db.session.commit()
        return redirect(url_for("industry.application_detail", app_id=a.id))
    return render_template("industry/application.html", a=a, settable=Status.INDUSTRY_SETTABLE,
                           labels=Status.LABELS)


@bp.route("/applications/<int:app_id>/resume")
@role_required("industry")
def candidate_resume(app_id):
    a = _own_application(app_id)
    stored = a.student.resume_file
    if not stored:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], stored, as_attachment=True,
                               download_name=a.student.resume_original or "resume")
