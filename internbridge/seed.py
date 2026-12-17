"""Demo data for local evaluation. Every demo account uses the password Demo@12345."""
from datetime import date, timedelta

from .extensions import db
from .models import IndustryProfile, Internship, Role, StudentProfile, User, utcnow

DEMO_PASSWORD = "Demo@12345"

COMPANIES = [
    ("hr@nimbusworks.example", "Nimbus Works", "Information Technology", "Chennai", "https://nimbusworks.example",
     "Cloud engineering studio building analytics products for retailers."),
    ("careers@ferrolabs.example", "Ferro Labs", "Manufacturing", "Coimbatore", "https://ferrolabs.example",
     "Precision components manufacturer investing in sensor-driven quality control."),
    ("talent@greenvolt.example", "GreenVolt Energy", "Energy & Utilities", "Bengaluru", "https://greenvolt.example",
     "Solar and storage developer operating across South India."),
]
LISTINGS = [
    (0, "Backend Developer Intern", "Build and test REST services in Java and Spring Boot alongside our platform team.",
     "Core Java, SQL, Git. Knowledge of REST APIs is a plus.", "Chennai", "hybrid", 12, 15000, 2),
    (0, "Data Analyst Intern", "Create dashboards and SQL reports for retail clients.",
     "SQL, Excel, Python or Power BI.", "Chennai", "onsite", 8, 10000, 3),
    (0, "UI Engineering Intern", "Implement accessible, responsive interfaces in HTML, CSS and JavaScript.",
     "HTML, CSS, JavaScript. A portfolio link is welcome.", "Remote", "remote", 10, 0, 2),
    (1, "Industrial IoT Analytics Intern", "Analyse machine sensor streams to detect process drift.",
     "Python, pandas, basic statistics.", "Coimbatore", "onsite", 16, 12000, 2),
    (1, "Quality Engineering Intern", "Support SPC charting and root-cause investigations on the shop floor.",
     "Mechanical or production engineering background.", "Coimbatore", "onsite", 12, 8000, 1),
    (2, "Energy Data Science Intern", "Forecast generation output using weather and plant telemetry.",
     "Python, machine learning basics, time-series familiarity.", "Bengaluru", "hybrid", 14, 18000, 2),
    (2, "Operations Research Intern", "Model storage dispatch strategies and report findings to leadership.",
     "Linear programming, Python, strong written communication.", "Bengaluru", "onsite", 12, 0, 1),
]


def _user(email, role):
    user = User(email=email, role=role, email_verified=True, consented_at=utcnow())
    user.set_password(DEMO_PASSWORD)
    db.session.add(user)
    return user


def seed() -> str:
    if User.query.filter_by(email="admin@internbridge.example").first():
        return "Demo data already present."
    _user("admin@internbridge.example", Role.ADMIN)
    companies = []
    for email, name, sector, loc, site, desc in COMPANIES:
        u = _user(email, Role.INDUSTRY)
        u.industry = IndustryProfile(company_name=name, sector=sector, location=loc, website=site,
                                     description=desc)
        companies.append(u.industry)
    for i, (idx, title, desc, req, loc, mode, weeks, stipend, openings) in enumerate(LISTINGS):
        db.session.add(Internship(company=companies[idx], title=title, description=desc, requirements=req,
                                  location=loc, mode=mode, duration_weeks=weeks, stipend=stipend,
                                  openings=openings, deadline=date.today() + timedelta(days=20 + i * 5)))
    s = _user("student@internbridge.example", Role.STUDENT)
    s.student = StudentProfile(full_name="Demo Student", college="Sample Institute of Technology",
                               degree="B.Tech Artificial Intelligence and Data Science", graduation_year=2027,
                               location="Chennai", skills="Python, SQL, Java, Pandas")
    db.session.commit()
    return ("Demo data loaded. Accounts: admin@internbridge.example, student@internbridge.example, "
            "hr@nimbusworks.example (password Demo@12345). Upload a resume on the student profile to apply.")
