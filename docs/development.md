# 开发、迁移与验证

## 环境

- Python 3.10 或 3.11
- Docker Desktop（PostgreSQL/pgvector、Redis 与完整容器演示）
- 推荐使用 `uv 0.10.x`

```powershell
uv sync --extra dev
```

本地深度 Embedding/Reranker 依赖为可选项：

```powershell
uv sync --extra dev --extra ml --extra ocr
```

## 本地依赖与迁移

```powershell
docker compose up -d postgres redis
$env:DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/knowledgeops"
$env:REDIS_URL = "redis://localhost:6379/0"
$env:TASK_QUEUE_MODE = "redis_rq"
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

另开一个终端运行索引 Worker：

```powershell
uv run rq worker --url redis://localhost:6379/0 procureops-indexing
```

创建 Schema 变更：

```powershell
uv run alembic revision --autogenerate -m "describe change"
uv run alembic upgrade head
```

不要直接修改已经发布的 Revision；新增一个 Migration。

## 完整容器环境

```powershell
docker compose up --build
```

API 容器会等待 PostgreSQL 和 Redis 健康并先执行 `alembic upgrade head`；Worker 在 API 健康后启动，与 API 共用上传卷但独立消费 RQ 任务。

## 质量门槛

```powershell
uv run ruff check app tests
uv run pytest --cov=app --cov-report=term --cov-fail-under=80 -q
```

CI 在 Python 3.10、3.11 上执行相同检查，并验证 Alembic upgrade/downgrade 和 Docker 镜像构建。

## 运行模式

### 真实模型

配置 `OPENAI_API_KEY` 后，意图路由、检索规划和答案生成使用 OpenAI-compatible JSON output。模型答案必须使用 `[n]` 引用。

### 可复现 fallback

不配置 Key 时使用确定性规则和稳定哈希向量，适合 CI 和离线演示。不要把 fallback 结果描述成“模型推理”；Trace 会公开运行来源。

## 运维探针

- `/health`：进程 Liveness
- `/ready`：数据库、缓存、LLM 模式和 Embedding 配置
- 所有 HTTP 响应：`X-Request-ID`、`X-Process-Time-Ms`
- 每次 Agent 回答：`trace_id`

## 已知工程边界

- OCR、解析和 Embedding 已由 Redis/RQ 独立 Worker 执行并支持失败重试；100-case 评测仍是同步管理接口，大规模或定时评测应继续迁入任务队列。
- 项目领域代码已拆成主流程编排、采购分析、法务分析和领域类型模块；主编排服务仍较大，下一步可继续按 workflow、vendor lifecycle 和 archive 拆分。
- 前端为无构建轻量 React，适合作品演示；多人协作产品应迁移到 TypeScript 和正式构建链。
- PostgreSQL 启动只校验 Alembic revision 和向量维度，不再运行时建表或补列；旧 Demo 库必须显式执行 `scripts/adopt_legacy_database.py --yes` 后再升级。
