# 开发、迁移与验证

## 环境

- Python `>=3.12`；CI 使用 3.12 和 3.13。
- uv `0.10.8`。
- Node.js 24；前端使用 TypeScript 5、React 19、Vite 8。
- PostgreSQL 16 + pgvector。
- Redis 7。

## 安装

```powershell
uv sync --extra dev

cd frontend
npm ci
npm run build
cd ..
```

真实 BGE embedding：

```powershell
uv sync --extra dev --extra ml
```

扫描 PDF OCR：

```powershell
uv sync --extra dev --extra ml --extra ocr
```

依赖使用 `uv.lock` 和 `frontend/package-lock.json` 固定。CI 会执行 `uv lock --check` 与 `npm ci`。

## 环境变量

复制模板：

```powershell
Copy-Item .env.example .env
```

必须自行设置强数据库密码。外部模型可选：

```env
OPENAI_API_BASE=https://api.openai.com/v1
OPENAI_API_KEY=your-key
OPENAI_MODEL=gpt-4o-mini
```

`OPENAI_BASE_URL` 是兼容别名。不要把真实 Key 写入代码、文档、命令历史或 Git。

Embedding 与 Agent 模式独立：

```env
EMBEDDING_BACKEND=sentence_transformer
EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5
EMBEDDING_DEVICE=cpu
EMBEDDING_DIMENSIONS=512
```

只有需要跨进程稳定、且不评测语义质量时才使用：

```env
EMBEDDING_BACKEND=stable_hash
```

## 本地运行

启动依赖：

```powershell
$env:POSTGRES_PASSWORD = "<local-password>"
docker compose up -d postgres redis
```

迁移和 API：

```powershell
$env:DATABASE_URL = "postgresql+psycopg://postgres:<local-password>@localhost:5432/knowledgeops"
$env:REDIS_URL = "redis://localhost:6379/0"
$env:TASK_QUEUE_MODE = "redis_rq"

uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

独立索引 Worker：

```powershell
uv run rq worker --url redis://localhost:6379/0 procureops-indexing
```

开发前端：

```powershell
cd frontend
npm run dev
```

Vite 会代理 `/auth`、`/projects`、`/chat`、`/knowledge`、`/trace` 等 API 到 `127.0.0.1:8000`。

## Docker Compose

```bash
cp .env.example .env
docker compose up --build
```

服务：

- `app`：FastAPI + 静态前端；启动前执行 migration。
- `worker`：RQ 索引 Worker；与 app 复用 `procureops-copilot:local` 镜像。
- `postgres`：PostgreSQL/pgvector。
- `redis`：缓存与队列。

端口只绑定 `127.0.0.1`。app 和 worker 共享 embedding backend/model/revision/device/dimensions，避免 API 检索与异步索引的向量配置漂移。

Docker healthcheck 调用 `/ready`，验证数据库连接；`/health` 只验证进程存活。

## 数据库迁移

当前 revision：

```text
20260728_0005
```

查看链路：

```powershell
uv run alembic history
uv run alembic current
```

升级与漂移：

```powershell
uv run alembic upgrade head
uv run alembic check
```

在隔离数据库验证最近三次迁移可逆：

```powershell
uv run alembic downgrade 20260727_0002
uv run alembic upgrade head
```

不要在包含真实数据的数据库上为验证随意 downgrade。

## 质量门槛

```powershell
uv lock --check
uv run ruff check app tests scripts
uv run ruff format --check app tests scripts
uv run --with pip-audit pip-audit
uv run pytest --cov=app --cov-report=term --cov-fail-under=80 -q

cd frontend
npm ci
npm run build
npm audit --omit=dev --audit-level=high
```

`scripts/evaluate_rag.py` 被 V7 Manifest 按字节固定，Ruff formatter 明确排除该文件；不要为了统一格式改变其 SHA-256。

## PostgreSQL/Redis 集成测试

集成测试默认跳过，只有同时提供以下变量才运行：

```powershell
$env:INTEGRATION_DATABASE_URL = "postgresql+psycopg://postgres:<password>@localhost:5432/<isolated-test-db>"
$env:INTEGRATION_REDIS_URL = "redis://localhost:6379/15"
uv run pytest tests/integration -q
```

测试会验证：

- pgvector extension 与 `vector(512)`。
- HNSW index。
- 真实向量写入。
- Redis 检索缓存命中。
- RQ Job 持久化。
- 独立 Worker 消费上传索引任务。

请使用专用空测试数据库。

## CI

`.github/workflows/ci.yml` 包含：

- Frontend `npm ci`、TypeScript/Vite build、production dependency audit。
- Python 3.12/3.13 lock、lint、format 与 80% coverage。
- Python 3.12 全 extras 项目环境 `pip-audit`。
- SQLite migration upgrade/downgrade。
- Docker Buildx 构建默认 `ml` image，并导入 `sentence_transformers` 与应用模块做 smoke test。
- PostgreSQL/pgvector + Redis/RQ integration。

`.github/workflows/codeql.yml` 执行 CodeQL；Dependabot 每周检查 Python、npm 和 GitHub Actions。

## 运行探针

- `/health`：进程存活。
- `/ready`：数据库、Cache、Queue、LLM Gateway 和 Embedding runtime。
- `/trace/{trace_id}`：单次运行回放。
- `/trace`：管理员筛选 Trace。

## 已知边界

- `task_queue_mode=inline` 只适合本地测试；完整环境使用 Redis/RQ。
- SQLite Checkpointer 仅提供进程内历史；PostgreSQL 才是持久化恢复路径。
- stable-hash 只能验证管线确定性，不代表语义检索质量。
- 本地 Docker 构建仍依赖可用的官方镜像源；镜像站故障与应用代码分开处理。
- 生产环境仍需 OIDC、多租户、对象存储、恶意文件扫描、OpenTelemetry、Outbox 和 SLO。
