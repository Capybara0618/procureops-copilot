from __future__ import annotations

# ruff: noqa: E402 -- executable directly from the repository root.

import argparse
import json
import os
import platform
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from time import perf_counter

from fastapi.testclient import TestClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.evaluation.rag_benchmark import (
    AgenticRAGBenchmarkCase,
    load_agentic_rag_benchmark,
    score_agentic_rag_case,
)
from app.services.evaluation.statistics import percentile, rounded_interval, wilson_interval
from scripts import evaluate_rag as common


_knowledge_manifest = common._knowledge_manifest
_manifest_sha256 = common._manifest_sha256


AGENTIC_SOURCE_PATHS = (
    "app/api/routes/chat.py",
    "app/core/config.py",
    "app/core/factory.py",
    "app/db/init_db.py",
    "app/schemas/chat.py",
    "app/schemas/common.py",
    "app/schemas/trace.py",
    "app/services/agent/checkpoints.py",
    "app/services/agent/citation_verifier.py",
    "app/services/agent/domain_policy.py",
    "app/services/agent/evidence.py",
    "app/services/agent/llm.py",
    "app/services/agent/model_gateway.py",
    "app/services/agent/observation_policy.py",
    "app/services/agent/providers.py",
    "app/services/agent/service.py",
    "app/services/agent/tools.py",
    "app/services/agent/types.py",
    "app/services/agent/workflow.py",
    "app/services/evaluation/rag_benchmark.py",
    "app/services/evaluation/statistics.py",
    "app/services/ingestion/service.py",
    "app/services/retrieval/domain_policy.py",
    "app/services/retrieval/embeddings.py",
    "app/services/retrieval/query_rewriter.py",
    "app/services/retrieval/rerankers.py",
    "app/services/retrieval/routing.py",
    "app/services/retrieval/service.py",
    "app/services/retrieval/types.py",
    "scripts/evaluate_agentic_rag.py",
    "scripts/evaluate_rag.py",
    "scripts/validate_agentic_benchmark.py",
    "uv.lock",
)


def _evaluation_source_manifest() -> list[dict[str, object]]:
    return [
        {"path": relative_path, "sha256": common._sha256(PROJECT_ROOT / relative_path)}
        for relative_path in AGENTIC_SOURCE_PATHS
    ]


def _load_protocol_manifest(path: Path) -> dict[str, object]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("protocol manifest must be a JSON object")
    return manifest


def _assert_protocol_lock_complete(manifest: dict[str, object], *, suite: str = "agentic") -> None:
    if suite != "agentic":
        raise ValueError("the Agentic evaluator only accepts suite='agentic'")
    dataset_lock = dict(manifest.get("dataset", {}))
    corpus_lock = dict(manifest.get("corpus", {}))
    config_lock = dict(manifest.get("locked_configuration", {}))
    required_config_keys = {
        "model_mode",
        "top_k",
        "embedding_backend",
        "embedding_model",
        "embedding_model_revision",
        "embedding_dimensions",
        "reranker_enabled",
        "fusion_policy",
        "routing_policy",
        "rrf_k",
        "rrf_weights",
    }
    missing: list[str] = []
    if not dataset_lock.get("sha256"):
        missing.append("dataset.sha256")
    if not corpus_lock.get("items_sha256"):
        missing.append("corpus.items_sha256")
    if not manifest.get("evaluation_sources"):
        missing.append("evaluation_sources")
    missing.extend(f"locked_configuration.{key}" for key in sorted(required_config_keys) if key not in config_lock)
    if missing:
        raise ValueError("sealed protocol is missing locks:\n- " + "\n- ".join(missing))


def _assert_cli_matches_protocol(
    args: argparse.Namespace,
    manifest: dict[str, object],
) -> None:
    dataset_lock = dict(manifest.get("dataset", {}))
    config_lock = dict(manifest.get("locked_configuration", {}))
    errors: list[str] = []
    expected_suite = str(manifest.get("suite", "") or dataset_lock.get("suite", ""))

    if common._sha256(args.dataset) != str(dataset_lock.get("sha256", "")):
        errors.append("dataset SHA-256 does not match protocol manifest")
    if expected_suite and expected_suite != "agentic":
        errors.append(f"suite='agentic', expected {expected_suite!r}")
    expected_split = dataset_lock.get("split")
    if expected_split is not None and args.split != expected_split:
        errors.append(f"split={args.split!r}, expected {expected_split!r}")

    actual_model_mode = "real_model" if args.real_model else "deterministic_fallback"
    actual_values = {
        "model_mode": actual_model_mode,
        "top_k": args.top_k,
        "embedding_backend": args.embedding_backend,
        "embedding_model": args.embedding_model,
        "embedding_model_revision": args.embedding_revision,
        "embedding_dimensions": args.embedding_dimensions,
        "reranker_enabled": args.reranker_enabled,
        "rrf_weights": {
            "bm25": args.bm25_rrf_weight,
            "semantic": args.semantic_rrf_weight,
        },
    }
    for key, actual in actual_values.items():
        expected = config_lock.get(key)
        if expected is not None and actual != expected:
            errors.append(f"{key}={actual!r}, expected {expected!r}")
    if errors:
        raise ValueError("sealed protocol mismatch:\n- " + "\n- ".join(errors))


def _assert_runtime_matches_protocol(
    app,
    manifest: dict[str, object],
    *,
    model_mode: str,
) -> dict[str, object]:
    config_lock = dict(manifest.get("locked_configuration", {}))
    retrieval_service = app.state.container.retrieval_service
    embedding_runtime = app.state.container.embedding_service.runtime_info()
    runtime_values = {
        "model_mode": model_mode,
        "embedding_backend": embedding_runtime["requested_backend"],
        "embedding_model": embedding_runtime["requested_model"],
        "embedding_model_revision": embedding_runtime["model_revision"],
        "embedding_dimensions": embedding_runtime["dimensions"],
        "reranker_enabled": retrieval_service.reranker.enabled,
        "fusion_policy": retrieval_service.fusion_policy_version,
        "routing_policy": retrieval_service.routing_policy_version,
        "rrf_k": retrieval_service.rrf_k,
        "rrf_weights": dict(retrieval_service.rrf_weights),
    }
    errors = [
        f"{key}={actual!r}, expected {config_lock[key]!r}"
        for key, actual in runtime_values.items()
        if key in config_lock and actual != config_lock[key]
    ]

    knowledge_manifest = _knowledge_manifest()
    actual_corpus_hash = _manifest_sha256(knowledge_manifest)
    expected_corpus_hash = str(dict(manifest.get("corpus", {})).get("items_sha256", ""))
    if expected_corpus_hash and actual_corpus_hash != expected_corpus_hash:
        errors.append("knowledge corpus manifest does not match protocol manifest")

    source_manifest = _evaluation_source_manifest()
    expected_sources = list(manifest.get("evaluation_sources", []))
    if expected_sources and source_manifest != expected_sources:
        errors.append("Agentic evaluation source files do not match protocol manifest")
    if errors:
        raise ValueError("sealed runtime protocol mismatch:\n- " + "\n- ".join(errors))
    return {
        "status": "passed",
        "corpus_manifest_sha256": actual_corpus_hash,
        "evaluation_source_manifest_sha256": _manifest_sha256(source_manifest),
        "model_mode": model_mode,
    }


def _evidence_group_metrics(
    evidence_title_groups: tuple[tuple[str, ...], ...],
    returned_titles: list[str],
) -> dict[str, object]:
    returned = set(returned_titles)
    hit_count = sum(bool(set(group) & returned) for group in evidence_title_groups)
    total = len(evidence_title_groups)
    return {
        "evidence_group_hits": hit_count,
        "evidence_group_count": total,
        "evidence_group_coverage": round(hit_count / total, 4) if total else 1.0,
        "evidence_groups_complete": hit_count == total,
    }


def _run_single_pass_baseline(
    app,
    *,
    case: AgenticRAGBenchmarkCase,
    top_k: int,
) -> dict[str, object]:
    """Run a fair non-Agentic baseline: one Adaptive retrieval over the same input."""
    container = app.state.container
    plan = container.agent_service.llm_client.build_retrieval_plan(
        case.query,
        case.task_mode,
        top_k,
        retrieval_context=case.retrieval_context,
        use_model=False,
    )
    plan["retrieval_strategy"] = "adaptive"
    plan["retry_round"] = 0
    user_role = "legal" if case.task_mode == "legal_contract_review" else "procurement"
    db = container.session_factory()
    try:
        chunks, debug = container.retrieval_service.retrieve(
            db,
            query=case.query,
            user_role=user_role,
            top_k=top_k,
            plan=plan,
        )
    finally:
        db.close()
    returned_titles = list(dict.fromkeys(chunk.document_title for chunk in chunks))
    return {
        "name": "single_pass_adaptive_rag",
        "top_k": top_k,
        "returned_titles": returned_titles,
        "selected_strategy": str(debug.get("strategy", "")),
        "semantic_candidate_count": int(debug.get("semantic_candidate_count", 0) or 0),
        "latency_ms": float(dict(debug.get("latency_ms", {})).get("total_ms", 0.0) or 0.0),
        **_evidence_group_metrics(case.evidence_title_groups, returned_titles),
    }


def _run_agentic_case(
    client: TestClient,
    *,
    admin_headers: dict[str, str],
    case: AgenticRAGBenchmarkCase,
    require_model_path: bool,
    top_k: int,
) -> dict[str, object]:
    app = client.app
    baseline = _run_single_pass_baseline(app, case=case, top_k=top_k)
    retrieval_service = app.state.container.retrieval_service
    control_state = {
        "applied": False,
        "investigation_id": "",
        "query": "",
    }
    original_retrieve = retrieval_service.retrieve

    if case.control_fixture == {"kind": "one_shot_empty_retrieval"}:

        def controlled_retrieve(
            db,
            *,
            query: str,
            user_role: str,
            top_k: int,
            plan: dict[str, object] | None = None,
        ):
            if not control_state["applied"]:
                control_state["applied"] = True
                control_state["investigation_id"] = str((plan or {}).get("investigation_id", ""))
                control_state["query"] = query
                return [], {
                    "strategy": "bm25_only",
                    "strategy_decision": {
                        "requested": str((plan or {}).get("retrieval_strategy", "adaptive")),
                        "selected": "bm25_only",
                        "reason": "sealed_one_shot_empty_retrieval",
                        "semantic_skipped": True,
                    },
                    "original_query": query,
                    "query_variants": [query],
                    "retry_round": int((plan or {}).get("retry_round", 0) or 0),
                    "semantic_candidate_count": 0,
                    "selected_titles": [],
                    "control_fixture": {
                        "kind": "one_shot_empty_retrieval",
                        "applied": True,
                    },
                    "latency_ms": {"total_ms": 0.0},
                }
            return original_retrieve(
                db,
                query=query,
                user_role=user_role,
                top_k=top_k,
                plan=plan,
            )

        retrieval_service.retrieve = controlled_retrieve

    runtime_before = app.state.container.agent_service.llm_client.runtime_info()["metrics"]
    started = perf_counter()
    role = "legal" if case.task_mode == "legal_contract_review" else "procurement"
    headers = common._login(client, role)
    try:
        response = client.post(
            "/chat/query",
            headers=headers,
            json={
                "query": case.query,
                "top_k": top_k,
                "task_mode": case.task_mode,
                "retrieval_context": case.retrieval_context,
            },
        )
    finally:
        retrieval_service.retrieve = original_retrieve
    response.raise_for_status()
    body = response.json()
    debug = body["debug_summary"]
    trace_response = client.get(f"/trace/{body['trace_id']}", headers=admin_headers)
    trace_response.raise_for_status()

    selection_sources: list[str] = []
    for step in trace_response.json()["steps"]:
        if step["node_name"] != "行动选择":
            continue
        parsed = json.loads(step["output_summary"])
        source = str(parsed.get("selection", {}).get("selection_source", ""))
        if source:
            selection_sources.append(source)

    tool_names = [str(item.get("canonical_tool_name", "")) for item in body.get("tool_calls", [])]
    citation_titles = [str(item.get("document_title", "")) for item in body.get("citations", [])]
    plan_revision_count = int(debug.get("plan_revision", {}).get("count", 0) or 0)
    planning_source = str(debug.get("planning", {}).get("planning_source", ""))
    generation_source = str(debug.get("generation", {}).get("generation_source", ""))
    retrieval_history = list(debug.get("retrieval_history", []))
    retrieval_strategies = [str(item.get("debug", {}).get("strategy", "")) for item in retrieval_history]
    semantic_candidate_counts = [
        int(item.get("debug", {}).get("semantic_candidate_count", 0) or 0) for item in retrieval_history
    ]
    retry_batches = [item for item in retrieval_history if int(item.get("debug", {}).get("retry_round", 0) or 0) > 0]
    retry_strategies = [str(item.get("debug", {}).get("strategy", "")) for item in retry_batches]
    retry_semantic_candidate_counts = [
        int(item.get("debug", {}).get("semantic_candidate_count", 0) or 0) for item in retry_batches
    ]
    revision_reasons = [
        str(item.get("reason", "")) for item in debug.get("plan_revision", {}).get("history", []) if item.get("reason")
    ]
    revision_investigation_ids = [
        str(investigation_id)
        for revision in debug.get("plan_revision", {}).get("history", [])
        if isinstance(revision, dict)
        for investigation_id in revision.get("investigation_ids", [])
        if str(investigation_id).strip()
    ]
    prior_queries_by_investigation: dict[str, list[str]] = {}
    retry_query_changed = False
    for batch in retrieval_history:
        investigation_id = str(batch.get("investigation_id", ""))
        query = str(batch.get("query", "")).strip()
        retry_round = int(batch.get("debug", {}).get("retry_round", 0) or 0)
        prior_queries = prior_queries_by_investigation.setdefault(investigation_id, [])
        if retry_round > 0 and query and any(prior.casefold() != query.casefold() for prior in prior_queries):
            retry_query_changed = True
        if query:
            prior_queries.append(query)

    observation_statuses: dict[str, list[str]] = {}
    for observation in debug.get("observations", []):
        evaluation = observation.get("evaluation", {})
        if not isinstance(evaluation, dict):
            continue
        investigation_id = str(observation.get("investigation_id", ""))
        status = str(evaluation.get("status", ""))
        if investigation_id and status:
            observation_statuses.setdefault(investigation_id, []).append(status)
    evidence_recovered_after_retry = any(
        "missing" in statuses and any(later == "supported" for later in statuses[statuses.index("missing") + 1 :])
        for statuses in observation_statuses.values()
    )
    expected_titles = {title for group in case.evidence_title_groups for title in group}
    control_investigation_id = str(control_state["investigation_id"])
    control_batches = [
        batch for batch in retrieval_history if str(batch.get("investigation_id", "")) == control_investigation_id
    ]
    control_retry_batches = [
        batch for batch in control_batches if int(dict(batch.get("debug", {})).get("retry_round", 0) or 0) > 0
    ]
    control_queries = [str(batch.get("query", "")).strip() for batch in control_batches]
    control_query_changed = bool(control_queries) and any(
        query and query.casefold() != control_queries[0].casefold() for query in control_queries[1:]
    )
    control_statuses = observation_statuses.get(control_investigation_id, [])
    control_evidence_recovered = (
        bool(control_statuses)
        and "missing" in control_statuses
        and any(status == "supported" for status in control_statuses[control_statuses.index("missing") + 1 :])
    )
    control_retry_titles = {
        str(chunk.get("document_title", ""))
        for batch in control_retry_batches
        for chunk in batch.get("chunk_snapshot", [])
        if isinstance(chunk, dict) and chunk.get("document_title")
    }
    control_retry_strategies = [
        str(dict(batch.get("debug", {})).get("strategy", "")) for batch in control_retry_batches
    ]
    control_retry_semantic_candidate_counts = [
        int(dict(batch.get("debug", {})).get("semantic_candidate_count", 0) or 0) for batch in control_retry_batches
    ]
    retry_titles = {
        str(chunk.get("document_title", ""))
        for batch in retry_batches
        for chunk in batch.get("chunk_snapshot", [])
        if isinstance(chunk, dict) and chunk.get("document_title")
    }
    compared_document_titles = list(
        dict.fromkeys(
            str(title)
            for tool_call in body.get("tool_calls", [])
            if tool_call.get("canonical_tool_name") == "compare_evidence"
            for title in dict(tool_call.get("output", {})).get("document_titles", [])
            if str(title).strip()
        )
    )
    agentic_evidence = _evidence_group_metrics(
        case.evidence_title_groups,
        citation_titles,
    )
    agentic_retrieval_latency_ms = round(
        sum(
            float(dict(batch.get("debug", {})).get("latency_ms", {}).get("total_ms", 0.0) or 0.0)
            for batch in retrieval_history
        ),
        2,
    )
    score = score_agentic_rag_case(
        case,
        next_action=body["next_action"],
        tool_names=tool_names,
        citation_titles=citation_titles,
        plan_revision_count=plan_revision_count,
        planning_source=planning_source,
        selection_sources=selection_sources,
        require_model_path=require_model_path,
        retry_strategies=retry_strategies,
        retry_semantic_candidate_counts=retry_semantic_candidate_counts,
        retrieval_strategies=retrieval_strategies,
        semantic_candidate_counts=semantic_candidate_counts,
        revision_reasons=revision_reasons,
        retry_query_changed=retry_query_changed,
        evidence_recovered_after_retry=evidence_recovered_after_retry,
        retry_expected_evidence=bool(retry_titles & expected_titles),
        control_fixture_applied=control_state["applied"],
        compared_document_titles=compared_document_titles,
        control_investigation_id=control_investigation_id,
        revision_investigation_ids=revision_investigation_ids,
        control_query_changed=control_query_changed,
        control_evidence_recovered=control_evidence_recovered,
        control_retry_expected_evidence=bool(control_retry_titles & expected_titles),
        control_retry_strategies=control_retry_strategies,
        control_retry_semantic_candidate_counts=control_retry_semantic_candidate_counts,
    )
    runtime_after = app.state.container.agent_service.llm_client.runtime_info()["metrics"]
    semantic_rounds = sum(strategy == "hybrid_rrf" for strategy in retrieval_strategies)
    return {
        "case_id": case.case_id,
        "task_mode": case.task_mode,
        "scenario_type": case.scenario_type,
        "split": case.split,
        "difficulty": case.difficulty,
        "source_basis": list(case.source_basis),
        "trace_id": body["trace_id"],
        "passed": score["passed"],
        "checks": score["checks"],
        "score_detail": {
            "missing_required_tools": score["missing_required_tools"],
            "unexpected_tools": score["unexpected_tools"],
            "missing_evidence_groups": score["missing_evidence_groups"],
        },
        "next_action": body["next_action"],
        "confidence": body["confidence"],
        "tool_names": tool_names,
        "tool_call_count": len(tool_names),
        "citation_titles": citation_titles,
        "citation_count": len(citation_titles),
        "evidence_groups": agentic_evidence,
        "retrieval_latency_ms": agentic_retrieval_latency_ms,
        "baseline": baseline,
        "investigation_count": len(debug.get("investigation_plan", [])),
        "plan_revision_count": plan_revision_count,
        "revision_reasons": revision_reasons,
        "retry_query_changed": retry_query_changed,
        "evidence_recovered_after_retry": evidence_recovered_after_retry,
        "retry_expected_evidence_titles": sorted(retry_titles & expected_titles),
        "control_fixture": {
            "configured": case.control_fixture,
            "applied": control_state["applied"],
        },
        "control_target": {
            "investigation_id": control_investigation_id,
            "revision_investigation_ids": revision_investigation_ids,
            "query_changed": control_query_changed,
            "evidence_recovered": control_evidence_recovered,
            "retry_expected_evidence_titles": sorted(control_retry_titles & expected_titles),
            "retry_strategies": control_retry_strategies,
            "retry_semantic_candidate_counts": control_retry_semantic_candidate_counts,
        },
        "compared_document_titles": compared_document_titles,
        "retry_strategies": retry_strategies,
        "retry_semantic_candidate_counts": retry_semantic_candidate_counts,
        "retrieval_round_count": len(retrieval_history),
        "semantic_retrieval_round_count": semantic_rounds,
        "planning_source": planning_source,
        "selection_sources": selection_sources,
        "evaluation_sources": [
            str(item.get("evaluation_debug", {}).get("evaluation_source", ""))
            for item in debug.get("observations", [])
            if item.get("evaluation_debug")
        ],
        "evidence_ledger_summary": debug.get("evidence_ledger_summary", {}),
        "observation_evaluations": [
            {
                "investigation_id": item.get("investigation_id", ""),
                "tool_name": item.get("tool_name", ""),
                "evaluation": item.get("evaluation", {}),
                "evaluation_debug": item.get("evaluation_debug", {}),
            }
            for item in debug.get("observations", [])
        ],
        "retrieval_history": retrieval_history,
        "generation_source": generation_source,
        "run_outcome": debug.get("run_outcome", {}),
        "model_metrics": common._model_metric_delta(runtime_before, runtime_after),
        "elapsed_seconds": round(perf_counter() - started, 2),
    }


def _aggregate_agentic_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    latencies = [float(row["elapsed_seconds"]) for row in rows]
    total_model_requests = sum(float(row["model_metrics"]["requests"]) for row in rows)
    total_tokens = sum(float(row["model_metrics"]["total_tokens"]) for row in rows)
    total_tool_calls = sum(int(row["tool_call_count"]) for row in rows)
    total_retrieval_rounds = sum(int(row["retrieval_round_count"]) for row in rows)
    total_semantic_rounds = sum(int(row["semantic_retrieval_round_count"]) for row in rows)
    replan_cases = sum(int(row.get("plan_revision_count", 0) or 0) > 0 for row in rows)
    resolved_cases = sum(bool(dict(row.get("evidence_ledger_summary", {})).get("resolved")) for row in rows)
    complete_cases = sum(bool(dict(row.get("evidence_ledger_summary", {})).get("complete")) for row in rows)
    check_names = sorted({name for row in rows for name in row["checks"]})
    passed_count = sum(bool(row["passed"]) for row in rows)
    check_metrics: dict[str, dict[str, object]] = {}
    for name in check_names:
        applicable = [row["checks"][name] for row in rows if row["checks"].get(name) is not None]
        check_passed = sum(value is True for value in applicable)
        check_metrics[name] = {
            "passed_count": check_passed,
            "applicable_count": len(applicable),
            "pass_rate": round(check_passed / len(applicable), 4) if applicable else None,
        }
    count = max(len(rows), 1)
    natural_rows = [row for row in rows if not dict(row.get("control_fixture", {})).get("configured")]

    def ablation_metrics(selected_rows: list[dict[str, object]]) -> dict[str, object]:
        selected_count = max(len(selected_rows), 1)
        agentic_coverages = [
            float(dict(row.get("evidence_groups", {})).get("evidence_group_coverage", 0.0)) for row in selected_rows
        ]
        baseline_coverages = [
            float(dict(row.get("baseline", {})).get("evidence_group_coverage", 0.0)) for row in selected_rows
        ]
        agentic_complete = sum(
            bool(dict(row.get("evidence_groups", {})).get("evidence_groups_complete")) for row in selected_rows
        )
        baseline_complete = sum(
            bool(dict(row.get("baseline", {})).get("evidence_groups_complete")) for row in selected_rows
        )
        wins = sum(agentic > baseline for agentic, baseline in zip(agentic_coverages, baseline_coverages, strict=True))
        losses = sum(
            agentic < baseline for agentic, baseline in zip(agentic_coverages, baseline_coverages, strict=True)
        )
        agentic_coverage = mean(agentic_coverages) if agentic_coverages else 0.0
        baseline_coverage = mean(baseline_coverages) if baseline_coverages else 0.0
        return {
            "case_count": len(selected_rows),
            "agentic_evidence_group_coverage": round(agentic_coverage, 4),
            "single_pass_evidence_group_coverage": round(baseline_coverage, 4),
            "coverage_delta": round(agentic_coverage - baseline_coverage, 4),
            "agentic_complete_case_rate": round(agentic_complete / selected_count, 4),
            "single_pass_complete_case_rate": round(baseline_complete / selected_count, 4),
            "complete_case_rate_delta": round((agentic_complete - baseline_complete) / selected_count, 4),
            "agentic_wins": wins,
            "ties": len(selected_rows) - wins - losses,
            "agentic_losses": losses,
            "agentic_average_retrieval_rounds": round(
                sum(int(row.get("retrieval_round_count", 0) or 0) for row in selected_rows) / selected_count,
                2,
            ),
            "single_pass_retrieval_rounds": 1.0 if selected_rows else 0.0,
        }

    return {
        "case_count": len(rows),
        "passed_count": passed_count,
        "pass_rate": round(passed_count / count, 4),
        "pass_rate_95ci": rounded_interval(wilson_interval(passed_count, len(rows))),
        "check_pass_rates": {name: metrics["pass_rate"] for name, metrics in check_metrics.items()},
        "check_applicable_counts": {name: metrics["applicable_count"] for name, metrics in check_metrics.items()},
        "check_metrics": check_metrics,
        "model_requests": int(total_model_requests),
        "total_tokens": int(total_tokens),
        "average_model_requests_per_case": round(total_model_requests / count, 2),
        "average_tokens_per_case": round(total_tokens / count, 2),
        "total_tool_calls": total_tool_calls,
        "average_tool_calls_per_case": round(total_tool_calls / count, 2),
        "total_retrieval_rounds": total_retrieval_rounds,
        "average_retrieval_rounds_per_case": round(total_retrieval_rounds / count, 2),
        "semantic_retrieval_rounds": total_semantic_rounds,
        "average_semantic_retrieval_rounds_per_case": round(total_semantic_rounds / count, 2),
        "semantic_invocation_rate": round(total_semantic_rounds / max(total_retrieval_rounds, 1), 4),
        "replan_cases": replan_cases,
        "replan_rate": round(replan_cases / count, 4),
        "resolved_evidence_cases": resolved_cases,
        "resolved_evidence_rate": round(resolved_cases / count, 4),
        "complete_evidence_cases": complete_cases,
        "complete_evidence_rate": round(complete_cases / count, 4),
        "single_pass_ablation": {
            "all_cases": ablation_metrics(rows),
            "natural_cases_without_fault_injection": ablation_metrics(natural_rows),
            "controlled_recovery_case_count": len(rows) - len(natural_rows),
        },
        "action_counts": dict(Counter(str(row["next_action"]) for row in rows)),
        "latency_average_seconds": round(mean(latencies), 2),
        "latency_p50_seconds": round(percentile(latencies, 0.5), 2),
        "latency_p95_seconds": round(percentile(latencies, 0.95), 2),
        "planning_source_counts": dict(Counter(str(row["planning_source"]) for row in rows)),
        "generation_source_counts": dict(Counter(str(row["generation_source"]) for row in rows)),
    }


def _relative_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def run_agentic_suite(args: argparse.Namespace) -> dict[str, object]:
    dataset_path = args.dataset or PROJECT_ROOT / "data/evaluation/agentic_rag_benchmark_v4.jsonl"
    cases = common._filter_cases(
        load_agentic_rag_benchmark(dataset_path),
        domain=args.domain,
        split=args.split,
        max_cases=args.max_cases,
        case_ids=args.case_ids,
    )
    app = common._build_app(args, use_real_model=args.real_model)
    retrieval_service = app.state.container.retrieval_service
    retrieval_service.rrf_weights.update({"bm25": args.bm25_rrf_weight, "semantic": args.semantic_rrf_weight})
    model_mode = "real_model" if args.real_model else "deterministic_fallback"
    protocol_manifest = _load_protocol_manifest(args.protocol_manifest) if args.protocol_manifest is not None else None
    protocol_validation = (
        _assert_runtime_matches_protocol(app, protocol_manifest, model_mode=model_mode)
        if protocol_manifest is not None
        else {"status": "not_supplied"}
    )

    rows: list[dict[str, object]] = []
    with TestClient(app) as client:
        admin_headers = common._login(client, "admin")
        titles = common._upload_knowledge(client, admin_headers)
        for case in cases:
            print(f"[agentic-eval] {case.case_id}", flush=True)
            rows.append(
                _run_agentic_case(
                    client,
                    admin_headers=admin_headers,
                    case=case,
                    require_model_path=args.real_model,
                    top_k=args.top_k,
                )
            )
    by_domain = {
        task_mode: _aggregate_agentic_rows([row for row in rows if row["task_mode"] == task_mode])
        for task_mode in sorted({case.task_mode for case in cases})
    }
    by_scenario = {
        scenario: _aggregate_agentic_rows([row for row in rows if row["scenario_type"] == scenario])
        for scenario in sorted({case.scenario_type for case in cases})
    }
    embedding_runtime = app.state.container.embedding_service.runtime_info()
    return {
        "benchmark_version": dataset_path.stem,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "suite": "agentic",
        "dataset": {
            "path": _relative_path(dataset_path),
            "sha256": common._sha256(dataset_path),
            "case_count": len(cases),
            "domain_breakdown": dict(Counter(case.task_mode for case in cases)),
            "scenario_breakdown": dict(Counter(case.scenario_type for case in cases)),
            "split_breakdown": dict(Counter(case.split for case in cases)),
            "difficulty_breakdown": dict(Counter(case.difficulty for case in cases)),
        },
        "runtime": {
            "model_mode": model_mode,
            "model": args.model if args.real_model else "local-rules-v1",
            "embedding_backend": args.embedding_backend,
            "embedding_model": args.embedding_model,
            "embedding_model_revision": args.embedding_revision,
            "embedding_dimensions": args.embedding_dimensions,
            "embedding_runtime": embedding_runtime,
            "reranker_enabled": args.reranker_enabled,
            "database_backend": "postgresql_pgvector" if args.database_url else "sqlite",
            "semantic_backend_configured": bool(args.database_url),
            "semantic_backend_active": any(int(row["semantic_retrieval_round_count"]) > 0 for row in rows),
            "fusion_policy_version": retrieval_service.fusion_policy_version,
            "routing_policy_version": retrieval_service.routing_policy_version,
            "rrf_k": retrieval_service.rrf_k,
            "rrf_weights": dict(retrieval_service.rrf_weights),
            "top_k": args.top_k,
            "sealed_run": args.sealed_run,
            "protocol_manifest": (
                {
                    "path": _relative_path(args.protocol_manifest),
                    "sha256": common._sha256(args.protocol_manifest),
                }
                if args.protocol_manifest is not None
                else None
            ),
            "protocol_validation": protocol_validation,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "database_runtime": common._database_runtime(args.database_url),
            "evaluation_source_manifest": _evaluation_source_manifest(),
        },
        "knowledge_manifest": common._knowledge_manifest(),
        "indexed_titles": titles,
        "evaluation_semantics": {
            "primary_metric": "control_contract_pass_rate",
            "is_model_accuracy": False,
            "note": (
                "Deterministic fallback runs validate orchestration, evidence, routing, "
                "and action contracts; they do not measure model accuracy."
            ),
        },
        "summary": _aggregate_agentic_rows(rows),
        "by_domain": by_domain,
        "by_scenario": by_scenario,
        "cases": rows,
    }


def _write_summary(path: Path, report: dict[str, object]) -> None:
    summary = report["summary"]
    natural_ablation = summary["single_pass_ablation"]["natural_cases_without_fault_injection"]
    lines = [
        f"# {report['benchmark_version']}",
        "",
        f"- Generated: `{report['generated_at']}`",
        f"- Dataset: `{report['dataset']['path']}`",
        f"- Dataset SHA-256: `{report['dataset']['sha256']}`",
        f"- Cases: `{summary['case_count']}`",
        f"- Control-contract passed: `{summary['passed_count']}/{summary['case_count']}`",
        f"- Model requests / tokens: `{summary['model_requests']} / {summary['total_tokens']}`",
        f"- Tool calls: `{summary['total_tool_calls']}`",
        f"- Retrieval rounds: `{summary['total_retrieval_rounds']}`",
        f"- Semantic invocation rate: `{summary['semantic_invocation_rate']:.2%}`",
        f"- Replan rate: `{summary['replan_rate']:.2%}`",
        (
            f"- Resolved / complete evidence rate: "
            f"`{summary['resolved_evidence_rate']:.2%} / "
            f"{summary['complete_evidence_rate']:.2%}`"
        ),
        f"- Action counts: `{json.dumps(summary['action_counts'], ensure_ascii=False)}`",
        f"- Average latency: `{summary['latency_average_seconds']:.2f}s`",
        (
            f"- Natural-case evidence coverage, Agentic vs single-pass: "
            f"`{natural_ablation['agentic_evidence_group_coverage']:.2%} vs "
            f"{natural_ablation['single_pass_evidence_group_coverage']:.2%}` "
            f"(`{natural_ablation['coverage_delta']:+.2%}`)"
        ),
        (
            f"- Natural-case complete evidence, Agentic vs single-pass: "
            f"`{natural_ablation['agentic_complete_case_rate']:.2%} vs "
            f"{natural_ablation['single_pass_complete_case_rate']:.2%}`"
        ),
        "",
        "| Check | Pass rate | Applicable |",
        "|---|---:|---:|",
    ]
    for name, value in summary["check_pass_rates"].items():
        rendered = f"{value:.2%}" if value is not None else "N/A"
        lines.append(f"| {name} | {rendered} | {summary['check_applicable_counts'][name]} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the sealed ProcureOps Agentic RAG control-contract benchmark.")
    parser.set_defaults(suite="agentic")
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--domain", choices=("procurement", "legal", "both"), default="both")
    parser.add_argument("--split", choices=("all", "dev", "frozen_test"), default="all")
    parser.add_argument("--max-cases", type=int, default=0)
    parser.add_argument("--case-ids", nargs="+")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--real-model", action="store_true")
    parser.add_argument("--database-url", default=os.getenv("RAG_EVAL_DATABASE_URL", ""))
    parser.add_argument(
        "--api-base",
        default=os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE", ""),
    )
    parser.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", ""))
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    parser.add_argument(
        "--embedding-backend",
        choices=("stable_hash", "sentence_transformer"),
        default=os.getenv("EMBEDDING_BACKEND", "stable_hash"),
    )
    parser.add_argument(
        "--embedding-model",
        default=os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5"),
    )
    parser.add_argument(
        "--embedding-revision",
        default=os.getenv("EMBEDDING_MODEL_REVISION", ""),
    )
    parser.add_argument("--embedding-device", default=os.getenv("EMBEDDING_DEVICE", "cpu"))
    parser.add_argument("--embedding-dimensions", type=int, default=64)
    parser.add_argument("--bm25-rrf-weight", type=float, default=1.0)
    parser.add_argument("--semantic-rrf-weight", type=float, default=1.0)
    parser.add_argument("--reranker-enabled", action="store_true")
    parser.add_argument("--sealed-run", action="store_true")
    parser.add_argument("--protocol-manifest", type=Path)
    parser.add_argument("--timeout-seconds", type=float, default=45.0)
    parser.add_argument("--max-output-tokens", type=int, default=1200)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "artifacts/evaluation/agentic_rag_latest",
    )
    args = parser.parse_args()
    if args.dataset and not args.dataset.is_absolute():
        args.dataset = PROJECT_ROOT / args.dataset
    if args.protocol_manifest and not args.protocol_manifest.is_absolute():
        args.protocol_manifest = PROJECT_ROOT / args.protocol_manifest
    if args.embedding_backend == "sentence_transformer" and args.embedding_dimensions == 64:
        args.embedding_dimensions = 512
    if args.real_model and (not args.api_key or not args.api_base):
        parser.error("--real-model requires OPENAI_API_KEY and OPENAI_BASE_URL/OPENAI_API_BASE")
    if args.sealed_run:
        if not args.dataset or args.split != "frozen_test":
            parser.error("--sealed-run requires --dataset and --split frozen_test")
        if not args.database_url:
            parser.error("--sealed-run requires a fresh PostgreSQL database URL")
        if not args.embedding_revision:
            parser.error("--sealed-run requires --embedding-revision")
        if not args.protocol_manifest or not args.protocol_manifest.is_file():
            parser.error("--sealed-run requires an existing --protocol-manifest")
        try:
            manifest = _load_protocol_manifest(args.protocol_manifest)
            _assert_protocol_lock_complete(manifest)
            _assert_cli_matches_protocol(args, manifest)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            parser.error(str(exc))
        output_dir = args.output_dir if args.output_dir.is_absolute() else PROJECT_ROOT / args.output_dir
        if output_dir.exists() and any(output_dir.iterdir()):
            parser.error("--sealed-run output directory must be absent or empty")
    if args.bm25_rrf_weight <= 0 or args.semantic_rrf_weight <= 0:
        parser.error("RRF weights must be positive")
    return args


def main() -> None:
    args = parse_args()
    args.output_dir = args.output_dir if args.output_dir.is_absolute() else PROJECT_ROOT / args.output_dir
    args.output_dir.mkdir(parents=True, exist_ok=True)
    report = run_agentic_suite(args)
    result_path = args.output_dir / f"{report['benchmark_version']}.json"
    summary_path = args.output_dir / f"{report['benchmark_version']}.md"
    result_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _write_summary(summary_path, report)
    print(f"[agentic-eval] result={result_path}")
    print(f"[agentic-eval] summary={summary_path}")


if __name__ == "__main__":
    main()
