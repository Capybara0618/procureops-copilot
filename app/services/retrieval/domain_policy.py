from __future__ import annotations

import copy

from app.services.retrieval.rerankers import _select_top_chunks
from app.services.retrieval.routing import ensure_semantic_candidate_quota
from app.services.retrieval.types import ChunkRecord, RetrievedChunk


def filter_records_for_task(
    records: list[ChunkRecord],
    *,
    task_mode: str,
    document_hints: list[str],
) -> list[ChunkRecord]:
    """Keep project artifacts out of policy retrieval and isolate domain corpora."""
    if task_mode == "procurement_fit_review":
        return [
            record
            for record in records
            if "project_artifact" not in (record.document_tags or "").lower()
            and not record.document_title.startswith("法务核心-")
            and "legal" not in (record.document_tags or "").lower()
            and "legal_contract" not in (record.document_tags or "").lower()
        ]
    if task_mode != "legal_contract_review":
        return records

    filtered: list[ChunkRecord] = []
    for record in records:
        tags_lower = (record.document_tags or "").lower()
        title_lower = record.document_title.lower()
        searchable_lower = record.searchable_text.lower()

        if "project_artifact" in tags_lower or "legal_contract" in tags_lower:
            continue
        if record.document_title.startswith("采购核心-") or (
            "procurement" in tags_lower and "legal" not in tags_lower
        ):
            continue

        is_legal_kb = (
            record.document_title.startswith("法务核心-")
            or "legal" in tags_lower
            or any(hint.lower() in title_lower for hint in document_hints)
            or any(hint.lower() in searchable_lower for hint in document_hints)
        )
        if is_legal_kb:
            filtered.append(record)
    return filtered


def select_legal_chunks(
    merged: list[RetrievedChunk],
    *,
    bm25_candidates: list[RetrievedChunk],
    semantic_candidates: list[RetrievedChunk],
    focus_terms: list[str],
    top_k: int,
) -> list[RetrievedChunk]:
    """Build a recall-oriented legal shortlist before optional cross-encoding."""
    if not merged:
        return []

    bm25_anchor_ids = {chunk.chunk_id for chunk in bm25_candidates[: max(top_k, 4)]}
    rescored: list[RetrievedChunk] = []
    for chunk in merged:
        heading_text = f"{chunk.document_title} {chunk.heading}".lower()
        content_text = chunk.content.lower()
        score = float(chunk.score)
        if chunk.chunk_id in bm25_anchor_ids:
            score += 0.004
        if any(term.lower() in heading_text or term.lower() in content_text for term in focus_terms):
            score += 0.006
        if any(keyword in heading_text for keyword in ("法务", "合同", "红线", "模板", "协议", "清单")):
            score += 0.002
        rescored.append(
            RetrievedChunk(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                document_title=chunk.document_title,
                source_type=chunk.source_type,
                location=chunk.location,
                content=chunk.content,
                heading=chunk.heading,
                score=round(score, 6),
                score_breakdown={
                    **chunk.score_breakdown,
                    "legal_shortlist_bonus": round(score - float(chunk.score), 6),
                },
                document_version=chunk.document_version,
                authority_level=chunk.authority_level,
            )
        )

    rescored.sort(key=lambda item: item.score, reverse=True)
    return _select_with_lexical_safety(
        rescored,
        bm25_candidates=bm25_candidates,
        semantic_candidates=semantic_candidates,
        top_k=top_k,
    )


def select_procurement_chunks(
    merged_candidates: list[RetrievedChunk],
    *,
    bm25_candidates: list[RetrievedChunk],
    semantic_candidates: list[RetrievedChunk],
    top_k: int,
    document_hints: list[str] | None = None,
) -> list[RetrievedChunk]:
    """Prefer precise policy anchors while reserving one semantic discovery slot."""
    if not merged_candidates:
        return []
    if not bm25_candidates:
        return _select_top_chunks(merged_candidates, top_k=top_k)

    hints = [hint.lower() for hint in (document_hints or []) if hint.strip()]
    if hints:
        rescored: list[RetrievedChunk] = []
        for chunk in merged_candidates:
            searchable = f"{chunk.document_title} {chunk.heading} {chunk.content}".lower()
            hint_hits = sum(1 for hint in hints if hint in searchable)
            hint_bonus = min(0.05 * hint_hits, 0.12)
            if hint_bonus <= 0:
                rescored.append(chunk)
                continue
            boosted = copy.deepcopy(chunk)
            boosted.score = round(float(boosted.score) + hint_bonus, 6)
            boosted.score_breakdown["procurement_hint_bonus"] = round(hint_bonus, 6)
            boosted.score_breakdown["fusion"] = boosted.score
            rescored.append(boosted)
        rescored.sort(key=lambda item: item.score, reverse=True)
        return _select_with_lexical_safety(
            rescored,
            bm25_candidates=bm25_candidates,
            semantic_candidates=semantic_candidates,
            top_k=top_k,
        )

    return _select_with_lexical_safety(
        merged_candidates,
        bm25_candidates=bm25_candidates,
        semantic_candidates=semantic_candidates,
        top_k=top_k,
    )


def _select_with_lexical_safety(
    ranked_candidates: list[RetrievedChunk],
    *,
    bm25_candidates: list[RetrievedChunk],
    semantic_candidates: list[RetrievedChunk],
    top_k: int,
) -> list[RetrievedChunk]:
    """Protect lexical evidence while reserving one bounded semantic discovery slot."""
    if top_k <= 0 or not ranked_candidates:
        return []

    ranked_by_document = {
        (chunk.document_id or chunk.document_title): chunk for chunk in ranked_candidates
    }
    lexical_documents: list[str] = []
    for chunk in bm25_candidates:
        key = chunk.document_id or chunk.document_title
        if key not in lexical_documents and key in ranked_by_document:
            lexical_documents.append(key)

    discovery_slots = 1 if semantic_candidates and top_k > 1 else 0
    anchor_count = min(max(top_k - discovery_slots, 0), len(lexical_documents))
    anchored = [ranked_by_document[key] for key in lexical_documents[:anchor_count]]
    if len(anchored) >= top_k:
        return anchored[:top_k]

    anchored_keys = {chunk.document_id or chunk.document_title for chunk in anchored}
    remaining = [
        chunk
        for chunk in ranked_candidates
        if (chunk.document_id or chunk.document_title) not in anchored_keys
    ]
    remaining = ensure_semantic_candidate_quota(
        remaining,
        bm25_candidates=bm25_candidates,
        semantic_candidates=semantic_candidates,
        prefix_size=max(top_k - len(anchored), 1),
        quota=discovery_slots,
    )
    return anchored + _select_top_chunks(remaining, top_k=top_k - len(anchored))
