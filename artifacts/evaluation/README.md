# Evaluation Artifacts

These files are committed as reproducible portfolio evidence, not as production-quality claims.

| Directory | Purpose | Key result |
| --- | --- | --- |
| `retrieval_benchmark_v2_pgvector_bge_top3` | 32-case dual-domain graded retrieval benchmark on PostgreSQL/pgvector + BGE | Adaptive: Recall@3 0.8333, nDCG@3 0.8239, MRR 0.9219, 16.17ms average |
| `agentic_rag_benchmark_v1_deterministic` | 12-case deterministic Agent contract regression | 12/12, zero model requests |
| `agentic_rag_benchmark_v1_real_model_4` | First real-model failure-discovery run on four cases | 2/4, 16.5 requests/case, 22,251.5 tokens/case |
| `agentic_rag_benchmark_v1_real_model_final` | Final 12-case `gpt-4o-mini` Agentic RAG run | 12/12 contract pass; 5.42 requests/case; generation-source breakdown retained |
| `business_regression_100_2026-07-14` | Fixed 100-case structured business-contract regression with deterministic generation | BM25 and Hybrid: 100% contract pass rate |
| `final_2026-07-14` | Stratified 20-case real `gpt-4o-mini` validation | 32/32 LLM requests succeeded, 0 failed, 51,778 tokens |
| `retrieval_hard_2026-07-14` | Retrieval-only ablation across keyword, paraphrase, noisy and multi-signal queries | Hybrid Hit@5 100% vs BM25 95%; MRR 0.6833 vs 0.6667 |

Current V2 evaluations include a compact Markdown summary and machine-readable JSON with dataset hashes, per-case traces, tool paths, citations, tokens and latency. Runtime uploads and credentials are never committed. Historical V1 artifacts are retained only as baselines. See `docs/evaluation.md` for protocols, denominators and limitations.
