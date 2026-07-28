# 代码框架与字段边界

## 1. 一条主线

```text
业务申请
→ 经理审批
→ 采购准入与比选
→ 法务合同审查
→ 签署
→ 归档
```

项目代码只围绕这条主线展开。Agent、RAG、知识入库、Trace 和评测都是为某个阶段提供证据能力，不再各自形成一套重复业务模型。

## 2. 五个创建字段

`ProjectCreate` 只接收：

```text
title
category
budget_amount
summary
data_scope
```

系统字段不由用户填写：

- `requester_id`、部门：来自登录身份。
- `currency`：系统默认。
- `stage`、`status`、负责人：由状态机维护。
- 风险、建议、审查结果：来自业务规则、AgentReview 与人工决策。
- 供应商：在 `procurement_sourcing` 阶段单独创建。

字段增加原则：只有在用户必须主动提供、且无法从身份、流程或已有对象推导时，才进入创建表单。

## 3. 六阶段唯一来源

`app/services/project_stages.py` 是公开阶段定义的唯一来源：

| 阶段 | 负责人 | 主要输入 | 输出 |
|---|---|---|---|
| `business_draft` | business | 5 个项目字段 | 可提交申请 |
| `manager_review` | manager | 审批意见 | 通过或退回 |
| `procurement_sourcing` | procurement | 供应商、材料、报价 | 准入审查与选商 |
| `legal_review` | legal | 模板、Redline、条款差异 | 法务审查记录 |
| `signing` | procurement | 已签合同、归档摘要 | 签署确认 |
| `completed` | system | 不再新增业务输入 | 只读归档 |

`app/services/project_transitions.py` 保存合法跳转；`project_workflow.py` 计算 Gate；任何 API 都不能绕过它们直接写状态。

## 4. 后端目录

```text
app/
├─ api/
│  ├─ dependencies.py          # 身份、角色和容器依赖
│  └─ routes/
│     ├─ auth.py               # 登录/登出
│     ├─ chat.py               # Agentic RAG 查询
│     ├─ knowledge.py          # 文档接入、版本、索引任务
│     ├─ projects.py           # 项目 Command / Query API
│     ├─ trace.py              # 管理员 Trace 查询
│     └─ evaluation.py         # 评测结果 API
├─ core/
│  ├─ config.py                # Pydantic Settings
│  ├─ container.py             # 依赖容器
│  ├─ factory.py               # 服务装配
│  └─ security.py              # 密码和 Token
├─ models/entities.py          # SQLAlchemy 持久化实体
├─ schemas/                    # HTTP 与内部结构化 Schema
├─ repositories/               # 数据访问
├─ services/
│  ├─ agent/                   # 8 节点 Agent Runtime
│  ├─ retrieval/               # BM25 / pgvector / RRF / Router
│  ├─ ingestion/               # 解析、切分、版本索引
│  ├─ evaluation/              # RAG 与 Agent 契约
│  ├─ project_commands.py      # 写用例
│  ├─ project_query.py         # 只读查询
│  ├─ project_stages.py        # 阶段定义
│  ├─ project_transitions.py   # 纯跳转表
│  ├─ project_workflow.py      # Gate
│  └─ review_fingerprints.py   # 审查新鲜度
└─ workers/indexing.py         # 独立 RQ 索引 Worker
```

## 5. Agent 目录

```text
app/services/agent/
├─ service.py              # 一次运行的入口、Trace/Checkpoint 生命周期
├─ workflow.py             # 8 节点 LangGraph 与条件路由
├─ llm.py                  # 模型/规则 Planner、Selector、Reviser、Composer
├─ model_gateway.py        # 超时、重试、熔断、指标
├─ domain_policy.py        # 采购/法务主题与 fallback 调查计划
├─ tools.py                # 白名单只读工具
├─ evidence.py             # Investigation → Evidence Ledger
├─ observation_policy.py   # supported/missing/blocked
├─ citation_verifier.py    # 逐主张引用验证
├─ checkpoints.py          # PostgreSQL / 内存 Checkpointer
├─ providers.py            # Protocol 接口
└─ types.py                # AgentState 与结构化类型
```

一条 Agent 调用链：

```text
POST /chat/query
→ AgentService.run()
→ AgentWorkflow
→ Planner / Selector
→ AgentToolRegistry
→ RetrievalService 或领域检查工具
→ Evidence Ledger
→ Answer + Citation Verification
→ ChatRun / Trace / Checkpoint
```

## 6. 检索目录

```text
app/services/retrieval/
├─ service.py          # 候选加载、BM25、向量、RRF、rerank、cache
├─ query_rewriter.py   # investigation-first 查询与变体
├─ routing.py          # Adaptive 策略
├─ domain_policy.py    # 采购/法务提示与词法规则
├─ embeddings.py       # stable-hash / SentenceTransformer
├─ rerankers.py        # passthrough / CrossEncoder
└─ types.py            # 检索请求和路由结构
```

一条检索调用链：

```text
Investigation query
→ QueryRewriter
→ RBAC / domain-scoped chunk load
→ Adaptive Router
→ BM25 或 BM25 + pgvector
→ document-level RRF
→ optional CrossEncoder
→ Top-K chunks + score breakdown + latency
```

## 7. 知识入库

```text
POST /knowledge/upload
→ IngestionService 创建 uploaded 版本
→ Redis/RQ enqueue
→ app.workers.indexing.run_indexing_job
→ 解析 / OCR / 标题切分 / overlap / SHA-256
→ Embedding
→ Chunk + vector 写入
→ 原子切换 active version
```

索引失败时不会切换 active version；上一版本继续服务。上传、索引和切换状态均可查询。

## 8. 项目业务服务

`app/services/project_*` 按职责拆分：

- `project_commands.py`：创建、提交、转移、取消等写操作。
- `project_query.py`：项目摘要、列表和只读投影。
- `project_workspace.py`：当前阶段的任务、材料、供应商、风险和决策视图。
- `project_procurement_service.py`：供应商材料、准入审查和选商。
- `project_legal_service.py`：合同材料、AgentReview 和法务动作。
- `project_review_support.py`：生成审查输入、保存不可变 Review。
- `project_service.py`：兼容 Facade，不承载新的领域规则。

Repository 只处理持久化；业务判定不能下沉到 Repository。

## 9. 前端入口

```text
frontend/
├─ src/bootstrap.ts              # Vite/TypeScript 入口
├─ js/
│  ├─ app.js                     # 路由与页面装配
│  ├─ api.js                     # 通用 API 客户端
│  ├─ project-api.js             # 项目 API
│  ├─ pages-overview-knowledge.js
│  ├─ pages-projects.js
│  ├─ pages-audit.js
│  ├─ project-review-card.js
│  ├─ project-ui.js
│  ├─ components.js
│  └─ config.js
├─ index.html
├─ styles.css
├─ vite.config.ts
└─ package.json
```

Vite 输出 `/app/` 静态资源，FastAPI 负责托管 `frontend/dist`。源码页面仍在 `frontend/js`，`bootstrap.ts` 将其纳入 TypeScript/Vite 构建；文档不虚构不存在的 `src/pages` 或 `src/components`。

## 10. 数据库迁移

```text
20260713_0001  initial schema
20260727_0002  document version + optimistic concurrency
20260728_0003  immutable AgentReview + freshness fingerprints
20260728_0004  remove legacy workflow/artifact names
20260728_0005  remove dead project columns
```

模型变更必须有 Alembic migration；`init_db.py` 只做新环境初始化与后端能力校验，不替代迁移历史。

## 11. 测试作为边界护栏

- `test_project_architecture.py`：Command/Query/Workflow 边界。
- `test_project_transitions.py`：合法跳转与角色矩阵。
- `test_review_trace_invariant.py`：Review、Trace、fingerprint 不变量。
- `test_agent_workflow.py`：条件路由、预算和定向修订。
- `test_agent_tools.py`：工具白名单和证据比较。
- `test_agentic_evaluation_protocol.py`：封存 Agentic 协议。
- `test_retrieval_protocol.py`：检索数据、Manifest 和哈希。
- `tests/integration/test_postgres_redis.py`：pgvector、Redis cache 与独立 RQ Worker。

新增字段、阶段、工具或策略时，必须同时更新对应 Schema、领域来源和上述护栏，不能在多个层级复制一套“临时真相”。
