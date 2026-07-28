from __future__ import annotations

import re

from app.schemas.common import Citation
from app.services.retrieval.embeddings import tokenize_text


SENTENCE_PATTERN = re.compile(r"(?:(?<=[。！？])\s*|(?<=[.!?])\s+)")
CITATION_PATTERN = re.compile(r"\[(\d+)\]")
NUMBER_PATTERN = re.compile(r"(?<!\[)\b\d+(?:\.\d+)?%?\b")
NEGATIVE_MARKERS = ("不得", "不能", "禁止", "不允许", "无需", "must not", "shall not", "not permitted")
POSITIVE_MARKERS = ("可以", "允许", "必须", "应当", "需要", "may", "can", "required", "must", "shall")
NON_EVIDENCE_PREFIXES = ("供应商匹配度审查：", "合同条款对比：", "合同审查结论：", "边界提示：")


class CitationVerifier:
    """Checks explicit references, factual overlap, numbers, polarity and policy conflicts."""

    def verify(self, answer: str, citations: list[Citation]) -> tuple[float, str, dict[str, object]]:
        if not citations:
            return (
                0.1,
                "refuse",
                {
                    "coverage_ratio": 0.0,
                    "claim_support_rate": 0.0,
                    "verification_mode": "no_evidence",
                    "has_conflict": False,
                },
            )

        answer_tokens = set(tokenize_text(answer))
        evidence_tokens: set[str] = set()
        document_titles = {citation.document_title for citation in citations}
        for citation in citations:
            evidence_tokens.update(tokenize_text(citation.snippet))

        overlap = len(answer_tokens & evidence_tokens) / max(len(answer_tokens), 1)
        has_conflict = self.has_conflict(citations)
        claim_checks = self.verify_answer_claims(answer, citations)
        debug = {
            "coverage_ratio": round(overlap, 4),
            "citation_count": len(citations),
            "document_count": len(document_titles),
            "has_conflict": has_conflict,
            **claim_checks,
        }
        if has_conflict:
            return 0.41, "clarify", debug
        if claim_checks["verification_mode"] == "claim_level" and (
            claim_checks["invalid_citation_ids"] or float(claim_checks["claim_support_rate"]) < 0.8
        ):
            return 0.32, "clarify", debug
        if overlap < 0.18:
            return 0.36, "clarify", debug
        confidence_basis = (
            float(claim_checks["claim_support_rate"]) if claim_checks["verification_mode"] == "claim_level" else overlap
        )
        return min(0.92, 0.58 + confidence_basis * 0.34), "answer", debug

    @classmethod
    def verify_answer_claims(cls, answer: str, citations: list[Citation]) -> dict[str, object]:
        claims = cls.extract_claims(answer)
        explicit_mode = any(claim["citation_ids"] for claim in claims)
        invalid_ids: set[int] = set()
        unsupported: list[dict[str, object]] = []
        supported_count = 0
        explicitly_cited_count = 0
        number_mismatches = 0
        polarity_mismatches = 0

        for claim in claims:
            claim_text = str(claim["text"])
            citation_ids = [int(item) for item in claim["citation_ids"]]
            valid_ids = [item for item in citation_ids if 1 <= item <= len(citations)]
            invalid_ids.update(item for item in citation_ids if item not in valid_ids)
            if citation_ids:
                explicitly_cited_count += 1

            selected = [citations[index - 1] for index in valid_ids] if valid_ids else list(citations)
            evidence_text = " ".join(citation.snippet for citation in selected)
            normalized_claim = CITATION_PATTERN.sub("", claim_text).strip()
            claim_tokens = set(tokenize_text(normalized_claim))
            selected_tokens = set(tokenize_text(evidence_text))
            token_overlap = len(claim_tokens & selected_tokens) / max(len(claim_tokens), 1)

            claim_numbers = set(NUMBER_PATTERN.findall(normalized_claim))
            evidence_numbers = set(NUMBER_PATTERN.findall(evidence_text))
            number_mismatch = bool(claim_numbers - evidence_numbers)
            claim_polarity = cls.deontic_polarity(normalized_claim)
            evidence_polarity = cls.deontic_polarity(evidence_text)
            polarity_mismatch = bool(claim_polarity and evidence_polarity and claim_polarity != evidence_polarity)
            missing_explicit_citation = explicit_mode and not citation_ids
            supported = (
                token_overlap >= 0.12
                and not number_mismatch
                and not polarity_mismatch
                and not missing_explicit_citation
                and not any(item not in valid_ids for item in citation_ids)
            )
            if supported:
                supported_count += 1
            else:
                unsupported.append(
                    {
                        "claim": claim_text[:240],
                        "citation_ids": citation_ids,
                        "token_overlap": round(token_overlap, 4),
                        "missing_explicit_citation": missing_explicit_citation,
                        "number_mismatch": number_mismatch,
                        "polarity_mismatch": polarity_mismatch,
                    }
                )
            number_mismatches += int(number_mismatch)
            polarity_mismatches += int(polarity_mismatch)

        denominator = max(len(claims), 1)
        return {
            "verification_mode": "claim_level" if explicit_mode else "response_level",
            "claim_count": len(claims),
            "supported_claim_count": supported_count,
            "claim_support_rate": round(supported_count / denominator, 4) if claims else 0.0,
            "explicit_citation_rate": round(explicitly_cited_count / denominator, 4) if claims else 0.0,
            "invalid_citation_ids": sorted(invalid_ids),
            "unsupported_claims": unsupported[:5],
            "number_mismatch_count": number_mismatches,
            "polarity_mismatch_count": polarity_mismatches,
        }

    @staticmethod
    def extract_claims(answer: str) -> list[dict[str, object]]:
        claims: list[dict[str, object]] = []
        for raw_line in answer.splitlines():
            line = raw_line.strip().lstrip("-*• ")
            if not line or line.startswith(NON_EVIDENCE_PREFIXES):
                continue
            normalized_line = re.sub(r"([.!?。！？])((?:\[\d+\])+)", r"\2\1", line)
            for sentence in SENTENCE_PATTERN.split(normalized_line):
                text = sentence.strip()
                if text:
                    claims.append(
                        {"text": text, "citation_ids": [int(item) for item in CITATION_PATTERN.findall(text)]}
                    )
        return claims

    @staticmethod
    def deontic_polarity(text: str) -> int:
        lowered = text.lower()
        if any(marker in lowered for marker in NEGATIVE_MARKERS):
            return -1
        if any(marker in lowered for marker in POSITIVE_MARKERS):
            return 1
        return 0

    @staticmethod
    def has_conflict(citations: list[Citation]) -> bool:
        topics = (
            ("责任上限", "责任限制", "赔偿上限"),
            ("审计权", "审计"),
            ("数据处理", "跨境", "处理目的"),
            ("安全事件", "事件通知"),
            ("分包", "子处理"),
            ("终止", "解约"),
            ("预算", "超预算"),
        )
        positive_markers = ("可以", "允许", "可在", "may", "can", "permitted")
        negative_markers = ("不得", "不能", "禁止", "must not", "shall not", "not permitted")
        for topic_markers in topics:
            positive_citations: list[Citation] = []
            negative_citations: list[Citation] = []
            for citation in citations:
                if any(
                    marker in citation.document_title.lower() for marker in ("供应商回传", "对方版本", "counterparty")
                ):
                    continue
                snippet = citation.snippet.lower()
                if not any(marker in snippet for marker in topic_markers):
                    continue
                has_positive = any(marker in snippet for marker in positive_markers)
                has_negative = any(marker in snippet for marker in negative_markers)
                if has_positive and not has_negative:
                    positive_citations.append(citation)
                if has_negative and not has_positive:
                    negative_citations.append(citation)
            for positive in positive_citations:
                for negative in negative_citations:
                    if positive.document_title == negative.document_title:
                        continue
                    positive_tokens = set(tokenize_text(positive.snippet))
                    negative_tokens = set(tokenize_text(negative.snippet))
                    similarity = len(positive_tokens & negative_tokens) / max(
                        min(len(positive_tokens), len(negative_tokens)),
                        1,
                    )
                    if similarity >= 0.35:
                        return True
        return False
