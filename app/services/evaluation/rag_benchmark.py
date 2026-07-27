from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path


VALID_TASK_MODES = {"procurement_fit_review", "legal_contract_review"}
VALID_SPLITS = {"dev", "frozen_test", "legacy"}
VALID_DIFFICULTIES = {"easy", "medium", "hard", "legacy"}


@dataclass(frozen=True)
class RetrievalBenchmarkCase:
    case_id: str
    task_mode: str
    query_style: str
    query: str
    relevant_documents: dict[str, int]
    rationale: str
    split: str = "legacy"
    difficulty: str = "legacy"
    source_basis: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgenticRAGBenchmarkCase:
    case_id: str
    task_mode: str
    scenario_type: str
    query: str
    retrieval_context: dict[str, object]
    accepted_actions: tuple[str, ...]
    required_tools: tuple[str, ...]
    forbidden_tools: tuple[str, ...]
    evidence_title_groups: tuple[tuple[str, ...], ...]
    minimum_citations: int
    expect_replan: bool | None
    rationale: str
    split: str = "legacy"
    difficulty: str = "legacy"
    source_basis: tuple[str, ...] = ()


def _load_jsonl(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_number}: invalid JSON") from exc
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number}: each row must be a JSON object")
        rows.append(value)
    return rows


def _required_text(row: dict[str, object], key: str, *, path: Path) -> str:
    value = str(row.get(key, "")).strip()
    if not value:
        raise ValueError(f"{path}: missing non-empty {key}")
    return value


def _validate_unique_ids(case_ids: list[str], *, path: Path) -> None:
    if len(case_ids) != len(set(case_ids)):
        raise ValueError(f"{path}: duplicate case_id")


def _metadata(row: dict[str, object], *, path: Path) -> tuple[str, str, tuple[str, ...]]:
    split = str(row.get("split", "legacy")).strip()
    difficulty = str(row.get("difficulty", "legacy")).strip()
    raw_source_basis = row.get("source_basis", [])
    if split not in VALID_SPLITS:
        raise ValueError(f"{path}: invalid split {split}")
    if difficulty not in VALID_DIFFICULTIES:
        raise ValueError(f"{path}: invalid difficulty {difficulty}")
    if not isinstance(raw_source_basis, list):
        raise ValueError(f"{path}: source_basis must be a list")
    source_basis = tuple(str(item).strip() for item in raw_source_basis if str(item).strip())
    if split != "legacy" and not source_basis:
        raise ValueError(f"{path}: non-legacy cases require source_basis")
    return split, difficulty, source_basis


def load_retrieval_benchmark(path: Path) -> list[RetrievalBenchmarkCase]:
    cases: list[RetrievalBenchmarkCase] = []
    for row in _load_jsonl(path):
        split, difficulty, source_basis = _metadata(row, path=path)
        task_mode = _required_text(row, "task_mode", path=path)
        if task_mode not in VALID_TASK_MODES:
            raise ValueError(f"{path}: invalid task_mode {task_mode}")
        raw_relevance = row.get("relevant_documents")
        if not isinstance(raw_relevance, dict) or not raw_relevance:
            raise ValueError(f"{path}: relevant_documents must be a non-empty object")
        relevance = {str(title): int(grade) for title, grade in raw_relevance.items() if str(title).strip()}
        if not relevance or any(grade not in {1, 2, 3} for grade in relevance.values()):
            raise ValueError(f"{path}: relevance grades must be 1, 2, or 3")
        cases.append(
            RetrievalBenchmarkCase(
                case_id=_required_text(row, "case_id", path=path),
                task_mode=task_mode,
                query_style=_required_text(row, "query_style", path=path),
                query=_required_text(row, "query", path=path),
                relevant_documents=relevance,
                rationale=_required_text(row, "rationale", path=path),
                split=split,
                difficulty=difficulty,
                source_basis=source_basis,
            )
        )
    _validate_unique_ids([case.case_id for case in cases], path=path)
    return cases


def load_agentic_rag_benchmark(path: Path) -> list[AgenticRAGBenchmarkCase]:
    cases: list[AgenticRAGBenchmarkCase] = []
    for row in _load_jsonl(path):
        split, difficulty, source_basis = _metadata(row, path=path)
        task_mode = _required_text(row, "task_mode", path=path)
        if task_mode not in VALID_TASK_MODES:
            raise ValueError(f"{path}: invalid task_mode {task_mode}")
        expectations = row.get("expectations")
        context = row.get("retrieval_context")
        if not isinstance(expectations, dict) or not isinstance(context, dict):
            raise ValueError(f"{path}: retrieval_context and expectations must be objects")
        accepted_actions = tuple(str(item) for item in expectations.get("accepted_actions", []))
        if not accepted_actions or not set(accepted_actions).issubset({"answer", "clarify", "refuse"}):
            raise ValueError(f"{path}: accepted_actions must contain answer/clarify/refuse")
        groups = tuple(
            tuple(str(title) for title in group if str(title).strip())
            for group in expectations.get("evidence_title_groups", [])
            if isinstance(group, list)
        )
        expect_replan = expectations.get("expect_replan")
        if expect_replan is not None and not isinstance(expect_replan, bool):
            raise ValueError(f"{path}: expect_replan must be boolean or null")
        cases.append(
            AgenticRAGBenchmarkCase(
                case_id=_required_text(row, "case_id", path=path),
                task_mode=task_mode,
                scenario_type=_required_text(row, "scenario_type", path=path),
                query=_required_text(row, "query", path=path),
                retrieval_context=context,
                accepted_actions=accepted_actions,
                required_tools=tuple(str(item) for item in expectations.get("required_tools", [])),
                forbidden_tools=tuple(str(item) for item in expectations.get("forbidden_tools", [])),
                evidence_title_groups=groups,
                minimum_citations=max(int(expectations.get("minimum_citations", 1)), 0),
                expect_replan=expect_replan,
                rationale=_required_text(row, "rationale", path=path),
                split=split,
                difficulty=difficulty,
                source_basis=source_basis,
            )
        )
    _validate_unique_ids([case.case_id for case in cases], path=path)
    return cases


def score_retrieval_ranking(
    case: RetrievalBenchmarkCase,
    returned_titles: list[str],
    *,
    top_k: int,
) -> dict[str, float]:
    ranked = returned_titles[:top_k]
    relevant = case.relevant_documents
    relevant_hits = {title for title in ranked if title in relevant}
    recall = len(relevant_hits) / len(relevant)
    reciprocal_rank = next((1.0 / rank for rank, title in enumerate(ranked, start=1) if title in relevant), 0.0)
    dcg = sum(((2 ** relevant.get(title, 0)) - 1) / math.log2(rank + 1) for rank, title in enumerate(ranked, start=1))
    ideal_grades = sorted(relevant.values(), reverse=True)[:top_k]
    ideal_dcg = sum(((2**grade) - 1) / math.log2(rank + 1) for rank, grade in enumerate(ideal_grades, start=1))
    return {
        f"recall_at_{top_k}": round(recall, 4),
        "reciprocal_rank": round(reciprocal_rank, 4),
        f"ndcg_at_{top_k}": round(dcg / ideal_dcg if ideal_dcg else 0.0, 4),
    }


def score_agentic_rag_case(
    case: AgenticRAGBenchmarkCase,
    *,
    next_action: str,
    tool_names: list[str],
    citation_titles: list[str],
    plan_revision_count: int,
    planning_source: str,
    selection_sources: list[str],
    require_model_path: bool,
) -> dict[str, object]:
    tool_set = set(tool_names)
    citation_set = set(citation_titles)
    checks: dict[str, bool] = {
        "action": next_action in case.accepted_actions,
        "required_tools": set(case.required_tools).issubset(tool_set),
        "forbidden_tools": not bool(set(case.forbidden_tools) & tool_set),
        "minimum_citations": len(citation_titles) >= case.minimum_citations,
        "evidence_titles": all(bool(set(group) & citation_set) for group in case.evidence_title_groups),
        "replan": case.expect_replan is None or (plan_revision_count > 0) is case.expect_replan,
        # Agentic control is the model-created plan plus at least one model tool
        # decision. Final prose may intentionally use a grounding/source-gap
        # fallback, which is reported separately rather than called a path failure.
        "model_path": not require_model_path or (planning_source == "model" and "model" in selection_sources),
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "missing_required_tools": sorted(set(case.required_tools) - tool_set),
        "unexpected_tools": sorted(set(case.forbidden_tools) & tool_set),
        "missing_evidence_groups": [
            list(group) for group in case.evidence_title_groups if not (set(group) & citation_set)
        ],
    }
