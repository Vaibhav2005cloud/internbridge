# InternBridge

A web application that connects students looking for internships with industries that offer them.
Students build a profile, search and filter openings, and apply with a resume. Employers post internships,
review applicants, schedule interviews and message candidates. Administrators moderate the platform.

[![CI](https://github.com/Vaibhav2005cloud/internbridge/actions/workflows/ci.yml/badge.svg)](https://github.com/Vaibhav2005cloud/internbridge/actions)

## Features

| Area | What it does |
|------|--------------|
| Accounts | Separate student and employer registration, e-mail verification, signed password-reset links, salted password hashing, sign-in lockout after 5 failed attempts, 8-hour sessions |
| Students | Profile with completeness indicator and resume upload (PDF/DOC/DOCX, signature-checked), skill-match percentages, saved internships, search, filters (keyword, location, industry, work mode, duration, paid/unpaid), one-click apply, application dashboard, withdraw and re-apply |
| Employers | Company profile with signature-checked PNG/JPG logo (1 MB max), post/edit/close internships with requirements and deadlines, paginated applicant list with status filter, CSV applicant export, resume download, status updates, interview scheduling |
| Notifications | In-app notifications plus e-mail for new applications, status changes, interview invitations and messages (SMTP in production; local outbox for development) |
| Messaging | Private thread per application between the student and the employer |
| Admin panel | Platform statistics, weekly application and top-industry analytics, user search and (de)activation, listing moderation, report queue with resolution notes, searchable activity log |
| Privacy | Privacy notice, explicit consent at registration, JSON data export, permanent account deletion that also removes the stored resume |
| Security | CSRF protection on every form, proxy-aware client IPs, per-IP rate limits on authentication and messaging, CSP and other security headers, output escaping, role and ownership checks on every route, upload validation, safe redirects |
| API and operations | Database health check, JSON request-ID logging, read-only paginated JSON API at `/api/v1` |
| UX | Responsive layout, keyboard focus styles, skip link, reduced-motion support, no external fonts or CDNs |

## Tech stack

Python 3.10+, Flask 3, Flask-SQLAlchemy, Flask-Migrate, Flask-Login, Flask-WTF (CSRF), SQLite by default,
PostgreSQL via `DATABASE_URL`, Jinja2 templates, hand-written CSS, pytest, Gunicorn, Docker Compose,
optional Redis-backed rate limiting.

## Quick start

```bash
git clone https://github.com/Vaibhav2005cloud/internbridge.git
cd internbridge
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
flask --app wsgi db upgrade
flask --app wsgi seed-demo        # optional demo data
python run.py                     # http://127.0.0.1:5000
```

Demo accounts (password `Demo@12345`): `admin@internbridge.example`, `student@internbridge.example`,
`hr@nimbusworks.example`. The student needs a resume uploaded on the profile page before applying.

Create your own administrator:

```bash
flask --app wsgi create-admin
```

## Configuration

Environment variables (see `.env.example`): `SECRET_KEY`, `DATABASE_URL`, `SESSION_COOKIE_SECURE`,
`TRUSTED_PROXY_COUNT`, `DEMO_AUTO_VERIFY`, `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`,
`MAIL_PASSWORD`, `MAIL_USE_TLS`, `MAIL_SENDER`, `PUBLIC_BASE_URL`, `RATELIMIT_STORAGE_URI`,
`INSTANCE_DIR`, `UPLOAD_FOLDER`, `OUTBOX_FILE`, `PORT`, and `WEB_CONCURRENCY`. Render supplies
`RENDER`, `RENDER_EXTERNAL_URL`, `PORT`, and its recommended `WEB_CONCURRENCY` automatically.
If `SECRET_KEY` is not set, a random key is generated once and stored in
`instance/secret_key`, so sessions survive restarts.

New registrations must verify their e-mail before signing in. Verification links expire after 24 hours;
password-reset links expire after one hour. Set `PUBLIC_BASE_URL` to the canonical site origin; on
Render it defaults to the platform-provided `RENDER_EXTERNAL_URL`. Render requires an SMTP server for
real registration and password-reset mail. If `MAIL_SERVER` is missing, startup and delivery attempts
are logged; production registration is disabled unless demo auto-verification is enabled.

`DEMO_AUTO_VERIFY=1` marks newly registered accounts as verified and is for public demos only; keep it
at `0` for real users. It does not provide password-reset or notification e-mail delivery. Use
`SESSION_COOKIE_SECURE=1` over HTTPS. `TRUSTED_PROXY_COUNT=1` is set for Render so Flask uses the
forwarded HTTPS scheme, host, and client IP; use `0` for direct local development.
Login, registration, verification/reset requests and messaging are rate-limited per client IP.
The default `memory://` limiter storage is suitable for local development or a single Render instance.
For multiple workers or instances, install Redis and set a protected Redis URL through
`RATELIMIT_STORAGE_URI`.

SQLite is the default. PostgreSQL URLs using `postgres://`, `postgresql://` or
`postgresql+psycopg://` are supported through `DATABASE_URL`. Apply schema changes with
`flask --app wsgi db upgrade`; create new revisions with `flask --app wsgi db migrate`.
For an existing database created before migrations were introduced, run
`flask --app wsgi db stamp head` once only if its schema matches the initial revision; do not stamp an empty database.

## Running tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite has 76 automated tests covering authentication, e-mail verification and password reset, production
mail behavior, proxy-aware client IPs and HTTPS, rate limits, student bookmarks and skill matching, applicant
CSV export and pagination, company logo validation, authorization boundaries, search filters, database
migrations, the full application lifecycle, messaging, moderation, validation, XSS escaping, admin analytics,
health checks, API privacy and filtering, request-ID logging, CSRF, data export and account deletion.

## Deployment

```bash
copy .env.example .env       # Windows PowerShell: Copy-Item .env.example .env
# Set SECRET_KEY, PUBLIC_BASE_URL, and matching URL-safe PostgreSQL credentials in .env.
docker compose up --build
```

The Compose app applies migrations before starting. Serve behind an HTTPS reverse proxy and set
`SESSION_COOKIE_SECURE=1` when TLS is enabled. For a Render Docker service and managed PostgreSQL,
follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Render's default filesystem is temporary; use the
documented paid persistent-disk option to retain uploaded resumes and logos across redeploys.

## Project layout

```
internbridge/
  __init__.py        application factory, security headers, CLI commands
  config.py          configuration
  models.py          SQLAlchemy models
  services.py        notifications, e-mail, audit log
  utils.py           validation, access control, resume storage
  seed.py            demo data
  blueprints/        auth, student, industry, admin, main (public, messaging, privacy)
  templates/         Jinja2 templates
  static/css/        stylesheet
tests/               pytest suite
docs/                architecture and project report
```

More detail: [docs/PROJECT_REPORT.md](docs/PROJECT_REPORT.md).
API reference: [docs/API.md](docs/API.md).

## License

MIT. See [LICENSE](LICENSE).
