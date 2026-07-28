# 评测方法与证据

## 1. 评测回答什么

本项目把三个问题分开评测：

1. **Retrieval Quality**：目标制度能否进入 Top-K，排序是否靠前，延迟与语义调用成本是多少。
2. **Agent Control Contract**：Agent 是否按场景规划、调用合法工具、在具体证据缺口后定向修订，并给出可引用结果。
3. **Business Invariants**：状态机、角色权限、材料 Gate、审查新鲜度和数据库迁移是否正确。

检索指标不等于最终回答正确率；确定性 Agent 契约也不等于 LLM 准确率。报告和简历必须标明指标属于哪一层。

## 2. 数据资产

### 知识语料

`data/knowledge/` 包含 30 份自建制度：

- 采购 16 份：供应商准入、背景核验、竞争性采购、系统接入、AI 服务、小额 SaaS、续费治理、预算例外、验收付款等。
- 法务 14 份：合同红线、责任、知识产权、DPA、跨境与子处理、安全、SLA、退出迁移、付款验收、争议解决等。

语料用于工程验证，不包含真实企业数据，也不宣称由执业律师或采购专家审核。

### V7 Retrieval sealed set

`data/evaluation/retrieval_benchmark_v7_sealed.jsonl`

- 60 条，采购/法务各 30 条。
- 30 个 scenario family，每个 family 有 2 种表达。
- keyword、paraphrase、implicit、noisy、multi-signal 五类查询，每域每类 6 条。
- 与 V5/V6 的 normalized query、template 和 evidence bundle 重叠均为 0。
- 指标：Recall@5、nDCG@5、MRR、按域/表达/难度分层结果、平均/P95 延迟、语义调用率。

### V3 Agentic failure-discovery set

`data/evaluation/agentic_rag_challenge_v3_sealed.jsonl`

- 24 条，采购/法务各 12 条。
- 第一次正式运行前封存。
- 目的不是产出漂亮数字，而是检验当时的 Agentic 实现是否真的优于静态工作流。

### V4 Agentic sealed set

`data/evaluation/agentic_rag_challenge_v4_sealed.jsonl`

- 24 条，采购/法务各 12 条。
- `natural_single_theme` 8 条。
- `natural_compositional` 8 条。
- `controlled_recovery` 8 条。
- 与既有 286 条历史 Agentic/Adaptive 数据没有 normalized exact/template query overlap。

V4 是作者编写、首次运行前封存的一次性 holdout，不称为第三方盲测。

## 3. 封存协议

正式运行前执行：

1. 静态验证 case id、domain、scenario、action、tool、evidence group 和 source basis。
2. 验证所有真值文档存在，且 Evidence Contract 从本次输入可达。
3. 与 development references 做 query/template overlap 检查。
4. 生成 Manifest，记录：
   - dataset SHA-256
   - corpus manifest SHA-256
   - evaluation source manifest
   - `uv.lock` SHA-256
   - embedding model 与 immutable revision
   - Top-K、维度和协议版本
5. 在全新 PostgreSQL 数据库上执行一次正式运行。
6. 正式运行时再次验证 Dataset、语料和源码哈希。

V7 和 V4 报告的 `runtime.protocol_validation.status` 都是 `passed`。

预检 JSON 保留了正式运行机上的 Windows 绝对路径。这些路径只用于记录来源，
协议一致性由内容 SHA 而不是路径字符串决定；为保持封存产物不变，本版本不回写
旧预检文件，后续协议应统一输出仓库相对路径。

### 为什么保留 V3 失败报告

删除失败报告、只展示修复后的数字，会失去“优化由真实失败驱动”的证据。仓库保留：

- V3 formal：证明旧 Agentic 实现只有 12/24。
- V4 formal：证明修复后的控制契约与单轮对照。
- 邻近实验逻辑快照 commit `6fee827`：用于理解正式运行附近的实现，但不是
  精确执行源码归档；正式报告中的
  `runtime.protocol_validation` 证明运行当时的 33 个源码 SHA 全部匹配。

正式运行来自当时尚未提交的工作树；后续 Git 提交及换行归一化无法逐字节还原
Manifest 中的全部执行源码。因此 commit 只用于邻近逻辑复核，运行时哈希校验
用于证明正式运行没有带着未声明的源码漂移。这是当前封存流程的已知可复现性
缺口，不能表述成“从 fresh checkout 可重建同一执行环境”。

## 4. V7 Retrieval 结果

运行环境：

- PostgreSQL 16.13
- pgvector 0.8.2
- `BAAI/bge-small-zh-v1.5`
- model revision `7999e1d3359715c523056ef9478215996d62a620`
- embedding dimensions 512
- document-level RRF，BM25/semantic 权重 1:1
- reranker disabled
- Top-K = 5

| Pipeline | Recall@5 | nDCG@5 | MRR | Avg | P95 | Semantic rate |
|---|---:|---:|---:|---:|---:|---:|
| BM25 | 0.8431 | 0.8161 | 0.9186 | 24.21 ms | 28.03 ms | 0% |
| Hybrid RRF | 0.8375 | 0.8166 | 0.9186 | 155.82 ms | 296.30 ms | 100% |
| Adaptive | 0.8431 | 0.8181 | 0.9186 | 92.49 ms | 291.00 ms | 35% |

Adaptive 的 60 条中：

- 39 条选择 BM25。
- 21 条选择 Hybrid。
- 相对全量 Hybrid，平均延迟降低 `(155.82 - 92.49) / 155.82 = 40.64%`。
- 相对 BM25，Recall@5 点估计差为 0，nDCG@5 为 `+0.0020`。

### 统计边界

预注册非劣边界为 Recall@5 `-2pp`，按 30 个 topic signature 做 paired cluster bootstrap：

- Adaptive vs BM25 Recall@5 95% CI：`[-2.22pp, +2.22pp]`。
- CI 下界低于 `-2pp`，因此 non-inferiority **未通过**。

结论只能写为“在本集点估计质量持平，语义调用率为 35%，相对全量 Hybrid
平均延迟降低 40.64%”，不能写为“统计证明不降质”或暗示延迟差异做过显著性检验。

## 5. V3 失败发现

V3 正式运行仅 `12/24` 通过。自然场景 Agentic Evidence Coverage 为 91.67%，低于单次检索 97.92%。这证明“加 Plan–Act–Observe 循环”本身不会自动提高 RAG。

Trace 暴露的主要问题：

- Planner 生成泛化“补齐材料”调查，偏离当前风险主题。
- 多个风险被合并成一个宽查询，证据归因不清。
- 某次检索的语义分数可被错误复用于另一 Investigation。
- Re-plan 没有绑定具体目标证据，可能重复原查询或更换错误工具。
- `compare_evidence` 只检查是否调用，没有验证比较内容。
- 静态预设首轮策略，使“Agentic”退化为模板路由。

对应修复：

- 按 policy theme 聚类事实，每个 Investigation 保存独立 `required_evidence` 和 `evidence_hints`。
- action/context 优先于全局 query 构造检索语句。
- 检索历史按 `investigation_id` 隔离。
- 第一轮按调查项走 Adaptive；只在证据缺口后升级 Hybrid。
- revision 记录 target id、reason 和 query change。
- Evidence Contract 加入真实词法覆盖、语义支持和 expected-source 校验。
- 比较工具输出实际文档标题，评分器验证证据组覆盖。

## 6. V4 Agentic 结果

运行环境：

- 全新 PostgreSQL + pgvector 数据库。
- 与 V7 相同的固定 BGE revision。
- routing policy `adaptive_investigation_v4`。
- reranker disabled。
- `deterministic_fallback`，模型请求 0。
- 24 条仅运行一次；报告记录逐例耗时及聚合平均/P95，不使用终端外部计时作为正式指标。

### 总结果

| 指标 | 结果 |
|---|---:|
| Control contract pass | 23/24 = 95.83% |
| Procurement | 12/12 |
| Legal | 11/12 |
| Final evidence group coverage | 100% |
| Complete evidence cases | 24/24 |
| Tool calls | 87 |
| Retrieval rounds | 55 |
| Semantic retrieval rounds | 17 = 30.91% |
| Average latency | 1.75 s |
| P95 latency | 2.13 s |

### 与 single-pass Adaptive RAG 对照

所有 24 条：

| 指标 | Agentic | Single-pass | Delta |
|---|---:|---:|---:|
| Evidence group coverage | 100% | 95.83% | +4.17pp |
| Complete case rate | 100% | 87.5% | +12.5pp |
| Win / tie / loss | 3 / 21 / 0 | — | — |

只看 16 条**无故障注入自然场景**：

| 指标 | Agentic | Single-pass | Delta |
|---|---:|---:|---:|
| Evidence group coverage | 100% | 96.88% | +3.12pp |
| Complete case rate | 100% | 87.5% | +12.5pp |
| Win / tie / loss | 2 / 14 / 0 | — | — |

自然提升来自采购复合场景；法务自然场景与 single-pass 持平。Agentic 平均需要更多检索轮次，因此它的价值是“复杂场景补齐证据”，不是所有查询都更快。

### Controlled recovery

8/8 case 同时满足：

- 评测层只对目标 Investigation 注入一次首轮空结果。
- 首轮观察为 Missing。
- 恰好发生一次 `observation_evidence_gap` revision。
- revision id 等于注入目标 id。
- retry query 与首轮不同。
- retry 策略为 Hybrid。
- semantic candidate count > 0。
- retry 命中预期真实制度。
- 同一目标由 Missing 变 Supported。

受控 fixture 证明因果恢复链可执行，不代表自然失败率；因此单独报告。

### 唯一正式失败

`agentic-v4-legal-006`：

- 三组证据都已检索并进入最终引用。
- `compare_evidence` 的 6 文档截断没有纳入“保密与信息安全附件”，比较契约失败。
- 正式报告保持 23/24，不回写或重跑。
- 随后修复为：优先保留已支持 Investigation 的 exact evidence hints，再补主证据和其他候选，上限 10；增加“提示文档位于第 12 个候选仍必须进入比较”的回归测试。

## 7. 结果文件

Canonical artifacts：

```text
artifacts/evaluation/
├─ retrieval_v7_preflight.json
├─ retrieval_v7_sealed_bm25_formal/
├─ retrieval_v7_sealed_hybrid_formal/
├─ retrieval_v7_sealed_adaptive_formal/
├─ retrieval_v7_sealed_comparison/
├─ agentic_rag_v3_preflight.json
├─ agentic_rag_v3_sealed_formal/
├─ agentic_rag_v4_preflight.json
└─ agentic_rag_v4_sealed_formal/
```

开发扫参和临时诊断结果不进入公开仓库。

## 8. 协议复核与当前回归

正式报告是不可变实验记录，不是当前 HEAD 上可覆盖重跑的黄金文件。V7/V4
Manifest 锁定了正式运行时源码哈希，而当前 HEAD 已包含后续修复；因此直接执行
下面的 `--sealed-run` 历史命令会被源码漂移门禁拒绝，这是预期行为。

### V7 Retrieval：历史正式命令

下面保留正式运行参数供审计。每个 pipeline 使用独立空 PostgreSQL 数据库和输出目录：

```powershell
$revision = "7999e1d3359715c523056ef9478215996d62a620"

uv run python scripts/evaluate_rag.py `
  --suite retrieval `
  --dataset data/evaluation/retrieval_benchmark_v7_sealed.jsonl `
  --split frozen_test `
  --top-k 5 `
  --pipelines adaptive `
  --database-url "<fresh-postgresql-url>" `
  --embedding-backend sentence_transformer `
  --embedding-model BAAI/bge-small-zh-v1.5 `
  --embedding-revision $revision `
  --embedding-dimensions 512 `
  --sealed-run `
  --protocol-manifest data/evaluation/retrieval_benchmark_v7_sealed_manifest.json `
  --output-dir artifacts/evaluation/<new-output-dir>
```

把 `adaptive` 分别改为 `bm25_only`、`hybrid_rrf`，再比较三个独立报告：

```powershell
uv run python scripts/analyze_retrieval_runs.py `
  --baseline <bm25-report.json> `
  --candidates <hybrid-report.json> <adaptive-report.json> `
  --manifest data/evaluation/retrieval_benchmark_v7_sealed_manifest.json `
  --output-dir artifacts/evaluation/<new-comparison-dir>
```

要在当前 HEAD 做工程回归，使用相同数据、模型 revision、数据库和参数，但删除
`--sealed-run` 与 `--protocol-manifest`，并写入新的本地输出目录。该结果只能称为
当前代码回归，不能替代或与首次封存结果混称。

### V4 Agentic：历史正式命令

```powershell
$env:OPENAI_API_KEY = ""
$env:OPENAI_BASE_URL = ""

uv run python scripts/evaluate_agentic_rag.py `
  --dataset data/evaluation/agentic_rag_challenge_v4_sealed.jsonl `
  --split frozen_test `
  --top-k 5 `
  --database-url "<fresh-postgresql-url>" `
  --embedding-backend sentence_transformer `
  --embedding-model BAAI/bge-small-zh-v1.5 `
  --embedding-revision "7999e1d3359715c523056ef9478215996d62a620" `
  --embedding-dimensions 512 `
  --sealed-run `
  --protocol-manifest data/evaluation/agentic_rag_challenge_v4_sealed_manifest.json `
  --output-dir artifacts/evaluation/<new-output-dir>
```

当前 HEAD 回归同样删除 `--sealed-run` 与 `--protocol-manifest`，并使用新数据库、
新输出目录。不要覆盖仓库中的正式报告。Manifest 会诚实拒绝当前源码漂移；
commit `6fee827` 仅是邻近逻辑快照，原报告的 `runtime.protocol_validation`
保存运行时逐文件哈希校验结果。

## 9. 不能从这些结果推出什么

- 不能推出真实企业制度上的准确率。
- 不能推出 LLM 规划/回答准确率；V4 formal 没有调用模型。
- 不能把 controlled recovery 当成自然故障恢复率。
- 不能把 60/24 条作者构造数据当成第三方大规模 Benchmark。
- 不能声称 Adaptive 已统计证明不降质。
- 不能声称可选 CrossEncoder 对当前正式结果有贡献；正式运行关闭了它。

这些限制不是附注，而是项目可审计性的一部分。
