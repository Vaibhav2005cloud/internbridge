from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..models import Application, AuditLog, Internship, Report, Role, User
from ..services import audit, notify
from ..utils import clean, role_required, to_int

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/")
@role_required("admin")
def dashboard():
    stats = {
        "students": User.query.filter_by(role=Role.STUDENT).count(),
        "companies": User.query.filter_by(role=Role.INDUSTRY).count(),
        "internships": Internship.query.filter_by(status="open").count(),
        "applications": Application.query.count(),
        "open_reports": Report.query.filter_by(status="open").count(),
    }
    recent = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(8).all()
    return render_template("admin/dashboard.html", stats=stats, recent=recent)


@bp.route("/users")
@role_required("admin")
def users():
    q, role = clean(request.args.get("q"), 80), request.args.get("role", "")
    query = User.query
    if q:
        query = query.filter(User.email.ilike(f"%{q}%"))
    if role in (Role.STUDENT, Role.INDUSTRY, Role.ADMIN):
        query = query.filter_by(role=role)
    page = to_int(request.args.get("page"), 1) or 1
    pagination = query.order_by(User.created_at.desc()).paginate(page=page, per_page=20, error_out=False)
    return render_template("admin/users.html", pagination=pagination, q=q, role=role)


@bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@role_required("admin")
def toggle_user(user_id):
    user = db.session.get(User, user_id) or abort(404)
    if user.id == current_user.id:
        flash("You cannot deactivate your own account.", "error")
    else:
        user.is_active_account = not user.is_active_account
        audit("user_active" if user.is_active_account else "user_deactivated", user.email, current_user)
        db.session.commit()
        flash(f"{user.email} is now {'active' if user.is_active_account else 'deactivated'}.", "success")
    return redirect(request.referrer or url_for("admin.users"))


@bp.route("/internships")
@role_required("admin")
def internships():
    status = request.args.get("status", "")
    query = Internship.query
    if status in ("open", "closed", "removed"):
        query = query.filter_by(status=status)
    items = query.order_by(Internship.created_at.desc()).limit(200).all()
    return render_template("admin/internships.html", items=items, status=status)


@bp.route("/internships/<int:internship_id>/moderate", methods=["POST"])
@role_required("admin")
def moderate_internship(internship_id):
    item = db.session.get(Internship, internship_id) or abort(404)
    if request.form.get("action") == "remove":
        item.status = "removed"
        notify(item.company.user, f"Your internship '{item.title}' was removed by a moderator.",
               None, "Internship removed")
    else:
        item.status = "closed"
    audit("moderate_internship", f"{item.id} -> {item.status}", current_user)
    db.session.commit()
    flash("Listing updated.", "success")
    return redirect(request.referrer or url_for("admin.internships"))


@bp.route("/reports")
@role_required("admin")
def reports():
    status = request.args.get("status", "open")
    query = Report.query
    if status in ("open", "resolved", "dismissed"):
        query = query.filter_by(status=status)
    items = query.order_by(Report.created_at.desc()).limit(200).all()
    rows = []
    for r in items:
        target = db.session.get(Internship if r.target_type == "internship" else User, r.target_id)
        label = (target.title if r.target_type == "internship" else target.email) if target else "(deleted)"
        rows.append((r, label))
    return render_template("admin/reports.html", rows=rows, status=status)


@bp.route("/reports/<int:report_id>", methods=["POST"])
@role_required("admin")
def resolve_report(report_id):
    r = db.session.get(Report, report_id) or abort(404)
    decision = request.form.get("decision")
    if decision not in ("resolved", "dismissed"):
        abort(400)
    r.status, r.resolution_note = decision, clean(request.form.get("note"), 1000)
    notify(r.reporter, f"Your report has been reviewed and marked {decision}.", None, "Report update")
    audit("report_" + decision, str(r.id), current_user)
    db.session.commit()
    flash("Report updated.", "success")
    return redirect(url_for("admin.reports"))


@bp.route("/activity")
@role_required("admin")
def activity():
    action = clean(request.args.get("action"), 60)
    query = AuditLog.query
    if action:
        query = query.filter(AuditLog.action == action)
    page = to_int(request.args.get("page"), 1) or 1
    pagination = query.order_by(AuditLog.created_at.desc()).paginate(page=page, per_page=30, error_out=False)
    return render_template("admin/activity.html", pagination=pagination, action=action)
