# ProcureOps Copilot

面向企业采购、供应商准入与合同法务审查的 **可审计 Agentic RAG 协同平台**。

它不是“上传 PDF 后聊天”的通用 Demo，而是把业务申请、经理审批、供应商比选、合同红线审查、人工决策和签署归档串成一条完整流程；Agent 会根据本次供应商事实或合同风险动态建立调查计划，每轮自主选择一个只读工具，观察结果后继续行动、修订计划或停止，但不替代人类做最终批准或法律判断。

## 为什么值得展示

- **真实业务闭环**：业务、经理、采购、法务、管理员五种角色共同推进采购项目。
- **状态机边界可证明**：Command、Query、Workflow Gate 与纯 Transition Table 分离；所有跳转同时校验源阶段、动作、目标阶段和角色。
- **真正的有界 Agentic RAG**：8 类 LangGraph 节点实现 `Plan → Act → Observe → Re-plan`；调查项和下一工具不是接口预设序列，而是由本次上下文、已有观察和证据缺口逐轮决定。
- **可审计且可恢复**：每次运行保存 `trace_id`、条件转移、工具输入输出、检索得分、节点耗时和逐主张引用验证；PostgreSQL 使用持久化 Checkpointer，SQLite 明确只提供进程内历史。
- **证据不足会自我修正**：工具调用成功不等于证据充分；独立观察评估器会判断 `supported / missing / blocked`，缺口触发查询或工具调整，预算耗尽后转为澄清或拒答。
- **知识版本可治理**：文档版本独立留痕，新版本索引成功后才原子切换；失败时继续服务上一可用版本，引用携带版本号与权威等级。
- **检索链路可解释**：自适应选择 BM25 或 pgvector + RRF，法务/歧义/重试场景优先 Hybrid，并返回路由原因、score breakdown 与分阶段耗时。
- **质量可以量化**：30 份采购/法务制度语料、180 条分层检索样本与 90 条 Agent 行为契约独立版本化；开发集/冻结集隔离，报告 Recall/nDCG/MRR、95% CI、动作/工具/证据契约、模型路径、Token、延迟和失败归因。
- **具备工程交付形态**：Alembic、Redis、PostgreSQL/pgvector、Docker Compose、健康检查、CI、Ruff 和 80% 覆盖率门槛。

## Agent 执行链路

```mermaid
flowchart LR
    A["用户问题 + 项目上下文"] --> B["目标识别"]
    B --> C["动态调查规划"]
    C --> D["选择一个下一动作"]
    D --> E["执行白名单只读工具"]
    E --> F["观察与证据充分性判断"]
    F -- 仍有待办 --> D
    F -- 证据缺口 --> G["修订调查计划"]
    G --> D
    F -- 调查完成 --> H["Grounded Answer"]
    H --> I{"逐主张引用校验"}
    I -- 一次最终补证 --> G
    I -- 通过或预算耗尽 --> J["回答 / 澄清 / 拒答"]
    J --> K["人工确认 / 流程推进"]
```

Trace 会明确记录每个决策来自 `model`、`request_constraint`、`policy_guardrail` 还是 `deterministic_fallback`，避免把规则结果包装成模型能力。

## 功能地图

### 最小项目模型

业务用户创建申请时只填写 5 个字段：`title`、`category`、`budget_amount`、`summary`、`data_scope`。发起人和部门来自登录账号，币种、流程状态、负责人和风险等级由系统维护，供应商在采购阶段录入。

- `GET /projects/{id}` 只返回紧凑项目概要。
- `GET /projects/{id}/workspace` 才返回任务、材料、供应商、风险和决策。
- Agent 节点、工具输入输出和证据只出现在 Trace，不扩张项目表单。

字段边界和推荐阅读顺序见 [代码框架与字段边界](docs/code-map.md)。

### 采购与法务流程

`业务申请 → 经理审批 → 采购寻源与多供应商比选 → 法务合同审查 → 签署归档`

- 每个阶段都显式声明负责人、输入、工作内容、Agent 边界、人工决策、通过条件和输出。
- `GET /projects/stages` 返回唯一的公开阶段目录；`GET /projects/{id}/stage-context` 返回当前门禁和角色动作。
- 阶段任务、必备材料、阻塞原因和允许动作
- 供应商资料抽取、完整性 Gate、准入审查和人工选择
- 我方合同与对方 Redline 上传、OCR、条款差异和红线风险
- 退回、撤回、取消、签署、归档快照和完整时间线
- 按角色控制项目可见范围、字段脱敏和知识访问范围

### 知识与检索

- Markdown、CSV FAQ、PDF、扫描 PDF OCR、DOCX、纯文本和默认关闭的受控网页接入
- 标题层级保留、句子边界切块、Chunk overlap 和 SHA-256 去重
- BM25、pgvector cosine search、RRF、自适应检索路由、领域提示和可选 reranker
- 动态调查计划、逐步工具选择、观察充分性评估、证据台账与有界重规划
- 文档版本、来源权威等级、成功后切换和失败回退
- 内存 + Redis 两级检索缓存及 Embedding LRU 缓存
- 稳定哈希 fallback embedding，跨进程结果可复现

### 安全与治理

- scrypt 加盐密码、Session 过期和注销失效
- 上传大小/类型、PDF 页数、DOCX 解压体积与解析字符数限制；远程抓取默认关闭，启用时还需域名白名单
- Grounded generation 要求模型使用 `[1]` 形式引用；逐主张检查引用编号、数字与义务极性，无效引用自动降级
- Prompt Injection 边界、最终决策 Human-in-the-loop、Trace 搜索仅管理员可用

## 快速开始

### 一条命令启动完整环境

```bash
cp .env.example .env
# Edit .env: set a strong POSTGRES_PASSWORD; for local demo accounts only, set DEMO_MODE=true.
docker compose up --build
```

打开：

- Web 控制台：`http://localhost:8000/app/`
- OpenAPI：`http://localhost:8000/docs`
- Liveness：`http://localhost:8000/health`
- Readiness：`http://localhost:8000/ready`

Compose 会启动 API、独立 RQ Worker、PostgreSQL/pgvector 和 Redis，并在 API 启动前执行 `alembic upgrade head`。

### 本地开发

```powershell
uv sync --extra dev
cd frontend
npm ci
npm run build
cd ..
docker compose up -d postgres redis
$env:DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/knowledgeops"
$env:REDIS_URL = "redis://localhost:6379/0"
$env:TASK_QUEUE_MODE = "redis_rq"
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
# 在另一个终端运行：uv run rq worker --url redis://localhost:6379/0 procureops-indexing
```

如果需要本地 Sentence Transformer Embedding 和 CrossEncoder Reranker：

```powershell
uv sync --extra dev --extra ml --extra ocr
docker build --build-arg INSTALL_EXTRAS=ml,ocr -t procureops-copilot:full .
```

Compose 默认通过 `INSTALL_EXTRAS=ml` 安装 Sentence Transformer 与 Reranker，确保真实向量后端不会静默降级；扫描件 OCR 仍是可选依赖。希望使用轻量稳定哈希模式时，可显式设置 `INSTALL_EXTRAS=` 与 `EMBEDDING_BACKEND=stable_hash`。

可选真实模型配置：

```env
OPENAI_API_BASE=https://api.openai.com/v1
# Alternatively, use OPENAI_BASE_URL for compatible gateways.
OPENAI_API_KEY=your-key
OPENAI_MODEL=gpt-4o-mini
```

没有 Key 时主流程仍可运行，但 Trace 会把运行模式标记为 `deterministic_fallback`。

## 演示账号

| 账号 | 密码 | 角色 |
|---|---|---|
| `business` | `business` | 业务发起部门 |
| `manager` | `manager` | 上级审批 |
| `procurement` | `procurement` | 采购部门 |
| `legal` | `legal` | 法务部门 |
| `admin` | `admin` | 平台管理员 |

这些账号只会在 `DEMO_MODE=true` 时创建，用于本地演示；生产部署保持 `DEMO_MODE=false` 并接入企业 IdP/OIDC。

## 推荐的 5 分钟演示

1. 业务账号创建采购申请并提交经理审批。
2. 采购账号上传供应商材料，展示资料 Gate、RAG 依据和结构化准入结论。
3. 选择供应商后进入法务阶段，上传我方合同与对方修改版 PDF。
4. 展示条款差异、红线风险、引用证据和 Human-in-the-loop 决策。
5. 管理员打开 Trace，说明模型/降级模式、工具调用、重检索原因和节点耗时。
6. 运行离线评测，展示 Pass Rate、失败类型和回归结果。

## 验证

```powershell
uv run ruff check app tests scripts
uv run ruff format --check app tests scripts
uv run pytest --cov=app --cov-report=term --cov-fail-under=80 -q
```

### 已保存的评测证据

- **40 条最终冻结检索集（Top-3，30 份语料）**：全量 Hybrid RRF 的 Recall@3 / nDCG@3 / MRR 为 `0.6333 / 0.7393 / 0.8500`，平均 `136.70ms`；Adaptive 在该批低歧义题上 40/40 选择 BM25，取得 `0.6042 / 0.7305 / 0.8542`、平均 `39.06ms`，以 Recall 下降 `2.91pp` 为代价降低 `71.4%` 平均延迟。报告同时保存 bootstrap 95% CI，不把质量—延迟取舍写成“全面提升”。
- **20 条真实模型冻结 Agent 集**：`gpt-4o-mini` 完成 `19/20` 端到端行为契约（Wilson 95% CI `76.39%–99.11%`），采购 `10/10`、法务 `9/10`；20 例均由模型规划并参与工具决策，共 120 次请求、159,337 tokens，P50/P95 `34.81s / 43.68s`。唯一失败为复合法务场景漏调 `compare_evidence` 且漏引 DPA 基线，报告原样保留。
- **失败驱动优化**：在同一 4 条真实模型子集上，从 `2/4` 提升至 `4/4`；平均模型请求 `16.5 → 5.25`（`-68.2%`）、Token `22,251.5 → 6,344.5`（`-71.5%`）、端到端延迟 `59.46s → 21.31s`（`-64.2%`）。这是多项代码修复前后对比，不包装成单变量算法实验。
- **确定性契约回归**：最终 20 条冻结 Agent 集在无模型模式下 `18/20`；动作、必需工具、禁用工具和执行边界均为 `20/20`，两条失败来自续费主题证据标题覆盖。失败报告原样保留，不称为模型准确率。
- 100 例业务状态机契约回归仍作为历史防回归资产保留，不与新版 Agent 指标混算。
- 本地 HTTP 压测：40 请求、并发 4、成功率 100%、10.47 RPS，p50 359.87ms、p95 540.71ms、p99 554.20ms（无外部模型调用）。

原始 JSON、逐例 Trace ID、数据哈希、复现命令和指标边界见 [评测方法](docs/evaluation.md)。

数据库迁移可独立验证：

```powershell
$env:DATABASE_URL = "sqlite:///./migration_check.sqlite3"
uv run alembic upgrade head
uv run alembic downgrade base
```

## 技术栈

- 后端：FastAPI、SQLAlchemy 2、Pydantic 2、Alembic
- Agent：LangGraph、Plan-Act-Observe-Re-plan、动态工具选择、证据台账、执行预算、OpenAI-compatible structured output
- RAG：BM25、pgvector、RRF、Sentence Transformers、CrossEncoder
- 基础设施：PostgreSQL 16、pgvector、Redis 7、Docker Compose
- 文档：pypdf、PyMuPDF、RapidOCR、python-docx、BeautifulSoup
- 前端：Vite 8、React 19、TypeScript 构建入口、HTM 组件
- 质量：pytest、pytest-cov、Ruff、GitHub Actions

## 深入阅读

- [代码框架与字段边界](docs/code-map.md)
- [真实架构与信任边界](docs/architecture.md)
- [评测方法](docs/evaluation.md)
- [本地开发与迁移](docs/development.md)
- [面试讲解与追问](docs/interview-guide.md)
- [5 分钟演示脚本](docs/demo-script.md)
- [简历与投递材料](docs/resume-and-application-kit.md)
- [公开投递检查清单](docs/release-checklist.md)
- [发布验证报告](docs/verification-report.md)

## 工程边界

当前版本是可运行、可测试的作品集项目，不宣称已经完成企业生产部署。文档索引已使用 Redis/RQ 独立 Worker，Agent 检查点在 PostgreSQL 下持久化；生产环境仍应补充 OIDC/SSO、组织级多租户隔离、对象存储与恶意文件扫描、OpenTelemetry/告警、Transactional Outbox 和正式 SLO。仓库会明确呈现这些边界，而不是用“生产级”三个字掩盖它们。
