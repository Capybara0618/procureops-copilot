from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    document_title: str
    source_type: str
    location: str
    content: str
    heading: str
    score: float
    score_breakdown: dict[str, float] = field(default_factory=dict)
    document_version: int = 1
    authority_level: str = "internal_policy"


@dataclass
class ChunkRecord:
    chunk_id: str
    document_id: str
    document_title: str
    document_tags: str
    source_type: str
    location: str
    content: str
    heading: str
    searchable_text: str
    tokens: list[str]
    document_version: int = 1
    authority_level: str = "internal_policy"
