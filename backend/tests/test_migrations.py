from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_migrations_have_a_single_head():
    """Two heads make `alembic upgrade head` fail, and the deploy runs it on start."""
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1


def test_migrations_pin_psycopg2_for_bare_postgres_urls(monkeypatch):
    """Render/Supabase hand out bare postgresql:// URLs. SQLAlchemy 2.1 maps those
    to psycopg 3, which is not installed, so alembic must use the normalised URL."""
    from pathlib import Path

    from app.core.config import settings

    monkeypatch.setattr(settings, "database_url_sync", "postgresql://u:p@db:5432/x")
    assert settings.sync_database_url.startswith("postgresql+psycopg2://")
    monkeypatch.setattr(settings, "database_url_sync", "postgres://u:p@db:5432/x")
    assert settings.sync_database_url.startswith("postgresql+psycopg2://")

    env_py = (Path(__file__).resolve().parents[1] / "alembic" / "env.py").read_text()
    assert "settings.sync_database_url" in env_py
