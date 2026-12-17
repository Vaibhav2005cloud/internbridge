import json
from datetime import date, timezone

from flask import (Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template,
                   request, url_for)
from flask_login import current_user, login_required, logout_user
from sqlalchemy import or_

from ..extensions import db, limiter
from ..models import (Application, Bookmark, IndustryProfile, Internship, Message, Notification, Report,
                      Role, User)
from ..services import audit, notify
from ..utils import MODES, REPORT_REASONS, SECTORS, clean, delete_resume, skill_match_percentage, to_int

bp = Blueprint("main", __name__)
api = Blueprint("api_v1", __name__, url_prefix="/api/v1")


def _visible_listings():
    return (Internship.query.join(IndustryProfile).join(User, IndustryProfile.user_id == User.id)
            .filter(Internship.status == "open", Internship.deadline >= date.today(),
                    User.is_active_account.is_(True)))


def _student_listing_context(listings):
    if not current_user.is_authenticated or current_user.role != Role.STUDENT:
        return set(), {}
    profile = current_user.student
    bookmarked = {
        row.internship_id for row in Bookmark.query.filter_by(student_id=profile.id).all()
    }
    matches = {
        listing.id: skill_match_percentage(profile.skill_list, listing.requirements)
        for listing in listings
    }
    return bookmarked, matches


def _filtered_listings(args):
    query = _visible_listings()
    keyword = clean(args.get("q"), 80)
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(Internship.title.ilike(like), Internship.description.ilike(like),
                                 Internship.requirements.ilike(like),
                                 IndustryProfile.company_name.ilike(like)))
    location = clean(args.get("location"), 80)
    if location:
        query = query.filter(Internship.location.ilike(f"%{location}%"))
    sector = args.get("sector", "")
    if sector in SECTORS:
        query = query.filter(IndustryProfile.sector == sector)
    if args.get("mode") in dict(MODES):
        query = query.filter(Internship.mode == args["mode"])
    min_weeks = to_int(args.get("min_weeks"), 1, 52)
    max_weeks = to_int(args.get("max_weeks"), 1, 52)
    if min_weeks:
        query = query.filter(Internship.duration_weeks >= min_weeks)
    if max_weeks:
        query = query.filter(Internship.duration_weeks <= max_weeks)
    if args.get("paid") == "yes":
        query = query.filter(Internship.stipend > 0)
    elif args.get("paid") == "no":
        query = query.filter(Internship.stipend == 0)
    order = {"deadline": Internship.deadline.asc(), "stipend": Internship.stipend.desc()}.get(
        args.get("sort"), Internship.created_at.desc())
    return query, order


def _serialize_internship(item):
    created_at = item.created_at.replace(tzinfo=timezone.utc)
    return {
        "id": item.id,
        "title": item.title,
        "company": {"name": item.company.company_name, "sector": item.company.sector},
        "description": item.description,
        "requirements": item.requirements,
        "location": item.location,
        "mode": item.mode,
        "duration_weeks": item.duration_weeks,
        "stipend": item.stipend,
        "openings": item.openings,
        "deadline": item.deadline.isoformat(),
        "created_at": created_at.isoformat().replace("+00:00", "Z"),
    }


@bp.route("/")
def index():
    latest = _visible_listings().order_by(Internship.created_at.desc()).limit(6).all()
    bookmark_ids, skill_matches = _student_listing_context(latest)
    stats = {"internships": _visible_listings().count(),
             "companies": IndustryProfile.query.count(),
             "students": User.query.filter_by(role=Role.STUDENT).count()}
    return render_template("index.html", latest=latest, stats=stats, sectors=SECTORS,
                           bookmark_ids=bookmark_ids, skill_matches=skill_matches)


@bp.route("/internships")
def internships():
    args = request.args
    query, order = _filtered_listings(args)
    page = to_int(args.get("page"), 1) or 1
    pagination = query.order_by(order).paginate(page=page, per_page=9, error_out=False)
    keep = {k: v for k, v in args.items() if k != "page" and v}
    bookmark_ids, skill_matches = _student_listing_context(pagination.items)
    return render_template("internships.html", pagination=pagination, sectors=SECTORS, modes=MODES,
                           keep=keep, args=args, bookmark_ids=bookmark_ids, skill_matches=skill_matches)


@bp.route("/health")
def health():
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError

    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.error("database health check failed")
        return jsonify({"status": "unhealthy", "dependency": "database"}), 503
    return jsonify({"status": "ok"}), 200


@api.route("/internships")
def api_internships():
    page = to_int(request.args.get("page", "1"), 1)
    per_page = to_int(request.args.get("per_page", "9"), 1, 50)
    if page is None or per_page is None:
        return jsonify({"error": "page must be positive and per_page must be between 1 and 50"}), 400
    query, order = _filtered_listings(request.args)
    pagination = query.order_by(order).paginate(page=page, per_page=per_page, error_out=False)
    return jsonify({
        "data": [_serialize_internship(item) for item in pagination.items],
        "pagination": {
            "page": pagination.page,
            "per_page": pagination.per_page,
            "total": pagination.total,
            "pages": pagination.pages,
            "has_next": pagination.has_next,
            "has_prev": pagination.has_prev,
        },
    })


@api.route("/internships/<int:internship_id>")
def api_internship_detail(internship_id):
    item = _visible_listings().filter(Internship.id == internship_id).first()
    if not item:
        return jsonify({"error": "Internship not found"}), 404
    return jsonify({"data": _serialize_internship(item)})


@bp.route("/internships/<int:internship_id>")
def internship_detail(internship_id):
    item = db.session.get(Internship, internship_id) or abort(404)
    owner = current_user.is_authenticated and current_user.role == Role.INDUSTRY \
        and current_user.industry.id == item.company_id
    admin = current_user.is_authenticated and current_user.role == Role.ADMIN
    if item.status == "removed" and not admin:
        abort(404)
    existing = None
    bookmarked = False
    match_percentage = None
    if current_user.is_authenticated and current_user.role == Role.STUDENT:
        existing = Application.query.filter_by(internship_id=item.id,
                                               student_id=current_user.student.id).first()
        bookmarked = Bookmark.query.filter_by(
            internship_id=item.id, student_id=current_user.student.id
        ).first() is not None
        match_percentage = skill_match_percentage(current_user.student.skill_list, item.requirements)
    return render_template("internship_detail.html", item=item, existing=existing, owner=owner,
                           reasons=REPORT_REASONS, bookmarked=bookmarked,
                           match_percentage=match_percentage)


@bp.route("/privacy")
def privacy():
    return render_template("privacy.html")


# ---- Notifications -------------------------------------------------------------------------
@bp.route("/notifications")
@login_required
def notifications():
    items = (Notification.query.filter_by(user_id=current_user.id)
             .order_by(Notification.created_at.desc()).limit(100).all())
    return render_template("notifications.html", items=items)


@bp.route("/notifications/read", methods=["POST"])
@login_required
def mark_notifications_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return redirect(request.referrer if request.referrer and request.referrer.startswith(request.host_url)
                    else url_for("main.notifications"))


# ---- In-app messaging ----------------------------------------------------------------------
def _thread_application(app_id):
    """Return the application if the current user is the candidate or the company; else 404."""
    a = db.session.get(Application, app_id) or abort(404)
    if current_user.role == Role.STUDENT and a.student.user_id == current_user.id:
        return a
    if current_user.role == Role.INDUSTRY and a.internship.company.user_id == current_user.id:
        return a
    abort(404)


@bp.route("/messages")
@login_required
def inbox():
    if current_user.role == Role.STUDENT:
        apps = Application.query.filter_by(student_id=current_user.student.id).all()
    elif current_user.role == Role.INDUSTRY:
        apps = (Application.query.join(Internship)
                .filter(Internship.company_id == current_user.industry.id).all())
    else:
        abort(403)
    threads = sorted(apps, key=lambda a: a.messages[-1].created_at if a.messages else a.created_at,
                     reverse=True)
    return render_template("messages/inbox.html", threads=threads)


@bp.route("/applications/<int:app_id>/messages", methods=["GET", "POST"])
@login_required
@limiter.limit("30 per hour", methods=["POST"])
def thread(app_id):
    a = _thread_application(app_id)
    if request.method == "POST":
        body = clean(request.form.get("body"), 2000)
        if not body:
            flash("Write a message before sending.", "error")
        else:
            db.session.add(Message(application_id=a.id, sender_id=current_user.id, body=body))
            recipient = a.internship.company.user if current_user.role == Role.STUDENT else a.student.user
            notify(recipient, f"New message about {a.internship.title} from {current_user.display_name}.",
                   url_for("main.thread", app_id=a.id), "New message on InternBridge")
            db.session.commit()
        return redirect(url_for("main.thread", app_id=a.id))
    return render_template("messages/thread.html", a=a)


# ---- Reporting -----------------------------------------------------------------------------
@bp.route("/report", methods=["POST"])
@login_required
def report():
    target_type, target_id = request.form.get("target_type"), to_int(request.form.get("target_id"), 1)
    reason = request.form.get("reason", "")
    if target_type not in ("internship", "user") or not target_id or reason not in REPORT_REASONS:
        abort(400)
    exists = db.session.get(Internship if target_type == "internship" else User, target_id)
    if not exists:
        abort(404)
    db.session.add(Report(reporter_id=current_user.id, target_type=target_type, target_id=target_id,
                          reason=reason, details=clean(request.form.get("details"), 1000)))
    audit("report", f"{target_type}={target_id}", current_user)
    db.session.commit()
    flash("Thanks. Our moderators will review your report.", "success")
    return redirect(request.referrer if request.referrer and request.referrer.startswith(request.host_url)
                    else url_for("main.index"))


# ---- Privacy rights (GDPR / CCPA style access and erasure) -----------------------------------
@bp.route("/account")
@login_required
def account():
    return render_template("account.html")


@bp.route("/account/export")
@login_required
def export_data():
    u = current_user
    data = {"account": {"email": u.email, "role": u.role, "created_at": u.created_at.isoformat(),
                        "consented_at": u.consented_at.isoformat() if u.consented_at else None}}
    if u.student:
        s = u.student
        data["profile"] = {"full_name": s.full_name, "phone": s.phone, "college": s.college,
                           "degree": s.degree, "graduation_year": s.graduation_year,
                           "location": s.location, "skills": s.skills, "bio": s.bio,
                           "resume_file_name": s.resume_original}
        data["applications"] = [{"internship": a.internship.title, "company": a.internship.company.company_name,
                                 "status": a.status, "cover_note": a.cover_note,
                                 "applied_at": a.created_at.isoformat()} for a in s.applications]
    if u.industry:
        c = u.industry
        data["profile"] = {"company_name": c.company_name, "sector": c.sector, "location": c.location,
                           "website": c.website, "description": c.description}
        data["internships"] = [{"title": i.title, "status": i.status, "deadline": i.deadline.isoformat(),
                                "applications_received": len(i.applications)} for i in c.internships]
    data["messages_sent"] = [{"application_id": m.application_id, "body": m.body,
                              "sent_at": m.created_at.isoformat()}
                             for m in Message.query.filter_by(sender_id=u.id).all()]
    audit("data_export", "", u)
    db.session.commit()
    return Response(json.dumps(data, indent=2), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=internbridge-my-data.json"})


@bp.route("/account/delete", methods=["POST"])
@login_required
def delete_account():
    if current_user.role == Role.ADMIN:
        abort(403)
    if not current_user.check_password(request.form.get("password", "")):
        flash("Password incorrect. Your account was not deleted.", "error")
        return redirect(url_for("main.account"))
    user = db.session.get(User, current_user.id)
    if user.student:
        delete_resume(user.student.resume_file)
    # Messages written by this user inside other people's threads, then reports and audit links.
    Message.query.filter_by(sender_id=user.id).delete()
    Report.query.filter_by(reporter_id=user.id).delete()
    from ..models import AuditLog
    AuditLog.query.filter_by(user_id=user.id).update({"user_id": None})
    db.session.add(AuditLog(action="account_deleted", detail=f"role={user.role}"))
    logout_user()
    db.session.delete(user)
    db.session.commit()
    flash("Your account and personal data have been deleted.", "info")
    return redirect(url_for("main.index"))
