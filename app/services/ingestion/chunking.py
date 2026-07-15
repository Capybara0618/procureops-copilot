from __future__ import annotations

import re

from app.services.ingestion.connectors import SourceSection
from app.services.retrieval.embeddings import tokenize_text


TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+")
SENTENCE_ENDINGS = set("。！？；.!?;")
SOFT_BOUNDARIES = ("。", "！", "？", "；", "，", "、", "\n", ";", ",", " ")


def extract_keywords(text: str, limit: int = 12) -> list[str]:
    tokens = [token.lower() for token in tokenize_text(text)]
    scores: dict[str, int] = {}
    for token in tokens:
        if len(token) < 2:
            continue
        scores[token] = scores.get(token, 0) + 1
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [token for token, _ in ordered[:limit]]


def semantic_chunk_sections(
    sections: list[SourceSection],
    max_chars: int = 600,
    overlap_chars: int = 100,
) -> list[dict[str, object]]:
    chunks: list[dict[str, object]] = []

    def append_chunk(section: SourceSection, content: str, chunk_index: int) -> None:
        metadata = dict(section.metadata)
        metadata.setdefault("heading_path", section.heading)
        chunks.append(
            {
                "heading": section.heading,
                "location": f"{section.location} chunk {chunk_index}",
                "content": content.strip(),
                "keywords": extract_keywords(content),
                "token_count": len(tokenize_text(content)),
                "metadata": metadata,
            }
        )

    def split_sentences(text: str) -> list[str]:
        sentences: list[str] = []
        buffer: list[str] = []
        for char in text:
            if char in "\r\n":
                candidate = "".join(buffer).strip()
                if candidate:
                    sentences.append(candidate)
                buffer = []
                continue
            buffer.append(char)
            if char in SENTENCE_ENDINGS:
                candidate = "".join(buffer).strip()
                if candidate:
                    sentences.append(candidate)
                buffer = []
        candidate = "".join(buffer).strip()
        if candidate:
            sentences.append(candidate)
        return sentences

    def split_long_sentence(sentence: str) -> list[str]:
        text = sentence.strip()
        if len(text) <= max_chars:
            return [text]
        parts: list[str] = []
        start = 0
        while start < len(text):
            end = min(len(text), start + max_chars)
            if end < len(text):
                window = text[start:end]
                boundary = max(window.rfind(boundary) for boundary in SOFT_BOUNDARIES)
                if boundary > int(max_chars * 0.55):
                    end = start + boundary + 1
            part = text[start:end].strip()
            if part:
                parts.append(part)
            if end >= len(text):
                break
            start = max(end - overlap_chars, start + 1)
        return parts

    def join_units(units: list[str]) -> str:
        return "\n".join(unit.strip() for unit in units if unit.strip()).strip()

    def overlap_units(units: list[str]) -> list[str]:
        if overlap_chars <= 0:
            return []
        selected: list[str] = []
        for unit in reversed(units):
            candidate = [unit, *selected]
            if len(join_units(candidate)) > overlap_chars and selected:
                break
            if len(join_units(candidate)) > max_chars:
                break
            selected = candidate
        return selected

    for section in sections:
        units: list[str] = []
        for sentence in split_sentences(section.content):
            units.extend(split_long_sentence(sentence))
        current = ""
        current_units: list[str] = []
        chunk_index = 1
        for unit in units:
            candidate_units = [*current_units, unit]
            candidate = join_units(candidate_units)
            if len(candidate) > max_chars and current_units:
                append_chunk(section, current, chunk_index)
                chunk_index += 1
                current_units = overlap_units(current_units)
                while current_units and len(join_units([*current_units, unit])) > max_chars:
                    current_units = current_units[1:]
                current_units.append(unit)
                current = join_units(current_units)
            else:
                current_units = candidate_units
                current = candidate

        if current.strip():
            append_chunk(section, current, chunk_index)

    return chunks
