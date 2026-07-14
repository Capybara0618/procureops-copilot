# Portfolio Evaluation Summary

- Generated at: `2026-07-14T08:08:56.426763+00:00`
- Model: `gpt-4o-mini`
- Embedding: `BAAI/bge-small-zh-v1.5`
- Cases: `20` stratified cases

| Pipeline | Pass Rate | Tag Recall | Missing Recall | Citation Match | LLM Calls | Tokens | Avg Latency |
|---|---:|---:|---:|---:|---:|---:|---:|
| bm25_only | 100.0% | 100.0% | 100.0% | 100.0% | 0 | 0 | 44 ms |
| hybrid_rrf | 100.0% | 100.0% | 100.0% | 100.0% | 0 | 0 | 102 ms |
| full_agent | 100.0% | 100.0% | 100.0% | 100.0% | 32 | 51778 | 17626 ms |

`bm25_only` and `hybrid_rrf` use deterministic generation so the retrieval change is reproducible. `full_agent` uses the configured real model. In this run all 20 cases reached the model path: 32 requests succeeded and 0 failed.
