from __future__ import annotations

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue, SimpleWorker
from sqlalchemy import create_engine, text

from app.core.config import build_settings, get_settings
from app.main import create_app
from app.services.task_queue import RedisTaskDispatcher


DATABASE_URL = os.getenv("INTEGRATION_DATABASE_URL", "")
REDIS_URL = os.getenv("INTEGRATION_REDIS_URL", "")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL or not REDIS_URL,
    reason="PostgreSQL/Redis integration services are not configured.",
)


def test_pgvector_schema_hnsw_and_live_redis_retrieval(tmp_path):
    engine = create_engine(DATABASE_URL)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT extversion FROM pg_extension WHERE extname='vector'")).scalar_one()
        vector_type = connection.execute(
            text(
                """
                SELECT format_type(a.atttypid, a.atttypmod)
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                WHERE c.relname='chunks' AND a.attname='embedding_vector' AND NOT a.attisdropped
                """
            )
        ).scalar_one()
        assert vector_type == "vector(512)"
        assert (
            connection.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename='chunks' AND indexdef ILIKE '%hnsw%'")
            ).scalar_one()
            == "idx_chunks_embedding_vector_hnsw"
        )

    settings = build_settings(
        database_url=DATABASE_URL,
        redis_url=REDIS_URL,
        storage_dir=str(tmp_path / "uploads"),
        demo_mode=True,
        embedding_backend="stable_hash",
        embedding_model="",
        embedding_dimensions=512,
        reranker_enabled=False,
        reranker_prewarm=False,
    )
    with TestClient(create_app(settings)) as client:
        login = client.post("/auth/login", json={"username": "admin", "password": "admin"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['token']}"}
        upload = client.post(
            "/knowledge/upload",
            headers=headers,
            files={
                "file": (
                    "integration-policy.md",
                    "# Supplier review\n\nA supplier handling customer data requires a security review.",
                    "text/markdown",
                )
            },
            data={"allowed_roles": "admin,procurement", "tags": "integration"},
        )
        assert upload.status_code == 200, upload.text
        task = client.get(f"/knowledge/tasks/{upload.json()['task_id']}", headers=headers)
        assert task.json()["status"] == "indexed"

        with engine.connect() as connection:
            assert (
                connection.execute(text("SELECT count(*) FROM chunks WHERE embedding_vector IS NOT NULL")).scalar_one()
                >= 1
            )

        first = client.post(
            "/chat/query",
            headers=headers,
            json={
                "query": "What review is required when a supplier handles customer data?",
                "task_mode": "procurement_fit_review",
                "top_k": 3,
            },
        )
        second = client.post(
            "/chat/query",
            headers=headers,
            json={
                "query": "What review is required when a supplier handles customer data?",
                "task_mode": "procurement_fit_review",
                "top_k": 3,
            },
        )
        assert first.status_code == second.status_code == 200
        assert second.json()["debug_summary"]["retrieval"]["cache"]["source"] == "redis"


def test_rq_dispatcher_persists_indexing_job_in_redis():
    queue_name = f"procureops-integration-{uuid4().hex}"
    dispatcher = RedisTaskDispatcher(redis_url=REDIS_URL, queue_name=queue_name)
    job_id = dispatcher.enqueue_project_artifact("task-42", "project-7", "artifact-9")

    job = dispatcher.queue.fetch_job(job_id)
    assert job is not None
    assert job.func_name == "app.workers.indexing.run_indexing_job"
    assert job.args == ("task-42", "project-7", "artifact-9")
    assert job.retries_left == 3
    assert dispatcher.runtime_info()["available"] is True

    dispatcher.queue.remove(job_id)
    job.delete()


def test_upload_is_processed_by_separate_rq_worker(tmp_path, monkeypatch):
    queue_name = f"procureops-worker-{uuid4().hex}"
    storage_dir = tmp_path / "worker-uploads"
    settings = build_settings(
        database_url=DATABASE_URL,
        redis_url=REDIS_URL,
        task_queue_mode="redis_rq",
        task_queue_name=queue_name,
        storage_dir=str(storage_dir),
        demo_mode=True,
        embedding_backend="stable_hash",
        embedding_model="",
        embedding_dimensions=512,
        reranker_enabled=False,
        reranker_prewarm=False,
    )
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("REDIS_URL", REDIS_URL)
    monkeypatch.setenv("TASK_QUEUE_MODE", "redis_rq")
    monkeypatch.setenv("TASK_QUEUE_NAME", queue_name)
    monkeypatch.setenv("STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("EMBEDDING_BACKEND", "stable_hash")
    monkeypatch.setenv("EMBEDDING_MODEL", "")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "512")
    monkeypatch.setenv("RERANKER_ENABLED", "false")
    monkeypatch.setenv("RERANKER_PREWARM", "false")
    get_settings.cache_clear()

    connection = Redis.from_url(REDIS_URL)
    queue = Queue(queue_name, connection=connection)
    try:
        with TestClient(create_app(settings)) as client:
            login = client.post("/auth/login", json={"username": "admin", "password": "admin"})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            upload = client.post(
                "/knowledge/upload",
                headers=headers,
                files={"file": ("queued.md", "# Queue\n\nDurable worker proof.", "text/markdown")},
            )
            assert upload.status_code == 200, upload.text
            task_id = upload.json()["task_id"]
            before = client.get(f"/knowledge/tasks/{task_id}", headers=headers)
            assert before.json()["status"] == "uploaded"
            assert queue.count == 1

            worker = SimpleWorker([queue], connection=connection)
            assert worker.work(burst=True, max_jobs=1)

            after = client.get(f"/knowledge/tasks/{task_id}", headers=headers)
            assert after.json()["status"] == "indexed"
            assert after.json()["chunk_count"] >= 1
    finally:
        queue.empty()
        get_settings.cache_clear()
