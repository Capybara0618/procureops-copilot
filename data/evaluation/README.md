# 评测数据索引

## Canonical sealed sets

| 文件 | 用途 | 规模 |
|---|---|---:|
| `retrieval_benchmark_v7_sealed.jsonl` | Top-5 检索正式评测 | 60 |
| `retrieval_benchmark_v7_sealed_manifest.json` | V7 数据、语料、源码与运行协议 | — |
| `agentic_rag_challenge_v3_sealed.jsonl` | 旧 Agentic 失败发现 | 24 |
| `agentic_rag_challenge_v3_sealed_manifest.json` | V3 封存协议 | — |
| `agentic_rag_challenge_v4_sealed.jsonl` | 修复后 Agentic 正式评测 | 24 |
| `agentic_rag_challenge_v4_sealed_manifest.json` | V4 封存协议 | — |

V7 与 V4 是当前唯一的最终结果数据；V3 只作为失败驱动优化的历史证据。

## Development references

以下数据被 sealed Manifest 的 `development_references` 引用，因此继续纳入版本控制，但不作为最终指标：

- `retrieval_benchmark_v5.jsonl`
- `retrieval_benchmark_v6_blind.jsonl`
- `retrieval_benchmark_v6_blind_manifest.json`
- `agentic_rag_benchmark_v1.jsonl` 至 `v4.jsonl`
- `adaptive_rag_challenge_v1.jsonl`
- `adaptive_rag_challenge_v2.jsonl`

`retrieval_benchmark_v2/v3/v4` 与 `retrieval_heldout_v1` 是构建脚本和回归测试仍会读取的 legacy fixtures。

## Retrieval 字段

核心字段：

```text
case_id
task_mode
query
query_style
difficulty
expected_title_groups
split
topic_signature
```

`expected_title_groups` 中每组至少命中一个文档才算该证据组命中。V7 使用 Top-5 并同时报告 Recall、nDCG 和 reciprocal rank。

## Agentic 字段

核心字段：

```text
case_id
task_mode
scenario_type
query
retrieval_context
expectations
rationale
source_basis
split
difficulty
```

`expectations` 包含：

```text
accepted_actions
required_tools
forbidden_tools
evidence_title_groups
minimum_citations
expect_replan
control_fixture       # 仅 controlled_recovery case
```

受控 fixture 属于评测层，不进入生产 Planner 上下文。它只对指定 Investigation 的第一次真实检索返回一次空结果，随后释放；重试仍必须命中真实语料。

## 封存规则

- 正式集只能在第一次运行前生成 Manifest。
- Manifest 固定 dataset、corpus、evaluation source、lockfile、embedding revision 和 Top-K。
- sealed run 必须使用空数据库。
- 正式报告不得被修复后的重复运行覆盖。
- 作者构造数据必须表述为 author-curated sealed holdout，不称为第三方盲测。

完整结果和限制见 [`docs/evaluation.md`](../../docs/evaluation.md)。
