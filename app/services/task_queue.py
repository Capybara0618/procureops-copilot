from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.services.ingestion.service import IngestionService


class TaskDispatcher(Protocol):
    def enqueue_indexing(self, task_id: str) -> str: ...

    def enqueue_project_artifact(self, task_id: str, project_id: str, artifact_id: str) -> str: ...

    def runtime_info(self) -> dict[str, object]: ...


@dataclass
class InlineTaskDispatcher:
    ingestion_service: IngestionService

    def enqueue_indexing(self, task_id: str) -> str:
        self.ingestion_service.run_indexing_task(task_id)
        return f"inline:{task_id}"

    def enqueue_project_artifact(self, task_id: str, project_id: str, artifact_id: str) -> str:
        self.ingestion_service.run_project_artifact_indexing_task(task_id, project_id, artifact_id)
        return f"inline:{task_id}"

    def runtime_info(self) -> dict[str, object]:
        return {"mode": "inline", "durable": False, "queue": ""}


class RedisTaskDispatcher:
    def __init__(self, *, redis_url: str, queue_name: str) -> None:
        if not redis_url.strip():
            raise ValueError("Redis task queue mode requires REDIS_URL.")
        from redis import Redis
        from rq import Queue

        self.redis_url = redis_url
        self.queue_name = queue_name
        self.connection = Redis.from_url(redis_url)
        self.queue = Queue(queue_name, connection=self.connection, default_timeout=1800)

    def enqueue_indexing(self, task_id: str) -> str:
        return self._enqueue(task_id=task_id)

    def enqueue_project_artifact(self, task_id: str, project_id: str, artifact_id: str) -> str:
        return self._enqueue(task_id=task_id, project_id=project_id, artifact_id=artifact_id)

    def _enqueue(self, *, task_id: str, project_id: str = "", artifact_id: str = "") -> str:
        from rq import Retry

        job = self.queue.enqueue(
            "app.workers.indexing.run_indexing_job",
            task_id,
            project_id,
            artifact_id,
            job_id=f"index-{task_id}",
            retry=Retry(max=3, interval=[10, 30, 60]),
            result_ttl=86400,
            failure_ttl=604800,
        )
        return job.id

    def runtime_info(self) -> dict[str, object]:
        try:
            self.connection.ping()
            available = True
            queued_jobs = self.queue.count
            error = ""
        except Exception as exc:
            available = False
            queued_jobs = -1
            error = type(exc).__name__
        return {
            "mode": "redis_rq",
            "durable": True,
            "queue": self.queue_name,
            "available": available,
            "queued_jobs": queued_jobs,
            "error": error,
        }


def build_task_dispatcher(
    *,
    mode: str,
    redis_url: str,
    queue_name: str,
    ingestion_service: IngestionService,
) -> TaskDispatcher:
    normalized = (mode or "inline").strip().lower()
    if normalized == "inline":
        return InlineTaskDispatcher(ingestion_service)
    if normalized in {"redis", "rq", "redis_rq"}:
        return RedisTaskDispatcher(redis_url=redis_url, queue_name=queue_name)
    raise ValueError(f"Unsupported task queue mode: {mode}")
