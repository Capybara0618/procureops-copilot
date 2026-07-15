from __future__ import annotations

# ruff: noqa: E402 -- this script is runnable directly from the repository root.

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter
from typing import TypedDict


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.evaluation.statistics import bootstrap_interval, percentile, rounded_interval, wilson_interval
from app.services.retrieval.rerankers import _select_top_chunks
from evaluate_portfolio import _build_container, _ingest_procurement_docs, _run_migrations


QUERY_STYLES = ("keyword", "paraphrase", "noisy", "multi_signal")
PIPELINES = ("bm25_only", "hybrid_rrf", "adaptive")


class HeldoutCase(TypedDict):
    case_id: str
    query_style: str
    query: str
    acceptable_titles: list[str]
    rationale: str


def _load_heldout_cases(path: Path, *, max_cases: int) -> list[HeldoutCase]:
    cases: list[HeldoutCase] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        payload = json.loads(line)
        missing = {"case_id", "query_style", "query", "acceptable_titles"} - payload.keys()
        if missing:
            raise ValueError(f"{path}:{line_number} missing fields: {sorted(missing)}")
        if payload["query_style"] not in QUERY_STYLES:
            raise ValueError(f"{path}:{line_number} unknown query_style={payload['query_style']}")
        cases.append(payload)
    if not cases:
        raise ValueError(f"No held-out cases found in {path}")
    return cases[: max(max_cases, 1)]


def _rank_metrics(returned: list[str], acceptable: tuple[str, ...]) -> tuple[float, float, float]:
    accepted = set(acceptable)
    hit1 = float(bool(returned) and returned[0] in accepted)
    hit5 = float(any(title in accepted for title in returned[:5]))
    mrr = next((1.0 / rank for rank, title in enumerate(returned, 1) if title in accepted), 0.0)
    return hit1, hit5, mrr


def _retrieve(container, db, *, pipeline: str, query: str, top_k: int):
    plan = {
        "task_mode": "procurement_fit_review",
        "query_variants": [],
        "source_type_hints": [],
        "document_hints": [],
        "domain_labels": ["hard_retrieval_ablation"],
        "retrieval_strategy": pipeline,
    }
    if pipeline == "hybrid_rrf":
        return container.retrieval_service.retrieve(
            db,
            query=query,
            user_role="procurement",
            top_k=top_k,
            plan=plan,
        )

    service = container.retrieval_service
    variants = service.build_query_variants(query, plan)
    records = service._load_accessible_chunks(db, user_role="procurement")
    records = service._filter_accessible_chunks_for_task(
        records,
        task_mode="procurement_fit_review",
        document_hints=[],
    )
    candidates = service._bm25_retrieve(
        variants=variants,
        records=records,
        candidate_limit=max(top_k * 6, 12),
        source_type_hints=[],
        document_hints=[],
    )
    return _select_top_chunks(candidates, top_k=top_k), {"strategy": "bm25_only"}


def _average(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def _summarize(rows: list[dict[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for pipeline in PIPELINES:
        selected = [row for row in rows if row["pipeline"] == pipeline]
        by_style: dict[str, object] = {}
        for style in QUERY_STYLES:
            styled = [row for row in selected if row["query_style"] == style]
            by_style[style] = {
                metric: _average([float(row[metric]) for row in styled]) for metric in ("hit@1", "hit@5", "mrr")
            }
        result[pipeline] = {
            "case_count": len(selected),
            **{metric: _average([float(row[metric]) for row in selected]) for metric in ("hit@1", "hit@5", "mrr")},
            "average_latency_ms": round(
                sum(float(row["elapsed_ms"]) for row in selected) / max(len(selected), 1),
                2,
            ),
            "latency_p50_ms": round(percentile([float(row["elapsed_ms"]) for row in selected], 0.5), 2),
            "latency_p95_ms": round(percentile([float(row["elapsed_ms"]) for row in selected], 0.95), 2),
            "hit@1_95ci": rounded_interval(
                wilson_interval(sum(int(float(row["hit@1"])) for row in selected), len(selected))
            ),
            "hit@5_95ci": rounded_interval(
                wilson_interval(sum(int(float(row["hit@5"])) for row in selected), len(selected))
            ),
            "mrr_95ci": rounded_interval(bootstrap_interval([float(row["mrr"]) for row in selected])),
            "selected_strategy_breakdown": dict(Counter(str(row["selected_strategy"]) for row in selected)),
            "by_query_style": by_style,
            "failed_case_ids": [row["case_id"] for row in selected if float(row["hit@5"]) == 0.0],
        }
    return result


def _write_outputs(output_dir: Path, payload: dict[str, object], rows: list[dict[str, object]]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "retrieval_hard_result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (output_dir / "retrieval_hard_cases.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        "# Hard Retrieval Ablation",
        "",
        "This benchmark isolates retrieval from answer generation and uses a manually curated held-out JSONL set.",
        "Queries and acceptable-document labels are versioned independently from the synthetic business-case generator.",
        "",
        "| Pipeline | Hit@1 (95% CI) | Hit@5 (95% CI) | MRR (95% CI) | p50 / p95 latency (ms) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for pipeline, metrics in payload["pipelines"].items():
        lines.append(
            f"| {pipeline} | {metrics['hit@1']:.1%} ({metrics['hit@1_95ci'][0]:.1%}–{metrics['hit@1_95ci'][1]:.1%}) | "
            f"{metrics['hit@5']:.1%} ({metrics['hit@5_95ci'][0]:.1%}–{metrics['hit@5_95ci'][1]:.1%}) | "
            f"{metrics['mrr']:.4f} ({metrics['mrr_95ci'][0]:.4f}–{metrics['mrr_95ci'][1]:.4f}) | "
            f"{metrics['latency_p50_ms']:.2f} / {metrics['latency_p95_ms']:.2f} |"
        )
    lines.extend(["", "## Query-style breakdown", ""])
    for pipeline, metrics in payload["pipelines"].items():
        lines.extend([f"### {pipeline}", "", "| Style | Hit@1 | Hit@5 | MRR |", "| --- | ---: | ---: | ---: |"])
        for style, style_metrics in metrics["by_query_style"].items():
            lines.append(
                f"| {style} | {style_metrics['hit@1']:.1%} | {style_metrics['hit@5']:.1%} | "
                f"{style_metrics['mrr']:.4f} |"
            )
        lines.append("")
    (output_dir / "retrieval_hard_summary.md").write_text("\n".join(lines), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a realistic BM25 vs hybrid retrieval ablation.")
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "artifacts" / "evaluation" / "retrieval_hard")
    parser.add_argument("--runtime-dir", type=Path, default=PROJECT_ROOT / ".runtime" / "retrieval_hard")
    parser.add_argument("--embedding-model", default="BAAI/bge-small-zh-v1.5")
    parser.add_argument("--embedding-device", default="cpu")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--max-cases", type=int, default=30)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=PROJECT_ROOT / "data" / "evaluation" / "retrieval_heldout_v1.jsonl",
    )
    # Kept compatible with the shared container builder; this evaluation never calls an LLM.
    parser.add_argument("--api-base", default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--model", default="gpt-4o-mini")
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    parser.add_argument("--max-output-tokens", type=int, default=256)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.runtime_dir = args.runtime_dir.resolve()
    dataset_path = args.dataset.resolve()
    dataset_label = (
        dataset_path.relative_to(PROJECT_ROOT).as_posix()
        if dataset_path.is_relative_to(PROJECT_ROOT)
        else str(dataset_path)
    )
    cases = _load_heldout_cases(dataset_path, max_cases=args.max_cases)
    _run_migrations(args.database_url)
    container = _build_container(args, use_real_model=False)
    documents = _ingest_procurement_docs(container)
    db = container.session_factory()
    rows: list[dict[str, object]] = []
    started = perf_counter()
    try:
        for pipeline in PIPELINES:
            for index, case in enumerate(cases):
                style = case["query_style"]
                query = case["query"]
                case_started = perf_counter()
                chunks, retrieval_debug = _retrieve(container, db, pipeline=pipeline, query=query, top_k=args.top_k)
                returned = list(dict.fromkeys(chunk.document_title for chunk in chunks))
                acceptable = tuple(case["acceptable_titles"])
                hit1, hit5, mrr = _rank_metrics(returned, acceptable)
                rows.append(
                    {
                        "pipeline": pipeline,
                        "case_id": case["case_id"],
                        "rationale": case.get("rationale", ""),
                        "query_style": style,
                        "hit@1": hit1,
                        "hit@5": hit5,
                        "mrr": round(mrr, 4),
                        "elapsed_ms": round((perf_counter() - case_started) * 1000, 2),
                        "selected_strategy": str(retrieval_debug.get("strategy", pipeline)),
                        "acceptable_titles": " | ".join(acceptable),
                        "returned_titles": " | ".join(returned),
                        "query": query,
                    }
                )
                print(
                    f"[retrieval-hard] pipeline={pipeline} case={index + 1}/{len(cases)} "
                    f"id={case['case_id']} hit@5={hit5:.0f}",
                    flush=True,
                )
    finally:
        db.close()
        engine = container.session_factory.kw.get("bind")
        if engine is not None:
            engine.dispose()

    payload = {
        "benchmark_version": "procurement_heldout_retrieval_v1",
        "case_count": len(cases),
        "dataset_path": dataset_label,
        "query_style_breakdown": dict(Counter(case["query_style"] for case in cases)),
        "documents": documents,
        "embedding_model": args.embedding_model,
        "embedding_dimensions": 512,
        "label_policy": "manually curated acceptable-document sets, versioned separately from synthetic cases",
        "pipelines": _summarize(rows),
        "elapsed_seconds": round(perf_counter() - started, 2),
    }
    _write_outputs(args.output_dir.resolve(), payload, rows)
    print(json.dumps(payload["pipelines"], ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
