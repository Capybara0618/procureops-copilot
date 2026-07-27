# 评测方法与证据

本项目把“检索质量”“Agent 行为契约”和“业务状态机回归”分开评测，避免把固定流程测试包装成模型准确率。所有可写入简历的数字都必须能定位到 `artifacts/evaluation` 下的原始 JSON。

## 1. 当前数据资产

| 资产 | 规模 | 划分 | 用途 |
|---|---:|---|---|
| 采购/法务制度语料 | 30 份（采购 16 / 法务 14） | 仓库内构造语料 | 入库、权限过滤、检索与引用 |
| `retrieval_benchmark_v5.jsonl` | 180（采购 90 / 法务 90） | dev 140 / frozen 40 | 1–3 级文档相关性、Recall/nDCG/MRR |
| `agentic_rag_benchmark_v4.jsonl` | 90（采购 45 / 法务 45） | dev 70 / frozen 20 | 动作、工具、证据、重规划、模型路径 |
| 业务状态机契约 | 100 | 固定回归 | 阶段、角色、动作和并发边界 |

所有评测数据均为项目作者基于仓库制度人工编写，不含真实企业数据。构建脚本校验数量、领域均衡、ID/问题唯一性、难度、划分和 `source_basis`；数据集限制见 `data/evaluation/README.md`。

## 2. 冻结协议

1. 只在 `dev` 上分析失败和修改系统；
2. 代码、模型与配置确定后才运行 `frozen_test`；
3. 看到冻结结果后不覆盖同版本成绩；
4. 如果冻结集暴露必须修复的问题，保留失败报告、升级数据版本，并换用新冻结题。

扩展语料后，v4 首轮冻结集暴露 AI、单一来源、续费和验收主题的路由缺口，原始报告保存在 `retrieval_benchmark_v4_frozen`。修复后使用全新 v5 冻结题验收；v4 题降为开发回归，不参与 v5 最终成绩。

## 3. 最终检索评测

运行环境：

- PostgreSQL 16 + pgvector；
- `BAAI/bge-small-zh-v1.5`，512 维；
- Top-3；
- BM25、全量 Hybrid RRF、Adaptive 三条相同输入链路；
- 40 条最终冻结题，采购/法务各 20；
- 2,000 次固定随机种子 bootstrap 95% CI。

| Pipeline | Recall@3 | nDCG@3 | MRR | 平均延迟 | P95 |
|---|---:|---:|---:|---:|---:|
| BM25 | 0.6042 | 0.7305 | 0.8542 | 21.21ms | 24.99ms |
| Hybrid RRF | **0.6333** | **0.7393** | 0.8500 | 136.70ms | 219.43ms |
| Adaptive | 0.6042 | 0.7305 | **0.8542** | 39.06ms | 49.59ms |

Adaptive 在该批低歧义题上 40/40 选择 BM25。相较全量 Hybrid，平均延迟降低 71.4%，nDCG 保留 98.8%、MRR 略升，但 Recall@3 下降 2.91 个百分点。因此结论是可解释的质量—延迟取舍，不是“Adaptive 全面优于 Hybrid”。

最终报告：

- `artifacts/evaluation/retrieval_benchmark_v5_frozen/retrieval_benchmark_v5.json`
- `artifacts/evaluation/retrieval_benchmark_v5_frozen/retrieval_benchmark_v5.md`

## 4. Agent 行为契约

每条 Agent Case 不提供固定工具序列，而是提供可机器检查的行为边界：

- `accepted_actions`：允许 `answer / clarify / refuse` 中的哪些动作；
- `required_tools` / `forbidden_tools`：必须使用和不得跨域调用的工具；
- `evidence_title_groups`：每组至少命中一份制度证据；
- `minimum_citations`：最低引用数；
- `expect_replan`：是否要求发生计划修订；
- `model_path`：真实模型模式下必须由模型生成调查计划，且至少一次工具选择来自模型。

确定性冻结回归为 18/20（Wilson 95% CI 0.6990–0.9721）；动作、必需工具、禁用工具和执行边界均为 20/20，两条失败均为新续费主题的证据标题覆盖不足。它用于验证无模型降级路径，不称为模型准确率。

真实 `gpt-4o-mini` 最终冻结结果：

| 指标 | 结果 |
|---|---:|
| 端到端契约 | 19/20（95%） |
| Wilson 95% CI | 76.39%–99.11% |
| 采购 / 法务 | 10/10 / 9/10 |
| 模型规划 + 模型工具决策路径 | 20/20 |
| 模型请求 / Token | 120 / 159,337 |
| 请求/例 / Token/例 | 6.00 / 7,966.85 |
| 延迟 P50 / P95 | 34.81s / 43.68s |
| 最终生成来源 | 5 model / 4 source-gap guardrail / 11 deterministic grounding fallback |

唯一失败 `agent-v4-016` 已找到跨境/子处理方主要证据并给出允许动作，但没有调用契约要求的 `compare_evidence`，同时漏引 DPA 基线，因此必需工具与证据组两项失败。报告逐例保存 Trace ID、规划/选择/生成来源、工具、引用、Token、请求数和延迟。

原始报告：

- `artifacts/evaluation/agentic_rag_benchmark_v4_frozen_real_model/agentic_rag_benchmark_v4.json`
- `artifacts/evaluation/agentic_rag_benchmark_v4_frozen_real_model/agentic_rag_benchmark_v4.md`

## 5. 历史失败驱动优化

早期同一 4 条真实模型子集从 2/4 提升到 4/4：

| 指标 | 修复前 | 修复后 | 变化 |
|---|---:|---:|---:|
| 模型请求/例 | 16.50 | 5.25 | -68.2% |
| Token/例 | 22,251.5 | 6,344.5 | -71.5% |
| 端到端延迟/例 | 59.46s | 21.31s | -64.2% |

修复包含证据账本去重、越界规划过滤、跨语言支持判断、无效重检索终止和引用切句，因此这是系统级前后对比，不是单变量算法消融。

## 6. 复现命令

```powershell
uv sync --extra ml --extra dev

$env:RAG_EVAL_DATABASE_URL = "postgresql+psycopg://.../procureops_rag_eval"
uv run python scripts/evaluate_rag.py `
  --suite retrieval --split frozen_test --top-k 3 `
  --embedding-backend sentence_transformer `
  --embedding-model BAAI/bge-small-zh-v1.5 `
  --embedding-dimensions 512 `
  --output-dir artifacts/evaluation/retrieval_benchmark_v5_frozen

uv run python scripts/evaluate_rag.py `
  --suite agentic --split frozen_test `
  --embedding-backend stable_hash `
  --output-dir artifacts/evaluation/agentic_rag_benchmark_v4_frozen_deterministic

$env:OPENAI_MODEL = "gpt-4o-mini"
uv run python scripts/evaluate_rag.py `
  --suite agentic --split frozen_test --real-model `
  --embedding-backend sentence_transformer `
  --embedding-model BAAI/bge-small-zh-v1.5 `
  --embedding-dimensions 512 `
  --output-dir artifacts/evaluation/agentic_rag_benchmark_v4_frozen_real_model
```

API Base/Key 只通过进程环境传入，报告和仓库均不保存凭据。

## 7. 结论边界

- 单人构造和标注，尚无双人一致性或真实业务分布；
- 30 份制度属于作品集规模，不代表企业知识库容量；
- 冻结集是开发流程 held-out，不是第三方盲测；
- bootstrap/Wilson 区间表达小样本不确定性，不能替代外部验证；
- Agent 契约通过率衡量动作、工具和证据约束，不等于业务审批准确率或零幻觉；
- 真实模型结果受模型随机性和中转网关影响；
- 当前仍缺大规模 OCR 噪声、恶意文档注入、长上下文和多人标注压力集。
