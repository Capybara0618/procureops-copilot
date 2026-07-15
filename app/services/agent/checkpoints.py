from __future__ import annotations

from threading import Lock
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver


class AgentCheckpointStore:
    """Own the LangGraph checkpointer lifecycle without leaking DB handles into nodes."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url.strip()
        self._lock = Lock()
        self._ready = False
        self._pool = None
        self._backend = "memory"
        self._checkpointer: Any = InMemorySaver()

    @property
    def checkpointer(self):
        self.setup()
        return self._checkpointer

    def setup(self) -> None:
        if self._ready:
            return
        with self._lock:
            if self._ready:
                return
            if self.database_url.startswith(("postgresql://", "postgresql+psycopg://")):
                from langgraph.checkpoint.postgres import PostgresSaver
                from psycopg.rows import dict_row
                from psycopg_pool import ConnectionPool

                conninfo = self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
                self._pool = ConnectionPool(
                    conninfo,
                    min_size=1,
                    max_size=4,
                    open=False,
                    kwargs={
                        "autocommit": True,
                        "prepare_threshold": 0,
                        "row_factory": dict_row,
                    },
                )
                self._pool.open(wait=True)
                self._checkpointer = PostgresSaver(self._pool)
                self._checkpointer.setup()
                self._backend = "postgres"
            self._ready = True

    def config(self, thread_id: str) -> dict[str, dict[str, str]]:
        return {"configurable": {"thread_id": thread_id}}

    def list_history(self, thread_id: str, *, limit: int = 100) -> list[dict[str, object]]:
        config = self.config(thread_id)
        history: list[dict[str, object]] = []
        for item in self.checkpointer.list(config, limit=max(min(limit, 200), 1)):
            configurable = dict(item.config.get("configurable", {}))
            checkpoint = dict(item.checkpoint)
            metadata = dict(item.metadata or {})
            history.append(
                {
                    "checkpoint_id": str(configurable.get("checkpoint_id", checkpoint.get("id", ""))),
                    "created_at": checkpoint.get("ts"),
                    "step": int(metadata.get("step", -1)),
                    "source": str(metadata.get("source", "")),
                    "updated_channels": sorted(
                        str(channel) for channel in list(checkpoint.get("updated_channels") or [])
                    ),
                    "pending_write_count": len(item.pending_writes or []),
                }
            )
        return history

    def runtime_info(self) -> dict[str, object]:
        return {
            "backend": self._backend,
            "durable": self._backend == "postgres",
            "fault_recovery": self._backend == "postgres",
            "in_process_history": True,
            "thread_key": "trace_id",
        }

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
        self._ready = False
