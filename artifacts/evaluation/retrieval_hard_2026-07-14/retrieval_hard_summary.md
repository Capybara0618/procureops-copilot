# Hard Retrieval Ablation

This benchmark isolates retrieval from answer generation and uses four realistic query styles.
Primary-document labels are fixed before running the pipelines.

| Pipeline | Hit@1 | Hit@5 | MRR | Avg latency (ms) |
| --- | ---: | ---: | ---: | ---: |
| bm25_only | 50.0% | 95.0% | 0.6667 | 16.27 |
| hybrid_rrf | 50.0% | 100.0% | 0.6833 | 148.91 |

## Query-style breakdown

### bm25_only

| Style | Hit@1 | Hit@5 | MRR |
| --- | ---: | ---: | ---: |
| keyword | 60.0% | 100.0% | 0.7167 |
| paraphrase | 40.0% | 100.0% | 0.7000 |
| noisy | 40.0% | 100.0% | 0.5833 |
| multi_signal | 60.0% | 80.0% | 0.6667 |

### hybrid_rrf

| Style | Hit@1 | Hit@5 | MRR |
| --- | ---: | ---: | ---: |
| keyword | 60.0% | 100.0% | 0.7333 |
| paraphrase | 40.0% | 100.0% | 0.7000 |
| noisy | 40.0% | 100.0% | 0.5833 |
| multi_signal | 60.0% | 100.0% | 0.7167 |
