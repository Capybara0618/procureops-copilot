from __future__ import annotations

# ruff: noqa: E402 -- executable directly from the repository root.

import argparse
import hashlib
import json
import os
import platform
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from time import perf_counter

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import build_settings
from app.main import create_app
from app.services.evaluation.rag_benchmark import (
    AgenticRAGBenchmarkCase,
    RetrievalBenchmarkCase,
    load_agentic_rag_benchmark,
    load_retrieval_benchmark,
    score_agentic_rag_case,
    score_retrieval_ranking,
)
from app.services.evaluation.statistics import (
    bootstrap_interval,
    percentile,
    rounded_interval,
    wilson_interval,
)


RETRIEVAL_PIPELINES = ("bm25_only", "hybrid_rrf", "adaptive")
KNOWLEDGE_PREFIXES = ("采购核心-", "法务核心-")
EVALUATION_SOURCE_PATHS = (
    "app/db/init_db.py",
    "app/services/ingestion/service.py",
    "app/services/retrieval/domain_policy.py",
    "app/services/retrieval/embeddings.py",
    "app/services/retrieval/routing.py",
    "app/services/retrieval/service.py",
    "scripts/analyze_retrieval_runs.py",
    "scripts/evaluate_rag.py",
    "uv.lock",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_sha256(items: list[dict[str, object]]) -> str:
    payload = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _login(client: TestClient, username: str) -> dict[str, str]:
    response = client.post("/auth/login", json={"username": username, "password": username})
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _knowledge_manifest() -> list[dict[str, object]]:
    return [
        {"title": path.name, "sha256": _sha256(path), "bytes": path.stat().st_size}
        for path in sorted(PROJECT_ROOT.joinpath("data").iterdir(), key=lambda item: item.name)
        if path.is_file() and path.name.startswith(KNOWLEDGE_PREFIXES)
    ]


def _evaluation_source_manifest() -> list[dict[str, object]]:
    return [
        {"path": relative_path, "sha256": _sha256(PROJECT_ROOT / relative_path)}
        for relative_path in EVALUATION_SOURCE_PATHS
    ]


def _load_protocol_manifest(path: Path) -> dict[str, object]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("protocol manifest must be a JSON object")
    return manifest


def _assert_cli_matches_protocol(args: argparse.Namespace, manifest: dict[str, object]) -> None:
    dataset_lock = dict(manifest.get("dataset", {}))
    config_lock = dict(manifest.get("locked_configuration", {}))
    errors: list[str] = []

    if _sha256(args.dataset) != str(dataset_lock.get("sha256", "")):
        errors.append("dataset SHA-256 does not match protocol manifest")
    expected_pipelines = list(config_lock.get("pipelines", []))
    if args.pipelines[0] not in expected_pipelines:
        errors.append(f"pipeline {args.pipelines[0]!r} is not registered in protocol manifest")

    actual_values = {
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
) -> dict[str, object]:
    config_lock = dict(manifest.get("locked_configuration", {}))
    errors: list[str] = []
    runtime_values = {
        "fusion_policy": app.state.container.retrieval_service.fusion_policy_version,
        "routing_policy": app.state.container.retrieval_service.routing_policy_version,
        "rrf_k": app.state.container.retrieval_service.rrf_k,
    }
    for key, actual in runtime_values.items():
        expected = config_lock.get(key)
        if expected is not None and actual != expected:
            errors.append(f"{key}={actual!r}, expected {expected!r}")

    knowledge_manifest = _knowledge_manifest()
    expected_corpus_hash = str(dict(manifest.get("corpus", {})).get("items_sha256", ""))
    actual_corpus_hash = _manifest_sha256(knowledge_manifest)
    if expected_corpus_hash and actual_corpus_hash != expected_corpus_hash:
        errors.append("knowledge corpus manifest does not match protocol manifest")

    source_manifest = _evaluation_source_manifest()
    expected_sources = list(manifest.get("evaluation_sources", []))
    if expected_sources and source_manifest != expected_sources:
        errors.append("evaluation source files do not match protocol manifest")

    if errors:
        raise ValueError("sealed runtime protocol mismatch:\n- " + "\n- ".join(errors))
    return {
        "status": "passed",
        "corpus_manifest_sha256": actual_corpus_hash,
        "evaluation_source_manifest_sha256": _manifest_sha256(source_manifest),
    }


def _assert_database_empty(database_url: str) -> None:
    engine = create_engine(database_url, future=True)
    try:
        tables = inspect(engine).get_table_names()
    finally:
        engine.dispose()
    if tables:
        raise RuntimeError(
            "sealed retrieval run requires an empty database; "
            f"found tables: {', '.join(sorted(tables))}"
        )


def _database_runtime(database_url: str) -> dict[str, object]:
    if not database_url:
        return {"backend": "sqlite"}
    engine = create_engine(database_url, future=True)
    try:
        with engine.connect() as connection:
            server_version = str(connection.execute(text("SHOW server_version")).scalar_one())
            pgvector_version = str(
                connection.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                ).scalar_one_or_none()
                or ""
            )
    finally:
        engine.dispose()
    url = make_url(database_url)
    return {
        "backend": "postgresql_pgvector",
        "server_version": server_version,
        "pgvector_version": pgvector_version,
        "database": url.database or "",
        "url": url.render_as_string(hide_password=True),
    }


def _upload_knowledge(client: TestClient, headers: dict[str, str]) -> list[str]:
    titles: list[str] = []
    for item in _knowledge_manifest():
        path = PROJECT_ROOT / "data" / str(item["title"])
        titles.append(path.name)
        media_type = "text/csv" if path.suffix.lower() == ".csv" else "text/markdown"
        response = client.post(
            "/knowledge/upload",
            headers=headers,
            files={"file": (path.name, path.read_bytes(), media_type)},
            data={
                "allowed_roles": "employee,procurement,legal,admin",
                "tags": "rag-benchmark",
            },
        )
        response.raise_for_status()
        task_id = response.json()["task_id"]
        task = client.get(f"/knowledge/tasks/{task_id}", headers=headers)
        task.raise_for_status()
        if task.json()["status"] != "indexed":
            raise RuntimeError(f"knowledge indexing failed: {path.name}")
    return titles


def _run_migrations(database_url: str) -> None:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        command.upgrade(Config(str(PROJECT_ROOT / "alembic.ini")), "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def _build_app(args: argparse.Namespace, *, use_real_model: bool):
    runtime_dir = args.output_dir / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    if args.database_url:
        database_url = args.database_url
        if args.sealed_run:
            _assert_database_empty(database_url)
        _run_migrations(database_url)
    else:
        database_path = runtime_dir / f"{args.suite}.sqlite3"
        database_path.unlink(missing_ok=True)
        database_url = f"sqlite:///{database_path.as_posix()}"
    dimensions = args.embedding_dimensions
    settings = build_settings(
        database_url=database_url,
        storage_dir=str(runtime_dir / "uploads"),
        embedding_backend=args.embedding_backend,
        embedding_model=args.embedding_model if args.embedding_backend == "sentence_transformer" else "",
        embedding_model_revision=args.embedding_revision,
        embedding_device=args.embedding_device,
        embedding_dimensions=dimensions,
        reranker_enabled=args.reranker_enabled,
        reranker_prewarm=False,
        redis_url="",
        task_queue_mode="inline",
        demo_mode=True,
        openai_api_base=args.api_base if use_real_model else "",
        openai_api_key=args.api_key if use_real_model else "",
        openai_model=args.model,
        openai_timeout_seconds=args.timeout_seconds,
        openai_max_retries=1,
        openai_max_concurrency=1,
        openai_max_output_tokens=args.max_output_tokens,
    )
    return create_app(settings)


def _filter_cases(
    cases: list,
    *,
    domain: str,
    split: str,
    max_cases: int,
    case_ids: list[str] | None = None,
) -> list:
    if case_ids:
        requested = list(dict.fromkeys(case_ids))
        by_id = {case.case_id: case for case in cases}
        missing = [case_id for case_id in requested if case_id not in by_id]
        if missing:
            raise ValueError(f"unknown case ids: {', '.join(missing)}")
        cases = [by_id[case_id] for case_id in requested]
    if split != "all":
        cases = [case for case in cases if case.split == split]
    if domain != "both":
        target = f"{domain}_fit_review" if domain == "procurement" else "legal_contract_review"
        cases = [case for case in cases if case.task_mode == target]
        return cases[:max_cases] if max_cases > 0 else cases
    if max_cases <= 0:
        return cases
    grouped = {
        task_mode: [case for case in cases if case.task_mode == task_mode]
        for task_mode in sorted({case.task_mode for case in cases})
    }
    selected: list = []
    offset = 0
    while len(selected) < min(max_cases, len(cases)):
        added = False
        for task_mode in grouped:
            if offset < len(grouped[task_mode]) and len(selected) < max_cases:
                selected.append(grouped[task_mode][offset])
                added = True
        if not added:
            break
        offset += 1
    return selected


def _aggregate_retrieval_rows(rows: list[dict[str, object]], *, top_k: int) -> dict[str, object]:
    recall_key = f"recall_at_{top_k}"
    ndcg_key = f"ndcg_at_{top_k}"
    latencies = [float(row["latency_ms"]) for row in rows]
    return {
        "case_count": len(rows),
        recall_key: round(mean(float(row[recall_key]) for row in rows), 4),
        ndcg_key: round(mean(float(row[ndcg_key]) for row in rows), 4),
        "mrr": round(mean(float(row["reciprocal_rank"]) for row in rows), 4),
        "metric_95ci": {
            recall_key: rounded_interval(bootstrap_interval([float(row[recall_key]) for row in rows])),
            ndcg_key: rounded_interval(bootstrap_interval([float(row[ndcg_key]) for row in rows])),
            "mrr": rounded_interval(bootstrap_interval([float(row["reciprocal_rank"]) for row in rows])),
        },
        "latency_average_ms": round(mean(latencies), 2),
        "latency_p50_ms": round(percentile(latencies, 0.5), 2),
        "latency_p95_ms": round(percentile(latencies, 0.95), 2),
        "selected_strategy_breakdown": dict(Counter(str(row["selected_strategy"]) for row in rows)),
    }


def _run_retrieval_case(
    app,
    case: RetrievalBenchmarkCase,
    *,
    pipeline: str,
    top_k: int,
) -> dict[str, object]:
    container = app.state.container
    plan = container.agent_service.llm_client.build_retrieval_plan(
        case.query,
        case.task_mode,
        top_k,
        use_model=False,
    )
    plan["retrieval_strategy"] = pipeline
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
    scores = score_retrieval_ranking(case, returned_titles, top_k=top_k)
    return {
        "case_id": case.case_id,
        "task_mode": case.task_mode,
        "query_style": case.query_style,
        "query": case.query,
        "split": case.split,
        "difficulty": case.difficulty,
        "source_basis": list(case.source_basis),
        "scenario_family_id": case.scenario_family_id,
        "intent_id": case.intent_id,
        "topic_ids": list(case.topic_ids),
        "topic_signature": case.topic_signature,
        "annotation_version": case.annotation_version,
        "pipeline": pipeline,
        "returned_titles": returned_titles,
        "relevant_documents": case.relevant_documents,
        "selected_strategy": debug["strategy"],
        "strategy_reason": debug["strategy_decision"]["reason"],
        "latency_ms": debug["latency_ms"]["total_ms"],
        "retrieval_debug": {
            "bm25_candidate_count": debug["bm25_candidate_count"],
            "semantic_candidate_count": debug["semantic_candidate_count"],
            "rrf_merged_candidate_count": debug["rrf_merged_candidate_count"],
            "lexical_confidence": debug["strategy_decision"]["lexical_confidence"],
            "rerank_strategy": debug["rerank_strategy"],
            "latency_ms": debug["latency_ms"],
        },
        "selected_evidence": [
            {
                "document_title": chunk.document_title,
                "heading": chunk.heading,
                "score": chunk.score,
                "score_breakdown": chunk.score_breakdown,
            }
            for chunk in chunks
        ],
        **scores,
    }


def run_retrieval_suite(args: argparse.Namespace) -> dict[str, object]:
    dataset_path = args.dataset or PROJECT_ROOT / "data/evaluation/retrieval_benchmark_v5.jsonl"
    cases = _filter_cases(
        load_retrieval_benchmark(dataset_path),
        domain=args.domain,
        split=args.split,
        max_cases=args.max_cases,
        case_ids=args.case_ids,
    )
    app = _build_app(args, use_real_model=False)
    app.state.container.retrieval_service.rrf_weights.update(
        {"bm25": args.bm25_rrf_weight, "semantic": args.semantic_rrf_weight}
    )
    protocol_manifest = (
        _load_protocol_manifest(args.protocol_manifest)
        if args.protocol_manifest is not None
        else None
    )
    protocol_validation = (
        _assert_runtime_matches_protocol(app, protocol_manifest)
        if protocol_manifest is not None
        else {"status": "not_supplied"}
    )
    rows: list[dict[str, object]] = []
    with TestClient(app) as client:
        titles = _upload_knowledge(client, _login(client, "admin"))
        for pipeline in args.pipelines:
            for case in cases:
                print(f"[rag-eval] retrieval {pipeline} {case.case_id}", flush=True)
                rows.append(_run_retrieval_case(app, case, pipeline=pipeline, top_k=args.top_k))
    by_pipeline = {
        pipeline: _aggregate_retrieval_rows(
            [row for row in rows if row["pipeline"] == pipeline],
            top_k=args.top_k,
        )
        for pipeline in args.pipelines
    }
    by_domain: dict[str, dict[str, object]] = {}
    for pipeline in args.pipelines:
        by_domain[pipeline] = {}
        for task_mode in sorted({case.task_mode for case in cases}):
            domain_rows = [row for row in rows if row["pipeline"] == pipeline and row["task_mode"] == task_mode]
            by_domain[pipeline][task_mode] = _aggregate_retrieval_rows(domain_rows, top_k=args.top_k)
    return {
        "benchmark_version": dataset_path.stem,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "suite": "retrieval",
        "dataset": {
            "path": str(dataset_path.relative_to(PROJECT_ROOT)),
            "sha256": _sha256(dataset_path),
            "case_count": len(cases),
            "domain_breakdown": dict(Counter(case.task_mode for case in cases)),
            "query_style_breakdown": dict(Counter(case.query_style for case in cases)),
            "split_breakdown": dict(Counter(case.split for case in cases)),
            "difficulty_breakdown": dict(Counter(case.difficulty for case in cases)),
        },
        "runtime": {
            "embedding_backend": args.embedding_backend,
            "embedding_model": args.embedding_model,
            "embedding_model_revision": args.embedding_revision,
            "embedding_dimensions": args.embedding_dimensions,
            "embedding_runtime": app.state.container.embedding_service.runtime_info(),
            "reranker_enabled": args.reranker_enabled,
            "database_backend": "postgresql_pgvector" if args.database_url else "sqlite",
            "semantic_backend_configured": bool(args.database_url),
            "semantic_backend_active": any(
                int(dict(row["retrieval_debug"]).get("semantic_candidate_count", 0) or 0) > 0
                for row in rows
            ),
            "fusion_policy_version": app.state.container.retrieval_service.fusion_policy_version,
            "routing_policy_version": app.state.container.retrieval_service.routing_policy_version,
            "rrf_k": app.state.container.retrieval_service.rrf_k,
            "rrf_weights": dict(app.state.container.retrieval_service.rrf_weights),
            "top_k": args.top_k,
            "sealed_run": args.sealed_run,
            "protocol_manifest": (
                {
                    "path": str(args.protocol_manifest.relative_to(PROJECT_ROOT)),
                    "sha256": _sha256(args.protocol_manifest),
                }
                if args.protocol_manifest is not None
                else None
            ),
            "protocol_validation": protocol_validation,
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "database_runtime": _database_runtime(args.database_url),
            "evaluation_source_manifest": _evaluation_source_manifest(),
        },
        "knowledge_manifest": _knowledge_manifest(),
        "indexed_titles": titles,
        "pipelines": by_pipeline,
        "by_domain": by_domain,
        "cases": rows,
    }


def _model_metric_delta(before: dict[str, object], after: dict[str, object]) -> dict[str, int | float]:
    keys = (
        "requests",
        "successes",
        "failures",
        "retries",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "total_latency_ms",
    )
    return {key: round(float(after.get(key, 0)) - float(before.get(key, 0)), 2) for key in keys}


def _run_agentic_case(
    client: TestClient,
    *,
    admin_headers: dict[str, str],
    case: AgenticRAGBenchmarkCase,
    require_model_path: bool,
) -> dict[str, object]:
    app = client.app
    runtime_before = app.state.container.agent_service.llm_client.runtime_info()["metrics"]
    started = perf_counter()
    headers = _login(client, "legal" if case.task_mode == "legal_contract_review" else "procurement")
    response = client.post(
        "/chat/query",
        headers=headers,
        json={
            "query": case.query,
            "top_k": 5,
            "task_mode": case.task_mode,
            "retrieval_context": case.retrieval_context,
        },
    )
    response.raise_for_status()
    body = response.json()
    debug = body["debug_summary"]
    trace_response = client.get(f"/trace/{body['trace_id']}", headers=admin_headers)
    trace_response.raise_for_status()
    trace = trace_response.json()
    selection_sources: list[str] = []
    for step in trace["steps"]:
        if step["node_name"] != "行动选择":
            continue
        parsed = json.loads(step["output_summary"])
        source = str(parsed.get("selection", {}).get("selection_source", ""))
        if source:
            selection_sources.append(source)
    evaluation_sources = [
        str(item.get("evaluation_debug", {}).get("evaluation_source", ""))
        for item in debug.get("observations", [])
        if item.get("evaluation_debug")
    ]
    tool_names = [str(item.get("canonical_tool_name", "")) for item in body.get("tool_calls", [])]
    citation_titles = [str(item.get("document_title", "")) for item in body.get("citations", [])]
    plan_revision_count = int(debug.get("plan_revision", {}).get("count", 0) or 0)
    planning_source = str(debug.get("planning", {}).get("planning_source", ""))
    generation_source = str(debug.get("generation", {}).get("generation_source", ""))
    retry_strategies = [
        str(item.get("debug", {}).get("strategy", ""))
        for item in debug.get("retrieval_history", [])
        if int(item.get("debug", {}).get("retry_round", 0) or 0) > 0
    ]
    retry_semantic_candidate_counts = [
        int(item.get("debug", {}).get("semantic_candidate_count", 0) or 0)
        for item in debug.get("retrieval_history", [])
        if int(item.get("debug", {}).get("retry_round", 0) or 0) > 0
    ]
    retrieval_strategies = [
        str(item.get("debug", {}).get("strategy", "")) for item in debug.get("retrieval_history", [])
    ]
    semantic_candidate_counts = [
        int(item.get("debug", {}).get("semantic_candidate_count", 0) or 0)
        for item in debug.get("retrieval_history", [])
    ]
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
    )
    runtime_after = app.state.container.agent_service.llm_client.runtime_info()["metrics"]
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
        "citation_titles": citation_titles,
        "citation_count": len(citation_titles),
        "investigation_count": len(debug.get("investigation_plan", [])),
        "plan_revision_count": plan_revision_count,
        "retry_strategies": retry_strategies,
        "retry_semantic_candidate_counts": retry_semantic_candidate_counts,
        "planning_source": planning_source,
        "selection_sources": selection_sources,
        "evaluation_sources": evaluation_sources,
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
        "retrieval_history": debug.get("retrieval_history", []),
        "generation_source": generation_source,
        "run_outcome": debug.get("run_outcome", {}),
        "model_metrics": _model_metric_delta(runtime_before, runtime_after),
        "elapsed_seconds": round(perf_counter() - started, 2),
    }


def _aggregate_agentic_rows(rows: list[dict[str, object]]) -> dict[str, object]:
    latencies = [float(row["elapsed_seconds"]) for row in rows]
    total_model_requests = sum(float(row["model_metrics"]["requests"]) for row in rows)
    total_tokens = sum(float(row["model_metrics"]["total_tokens"]) for row in rows)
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
    return {
        "case_count": len(rows),
        "passed_count": passed_count,
        "pass_rate": round(passed_count / max(len(rows), 1), 4),
        "pass_rate_95ci": rounded_interval(wilson_interval(passed_count, len(rows))),
        "check_pass_rates": {name: metrics["pass_rate"] for name, metrics in check_metrics.items()},
        "check_applicable_counts": {
            name: metrics["applicable_count"] for name, metrics in check_metrics.items()
        },
        "check_metrics": check_metrics,
        "model_requests": int(total_model_requests),
        "total_tokens": int(total_tokens),
        "average_model_requests_per_case": round(total_model_requests / max(len(rows), 1), 2),
        "average_tokens_per_case": round(total_tokens / max(len(rows), 1), 2),
        "latency_average_seconds": round(mean(latencies), 2),
        "latency_p50_seconds": round(percentile(latencies, 0.5), 2),
        "latency_p95_seconds": round(percentile(latencies, 0.95), 2),
        "planning_source_counts": dict(Counter(str(row["planning_source"]) for row in rows)),
        "generation_source_counts": dict(Counter(str(row["generation_source"]) for row in rows)),
    }


def run_agentic_suite(args: argparse.Namespace) -> dict[str, object]:
    dataset_path = args.dataset or PROJECT_ROOT / "data/evaluation/agentic_rag_benchmark_v4.jsonl"
    cases = _filter_cases(
        load_agentic_rag_benchmark(dataset_path),
        domain=args.domain,
        split=args.split,
        max_cases=args.max_cases,
        case_ids=args.case_ids,
    )
    app = _build_app(args, use_real_model=args.real_model)
    rows: list[dict[str, object]] = []
    with TestClient(app) as client:
        admin_headers = _login(client, "admin")
        titles = _upload_knowledge(client, admin_headers)
        for case in cases:
            print(f"[rag-eval] agentic {case.case_id}", flush=True)
            rows.append(
                _run_agentic_case(
                    client,
                    admin_headers=admin_headers,
                    case=case,
                    require_model_path=args.real_model,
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
    return {
        "benchmark_version": dataset_path.stem,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "suite": "agentic",
        "dataset": {
            "path": str(dataset_path.relative_to(PROJECT_ROOT)),
            "sha256": _sha256(dataset_path),
            "case_count": len(cases),
            "domain_breakdown": dict(Counter(case.task_mode for case in cases)),
            "scenario_breakdown": dict(Counter(case.scenario_type for case in cases)),
            "split_breakdown": dict(Counter(case.split for case in cases)),
            "difficulty_breakdown": dict(Counter(case.difficulty for case in cases)),
        },
        "runtime": {
            "model_mode": "real_model" if args.real_model else "deterministic_fallback",
            "model": args.model if args.real_model else "local-rules-v1",
            "embedding_backend": args.embedding_backend,
            "embedding_model": args.embedding_model,
            "embedding_dimensions": args.embedding_dimensions,
            "database_backend": "postgresql_pgvector" if args.database_url else "sqlite",
            "semantic_backend_active": bool(args.database_url),
        },
        "knowledge_manifest": _knowledge_manifest(),
        "indexed_titles": titles,
        "summary": _aggregate_agentic_rows(rows),
        "by_domain": by_domain,
        "by_scenario": by_scenario,
        "cases": rows,
    }


def _write_summary(path: Path, report: dict[str, object]) -> None:
    lines = [
        f"# {report['benchmark_version']}",
        "",
        f"- Generated: `{report['generated_at']}`",
        f"- Dataset: `{report['dataset']['path']}`",
        f"- Dataset SHA-256: `{report['dataset']['sha256']}`",
        f"- Cases: `{report['dataset']['case_count']}`",
        "",
    ]
    if report["suite"] == "retrieval":
        top_k = int(report["runtime"]["top_k"])
        recall_key = f"recall_at_{top_k}"
        ndcg_key = f"ndcg_at_{top_k}"
        lines.extend(
            [
                "| Pipeline | Recall@K | nDCG@K | MRR | p50 / p95 ms |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for name, metrics in report["pipelines"].items():
            lines.append(
                f"| {name} | {metrics[recall_key]:.4f} | "
                f"{metrics[ndcg_key]:.4f} | {metrics['mrr']:.4f} | "
                f"{metrics['latency_p50_ms']:.2f} / {metrics['latency_p95_ms']:.2f} |"
            )
    else:
        summary = report["summary"]
        lines.extend(
            [
                f"- Passed: `{summary['passed_count']}/{summary['case_count']}`",
                f"- Model requests: `{summary['model_requests']}`",
                f"- Total tokens: `{summary['total_tokens']}`",
                f"- Average latency: `{summary['latency_average_seconds']:.2f}s`",
                f"- Planning sources: `{json.dumps(summary['planning_source_counts'], ensure_ascii=False)}`",
                f"- Generation sources: `{json.dumps(summary['generation_source_counts'], ensure_ascii=False)}`",
                "",
                "| Check | Pass rate | Applicable |",
                "|---|---:|---:|",
            ]
        )
        for name, value in summary["check_pass_rates"].items():
            rendered = f"{value:.2%}" if value is not None else "N/A"
            applicable = summary["check_applicable_counts"][name]
            lines.append(f"| {name} | {rendered} | {applicable} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run versioned ProcureOps RAG benchmarks.")
    parser.add_argument("--suite", choices=("retrieval", "agentic"), required=True)
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--domain", choices=("procurement", "legal", "both"), default="both")
    parser.add_argument("--split", choices=("all", "dev", "frozen_test"), default="all")
    parser.add_argument("--max-cases", type=int, default=0)
    parser.add_argument(
        "--case-ids",
        nargs="+",
        help="Run exact benchmark case ids in the supplied order.",
    )
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--pipelines", nargs="+", choices=RETRIEVAL_PIPELINES, default=list(RETRIEVAL_PIPELINES))
    parser.add_argument("--real-model", action="store_true")
    parser.add_argument("--database-url", default=os.getenv("RAG_EVAL_DATABASE_URL", ""))
    parser.add_argument("--api-base", default=os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE", ""))
    parser.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", ""))
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    parser.add_argument(
        "--embedding-backend",
        choices=("stable_hash", "sentence_transformer"),
        default=os.getenv("EMBEDDING_BACKEND", "stable_hash"),
    )
    parser.add_argument("--embedding-model", default=os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5"))
    parser.add_argument(
        "--embedding-revision",
        default=os.getenv("EMBEDDING_MODEL_REVISION", ""),
        help="Optional immutable Hugging Face model revision.",
    )
    parser.add_argument("--embedding-device", default=os.getenv("EMBEDDING_DEVICE", "cpu"))
    parser.add_argument("--embedding-dimensions", type=int, default=64)
    parser.add_argument(
        "--bm25-rrf-weight",
        type=float,
        default=1.0,
        help="Lexical-list weight used by reciprocal-rank fusion.",
    )
    parser.add_argument(
        "--semantic-rrf-weight",
        type=float,
        default=1.0,
        help="Semantic-list weight used by reciprocal-rank fusion.",
    )
    parser.add_argument("--reranker-enabled", action="store_true")
    parser.add_argument(
        "--sealed-run",
        action="store_true",
        help="Enforce one frozen-test pipeline, a pinned embedding revision, and an empty database.",
    )
    parser.add_argument(
        "--protocol-manifest",
        type=Path,
        help="Pre-registered JSON manifest required by --sealed-run.",
    )
    parser.add_argument("--timeout-seconds", type=float, default=45.0)
    parser.add_argument("--max-output-tokens", type=int, default=1200)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "artifacts/evaluation/rag_benchmark_latest",
    )
    args = parser.parse_args()
    if args.dataset and not args.dataset.is_absolute():
        args.dataset = PROJECT_ROOT / args.dataset
    if args.protocol_manifest and not args.protocol_manifest.is_absolute():
        args.protocol_manifest = PROJECT_ROOT / args.protocol_manifest
    if args.embedding_backend == "sentence_transformer" and args.embedding_dimensions == 64:
        args.embedding_dimensions = 512
    if args.real_model and args.suite != "agentic":
        parser.error("--real-model is only valid for --suite agentic")
    if args.real_model and (not args.api_key or not args.api_base):
        parser.error("--real-model requires OPENAI_API_KEY and OPENAI_BASE_URL/OPENAI_API_BASE")
    if args.sealed_run:
        if args.suite != "retrieval":
            parser.error("--sealed-run is only valid for retrieval evaluation")
        if not args.dataset or args.split != "frozen_test":
            parser.error("--sealed-run requires --dataset and --split frozen_test")
        if len(args.pipelines) != 1:
            parser.error("--sealed-run requires exactly one pipeline per process")
        if not args.database_url:
            parser.error("--sealed-run requires a fresh PostgreSQL database URL")
        if args.embedding_backend == "sentence_transformer" and not args.embedding_revision:
            parser.error("--sealed-run requires --embedding-revision for sentence-transformer")
        if not args.protocol_manifest:
            parser.error("--sealed-run requires --protocol-manifest")
        if not args.protocol_manifest.is_file():
            parser.error("--protocol-manifest must be an existing JSON file")
        try:
            _assert_cli_matches_protocol(args, _load_protocol_manifest(args.protocol_manifest))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            parser.error(str(exc))
        output_dir = args.output_dir if args.output_dir.is_absolute() else PROJECT_ROOT / args.output_dir
        if output_dir.exists() and any(output_dir.iterdir()):
            parser.error("--sealed-run output directory must be absent or empty")
    if (
        args.suite == "retrieval"
        and not args.database_url
        and any(pipeline != "bm25_only" for pipeline in args.pipelines)
    ):
        parser.error("hybrid_rrf/adaptive evaluation requires --database-url with PostgreSQL/pgvector")
    if args.bm25_rrf_weight <= 0 or args.semantic_rrf_weight <= 0:
        parser.error("RRF weights must be positive")
    return args


def main() -> None:
    args = parse_args()
    args.output_dir = args.output_dir if args.output_dir.is_absolute() else PROJECT_ROOT / args.output_dir
    args.output_dir.mkdir(parents=True, exist_ok=True)
    report = run_retrieval_suite(args) if args.suite == "retrieval" else run_agentic_suite(args)
    result_path = args.output_dir / f"{report['benchmark_version']}.json"
    summary_path = args.output_dir / f"{report['benchmark_version']}.md"
    result_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_summary(summary_path, report)
    print(f"[rag-eval] result={result_path}")
    print(f"[rag-eval] summary={summary_path}")


if __name__ == "__main__":
    main()
