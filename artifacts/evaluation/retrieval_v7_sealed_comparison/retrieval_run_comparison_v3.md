# Retrieval Run Comparison

- Dataset SHA-256: `8afa666cc8a59648176d71e5e804880e709a188bbd056bd8b45f632934953d3f`
- Cases: `60`
- Recommended run: `retrieval_v7_sealed_adaptive_formal`
- Rule: maximize case-macro Recall, then topic-macro Recall, then case-macro nDCG, then minimize independently measured P95 latency
- Protocol validation: `passed`

| Run | Recall | nDCG | MRR | Topic Recall | Semantic calls | Avg ms | P95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| retrieval_v7_sealed_bm25_formal | 0.8431 | 0.8161 | 0.9186 | 0.8431 | 0.0% | 24.21 | 28.03 |
| retrieval_v7_sealed_hybrid_formal | 0.8375 | 0.8166 | 0.9186 | 0.8375 | 100.0% | 155.82 | 296.30 |
| retrieval_v7_sealed_adaptive_formal | 0.8431 | 0.8181 | 0.9186 | 0.8431 | 35.0% | 92.49 | 291.00 |
