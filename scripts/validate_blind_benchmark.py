from __future__ import annotations

# ruff: noqa: E402 -- executable directly from the repository root.

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.evaluation.rag_benchmark import load_retrieval_benchmark


EXPECTED_STYLES = {"keyword", "paraphrase", "implicit", "noisy", "multi_signal"}
EXPECTED_DOMAINS = {"procurement_fit_review", "legal_contract_review"}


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


def _trigrams(text: str) -> set[str]:
    return {text[index : index + 3] for index in range(max(len(text) - 2, 0))}


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def validate(
    blind_path: Path,
    reference_paths: list[Path],
    *,
    expected_cases: int,
    expected_domain_cases: int,
    expected_style_per_domain: int,
    expected_family_count: int,
    annotation_version: str,
) -> dict[str, object]:
    blind = load_retrieval_benchmark(blind_path)
    reference = [
        case
        for reference_path in reference_paths
        for case in load_retrieval_benchmark(reference_path)
    ]
    errors: list[str] = []

    if len(blind) != expected_cases:
        errors.append(f"expected {expected_cases} blind cases, got {len(blind)}")
    domain_counts = Counter(case.task_mode for case in blind)
    if set(domain_counts) != EXPECTED_DOMAINS or any(
        domain_counts[domain] != expected_domain_cases for domain in EXPECTED_DOMAINS
    ):
        errors.append(
            f"domain balance must be {expected_domain_cases}/{expected_domain_cases}, "
            f"got {dict(domain_counts)}"
        )

    style_counts: dict[str, dict[str, int]] = {}
    for domain in EXPECTED_DOMAINS:
        counts = Counter(case.query_style for case in blind if case.task_mode == domain)
        style_counts[domain] = dict(counts)
        if set(counts) != EXPECTED_STYLES or any(
            counts[style] != expected_style_per_domain for style in EXPECTED_STYLES
        ):
            errors.append(
                f"{domain} style balance must be {expected_style_per_domain} per style, "
                f"got {dict(counts)}"
            )

    families: dict[str, list[object]] = defaultdict(list)
    blind_topic_signatures: set[str] = set()
    for case in blind:
        if not case.scenario_family_id or not case.intent_id or not case.topic_ids or not case.topic_signature:
            errors.append(f"{case.case_id}: missing scenario/topic metadata")
            continue
        expected_signature = f"{case.task_mode}::{case.intent_id}::{'|'.join(sorted(case.topic_ids))}"
        if case.topic_signature != expected_signature:
            errors.append(f"{case.case_id}: topic_signature does not match metadata")
        if case.annotation_version != annotation_version:
            errors.append(
                f"{case.case_id}: annotation_version must be {annotation_version}"
            )
        families[case.scenario_family_id].append(case)
        blind_topic_signatures.add(case.topic_signature)
        if set(case.source_basis) != set(case.relevant_documents):
            errors.append(f"{case.case_id}: source_basis must equal relevant document titles")
        for title in case.source_basis:
            if not (PROJECT_ROOT / "data" / title).is_file():
                errors.append(f"{case.case_id}: missing source document {title}")

    if len(families) != expected_family_count:
        errors.append(
            f"expected {expected_family_count} scenario families, got {len(families)}"
        )
    for family, cases in families.items():
        if len(cases) != 2:
            errors.append(f"{family}: expected exactly two expression variants")
        if len({case.topic_signature for case in cases}) != 1:
            errors.append(f"{family}: variants must share one topic signature")

    blind_exact = [_normalize_query(case.query) for case in blind]
    blind_templates = [_template_query(case.query) for case in blind]
    reference_exact = {_normalize_query(case.query) for case in reference}
    reference_templates = {_template_query(case.query) for case in reference}
    if len(blind_exact) != len(set(blind_exact)):
        errors.append("blind set contains normalized exact query duplicates")
    if len(blind_templates) != len(set(blind_templates)):
        errors.append("blind set contains normalized template duplicates")
    exact_overlap = sorted(set(blind_exact) & reference_exact)
    template_overlap = sorted(set(blind_templates) & reference_templates)
    if exact_overlap:
        errors.append(f"blind/reference exact query overlap: {len(exact_overlap)}")
    if template_overlap:
        errors.append(f"blind/reference template query overlap: {len(template_overlap)}")

    def relevance_signature(case) -> str:
        return f"{case.task_mode}::" + "|".join(
            f"{title}:{case.relevant_documents[title]}" for title in sorted(case.relevant_documents)
        )

    reference_relevance = {relevance_signature(case) for case in reference}
    relevance_overlap = sorted({relevance_signature(case) for case in blind} & reference_relevance)
    if relevance_overlap:
        errors.append(f"blind/reference evidence-bundle overlap: {len(relevance_overlap)}")

    reference_grams = [(case.case_id, _trigrams(_normalize_query(case.query))) for case in reference]
    near_matches: list[dict[str, object]] = []
    for case, normalized in zip(blind, blind_exact, strict=True):
        grams = _trigrams(normalized)
        if not grams:
            continue
        reference_id, score = max(
            ((reference_id, _jaccard(grams, candidate)) for reference_id, candidate in reference_grams),
            key=lambda item: item[1],
        )
        if score >= 0.65:
            near_matches.append(
                {"blind_case_id": case.case_id, "reference_case_id": reference_id, "char_3gram_jaccard": round(score, 4)}
            )
        if score >= 0.82:
            errors.append(f"{case.case_id}: near-duplicate of {reference_id} (jaccard={score:.3f})")

    corpus_manifest = [
        {"title": path.name, "sha256": _sha256(path), "bytes": path.stat().st_size}
        for path in sorted((PROJECT_ROOT / "data").iterdir(), key=lambda item: item.name)
        if path.is_file() and path.name.startswith(("采购核心-", "法务核心-"))
    ]
    report = {
        "validation_version": "sealed_retrieval_preflight_v2",
        "valid": not errors,
        "errors": errors,
        "dataset": {"path": str(blind_path), "sha256": _sha256(blind_path), "case_count": len(blind)},
        "references": [
            {
                "path": str(reference_path),
                "sha256": _sha256(reference_path),
                "case_count": len(load_retrieval_benchmark(reference_path)),
            }
            for reference_path in reference_paths
        ],
        "domain_counts": dict(domain_counts),
        "style_counts": style_counts,
        "scenario_family_count": len(families),
        "topic_signature_count": len(blind_topic_signatures),
        "exact_query_overlap_count": len(exact_overlap),
        "template_query_overlap_count": len(template_overlap),
        "evidence_bundle_overlap_count": len(relevance_overlap),
        "near_match_review": near_matches,
        "corpus_manifest": corpus_manifest,
        "corpus_manifest_sha256": hashlib.sha256(
            json.dumps(
                corpus_manifest,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest(),
    }
    if errors:
        raise ValueError("blind benchmark validation failed:\n- " + "\n- ".join(errors))
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate a sealed retrieval benchmark before first execution.")
    parser.add_argument("--blind", type=Path, required=True)
    parser.add_argument("--reference", type=Path, nargs="+", required=True)
    parser.add_argument("--expected-cases", type=int, default=40)
    parser.add_argument("--expected-domain-cases", type=int, default=20)
    parser.add_argument("--expected-style-per-domain", type=int, default=4)
    parser.add_argument("--expected-family-count", type=int, default=20)
    parser.add_argument("--annotation-version", default="v6.0")
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    blind = args.blind if args.blind.is_absolute() else PROJECT_ROOT / args.blind
    references = [
        reference if reference.is_absolute() else PROJECT_ROOT / reference
        for reference in args.reference
    ]
    report = validate(
        blind,
        references,
        expected_cases=args.expected_cases,
        expected_domain_cases=args.expected_domain_cases,
        expected_style_per_domain=args.expected_style_per_domain,
        expected_family_count=args.expected_family_count,
        annotation_version=args.annotation_version,
    )
    if args.output:
        output = args.output if args.output.is_absolute() else PROJECT_ROOT / args.output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "corpus_manifest"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
