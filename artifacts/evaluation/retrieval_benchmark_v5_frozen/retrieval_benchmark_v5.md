# retrieval_benchmark_v5

- Generated: `2026-07-27T12:19:43.736124+00:00`
- Dataset: `data\evaluation\retrieval_benchmark_v5.jsonl`
- Dataset SHA-256: `49b8fe60d1eeb6964174caa7e7dd55188c3978e18f6b3b951319875591962413`
- Cases: `40`

| Pipeline | Recall@K | nDCG@K | MRR | p50 / p95 ms |
|---|---:|---:|---:|---:|
| bm25_only | 0.6042 | 0.7305 | 0.8542 | 21.05 / 24.99 |
| hybrid_rrf | 0.6333 | 0.7393 | 0.8500 | 111.38 / 219.43 |
| adaptive | 0.6042 | 0.7305 | 0.8542 | 37.88 / 49.59 |
