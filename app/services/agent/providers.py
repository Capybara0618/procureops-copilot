from __future__ import annotations

from typing import Protocol

from app.schemas.common import Citation
from app.services.retrieval.service import RetrievedChunk


class LLMProvider(Protocol):
    def route_task(
        self,
        *,
        query: str,
        task_mode_hint: str,
        retrieval_context: dict[str, object] | None = None,
    ) -> dict[str, object]: ...

    def build_retrieval_plan(
        self,
        query: str,
        task_mode: str,
        top_k: int,
        retrieval_context: dict[str, object] | None = None,
    ) -> dict[str, object]: ...

    def decompose_question(
        self,
        *,
        query: str,
        task_mode: str,
        retrieval_context: dict[str, object] | None = None,
    ) -> tuple[list[dict[str, object]], dict[str, object]]: ...

    def compose_answer(
        self,
        *,
        query: str,
        task_mode: str,
        citations: list[Citation],
        retrieved_chunks: list[RetrievedChunk],
        comparison_view: dict[str, object] | None,
        history: list[dict[str, str]],
        evidence_ledger: list[dict[str, object]] | None = None,
    ) -> tuple[str, float, str, dict[str, object]]: ...

    def verify_citations(self, answer: str, citations: list[Citation]) -> tuple[float, str, dict[str, object]]: ...

    def runtime_info(self) -> dict[str, object]: ...
