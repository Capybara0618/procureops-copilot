from __future__ import annotations

from app.services.retrieval.embeddings import tokenize_text
from app.services.retrieval.service import RetrievedChunk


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
) -> tuple[list[dict[str, object]], dict[str, object]]:
    """Map each planned investigation to retrieved or directly observed evidence."""
    ledger: list[dict[str, object]] = []
    supported_count = 0
    blocked_count = 0

    for index, item in enumerate(investigation_plan, start=1):
        investigation_id = str(item.get("id") or f"inv-{index}")
        question = str(item.get("question") or "").strip()
        query_tokens = _meaningful_tokens(question)
        direct_observations = [
            observation
            for observation in observations
            if str(observation.get("investigation_id", "")) == investigation_id
            and str(observation.get("status", "")) == "success"
        ]
        matches: list[tuple[float, int, RetrievedChunk]] = []
        for citation_id, chunk in enumerate(chunks, start=1):
            searchable = f"{chunk.document_title} {chunk.heading} {chunk.content}"
            evidence_tokens = _meaningful_tokens(searchable)
            overlap_ratio = (
                len(query_tokens.intersection(evidence_tokens)) / max(len(query_tokens), 1)
                if query_tokens and evidence_tokens
                else 0.0
            )
            title_bonus = (
                0.08 if any(token in chunk.document_title for token in query_tokens if len(token) > 1) else 0.0
            )
            support_score = round(min(overlap_ratio + title_bonus, 1.0), 4)
            if support_score > 0:
                matches.append((support_score, citation_id, chunk))

        matches.sort(key=lambda row: (row[0], row[2].score), reverse=True)
        selected = matches[:3]
        best_score = selected[0][0] if selected else 0.0
        declared_status = str(item.get("status", "pending"))
        directly_supported = bool(direct_observations) and declared_status == "supported"
        retrieved_supported = bool(selected) and best_score >= 0.12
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
                "required_evidence": str(item.get("required_evidence") or "适用制度或条款证据"),
                "status": status,
                "support_score": 1.0 if directly_supported else best_score,
                "citation_ids": [citation_id for _score, citation_id, _chunk in selected],
                "document_titles": list(
                    dict.fromkeys(chunk.document_title for _score, _citation_id, chunk in selected)
                ),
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
                    for score, citation_id, chunk in selected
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
