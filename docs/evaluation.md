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

### 20 例真实模型验证

在同一套分层抽样（五种场景各 4 例）上，使用 OpenAI-compatible 网关和 `gpt-4o-mini`：

| Case | Pass Rate | 模型覆盖 | 请求成功率 | LLM 请求 | 失败 | Tokens | 平均每例延迟 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 | 100% | 100% | 100% | 32 | 0 | 51,778 | 17.63 s |

每例保存调用前后的 request/success/failure、prompt/completion token、耗时和 `trace_id`。这个小样本的作用是证明真实模型路径、结构化输出和观测链路可运行，不用于声称模型具有 100% 泛化准确率。

### 难检索消融

为了避免业务回归集的结构化输入掩盖检索差异，另固定 20 条关键词、口语改写、噪声和多风险信号 Query，并在运行前为每种场景声明两份主依据文档。生成答案不参与计分。

| Pipeline | Hit@1 | Hit@5 | MRR | 平均检索延迟 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 50% | 95% | 0.6667 | 16.27 ms |
| Hybrid RRF | 50% | 100% | 0.6833 | 148.91 ms |

Hybrid 修复了 BM25 在一个 multi-signal Case 的 Top-5 漏召回，并小幅提高 MRR，但平均延迟增加约 9 倍。当前小知识库中 BM25 已经很强，因此合理策略是保留轻量路径，并为口语化、复杂或高价值请求启用语义召回，而不是声称 Hybrid 在所有维度都更优。

完整逐例结果：

- `artifacts/evaluation/business_regression_100_2026-07-14/`
- `artifacts/evaluation/final_2026-07-14/`
- `artifacts/evaluation/retrieval_hard_2026-07-14/`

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
  --output-dir artifacts/evaluation/retrieval_hard

# 真实模型运行：先在进程环境配置 API Base、Key 与 OPENAI_MODEL，再显式授权。
uv run python scripts/evaluate_portfolio.py `
  --allow-real-model --max-cases 20 `
  --output-dir artifacts/evaluation/real_model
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

`grounded_token_coverage` 是低成本、确定性的代理指标，不等于自然语言推理层面的事实一致性。当前 100 例是合成业务契约集，20 例真实模型集规模也较小。生产版本还应增加脱敏真实材料、双人标注、LLM-as-judge（带校准和抽检）、Prompt Injection 集、权限越权集、OCR 扰动和制度冲突样本。
