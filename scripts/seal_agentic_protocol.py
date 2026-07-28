from __future__ import annotations

# ruff: noqa: E402 -- executable directly from the repository root.

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.evaluation.rag_benchmark import load_agentic_rag_benchmark
from scripts import evaluate_agentic_rag as evaluator


def _relative(path: Path) -> str:
    return str(path.resolve().relative_to(PROJECT_ROOT))


def _git(*args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Freeze an Agentic RAG evaluation protocol before its first formal run."
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--preflight", type=Path, required=True)
    parser.add_argument("--reference", type=Path, nargs="*", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--embedding-model",
        default="BAAI/bge-small-zh-v1.5",
    )
    parser.add_argument("--embedding-revision", required=True)
    parser.add_argument("--embedding-dimensions", type=int, default=512)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dataset = (PROJECT_ROOT / args.dataset).resolve() if not args.dataset.is_absolute() else args.dataset
    preflight = (PROJECT_ROOT / args.preflight).resolve() if not args.preflight.is_absolute() else args.preflight
    references = [(PROJECT_ROOT / path).resolve() if not path.is_absolute() else path for path in args.reference]
    output = (PROJECT_ROOT / args.output).resolve() if not args.output.is_absolute() else args.output
    if output.exists():
        raise SystemExit(f"refusing to overwrite sealed protocol: {output}")

    preflight_report = json.loads(preflight.read_text(encoding="utf-8"))
    if preflight_report.get("valid") is not True:
        raise SystemExit("preflight report is not valid")
    dataset_sha256 = evaluator.common._sha256(dataset)
    if dataset_sha256 != str(dict(preflight_report.get("dataset", {})).get("sha256", "")):
        raise SystemExit("dataset changed after static preflight")

    cases = load_agentic_rag_benchmark(dataset)
    if not cases or any(case.split != "frozen_test" for case in cases):
        raise SystemExit("sealed dataset must contain only frozen_test cases")
    corpus_manifest = evaluator._knowledge_manifest()
    source_manifest = evaluator._evaluation_source_manifest()
    manifest = {
        "protocol_version": "agentic_sealed_v2",
        "suite": "agentic",
        "sealed_at": datetime.now(timezone.utc).isoformat(),
        "status_before_first_run": "sealed_author_curated_one_shot",
        "scope_note": (
            "Author-curated holdout for an internship portfolio, not a third-party blind benchmark. "
            "Corrective cases disclose a one-shot empty-retrieval fault fixture; natural cases are "
            "reported separately for the single-pass ablation."
        ),
        "dataset": {
            "path": _relative(dataset),
            "sha256": dataset_sha256,
            "case_count": len(cases),
            "split": "frozen_test",
            "domain_breakdown": dict(Counter(case.task_mode for case in cases)),
            "scenario_breakdown": dict(Counter(case.scenario_type for case in cases)),
            "difficulty_breakdown": dict(Counter(case.difficulty for case in cases)),
            "controlled_recovery_cases": sum(bool(case.control_fixture) for case in cases),
            "annotation_version": "v4.0",
        },
        "static_preflight": {
            "path": _relative(preflight),
            "sha256": evaluator.common._sha256(preflight),
            "validation_version": preflight_report.get("validation_version"),
        },
        "development_references": [
            {
                "path": _relative(path),
                "sha256": evaluator.common._sha256(path),
            }
            for path in references
        ],
        "corpus": {
            "document_count": len(corpus_manifest),
            "items_sha256": evaluator._manifest_sha256(corpus_manifest),
        },
        "locked_configuration": {
            "model_mode": "deterministic_fallback",
            "top_k": args.top_k,
            "embedding_backend": "sentence_transformer",
            "embedding_model": args.embedding_model,
            "embedding_model_revision": args.embedding_revision,
            "embedding_dimensions": args.embedding_dimensions,
            "reranker_enabled": False,
            "fusion_policy": "document_rrf_v2",
            "routing_policy": "adaptive_investigation_v4",
            "rrf_k": 60,
            "rrf_weights": {"bm25": 1.0, "semantic": 1.0},
            "control_fixture": "one_shot_empty_retrieval",
            "single_pass_baseline": "single_pass_adaptive_rag",
        },
        "preregistered_reporting": {
            "primary_metric": "Agent control-contract pass rate with Wilson 95% CI",
            "causal_recovery_contract": [
                "exactly one observation_evidence_gap revision on the injected target investigation",
                "retry query differs from first query",
                "retry selects hybrid_rrf with real semantic candidates",
                "the same investigation recovers from missing to supported",
                "retry adds expected evidence and final evidence groups are complete",
            ],
            "comparison_contract": "compare_evidence must cover every expected evidence group",
            "natural_case_ablation": (
                "bounded Agentic RAG versus one single-pass Adaptive retrieval on identical input; "
                "controlled fault-injection cases are excluded from the natural-case headline"
            ),
            "required_breakdowns": ["overall", "domain", "scenario"],
            "no_post_result_retuning": True,
        },
        "evaluation_sources": source_manifest,
        "environment_lock": {
            "git_head_before_run": _git("rev-parse", "HEAD"),
            "git_worktree_dirty_before_run": bool(_git("status", "--porcelain")),
            "evaluation_source_manifest_sha256": evaluator._manifest_sha256(source_manifest),
            "uv_lock_sha256": evaluator.common._sha256(PROJECT_ROOT / "uv.lock"),
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "output": str(output),
                "dataset_sha256": dataset_sha256,
                "corpus_sha256": manifest["corpus"]["items_sha256"],
                "source_manifest_sha256": manifest["environment_lock"]["evaluation_source_manifest_sha256"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
