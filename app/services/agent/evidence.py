from __future__ import annotations

from app.services.retrieval.embeddings import tokenize_text
from app.services.retrieval.service import RetrievedChunk


_GENERIC_EVIDENCE_TOKENS = {
    "依据",
    "制度",
    "证据",
    "要求",
    "规则",
    "相关",
    "适用",
    "对应",
    "直接",
    "公司",
    "内部",
    "条款",
    "标准",
    "材料",
    "policy",
    "evidence",
    "requirement",
    "requirements",
    "internal",
}
_MIN_LEXICAL_SUPPORT = 0.22
_MIN_SEMANTIC_SUPPORT = 0.62


def build_execution_budget(*, top_k: int, investigation_count: int) -> dict[str, int]:
    """Bound a plan-act-observe run while leaving room for evidence-driven revision."""
    bounded_count = max(1, min(investigation_count, 6))
    max_iterations = min(max(bounded_count * 2, 4), 10)
    return {
        "max_investigations": 6,
        "max_iterations": max_iterations,
        "max_tool_calls": max_iterations,
        "max_plan_revisions": max(max_iterations - 1, 1),
        "max_retrieval_rounds": min(max(bounded_count, 2), 5),
        "max_top_k": max(10, min(max(top_k, 1) * 3, 16)),
    }


def build_investigation_ledger(
    *,
    investigation_plan: list[dict[str, object]],
    chunks: list[RetrievedChunk],
    observations: list[dict[str, object]],
    retrieval_history: list[dict[str, object]] | None = None,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    """Map each investigation to its own retrieval batches or direct observations.

    ``retrieval_history=None`` intentionally retains the original all-chunk
    behavior for standalone callers that do not have checkpointed retrieval
    batches. Agent workflow callers provide history and therefore cannot reuse
    a semantic score produced for another investigation.
    """
    ledger: list[dict[str, object]] = []
    supported_count = 0
    blocked_count = 0

    for index, item in enumerate(investigation_plan, start=1):
        investigation_id = str(item.get("id") or f"inv-{index}")
        question = str(item.get("question") or "").strip()
        required_evidence = str(item.get("required_evidence") or "适用制度或条款证据").strip()
        evidence_hints = [str(hint).strip().lower() for hint in item.get("evidence_hints", []) if str(hint).strip()]
        question_tokens = _distinctive_tokens(question)
        requirement_tokens = _distinctive_tokens(required_evidence)
        direct_observations = [
            observation
            for observation in observations
            if str(observation.get("investigation_id", "")) == investigation_id
            and str(observation.get("status", "")) == "success"
        ]
        matches: list[tuple[float, int, RetrievedChunk, dict[str, object]]] = []
        scoped_chunks = _chunks_for_investigation(
            investigation_id=investigation_id,
            accumulated_chunks=chunks,
            retrieval_history=retrieval_history,
        )
        for citation_id, chunk in scoped_chunks:
            searchable = f"{chunk.document_title} {chunk.heading} {chunk.content}"
            evidence_tokens = _meaningful_tokens(searchable)
            question_coverage = _coverage(question_tokens, evidence_tokens)
            requirement_coverage = _coverage(requirement_tokens, evidence_tokens)
            requirement_matches = len(requirement_tokens.intersection(evidence_tokens))
            question_matches = len(question_tokens.intersection(evidence_tokens))
            semantic_score = float(chunk.score_breakdown.get("semantic", 0.0) or 0.0)
            lexical_score = (
                0.7 * requirement_coverage + 0.3 * question_coverage if requirement_tokens else question_coverage
            )
            semantic_supported = semantic_score >= _MIN_SEMANTIC_SUPPORT
            minimum_matches = min(2, len(requirement_tokens))
            lexical_supported = (
                requirement_matches >= minimum_matches
                and requirement_coverage >= _MIN_LEXICAL_SUPPORT
                and (question_coverage >= 0.12 or requirement_coverage >= 0.5)
            )
            normalized_title = chunk.document_title.strip().lower()
            expected_source_supported = (
                any(hint == normalized_title or hint.removesuffix(".md") in normalized_title for hint in evidence_hints)
                and max(requirement_matches, question_matches) >= 2
            )
            support_score = round(max(lexical_score, semantic_score if semantic_supported else 0.0), 4)
            if lexical_supported or semantic_supported or expected_source_supported:
                matches.append(
                    (
                        support_score,
                        citation_id,
                        chunk,
                        {
                            "question_coverage": round(question_coverage, 4),
                            "required_evidence_coverage": round(requirement_coverage, 4),
                            "required_evidence_matches": requirement_matches,
                            "semantic_support_score": round(semantic_score, 4),
                            "support_basis": (
                                "semantic"
                                if semantic_supported and not lexical_supported and not expected_source_supported
                                else "expected_source"
                                if expected_source_supported and not lexical_supported
                                else "lexical"
                            ),
                        },
                    )
                )

        matches.sort(key=lambda row: (row[0], row[2].score), reverse=True)
        selected = matches[:3]
        best_score = selected[0][0] if selected else 0.0
        declared_status = str(item.get("status", "pending"))
        directly_supported = bool(direct_observations) and declared_status == "supported"
        retrieved_supported = bool(selected)
        blocked = declared_status == "blocked"
        supported = directly_supported or retrieved_supported

        # A tool-level block is authoritative. Retrieved text may explain the
        # policy around a missing source fact, but it cannot turn that missing
        # fact into observed evidence or count the same investigation twice.
        if blocked:
            status = "blocked"
            blocked_count += 1
        elif supported:
            status = "supported"
            supported_count += 1
        else:
            status = "missing"

        ledger.append(
            {
                "investigation_id": investigation_id,
                "question": question,
                "required_evidence": required_evidence,
                "evidence_hints": evidence_hints,
                "status": status,
                "support_score": 1.0 if directly_supported else best_score,
                "citation_ids": [citation_id for _score, citation_id, _chunk, _detail in selected],
                "document_titles": list(
                    dict.fromkeys(chunk.document_title for _score, _citation_id, chunk, _detail in selected)
                ),
                "required_evidence_coverage": max(
                    (float(detail["required_evidence_coverage"]) for _score, _id, _chunk, detail in selected),
                    default=0.0,
                ),
                "question_coverage": max(
                    (float(detail["question_coverage"]) for _score, _id, _chunk, detail in selected),
                    default=0.0,
                ),
                "semantic_support_score": max(
                    (float(detail["semantic_support_score"]) for _score, _id, _chunk, detail in selected),
                    default=0.0,
                ),
                "required_evidence_matches": max(
                    (int(detail["required_evidence_matches"]) for _score, _id, _chunk, detail in selected),
                    default=0,
                ),
                "support_basis": selected[0][3]["support_basis"] if selected else "none",
                "observation_ids": [str(observation.get("id", "")) for observation in direct_observations],
                "sources": [
                    {
                        "citation_id": citation_id,
                        "document_id": chunk.document_id,
                        "document_title": chunk.document_title,
                        "document_version": chunk.document_version,
                        "authority_level": chunk.authority_level,
                        "support_score": score,
                    }
                    for score, citation_id, chunk, _detail in selected
                ],
            }
        )

    total = len(ledger)
    resolved_count = supported_count + blocked_count
    return ledger, {
        "investigation_count": total,
        "supported_count": supported_count,
        "blocked_count": blocked_count,
        "missing_count": max(total - resolved_count, 0),
        "coverage": round(supported_count / total, 4) if total else 0.0,
        "resolved": bool(total) and resolved_count == total,
        "complete": bool(total) and supported_count == total,
    }


def _meaningful_tokens(text: str) -> set[str]:
    tokens = tokenize_text(text)
    return {
        token for token in tokens if (token.isascii() and len(token) >= 3) or (not token.isascii() and len(token) >= 2)
    }


def _distinctive_tokens(text: str) -> set[str]:
    return {token for token in _meaningful_tokens(text) if token not in _GENERIC_EVIDENCE_TOKENS}


def _coverage(required: set[str], observed: set[str]) -> float:
    if not required or not observed:
        return 0.0
    return len(required.intersection(observed)) / len(required)


def _chunks_for_investigation(
    *,
    investigation_id: str,
    accumulated_chunks: list[RetrievedChunk],
    retrieval_history: list[dict[str, object]] | None,
) -> list[tuple[int, RetrievedChunk]]:
    """Return exact per-investigation snapshots with global citation ids."""
    indexed_chunks = list(enumerate(accumulated_chunks, start=1))
    if retrieval_history is None:
        return indexed_chunks

    citation_ids = {chunk.chunk_id: citation_id for citation_id, chunk in indexed_chunks}
    scoped_snapshots: dict[str, RetrievedChunk] = {}
    for batch in retrieval_history:
        if str(batch.get("investigation_id", "")) != investigation_id:
            continue
        raw_snapshot = batch.get("chunk_snapshot", [])
        if not isinstance(raw_snapshot, list):
            continue
        for raw_chunk in raw_snapshot:
            if not isinstance(raw_chunk, dict):
                continue
            try:
                chunk = RetrievedChunk(**raw_chunk)
            except TypeError:
                continue
            if chunk.chunk_id in citation_ids:
                # A retry may retrieve the same chunk with a different score.
                # Keep the latest score observed by this investigation.
                scoped_snapshots[chunk.chunk_id] = chunk

    return [(citation_ids[chunk_id], chunk) for chunk_id, chunk in scoped_snapshots.items() if chunk_id in citation_ids]
