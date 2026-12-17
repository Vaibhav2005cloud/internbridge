from sqlalchemy import inspect, text

from internbridge import create_app
from internbridge.config import TestConfig
from internbridge.extensions import db


def test_initial_migration_creates_database_schema(tmp_path):
    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'migration.db'}"

    app = create_app(MigrationConfig)
    with app.app_context():
        assert inspect(db.engine).get_table_names() == []

    result = app.test_cli_runner().invoke(args=["db", "upgrade"])
    assert result.exit_code == 0, result.output

    with app.app_context():
        assert {"users", "internships", "applications"} <= set(inspect(db.engine).get_table_names())
        db.engine.dispose()


def test_postgresql_database_urls_use_psycopg(monkeypatch):
    from internbridge.config import _database_uri

    monkeypatch.setenv("DATABASE_URL", "postgres://user@localhost/internbridge")
    assert _database_uri() == "postgresql+psycopg://user@localhost/internbridge"

    monkeypatch.setenv("DATABASE_URL", "postgresql://user@localhost/internbridge")
    assert _database_uri() == "postgresql+psycopg://user@localhost/internbridge"

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user@localhost/internbridge")
    assert _database_uri() == "postgresql+psycopg://user@localhost/internbridge"


def test_email_migration_preserves_existing_accounts_as_verified(tmp_path):
    class MigrationConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'existing.db'}"

    app = create_app(MigrationConfig)
    runner = app.test_cli_runner()
    initial = runner.invoke(args=["db", "upgrade", "224dc4285067"])
    assert initial.exit_code == 0, initial.output

    with app.app_context():
        db.session.execute(text(
            "INSERT INTO users (email, password_hash, role, is_active_account, created_at, failed_logins) "
            "VALUES (:email, :password_hash, :role, :active, CURRENT_TIMESTAMP, 0)"
        ), {"email": "existing-user@example.invalid", "password_hash": "hash",
            "role": "student", "active": True})
        db.session.commit()

    upgraded = runner.invoke(args=["db", "upgrade"])
    assert upgraded.exit_code == 0, upgraded.output
    with app.app_context():
        verified = db.session.execute(
            text("SELECT email_verified FROM users WHERE email = :email"),
            {"email": "existing-user@example.invalid"},
        ).scalar_one()
        assert verified == 1
        db.engine.dispose()
