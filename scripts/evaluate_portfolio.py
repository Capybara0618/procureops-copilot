from __future__ import annotations

# ruff: noqa: E402 -- this script is runnable directly from the repository root.

import argparse
import csv
import json
import os
import sys
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from types import MethodType

from alembic import command
from alembic.config import Config


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import build_settings
from app.core.factory import create_container
from app.db.init_db import init_db
from app.services.evaluation.statistics import percentile, rounded_interval, wilson_interval
from app.services.evaluation.procurement_benchmark import ProcurementBenchmarkService
from app.services.evaluation.procurement_review_cases import (
    PROCUREMENT_REVIEW_EVAL_CASES,
    ProcurementReviewEvalCase,
)
from app.services.retrieval.rerankers import _select_top_chunks


SCENARIO_ORDER = (
    "analysis_clean",
    "analysis_budget_attention",
    "analysis_data_review",
    "analysis_source_identity",
    "analysis_capability_gap",
)
SUPPORTED_PIPELINES = ("bm25_only", "hybrid_rrf", "full_agent")
PROCUREMENT_DOC_PREFIX = "采购核心-"


def select_stratified_cases(max_cases: int) -> list[ProcurementReviewEvalCase]:
    grouped: dict[str, list[ProcurementReviewEvalCase]] = defaultdict(list)
    for case in PROCUREMENT_REVIEW_EVAL_CASES:
        grouped[case.scenario_type].append(case)
    selected: list[ProcurementReviewEvalCase] = []
    offset = 0
    while len(selected) < min(max_cases, len(PROCUREMENT_REVIEW_EVAL_CASES)):
        added = False
        for scenario in SCENARIO_ORDER:
            cases = grouped[scenario]
            if offset < len(cases) and len(selected) < max_cases:
                selected.append(cases[offset])
                added = True
        if not added:
            break
        offset += 1
    return selected


def _run_migrations(database_url: str) -> None:
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def _build_container(args: argparse.Namespace, *, use_real_model: bool):
    settings = build_settings(
        database_url=args.database_url,
        storage_dir=str(args.runtime_dir / "uploads"),
        embedding_backend="sentence_transformer",
        embedding_model=args.embedding_model,
        embedding_device=args.embedding_device,
        embedding_dimensions=512,
        reranker_enabled=False,
        reranker_prewarm=False,
        redis_url="",
        task_queue_mode="inline",
        demo_mode=False,
        openai_api_base=args.api_base if use_real_model else "",
        openai_api_key=args.api_key if use_real_model else "",
        openai_model=args.model,
        openai_timeout_seconds=args.timeout_seconds,
        openai_max_retries=1,
        openai_max_concurrency=1,
        openai_max_output_tokens=args.max_output_tokens,
    )
    container = create_container(settings)
    init_db(container.session_factory, embedding_dimensions=512)
    container.embedding_service.ensure_ready()
    return container


def _ingest_procurement_docs(container) -> list[str]:
    db = container.session_factory()
    try:
        existing = {document.title for document in container.ingestion_service.repository.list_documents(db)}
        indexed: list[str] = []
        for path in sorted((PROJECT_ROOT / "data").iterdir(), key=lambda item: item.name):
            if not path.is_file() or not path.name.startswith(PROCUREMENT_DOC_PREFIX):
                continue
            indexed.append(path.name)
            if path.name in existing:
                continue
            response = container.ingestion_service.submit_ingestion(
                db,
                name=path.name,
                data=path.read_bytes(),
                allowed_roles="employee,procurement,admin",
                tags="baseline,procurement",
                source_path=str(path),
            )
            db.commit()
            container.ingestion_service.run_indexing_task(response.task_id, raise_on_failure=True)
        return indexed
    finally:
        db.close()


@contextmanager
def _retrieval_pipeline(container, pipeline: str):
    if pipeline != "bm25_only":
        yield
        return

    service = container.retrieval_service
    original = service.retrieve

    def bm25_only(self, db, *, query: str, user_role: str, top_k: int, plan=None):
        started = perf_counter()
        plan = plan or {}
        variants = self.build_query_variants(query, plan)
        source_type_hints = [str(item) for item in plan.get("source_type_hints", [])]
        document_hints = [str(item) for item in plan.get("document_hints", [])]
        records = self._load_accessible_chunks(db, user_role=user_role)
        records = self._filter_accessible_chunks_for_task(
            records,
            task_mode=str(plan.get("task_mode", "procurement_fit_review")),
            document_hints=document_hints,
        )
        candidates = self._bm25_retrieve(
            variants=variants,
            records=records,
            candidate_limit=max(top_k * 4, 12),
            source_type_hints=source_type_hints,
            document_hints=document_hints,
        )
        selected = _select_top_chunks(candidates, top_k=top_k)
        return selected, {
            "strategy": "bm25_only",
            "query_variants": variants,
            "bm25_candidate_count": len(candidates),
            "semantic_candidate_count": 0,
            "rrf_merged_candidate_count": 0,
            "selected_titles": list(dict.fromkeys(item.document_title for item in selected)),
            "latency_ms": {"total_ms": round((perf_counter() - started) * 1000, 2)},
            "cache": {"enabled": False, "hit": False, "source": "disabled_for_ablation"},
        }

    service.retrieve = MethodType(bm25_only, service)
    try:
        yield
    finally:
        service.retrieve = original


def _metric_delta(after: dict[str, object], before: dict[str, object], key: str) -> int | float:
    return round(float(after.get(key, 0)) - float(before.get(key, 0)), 4)


def _run_pipeline(
    args: argparse.Namespace,
    *,
    pipeline: str,
    cases: list[ProcurementReviewEvalCase],
) -> tuple[dict[str, object], list[dict[str, object]]]:
    use_real_model = pipeline == "full_agent"
    container = _build_container(args, use_real_model=use_real_model)
    service = ProcurementBenchmarkService(container.project_service)
    db = container.session_factory()
    rows: list[dict[str, object]] = []
    pipeline_started = perf_counter()
    try:
        with _retrieval_pipeline(container, pipeline):
            for index, case in enumerate(cases, start=1):
                before = dict(container.agent_service.llm_client.runtime_info()["metrics"])
                started = perf_counter()
                result = service._run_case(db, case, top_k=args.top_k)
                after = dict(container.agent_service.llm_client.runtime_info()["metrics"])
                row = result.model_dump(mode="json")
                row.update(
                    {
                        "pipeline": pipeline,
                        "elapsed_ms": round((perf_counter() - started) * 1000, 2),
                        "llm_requests": int(_metric_delta(after, before, "requests")),
                        "llm_successes": int(_metric_delta(after, before, "successes")),
                        "llm_failures": int(_metric_delta(after, before, "failures")),
                        "llm_retries": int(_metric_delta(after, before, "retries")),
                        "llm_fallbacks": int(_metric_delta(after, before, "fallbacks")),
                        "prompt_tokens": int(_metric_delta(after, before, "prompt_tokens")),
                        "completion_tokens": int(_metric_delta(after, before, "completion_tokens")),
                        "total_tokens": int(_metric_delta(after, before, "total_tokens")),
                        "estimated_cost_usd": _metric_delta(after, before, "estimated_cost_usd"),
                    }
                )
                rows.append(row)
                print(
                    f"[portfolio-eval] pipeline={pipeline} case={index}/{len(cases)} "
                    f"id={case.case_id} passed={result.passed} llm_requests={row['llm_requests']}",
                    flush=True,
                )
    finally:
        db.close()
        engine = container.session_factory.kw.get("bind")
        if engine is not None:
            engine.dispose()

    model_cases = sum(1 for row in rows if int(row["llm_requests"]) > 0)
    model_success_cases = sum(1 for row in rows if int(row["llm_successes"]) > 0)
    denominator = max(len(rows), 1)
    summary = {
        "case_count": len(rows),
        "passed_count": sum(bool(row["passed"]) for row in rows),
        "pass_rate": round(sum(bool(row["passed"]) for row in rows) / denominator, 4),
        "pass_rate_95ci": rounded_interval(wilson_interval(sum(bool(row["passed"]) for row in rows), len(rows))),
        "required_tag_recall": round(sum(float(row["required_tag_recall"]) for row in rows) / denominator, 4),
        "required_missing_recall": round(
            sum(float(row["required_missing_recall"]) for row in rows) / denominator,
            4,
        ),
        "citation_match_rate": round(sum(bool(row["citation_match"]) for row in rows) / denominator, 4),
        "forbidden_tag_violation_rate": round(
            sum(bool(row["forbidden_tag_violations"]) for row in rows) / denominator,
            4,
        ),
        "model_case_coverage": round(model_cases / denominator, 4),
        "model_case_success_rate": round(model_success_cases / max(model_cases, 1), 4),
        "llm_requests": sum(int(row["llm_requests"]) for row in rows),
        "llm_successes": sum(int(row["llm_successes"]) for row in rows),
        "llm_failures": sum(int(row["llm_failures"]) for row in rows),
        "llm_retries": sum(int(row["llm_retries"]) for row in rows),
        "llm_fallbacks": sum(int(row["llm_fallbacks"]) for row in rows),
        "prompt_tokens": sum(int(row["prompt_tokens"]) for row in rows),
        "completion_tokens": sum(int(row["completion_tokens"]) for row in rows),
        "total_tokens": sum(int(row["total_tokens"]) for row in rows),
        "estimated_cost_usd": round(sum(float(row["estimated_cost_usd"]) for row in rows), 8),
        "estimated_cost_per_case_usd": round(
            sum(float(row["estimated_cost_usd"]) for row in rows) / denominator,
            8,
        ),
        "average_case_latency_ms": round(sum(float(row["elapsed_ms"]) for row in rows) / denominator, 2),
        "case_latency_p50_ms": round(percentile([float(row["elapsed_ms"]) for row in rows], 0.5), 2),
        "case_latency_p95_ms": round(percentile([float(row["elapsed_ms"]) for row in rows], 0.95), 2),
        "elapsed_seconds": round(perf_counter() - pipeline_started, 2),
    }
    return summary, rows


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    fieldnames = [
        "pipeline",
        "case_id",
        "scenario_type",
        "passed",
        "required_tag_recall",
        "required_missing_recall",
        "citation_match",
        "forbidden_tag_violations",
        "forbidden_missing_violations",
        "actual_tags",
        "actual_missing_materials",
        "cited_titles",
        "llm_requests",
        "llm_successes",
        "llm_failures",
        "llm_retries",
        "llm_fallbacks",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "estimated_cost_usd",
        "elapsed_ms",
        "trace_id",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            serialized = dict(row)
            for key in (
                "forbidden_tag_violations",
                "forbidden_missing_violations",
                "actual_tags",
                "actual_missing_materials",
                "cited_titles",
            ):
                serialized[key] = json.dumps(serialized.get(key, []), ensure_ascii=False)
            writer.writerow({key: serialized.get(key, "") for key in fieldnames})


def _write_markdown(path: Path, payload: dict[str, object]) -> None:
    lines = [
        "# Portfolio Evaluation Summary",
        "",
        f"- Generated at: `{payload['generated_at']}`",
        f"- Model: `{payload['model']}`",
        f"- Embedding: `{payload['embedding_model']}`",
        f"- Cases: `{payload['case_count']}` stratified cases",
        "",
        "| Pipeline | Pass Rate (95% CI) | Tag Recall | Missing Recall | Citation Match | Calls / Fallbacks | Tokens | p50 / p95 Latency |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, metrics in payload["pipelines"].items():
        lines.append(
            f"| {name} | {metrics['pass_rate']:.1%} ({metrics['pass_rate_95ci'][0]:.1%}–{metrics['pass_rate_95ci'][1]:.1%}) | {metrics['required_tag_recall']:.1%} | "
            f"{metrics['required_missing_recall']:.1%} | {metrics['citation_match_rate']:.1%} | "
            f"{metrics['llm_requests']} / {metrics['llm_fallbacks']} | {metrics['total_tokens']} | "
            f"{metrics['case_latency_p50_ms']:.0f} / {metrics['case_latency_p95_ms']:.0f} ms |"
        )
    lines.extend(
        [
            "",
            "`bm25_only` and `hybrid_rrf` use deterministic generation so the retrieval change is reproducible. "
            "`full_agent` uses the configured real model. Per-case LLM request, success, failure, token and latency "
            "fields make any deterministic gate or fallback visible.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run reproducible portfolio evaluation on stratified procurement cases."
    )
    parser.add_argument("--database-url", default=os.getenv("PORTFOLIO_EVAL_DATABASE_URL", ""))
    parser.add_argument("--api-base", default=os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE", ""))
    parser.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", ""))
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    parser.add_argument("--embedding-model", default=os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5"))
    parser.add_argument("--embedding-device", default=os.getenv("EMBEDDING_DEVICE", "cpu"))
    parser.add_argument("--max-cases", type=int, default=20)
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--timeout-seconds", type=float, default=45.0)
    parser.add_argument("--max-output-tokens", type=int, default=700)
    parser.add_argument("--pipelines", nargs="+", choices=SUPPORTED_PIPELINES, default=list(SUPPORTED_PIPELINES))
    parser.add_argument("--allow-real-model", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "artifacts" / "evaluation" / "latest")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("--database-url or PORTFOLIO_EVAL_DATABASE_URL is required (PostgreSQL/pgvector).")
    if "full_agent" in args.pipelines and (not args.allow_real_model or not args.api_key or not args.api_base):
        parser.error("full_agent requires --allow-real-model plus OPENAI_API_KEY and OPENAI_BASE_URL.")
    args.runtime_dir = args.output_dir / "runtime"
    return args


def main() -> None:
    args = parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    args.runtime_dir.mkdir(parents=True, exist_ok=True)
    _run_migrations(args.database_url)

    ingestion_container = _build_container(args, use_real_model=False)
    try:
        documents = _ingest_procurement_docs(ingestion_container)
    finally:
        engine = ingestion_container.session_factory.kw.get("bind")
        if engine is not None:
            engine.dispose()

    cases = select_stratified_cases(max(args.max_cases, 1))
    payload: dict[str, object] = {
        "benchmark_version": "portfolio_procurement_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "database_backend": "postgresql_pgvector",
        "model": args.model,
        "embedding_model": args.embedding_model,
        "embedding_dimensions": 512,
        "case_count": len(cases),
        "case_ids": [case.case_id for case in cases],
        "scenario_breakdown": {
            scenario: sum(case.scenario_type == scenario for case in cases) for scenario in SCENARIO_ORDER
        },
        "documents": documents,
        "pipelines": {},
    }
    all_rows: list[dict[str, object]] = []
    for pipeline in args.pipelines:
        summary, rows = _run_pipeline(args, pipeline=pipeline, cases=cases)
        payload["pipelines"][pipeline] = summary
        all_rows.extend(rows)

    json_path = args.output_dir / "portfolio_evaluation.json"
    csv_path = args.output_dir / "portfolio_case_results.csv"
    md_path = args.output_dir / "portfolio_summary.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_csv(csv_path, all_rows)
    _write_markdown(md_path, payload)
    print(f"[portfolio-eval] json={json_path}")
    print(f"[portfolio-eval] csv={csv_path}")
    print(f"[portfolio-eval] summary={md_path}")


if __name__ == "__main__":
    main()
