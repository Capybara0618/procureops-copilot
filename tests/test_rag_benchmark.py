from pathlib import Path

import pytest

from app.services.evaluation.rag_benchmark import (
    AgenticRAGBenchmarkCase,
    RetrievalBenchmarkCase,
    load_agentic_rag_benchmark,
    load_retrieval_benchmark,
    score_agentic_rag_case,
    score_retrieval_ranking,
)


ROOT = Path(__file__).resolve().parents[1]


def test_versioned_rag_datasets_load_and_cover_both_domains():
    retrieval_cases = load_retrieval_benchmark(ROOT / "data/evaluation/retrieval_benchmark_v2.jsonl")
    agentic_cases = load_agentic_rag_benchmark(ROOT / "data/evaluation/agentic_rag_benchmark_v1.jsonl")

    assert len(retrieval_cases) >= 20
    assert len(agentic_cases) >= 10
    assert {case.task_mode for case in retrieval_cases} == {
        "procurement_fit_review",
        "legal_contract_review",
    }
    assert {case.task_mode for case in agentic_cases} == {
        "procurement_fit_review",
        "legal_contract_review",
    }


def test_expanded_rag_datasets_are_balanced_and_have_frozen_splits():
    retrieval_cases = load_retrieval_benchmark(ROOT / "data/evaluation/retrieval_benchmark_v5.jsonl")
    agentic_cases = load_agentic_rag_benchmark(ROOT / "data/evaluation/agentic_rag_benchmark_v4.jsonl")

    assert len(retrieval_cases) == 180
    assert len(agentic_cases) == 90
    assert sum(case.split == "frozen_test" for case in retrieval_cases) == 40
    assert sum(case.split == "frozen_test" for case in agentic_cases) == 20
    assert sum(case.task_mode == "procurement_fit_review" for case in retrieval_cases) == 90
    assert sum(case.task_mode == "legal_contract_review" for case in retrieval_cases) == 90
    assert sum(case.task_mode == "procurement_fit_review" for case in agentic_cases) == 45
    assert sum(case.task_mode == "legal_contract_review" for case in agentic_cases) == 45
    assert len({case.query.strip().casefold() for case in retrieval_cases}) == len(retrieval_cases)
    assert len({case.query.strip().casefold() for case in agentic_cases}) == len(agentic_cases)
    assert all(case.source_basis for case in retrieval_cases + agentic_cases)
    assert {case.difficulty for case in retrieval_cases} == {"easy", "medium", "hard"}
    assert {case.difficulty for case in agentic_cases} == {"easy", "medium", "hard"}


def test_retrieval_score_uses_graded_relevance():
    case = RetrievalBenchmarkCase(
        case_id="r-1",
        task_mode="legal_contract_review",
        query_style="keyword",
        query="责任上限",
        relevant_documents={"标准模板.md": 3, "红线指引.md": 1},
        rationale="测试",
    )

    best = score_retrieval_ranking(case, ["标准模板.md", "红线指引.md"], top_k=2)
    reversed_ranking = score_retrieval_ranking(case, ["红线指引.md", "标准模板.md"], top_k=2)

    assert best["recall_at_2"] == 1.0
    assert best["reciprocal_rank"] == 1.0
    assert best["ndcg_at_2"] > reversed_ranking["ndcg_at_2"]


def test_agentic_score_checks_tools_evidence_replan_and_model_path():
    case = AgenticRAGBenchmarkCase(
        case_id="a-1",
        task_mode="legal_contract_review",
        scenario_type="redline",
        query="核验责任上限",
        retrieval_context={},
        accepted_actions=("answer",),
        required_tools=("search_knowledge", "inspect_contract_changes"),
        forbidden_tools=("inspect_supplier_profile",),
        evidence_title_groups=(("标准模板.md", "红线指引.md"),),
        minimum_citations=1,
        expect_replan=True,
        rationale="测试",
    )

    score = score_agentic_rag_case(
        case,
        next_action="answer",
        tool_names=["inspect_contract_changes", "search_knowledge"],
        citation_titles=["标准模板.md"],
        plan_revision_count=1,
        planning_source="model",
        selection_sources=["model", "model"],
        require_model_path=True,
    )

    assert score["passed"] is True
    assert all(score["checks"].values())


def test_agentic_model_path_accepts_auditable_generation_fallback():
    case = AgenticRAGBenchmarkCase(
        case_id="a-2",
        task_mode="legal_contract_review",
        scenario_type="redline",
        query="核验责任上限",
        retrieval_context={},
        accepted_actions=("answer",),
        required_tools=("search_knowledge",),
        forbidden_tools=(),
        evidence_title_groups=(),
        minimum_citations=1,
        expect_replan=None,
        rationale="测试",
    )

    score = score_agentic_rag_case(
        case,
        next_action="answer",
        tool_names=["search_knowledge"],
        citation_titles=["标准模板.md"],
        plan_revision_count=0,
        planning_source="model",
        selection_sources=["model"],
        require_model_path=True,
    )

    assert score["checks"]["model_path"] is True


def test_dataset_loader_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "invalid.jsonl"
    path.write_text(
        "\n".join(
            [
                '{"case_id":"dup","task_mode":"procurement_fit_review","query_style":"keyword",'
                '"query":"a","relevant_documents":{"a.md":3},"rationale":"a"}',
                '{"case_id":"dup","task_mode":"procurement_fit_review","query_style":"keyword",'
                '"query":"b","relevant_documents":{"b.md":3},"rationale":"b"}',
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate case_id"):
        load_retrieval_benchmark(path)
