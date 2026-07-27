# 评测方法与真实结果

本项目把三类问题分开评测：

1. 检索能否找到正确制度；
2. Agent 是否选择了正确动作、工具和证据；
3. 业务状态机与安全边界是否稳定。

因此不会用一个“准确率”混合检索、模型生成和确定性规则，也不会把合成契约集的 100% 描述成开放世界准确率。

## 版本化数据

| 数据集 | 数量 | 目的 | 主要字段 |
| --- | ---: | --- | --- |
| `data/evaluation/retrieval_benchmark_v2.jsonl` | 32 | 采购/法务双领域检索 | query style、1–3 级文档相关性、标注理由 |
| `data/evaluation/agentic_rag_benchmark_v1.jsonl` | 12 | 端到端 Agent 行为 | 业务事实、期望动作、必需/禁用工具、证据组 |
| `app/services/evaluation/procurement_review_cases.py` | 100 | 采购业务契约回归 | 风险标签、材料缺口、动作与关键点 |

前两个数据集由单人依据仓库内制度手工编写和标注，运行时记录数据 SHA-256 与知识文件 manifest。它们适合发现回归和支撑作品集论证，但规模、标注人数和分布都不足以代表真实企业流量。

## 检索评测

### 协议

- PostgreSQL/pgvector；
- `BAAI/bge-small-zh-v1.5`，512 维；
- 固定 Top-3；
- 同一次运行比较 `bm25_only`、`hybrid_rrf`、`adaptive`；
- 指标为 Recall@3、nDCG@3、MRR、平均/P50/P95 延迟；
- 先按角色和业务领域过滤，再进入排序，避免“先检索越权文档再丢弃”。

### 结果

| Pipeline | Recall@3 | nDCG@3 | MRR | 平均延迟 | P50 / P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 0.8333 | 0.8176 | 0.9062 | 16.09ms | 15.61 / 20.93ms |
| Hybrid RRF | 0.8021 | 0.7782 | 0.8854 | 44.14ms | 38.31 / 66.99ms |
| Adaptive | **0.8333** | **0.8239** | **0.9219** | **16.17ms** | 15.11 / 26.15ms |

Adaptive 在 32 条样本中选择 BM25 30 次、Hybrid 2 次。相较全量 Hybrid，平均延迟降低 63.4%，同时三项质量指标均未下降；相较 BM25，Recall 持平，nDCG 和 MRR 略升，平均延迟基本相同。

这个结果不说明“BM25 永远优于向量检索”。它说明当前小知识库中多数查询词面信号强，全量 Hybrid 是不必要的成本；仍需加入更多低词汇重叠、OCR 扰动和跨语言样本验证语义路由。

原始产物：

- `artifacts/evaluation/retrieval_benchmark_v2_pgvector_bge_top3/retrieval_benchmark_v2.json`
- `artifacts/evaluation/retrieval_benchmark_v2_pgvector_bge_top3/retrieval_benchmark_v2.md`

## Agentic RAG 评测

### 为什么不是普通 Workflow

每条用例检查的不只是最终文字，还包括：

- 当前输入是否生成了新的调查计划；
- 每轮是否由模型基于未解决调查项和已有观察选择下一工具；
- 是否只调用当前领域允许的只读工具；
- 检索证据、供应商事实和合同差异是否进入 Evidence Ledger；
- 证据缺失时是否澄清，证据充分时是否正常回答；
- 逐主张引用校验、预算和停止原因是否可从 Trace 反查。

结构化工具事实由确定性证据契约裁决，模型不能把缺失源材料“猜成已提供”，也不能推翻工具已经返回的类型化事实。模型负责调查规划、动态工具决策和有证据约束的生成；权限、工具白名单、预算、源事实缺口与最终人工审批由代码保证。

### 最终真实模型结果

运行配置：OpenAI-compatible `gpt-4o-mini`、PostgreSQL/pgvector、BGE 512 维、模型并发 1。

| 指标 | 结果 |
| --- | ---: |
| 端到端契约 | 12/12 |
| 动作 / 必需工具 / 禁用工具 / 证据组 | 均为 12/12 |
| 模型规划 + 模型工具决策路径 | 12/12 |
| 模型请求 | 65 |
| Tokens | 81,889 |
| 平均请求 / Tokens 每例 | 5.42 / 6,824.08 |
| 端到端平均 / P50 / P95 | 25.59s / 22.86s / 46.37s |

生成来源并未隐藏：

- 7 例由模型生成并通过逐主张引用校验；
- 4 例因供应商材料或合同原文缺失，走 `source_context_guardrail` 返回澄清；
- 1 例模型输出未通过严格 grounding gate，走有引用的 `deterministic_fallback`；
- 12 例的调查规划均为模型生成，且至少一次工具决策来自模型。

`12/12` 的准确含义是“当前 12 条手工编写契约全部满足动作、工具和证据要求”，不是模型在开放世界中的准确率。

原始产物：

- `artifacts/evaluation/agentic_rag_benchmark_v1_real_model_final/agentic_rag_benchmark_v1.json`
- `artifacts/evaluation/agentic_rag_benchmark_v1_real_model_final/agentic_rag_benchmark_v1.md`

### 失败驱动优化

首轮 4 条真实模型子集只有 2/4，通过逐例 Trace 发现：

- 证据账本把 blocked 调查同时计为 supported；
- 规划器生成了系统工具无法访问的外部判例任务；
- 英文调查问题与中文证据的词面支持计算失效；
- 模型反复把结构化工具结果降级为 missing，引发无效重检索；
- 缺少供应商/合同源材料时仍调用模型生成；
- Markdown 文件名中的 `.md` 被错误切成句号，导致引用与主张分离；
- 最终引用校验已经通过，但旧的 `refuse` 动作没有被覆盖。

修复后，在同一 4 条 case id 上：

| 指标 | 首轮 | 最终代码 | 变化 |
| --- | ---: | ---: | ---: |
| 契约通过 | 2/4 | 4/4 | +2 |
| 平均模型请求/例 | 16.50 | 5.25 | -68.2% |
| 平均 Tokens/例 | 22,251.5 | 6,344.5 | -71.5% |
| 平均端到端延迟 | 59.46s | 21.31s | -64.2% |

这是多个缺陷修复前后的系统对比，同时受模型和网关随机性影响，不是单变量算法消融。首轮原始产物保留在 `artifacts/evaluation/agentic_rag_benchmark_v1_real_model_4/`，最终四例来自全量最终报告中的相同 case id。

### 确定性契约回归

同一 12 条 Agent 数据集在无模型模式下为 12/12、0 次模型请求、平均 0.23s/例。它用于确保工具、动作、引用和安全边界在 CI 中可重复，不用于评价模型质量。

## 其他工程证据

- 100 例采购业务契约回归：用于业务规则防回归，不称为模型准确率；
- 本地 HTTP 基准：40 请求、并发 4、40/40 成功、10.47 RPS、P95 540.71ms；不包含外部模型调用，不称为生产 SLO；
- 每条 Agent 结果保存 `trace_id`，可继续追到计划、观察、工具、引用和节点耗时。

## 复现命令

```powershell
# 安装真实向量和测试依赖
uv sync --extra ml --extra dev

# 检索评测：必须使用 PostgreSQL/pgvector，runner 会拒绝在 SQLite 上
# 把 hybrid/adaptive 误标成真实语义检索。
$env:RAG_EVAL_DATABASE_URL = "postgresql+psycopg://.../procureops_rag_eval"
uv run python scripts/evaluate_rag.py `
  --suite retrieval --top-k 3 `
  --embedding-backend sentence_transformer `
  --embedding-model BAAI/bge-small-zh-v1.5 `
  --embedding-dimensions 512 `
  --output-dir artifacts/evaluation/retrieval_benchmark_v2_pgvector_bge_top3

# 确定性 Agent 契约回归
uv run python scripts/evaluate_rag.py `
  --suite agentic --embedding-backend stable_hash `
  --output-dir artifacts/evaluation/agentic_rag_benchmark_v1_deterministic

# 真实模型 Agent 评测：API Base/Key 只通过进程环境传入。
$env:OPENAI_MODEL = "gpt-4o-mini"
uv run python scripts/evaluate_rag.py `
  --suite agentic --real-model `
  --embedding-backend sentence_transformer `
  --embedding-model BAAI/bge-small-zh-v1.5 `
  --embedding-dimensions 512 `
  --output-dir artifacts/evaluation/agentic_rag_benchmark_v1_real_model_final
```

可用 `--domain procurement|legal`、`--max-cases N` 或 `--case-ids ...` 做失败样本复跑。报告不会保存 API Key 或数据库密码。

## 尚未解决的评测边界

- 数据集规模小、单人标注，缺少双人一致性和统计置信区间；
- 知识库为仓库内构造制度，不是脱敏真实企业语料；
- 真实模型结果会受到模型与中转网关随机性影响；
- 当前逐主张校验是 Token、数字和义务极性的可解释启发式，不等于完整 NLI；
- 尚缺 OCR 噪声、恶意文档 Prompt Injection、制度冲突、权限攻击和长上下文压力集；
- 12/12 应视为版本化契约通过率，不应写成“模型准确率 100%”或“零幻觉”。
