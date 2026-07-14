from __future__ import annotations

import argparse
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.core.config import build_settings
from app.db.init_db import prepare_legacy_schema
from app.db.session import create_session_factory


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Adopt an existing pre-Alembic ProcureOps demo database without deleting its data."
    )
    parser.add_argument("--yes", action="store_true", help="Confirm that a database backup has been created.")
    args = parser.parse_args()
    if not args.yes:
        parser.error("Create a backup first, then rerun with --yes.")

    settings = build_settings()
    session_factory = create_session_factory(settings)
    engine = session_factory.kw["bind"]
    tables = set(inspect(engine).get_table_names())
    if "alembic_version" in tables:
        raise SystemExit("Database is already managed by Alembic; run 'alembic upgrade head' instead.")
    if not tables.intersection({"procurement_projects", "documents", "chat_sessions"}):
        raise SystemExit("No legacy ProcureOps tables found; run 'alembic upgrade head' instead.")

    prepare_legacy_schema(session_factory, embedding_dimensions=settings.embedding_dimensions)
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    command.stamp(config, "head")
    engine.dispose()
    print("Legacy database adopted and stamped at the current Alembic head revision.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
