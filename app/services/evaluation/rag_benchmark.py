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
    scenario_family_id: str = ""
    intent_id: str = ""
    topic_ids: tuple[str, ...] = ()
    topic_signature: str = ""
    annotation_version: str = ""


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
    control_fixture: dict[str, object] | None = None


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
        raw_topic_ids = row.get("topic_ids", [])
        if not isinstance(raw_topic_ids, list):
            raise ValueError(f"{path}: topic_ids must be a list")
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
                scenario_family_id=str(row.get("scenario_family_id", "")).strip(),
                intent_id=str(row.get("intent_id", "")).strip(),
                topic_ids=tuple(str(item).strip() for item in raw_topic_ids if str(item).strip()),
                topic_signature=str(row.get("topic_signature", "")).strip(),
                annotation_version=str(row.get("annotation_version", "")).strip(),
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
        control_fixture = row.get("control_fixture")
        if control_fixture is not None and not isinstance(control_fixture, dict):
            raise ValueError(f"{path}: control_fixture must be an object or null")
        if control_fixture and control_fixture.get("kind") != "one_shot_empty_retrieval":
            raise ValueError(f"{path}: unsupported control_fixture kind")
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
                control_fixture=control_fixture,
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
    retry_strategies: list[str] | None = None,
    retry_semantic_candidate_counts: list[int] | None = None,
    retrieval_strategies: list[str] | None = None,
    semantic_candidate_counts: list[int] | None = None,
    revision_reasons: list[str] | None = None,
    retry_query_changed: bool | None = None,
    evidence_recovered_after_retry: bool | None = None,
    retry_expected_evidence: bool | None = None,
    control_fixture_applied: bool | None = None,
    compared_document_titles: list[str] | None = None,
    control_investigation_id: str = "",
    revision_investigation_ids: list[str] | None = None,
    control_query_changed: bool | None = None,
    control_evidence_recovered: bool | None = None,
    control_retry_expected_evidence: bool | None = None,
    control_retry_strategies: list[str] | None = None,
    control_retry_semantic_candidate_counts: list[int] | None = None,
) -> dict[str, object]:
    tool_set = set(tool_names)
    citation_set = set(citation_titles)
    checks: dict[str, bool | None] = {
        "action": next_action in case.accepted_actions,
        "required_tools": set(case.required_tools).issubset(tool_set),
        "forbidden_tools": not bool(set(case.forbidden_tools) & tool_set),
        "minimum_citations": len(citation_titles) >= case.minimum_citations,
        "evidence_titles": all(bool(set(group) & citation_set) for group in case.evidence_title_groups),
        "evidence_comparison": (
            None
            if "compare_evidence" not in case.required_tools or compared_document_titles is None
            else all(bool(set(group) & set(compared_document_titles or [])) for group in case.evidence_title_groups)
        ),
        # Optional benchmark contracts are N/A, not implicit successes. This
        # keeps reports from claiming 100% replan correctness on zero cases.
        "replan": None if case.expect_replan is None else (plan_revision_count > 0) is case.expect_replan,
        "hybrid_on_retry": (None if case.expect_replan is not True else "hybrid_rrf" in (retry_strategies or [])),
        "semantic_on_retry": (
            None
            if case.expect_replan is not True
            else any(count > 0 for count in (retry_semantic_candidate_counts or []))
        ),
        # Agentic control is the model-created plan plus at least one model tool
        # decision. Final prose may intentionally use a grounding/source-gap
        # fallback, which is reported separately rather than called a path failure.
        "model_path": not require_model_path or (planning_source == "model" and "model" in selection_sources),
    }
    if case.scenario_type == "lexical_fast_path":
        checks["adaptive_control"] = bool(retrieval_strategies) and (
            retrieval_strategies[0] == "bm25_only"
            and bool(semantic_candidate_counts)
            and semantic_candidate_counts[0] == 0
            and plan_revision_count == 0
        )
    elif case.scenario_type == "hybrid_first":
        checks["adaptive_control"] = bool(retrieval_strategies) and (
            retrieval_strategies[0] == "hybrid_rrf"
            and bool(semantic_candidate_counts)
            and semantic_candidate_counts[0] > 0
            and plan_revision_count == 0
        )
    elif case.scenario_type == "corrective_retry":
        if case.control_fixture:
            checks["single_gap_revision"] = plan_revision_count == 1 and revision_reasons == [
                "observation_evidence_gap"
            ]
            checks["query_revised"] = retry_query_changed is True
            checks["evidence_recovered"] = evidence_recovered_after_retry is True
            checks["retry_expected_evidence"] = retry_expected_evidence is True
            checks["control_fixture"] = (
                case.control_fixture == {"kind": "one_shot_empty_retrieval"} and control_fixture_applied is True
            )
            checks["adaptive_control"] = (
                plan_revision_count == 1
                and bool(retrieval_strategies)
                and retrieval_strategies[0] == "bm25_only"
                and bool(semantic_candidate_counts)
                and semantic_candidate_counts[0] == 0
                and "hybrid_rrf" in (retry_strategies or [])
                and any(count > 0 for count in (retry_semantic_candidate_counts or []))
                and retry_query_changed is True
                and evidence_recovered_after_retry is True
            )
        else:
            checks["adaptive_control"] = plan_revision_count > 0 and any(
                count > 0 for count in (retry_semantic_candidate_counts or [])
            )
    elif case.scenario_type in {"natural_single_theme", "natural_compositional"}:
        strategy_pairs = list(
            zip(
                retrieval_strategies or [],
                semantic_candidate_counts or [],
                strict=True,
            )
        )
        checks["adaptive_control"] = bool(strategy_pairs) and all(
            (strategy == "bm25_only" and semantic_count == 0) or (strategy == "hybrid_rrf" and semantic_count > 0)
            for strategy, semantic_count in strategy_pairs
        )
    elif case.scenario_type == "controlled_recovery":
        target_revision_ids = revision_investigation_ids or []
        target_retry_strategies = control_retry_strategies or []
        target_retry_semantic_counts = control_retry_semantic_candidate_counts or []
        checks["single_gap_revision"] = (
            bool(control_investigation_id)
            and plan_revision_count == 1
            and revision_reasons == ["observation_evidence_gap"]
            and target_revision_ids == [control_investigation_id]
        )
        checks["query_revised"] = control_query_changed is True
        checks["evidence_recovered"] = control_evidence_recovered is True
        checks["retry_expected_evidence"] = control_retry_expected_evidence is True
        checks["control_fixture"] = (
            case.control_fixture == {"kind": "one_shot_empty_retrieval"} and control_fixture_applied is True
        )
        checks["hybrid_on_retry"] = "hybrid_rrf" in target_retry_strategies
        checks["semantic_on_retry"] = any(count > 0 for count in target_retry_semantic_counts)
        checks["adaptive_control"] = (
            checks["single_gap_revision"] is True
            and checks["query_revised"] is True
            and checks["evidence_recovered"] is True
            and checks["retry_expected_evidence"] is True
            and checks["hybrid_on_retry"] is True
            and checks["semantic_on_retry"] is True
        )
    elif case.scenario_type == "early_stop":
        checks["adaptive_control"] = plan_revision_count == 0
    return {
        "passed": all(value for value in checks.values() if value is not None),
        "checks": checks,
        "missing_required_tools": sorted(set(case.required_tools) - tool_set),
        "unexpected_tools": sorted(set(case.forbidden_tools) & tool_set),
        "missing_evidence_groups": [
            list(group) for group in case.evidence_title_groups if not (set(group) & citation_set)
        ],
    }
