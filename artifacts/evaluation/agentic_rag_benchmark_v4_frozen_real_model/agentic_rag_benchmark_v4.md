# agentic_rag_benchmark_v4

- Generated: `2026-07-27T12:30:49.923004+00:00`
- Dataset: `data\evaluation\agentic_rag_benchmark_v4.jsonl`
- Dataset SHA-256: `ec9235880da2874b3ecb31c3f053b0cdca140e222a61dda645f73b7e189b2518`
- Cases: `20`

- Passed: `19/20`
- Model requests: `120`
- Total tokens: `159337`
- Average latency: `33.32s`
- Planning sources: `{"model": 20}`
- Generation sources: `{"model": 5, "source_context_guardrail": 4, "deterministic_fallback": 11}`

| Check | Pass rate |
|---|---:|
| action | 100.00% |
| evidence_titles | 95.00% |
| forbidden_tools | 100.00% |
| minimum_citations | 100.00% |
| model_path | 100.00% |
| replan | 100.00% |
| required_tools | 95.00% |
