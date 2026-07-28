# ProcureOps Copilot

[![CI](https://github.com/Capybara0618/procureops-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/Capybara0618/procureops-copilot/actions/workflows/ci.yml)

面向企业采购准入与合同审查的**可审计 Agentic RAG 平台**。系统把业务申请、经理审批、供应商比选、合同红线审查、人工决策和签署归档串成一条确定性流程；Agent 只负责调查规划、只读工具调用、证据评估与引用回答，不越权替代审批人或法务作最终决定。

它不是“上传 PDF 后聊天”的通用 Demo。这个项目重点回答三个更难的问题：

- 当一次采购或法务问题涉及多个制度主题时，如何根据事实动态拆解调查，而不是执行固定问题清单？
- 当检索工具成功返回、但目标证据仍不足时，如何识别具体缺口并只重试对应调查项？
- 如何让 Agent 的计划、工具、证据、修订原因和人工决策都可以回放、验证和追责？

## 你可以用它做什么

### 采购准入

- 用 5 个核心字段创建申请：`title`、`category`、`budget_amount`、`summary`、`data_scope`。
- 经理确认采购必要性、预算与内部替代方案。
- 采购录入多个供应商，上传资质、报价、安全和合规材料。
- 系统检查资料 Gate，Agent 根据当前供应商事实动态调查背景核验、竞争性采购、系统接入、数据处理、AI 服务或续费治理等主题。
- Agent 给出带引用的风险结论；采购人员保留供应商选择和推进权限。

### 合同法务

- 上传我方模板和供应商 Redline，抽取条款变化与风险信号。
- Agent 根据本次差异规划责任限制、知识产权、数据处理、跨境与子处理、安全事件、SLA、退出迁移、付款验收等调查主题。
- 对跨主题证据进行比较，输出风险、缺失条款、建议动作和逐条引用。
- 法务人工确认结论后，流程才可进入签署；输入变化会使旧审查失效，避免复用过期结论。

### 知识与审计

- 支持 Markdown、CSV、PDF/扫描件 OCR、DOCX、纯文本和受控网页接入。
- 保留标题层级切分、Chunk overlap、SHA-256 去重、文档版本和来源权威等级。
- 管理员可按 `trace_id` 回放节点状态、工具输入输出、检索得分、路由原因、证据账本、引用校验和耗时。
- PostgreSQL 使用持久化 LangGraph Checkpoint；Redis 同时承担检索缓存和 RQ 异步索引队列。

## Agentic RAG 在哪里

```mermaid
flowchart LR
    A["项目事实 / 合同差异"] --> B["Goal Analyzer"]
    B --> C["Investigation Planner"]
    C --> D["Action Selector"]
    D --> E["只读工具执行"]
    E --> F["Observation + Evidence Contract"]
    F -- "还有待办" --> D
    F -- "目标证据缺口" --> G["定向 Re-plan"]
    G --> D
    F -- "调查完成" --> H["Answer Composer"]
    H --> I["Citation Verifier"]
    I -- "一次修订机会" --> G
    I -- "通过 / 预算耗尽" --> J["Answer / Clarify / Refuse"]
```

这里的“Agentic”不是节点数量，而是以下运行时行为：

1. `Goal Analyzer` 从当前输入识别业务目标，而不是读取预设问卷。
2. `Investigation Planner` 按输入中的真实风险主题生成有界调查计划；采购与法务使用不同的调查空间和证据契约。
3. `Action Selector` 每轮只选择一个白名单只读工具，顺序由待办调查、已有观察和剩余预算决定。
4. `Adaptive Retrieval` 根据查询形态在 BM25 与 pgvector + RRF 间路由；明确文档锚点可走词法快路径，复杂或修订查询可升级 Hybrid。
5. `Observation Evaluator` 将每个调查项判为 `supported / missing / blocked`。工具调用成功不等于证据充分。
6. 缺口只触发同一 `investigation_id` 的查询改写与策略升级；不会把整条流程无差别重跑。
7. `Evidence Ledger` 记录每项结论对应的文档、版本、引用和支持分数；最终再逐主张校验引用。
8. 运行预算、工具白名单、RBAC 和 Human-in-the-loop 给自主性设定边界。

生产运行可使用 OpenAI-compatible 模型参与规划、行动选择和回答；无 Key 时使用明确标记的 `deterministic_fallback`，用于本地演示与可复现契约测试。两种路径都会在 Trace 中记录真实来源，不把规则结果伪装成模型能力。

## 业务状态机

```text
business_draft
  → manager_review
  → procurement_sourcing
  → legal_review
  → signing
  → completed
```

状态机与 Agent 分工明确：

- 确定性状态机负责角色权限、必备材料、合法跳转和最终业务动作。
- Agent 负责读取当前上下文、规划调查、寻找证据和解释风险。
- Agent 工具均为只读；审批、选商、法务通过、签署和归档只能由有权限的人类触发。

## 可复核的实验结果

所有正式结果都保存原始 JSON、Markdown 摘要、数据 SHA-256、语料指纹、依赖锁和评测源码哈希。详细协议见 [评测方法](docs/evaluation.md)。

### 检索策略对照评测

60 条采购/法务 Top-5 查询，覆盖 keyword、paraphrase、implicit、noisy、multi-signal 五类表达；使用 PostgreSQL 16 + pgvector 0.8.2、固定 BGE revision，正式运行前完成零 query/template overlap 预检。

| 策略 | Recall@5 | nDCG@5 | MRR | Avg | P95 | 语义调用 |
|---|---:|---:|---:|---:|---:|---:|
| BM25 | 0.8431 | 0.8161 | 0.9186 | 24.21 ms | 28.03 ms | 0% |
| Hybrid RRF | 0.8375 | 0.8166 | 0.9186 | 155.82 ms | 296.30 ms | 100% |
| Adaptive | **0.8431** | **0.8181** | **0.9186** | **92.49 ms** | 291.00 ms | **35%** |

Adaptive 与 BM25 的点估计质量持平，同时相对全量 Hybrid 将平均检索延迟降低 **40.64%**。预注册的 Recall@5 非劣检验没有通过：配对聚类 Bootstrap 95% CI 下界为 `-2.22pp`，略低于 `-2pp` 边界；仓库不会把它写成“统计证明全面更优”。

### 失败驱动的 Agentic RAG 优化

初版封存评测只有 **12/24** 通过，暴露了泛化调查、跨调查复用证据、无目标重试和形式化比较等问题。根据失败 Trace 修复调查粒度、证据契约、查询顺序和受控重规划后，在全新的独立封存集上正式运行：

- 控制契约通过 **23/24（95.83%）**；采购 `12/12`，法务 `11/12`。
- 24 条最终证据组完整率 **100%**。
- 16 条无故障注入的自然场景中，Agentic 证据完整 Case 率 **100%**，单次 Adaptive RAG 为 **87.5%**；2 胜、14 平、0 负。
- 8/8 受控缺口都完成了：同一调查项一次定向修订 → 查询变化 → Hybrid + 真实语义候选 → `Missing` 变 `Supported`。
- 唯一失败来自法务组合题的比较阶段：证据已检索完整，但 6 文档截断漏掉一份预期制度。正式报告原样保留；随后在邻近逻辑快照 commit `6fee827` 之后修复为“证据提示优先 + 最多 10 文档”，并增加回归测试。

正式 Agentic 对照实验使用 `deterministic_fallback`，验证的是编排、证据、路由和动作契约，**不是 LLM 准确率**；受控恢复场景也单独报告，不与自然场景混算。

## 快速开始

### Docker Compose

```bash
cp .env.example .env
# 至少设置一个强 POSTGRES_PASSWORD；本地演示账号需要 DEMO_MODE=true。
docker compose up --build
```

启动后访问：

- Web：`http://localhost:8000/app/`
- OpenAPI：`http://localhost:8000/docs`
- Liveness：`http://localhost:8000/health`
- Readiness：`http://localhost:8000/ready`

Compose 启动 API、RQ Worker、PostgreSQL/pgvector 和 Redis。API 启动前自动执行 `alembic upgrade head`，app 与 worker 复用同一镜像和 embedding 配置。

### 本地开发

```powershell
uv sync --extra dev --extra ml
cd frontend
npm ci
npm run build
cd ..

# 启动 PostgreSQL/pgvector 与 Redis 后：
$env:DATABASE_URL = "postgresql+psycopg://postgres:<password>@localhost:5432/knowledgeops"
$env:REDIS_URL = "redis://localhost:6379/0"
$env:TASK_QUEUE_MODE = "redis_rq"
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

另一个终端启动异步索引 Worker：

```powershell
uv run rq worker --url redis://localhost:6379/0 procureops-indexing
```

可选模型配置：

```env
OPENAI_API_BASE=https://api.openai.com/v1
OPENAI_API_KEY=your-key
OPENAI_MODEL=gpt-4o-mini
```

也支持 `OPENAI_BASE_URL` 作为兼容别名。仓库不包含任何真实密钥。

### 演示账号

仅在 `DEMO_MODE=true` 时创建：

| 用户名 | 密码 | 角色 |
|---|---|---|
| `business` | `business` | 业务发起人 |
| `manager` | `manager` | 经理审批 |
| `procurement` | `procurement` | 采购 |
| `legal` | `legal` | 法务 |
| `admin` | `admin` | 管理员 |

## 验证

```powershell
uv lock --check
uv run ruff check app tests scripts
uv run ruff format --check app tests scripts
uv run pytest --cov=app --cov-report=term --cov-fail-under=80 -q

cd frontend
npm ci
npm run build
npm audit --omit=dev --audit-level=high
```

当前本地验证：

- `221 passed, 3 skipped`，应用代码覆盖率 **83.48%**。
- 独立 PostgreSQL/pgvector/Redis 集成测试 `3 passed`。
- Alembic 在隔离 PostgreSQL 上完成 `head → 20260727_0002 → head` 往返，`alembic check` 无 schema drift。
- 前端 TypeScript + Vite 生产构建通过；Python 与前端生产依赖审计均无已知漏洞。

CI 在 Python 3.12/3.13 上执行 lint、format 与 80% 覆盖率门槛，并独立完成
全 extras 依赖审计、迁移回退、前端构建、默认 ML 容器构建/导入冒烟和
PostgreSQL/Redis 集成测试。

## 技术栈

- Agent：LangGraph、Plan–Act–Observe–Re-plan、Evidence Contract、Citation Verification、PostgreSQL Checkpoint。
- RAG：BM25、BGE SentenceTransformer、pgvector、RRF、Adaptive Routing、可选 CrossEncoder、Redis Cache。
- Backend：FastAPI、SQLAlchemy 2、Pydantic 2、Alembic、Redis/RQ。
- Frontend：React 19、TypeScript、Vite 8。
- Ingestion：pypdf、PyMuPDF/RapidOCR（可选）、python-docx、BeautifulSoup。
- Quality：pytest、pytest-cov、Ruff、pip-audit、npm audit、GitHub Actions、CodeQL、Dependabot。

## 阅读路径

1. [代码框架与字段边界](docs/code-map.md)
2. [架构与信任边界](docs/architecture.md)
3. [评测方法与证据](docs/evaluation.md)
4. [5 分钟演示脚本](docs/demo-script.md)
5. [开发、迁移与验证](docs/development.md)
6. [面试追问与诚实边界](docs/interview-guide.md)
7. [发布验证报告](docs/verification-report.md)

## 工程边界

这是可运行、可测试、可复核的作品集项目，不宣称已经完成企业生产部署。知识库由 30 份自建采购/法务制度组成，不包含真实企业数据；Agentic 评测集由作者编写并在第一次正式运行前封存，不等同于第三方盲测。

进入真实企业环境仍需补充：OIDC/SSO、组织级多租户隔离、对象存储与恶意文件扫描、OpenTelemetry/告警、Transactional Outbox、正式 SLO，以及由业务专家维护的真实制度与评测集。
