# 发布验证报告

验证日期：2026-07-28
分支：`codex/true-agentic-rag`

## 1. Python 质量门

```text
uv lock --check                                      PASS
ruff check app tests scripts                         PASS
ruff format --check app tests scripts                PASS
uv run --with pip-audit pip-audit                    PASS
```

Python 依赖审计结果：`No known vulnerabilities found`。

## 2. 单元、服务与覆盖率

```text
221 passed, 3 skipped
TOTAL 9236 statements, 1526 missed
coverage 83.48%
required 80%
```

3 个 skip 是需要显式 PostgreSQL/Redis URL 的 integration tests，不是被忽略的失败。

正式 Agentic 对照评测后的比较截断修复另有定向回归：

```text
tests/test_agent_tools.py
tests/test_agent_workflow.py
tests/test_agentic_evaluation_protocol.py
27 passed
```

## 3. PostgreSQL、pgvector、Redis 与 RQ

使用专用空 PostgreSQL 数据库，测试完成后删除。

结果：

```text
PostgreSQL/Redis integration tests   3 passed
pgvector extension                   PASS
embedding_vector vector(512)         PASS
HNSW index                           PASS
Redis retrieval cache               PASS
RQ job persistence                  PASS
separate worker consumption          PASS
```

## 4. Alembic

在同一隔离 PostgreSQL 数据库执行：

```text
upgrade base → 20260728_0005          PASS
downgrade 0005 → 20260727_0002       PASS
upgrade 0002 → 20260728_0005         PASS
alembic check                         No new upgrade operations detected
```

数据库发出一条 SQLAlchemy warning：autogenerate 不识别 pgvector 的 `vector` 类型；schema drift 检查仍通过，运行时列类型和 HNSW index 由 integration test 单独验证。

## 5. 前端

```text
node --check frontend/js/*.js                   10/10 PASS
TypeScript tsc --noEmit                         PASS
Vite production build                          PASS
transformed modules                            1666
local module imports                           21/21 resolved
package.json / lockfile                        synchronized
npm audit --omit=dev                           0 vulnerabilities
```

## 6. Docker

```text
docker compose config --quiet                  PASS
services                                       app, worker, postgres, redis
ports                                          127.0.0.1 only
shared app/worker image                        configured
shared embedding config                       configured
readiness healthcheck                         configured
```

本机真实镜像构建未完成。Docker Desktop 配置的三个镜像代理分别返回：

- DaoCloud：401 Unauthorized。
- 1Panel：403 Forbidden。
- rat.dev 上游：TLS handshake timeout。

构建已经进入解析 `node:24-alpine` 与 `python:3.12-slim` 阶段，失败发生在基础镜像元数据下载，不是 Dockerfile 语法或应用构建错误。GitHub CI 使用 Docker Buildx 从官方环境执行真实 image build；在 CI 成功前不把本机结果写成“容器构建通过”。

## 7. 密钥与依赖卫生

- 仓库扫描未发现硬编码 `sk-*` 或带值 `OPENAI_API_KEY`。
- `.env`、上传目录、前端产物、Coverage 与 runtime logs 已忽略。
- Docker build context 排除 `.env*`、上传目录与全部本地评测产物，保留空值 `.env.example`。
- `.env.example` 只保留空 Key 和占位数据库密码。
- Python core、dev、ML 与 OCR 全 extras dependency audit 无已知漏洞。
- 前端 production dependency audit 0 vulnerability。
- CodeQL 和 Dependabot 已配置。

## 8. 正式实验

### 封存检索策略对照

- Dataset/Manifest/Corpus/Evaluation source validation：PASS。
- BM25、Hybrid、Adaptive 各自使用独立 PostgreSQL 数据库。
- 固定 BGE immutable revision。
- 最终数字见 `docs/evaluation.md`。

### 封存 Agentic 行为评测

- Dataset SHA match：PASS。
- Protocol validation：PASS。
- 33 个 evaluation source hashes 在正式运行时全部匹配。
- 正式结果：23/24 control contract，24/24 evidence complete，8/8 controlled recovery。
- 邻近实验逻辑快照：commit `6fee827`；运行时逐文件 SHA 由正式报告保存并验证。
- 正式运行来自当时的未提交工作树，后续提交与换行归一化无法让 fresh checkout
  逐字节复原全部执行源码；当前报告可复核，但原执行源码不能完整重建。
- 正式运行后修复比较截断；原报告没有覆盖。

## 9. 结论

当前仓库满足作品集发布所需的代码、测试、迁移、依赖、评测和文档证据。尚未闭环的验证只有本机 Docker 基础镜像下载；应以 GitHub CI 的 container-build Job 作为最终容器证据。

这些结果证明项目是可运行、可测试、可审计的工程作品，不等同于企业生产认证或真实业务准确率。
