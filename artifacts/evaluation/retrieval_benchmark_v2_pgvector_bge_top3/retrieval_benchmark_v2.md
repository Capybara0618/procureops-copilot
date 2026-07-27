# retrieval_benchmark_v2

- Generated: `2026-07-27T10:03:58.852169+00:00`
- Dataset: `data\evaluation\retrieval_benchmark_v2.jsonl`
- Dataset SHA-256: `c45b5a383c3a9824f183bec04b8d72e4eb58dfa20bc0aa5cf01a09d476ba7727`
- Cases: `32`

| Pipeline | Recall@K | nDCG@K | MRR | p50 / p95 ms |
|---|---:|---:|---:|---:|
| bm25_only | 0.8333 | 0.8176 | 0.9062 | 15.61 / 20.93 |
| hybrid_rrf | 0.8021 | 0.7782 | 0.8854 | 38.31 / 66.99 |
| adaptive | 0.8333 | 0.8239 | 0.9219 | 15.11 / 26.15 |
