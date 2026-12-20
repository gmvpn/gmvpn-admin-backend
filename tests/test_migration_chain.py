from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


ROOT = Path(__file__).resolve().parents[1]


def test_alembic_has_one_linear_head_and_explicit_baseline():
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_heads() == ["0003_event_sent_at"]
    baseline = scripts.get_revision("0001_initial")
    auth_ingestion = scripts.get_revision("0002_auth_ingestion")
    current = scripts.get_revision("0003_event_sent_at")

    assert baseline.down_revision is None
    assert auth_ingestion.down_revision == "0001_initial"
    assert current.down_revision == "0002_auth_ingestion"


def test_migrations_do_not_use_metadata_create_all():
    versions = ROOT / "migrations" / "versions"
    source = "\n".join(path.read_text(encoding="utf-8") for path in versions.glob("*.py"))
    assert "metadata.create_all" not in source
    assert "Base.metadata.create_all" not in source
