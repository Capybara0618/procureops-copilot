# 代码框架与字段边界

## 一条主线

```text
项目申请（5 个字段）
  → 确定性采购状态机
  → 采购/法务需要分析时调用 Agentic RAG
  → 人工审批
  → 签署归档
```

项目不再使用一个 DTO 同时服务所有场景。默认接口只返回概要；角色工作台和审计数据按需展开。

## 六阶段主流程

| 阶段 | 负责人 | 人负责什么 | Agent 负责什么 | 阶段输出 |
|---|---|---|---|---|
| 1. 业务申请 | 业务 | 确认需求、预算和数据范围并提交 | 只校验完整性，不编造业务事实 | 可审批的采购申请 |
| 2. 经理审批 | 经理 | 判断必要性和预算，决定通过/退回 | 只辅助归纳，不代替审批 | 寻源任务或退回意见 |
| 3. 采购寻源 | 采购 | 核验证据并人工选择供应商 | 抽取材料、检索制度、生成带引用风险结论 | 法务交接包 |
| 4. 法务审查 | 法务 | 对法律结论负责，决定通过/退回 | 对比合同、检索红线、给出引用 | 签署合同包或整改单 |
| 5. 签署归档 | 管理员 | 确认真实签署并完成归档 | 只辅助汇总，不执行签署 | 不可变归档快照 |
| 6. 已完成 | 系统/管理员 | 只读审计和复盘 | 只基于历史证据解释 | 可追溯项目档案 |

公开与运行时状态机统一为六阶段：业务申请、经理审批、采购寻源、法务审查、签署归档、完成。旧版 `final_approval` 数据由 Alembic 一次性归一化到签署阶段，运行时代码不再保留双状态机。

阶段规则只允许定义在 `app/services/project_stages.py`。前端阶段条、负责人、Agent/人工边界和权限动作全部通过该目录或其 API 派生，禁止再新增前端阶段常量。

## 用户只填写 5 个字段

| 字段 | 含义 |
|---|---|
| `title` | 项目名称 |
| `category` | 采购类别 |
| `budget_amount` | 预算金额 |
| `summary` | 要解决的问题和采购内容 |
| `data_scope` | 不涉及数据 / 内部数据 / 客户数据 / 敏感数据 |

以下字段由系统维护，不再要求用户输入：

- 发起人、部门：来自登录账号。
- 币种：当前统一为 CNY。
- 供应商：进入采购寻源阶段后录入。
- 当前阶段、负责人、风险等级、状态：由状态机计算。
- 任务、材料、决策、Trace：由流程和 Agent 运行生成。

## API 分层

| 接口 | 返回内容 | 使用场景 |
|---|---|---|
| `GET /projects` | 10 字段项目列表项 | 首页与项目选择器 |
| `POST /projects` | `ProjectOverviewRead` | 创建核心申请 |
| `GET /projects/stages` | 六阶段定义 | 产品说明与流程展示 |
| `GET /projects/{id}` | `ProjectOverviewRead` | 普通项目概要 |
| `GET /projects/{id}/workspace` | `ProjectWorkspaceRead` | 角色工作台 |
| `GET /projects/{id}/stage-context` | 当前阶段、门禁和允许动作 | 阶段工作台 |
| `GET /projects/{id}/timeline` | 时间线事件 | 审计与回放 |
| `/trace/*` | Agent 节点、工具与证据 | 管理员调试 |

`ProjectOverviewRead` 不包含任务、材料、供应商数组、风险数组和决策数组。只有明确进入工作台时才加载这些集合。

## 四层架构

项目按依赖方向划分为四层，层次从上到下单向依赖：

```text
Business Workflow
  ├─ 确定性项目状态机、角色权限、人工审批
  └─ 采购/法务 Review Service 调用 Agent，但 Command 不调用 Agent
            ↓
Agent Runtime
  ├─ Goal → Plan → Act → Observe → Re-plan
  ├─ 只读领域工具、Evidence Ledger、Citation Verifier
  └─ 不依赖项目命令、数据库写操作或评测代码
            ↓
Knowledge Runtime
  ├─ Ingestion：Parser / OCR / Chunk / Version Staging
  └─ Retrieval：BM25 / Vector / RRF / Reranker / RBAC Filter

Evaluation（旁路）
  └─ 只调用公开服务和运行时，不被生产 API、Agent 或 Retrieval 反向依赖
```

自动化边界测试位于 `tests/test_layer_boundaries.py`。新增模块如果打破上述方向，CI 必须直接失败。

## 三条可执行主路径

### 知识入库

```text
Upload API → IngestionService → Parser/OCR → Semantic Chunking
→ DocumentVersion staging → Embedding → PostgreSQL/pgvector
→ 成功后原子切换 active version
```

### Agentic RAG

```text
Chat / Procurement Review / Legal Review
→ ProcureOpsAgentService
→ 8-node LangGraph
→ Tool Registry
→ RetrievalService
→ Evidence Ledger
→ Grounded Answer + Citation Verification
```

### 业务决策

```text
Role API → ProjectService Facade → Command/Workflow
→ Transition Table + Stage Gate → Repository
```

Agent 的输出只能作为 Review Evidence 进入工作台，不能直接进入业务命令路径。

## 后端文件入口

```text
app/
├─ api/routes/projects.py          # HTTP：鉴权、参数、响应
├─ schemas/project_core.py         # 5 个输入字段 + 紧凑概要
├─ schemas/project_stage.py        # 阶段目录与当前门禁 DTO
├─ schemas/project.py              # Workspace/采购/法务高级 DTO
├─ services/project_application.py # 申请字段与完整性规则
├─ services/project_stages.py      # 唯一阶段目录、任务模板和角色动作
├─ services/project_transitions.py # 纯状态转移表：source/action/target/role
├─ services/project_workflow.py    # 阶段默认值、门禁、阻塞项与状态变更
├─ services/project_commands.py    # 创建、审批、退回、取消、签署
├─ services/project_query.py       # 概要、Workspace、阶段上下文与角色脱敏
├─ services/project_domain.py      # 采购/法务领域值对象
├─ services/project_procurement.py # 采购准入的纯分析策略
├─ services/project_procurement_service.py # 材料解析、采购 Agent 与选商编排
├─ services/project_legal.py       # 合同条款的纯分析策略
├─ services/project_legal_service.py # 合同材料、法务 Agent 与审查编排
├─ services/project_review_support.py # 风险、证据和工具轨迹共享适配
├─ services/project_workspace.py   # 任务、附件、合同预览、时间线
├─ services/project_service.py     # API 兼容 Facade 与组合根
└─ services/agent/
   ├─ service.py                   # Agent 用例入口、Trace 与 Checkpoint 装配
   ├─ workflow.py                  # 8 类节点的 Plan-Act-Observe 条件图
   ├─ types.py                     # AgentState 通道契约
   ├─ evidence.py                  # 证据台账和执行预算
   ├─ tools.py                     # 只读工具注册表
   ├─ providers.py                 # LLM Provider Protocol
   ├─ llm.py                       # 模型决策、Grounding 与确定性降级
   └─ checkpoints.py               # Memory/PostgreSQL Checkpointer

app/services/ingestion/
├─ connectors.py                  # Markdown/CSV/PDF/OCR/DOCX/Web 解析
├─ chunking.py                    # 标题保留语义切分
└─ service.py                     # 版本化索引与原子切换

app/services/retrieval/
├─ embeddings.py                  # BGE / 稳定哈希 Embedding
├─ rerankers.py                   # Heuristic / CrossEncoder
└─ service.py                     # RBAC 过滤、BM25/Vector/RRF/Adaptive

app/services/evaluation/
├─ statistics.py                  # Wilson/Bootstrap 等统计口径
└─ ...                            # 版本化数据集加载与指标计算
```

阅读顺序：

1. `project_core.py`：先看系统让用户输入什么。
2. `project_application.py`：再看提交需要满足什么。
3. `project_stages.py`：理解六阶段输入、边界和输出。
4. `project_transitions.py`：看哪些角色可以执行哪些跳转。
5. `project_commands.py`：看确定性流程怎样落库。
6. `project_workflow.py`：看任务、材料和门禁怎样阻止错误流转。
7. `project_query.py`：看 Workspace 和角色脱敏。
8. `project_procurement_service.py` / `project_legal_service.py`：看两个 Agent 如何接入业务。
9. `agent/workflow.py`：最后看 Agentic RAG 如何辅助分析。

不要从 `entities.py`、完整 Workspace DTO 或 `project_service.py` 开始阅读；它们是持久化、兼容入口和高级工作台模型，不代表业务主线。

`project_service.py` 已迁出确定性命令、查询脱敏、门禁、状态转移、工作区以及采购/法务 Agent 编排。新增业务规则不得再写入该文件；它只负责保持 API 兼容并装配各项能力。

详细依赖决策见 [ADR-0001：项目编排边界](adr/0001-project-orchestration-boundaries.md)、[ADR-0002：Agent 审查服务边界](adr/0002-agent-review-service-boundaries.md) 与 [ADR-0003：有界 Agentic RAG 运行时](adr/0003-bounded-agentic-rag-runtime.md)。

## 前端入口

```text
frontend/src/
├─ pages/             # 角色工作台与审计页
├─ components/        # 共享展示组件
├─ lib/               # API、鉴权与格式化
└─ main.tsx           # 应用入口
```

项目页面已经删除旧版重复工作台。核心表单只显示 5 个字段，供应商和合同分别只在采购、法务阶段出现。

这是一次明确的 V2 接口收敛：创建或更新项目时再传 `vendor_name`、`requester_name`、`department`、`currency`、`business_value` 或 `target_go_live_date` 会返回 422。调用方应只发送核心字段，供应商改由采购阶段接口维护。

## 字段增加规则

新增字段前必须判断它属于哪一层：

1. 用户必须做决策：可以进入 `ProjectCreate`。
2. 可由账号、规则或状态推导：放系统字段，不进入表单。
3. 只在某阶段使用：放对应采购/法务 DTO。
4. 只用于排障：只进入 Trace，不进入项目详情。
5. 只是原始模型输出：保存在审计记录，不直接扩张业务实体。
