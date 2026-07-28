from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"
DEFAULT_EMBEDDING_DIMENSIONS = 512


@dataclass(frozen=True)
class Settings:
    app_name: str
    database_url: str
    openai_api_base: str
    openai_api_key: str
    openai_model: str
    openai_timeout_seconds: float
    openai_max_retries: int
    openai_max_concurrency: int
    openai_max_output_tokens: int
    openai_circuit_failure_threshold: int
    openai_circuit_cooldown_seconds: float
    openai_input_cost_per_million: float
    openai_output_cost_per_million: float
    embedding_backend: str
    embedding_model: str
    embedding_model_revision: str
    embedding_device: str
    embedding_dimensions: int
    reranker_model: str
    reranker_device: str
    reranker_enabled: bool
    reranker_prewarm: bool
    reranker_max_length: int
    default_top_k: int
    redis_url: str
    redis_key_prefix: str
    retrieval_cache_ttl_seconds: int
    task_queue_mode: str
    task_queue_name: str
    demo_mode: bool
    auth_session_ttl_hours: int
    auth_max_failed_attempts: int
    auth_failure_window_seconds: int
    max_upload_bytes: int
    allow_remote_ingestion: bool
    remote_ingestion_allowed_hosts: tuple[str, ...]
    max_pdf_pages: int
    max_docx_uncompressed_bytes: int
    max_parsed_characters: int
    storage_dir: Path
    api_base_url: str


def build_settings(**overrides: object) -> Settings:
    storage_value = overrides.get("storage_dir") or os.getenv("STORAGE_DIR", "data/uploads")
    storage_dir = Path(storage_value)
    if not storage_dir.is_absolute():
        storage_dir = BASE_DIR / storage_dir

    reranker_enabled_value = overrides.get("reranker_enabled")
    if reranker_enabled_value is None:
        reranker_enabled_value = os.getenv("RERANKER_ENABLED", "false")
    reranker_prewarm_value = overrides.get("reranker_prewarm")
    if reranker_prewarm_value is None:
        reranker_prewarm_value = os.getenv("RERANKER_PREWARM", "true")
    embedding_model_value = (
        overrides["embedding_model"]
        if "embedding_model" in overrides
        else os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
    )
    openai_api_base_value = (
        overrides["openai_api_base"]
        if "openai_api_base" in overrides
        else os.getenv("OPENAI_API_BASE") or os.getenv("OPENAI_BASE_URL", "")
    )
    openai_api_key_value = (
        overrides["openai_api_key"] if "openai_api_key" in overrides else os.getenv("OPENAI_API_KEY", "")
    )
    redis_url_value = overrides["redis_url"] if "redis_url" in overrides else os.getenv("REDIS_URL", "")

    return Settings(
        app_name=str(overrides.get("app_name") or os.getenv("APP_NAME", "ProcureOps Copilot")),
        database_url=str(
            overrides.get("database_url")
            or os.getenv("DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/knowledgeops")
        ),
        openai_api_base=str(openai_api_base_value),
        openai_api_key=str(openai_api_key_value),
        openai_model=str(overrides.get("openai_model") or os.getenv("OPENAI_MODEL", "gpt-4o-mini")),
        openai_timeout_seconds=float(
            overrides.get("openai_timeout_seconds") or os.getenv("OPENAI_TIMEOUT_SECONDS", "20")
        ),
        openai_max_retries=int(overrides.get("openai_max_retries") or os.getenv("OPENAI_MAX_RETRIES", "2")),
        openai_max_concurrency=int(overrides.get("openai_max_concurrency") or os.getenv("OPENAI_MAX_CONCURRENCY", "4")),
        openai_max_output_tokens=int(
            overrides.get("openai_max_output_tokens") or os.getenv("OPENAI_MAX_OUTPUT_TOKENS", "1200")
        ),
        openai_circuit_failure_threshold=int(
            overrides.get("openai_circuit_failure_threshold") or os.getenv("OPENAI_CIRCUIT_FAILURE_THRESHOLD", "5")
        ),
        openai_circuit_cooldown_seconds=float(
            overrides.get("openai_circuit_cooldown_seconds") or os.getenv("OPENAI_CIRCUIT_COOLDOWN_SECONDS", "30")
        ),
        openai_input_cost_per_million=float(
            overrides.get("openai_input_cost_per_million") or os.getenv("OPENAI_INPUT_COST_PER_1M", "0")
        ),
        openai_output_cost_per_million=float(
            overrides.get("openai_output_cost_per_million") or os.getenv("OPENAI_OUTPUT_COST_PER_1M", "0")
        ),
        embedding_backend=str(overrides.get("embedding_backend") or os.getenv("EMBEDDING_BACKEND", "stable_hash"))
        .strip()
        .lower(),
        embedding_model=str(embedding_model_value),
        embedding_model_revision=str(
            overrides.get("embedding_model_revision")
            or os.getenv("EMBEDDING_MODEL_REVISION", "")
        ),
        embedding_device=str(overrides.get("embedding_device") or os.getenv("EMBEDDING_DEVICE", "cpu")),
        embedding_dimensions=int(
            overrides.get("embedding_dimensions")
            or os.getenv("EMBEDDING_DIMENSIONS", str(DEFAULT_EMBEDDING_DIMENSIONS))
        ),
        reranker_model=str(overrides.get("reranker_model") or os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-base")),
        reranker_device=str(overrides.get("reranker_device") or os.getenv("RERANKER_DEVICE", "auto")),
        reranker_enabled=str(reranker_enabled_value).lower() in {"1", "true", "yes", "on"},
        reranker_prewarm=str(reranker_prewarm_value).lower() in {"1", "true", "yes", "on"},
        reranker_max_length=int(overrides.get("reranker_max_length") or os.getenv("RERANKER_MAX_LENGTH", "384")),
        default_top_k=int(overrides.get("default_top_k") or os.getenv("DEFAULT_TOP_K", "5")),
        redis_url=str(redis_url_value),
        redis_key_prefix=str(
            overrides.get("redis_key_prefix") or os.getenv("REDIS_KEY_PREFIX", "procureops:retrieval:")
        ),
        retrieval_cache_ttl_seconds=int(
            overrides.get("retrieval_cache_ttl_seconds") or os.getenv("RETRIEVAL_CACHE_TTL_SECONDS", "120")
        ),
        task_queue_mode=str(overrides.get("task_queue_mode") or os.getenv("TASK_QUEUE_MODE", "inline")).strip().lower(),
        task_queue_name=str(
            overrides.get("task_queue_name") or os.getenv("TASK_QUEUE_NAME", "procureops-indexing")
        ).strip(),
        demo_mode=str(overrides.get("demo_mode", os.getenv("DEMO_MODE", "false"))).lower()
        in {"1", "true", "yes", "on"},
        auth_session_ttl_hours=int(
            overrides.get("auth_session_ttl_hours") or os.getenv("AUTH_SESSION_TTL_HOURS", "12")
        ),
        auth_max_failed_attempts=int(
            overrides.get("auth_max_failed_attempts") or os.getenv("AUTH_MAX_FAILED_ATTEMPTS", "5")
        ),
        auth_failure_window_seconds=int(
            overrides.get("auth_failure_window_seconds") or os.getenv("AUTH_FAILURE_WINDOW_SECONDS", "300")
        ),
        max_upload_bytes=int(overrides.get("max_upload_bytes") or os.getenv("MAX_UPLOAD_BYTES", str(20 * 1024 * 1024))),
        allow_remote_ingestion=str(
            overrides.get("allow_remote_ingestion", os.getenv("ALLOW_REMOTE_INGESTION", "false"))
        ).lower()
        in {"1", "true", "yes", "on"},
        remote_ingestion_allowed_hosts=tuple(
            host.strip().lower()
            for host in str(
                overrides.get("remote_ingestion_allowed_hosts") or os.getenv("REMOTE_INGESTION_ALLOWED_HOSTS", "")
            ).split(",")
            if host.strip()
        ),
        max_pdf_pages=int(overrides.get("max_pdf_pages") or os.getenv("MAX_PDF_PAGES", "100")),
        max_docx_uncompressed_bytes=int(
            overrides.get("max_docx_uncompressed_bytes")
            or os.getenv("MAX_DOCX_UNCOMPRESSED_BYTES", str(50 * 1024 * 1024))
        ),
        max_parsed_characters=int(
            overrides.get("max_parsed_characters") or os.getenv("MAX_PARSED_CHARACTERS", "2000000")
        ),
        storage_dir=storage_dir,
        api_base_url=str(overrides.get("api_base_url") or os.getenv("API_BASE_URL", "http://localhost:8000")),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return build_settings()
