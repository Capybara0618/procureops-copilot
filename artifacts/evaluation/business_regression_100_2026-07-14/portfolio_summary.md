# Portfolio Evaluation Summary

- Generated at: `2026-07-14T08:21:18.897709+00:00`
- Model: `gpt-4o-mini`
- Embedding: `BAAI/bge-small-zh-v1.5`
- Cases: `100` stratified cases

| Pipeline | Pass Rate | Tag Recall | Missing Recall | Citation Match | LLM Calls | Tokens | Avg Latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| bm25_only | 100.0% | 100.0% | 100.0% | 100.0% | 0 | 0 | 64 ms |
| hybrid_rrf | 100.0% | 100.0% | 100.0% | 100.0% | 0 | 0 | 286 ms |

`bm25_only` and `hybrid_rrf` use deterministic generation so the retrieval change is reproducible. `full_agent` uses the configured real model. Per-case LLM request, success, failure, token and latency fields make any deterministic gate or fallback visible.
