from __future__ import annotations

from app.services.retrieval.embeddings import tokenize_text
from app.services.retrieval.service import RetrievedChunk


def build_execution_budget(*, top_k: int, sub_question_count: int) -> dict[str, int]:
    """Create a bounded budget that is persisted with the graph state."""
    bounded_questions = max(1, min(sub_question_count, 4))
    return {
        "max_sub_questions": 4,
        "max_retrieval_rounds": 2,
        "max_tool_calls": max(4, bounded_questions + 2),
        "max_top_k": max(10, min(max(top_k, 1) * 3, 16)),
    }


def build_evidence_ledger(
    *,
    sub_questions: list[dict[str, object]],
    chunks: list[RetrievedChunk],
) -> tuple[list[dict[str, object]], dict[str, object]]:
    ledger: list[dict[str, object]] = []
    supported_count = 0

    for index, item in enumerate(sub_questions, start=1):
        question_id = str(item.get("id") or f"sq-{index}")
        question = str(item.get("question") or "").strip()
        query_tokens = _meaningful_tokens(question)
        matches: list[tuple[float, int, RetrievedChunk]] = []
        for citation_id, chunk in enumerate(chunks, start=1):
            searchable = f"{chunk.document_title} {chunk.heading} {chunk.content}"
            evidence_tokens = _meaningful_tokens(searchable)
            if not query_tokens or not evidence_tokens:
                overlap_ratio = 0.0
            else:
                overlap_ratio = len(query_tokens.intersection(evidence_tokens)) / max(len(query_tokens), 1)
            title_bonus = (
                0.08 if any(token in chunk.document_title for token in query_tokens if len(token) > 1) else 0.0
            )
            support_score = round(min(overlap_ratio + title_bonus, 1.0), 4)
            if support_score > 0:
                matches.append((support_score, citation_id, chunk))

        matches.sort(key=lambda row: (row[0], row[2].score), reverse=True)
        selected = matches[:3]
        best_score = selected[0][0] if selected else 0.0
        supported = bool(selected) and best_score >= 0.12
        supported_count += int(supported)
        ledger.append(
            {
                "sub_question_id": question_id,
                "question": question,
                "required_evidence": str(item.get("required_evidence") or "适用制度或条款证据"),
                "status": "supported" if supported else "missing",
                "support_score": best_score,
                "citation_ids": [citation_id for _score, citation_id, _chunk in selected],
                "document_titles": list(
                    dict.fromkeys(chunk.document_title for _score, _citation_id, chunk in selected)
                ),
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
    coverage = round(supported_count / total, 4) if total else 0.0
    return ledger, {
        "sub_question_count": total,
        "supported_count": supported_count,
        "missing_count": max(total - supported_count, 0),
        "coverage": coverage,
        "complete": bool(total) and supported_count == total,
    }


def _meaningful_tokens(text: str) -> set[str]:
    tokens = tokenize_text(text)
    return {
        token for token in tokens if (token.isascii() and len(token) >= 3) or (not token.isascii() and len(token) >= 2)
    }
