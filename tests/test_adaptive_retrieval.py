from app.services.retrieval.service import RetrievedChunk, RetrievalService
from app.services.retrieval.routing import is_keyword_list_query


def _chunk(score: float, *, index: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=str(index),
        document_id=str(index),
        document_title=f"document-{index}",
        source_type="md",
        location="section",
        content="evidence",
        heading="heading",
        score=score,
    )


def test_adaptive_retrieval_skips_semantic_for_decisive_lexical_match():
    strategy, reason = RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        bm25_candidates=[_chunk(8.0, index=1), _chunk(3.0, index=2), _chunk(2.0, index=3)],
        retry_round=0,
        top_k=5,
    )
    assert strategy == "bm25_only"
    assert reason == "high_confidence_lexical_match"


def test_procurement_keyword_list_uses_lexical_path_without_benchmark_labels():
    query = "生产 API 字段范围 读写权限 环境 缓存期限 可访问人员"
    assert is_keyword_list_query(query) is True
    assert is_keyword_list_query("生产 API 有写权限，采购应该如何审查？") is False

    strategy, reason = RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        query=query,
        bm25_candidates=[_chunk(4.0, index=1), _chunk(3.9, index=2), _chunk(3.8, index=3)],
        retry_round=0,
        top_k=5,
    )

    assert strategy == "bm25_only"
    assert reason == "keyword_list_lexical_query"


def test_corrective_retry_overrides_keyword_list_fast_path():
    strategy, reason = RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        query="生产 API 字段范围 读写权限 环境 缓存期限 可访问人员",
        bm25_candidates=[_chunk(4.0, index=1), _chunk(3.9, index=2), _chunk(3.8, index=3)],
        retry_round=1,
        top_k=5,
    )

    assert strategy == "hybrid_rrf"
    assert reason == "agent_plan_revision"


def test_adaptive_legal_retrieval_starts_lexical_and_reserves_hybrid_for_correction():
    strategy, reason = RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="legal_contract_review",
        bm25_candidates=[_chunk(9.0, index=1), _chunk(3.0, index=2), _chunk(2.0, index=3)],
        retry_round=0,
        top_k=3,
    )
    assert strategy == "bm25_only"
    assert reason == "legal_lexical_first_corrective_on_gap"

    retry_strategy, retry_reason = RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="legal_contract_review",
        bm25_candidates=[_chunk(9.0, index=1), _chunk(3.0, index=2), _chunk(2.0, index=3)],
        retry_round=1,
        top_k=3,
    )
    assert retry_strategy == "hybrid_rrf"
    assert retry_reason == "agent_plan_revision"


def test_adaptive_retrieval_uses_hybrid_for_ambiguous_or_retry_queries():
    ambiguous = [_chunk(4.2, index=1), _chunk(3.8, index=2), _chunk(3.0, index=3)]
    assert RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        bm25_candidates=ambiguous,
        retry_round=0,
        top_k=5,
    ) == ("hybrid_rrf", "ambiguous_lexical_ranking")
    assert RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        bm25_candidates=ambiguous,
        retry_round=1,
        top_k=5,
    ) == ("hybrid_rrf", "agent_plan_revision")


def test_specific_document_anchor_can_use_lexical_fast_path_in_shared_vocabulary_corpus():
    candidates = [_chunk(9.0, index=1), _chunk(3.0, index=2), _chunk(2.0, index=3)]
    candidates[0].document_title = "采购核心-软件续费与价格治理.md"

    assert RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        bm25_candidates=candidates,
        retry_round=0,
        top_k=3,
        specific_document_hints=["软件续费与价格治理"],
    ) == ("bm25_only", "specific_document_anchor")


def test_weak_specific_procurement_anchor_uses_hybrid_for_companion_evidence():
    candidates = [_chunk(4.0, index=1), _chunk(3.4, index=2), _chunk(3.2, index=3)]
    candidates[0].document_title = "采购核心-软件续费与价格治理.md"

    assert RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        bm25_candidates=candidates,
        retry_round=0,
        top_k=3,
        specific_document_hints=["软件续费与价格治理"],
    ) == ("hybrid_rrf", "specific_but_multi_document_scope")


def test_router_uses_normalized_not_absolute_bm25_confidence():
    low_scale = [_chunk(0.8, index=1), _chunk(0.3, index=2), _chunk(0.2, index=3)]
    high_scale = [_chunk(80.0, index=1), _chunk(30.0, index=2), _chunk(20.0, index=3)]

    low = RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        bm25_candidates=low_scale,
        retry_round=0,
        top_k=3,
    )
    high = RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="procurement_fit_review",
        bm25_candidates=high_scale,
        retry_round=0,
        top_k=3,
    )

    assert low == high == ("bm25_only", "high_confidence_lexical_match")


def test_semantic_only_candidate_can_enter_hybrid_shortlist():
    service = RetrievalService.__new__(RetrievalService)
    service.rrf_k = 60
    service.rrf_weights = {"bm25": 1.0, "semantic": 1.0}
    bm25 = [_chunk(9.0 - index, index=index) for index in range(1, 7)]
    semantic = [
        _chunk(0.95, index=1),
        _chunk(0.9, index=2),
        _chunk(0.88, index=99),
    ]

    merged = service._merge_candidates_rrf(bm25, semantic)
    shortlist = service._ensure_semantic_candidate_quota(
        merged,
        bm25_candidates=bm25,
        semantic_candidates=semantic,
        prefix_size=3,
        quota=1,
    )

    assert "99" in {chunk.chunk_id for chunk in shortlist[:3]}


def test_rrf_fuses_different_chunks_from_the_same_document_without_mutating_inputs():
    service = RetrievalService.__new__(RetrievalService)
    service.rrf_k = 60
    service.rrf_weights = {"bm25": 1.0, "semantic": 0.2}
    lexical = _chunk(9.0, index=1)
    semantic = _chunk(0.8, index=2)
    lexical.score_breakdown = {"bm25": 9.0, "semantic": 0.0}
    semantic.score_breakdown = {"bm25": 0.0, "semantic": 0.8}
    semantic.document_id = lexical.document_id
    semantic.document_title = lexical.document_title

    merged = service._merge_candidates_rrf([lexical], [semantic])

    assert len(merged) == 1
    assert merged[0].score_breakdown["bm25_rank"] == 1.0
    assert merged[0].score_breakdown["semantic_rank"] == 1.0
    assert merged[0].score_breakdown["semantic"] == 0.8
    assert lexical.score == 9.0
    assert semantic.score == 0.8


def test_procurement_hybrid_protects_four_lexical_documents_and_uses_one_discovery_slot():
    service = RetrievalService.__new__(RetrievalService)
    bm25 = [_chunk(10.0 - index, index=index) for index in range(1, 6)]
    semantic_only = _chunk(0.9, index=99)
    merged = [*bm25, semantic_only]

    selected = service._select_procurement_rrf_chunks(
        merged,
        bm25_candidates=bm25,
        semantic_candidates=[semantic_only],
        top_k=5,
        document_hints=[],
    )

    assert [chunk.document_id for chunk in selected[:4]] == ["1", "2", "3", "4"]
    assert selected[4].document_id == "99"


def test_explicit_retrieval_strategy_is_respected_for_ablation():
    assert RetrievalService._select_retrieval_strategy(
        requested="bm25_only",
        task_mode="legal_contract_review",
        bm25_candidates=[],
        retry_round=0,
        top_k=5,
    ) == ("bm25_only", "explicit_plan")


def test_corrective_retry_overrides_a_first_pass_ablation_strategy():
    assert RetrievalService._select_retrieval_strategy(
        requested="bm25_only",
        task_mode="procurement_fit_review",
        bm25_candidates=[],
        retry_round=1,
        top_k=5,
    ) == ("hybrid_rrf", "agent_plan_revision")
