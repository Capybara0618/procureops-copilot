from __future__ import annotations

from app.core.config import build_settings


def test_openai_base_url_compatibility_alias(monkeypatch):
    monkeypatch.delenv("OPENAI_API_BASE", raising=False)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://model-gateway.example/v1")

    settings = build_settings(database_url="sqlite:///:memory:", embedding_model="")

    assert settings.openai_api_base == "https://model-gateway.example/v1"


def test_openai_api_base_takes_precedence_over_alias(monkeypatch):
    monkeypatch.setenv("OPENAI_API_BASE", "https://primary.example/v1")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://alias.example/v1")

    settings = build_settings(database_url="sqlite:///:memory:", embedding_model="")

    assert settings.openai_api_base == "https://primary.example/v1"


def test_explicit_empty_optional_connections_disable_environment_fallback(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "environment-secret")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://model-gateway.example/v1")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    settings = build_settings(
        database_url="sqlite:///:memory:",
        embedding_model="",
        openai_api_key="",
        openai_api_base="",
        redis_url="",
    )

    assert settings.openai_api_key == ""
    assert settings.openai_api_base == ""
    assert settings.redis_url == ""


def test_remote_ingestion_is_default_deny_with_resource_limits(monkeypatch):
    monkeypatch.delenv("ALLOW_REMOTE_INGESTION", raising=False)
    settings = build_settings(database_url="sqlite:///:memory:", embedding_model="")

    assert settings.allow_remote_ingestion is False
    assert settings.remote_ingestion_allowed_hosts == ()
    assert settings.max_pdf_pages == 100
    assert settings.max_docx_uncompressed_bytes == 50 * 1024 * 1024
