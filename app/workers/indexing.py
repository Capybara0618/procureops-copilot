from __future__ import annotations

from app.core.config import get_settings
from app.core.factory import create_container
from app.db.init_db import init_db


def run_indexing_job(task_id: str, project_id: str = "", artifact_id: str = "") -> None:
    settings = get_settings()
    container = create_container(settings)
    engine = container.session_factory.kw["bind"]
    try:
        init_db(container.session_factory, embedding_dimensions=settings.embedding_dimensions)
        container.embedding_service.ensure_ready()
        if project_id and artifact_id:
            container.ingestion_service.run_project_artifact_indexing_task(
                task_id,
                project_id,
                artifact_id,
                raise_on_failure=True,
            )
        else:
            container.ingestion_service.run_indexing_task(task_id, raise_on_failure=True)
    finally:
        engine.dispose()
