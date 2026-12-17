"""Database models."""
from datetime import date, datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite stores naive datetimes)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Role:
    STUDENT = "student"
    INDUSTRY = "industry"
    ADMIN = "admin"


class Status:
    APPLIED = "applied"
    UNDER_REVIEW = "under_review"
    SHORTLISTED = "shortlisted"
    INTERVIEW = "interview"
    SELECTED = "selected"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"

    LABELS = {
        APPLIED: "Applied",
        UNDER_REVIEW: "Under review",
        SHORTLISTED: "Shortlisted",
        INTERVIEW: "Interview scheduled",
        SELECTED: "Selected",
        REJECTED: "Not selected",
        WITHDRAWN: "Withdrawn",
    }
    # Statuses an industry may set directly (interview is set by scheduling one).
    INDUSTRY_SETTABLE = (UNDER_REVIEW, SHORTLISTED, SELECTED, REJECTED)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    email_verified = db.Column(db.Boolean, nullable=False, default=False)
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime)
    failed_logins = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime)
    consented_at = db.Column(db.DateTime)

    student = db.relationship("StudentProfile", uselist=False, back_populates="user",
                              cascade="all, delete-orphan")
    industry = db.relationship("IndustryProfile", uselist=False, back_populates="user",
                               cascade="all, delete-orphan")
    notifications = db.relationship("Notification", cascade="all, delete-orphan")

    @property
    def is_active(self):  # Flask-Login hook
        return self.is_active_account

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def display_name(self) -> str:
        if self.student:
            return self.student.full_name
        if self.industry:
            return self.industry.company_name
        return "Administrator"


class StudentProfile(db.Model):
    __tablename__ = "student_profiles"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20), default="")
    college = db.Column(db.String(160), default="")
    degree = db.Column(db.String(120), default="")
    graduation_year = db.Column(db.Integer)
    location = db.Column(db.String(120), default="")
    skills = db.Column(db.String(400), default="")
    bio = db.Column(db.Text, default="")
    resume_file = db.Column(db.String(200))
    resume_original = db.Column(db.String(200))

    user = db.relationship("User", back_populates="student")
    applications = db.relationship("Application", back_populates="student",
                                   cascade="all, delete-orphan")
    bookmarks = db.relationship("Bookmark", back_populates="student",
                                cascade="all, delete-orphan")

    @property
    def skill_list(self):
        return [s.strip() for s in (self.skills or "").split(",") if s.strip()]

    @property
    def is_complete(self) -> bool:
        return all([self.full_name, self.college, self.degree, self.location, self.resume_file])

    @property
    def profile_completeness(self) -> int:
        fields = (self.full_name, self.college, self.degree, self.location, self.resume_file)
        return round(sum(bool(value) for value in fields) / len(fields) * 100)


class IndustryProfile(db.Model):
    __tablename__ = "industry_profiles"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    company_name = db.Column(db.String(160), nullable=False)
    sector = db.Column(db.String(80), default="")
    location = db.Column(db.String(120), default="")
    website = db.Column(db.String(200), default="")
    description = db.Column(db.Text, default="")
    logo_file = db.Column(db.String(200))

    user = db.relationship("User", back_populates="industry")
    internships = db.relationship("Internship", back_populates="company",
                                  cascade="all, delete-orphan")

    @property
    def is_complete(self) -> bool:
        return all([self.company_name, self.sector, self.location, self.description])


class Internship(db.Model):
    __tablename__ = "internships"
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("industry_profiles.id"), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=False)
    requirements = db.Column(db.Text, nullable=False)
    location = db.Column(db.String(120), nullable=False)
    mode = db.Column(db.String(20), nullable=False, default="onsite")  # onsite|remote|hybrid
    duration_weeks = db.Column(db.Integer, nullable=False)
    stipend = db.Column(db.Integer, nullable=False, default=0)  # monthly, INR; 0 = unpaid
    openings = db.Column(db.Integer, nullable=False, default=1)
    deadline = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="open")  # open|closed|removed
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    company = db.relationship("IndustryProfile", back_populates="internships")
    applications = db.relationship("Application", back_populates="internship",
                                   cascade="all, delete-orphan")
    bookmarks = db.relationship("Bookmark", back_populates="internship",
                                cascade="all, delete-orphan")

    @property
    def accepting(self) -> bool:
        return self.status == "open" and self.deadline >= date.today()


class Bookmark(db.Model):
    __tablename__ = "bookmarks"
    __table_args__ = (
        db.UniqueConstraint("student_id", "internship_id", name="uq_bookmark_student_internship"),
    )
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    internship_id = db.Column(db.Integer, db.ForeignKey("internships.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    student = db.relationship("StudentProfile", back_populates="bookmarks")
    internship = db.relationship("Internship", back_populates="bookmarks")


class Application(db.Model):
    __tablename__ = "applications"
    __table_args__ = (db.UniqueConstraint("internship_id", "student_id", name="uq_application"),)
    id = db.Column(db.Integer, primary_key=True)
    internship_id = db.Column(db.Integer, db.ForeignKey("internships.id"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    cover_note = db.Column(db.Text, default="")
    status = db.Column(db.String(20), nullable=False, default=Status.APPLIED)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    interview_at = db.Column(db.DateTime)
    interview_mode = db.Column(db.String(20))
    interview_where = db.Column(db.String(300))
    interview_note = db.Column(db.Text)

    internship = db.relationship("Internship", back_populates="applications")
    student = db.relationship("StudentProfile", back_populates="applications")
    messages = db.relationship("Message", cascade="all, delete-orphan",
                               order_by="Message.created_at")

    @property
    def status_label(self) -> str:
        return Status.LABELS.get(self.status, self.status)


class Message(db.Model):
    __tablename__ = "messages"
    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(db.Integer, db.ForeignKey("applications.id"), nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    sender = db.relationship("User")


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    message = db.Column(db.String(300), nullable=False)
    link = db.Column(db.String(200))
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class Report(db.Model):
    """A user-submitted report about an internship posting or another user."""
    __tablename__ = "reports"
    id = db.Column(db.Integer, primary_key=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    target_type = db.Column(db.String(20), nullable=False)  # internship|user
    target_id = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(60), nullable=False)
    details = db.Column(db.Text, default="")
    status = db.Column(db.String(20), nullable=False, default="open")  # open|resolved|dismissed
    resolution_note = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    reporter = db.relationship("User")


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(60), nullable=False, index=True)
    detail = db.Column(db.String(300), default="")
    ip = db.Column(db.String(45), default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    user = db.relationship("User")
