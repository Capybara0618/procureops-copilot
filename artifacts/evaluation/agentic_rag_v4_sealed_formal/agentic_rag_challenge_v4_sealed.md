# agentic_rag_challenge_v4_sealed

- Generated: `2026-07-28T06:49:28.206744+00:00`
- Dataset: `data\evaluation\agentic_rag_challenge_v4_sealed.jsonl`
- Dataset SHA-256: `bc09ba0c15e804b21d066cf88bb740e379de7d0ae5e44a269a9eafa9f68205d8`
- Cases: `24`
- Control-contract passed: `23/24`
- Model requests / tokens: `0 / 0`
- Tool calls: `87`
- Retrieval rounds: `55`
- Semantic invocation rate: `30.91%`
- Replan rate: `33.33%`
- Resolved / complete evidence rate: `100.00% / 100.00%`
- Action counts: `{"answer": 20, "clarify": 4}`
- Average latency: `1.75s`
- Natural-case evidence coverage, Agentic vs single-pass: `100.00% vs 96.88%` (`+3.12%`)
- Natural-case complete evidence, Agentic vs single-pass: `100.00% vs 87.50%`

| Check | Pass rate | Applicable |
|---|---:|---:|
| action | 100.00% | 24 |
| adaptive_control | 100.00% | 24 |
| control_fixture | 100.00% | 8 |
| evidence_comparison | 87.50% | 8 |
| evidence_recovered | 100.00% | 8 |
| evidence_titles | 100.00% | 24 |
| forbidden_tools | 100.00% | 24 |
| hybrid_on_retry | 100.00% | 8 |
| minimum_citations | 100.00% | 24 |
| model_path | 100.00% | 24 |
| query_revised | 100.00% | 8 |
| replan | 100.00% | 24 |
| required_tools | 100.00% | 24 |
| retry_expected_evidence | 100.00% | 8 |
| semantic_on_retry | 100.00% | 8 |
| single_gap_revision | 100.00% | 8 |
