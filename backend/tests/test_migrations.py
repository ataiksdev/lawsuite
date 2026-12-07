from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_migrations_have_a_single_head():
    """Two heads make `alembic upgrade head` fail, and the deploy runs it on start."""
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
