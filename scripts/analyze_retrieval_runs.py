from __future__ import annotations

# ruff: noqa: E402 -- executable directly from the repository root.

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.evaluation.statistics import (
    bootstrap_interval,
    cluster_bootstrap_interval,
    rounded_interval,
)


COMPLEX_QUERY_STYLES = {"implicit", "noisy", "multi_signal"}


def _project_relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _manifest_sha256(items: list[dict[str, object]]) -> str:
    payload = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _load_report(path: Path) -> dict[str, object]:
    report = json.loads(path.read_text(encoding="utf-8"))
    if report.get("suite") != "retrieval":
        raise ValueError(f"not a retrieval report: {path}")
    return report


def _single_pipeline(report: dict[str, object]) -> tuple[str, dict[str, object]]:
    pipelines = dict(report.get("pipelines", {}))
    if len(pipelines) != 1:
        raise ValueError("comparison reports must contain exactly one independently executed pipeline")
    return next(iter(pipelines.items()))


def _topic_key(row: dict[str, object]) -> str:
    if str(row.get("topic_signature", "")).strip():
        return str(row["topic_signature"])
    relevance = dict(row.get("relevant_documents", {}))
    labels = "|".join(f"{title}:{relevance[title]}" for title in sorted(relevance))
    return f"{row.get('task_mode', '')}::{labels}"


def _mean_metrics(
    rows: list[dict[str, object]],
    metric_names: tuple[str, ...],
) -> dict[str, float | int]:
    if not rows:
        return {"case_count": 0, **{metric: 0.0 for metric in metric_names}}
    return {
        "case_count": len(rows),
        **{metric: round(mean(float(row[metric]) for row in rows), 4) for metric in metric_names},
    }


def _topic_macro(
    rows: list[dict[str, object]],
    metric_names: tuple[str, ...],
) -> dict[str, float | int]:
    groups: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        groups[_topic_key(row)].append(row)
    topic_scores = [_mean_metrics(group, metric_names) for group in groups.values()]
    return {
        "topic_count": len(topic_scores),
        **{
            metric: round(mean(score[metric] for score in topic_scores), 4) if topic_scores else 0.0
            for metric in metric_names
        },
    }


def _breakdowns(rows: list[dict[str, object]], metric_names: tuple[str, ...]) -> dict[str, object]:
    by_domain: dict[str, dict[str, float | int]] = {}
    by_style: dict[str, dict[str, float | int]] = {}
    by_difficulty: dict[str, dict[str, float | int]] = {}
    for domain in sorted({str(row["task_mode"]) for row in rows}):
        by_domain[domain] = _mean_metrics([row for row in rows if row["task_mode"] == domain], metric_names)
    for style in sorted({str(row["query_style"]) for row in rows}):
        by_style[style] = _mean_metrics([row for row in rows if row["query_style"] == style], metric_names)
    for difficulty in sorted({str(row["difficulty"]) for row in rows}):
        by_difficulty[difficulty] = _mean_metrics(
            [row for row in rows if row["difficulty"] == difficulty],
            metric_names,
        )
    complex_rows = [row for row in rows if str(row["query_style"]) in COMPLEX_QUERY_STYLES]
    return {
        "case_macro": _mean_metrics(rows, metric_names),
        "topic_macro": _topic_macro(rows, metric_names),
        "complex_query_macro": _mean_metrics(complex_rows, metric_names),
        "by_domain": by_domain,
        "by_query_style": by_style,
        "by_difficulty": by_difficulty,
    }


def _routing_metrics(rows: list[dict[str, object]]) -> dict[str, object]:
    semantic_count = sum(
        int(dict(row.get("retrieval_debug", {})).get("semantic_candidate_count", 0) or 0) > 0
        for row in rows
    )
    return {
        "semantic_invocation_count": semantic_count,
        "semantic_invocation_rate": round(semantic_count / max(len(rows), 1), 4),
        "semantic_skip_rate": round(1 - semantic_count / max(len(rows), 1), 4),
        "selected_strategy_counts": dict(
            Counter(str(row.get("selected_strategy", "")) for row in rows)
        ),
        "strategy_reason_counts": dict(
            Counter(str(row.get("strategy_reason", "")) for row in rows)
        ),
    }


def _paired_delta(
    baseline_rows: dict[str, dict[str, object]],
    candidate_rows: dict[str, dict[str, object]],
    metric: str,
) -> dict[str, object]:
    deltas = [
        float(candidate_rows[case_id][metric]) - float(baseline_rows[case_id][metric])
        for case_id in baseline_rows
    ]
    clustered_deltas: dict[str, list[float]] = defaultdict(list)
    for case_id in baseline_rows:
        clustered_deltas[_topic_key(baseline_rows[case_id])].append(
            float(candidate_rows[case_id][metric]) - float(baseline_rows[case_id][metric])
        )
    epsilon = 1e-9
    return {
        "mean": round(mean(deltas), 4),
        "paired_bootstrap_95ci": rounded_interval(bootstrap_interval(deltas), digits=4),
        "paired_cluster_bootstrap_95ci": rounded_interval(
            cluster_bootstrap_interval(list(clustered_deltas.values())),
            digits=4,
        ),
        "cluster_count": len(clustered_deltas),
        "wins": sum(delta > epsilon for delta in deltas),
        "ties": sum(abs(delta) <= epsilon for delta in deltas),
        "losses": sum(delta < -epsilon for delta in deltas),
    }


def _validate_protocol(
    *,
    manifest: dict[str, object] | None,
    reports: list[dict[str, object]],
) -> dict[str, object]:
    if manifest is None:
        return {"status": "not_supplied", "errors": [], "warnings": []}

    errors: list[str] = []
    warnings: list[str] = []
    dataset_lock = dict(manifest.get("dataset", {}))
    config_lock = dict(manifest.get("locked_configuration", {}))
    expected_pipelines = set(config_lock.get("pipelines", []))
    manifest_hashes = {
        _manifest_sha256(list(report.get("knowledge_manifest", []))) for report in reports
    }
    if len(manifest_hashes) != 1:
        errors.append("knowledge manifests differ across independently executed reports")

    first_manifest = list(reports[0].get("knowledge_manifest", []))
    expected_manifest_hash = str(dict(manifest.get("corpus", {})).get("items_sha256", ""))
    if expected_manifest_hash and _manifest_sha256(first_manifest) != expected_manifest_hash:
        errors.append("knowledge manifest does not match the sealed corpus hash")

    source_manifests = [
        list(dict(report.get("runtime", {})).get("evaluation_source_manifest", []))
        for report in reports
    ]
    source_manifest_hashes = {
        _manifest_sha256(source_manifest) for source_manifest in source_manifests
    }
    if len(source_manifest_hashes) != 1:
        errors.append("evaluation source manifests differ across independently executed reports")
    expected_sources = list(manifest.get("evaluation_sources", []))
    if expected_sources and source_manifests[0] != expected_sources:
        errors.append("evaluation source files do not match the sealed source lock")

    locked_runtime_fields = {
        "top_k": config_lock.get("top_k"),
        "embedding_backend": config_lock.get("embedding_backend"),
        "embedding_model": config_lock.get("embedding_model"),
        "embedding_model_revision": config_lock.get("embedding_model_revision"),
        "embedding_dimensions": config_lock.get("embedding_dimensions"),
        "reranker_enabled": config_lock.get("reranker_enabled"),
        "fusion_policy_version": config_lock.get("fusion_policy"),
        "routing_policy_version": config_lock.get("routing_policy"),
        "rrf_k": config_lock.get("rrf_k"),
    }
    for report in reports:
        pipeline, _ = _single_pipeline(report)
        runtime = dict(report.get("runtime", {}))
        dataset = dict(report.get("dataset", {}))
        if runtime.get("sealed_run") is not True:
            errors.append(f"{pipeline}: report was not produced in sealed-run mode")
        if dict(runtime.get("protocol_validation", {})).get("status") != "passed":
            errors.append(f"{pipeline}: in-process protocol validation did not pass")
        if str(dataset.get("sha256", "")) != str(dataset_lock.get("sha256", "")):
            errors.append(f"{pipeline}: dataset SHA does not match manifest")
        if expected_pipelines and pipeline not in expected_pipelines:
            errors.append(f"{pipeline}: pipeline not listed in manifest")
        for key, expected in locked_runtime_fields.items():
            if expected is None:
                continue
            if key not in runtime:
                warnings.append(f"{pipeline}: report does not expose locked field {key}")
            elif runtime[key] != expected:
                errors.append(f"{pipeline}: {key}={runtime[key]!r}, expected {expected!r}")
        expected_weights = dict(config_lock.get("rrf_weights", {}))
        if expected_weights and dict(runtime.get("rrf_weights", {})) != expected_weights:
            errors.append(f"{pipeline}: RRF weights do not match manifest")

    status = "failed" if errors else ("partial" if warnings else "passed")
    return {
        "status": status,
        "errors": sorted(set(errors)),
        "warnings": sorted(set(warnings)),
        "knowledge_manifest_sha256": next(iter(manifest_hashes), ""),
        "evaluation_source_manifest_sha256": next(iter(source_manifest_hashes), ""),
    }


def analyze(
    baseline_path: Path,
    candidate_paths: list[Path],
    *,
    manifest: dict[str, object] | None = None,
) -> dict[str, object]:
    baseline = _load_report(baseline_path)
    baseline_pipeline, baseline_summary = _single_pipeline(baseline)
    top_k = int(dict(baseline["runtime"])["top_k"])
    metric_names = (f"recall_at_{top_k}", f"ndcg_at_{top_k}", "reciprocal_rank")
    baseline_rows = {str(row["case_id"]): row for row in baseline["cases"]}

    comparisons: list[dict[str, object]] = []
    for path in candidate_paths:
        candidate = _load_report(path)
        candidate_pipeline, candidate_summary = _single_pipeline(candidate)
        if candidate["dataset"]["sha256"] != baseline["dataset"]["sha256"]:
            raise ValueError(f"dataset SHA mismatch: {path}")
        if int(candidate["runtime"]["top_k"]) != top_k:
            raise ValueError(f"top-k mismatch: {path}")
        candidate_rows = {str(row["case_id"]): row for row in candidate["cases"]}
        if candidate_rows.keys() != baseline_rows.keys():
            raise ValueError(f"case-id mismatch: {path}")

        comparisons.append(
            {
                "label": path.parent.name,
                "path": _project_relative(path),
                "pipeline": candidate_pipeline,
                "runtime": candidate["runtime"],
                "quality": _breakdowns(list(candidate_rows.values()), metric_names),
                "routing": _routing_metrics(list(candidate_rows.values())),
                "paired_delta_vs_baseline": {
                    metric: _paired_delta(baseline_rows, candidate_rows, metric) for metric in metric_names
                },
                "latency": {
                    "average_ms": candidate_summary["latency_average_ms"],
                    "p95_ms": candidate_summary["latency_p95_ms"],
                    "average_ratio_vs_baseline": round(
                        float(candidate_summary["latency_average_ms"])
                        / max(float(baseline_summary["latency_average_ms"]), 1e-9),
                        3,
                    ),
                },
            }
        )

    recall_metric, ndcg_metric, _ = metric_names
    baseline_analysis = {
        "label": baseline_path.parent.name,
        "path": _project_relative(baseline_path),
        "pipeline": baseline_pipeline,
        "runtime": baseline["runtime"],
        "quality": _breakdowns(list(baseline_rows.values()), metric_names),
        "routing": _routing_metrics(list(baseline_rows.values())),
        "latency": {
            "average_ms": baseline_summary["latency_average_ms"],
            "p95_ms": baseline_summary["latency_p95_ms"],
        },
    }
    recommended = max(
        [baseline_analysis, *comparisons],
        key=lambda item: (
            item["quality"]["case_macro"][recall_metric],
            item["quality"]["topic_macro"][recall_metric],
            item["quality"]["case_macro"][ndcg_metric],
            -item["latency"]["p95_ms"],
        ),
    )
    report = {
        "analysis_version": "retrieval_run_comparison_v3",
        "dataset": baseline["dataset"],
        "top_k": top_k,
        "baseline": baseline_analysis,
        "comparisons": comparisons,
        "recommended_by_locked_rule": recommended["label"],
        "selection_rule": (
            "maximize case-macro Recall, then topic-macro Recall, then case-macro nDCG, "
            "then minimize independently measured P95 latency"
        ),
        "protocol_validation": _validate_protocol(
            manifest=manifest,
            reports=[baseline, *[_load_report(path) for path in candidate_paths]],
        ),
    }
    if manifest is not None:
        margin = float(
            dict(manifest.get("preregistered_reporting", {})).get(
                "adaptive_noninferiority_margin_recall_at_5",
                -0.02,
            )
        )
        for comparison in comparisons:
            recall_delta = dict(comparison["paired_delta_vs_baseline"][recall_metric])
            lower = float(recall_delta["paired_cluster_bootstrap_95ci"][0])
            comparison["noninferiority_vs_baseline"] = {
                "metric": recall_metric,
                "margin": margin,
                "ci_lower_bound": lower,
                "ci_method": "paired_cluster_bootstrap_by_topic_signature",
                "passed": lower >= margin,
            }
    return report


def _write_markdown(path: Path, report: dict[str, object]) -> None:
    top_k = report["top_k"]
    recall_metric = f"recall_at_{top_k}"
    ndcg_metric = f"ndcg_at_{top_k}"
    lines = [
        "# Retrieval Run Comparison",
        "",
        f"- Dataset SHA-256: `{report['dataset']['sha256']}`",
        f"- Cases: `{report['dataset']['case_count']}`",
        f"- Recommended run: `{report['recommended_by_locked_rule']}`",
        f"- Rule: {report['selection_rule']}",
        f"- Protocol validation: `{report['protocol_validation']['status']}`",
        "",
        "| Run | Recall | nDCG | MRR | Topic Recall | Semantic calls | Avg ms | P95 ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    rows = [report["baseline"], *report["comparisons"]]
    for row in rows:
        quality = row["quality"]
        latency = row["latency"]
        routing = row["routing"]
        lines.append(
            f"| {row['label']} | {quality['case_macro'][recall_metric]:.4f} | "
            f"{quality['case_macro'][ndcg_metric]:.4f} | {quality['case_macro']['reciprocal_rank']:.4f} | "
            f"{quality['topic_macro'][recall_metric]:.4f} | "
            f"{float(routing['semantic_invocation_rate']):.1%} | "
            f"{float(latency['average_ms']):.2f} | "
            f"{float(latency['p95_ms']):.2f} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare independently executed retrieval benchmark reports.")
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidates", type=Path, nargs="+", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = args.output_dir if args.output_dir.is_absolute() else PROJECT_ROOT / args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    baseline = args.baseline if args.baseline.is_absolute() else PROJECT_ROOT / args.baseline
    candidates = [path if path.is_absolute() else PROJECT_ROOT / path for path in args.candidates]
    if args.manifest:
        manifest_path = args.manifest if args.manifest.is_absolute() else PROJECT_ROOT / args.manifest
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = None
    report = analyze(baseline, candidates, manifest=manifest)
    json_path = output_dir / "retrieval_run_comparison_v3.json"
    markdown_path = output_dir / "retrieval_run_comparison_v3.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_markdown(markdown_path, report)
    print(f"[retrieval-analysis] result={json_path}")
    print(f"[retrieval-analysis] summary={markdown_path}")


if __name__ == "__main__":
    main()
