# Evaluation Artifacts

These files are committed as reproducible portfolio evidence, not as production-quality claims.

| Directory | Purpose | Key result |
| --- | --- | --- |
| `retrieval_benchmark_v5_frozen` | Final 40-case frozen retrieval set over 30 policy documents, with bootstrap 95% CI | Hybrid nDCG@3 0.7393 / MRR 0.8500; Adaptive 39.06ms average, 71.4% below full Hybrid with a 2.91pp Recall@3 trade-off |
| `retrieval_benchmark_v4_frozen` | First expanded-corpus frozen run retained as failure evidence | Adaptive Recall@3 0.5917 exposed missing AI/sourcing/renewal/acceptance routing vocabulary |
| `agentic_rag_benchmark_v4_frozen_deterministic` | Final 20-case frozen deterministic boundary regression | 18/20; both misses were evidence-title coverage failures, while action/tool/boundary checks all passed |
| `agentic_rag_benchmark_v4_frozen_real_model` | Final 20-case frozen `gpt-4o-mini` Agent contract evaluation | 19/20 (95%; Wilson 95% CI 76.39%–99.11%); model planning/tool path 20/20; one legal compare/DPA evidence miss |
| `agentic_rag_benchmark_v3_frozen_deterministic` | First expanded-corpus Agent regression retained as failure evidence | 19/20; a renewal lock-in miss drove topic-routing changes |
| `retrieval_benchmark_v2_pgvector_bge_top3` | 32-case dual-domain graded retrieval benchmark on PostgreSQL/pgvector + BGE | Adaptive: Recall@3 0.8333, nDCG@3 0.8239, MRR 0.9219, 16.17ms average |
| `agentic_rag_benchmark_v1_deterministic` | 12-case deterministic Agent contract regression | 12/12, zero model requests |
| `agentic_rag_benchmark_v1_real_model_4` | First real-model failure-discovery run on four cases | 2/4, 16.5 requests/case, 22,251.5 tokens/case |
| `agentic_rag_benchmark_v1_real_model_final` | Final 12-case `gpt-4o-mini` Agentic RAG run | 12/12 contract pass; 5.42 requests/case; generation-source breakdown retained |
| `business_regression_100_2026-07-14` | Fixed 100-case structured business-contract regression with deterministic generation | BM25 and Hybrid: 100% contract pass rate |
| `final_2026-07-14` | Stratified 20-case real `gpt-4o-mini` validation | 32/32 LLM requests succeeded, 0 failed, 51,778 tokens |
| `retrieval_hard_2026-07-14` | Retrieval-only ablation across keyword, paraphrase, noisy and multi-signal queries | Hybrid Hit@5 100% vs BM25 95%; MRR 0.6833 vs 0.6667 |

Current evaluations include a compact Markdown summary and machine-readable JSON with dataset hashes, confidence intervals, per-case traces, tool paths, citations, tokens and latency. Runtime uploads and credentials are never committed. Historical runs are retained as baselines and failure evidence. See `docs/evaluation.md` for protocols, denominators and limitations.
