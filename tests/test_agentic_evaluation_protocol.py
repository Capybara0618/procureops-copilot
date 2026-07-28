from __future__ import annotations

import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

from app.services.evaluation.rag_benchmark import (
    AgenticRAGBenchmarkCase,
    score_agentic_rag_case,
)
from scripts import evaluate_agentic_rag


def _agentic_args(dataset, *, real_model: bool = False):
    return SimpleNamespace(
        suite="agentic",
        dataset=dataset,
        split="frozen_test",
        real_model=real_model,
        top_k=5,
        embedding_backend="sentence_transformer",
        embedding_model="BAAI/bge-small-zh-v1.5",
        embedding_revision="immutable-revision",
        embedding_dimensions=512,
        reranker_enabled=False,
        bm25_rrf_weight=1.0,
        semantic_rrf_weight=1.0,
    )


def _locked_manifest(dataset, *, model_mode: str = "deterministic_fallback"):
    return {
        "suite": "agentic",
        "dataset": {
            "sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
            "split": "frozen_test",
        },
        "corpus": {"items_sha256": "locked-corpus"},
        "evaluation_sources": [{"path": "agent.py", "sha256": "locked-source"}],
        "locked_configuration": {
            "model_mode": model_mode,
            "top_k": 5,
            "embedding_backend": "sentence_transformer",
            "embedding_model": "BAAI/bge-small-zh-v1.5",
            "embedding_model_revision": "immutable-revision",
            "embedding_dimensions": 512,
            "reranker_enabled": False,
            "fusion_policy": "document_rrf_v2",
            "routing_policy": "adaptive_investigation_v4",
            "rrf_k": 60,
            "rrf_weights": {"bm25": 1.0, "semantic": 1.0},
        },
    }


def test_agentic_sealed_cli_locks_execution_mode_without_pipeline(tmp_path):
    dataset = tmp_path / "agentic.jsonl"
    dataset.write_text('{"case_id":"sealed"}\n', encoding="utf-8")
    manifest = _locked_manifest(dataset)
    args = _agentic_args(dataset)

    evaluate_agentic_rag._assert_protocol_lock_complete(manifest, suite="agentic")
    evaluate_agentic_rag._assert_cli_matches_protocol(args, manifest)

    args.real_model = True
    with pytest.raises(ValueError, match="model_mode='real_model'"):
        evaluate_agentic_rag._assert_cli_matches_protocol(args, manifest)


def test_agentic_protocol_requires_source_corpus_and_mode_locks(tmp_path):
    dataset = tmp_path / "agentic.jsonl"
    dataset.write_text('{"case_id":"sealed"}\n', encoding="utf-8")
    manifest = _locked_manifest(dataset)
    manifest["evaluation_sources"] = []
    manifest["corpus"] = {}
    del manifest["locked_configuration"]["model_mode"]

    with pytest.raises(ValueError) as exc_info:
        evaluate_agentic_rag._assert_protocol_lock_complete(manifest, suite="agentic")

    message = str(exc_info.value)
    assert "corpus.items_sha256" in message
    assert "evaluation_sources" in message
    assert "locked_configuration.model_mode" in message


def test_parse_args_allows_agentic_sealed_run_with_default_pipeline_list(
    tmp_path,
    monkeypatch,
):
    dataset = tmp_path / "agentic.jsonl"
    dataset.write_text('{"case_id":"sealed"}\n', encoding="utf-8")
    manifest_path = tmp_path / "protocol.json"
    manifest_path.write_text(
        json.dumps(_locked_manifest(dataset), ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_rag.py",
            "--dataset",
            str(dataset),
            "--split",
            "frozen_test",
            "--database-url",
            "postgresql+psycopg://user:password@localhost/fresh",
            "--embedding-backend",
            "sentence_transformer",
            "--embedding-revision",
            "immutable-revision",
            "--protocol-manifest",
            str(manifest_path),
            "--sealed-run",
            "--output-dir",
            str(tmp_path / "new-output"),
        ],
    )

    args = evaluate_agentic_rag.parse_args()

    assert args.suite == "agentic"
    assert args.sealed_run is True


def test_agentic_runtime_protocol_locks_agent_and_retrieval_runtime(monkeypatch):
    knowledge = [{"title": "policy.md", "sha256": "corpus", "bytes": 10}]
    sources = [
        {"path": "app/services/agent/workflow.py", "sha256": "agent-source"},
        {"path": "app/services/retrieval/service.py", "sha256": "retrieval-source"},
    ]
    embedding = SimpleNamespace(
        runtime_info=lambda: {
            "requested_backend": "sentence_transformer",
            "requested_model": "BAAI/bge-small-zh-v1.5",
            "model_revision": "immutable-revision",
            "dimensions": 512,
        }
    )
    retrieval = SimpleNamespace(
        reranker=SimpleNamespace(enabled=False),
        fusion_policy_version="document_rrf_v2",
        routing_policy_version="adaptive_investigation_v4",
        rrf_k=60,
        rrf_weights={"bm25": 1.0, "semantic": 1.0},
    )
    app = SimpleNamespace(
        state=SimpleNamespace(
            container=SimpleNamespace(
                embedding_service=embedding,
                retrieval_service=retrieval,
            )
        )
    )
    manifest = {
        "corpus": {"items_sha256": evaluate_agentic_rag._manifest_sha256(knowledge)},
        "evaluation_sources": sources,
        "locked_configuration": {
            "model_mode": "deterministic_fallback",
            "embedding_backend": "sentence_transformer",
            "embedding_model": "BAAI/bge-small-zh-v1.5",
            "embedding_model_revision": "immutable-revision",
            "embedding_dimensions": 512,
            "reranker_enabled": False,
            "fusion_policy": "document_rrf_v2",
            "routing_policy": "adaptive_investigation_v4",
            "rrf_k": 60,
            "rrf_weights": {"bm25": 1.0, "semantic": 1.0},
        },
    }
    monkeypatch.setattr(evaluate_agentic_rag, "_knowledge_manifest", lambda: knowledge)
    monkeypatch.setattr(evaluate_agentic_rag, "_evaluation_source_manifest", lambda: sources)

    validation = evaluate_agentic_rag._assert_runtime_matches_protocol(
        app,
        manifest,
        model_mode="deterministic_fallback",
    )
    assert validation["status"] == "passed"

    retrieval.routing_policy_version = "changed"
    with pytest.raises(ValueError, match="routing_policy='changed'"):
        evaluate_agentic_rag._assert_runtime_matches_protocol(
            app,
            manifest,
            model_mode="deterministic_fallback",
        )


def test_agentic_aggregate_reports_control_cost_and_evidence_metrics():
    common = {
        "checks": {"tool_contract": True},
        "model_metrics": {"requests": 0, "total_tokens": 0},
        "elapsed_seconds": 1.0,
        "planning_source": "deterministic_fallback",
        "generation_source": "deterministic_fallback",
    }
    rows = [
        {
            **common,
            "passed": True,
            "tool_names": ["knowledge_search", "risk_check"],
            "tool_call_count": 2,
            "retrieval_history": [{}, {}],
            "retrieval_round_count": 2,
            "semantic_retrieval_round_count": 1,
            "plan_revision_count": 1,
            "evidence_ledger_summary": {"resolved": True, "complete": False},
            "evidence_groups": {
                "evidence_group_coverage": 1.0,
                "evidence_groups_complete": True,
            },
            "baseline": {
                "evidence_group_coverage": 0.5,
                "evidence_groups_complete": False,
            },
            "next_action": "clarify",
        },
        {
            **common,
            "passed": True,
            "tool_names": ["knowledge_search"],
            "tool_call_count": 1,
            "retrieval_history": [{}],
            "retrieval_round_count": 1,
            "semantic_retrieval_round_count": 0,
            "plan_revision_count": 0,
            "evidence_ledger_summary": {"resolved": True, "complete": True},
            "evidence_groups": {
                "evidence_group_coverage": 1.0,
                "evidence_groups_complete": True,
            },
            "baseline": {
                "evidence_group_coverage": 1.0,
                "evidence_groups_complete": True,
            },
            "next_action": "answer",
        },
    ]

    summary = evaluate_agentic_rag._aggregate_agentic_rows(rows)

    assert summary["pass_rate"] == 1.0
    assert summary["total_tool_calls"] == 3
    assert summary["average_tool_calls_per_case"] == 1.5
    assert summary["total_retrieval_rounds"] == 3
    assert summary["semantic_retrieval_rounds"] == 1
    assert summary["average_semantic_retrieval_rounds_per_case"] == 0.5
    assert summary["semantic_invocation_rate"] == pytest.approx(1 / 3, abs=0.0001)
    assert summary["replan_cases"] == 1
    assert summary["replan_rate"] == 0.5
    assert summary["resolved_evidence_rate"] == 1.0
    assert summary["complete_evidence_rate"] == 0.5
    assert summary["action_counts"] == {"clarify": 1, "answer": 1}
    natural = summary["single_pass_ablation"]["natural_cases_without_fault_injection"]
    assert natural["agentic_evidence_group_coverage"] == 1.0
    assert natural["single_pass_evidence_group_coverage"] == 0.75
    assert natural["coverage_delta"] == 0.25


def test_controlled_empty_retrieval_recovers_through_real_agent_loop(client):
    case = AgenticRAGBenchmarkCase(
        case_id="controlled-recovery",
        task_mode="procurement_fit_review",
        scenario_type="controlled_recovery",
        query="这个候选服务商的来源和基础准入材料是否足够？",
        retrieval_context={
            "project": {"name": "受控恢复测试", "category": "SaaS"},
            "supplier": {
                "vendor_name": "候选服务商",
                "service_model": "SaaS",
                "source_platform": "官网",
            },
            "risk_signals": ["需要核验主体与来源"],
            "missing_materials": [],
        },
        accepted_actions=("answer", "clarify"),
        required_tools=("inspect_supplier_profile", "search_knowledge"),
        forbidden_tools=("inspect_contract_changes", "compare_evidence"),
        evidence_title_groups=(("采购核心-供应商准入办法.md",),),
        minimum_citations=1,
        expect_replan=True,
        rationale="受控首轮空召回后必须修订并恢复证据",
        split="dev",
        difficulty="hard",
        source_basis=("采购核心-供应商准入办法.md",),
        control_fixture={"kind": "one_shot_empty_retrieval"},
    )

    row = evaluate_agentic_rag._run_agentic_case(
        client,
        admin_headers=evaluate_agentic_rag.common._login(client, "admin"),
        case=case,
        require_model_path=False,
        top_k=5,
    )

    assert row["plan_revision_count"] == 1
    assert row["revision_reasons"] == ["observation_evidence_gap"]
    assert row["retry_query_changed"] is True
    assert row["evidence_recovered_after_retry"] is True
    assert row["control_fixture"]["applied"] is True
    assert row["control_target"]["investigation_id"]
    assert row["control_target"]["revision_investigation_ids"] == [row["control_target"]["investigation_id"]]
    assert row["control_target"]["query_changed"] is True
    assert row["control_target"]["evidence_recovered"] is True
    assert row["retry_strategies"] == ["hybrid_rrf"]
    # The unit fixture intentionally runs SQLite without pgvector. The formal
    # sealed PostgreSQL run separately requires real semantic candidates.
    assert row["checks"]["single_gap_revision"] is True
    assert row["checks"]["adaptive_control"] is False


def test_v4_natural_case_scores_adaptive_execution_without_static_strategy_label():
    case = AgenticRAGBenchmarkCase(
        case_id="natural-compositional",
        task_mode="procurement_fit_review",
        scenario_type="natural_compositional",
        query="同时检查系统接入与数据处理边界",
        retrieval_context={"supplier": {"vendor_name": "示例供应商"}},
        accepted_actions=("answer",),
        required_tools=("search_knowledge",),
        forbidden_tools=("compare_evidence",),
        evidence_title_groups=(("系统制度.md",), ("数据制度.md",)),
        minimum_citations=2,
        expect_replan=False,
        rationale="按调查独立路由，不预先写死整条案例的首轮策略",
    )

    score = score_agentic_rag_case(
        case,
        next_action="answer",
        tool_names=["search_knowledge"],
        citation_titles=["系统制度.md", "数据制度.md"],
        plan_revision_count=0,
        planning_source="deterministic_fallback",
        selection_sources=["deterministic_fallback"],
        require_model_path=False,
        retrieval_strategies=["bm25_only", "hybrid_rrf"],
        semantic_candidate_counts=[0, 15],
    )

    assert score["checks"]["adaptive_control"] is True
    assert score["passed"] is True


def test_v4_controlled_recovery_is_tied_to_the_injected_investigation():
    case = AgenticRAGBenchmarkCase(
        case_id="controlled-target",
        task_mode="procurement_fit_review",
        scenario_type="controlled_recovery",
        query="核验单一来源依据",
        retrieval_context={"supplier": {"vendor_name": "示例供应商"}},
        accepted_actions=("answer",),
        required_tools=("search_knowledge",),
        forbidden_tools=("compare_evidence",),
        evidence_title_groups=(("单一来源制度.md",),),
        minimum_citations=1,
        expect_replan=True,
        rationale="受控缺口必须由同一个调查修订并恢复",
        control_fixture={"kind": "one_shot_empty_retrieval"},
    )

    common = {
        "next_action": "answer",
        "tool_names": ["search_knowledge"],
        "citation_titles": ["单一来源制度.md"],
        "plan_revision_count": 1,
        "planning_source": "deterministic_fallback",
        "selection_sources": ["deterministic_fallback"],
        "require_model_path": False,
        "retry_strategies": ["hybrid_rrf"],
        "retry_semantic_candidate_counts": [15],
        "retrieval_strategies": ["bm25_only", "hybrid_rrf"],
        "semantic_candidate_counts": [0, 15],
        "revision_reasons": ["observation_evidence_gap"],
        "control_fixture_applied": True,
        "control_investigation_id": "inv-2",
        "control_query_changed": True,
        "control_evidence_recovered": True,
        "control_retry_expected_evidence": True,
        "control_retry_strategies": ["hybrid_rrf"],
        "control_retry_semantic_candidate_counts": [15],
    }
    wrong_target = score_agentic_rag_case(
        case,
        revision_investigation_ids=["inv-3"],
        **common,
    )
    correct_target = score_agentic_rag_case(
        case,
        revision_investigation_ids=["inv-2"],
        **common,
    )

    assert wrong_target["checks"]["single_gap_revision"] is False
    assert wrong_target["passed"] is False
    assert correct_target["checks"]["single_gap_revision"] is True
    assert correct_target["passed"] is True
