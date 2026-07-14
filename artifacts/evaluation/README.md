# Evaluation Artifacts

These files are committed as reproducible portfolio evidence, not as production-quality claims.

| Directory | Purpose | Key result |
| --- | --- | --- |
| `business_regression_100_2026-07-14` | Fixed 100-case structured business-contract regression with deterministic generation | BM25 and Hybrid: 100% contract pass rate |
| `final_2026-07-14` | Stratified 20-case real `gpt-4o-mini` validation | 32/32 LLM requests succeeded, 0 failed, 51,778 tokens |
| `retrieval_hard_2026-07-14` | Retrieval-only ablation across keyword, paraphrase, noisy and multi-signal queries | Hybrid Hit@5 100% vs BM25 95%; MRR 0.6833 vs 0.6667 |

Each evaluation includes a compact Markdown summary, machine-readable JSON and a UTF-8-BOM case-level CSV. API credentials are never stored. See `docs/evaluation.md` for protocol, commands, denominators and limitations.
