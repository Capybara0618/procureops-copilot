# 本地开发说明

这份文档用于面试前自检，也方便其他人拉下项目后快速运行、测试和理解工程边界。

## 环境准备

推荐使用 Python 3.10 或更高版本。

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
```

启动本地依赖：

```bash
docker compose up -d postgres redis
```

常用环境变量见根目录 `.env.example`。

## 启动服务

```bash
uvicorn app.main:app --reload
```

常用入口：

- Web 控制台：`http://localhost:8000/app/`
- API 文档：`http://localhost:8000/docs`
- 健康检查：`http://localhost:8000/health`

## 测试

```bash
.venv\Scripts\python.exe -m pytest -q
```

测试默认会使用 `TEST_DATABASE_URL`。如果没有配置，会退回到临时 SQLite 文件，便于本地快速回归。

## 仓库边界

应该提交：

- `app/` 后端源码
- `frontend/` Web 控制台源码
- `tests/` 自动化测试
- `docs/` 项目文档
- `data/` 可公开的演示知识样例
- `.env.example`、`pyproject.toml`、`docker-compose.yml`

不应该提交：

- `.venv/`
- `__pycache__/`
- `.pytest_cache/`
- `.pytest_tmp/`
- `*.egg-info/`
- `*.db`、`*.sqlite3`
- 临时截图、OCR 调试图片和 `.pid` 文件
- 本地 Codex/Agent 工具缓存，例如 `.agents/`、`skills-lock.json`

## 工程化待办

优先级从高到低：

1. 用 Alembic 接管数据库迁移，替换运行时补列。
2. 拆分 `ProjectService`，降低单文件复杂度。
3. 为前端大型页面拆分组件和状态管理模块。
4. 增加 CI：安装依赖、运行 pytest、执行最小 smoke test。
5. 增加生产级认证：密码哈希、token 过期、刷新、审计日志。
6. 将 OpenAI 兼容模型、embedding 模型、reranker 和 pgvector 做成可配置部署方案。
