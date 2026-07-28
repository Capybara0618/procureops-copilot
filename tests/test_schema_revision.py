from alembic.config import Config
from alembic.script import ScriptDirectory

from app.db.init_db import PROJECT_ROOT, expected_schema_revision


def test_runtime_schema_revision_tracks_the_single_alembic_head():
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))

    assert ScriptDirectory.from_config(config).get_heads() == [expected_schema_revision()]
