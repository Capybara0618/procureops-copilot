# 架构与信任边界

## 1. 系统定位

ProcureOps Copilot 是“确定性业务编排 + 有界 Agentic RAG”的组合系统：

- 业务编排保证谁能在什么阶段执行什么动作。
- Agent 在当前业务上下文内规划只读调查、检索证据并解释风险。
- Evidence Contract 和 Citation Verifier 决定证据是否足以支撑回答。
- 人类保留审批、选商、法务结论、签署和归档权。

这四个职责不能互相替代。LLM 即使给出“建议通过”，也不能绕过状态机；工作流合法也不代表 Agent 的证据已经充分。

## 2. 四层代码边界

```mermaid
flowchart TB
    UI["React / TypeScript UI"] --> API["FastAPI Routes"]
    API --> APP["Application Services"]
    APP --> DOMAIN["Domain Policy + Transition Table"]
    APP --> AGENT["Agentic RAG Runtime"]
    APP --> REPO["Repositories"]
    AGENT --> RETRIEVAL["Retrieval + Evidence"]
    REPO --> PG["PostgreSQL / pgvector"]
    RETRIEVAL --> PG
    RETRIEVAL --> REDIS["Redis Cache"]
    APP --> RQ["Redis / RQ Worker"]
    AGENT --> CHECKPOINT["LangGraph PostgreSQL Checkpoint"]
```

### API 层

负责鉴权、请求/响应 Schema、HTTP 状态码和依赖注入，不保存业务规则。

### Application 层

编排一个用例所需的仓储、领域策略、Agent 和任务队列。Command 与 Query 分离：

- Command 可以修改项目状态。
- Query 只读取，不在“查询时顺便修数据”。

### Domain 层

保存纯业务规则：阶段定义、合法跳转、角色权限、Gate、风险分类和 Agent 领域主题。尽量使用无数据库依赖的纯函数。

### Infrastructure 层

负责 SQLAlchemy Repository、PostgreSQL/pgvector、Redis、RQ、模型网关、文档解析和外部连接器。

## 3. 项目模型与六阶段

用户创建项目只输入 5 个字段：

```text
title
category
budget_amount
summary
data_scope
```

发起人、部门、币种、状态、负责人、风险等级和版本由系统维护；供应商信息只在采购阶段进入。公开阶段只有：

```text
business_draft
manager_review
procurement_sourcing
legal_review
signing
completed
```

所有跳转都由 `project_transitions.py` 的四元组校验：

```text
source_stage + action + target_stage + actor_role
```

阶段 Gate 继续检查必备材料、任务和人工审查新鲜度。不存在通用的 `set_status()` 后门。

## 4. Agent 的 8 节点条件环

`app/services/agent/workflow.py` 定义 8 个 LangGraph 节点：

1. `goal_analyzer`：识别当前任务目标和输入是否足够。
2. `investigation_planner`：按实际风险主题生成有界调查项。
3. `action_selector`：从待办调查中选择一个下一动作。
4. `tool_executor`：执行白名单只读工具。
5. `observation_evaluator`：判断本次观察是否支持目标调查项。
6. `plan_reviser`：只对缺口调查项改写查询或调整工具。
7. `answer_composer`：根据 Evidence Ledger 生成回答。
8. `citation_verifier`：逐主张验证引用，必要时给一次最终修订机会。

图中没有固定的“先工具 A、再工具 B”边。每个节点根据状态返回条件路由；停止条件包括调查完成、需要澄清、策略阻断、预算耗尽和验证结束。

## 5. 采购与法务的不同 Agent

两者共享同一个运行时，但调查空间不同。

### 采购

输入主要来自供应商画像、风险信号、缺失材料和项目范围。可使用：

- `inspect_supplier_profile`
- `search_knowledge`

Agent 调查准入、背景核验、单一来源、价格与续费、系统接入、数据处理、AI 服务等主题。`missing_materials` 是事实缺口，知识文档不能把“缺材料”伪装成“已经满足”。

### 法务

输入主要来自条款差异、条款描述和合同片段。可使用：

- `inspect_contract_changes`
- `search_knowledge`
- `compare_evidence`

Agent 调查责任、知识产权、数据处理、跨境、安全、SLA、退出、付款验收等主题。复合问题会为不同政策主题建立独立调查项，并在证据完整后比较多份制度。

## 6. Evidence Contract

每个 Investigation 只保留必要字段：

```text
id
question
required_evidence
recommended_tool
query
policy_theme
evidence_hints
status
attempt_count
```

Evidence Ledger 不按“工具是否成功”判定，而是按调查项单独计算：

- 词法覆盖：`required_evidence` 与片段的有效词覆盖。
- 语义支持：真实向量候选达到支持阈值。
- 预期来源：命中文档提示，并且正文至少有两个真实词项重合。
- 直接观察：供应商事实或合同差异已由检查工具读取。

结果只有 `supported / missing / blocked`。检索历史按 `investigation_id` 隔离，不能把另一个主题的高语义分数借给当前主题。

## 7. 定向 Re-plan

当某个调查项为 `missing`：

1. revision 必须绑定原 `investigation_id`。
2. 原动作若为检索，不允许无理由改成别的检查工具。
3. 查询必须变化；模型没有有效改写时使用确定性追加式改写。
4. 首轮通常由 Adaptive Router 决定 BM25 或 Hybrid。
5. 缺口重试强制升级 Hybrid RRF，并要求真实 semantic candidates。
6. 仅在同一目标证据由 Missing 变 Supported 时，才记为恢复成功。

这样可以区分“真正因观察而修订”与“为了显得像 Agent 而多跑一轮”。

## 8. 检索架构

```mermaid
flowchart LR
    Q["Investigation Query"] --> RW["Query Rewriter"]
    RW --> ROUTER{"Adaptive Router"}
    ROUTER -->|明确锚点 / 高词法置信度| BM25["BM25"]
    ROUTER -->|复杂范围 / 缺口重试| HYBRID["BM25 + BGE/pgvector"]
    HYBRID --> RRF["Document-level RRF"]
    BM25 --> CANDIDATES["Candidate Documents"]
    RRF --> CANDIDATES
    CANDIDATES --> RERANK["Optional CrossEncoder"]
    RERANK --> EVIDENCE["Evidence Contract"]
```

关键实现边界：

- RBAC 和知识域过滤在候选加载前执行，不依赖生成后删除。
- BM25 与向量检索在文档层融合，避免同一文档多个 Chunk 挤占 Top-K。
- Embedding 使用 query/passage 两种编码契约；正式实验固定模型 revision。
- Reranker 是可选能力，默认关闭；系统不会在未启用时宣称使用了它。
- 内存 + Redis 两级查询缓存的 Key 包含知识指纹，文档版本变化后不会复用旧结果。

## 9. 状态、审计与新鲜度

### 数据库状态

PostgreSQL 保存项目、供应商、材料、文档版本、Chunk、会话、Trace、不可变 AgentReview 和评测结果。pgvector 列固定为 `vector(512)`，并建立 HNSW 索引。

### Agent 状态

PostgreSQL 环境使用 LangGraph 持久化 Checkpointer；SQLite 只提供进程内历史，运行时会明确报告能力差异。

### 审查新鲜度

AgentReview 保存输入 fingerprint、知识 fingerprint、Trace 和结论。供应商材料、合同或知识版本变化后，旧 Review 不再满足阶段 Gate，必须重新审查。

### Trace

Trace 记录节点、条件边、模型/规则来源、工具参数、检索批次、路由原因、得分拆解、证据账本、修订原因、引用和耗时。Trace 搜索仅管理员可用。

## 10. 两种运行模式

### OpenAI-compatible 模型

模型可以参与目标分析、调查规划、行动选择、计划修订和回答生成。所有结构化结果仍要经过 Schema、白名单、预算和证据校验。

### Deterministic fallback

没有 Key 或主动禁用模型时，领域策略从输入事实生成调查计划。它仍会运行完整的 Plan–Act–Observe–Re-plan 状态机，但报告必须标记 `deterministic_fallback`，不能解释为模型准确率。

Embedding backend 与 Agent 模式相互独立：确定性 Agent 可以使用真实 BGE/pgvector；真实模型 Agent 也可以在开发环境使用 stable-hash embedding。

## 11. 安全与失败策略

- 鉴权：scrypt 加盐密码、Session 过期、失败速率限制。
- 授权：项目 RBAC、字段脱敏、检索前知识域过滤。
- 工具：Agent 只调用注册的只读工具。
- 上传：文件类型、大小、PDF 页数、DOCX 解压体积和解析字符数上限。
- 网页：默认关闭远程抓取；启用后必须配置主机白名单。
- 模型：超时、重试、并发限制、熔断和用量统计。
- 引用：无效编号、证据不足或冲突时降级为澄清/拒答。
- 队列：索引失败不会原子切换文档版本；旧版本继续可用。
- 最终决策：所有采购与法务推进动作都由确定性状态机和人类角色执行。

仍未实现的生产能力包括 OIDC、组织级多租户、对象存储与恶意文件扫描、Transactional Outbox、全链路 OpenTelemetry 和正式 SLO。
