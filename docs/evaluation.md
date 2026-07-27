# 评测方法

## 为什么不只看“回答像不像”

采购和法务问答至少包含四个独立问题：有没有召回正确制度、有没有提供证据、关键结论是否出现、系统动作是否正确。因此项目不使用一个模糊总分代替所有质量维度。

## 在线可运行指标

| 指标 | 分母与含义 |
|---|---|
| `recall_at_k` | 评测样本中，期望文档出现在 Top-K 引用里的比例 |
| `citation_coverage` | 至少返回一条引用的样本比例 |
| `answer_action_accuracy` | `answer / clarify / refuse` 与样本期望动作完全一致的比例 |
| `answer_keypoint_coverage` | 每个样本要求出现的关键答案点覆盖率，再对样本求平均 |
| `grounded_token_coverage` | 回答 Token 在引用证据中的覆盖比例，是可解释代理指标，不冒充人工事实一致性 |
| `pass_rate` | 同时满足文档召回、引用、动作和关键点阈值的样本比例 |

Agentic RAG 还单独观察以下过程指标，避免只凭最终答案宣称“会自主规划”：

| 指标 | 含义 |
|---|---|
| `average_investigation_count` | 每次运行根据实际输入生成的调查项数量 |
| `evidence_ledger_coverage` | 有证据支持的调查项占全部调查项的比例 |
| `replan_trigger_accuracy` | 有真实证据缺口时触发重规划、证据充分时不误触发的比例 |
| `recovery_rate` | 首轮证据不足的样本中，重规划后达到回答门槛的比例 |
| `budget_compliance` | 检索轮次、工具调用数和 Top-K 没有越过运行预算的比例 |

这些过程字段保存在 Trace 的 `investigation_plan`、`observations`、`plan_revision`、`evidence_ledger`、`execution_budget` 与 `budget_usage` 中。当前自动化测试覆盖输入驱动规划、逐步动作切换、观察充分性、缺口重规划、领域工具隔离和预算停止；对外发布新的百分比前仍需运行并固化独立 Agentic 留出集，不能从单元测试数量推导模型泛化能力。

默认启动会幂等写入 10 个 Smoke Case，其中至少 5 个是越权、无证据或 Prompt Injection 等负向样本。`app/services/evaluation/procurement_review_cases.py` 另有 100 个结构化采购审查样本，并通过与线上相同的采购审查入口执行，用于更细的业务消融。

## 2026-07-14 可复现结果

### 100 例业务契约回归

固定 100 个结构化采购 Case、12 份采购制度、PostgreSQL/pgvector、`BAAI/bge-small-zh-v1.5` 512 维 Embedding，结果如下：

| Pipeline | Pass Rate | 必需标签 Recall | 必缺材料 Recall | 引用匹配率 | 平均延迟 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 + 确定性分析 | 100% | 100% | 100% | 100% | 64 ms |
| Hybrid RRF + 确定性分析 | 100% | 100% | 100% | 100% | 286 ms |

2026-07-13 的最初确定性版本在同一 100-case 资产上只有 51% Pass Rate、73.67% 标签 Recall、75% 缺失材料 Recall，并存在 4% 禁用标签违规。失败驱动修复了材料分类过宽、公开标签契约不一致、失败结论缺少制度证据、供应商名称误杀和通用能力词误匹配等问题。由于旧运行使用稳定哈希 Embedding、新运行使用 BGE + PostgreSQL，两者是工程演进证据，不把差值包装成单变量模型提升。

100% 的含义仅是“当前固定业务契约全部满足”，不是开放世界模型准确率。Case 由项目规则体系构造，适合防回归，但对真实供应商材料、OCR 噪声、制度冲突和分布外表达的覆盖仍有限。

### 20 例历史真实模型验证（运行时升级前）

在同一套分层抽样（五种场景各 4 例）上，使用 OpenAI-compatible 网关和 `gpt-4o-mini`：

| Case | Pass Rate | 模型覆盖 | 请求成功率 | LLM 请求 | 失败 | Tokens | 平均每例延迟 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | 100% | 100% | 100% | 32 | 0 | 51,778 | 17.63 s |

每例保存调用前后的 request/success/failure、prompt/completion token、耗时和 `trace_id`。这个小样本早于 2026-07-27 的 Plan-Act-Observe 运行时升级，作用是证明当时的真实模型路径、结构化输出和观测链路可运行；不能作为新版多轮规划质量证据，也不用于声称模型具有 100% 泛化准确率。

### 新版 Agentic RAG 真实模型冒烟（2026-07-27）

使用 OpenAI-compatible 网关与 `gpt-4o-mini`，在全新 SQLite 数据库中写入最小采购/法务知识库并执行两个端到端场景。两例都由模型生成输入驱动的调查计划、逐轮选择工具、评估检索观察并生成结论；供应商画像和合同差异等源事实检查使用确定性 guardrail，避免模型把“读取成功”误判为“证据充分”。

| 场景 | 结果 | 实际工具 | 模型路径 |
| --- | --- | --- | --- |
| 采购数据接入风险 | `clarify`，`unsupported_claim` | `search_knowledge`、`inspect_supplier_profile` | model planning / action / observation / generation |
| 法务责任上限红线 | `answer`，`verified` | `search_knowledge`、`compare_evidence`、`inspect_contract_changes` | model planning / action / observation / generation |

本次共 32 次模型请求，32 次成功、0 失败、0 重试，合计 38,516 tokens；模型调用 p50 3.46s、p95 6.49s，完整双场景耗时 126.74s。采购场景没有为了“通过”而隐藏缺口，最终校验发现主张支持不足后返回澄清。该结果证明真实模型控制环路可运行，不是准确率评测；样本规模仅 2，且中转网关延迟较高。

脱敏原始报告：`artifacts/evaluation/agentic_runtime_smoke_2026-07-27.json`。

### 独立留出检索评测（2026-07-15）

为了减少同源生成造成的数据泄漏，新增 `data/evaluation/retrieval_heldout_v1.jsonl`：30 条人工编写并单独版本化的关键词、口语改写、噪声和多风险 Query，每条独立标注可接受制度文档。它不从 100-case 生成器派生，答案生成不参与计分。二项指标使用 Wilson 95% CI，MRR 使用固定随机种子的 Bootstrap 95% CI。

| Pipeline | Hit@1 | Hit@5（95% CI） | MRR（95% CI） | p50 / p95 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 80% | 100%（88.65%–100%） | 0.8944（0.8111–0.9667） | 26.20 / 34.13 ms |
| Hybrid RRF | 80% | 100%（88.65%–100%） | 0.8944（0.8111–0.9667） | 92.88 / 124.88 ms |
| Adaptive | 80% | 100%（88.65%–100%） | 0.8944（0.8111–0.9667） | 38.50 / 65.11 ms |

在这组小知识库留出集上，Hybrid 没有带来可观测质量收益，平均延迟却从 27.83ms 增至 95.17ms。Adaptive 全部选择了高置信 BM25，保持同等指标且平均 41.78ms，比全量 Hybrid 低约 56.1%。这说明当前路由在该分布上有效，也说明仍需加入更难的低词汇重叠样本，不能据此声称语义召回没有价值。开发机延迟会受运行时负载影响，因此公开比较以同一次产物为准。

### HTTP 并发基准（2026-07-15）

本地 PostgreSQL/Redis、稳定哈希 Embedding、无外部模型调用，使用 `scripts/benchmark_api_load.py` 对 `/chat/query` 发起 40 请求、并发 4：40/40 成功，10.47 RPS，p50 359.87ms、p95 540.71ms、p99 554.20ms。该结果是开发机基准，不是生产 SLO，也不代表外部模型路径延迟。

完整逐例结果：

- `artifacts/evaluation/business_regression_100_2026-07-14/`
- `artifacts/evaluation/final_2026-07-14/`
- `artifacts/evaluation/retrieval_hard_2026-07-14/`
- `artifacts/evaluation/retrieval_heldout_v1/`
- `artifacts/benchmarks/load_test_40x4.json`

## 复现命令

```powershell
$env:PORTFOLIO_EVAL_DATABASE_URL = "postgresql+psycopg://.../procureops_portfolio_eval"

# 100 例确定性业务回归，不需要模型 Key。
uv run python scripts/evaluate_portfolio.py `
  --pipelines bm25_only hybrid_rrf --max-cases 100 `
  --output-dir artifacts/evaluation/business_regression_100

# 独立检索消融，不调用 LLM。
uv run python scripts/evaluate_retrieval_hard.py `
  --database-url $env:PORTFOLIO_EVAL_DATABASE_URL `
  --dataset data/evaluation/retrieval_heldout_v1.jsonl `
  --output-dir artifacts/evaluation/retrieval_heldout_v1

# 启动本地 API 后运行有界并发基准；Token/密码只放环境变量。
uv run python scripts/benchmark_api_load.py `
  --base-url http://127.0.0.1:8000 --requests 40 --concurrency 4 `
  --output artifacts/benchmarks/load_test_40x4.json

# 真实模型运行：先在进程环境配置 API Base、Key 与 OPENAI_MODEL，再显式授权。
uv run python scripts/evaluate_portfolio.py `
  --allow-real-model --max-cases 20 `
  --output-dir artifacts/evaluation/real_model

# 新版 Plan-Act-Observe 双场景冒烟；报告不保存凭据。
$env:OPENAI_MODEL = "gpt-4o-mini"
uv run python scripts/smoke_agentic_runtime.py `
  --case both `
  --output artifacts/evaluation/agentic_runtime_smoke_2026-07-27.json
```

`full_agent` 没有 `--allow-real-model`、API Base 或 Key 时会拒绝启动，避免误消费配额或把 fallback 结果当成真实模型结果。不要把 Key 写入脚本、命令历史或仓库文件。

## 失败归因

- `retrieval_miss`
- `citation_gap`
- `action_mismatch`
- `answer_mismatch`
- `conflict_unhandled`
- `permission_filtered`
- `parse_or_chunk_issue`
- `rerank_error`

每条 EvalResult 保存对应 `trace_id`，因此可以从总体指标追到失败样本，再追到检索候选、工具调用和节点耗时。

## 面试中应该诚实说明

`grounded_token_coverage` 和当前逐主张启发式验证仍不等于完整自然语言蕴含。100 例是合成业务契约集，30 条留出 Query 为单人标注，20 例真实模型集规模也较小。生产版本还应增加脱敏真实材料、双人标注、校准后 LLM-as-judge、恶意文档 Prompt Injection、权限越权、OCR 扰动和制度冲突样本。
