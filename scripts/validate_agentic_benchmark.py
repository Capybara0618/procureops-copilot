from __future__ import annotations

# ruff: noqa: E402 -- executable directly from the repository root.

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.evaluation.rag_benchmark import load_agentic_rag_benchmark
from app.services.agent.llm import LLMClient


DOMAIN_TOOLS = {
    "procurement_fit_review": {"inspect_supplier_profile", "search_knowledge"},
    "legal_contract_review": {
        "inspect_contract_changes",
        "search_knowledge",
        "compare_evidence",
    },
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalize_query(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return "".join(char for char in normalized if char.isalnum() or "\u4e00" <= char <= "\u9fff")


def _template_query(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = re.sub(r"\d+(?:\.\d+)?%?", "<n>", normalized)
    normalized = re.sub(r"[a-z0-9._+-]+@[a-z0-9.-]+", "<email>", normalized)
    return "".join(char for char in normalized if char.isalnum() or "\u4e00" <= char <= "\u9fff" or char in "<>")


def _corpus_manifest() -> list[dict[str, object]]:
    return [
        {"title": path.name, "sha256": _sha256(path), "bytes": path.stat().st_size}
        for path in sorted((PROJECT_ROOT / "data").iterdir(), key=lambda item: item.name)
        if path.is_file() and path.name.startswith(("采购核心-", "法务核心-"))
    ]


def _manifest_sha256(items: list[dict[str, object]]) -> str:
    payload = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate(
    sealed_path: Path,
    reference_paths: list[Path],
    *,
    expected_cases: int,
    expected_domain_cases: int,
    expected_scenarios: dict[str, int],
) -> dict[str, object]:
    sealed = load_agentic_rag_benchmark(sealed_path)
    references = [case for reference_path in reference_paths for case in load_agentic_rag_benchmark(reference_path)]
    errors: list[str] = []
    if len(sealed) != expected_cases:
        errors.append(f"expected {expected_cases} sealed cases, got {len(sealed)}")

    domain_counts = Counter(case.task_mode for case in sealed)
    if set(domain_counts) != set(DOMAIN_TOOLS) or any(
        count != expected_domain_cases for count in domain_counts.values()
    ):
        errors.append(f"expected {expected_domain_cases} cases per domain, got {dict(domain_counts)}")
    scenario_counts = Counter(case.scenario_type for case in sealed)
    if dict(scenario_counts) != expected_scenarios:
        errors.append(f"scenario counts must be {expected_scenarios}, got {dict(scenario_counts)}")

    normalized = [_normalize_query(case.query) for case in sealed]
    templates = [_template_query(case.query) for case in sealed]
    reference_normalized = {_normalize_query(case.query) for case in references}
    reference_templates = {_template_query(case.query) for case in references}
    if len(normalized) != len(set(normalized)):
        errors.append("sealed set contains normalized exact query duplicates")
    if len(templates) != len(set(templates)):
        errors.append("sealed set contains normalized template query duplicates")
    exact_overlap = sorted(set(normalized) & reference_normalized)
    template_overlap = sorted(set(templates) & reference_templates)
    if exact_overlap:
        errors.append(f"sealed/reference exact query overlap: {len(exact_overlap)}")
    if template_overlap:
        errors.append(f"sealed/reference template query overlap: {len(template_overlap)}")

    planner_contract_rows: list[dict[str, object]] = []
    for case in sealed:
        allowed_tools = DOMAIN_TOOLS.get(case.task_mode, set())
        required = set(case.required_tools)
        forbidden = set(case.forbidden_tools)
        if case.split != "frozen_test":
            errors.append(f"{case.case_id}: split must be frozen_test")
        if required & forbidden:
            errors.append(f"{case.case_id}: required_tools overlap forbidden_tools")
        if not required.issubset(allowed_tools):
            errors.append(f"{case.case_id}: required tool is outside the domain allowlist")
        controlled_scenarios = {"corrective_retry", "controlled_recovery"}
        natural_scenarios = {
            "lexical_fast_path",
            "hybrid_first",
            "natural_single_theme",
            "natural_compositional",
        }
        if case.scenario_type in controlled_scenarios and case.expect_replan is not True:
            errors.append(f"{case.case_id}: controlled recovery must expect replan")
        if case.scenario_type in controlled_scenarios and case.control_fixture != {"kind": "one_shot_empty_retrieval"}:
            errors.append(f"{case.case_id}: corrective_retry requires the sealed one-shot retrieval fixture")
        if case.scenario_type not in controlled_scenarios and case.control_fixture:
            errors.append(f"{case.case_id}: control_fixture is only allowed for controlled recovery")
        if case.scenario_type in natural_scenarios and case.expect_replan is not False:
            errors.append(f"{case.case_id}: natural scenario must not expect replan")
        if case.task_mode == "legal_contract_review" and case.scenario_type == "hybrid_first":
            errors.append(f"{case.case_id}: legal policy is lexical-first, not hybrid-first")
        if case.scenario_type == "natural_single_theme" and len(case.evidence_title_groups) != 1:
            errors.append(f"{case.case_id}: natural_single_theme requires exactly one evidence group")
        if case.scenario_type == "natural_compositional" and len(case.evidence_title_groups) < 2:
            errors.append(f"{case.case_id}: natural_compositional requires at least two evidence groups")
        if (
            case.task_mode == "legal_contract_review"
            and case.scenario_type == "natural_compositional"
            and "compare_evidence" not in required
        ):
            errors.append(f"{case.case_id}: compositional legal cases require compare_evidence")
        if "compare_evidence" in required and len(case.evidence_title_groups) < 2:
            errors.append(f"{case.case_id}: compare_evidence requires at least two evidence groups")
        if case.minimum_citations < len(case.evidence_title_groups):
            errors.append(f"{case.case_id}: minimum_citations is below the number of evidence groups")
        if not case.source_basis:
            errors.append(f"{case.case_id}: source_basis is empty")
        evidence_titles = {title for group in case.evidence_title_groups for title in group}
        if not evidence_titles.issubset(set(case.source_basis)):
            errors.append(f"{case.case_id}: evidence titles must be listed in source_basis")
        for title in set(case.source_basis) | evidence_titles:
            if not (PROJECT_ROOT / "data" / title).is_file():
                errors.append(f"{case.case_id}: source document does not exist: {title}")
        if case.task_mode == "procurement_fit_review" and not isinstance(case.retrieval_context.get("supplier"), dict):
            errors.append(f"{case.case_id}: procurement context must include supplier facts")
        if case.task_mode == "legal_contract_review" and not any(
            key in case.retrieval_context for key in ("clause_differences", "clause_descriptions", "contract_snippets")
        ):
            errors.append(f"{case.case_id}: legal context must include contract-change evidence")

        _goal, deterministic_plan = LLMClient._fallback_investigation_plan(
            query=case.query,
            task_mode=case.task_mode,
            retrieval_context=case.retrieval_context,
        )
        planned_tools = [str(item.get("recommended_tool", "")) for item in deterministic_plan]
        planned_evidence_hints = {
            str(title)
            for item in deterministic_plan
            if item.get("recommended_tool") == "search_knowledge"
            for title in item.get("evidence_hints", [])
            if str(title).strip()
        }
        uncovered_groups = [
            list(group) for group in case.evidence_title_groups if not (set(group) & planned_evidence_hints)
        ]
        if not required.issubset(set(planned_tools)):
            errors.append(
                f"{case.case_id}: deterministic plan misses required tools {sorted(required - set(planned_tools))}"
            )
        if forbidden & set(planned_tools):
            errors.append(
                f"{case.case_id}: deterministic plan selects forbidden tools {sorted(forbidden & set(planned_tools))}"
            )
        if uncovered_groups:
            errors.append(f"{case.case_id}: deterministic plan cannot reach evidence groups {uncovered_groups}")
        search_items = [item for item in deterministic_plan if item.get("recommended_tool") == "search_knowledge"]
        if case.control_fixture and (
            not search_items
            or not (
                set(str(title) for title in search_items[0].get("evidence_hints", []))
                & {title for group in case.evidence_title_groups for title in group}
            )
        ):
            errors.append(f"{case.case_id}: controlled first search is not tied to expected evidence")
        planner_contract_rows.append(
            {
                "case_id": case.case_id,
                "planned_tools": planned_tools,
                "planned_search_count": len(search_items),
                "planned_evidence_hints": sorted(planned_evidence_hints),
                "uncovered_evidence_groups": uncovered_groups,
            }
        )

    corpus = _corpus_manifest()
    report = {
        "validation_version": "sealed_agentic_preflight_v2",
        "valid": not errors,
        "errors": errors,
        "dataset": {
            "path": str(sealed_path),
            "sha256": _sha256(sealed_path),
            "case_count": len(sealed),
        },
        "references": [
            {
                "path": str(path),
                "sha256": _sha256(path),
                "case_count": len(load_agentic_rag_benchmark(path)),
            }
            for path in reference_paths
        ],
        "domain_counts": dict(domain_counts),
        "scenario_counts": dict(scenario_counts),
        "exact_query_overlap_count": len(exact_overlap),
        "template_query_overlap_count": len(template_overlap),
        "planner_contract": {
            "valid": not any(row["uncovered_evidence_groups"] for row in planner_contract_rows),
            "cases": planner_contract_rows,
        },
        "corpus_manifest": corpus,
        "corpus_manifest_sha256": _manifest_sha256(corpus),
    }
    if errors:
        raise ValueError("agentic benchmark validation failed:\n- " + "\n- ".join(errors))
    return report


def _parse_scenarios(values: list[str]) -> dict[str, int]:
    parsed: dict[str, int] = {}
    for value in values:
        name, separator, raw_count = value.partition("=")
        if not separator or not name.strip():
            raise ValueError(f"invalid scenario count {value!r}; expected name=count")
        parsed[name.strip()] = int(raw_count)
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate an Agentic RAG holdout without executing the application.")
    parser.add_argument("--sealed", type=Path, required=True)
    parser.add_argument("--reference", type=Path, nargs="+", required=True)
    parser.add_argument("--expected-cases", type=int, default=24)
    parser.add_argument("--expected-domain-cases", type=int, default=12)
    parser.add_argument(
        "--expected-scenario",
        nargs="+",
        default=[
            "natural_single_theme=8",
            "natural_compositional=8",
            "controlled_recovery=8",
        ],
    )
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    sealed = args.sealed if args.sealed.is_absolute() else PROJECT_ROOT / args.sealed
    references = [path if path.is_absolute() else PROJECT_ROOT / path for path in args.reference]
    report = validate(
        sealed,
        references,
        expected_cases=args.expected_cases,
        expected_domain_cases=args.expected_domain_cases,
        expected_scenarios=_parse_scenarios(args.expected_scenario),
    )
    if args.output:
        output = args.output if args.output.is_absolute() else PROJECT_ROOT / args.output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(
        json.dumps(
            {key: value for key, value in report.items() if key != "corpus_manifest"},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
