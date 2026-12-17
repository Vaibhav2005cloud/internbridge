# InternBridge: Project Report

## 1. Purpose
InternBridge is a web platform that connects students seeking internships with industries offering them.
It replaces scattered e-mail and spreadsheet processes with one place to publish openings, apply, review,
interview and communicate.

## 2. Requirements and where they are implemented

| Requirement | Implementation |
|---|---|
| Registration and authentication for students and industries | `blueprints/auth.py`; role chosen at sign-up; verified e-mail; signed password reset; hashed passwords; lockout; session cookie hardening |
| Student profile and resume upload | `blueprints/student.py` `profile`; `utils.save_resume` validates extension, size (2 MB) and file signature |
| Student saved internships and profile completeness | `student.bookmarks`, `student.toggle_bookmark`; profile completion is shown as a percentage of the required profile fields |
| Skill matching | `utils.skill_match_percentage`; reports the share of a student's listed skills mentioned as whole phrases in an internship's requirements |
| Search and browse internships | `blueprints/main.py` `internships`; paginated |
| Filters: location, industry, duration, other criteria | keyword, location, industry sector, work mode, min/max weeks, paid/unpaid, sort order |
| Apply directly | `student.apply`; requires complete profile, open listing and future deadline; one application per student per listing |
| Application dashboard and status notifications | `student.dashboard`, `student.application_detail`, in-app notifications and e-mail |
| Industry registration and profile | `blueprints/industry.py` `profile` |
| Post internships with description, requirements, deadlines | `new_internship`, `edit_internship`, `toggle_internship` |
| Review and selection process | `applicants`, `application_detail`: statuses Applied, Under review, Shortlisted, Interview scheduled, Selected, Not selected, Withdrawn |
| Employer applicant tools | `applicants` is paginated, `applicants_csv` exports the listing's applicants, and `profile` accepts PNG/JPG logos with signature and size checks |
| Contact candidates and schedule interviews | `application_detail` interview form notifies the candidate; per-application message thread |
| Admin panel with secure access | `blueprints/admin.py`, restricted by `role_required("admin")`; admin accounts are created only from the CLI |
| Admin analytics | `admin.analytics` shows weekly application counts and the highest-application industry sectors as accessible HTML progress bars |
| Health and JSON API | `/health` checks database connectivity; `/api/v1/internships` provides filtered, paginated list and detail JSON endpoints |
| Request tracing | Request IDs are returned in `X-Request-ID` and included in structured JSON request logs |
| Render production deployment | `render.yaml` provisions a Docker web service and private managed PostgreSQL; the container applies migrations before Gunicorn starts |
| Monitor activity, review reports, handle disputes | audit log (`/admin/activity`), report queue with resolution notes (`/admin/reports`), user deactivation, listing removal |
| E-mail notifications | `services.send_email` (SMTP in production; local outbox in development) |
| In-app messaging | `main.thread`, `main.inbox`; visible only to the two parties |
| Responsive, intuitive UI | custom CSS, mobile breakpoints, keyboard and reduced-motion support |
| Secure authentication and encryption | Werkzeug salted hashing; HTTPS via reverse proxy with `SESSION_COOKIE_SECURE=1` |
| GDPR / CCPA compliance | consent at registration, privacy notice, data export, account erasure, data minimisation, activity logs detached on deletion |

## 3. Architecture
A Flask application factory registers five blueprints (main, auth, student, industry, admin). SQLAlchemy models
sit behind a thin service layer for notifications, e-mail and audit logging. Templates are server-rendered
Jinja2 pages; there is no client-side JavaScript, which keeps the content-security policy strict
(`script-src 'self'`, no inline code).
Flask-Migrate manages schema changes through Alembic revisions. SQLite is the local default, and
PostgreSQL can be selected with `DATABASE_URL`; Docker Compose and the Render container apply pending
migrations before serving requests. On Render, `PORT`, `RENDER_EXTERNAL_URL`, and `RENDER` are
platform-provided; the Docker command binds Gunicorn to `PORT`, uses `WEB_CONCURRENCY` for its worker
count, and sends logs to container output.
`TRUSTED_PROXY_COUNT` controls Werkzeug `ProxyFix`, so forwarded client IPs, HTTPS, and hosts are used
only for the configured number of trusted proxies.

### Data model
- `User` (role: student, industry, admin) has one `StudentProfile` or one `IndustryProfile`.
- `IndustryProfile` has many `Internship`; `Internship` has many `Application`; `StudentProfile` has many `Application`.
- `Application` (unique per internship and student) has many `Message`.
- `Notification` belongs to a user. `Report` records user reports. `AuditLog` records activity.
- Deleting a user cascades to the profile, internships, applications, messages and notifications.

### Application status flow
Applied -> Under review -> Shortlisted -> Interview scheduled -> Selected or Not selected.
A student may withdraw at any time before a final decision and may re-apply while the listing is open.

## 4. Security controls
- Authentication: salted password hashes, password policy, lockout after 5 failures for 15 minutes, generic error messages, deactivated accounts cannot sign in.
- E-mail verification and password reset use purpose-specific signed links with expiry. E-mailed links use the configured canonical origin; reset and resend responses do not disclose whether an address is registered.
- Flask-Limiter applies per-IP limits to login, registration, verification resend, password reset and messaging. Use shared storage such as Redis for multi-worker deployments.
- Render production must configure SMTP. Without it, startup and attempted deliveries are logged and sign-up is disabled unless `DEMO_AUTO_VERIFY=1`; that setting is only for demos and must remain off for real users.
- `SESSION_COOKIE_SECURE=1` is required behind Render HTTPS. Render sets `TRUSTED_PROXY_COUNT=1`; local direct traffic defaults to `0`. `RATELIMIT_STORAGE_URI` defaults to `memory://`; use a protected Redis URL for shared production limits.
- Authorisation: every route checks role; every object lookup checks ownership (404 on foreign objects so existence is not leaked).
- CSRF tokens on all state-changing requests; logout is POST-only.
- Headers: Content-Security-Policy, X-Frame-Options, X-Content-Type-Options, Referrer-Policy.
- Input handling: server-side validation and length limits; Jinja auto-escaping; ORM parameterised queries.
- Uploads: allow-list of extensions, magic-byte check, random stored filename, size cap, downloads only through authorised routes as attachments.
- Open-redirect protection on the `next` parameter.

## 5. Testing
The 76 automated tests (`python -m pytest`) cover registration, e-mail verification and password reset, production
mail behavior, proxy-aware client IPs and HTTPS, rate limits, role and ownership boundaries, search filters,
database migrations, application workflows, messaging, bookmarks, skill matching, CSV export and pagination,
signature-checked logo uploads, weekly analytics, health checks, API privacy and filtering, request-ID logging,
report moderation, account deletion, XSS escaping, and CSRF.

## 6. Known limitations and future work
- E-mail is sent synchronously; a job queue (Celery or RQ) would suit high volume.
- Login also retains the per-account lockout; rate-limit storage is process-local by default, so multi-worker
  production deployments should configure a shared backend such as Redis.
- SQLite is the default; PostgreSQL is available for concurrent production load. Docker startup applies
  pending migrations before serving; run `flask --app wsgi db upgrade` manually only for maintenance workflows.
- Resume and logo files use the configured local `UPLOAD_FOLDER`. Render's default disk is temporary, so files are lost on restart or redeploy; attach a paid persistent disk mounted at `/data` to preserve them. A persistent disk is single-instance and incurs separate storage charges.
- Render's free web service sleeps after 15 minutes without inbound traffic and has temporary storage; Free Postgres has a 1 GB limit and expires after 30 days. Use paid plans for production. See [docs/DEPLOYMENT.md](DEPLOYMENT.md) for current limits, costs, setup, and environment-variable guidance.
