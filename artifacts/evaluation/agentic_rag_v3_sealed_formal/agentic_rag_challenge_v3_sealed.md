# agentic_rag_challenge_v3_sealed

- Generated: `2026-07-28T06:06:21.576060+00:00`
- Dataset: `data\evaluation\agentic_rag_challenge_v3_sealed.jsonl`
- Dataset SHA-256: `9c35e95f5bd4e2c14671970bc71aaea1d86b0c108298bae77dd8b5cd193fa4e4`
- Cases: `24`
- Control-contract passed: `12/24`
- Model requests / tokens: `0 / 0`
- Tool calls: `113`
- Retrieval rounds: `77`
- Semantic invocation rate: `42.86%`
- Replan rate: `54.17%`
- Resolved / complete evidence rate: `100.00% / 95.83%`
- Action counts: `{"answer": 18, "clarify": 6}`
- Average latency: `2.18s`
- Natural-case evidence coverage, Agentic vs single-pass: `91.67% vs 97.92%` (`-6.25%`)
- Natural-case complete evidence, Agentic vs single-pass: `87.50% vs 93.75%`

| Check | Pass rate | Applicable |
|---|---:|---:|
| action | 100.00% | 24 |
| adaptive_control | 66.67% | 24 |
| control_fixture | 100.00% | 8 |
| evidence_comparison | 75.00% | 4 |
| evidence_recovered | 100.00% | 8 |
| evidence_titles | 87.50% | 24 |
| forbidden_tools | 100.00% | 24 |
| hybrid_on_retry | 100.00% | 8 |
| minimum_citations | 100.00% | 24 |
| model_path | 100.00% | 24 |
| query_revised | 100.00% | 8 |
| replan | 79.17% | 24 |
| required_tools | 100.00% | 24 |
| retry_expected_evidence | 75.00% | 8 |
| semantic_on_retry | 100.00% | 8 |
| single_gap_revision | 75.00% | 8 |
