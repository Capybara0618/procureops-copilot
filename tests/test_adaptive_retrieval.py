from app.services.retrieval.service import RetrievedChunk, RetrievalService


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


def test_adaptive_legal_retrieval_also_skips_semantic_for_decisive_lexical_match():
    strategy, reason = RetrievalService._select_retrieval_strategy(
        requested="adaptive",
        task_mode="legal_contract_review",
        bm25_candidates=[_chunk(9.0, index=1), _chunk(3.0, index=2), _chunk(2.0, index=3)],
        retry_round=0,
        top_k=3,
    )
    assert strategy == "bm25_only"
    assert reason == "high_confidence_lexical_match"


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


def test_explicit_retrieval_strategy_is_respected_for_ablation():
    assert RetrievalService._select_retrieval_strategy(
        requested="bm25_only",
        task_mode="legal_contract_review",
        bm25_candidates=[],
        retry_round=1,
        top_k=5,
    ) == ("bm25_only", "explicit_plan")
