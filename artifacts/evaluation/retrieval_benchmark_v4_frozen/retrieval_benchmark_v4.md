# retrieval_benchmark_v4

- Generated: `2026-07-27T12:15:40.626398+00:00`
- Dataset: `data\evaluation\retrieval_benchmark_v4.jsonl`
- Dataset SHA-256: `d52ddfad2d4189392e9d64c4f4d6659512af41092d06529454b76769b9571947`
- Cases: `40`

| Pipeline | Recall@K | nDCG@K | MRR | p50 / p95 ms |
|---|---:|---:|---:|---:|
| bm25_only | 0.5917 | 0.6417 | 0.8250 | 20.59 / 30.88 |
| hybrid_rrf | 0.5125 | 0.5508 | 0.7583 | 88.20 / 210.34 |
| adaptive | 0.5917 | 0.6417 | 0.8250 | 20.80 / 27.24 |
