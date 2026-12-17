from collections import Counter

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_from_directory, url_for
from flask_login import current_user

from ..extensions import db
from ..models import Application, Bookmark, Internship, Status, utcnow
from ..services import audit, notify
from ..utils import clean, delete_resume, role_required, save_resume, to_int

bp = Blueprint("student", __name__, url_prefix="/student")


@bp.route("/dashboard")
@role_required("student")
def dashboard():
    profile = current_user.student
    apps = (Application.query.filter_by(student_id=profile.id)
            .order_by(Application.updated_at.desc()).all())
    return render_template("student/dashboard.html", profile=profile, apps=apps,
                           counts=Counter(a.status for a in apps))


@bp.route("/bookmarks")
@role_required("student")
def bookmarks():
    items = (Internship.query.join(Bookmark).filter(Bookmark.student_id == current_user.student.id)
             .order_by(Bookmark.created_at.desc()).all())
    return render_template("student/bookmarks.html", items=items, profile=current_user.student)


@bp.route("/bookmarks/<int:internship_id>", methods=["POST"])
@role_required("student")
def toggle_bookmark(internship_id):
    profile = current_user.student
    saved = Bookmark.query.filter_by(student_id=profile.id, internship_id=internship_id).first()
    if saved:
        db.session.delete(saved)
        db.session.commit()
        flash("Internship removed from your bookmarks.", "info")
        return redirect(url_for("main.internship_detail", internship_id=internship_id))

    internship = db.session.get(Internship, internship_id)
    if (not internship or not internship.accepting
            or not internship.company.user.is_active_account):
        abort(404)
    db.session.add(Bookmark(student_id=profile.id, internship_id=internship.id))
    db.session.commit()
    flash("Internship saved to your bookmarks.", "success")
    return redirect(url_for("main.internship_detail", internship_id=internship.id))


@bp.route("/profile", methods=["GET", "POST"])
@role_required("student")
def profile():
    p = current_user.student
    if request.method == "POST":
        errors = []
        year = to_int(request.form.get("graduation_year"), 1990, 2100) if request.form.get("graduation_year") else None
        if request.form.get("graduation_year") and year is None:
            errors.append("Enter a valid graduation year.")
        full_name = clean(request.form.get("full_name"), 120)
        if not full_name:
            errors.append("Full name is required.")
        new_resume = None
        upload = request.files.get("resume")
        if upload and upload.filename:
            try:
                new_resume = save_resume(upload, current_user.id)
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("student/profile.html", p=p), 400
        p.full_name = full_name
        p.phone = clean(request.form.get("phone"), 20)
        p.college = clean(request.form.get("college"), 160)
        p.degree = clean(request.form.get("degree"), 120)
        p.graduation_year = year
        p.location = clean(request.form.get("location"), 120)
        p.skills = clean(request.form.get("skills"), 400)
        p.bio = clean(request.form.get("bio"), 2000)
        if new_resume:
            delete_resume(p.resume_file)
            p.resume_file, p.resume_original = new_resume
        audit("profile_update", "student", current_user)
        db.session.commit()
        flash("Profile saved.", "success")
        return redirect(url_for("student.profile"))
    return render_template("student/profile.html", p=p)


@bp.route("/resume")
@role_required("student")
def my_resume():
    p = current_user.student
    if not p.resume_file:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], p.resume_file,
                               as_attachment=True, download_name=p.resume_original or "resume")


@bp.route("/apply/<int:internship_id>", methods=["POST"])
@role_required("student")
def apply(internship_id):
    internship = db.session.get(Internship, internship_id) or abort(404)
    profile = current_user.student
    back = redirect(url_for("main.internship_detail", internship_id=internship.id))
    if not internship.accepting or not internship.company.user.is_active_account:
        flash("This internship is no longer accepting applications.", "error")
        return back
    if not profile.is_complete:
        flash("Complete your profile and upload a resume before applying.", "error")
        return redirect(url_for("student.profile"))
    existing = Application.query.filter_by(internship_id=internship.id, student_id=profile.id).first()
    note = clean(request.form.get("cover_note"), 2000)
    if existing and existing.status != Status.WITHDRAWN:
        flash("You have already applied to this internship.", "info")
        return back
    if existing:  # re-apply after withdrawing
        existing.status, existing.cover_note = Status.APPLIED, note
    else:
        db.session.add(Application(internship_id=internship.id, student_id=profile.id, cover_note=note))
    db.session.flush()
    target = existing or Application.query.filter_by(internship_id=internship.id, student_id=profile.id).first()
    notify(internship.company.user,
           f"New application from {profile.full_name} for {internship.title}.",
           url_for("industry.application_detail", app_id=target.id),
           "New internship application")
    audit("apply", f"internship={internship.id}", current_user)
    db.session.commit()
    flash("Application submitted. You can track it from your dashboard.", "success")
    return redirect(url_for("student.dashboard"))


@bp.route("/applications/<int:app_id>")
@role_required("student")
def application_detail(app_id):
    application = db.session.get(Application, app_id)
    if not application or application.student_id != current_user.student.id:
        abort(404)
    return render_template("student/application.html", a=application)


@bp.route("/applications/<int:app_id>/withdraw", methods=["POST"])
@role_required("student")
def withdraw(app_id):
    application = db.session.get(Application, app_id)
    if not application or application.student_id != current_user.student.id:
        abort(404)
    if application.status in (Status.SELECTED, Status.REJECTED, Status.WITHDRAWN):
        flash("This application can no longer be withdrawn.", "error")
    else:
        application.status = Status.WITHDRAWN
        notify(application.internship.company.user,
               f"{current_user.student.full_name} withdrew their application for {application.internship.title}.",
               url_for("industry.application_detail", app_id=application.id))
        audit("withdraw", f"application={application.id}", current_user)
        db.session.commit()
        flash("Application withdrawn.", "info")
    return redirect(url_for("student.dashboard"))
