# KnowledgeOps Copilot

KnowledgeOps Copilot 是一个面向企业知识运营场景的 `RAG + Agent` 平台。它不是单纯的聊天机器人，而是把知识接入、混合检索、Agent 编排、引用校验、权限控制、Trace 审计、反馈闭环和离线评测串成一条完整业务链路。

项目面向实习和初级后端/AI 应用岗位展示，重点体现“能把 AI 能力落到真实业务系统里”的工程能力。

## 项目亮点

- 文档接入：支持 Markdown、CSV FAQ、PDF、DOCX 和网页文本解析
- 检索链路：支持关键词召回、确定性 embedding、重排、上下文压缩和缓存
- Agent 工作流：包含 `Intent Router`、`Retrieval Planner`、`Tool Executor`、`Answer Composer`、`Citation Verifier`
- 可审计回答：每次问答返回引用、置信度、`trace_id` 和节点执行轨迹
- 业务权限：内置业务、经理、采购、法务、管理员等角色视角
- 评测闭环：支持离线评测、失败样本标记、反馈收集和审计复盘
- 本地可跑：没有外部模型 API Key 时，也能用 fallback 模型演示主流程

## 技术栈

- 后端：FastAPI、SQLAlchemy、Pydantic
- 数据库：PostgreSQL，开发和测试环境也支持 SQLite fallback
- 检索：混合检索、确定性 embedding、可选 reranker、Redis 检索缓存
- Agent：LangGraph，带本地 fallback runner
- 前端：FastAPI 静态挂载的原生 Web 控制台，入口为 `/app/`
- 测试：pytest，覆盖知识接入、检索、权限、问答、采购流程和评测

## 快速开始

启动依赖服务：

```bash
docker compose up -d postgres redis
```

创建虚拟环境并安装依赖：

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
```

准备环境变量。可以复制 `.env.example`，也可以直接在当前 shell 设置：

```env
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/knowledgeops
REDIS_URL=redis://localhost:6379/0
```

启动应用：

```bash
uvicorn app.main:app --reload
```

打开浏览器访问：

- 后端健康检查：`http://localhost:8000/health`
- Web 控制台：`http://localhost:8000/app/`
- OpenAPI 文档：`http://localhost:8000/docs`

## 测试

本地完整测试：

```bash
.venv\Scripts\python.exe -m pytest -q
```

测试夹具会自动准备临时数据库和样例知识数据，不依赖外部模型 API。

## 推荐演示流程

1. 使用管理员账号登录 Web 控制台。
2. 在知识库页面上传 `data/` 下的采购和法务样例文档。
3. 用采购、法务或管理员角色进入审查助手，提一个对比类问题，例如：“对比标准 MSA 和供应商红线版本，哪些条款需要升级给法务复核？”
4. 打开返回结果中的 `trace_id`，展示检索证据、Agent 节点和引用校验过程。
5. 运行一次离线评测，讲清楚召回、引用覆盖和失败样本如何帮助后续迭代。

## 核心 API

- `POST /auth/login`
- `GET /auth/me`
- `POST /knowledge/upload`
- `POST /knowledge/reindex`
- `GET /knowledge/sources`
- `POST /chat/query`
- `GET /chat/sessions/{session_id}`
- `POST /chat/feedback`
- `GET /trace/{trace_id}`
- `POST /eval/run`
- `GET /eval/runs/{run_id}`
- `GET /projects`

## 阅读顺序

如果是第一次看这个项目，建议按下面顺序：

1. [docs/architecture.md](docs/architecture.md)：先理解整体链路。
2. [app/main.py](app/main.py)：看应用如何组装依赖、路由和生命周期。
3. [app/api/routes/chat.py](app/api/routes/chat.py)：从一次问答请求进入。
4. [app/services/agent/service.py](app/services/agent/service.py)：看 Agent 服务如何组织一次回答。
5. [app/services/agent/workflow.py](app/services/agent/workflow.py)：看工作流节点。
6. [app/services/retrieval/service.py](app/services/retrieval/service.py)：看检索、重排、缓存和上下文压缩。
7. [app/services/ingestion/service.py](app/services/ingestion/service.py)：看知识接入和索引。
8. [docs/development.md](docs/development.md)：看本地开发、测试和后续工程化路线。

## 简历表述

- 构建了一个面向企业采购和法务知识审查场景的 `RAG + Agent` 平台，覆盖文档接入、混合检索、引用式回答、角色权限控制、Trace 审计和离线评测。
- 设计并实现了 5 阶段 Agent 工作流，用于任务路由、检索规划、工具执行、答案生成和引用校验。
- 实现了可本地演示的 fallback LLM 与 fallback embedding，降低环境依赖，同时保留 OpenAI 兼容模型和 reranker 的扩展入口。
- 建立了覆盖核心业务链路的 pytest 测试集，支持知识接入、权限、问答、项目流程和评测模块的回归验证。

## 生产化改进方向

- 使用 Alembic 管理数据库迁移，替代运行时补列逻辑。
- 将大型业务服务拆分为采购流程、供应商、合同审查、归档、AI 审查等独立模块。
- 将 demo 账号和 SHA256 密码方案替换为生产级认证，例如 bcrypt/argon2、token 过期和刷新机制。
- 引入 CI，自动执行 lint、type check、pytest 和最小端到端 smoke test。
- 接入真实 embedding 模型、pgvector 检索和线上可观测系统。
