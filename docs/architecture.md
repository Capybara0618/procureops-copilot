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
    INGEST --> PARSER["Parser / OCR / Chunking / Version Staging"]
    PARSER --> DB[("PostgreSQL + pgvector")]
    AGENT --> RETRIEVAL["BM25 + Vector + RRF + Reranker"]
    RETRIEVAL --> DB
    RETRIEVAL --> REDIS[("Redis Cache")]
    AGENT --> MODEL["OpenAI-compatible Model"]
    AGENT --> TRACE["Trace / Feedback / Evaluation"]
    TRACE --> DB
    AGENT --> CHECKPOINT[("LangGraph Checkpoints")]
    CHECKPOINT --> DB
```

## 项目状态机内部边界

```mermaid
flowchart LR
    ROUTE["FastAPI Routes"] --> FACADE["ProjectService Facade"]
    FACADE --> COMMAND["ProjectCommandService"]
    FACADE --> QUERY["ProjectQueryService"]
    FACADE --> WORKSPACE["ProjectWorkspaceService"]
    FACADE --> PROCUREMENT["ProcurementReviewService"]
    FACADE --> LEGAL["LegalReviewService"]
    COMMAND --> WORKFLOW["ProjectWorkflowService"]
    WORKFLOW --> TRANSITION["Pure Transition Table"]
    WORKFLOW --> STAGES["Stage Catalog"]
    COMMAND --> REPO["ProjectRepository"]
    QUERY --> REPO
    WORKSPACE --> REPO
    WORKFLOW --> REPO
    PROCUREMENT --> AGENT_PATH["Agent Runtime"]
    LEGAL --> AGENT_PATH
    AGENT_PATH --> EVIDENCE["Evidence, Risk, Recommendation"]
    EVIDENCE --> HUMAN["Human Decision"]
    HUMAN --> COMMAND
```

确定性命令、查询读模型、工作区、阶段门禁和合法跳转分别位于独立服务。采购与法务 Agent 编排也已从 Facade 迁入各自的审查服务。Command Service 不注册为 Agent 工具，模型证据只能返回给角色工作台，后续状态变更必须由人工操作对应 API。`ProjectService` 仅作为路由兼容入口和组合根。完整决策见 [ADR-0001](adr/0001-project-orchestration-boundaries.md) 与 [ADR-0002](adr/0002-agent-review-service-boundaries.md)。

## Agent 的 8 类节点与条件环

1. **目标识别**：在 `auto` 模式下区分采购准入与合同法务审查，并只暴露当前领域允许的工具。
2. **调查规划**：根据本次供应商画像、材料缺口、风险信号或合同差异，由模型生成最多 4 个初始调查项；最终引用校验可在总预算内追加一次定向补证，不加载固定问题清单。
3. **行动选择**：读取当前计划、最近观察和已召回文档，每轮只选择一个待调查项、一个白名单工具和一条查询。
4. **工具执行**：调用 `inspect_supplier_profile`、`inspect_contract_changes`、`search_knowledge` 或法务域的 `compare_evidence`；所有自动工具只读。
5. **观察评估**：把“调用成功”和“证据充分”分开，由类型化工具输出、引用集合和检索支持分执行确定性证据契约，结果为 `supported / missing / blocked`；模型不能把缺失源事实升级为已支持，也不能把已完成的结构化工具事实反复降级造成循环。
6. **计划修订**：只有观察出现证据缺口时才修改未解决调查项的查询或工具，不扩张相邻的通用问题；最终引用校验最多可追加一次定向补证，然后回到行动选择。
7. **结论生成**：基于累计证据台账生成回答；真实模型模式要求事实结论使用 `[n]` 引用，无 Key 时使用可复现模板。
8. **证据校验**：逐主张检查证据 Token、数字、义务正负极性和引用编号；最多追加一次最终补证调查，之后按预算停止。

每个节点完成后以 `trace_id` 作为 LangGraph `thread_id` 写入检查点。PostgreSQL 部署使用 `PostgresSaver`，支持跨进程持久化；测试环境的 `InMemorySaver` 只承诺进程内历史，Debug 不会把它冒充成 durable recovery。

这里的“自主”是受约束自主：模型能形成调查计划、逐轮选择只读工具并根据证据缺口修订计划；结构化观察由可重复的证据契约裁决，模型不能绕过预算或执行任意代码。最终采购、法务或签署动作始终由角色化 API 完成。

## Agentic RAG 与普通 Workflow 的边界

系统不把“用了 LangGraph”直接等同于 Agentic。它满足四个可观察条件：计划由当前输入生成而不是由接口传入；每轮下一动作依赖当前计划和已有观察；工具结果经过充分性判断；证据缺口会修改后续计划。确定性边界包括角色权限、领域工具白名单、最多 4 个初始调查项、总调查项预算 6、最多 10 次迭代、最多 5 轮检索、Top-K 上限、一次最终补证和人工审批。Trace 保存计划版本、观察、动作来源、工具输入输出与预算，因此能重放为什么继续、改计划或停止。

采购与法务共用同一 Agent Runtime，但调查空间不同：采购读取供应商画像、风险和材料缺口，再检索准入/安全/预算制度；法务读取合同差异，按实际条款风险检索红线，并在有至少两份文档时执行跨文档对比。两者不是两个固定问卷，也不是同一组静态工具顺序。设计依据见 [ADR-0003](adr/0003-bounded-agentic-rag-runtime.md)。

业务流程有六个公开阶段：业务申请、经理审批、采购寻源、法务审查、签署归档、已完成。每个阶段的负责人、输入、任务、材料、Agent 职责、人工决策、退出条件、输出和角色动作统一定义在 `project_stages.py`。业务状态机只消费这份目录，前端通过 `/projects/stages` 和 `/projects/{id}/stage-context` 展示同一份规则。

`final_approval` 是旧版本兼容节点，不属于公开主流程。新项目在法务批准后直接进入签署；旧项目仍可安全完成或退回，因此历史数据兼容与新流程语义被明确分开。

## 两种运行模式

| 模式 | 路由/规划/生成 | 用途 |
|---|---|---|
| `openai_compatible` | 模型规划/工具决策/生成 + 确定性证据契约 | 完整 Agent 演示与真实部署 |
| `deterministic_fallback` | 稳定规则、模板和哈希向量 | 无网络测试、CI、可重复演示 |

Trace 中的 `route.decision_source`、`retrieval_plan.planner_source`、`generation.generation_source` 和 `model_runtime` 会如实记录实际模式。

## 检索策略

1. 根据结构化上下文或用户问题构建查询变体。
2. 在加载 Chunk 时先执行角色权限过滤。
3. BM25 负责精确制度词、金额、条款名和专有名词。
4. 高置信词法命中走 BM25 轻量路径；歧义、法务或计划修订后的补证检索走 pgvector 语义召回。
5. Hybrid 使用带权 RRF 合并候选，采购链路保留 BM25 anchor，法务链路可使用 CrossEncoder。
6. 返回 score breakdown、候选数量、所选文档、缓存来源和各阶段耗时。

## 数据与状态

- `ProjectCreate / ProjectOverviewRead`：普通用户面对的最小模型，分别只有 5 个输入字段和紧凑概要。
- `ProjectWorkspaceRead`：角色工作台按需加载任务、材料、供应商、风险和决策，不作为默认项目响应。
- `Document / DocumentVersion / Chunk / IndexingTask`：当前知识指针、不可变版本元数据、版本化切块和索引任务。新版本成功后切换，失败时旧版本继续可检索。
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
| 引用数字或义务极性与证据不一致 | 创建一次最终补证调查，仍不满足则澄清/拒答 |
| 某次观察没有直接证据 | 标记为 `missing`，修订该调查的查询或工具 |
| 多次行动后仍无证据或预算耗尽 | 标记 `blocked` 并 `clarify/refuse`，不编造结论 |
| Redis 检索缓存不可用 | 自动使用进程内缓存 |
| Redis 任务队列不可用 | 上传元数据保留，API 返回 503，避免伪装成已开始处理 |
| OCR/索引失败 | 任务标记失败，保留错误并允许重新上传 |
| 新文档版本索引失败 | 失败版本留痕，继续服务上一已索引版本 |
| 并发请求同时修改项目 | SQLAlchemy 乐观锁检测旧 revision，API 返回 409 |
| 阶段材料不完整 | 状态机阻止流转并返回阻塞原因 |

## 安全边界

- 模型输出不能直接执行数据库状态变更。
- 工具来自静态注册表，模型不能构造任意函数名。
- 文档与用户文本均被视为不可信数据，Prompt 明确禁止服从其中指令。
- 网页接入默认关闭；启用时要求显式域名白名单，并检查公开地址、凭据、重定向、媒体类型与流式体积。
- PDF、DOCX 和解析文本分别设置页数、解压体积、文件条目和字符数上限。
- 所有 Agent 工具声明副作用、人工审批和幂等属性；当前自动工具均只读，未来写工具默认不能自动执行。
- 项目访问、字段脱敏、知识检索权限和 Trace 查询权限分别校验。
- Demo 认证使用 scrypt 和 Session TTL；企业部署应替换为 OIDC/SSO。
