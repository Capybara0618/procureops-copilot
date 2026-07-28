from __future__ import annotations

import copy
import re

from app.services.retrieval.types import RetrievedChunk


QUESTION_MARKERS = (
    "如何",
    "是否",
    "能否",
    "应该",
    "怎么",
    "为什么",
    "哪些",
    "什么",
    "吗",
    "呢",
)
SENTENCE_PUNCTUATION = re.compile(r"[。！？?!，,；;：:]")


def is_keyword_list_query(query: str) -> bool:
    """Detect compact, space-delimited lexical queries without using benchmark labels."""
    normalized = " ".join(query.strip().split())
    if not normalized or len(normalized) > 120:
        return False
    fragments = normalized.split(" ")
    if len(fragments) < 3:
        return False
    if SENTENCE_PUNCTUATION.search(normalized):
        return False
    return not any(marker in normalized for marker in QUESTION_MARKERS)


def collapse_ranked_documents(candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Keep the best-ranked supporting chunk for each document."""
    collapsed: list[RetrievedChunk] = []
    seen: set[str] = set()
    for chunk in candidates:
        document_key = chunk.document_id or chunk.document_title
        if document_key in seen:
            continue
        seen.add(document_key)
        collapsed.append(chunk)
    return collapsed


def lexical_confidence(bm25_candidates: list[RetrievedChunk]) -> dict[str, float]:
    """Scale-independent confidence used by the adaptive retrieval router."""
    bm25_candidates = collapse_ranked_documents(bm25_candidates)
    if not bm25_candidates:
        return {"relative_margin": 0.0, "top_share": 0.0}
    top_score = max(float(bm25_candidates[0].score), 0.0)
    runner_up = max(float(bm25_candidates[1].score), 0.0) if len(bm25_candidates) > 1 else 0.0
    head_total = sum(max(float(chunk.score), 0.0) for chunk in bm25_candidates[:3])
    return {
        "relative_margin": round((top_score - runner_up) / max(top_score, 1e-9), 4),
        "top_share": round(top_score / max(head_total, 1e-9), 4),
    }


def select_retrieval_strategy(
    *,
    requested: str,
    task_mode: str,
    query: str = "",
    bm25_candidates: list[RetrievedChunk],
    retry_round: int,
    top_k: int,
    specific_document_hints: list[str] | None = None,
) -> tuple[str, str]:
    if retry_round > 0:
        return "hybrid_rrf", "agent_plan_revision"
    if requested in {"bm25_only", "hybrid_rrf"}:
        return requested, "explicit_plan"
    if len(bm25_candidates) < min(max(top_k, 1), 3):
        return "hybrid_rrf", "insufficient_lexical_candidates"
    if task_mode == "procurement_fit_review" and is_keyword_list_query(query):
        return "bm25_only", "keyword_list_lexical_query"

    confidence = lexical_confidence(bm25_candidates)
    top_document = bm25_candidates[0].document_title.lower()
    specific_anchor = any(
        hint.strip() and hint.lower() in top_document for hint in (specific_document_hints or [])
    )
    if specific_anchor:
        if confidence["relative_margin"] >= 0.60 and confidence["top_share"] >= 0.50:
            return "bm25_only", "specific_document_anchor"
        if task_mode == "procurement_fit_review":
            return "hybrid_rrf", "specific_but_multi_document_scope"
    if task_mode == "legal_contract_review":
        return "bm25_only", "legal_lexical_first_corrective_on_gap"
    if confidence["relative_margin"] >= 0.15 and confidence["top_share"] >= 0.39:
        return "bm25_only", "high_confidence_lexical_match"
    return "hybrid_rrf", "ambiguous_lexical_ranking"


def merge_candidates_rrf(
    bm25_candidates: list[RetrievedChunk],
    semantic_candidates: list[RetrievedChunk],
    *,
    rrf_k: int,
    weights: dict[str, float],
) -> list[RetrievedChunk]:
    """Fuse rankings at document level without mutating either input list."""
    merged: dict[str, RetrievedChunk] = {}
    ranked_documents = (
        (collapse_ranked_documents(bm25_candidates), "bm25"),
        (collapse_ranked_documents(semantic_candidates), "semantic"),
    )
    for ranked_list, label in ranked_documents:
        for rank, chunk in enumerate(ranked_list, start=1):
            rrf_score = round(weights.get(label, 1.0) / (rrf_k + rank), 6)
            document_key = chunk.document_id or chunk.document_title
            existing = merged.get(document_key)
            if existing is None:
                representative = copy.deepcopy(chunk)
                representative.score = rrf_score
                representative.score_breakdown[f"{label}_rank"] = float(rank)
                representative.score_breakdown["rrf"] = rrf_score
                representative.score_breakdown["fusion"] = rrf_score
                merged[document_key] = representative
                continue

            existing.score = round(existing.score + rrf_score, 6)
            existing.score_breakdown[label] = max(
                existing.score_breakdown.get(label, 0.0),
                chunk.score_breakdown.get(label, 0.0),
            )
            existing.score_breakdown[f"{label}_rank"] = float(rank)
            existing.score_breakdown["source_hint"] = max(
                existing.score_breakdown.get("source_hint", 0.0),
                chunk.score_breakdown.get("source_hint", 0.0),
            )
            existing.score_breakdown["document_hint"] = max(
                existing.score_breakdown.get("document_hint", 0.0),
                chunk.score_breakdown.get("document_hint", 0.0),
            )
            existing.score_breakdown["rrf"] = round(existing.score_breakdown.get("rrf", 0.0) + rrf_score, 6)
            existing.score_breakdown["fusion"] = existing.score

    return sorted(merged.values(), key=lambda item: item.score, reverse=True)


def ensure_semantic_candidate_quota(
    merged_candidates: list[RetrievedChunk],
    *,
    bm25_candidates: list[RetrievedChunk],
    semantic_candidates: list[RetrievedChunk],
    prefix_size: int,
    quota: int,
) -> list[RetrievedChunk]:
    """Reserve a bounded inspection slot for evidence found only semantically."""
    if not merged_candidates or not semantic_candidates or prefix_size <= 0 or quota <= 0:
        return merged_candidates

    bm25_ids = {chunk.document_id or chunk.document_title for chunk in bm25_candidates}
    semantic_only_ids = {
        chunk.document_id or chunk.document_title
        for chunk in semantic_candidates
        if (chunk.document_id or chunk.document_title) not in bm25_ids
    }
    if not semantic_only_ids:
        return merged_candidates

    prefix_size = min(prefix_size, len(merged_candidates))
    existing_prefix = merged_candidates[:prefix_size]
    existing_semantic = [
        chunk for chunk in existing_prefix if (chunk.document_id or chunk.document_title) in semantic_only_ids
    ]
    missing_slots = min(quota - len(existing_semantic), prefix_size)
    if missing_slots <= 0:
        return merged_candidates

    promoted = [
        chunk
        for chunk in merged_candidates[prefix_size:]
        if (chunk.document_id or chunk.document_title) in semantic_only_ids
    ][:missing_slots]
    if not promoted:
        return merged_candidates

    promoted_ids = {chunk.chunk_id for chunk in promoted}
    kept_prefix = [chunk for chunk in existing_prefix if chunk.chunk_id not in promoted_ids]
    kept_prefix = kept_prefix[: prefix_size - len(promoted)]
    selected_ids = {chunk.chunk_id for chunk in [*kept_prefix, *promoted]}
    remainder = [chunk for chunk in merged_candidates if chunk.chunk_id not in selected_ids]
    return [*kept_prefix, *promoted, *remainder]
