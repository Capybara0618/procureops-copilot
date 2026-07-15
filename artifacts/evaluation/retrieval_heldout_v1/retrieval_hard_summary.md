# Hard Retrieval Ablation

This benchmark isolates retrieval from answer generation and uses a manually curated held-out JSONL set.
Queries and acceptable-document labels are versioned independently from the synthetic business-case generator.

| Pipeline | Hit@1 (95% CI) | Hit@5 (95% CI) | MRR (95% CI) | p50 / p95 latency (ms) |
| --- | ---: | ---: | ---: | ---: |
| bm25_only | 80.0% (62.7%–90.5%) | 100.0% (88.6%–100.0%) | 0.8944 (0.8111–0.9667) | 26.20 / 34.13 |
| hybrid_rrf | 80.0% (62.7%–90.5%) | 100.0% (88.6%–100.0%) | 0.8944 (0.8111–0.9667) | 92.88 / 124.88 |
| adaptive | 80.0% (62.7%–90.5%) | 100.0% (88.6%–100.0%) | 0.8944 (0.8111–0.9667) | 38.50 / 65.11 |

## Query-style breakdown

### bm25_only

| Style | Hit@1 | Hit@5 | MRR |
| --- | ---: | ---: | ---: |
| keyword | 87.5% | 100.0% | 0.9375 |
| paraphrase | 72.7% | 100.0% | 0.8485 |
| noisy | 100.0% | 100.0% | 1.0000 |
| multi_signal | 60.0% | 100.0% | 0.8000 |

### hybrid_rrf

| Style | Hit@1 | Hit@5 | MRR |
| --- | ---: | ---: | ---: |
| keyword | 87.5% | 100.0% | 0.9375 |
| paraphrase | 72.7% | 100.0% | 0.8485 |
| noisy | 100.0% | 100.0% | 1.0000 |
| multi_signal | 60.0% | 100.0% | 0.8000 |

### adaptive

| Style | Hit@1 | Hit@5 | MRR |
| --- | ---: | ---: | ---: |
| keyword | 87.5% | 100.0% | 0.9375 |
| paraphrase | 72.7% | 100.0% | 0.8485 |
| noisy | 100.0% | 100.0% | 1.0000 |
| multi_signal | 60.0% | 100.0% | 0.8000 |
