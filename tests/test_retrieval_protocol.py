from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from scripts import analyze_retrieval_runs, evaluate_rag


def _cli_args(dataset):
    return SimpleNamespace(
        dataset=dataset,
        pipelines=["adaptive"],
        top_k=5,
        embedding_backend="sentence_transformer",
        embedding_model="BAAI/bge-small-zh-v1.5",
        embedding_revision="immutable-revision",
        embedding_dimensions=512,
        reranker_enabled=False,
        bm25_rrf_weight=1.0,
        semantic_rrf_weight=1.0,
    )


def test_sealed_cli_configuration_must_match_protocol(tmp_path):
    dataset = tmp_path / "sealed.jsonl"
    dataset.write_text('{"case_id":"sealed"}\n', encoding="utf-8")
    manifest = {
        "dataset": {"sha256": hashlib.sha256(dataset.read_bytes()).hexdigest()},
        "locked_configuration": {
            "pipelines": ["bm25_only", "hybrid_rrf", "adaptive"],
            "top_k": 5,
            "embedding_backend": "sentence_transformer",
            "embedding_model": "BAAI/bge-small-zh-v1.5",
            "embedding_model_revision": "immutable-revision",
            "embedding_dimensions": 512,
            "reranker_enabled": False,
            "rrf_weights": {"bm25": 1.0, "semantic": 1.0},
        },
    }

    evaluate_rag._assert_cli_matches_protocol(_cli_args(dataset), manifest)

    mismatched = _cli_args(dataset)
    mismatched.top_k = 10
    with pytest.raises(ValueError, match="top_k=10"):
        evaluate_rag._assert_cli_matches_protocol(mismatched, manifest)


def test_protocol_analysis_rejects_source_drift():
    knowledge = [{"title": "policy.md", "sha256": "corpus", "bytes": 10}]
    sources = [{"path": "retrieval.py", "sha256": "source"}]
    manifest = {
        "dataset": {"sha256": "dataset"},
        "corpus": {"items_sha256": analyze_retrieval_runs._manifest_sha256(knowledge)},
        "evaluation_sources": sources,
        "locked_configuration": {
            "pipelines": ["bm25_only", "adaptive"],
            "top_k": 5,
            "embedding_backend": "sentence_transformer",
            "embedding_model": "BAAI/bge-small-zh-v1.5",
            "embedding_model_revision": "immutable-revision",
            "embedding_dimensions": 512,
            "reranker_enabled": False,
            "fusion_policy": "document_rrf_v2",
            "routing_policy": "adaptive_query_shape_v3",
            "rrf_k": 60,
            "rrf_weights": {"bm25": 1.0, "semantic": 1.0},
        },
    }

    def report(pipeline: str, source_manifest):
        return {
            "knowledge_manifest": knowledge,
            "dataset": {"sha256": "dataset"},
            "pipelines": {pipeline: {}},
            "runtime": {
                "sealed_run": True,
                "protocol_validation": {"status": "passed"},
                "top_k": 5,
                "embedding_backend": "sentence_transformer",
                "embedding_model": "BAAI/bge-small-zh-v1.5",
                "embedding_model_revision": "immutable-revision",
                "embedding_dimensions": 512,
                "reranker_enabled": False,
                "fusion_policy_version": "document_rrf_v2",
                "routing_policy_version": "adaptive_query_shape_v3",
                "rrf_k": 60,
                "rrf_weights": {"bm25": 1.0, "semantic": 1.0},
                "evaluation_source_manifest": source_manifest,
            },
        }

    passed = analyze_retrieval_runs._validate_protocol(
        manifest=manifest,
        reports=[report("bm25_only", sources), report("adaptive", sources)],
    )
    assert passed["status"] == "passed"

    failed = analyze_retrieval_runs._validate_protocol(
        manifest=manifest,
        reports=[
            report("bm25_only", sources),
            report("adaptive", [{"path": "retrieval.py", "sha256": "changed"}]),
        ],
    )
    assert failed["status"] == "failed"
    assert any("source manifests differ" in error for error in failed["errors"])
