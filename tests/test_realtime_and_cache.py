from __future__ import annotations

from collections import OrderedDict
from queue import Empty

import pytest

from app.services.ingestion.service import IngestionService
from app.services.retrieval.embeddings import EmbeddingService
from app.services.retrieval.service import RetrievedChunk, RetrievalService


class _DummyVector(list):
    def tolist(self):
        return list(self)


class _DummyEmbeddingModel:
    def __init__(self) -> None:
        self.calls = 0
        self.encoded_texts: list[str] = []

    def encode(self, texts, **kwargs):
        self.calls += 1
        self.encoded_texts.extend(texts)
        return [_DummyVector([1.0, 0.0, 0.0])]


class _FakeReranker:
    model_name = "fake-reranker"

    def rerank(self, *, candidates, top_k, **kwargs):
        return candidates[:top_k], {
            "rerank_strategy": "fake",
            "rerank_input_count": len(candidates),
            "rerank_output_count": len(candidates[:top_k]),
            "cross_encoder_enabled": False,
            "cross_encoder_active": False,
        }


class _FakeRedisBackend:
    def __init__(self) -> None:
        self.storage: dict[str, dict[str, object]] = {}
        self._hits = 0
        self._misses = 0
        self._writes = 0

    @property
    def available(self) -> bool:
        return True

    def get_json(self, key: str):
        value = self.storage.get(key)
        if value is None:
            self._misses += 1
            return None
        self._hits += 1
        return value

    def set_json(self, key: str, payload: dict[str, object], ttl_seconds: float) -> bool:
        self.storage[key] = payload
        self._writes += 1
        return True

    def stats(self) -> dict[str, object]:
        return {
            "backend": "redis",
            "enabled": True,
            "available": True,
            "hits": self._hits,
            "misses": self._misses,
            "writes": self._writes,
            "last_error": "",
        }


class _VersionedKnowledgeRepository:
    def __init__(self) -> None:
        self.fingerprint = "knowledge-v1"

    def active_knowledge_fingerprint(self, db) -> str:
        del db
        return self.fingerprint


def test_embedding_service_reuses_cached_vectors():
    service = EmbeddingService(model_name="dummy")
    service._model = _DummyEmbeddingModel()

    first = service.embed_text("same text")
    second = service.embed_text("same text")

    assert first == second
    assert service._model.calls == 1
    assert service.cache_stats()["hits"] == 1


def test_bge_query_and_passage_follow_distinct_encoding_contracts():
    service = EmbeddingService(model_name="BAAI/bge-small-zh-v1.5")
    service._model = _DummyEmbeddingModel()

    service.embed_query("责任上限")
    service.embed_passage("合同标题\n责任限制\n责任上限为年度费用")

    assert service._model.encoded_texts == [
        f"{EmbeddingService.BGE_ZH_QUERY_INSTRUCTION}责任上限",
        "合同标题\n责任限制\n责任上限为年度费用",
    ]
    assert service.cache_stats()["misses"] == 2


def test_fallback_embedding_is_stable_across_service_instances():
    first = EmbeddingService(model_name="", fallback_dimensions=48).embed_text("供应商准入与安全评审")
    second = EmbeddingService(model_name="", fallback_dimensions=48).embed_text("供应商准入与安全评审")

    assert first == second


def test_required_sentence_transformer_backend_never_silently_falls_back(monkeypatch):
    service = EmbeddingService(
        backend="sentence_transformer",
        model_name="missing-model",
        fallback_dimensions=48,
    )
    monkeypatch.setattr(service, "_load_model", lambda: None)
    service._load_error = "model unavailable"

    with pytest.raises(RuntimeError, match="Required embedding backend"):
        service.embed_text("supplier review")

    runtime = service.runtime_info()
    assert runtime["requested_backend"] == "sentence_transformer"
    assert runtime["active_backend"] == "stable_hash"
    assert runtime["ready"] is False


def test_retrieval_service_reports_cache_hit():
    retrieval = RetrievalService.__new__(RetrievalService)
    retrieval.repository = _VersionedKnowledgeRepository()
    retrieval.embedding_service = EmbeddingService()
    retrieval.reranker = _FakeReranker()
    retrieval.bm25_k1 = 1.2
    retrieval.bm25_b = 0.75
    retrieval.rrf_k = 60
    retrieval.rrf_weights = {"bm25": 1.0, "semantic": 0.2}
    retrieval.cache_backend = None
    retrieval._local_embedding_cache = {}
    retrieval.retrieval_cache_ttl_seconds = 30.0
    retrieval.retrieval_cache_max_entries = 16
    retrieval._retrieval_cache = OrderedDict()
    retrieval._retrieval_cache_hits = 0
    retrieval._retrieval_cache_misses = 0
    retrieval._load_accessible_chunks = lambda db, user_role: []
    retrieval._filter_accessible_chunks_for_task = lambda records, **kwargs: records
    retrieval._bm25_retrieve = lambda **kwargs: [
        RetrievedChunk(
            chunk_id="c1",
            document_id="d1",
            document_title="采购核心-供应商准入办法.md",
            source_type="markdown",
            location="1",
            content="供应商需要主体信息。",
            heading="准入",
            score=1.0,
            score_breakdown={"bm25": 1.0},
        )
    ]
    retrieval._semantic_retrieve = lambda db, **kwargs: []
    retrieval._merge_candidates_rrf = lambda bm25_candidates, semantic_candidates: bm25_candidates

    database = object()
    first_chunks, first_debug = retrieval.retrieve(
        database,  # type: ignore[arg-type]
        query="供应商主体信息是否齐全",
        user_role="procurement",
        top_k=1,
        plan={"task_mode": "procurement_fit_review"},
    )
    second_chunks, second_debug = retrieval.retrieve(
        database,  # type: ignore[arg-type]
        query="供应商主体信息是否齐全",
        user_role="procurement",
        top_k=1,
        plan={"task_mode": "procurement_fit_review"},
    )

    assert first_chunks[0].document_title == second_chunks[0].document_title
    assert first_debug["cache"]["hit"] is False
    assert second_debug["cache"]["hit"] is True
    assert second_debug["cache"]["memory_hits"] >= 1

    retrieval.repository.fingerprint = "knowledge-v2"
    _, refreshed_debug = retrieval.retrieve(
        database,  # type: ignore[arg-type]
        query="供应商主体信息是否齐全",
        user_role="procurement",
        top_k=1,
        plan={"task_mode": "procurement_fit_review"},
    )
    assert refreshed_debug["cache"]["hit"] is False
    assert refreshed_debug["knowledge_fingerprint"] == "knowledge-v2"


def test_retry_does_not_reuse_first_pass_bm25_cache():
    retrieval = RetrievalService.__new__(RetrievalService)
    retrieval.embedding_service = EmbeddingService()
    retrieval.reranker = _FakeReranker()
    retrieval.bm25_k1 = 1.2
    retrieval.bm25_b = 0.75
    retrieval.rrf_k = 60
    retrieval.rrf_weights = {"bm25": 1.0, "semantic": 0.2}
    retrieval.cache_backend = None
    retrieval.retrieval_cache_ttl_seconds = 30.0
    retrieval.retrieval_cache_max_entries = 16
    retrieval._retrieval_cache = OrderedDict()
    retrieval._retrieval_cache_hits = 0
    retrieval._retrieval_cache_misses = 0
    retrieval._load_accessible_chunks = lambda db, user_role: []
    retrieval._filter_accessible_chunks_for_task = lambda records, **kwargs: records

    def bm25_candidates(**kwargs):
        del kwargs
        return [
            RetrievedChunk(
                chunk_id=f"b{index}",
                document_id=f"d{index}",
                document_title=f"采购制度-{index}.md",
                source_type="markdown",
                location="1",
                content="供应商准入制度证据。",
                heading="准入",
                score=score,
                score_breakdown={"bm25": score, "semantic": 0.0},
            )
            for index, score in enumerate((8.0, 3.0, 2.0), start=1)
        ]

    semantic_calls = 0

    def semantic_candidates(db, **kwargs):
        nonlocal semantic_calls
        del db, kwargs
        semantic_calls += 1
        return [
            RetrievedChunk(
                chunk_id="s1",
                document_id="sd1",
                document_title="采购语义补充制度.md",
                source_type="markdown",
                location="1",
                content="补充的语义证据。",
                heading="补充规则",
                score=0.86,
                score_breakdown={"bm25": 0.0, "semantic": 0.86},
            )
        ]

    retrieval._bm25_retrieve = bm25_candidates
    retrieval._semantic_retrieve = semantic_candidates

    _, first_debug = retrieval.retrieve(
        None,
        query="供应商是否满足准入要求",
        user_role="procurement",
        top_k=3,
        plan={"task_mode": "procurement_fit_review", "retry_round": 0},
    )
    _, retry_debug = retrieval.retrieve(
        None,
        query="供应商是否满足准入要求",
        user_role="procurement",
        top_k=3,
        plan={"task_mode": "procurement_fit_review", "retry_round": 1},
    )

    assert first_debug["strategy"] == "bm25_only"
    assert retry_debug["strategy"] == "hybrid_rrf"
    assert retry_debug["strategy_decision"]["reason"] == "agent_plan_revision"
    assert retry_debug["cache"]["hit"] is False
    assert semantic_calls == 1


def test_retrieval_service_can_use_redis_cache_backend():
    retrieval = RetrievalService.__new__(RetrievalService)
    retrieval.embedding_service = EmbeddingService()
    retrieval.reranker = _FakeReranker()
    retrieval.bm25_k1 = 1.2
    retrieval.bm25_b = 0.75
    retrieval.rrf_k = 60
    retrieval.rrf_weights = {"bm25": 1.0, "semantic": 0.2}
    retrieval.cache_backend = _FakeRedisBackend()
    retrieval._local_embedding_cache = {}
    retrieval.retrieval_cache_ttl_seconds = 30.0
    retrieval.retrieval_cache_max_entries = 16
    retrieval._retrieval_cache = OrderedDict()
    retrieval._retrieval_cache_hits = 0
    retrieval._retrieval_cache_misses = 0
    retrieval._load_accessible_chunks = lambda db, user_role: []
    retrieval._filter_accessible_chunks_for_task = lambda records, **kwargs: records
    retrieval._bm25_retrieve = lambda **kwargs: [
        RetrievedChunk(
            chunk_id="c1",
            document_id="d1",
            document_title="法务核心-合同审查红线指引.md",
            source_type="markdown",
            location="1",
            content="责任上限不得被明显弱化。",
            heading="红线",
            score=1.0,
            score_breakdown={"bm25": 1.0},
        )
    ]
    retrieval._semantic_retrieve = lambda db, **kwargs: []
    retrieval._merge_candidates_rrf = lambda bm25_candidates, semantic_candidates: bm25_candidates

    _, first_debug = retrieval.retrieve(
        None,
        query="责任上限被改成三个月服务费是否合理",
        user_role="legal",
        top_k=1,
        plan={"task_mode": "legal_contract_review"},
    )
    _, second_debug = retrieval.retrieve(
        None,
        query="责任上限被改成三个月服务费是否合理",
        user_role="legal",
        top_k=1,
        plan={"task_mode": "legal_contract_review"},
    )

    assert first_debug["cache"]["hit"] is False
    assert second_debug["cache"]["hit"] is True
    assert second_debug["cache"]["source"] == "redis"
    assert second_debug["cache"]["redis"]["hits"] >= 1


def test_ingestion_service_task_event_subscription_receives_progress():
    service = IngestionService.__new__(IngestionService)
    service._task_event_history = {}
    service._task_subscribers = {}
    from threading import Lock

    service._task_event_lock = Lock()
    subscriber = service.subscribe_task_events("task-1")

    service._publish_task_event(
        "task-1",
        event="task_progress",
        stage="embedding",
        message="正在生成向量：2/4。",
        task={"id": "task-1", "status": "indexing"},
        progress={"current": 2, "total": 4, "unit": "chunks"},
    )

    payload = subscriber.get(timeout=1.0)
    service.unsubscribe_task_events("task-1", subscriber)

    assert payload["stage"] == "embedding"
    assert payload["progress"]["current"] == 2
    with pytest.raises(Empty):
        subscriber.get_nowait()
