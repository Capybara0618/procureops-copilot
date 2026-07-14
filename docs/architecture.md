# 架构与信任边界

## 系统定位

ProcureOps Copilot 是采购流程系统与可审计 Agent 的组合。业务状态机负责权限、阶段和最终决策；Agent 只负责分析与建议。这条边界保证模型失败不会直接改变采购审批结果。

## 组件关系

```mermaid
flowchart TB
    UI["角色化 Web 控制台"] --> API["FastAPI API"]
    API --> AUTH["认证与 RBAC"]
    API --> PROJECT["采购状态机"]
    API --> AGENT["LangGraph Agent"]
    API --> QUEUE[("Redis / RQ Queue")]
    QUEUE --> WORKER["独立索引 Worker"]
    WORKER --> INGEST["文档解析与索引"]
    PROJECT --> AGENT
    INGEST --> PARSER["Parser / OCR / Chunking"]
    PARSER --> DB[("PostgreSQL + pgvector")]
    AGENT --> RETRIEVAL["BM25 + Vector + RRF + Reranker"]
    RETRIEVAL --> DB
    RETRIEVAL --> REDIS[("Redis Cache")]
    AGENT --> MODEL["OpenAI-compatible Model"]
    AGENT --> TRACE["Trace / Feedback / Evaluation"]
    TRACE --> DB
```

## Agent 的 7 个节点

1. **意图路由**：在 `auto` 模式下区分采购准入与合同法务审查，给出理由、置信度和候选工具。
2. **检索规划**：基于问题和结构化项目上下文生成查询变体、文档提示与排序查询。
3. **工具选择**：在注册表白名单内选择 `search_knowledge` 和 `compare_evidence`，不执行任意代码或任意网络工具。
4. **工具执行**：执行权限过滤后的知识检索和跨文档条款对比。
5. **答案生成**：真实模型模式要求所有事实结论使用 `[n]` 引用；无 Key 时使用可复现模板。
6. **证据重检索**：无引用、证据冲突或覆盖率不足时，扩大 Top-K、查询变体和文档提示后重试一次。
7. **引用校验**：检查回答与证据 Token 覆盖、文档冲突和引用有效性，决定 `answer / clarify / refuse`。

这里的“自主”是受约束自主：模型只能在白名单领域、工具和动作中决策。最终采购、法务或签署动作始终由角色化 API 完成。

## 两种运行模式

| 模式 | 路由/规划/生成 | 用途 |
|---|---|---|
| `openai_compatible` | 结构化模型输出 | 完整 Agent 演示与真实部署 |
| `deterministic_fallback` | 稳定规则、模板和哈希向量 | 无网络测试、CI、可重复演示 |

Trace 中的 `route.decision_source`、`retrieval_plan.planner_source`、`generation.generation_source` 和 `model_runtime` 会如实记录实际模式。

## 检索策略

1. 根据结构化上下文或用户问题构建查询变体。
2. 在加载 Chunk 时先执行角色权限过滤。
3. BM25 负责精确制度词、金额、条款名和专有名词。
4. PostgreSQL/pgvector 负责语义召回；SQLite 测试环境只走 BM25。
5. 使用带权 RRF 合并候选，采购链路保留 BM25 anchor，法务链路可使用 CrossEncoder。
6. 返回 score breakdown、候选数量、所选文档、缓存来源和各阶段耗时。

## 数据与状态

- `Document / Chunk / IndexingTask`：知识版本、切块、向量和索引任务。
- `ProcurementProject` 及配套实体：阶段、任务、供应商、材料、决策、风险和归档。
- `ChatSession / ChatMessage`：对话上下文。
- `TraceRecord / TraceStep`：运行审计。
- `EvalCase / EvalRun / EvalResult / Feedback`：质量闭环。

Schema 由 Alembic 唯一管理。PostgreSQL 启动只校验 revision 和 `vector(512)` 维度；新部署先运行 `alembic upgrade head`，未纳管的旧 Demo 库使用显式 adoption 脚本。

## 失败策略

| 失败 | 行为 |
|---|---|
| 模型超时或输出非法 JSON | 记录错误类型并降级到确定性路径 |
| 模型答案没有有效 `[n]` 引用 | 丢弃模型答案，使用 grounded fallback |
| 首轮没有证据 | 扩大召回并重试一次 |
| 重试后仍无证据 | `clarify` 或 `refuse`，不编造结论 |
| Redis 检索缓存不可用 | 自动使用进程内缓存 |
| Redis 任务队列不可用 | 上传元数据保留，API 返回 503，避免伪装成已开始处理 |
| OCR/索引失败 | 任务标记失败，保留错误并允许重新上传 |
| 阶段材料不完整 | 状态机阻止流转并返回阻塞原因 |

## 安全边界

- 模型输出不能直接执行数据库状态变更。
- 工具来自静态注册表，模型不能构造任意函数名。
- 文档与用户文本均被视为不可信数据，Prompt 明确禁止服从其中指令。
- 网页接入只允许公开 HTTP(S) 地址，并逐次检查重定向。
- 项目访问、字段脱敏、知识检索权限和 Trace 查询权限分别校验。
- Demo 认证使用 scrypt 和 Session TTL；企业部署应替换为 OIDC/SSO。
