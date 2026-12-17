from sqlalchemy import inspect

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
