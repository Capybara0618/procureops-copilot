# 发布验证报告

验证日期：2026-07-15（Asia/Shanghai）

## 代码质量与测试

| 检查 | 结果 |
| --- | --- |
| `ruff check app tests scripts` | 通过 |
| `ruff format --check app tests scripts` | 通过，106 个 Python 文件已统一格式 |
| 全量 pytest + coverage gate | 88 passed，3 skipped，81.26% coverage（门槛 80%） |
| PostgreSQL/pgvector + Redis/RQ 集成测试 | 3 passed |
| PostgreSQL Alembic downgrade base → upgrade head | 通过 |
| 9 个前端 JavaScript 文件 `node --check` | 通过 |
| `uv lock --check` | 通过 |
| `uvx pip-audit` | 通过，未发现已知依赖漏洞 |
| `git diff --check` | 通过；仅 Windows LF/CRLF 提示 |
| `docker compose config --quiet` | 通过 |
| Docker image `procureops-copilot:hardening` | 通过；使用 `uv sync --frozen` 锁定依赖 |
| API Key/非占位 `OPENAI_API_KEY` 扫描 | 0 文件 |
| 前端 CDN 资源 SRI 校验 | 通过 |

全量 pytest 中的 3 个 skip 是需要显式外部服务环境变量的集成测试；它们随后在独立的 PostgreSQL 16 + pgvector 与 Redis 7 测试库上运行并全部通过。

## 业务与模型评测

| 评测 | 结果 |
| --- | --- |
| 100 例确定性业务契约回归 | BM25 100/100；Hybrid 100/100 |
| 20 例真实 `gpt-4o-mini` 分层回归 | 20/20；32/32 请求成功；0 失败；51,778 tokens |
| 30 例人工留出检索 | 三管线 Hit@1 80%；Hit@5 100%（95% CI 88.65%–100%）；MRR 0.8944 |
| 自适应检索 | 与 Hybrid 指标相同；41.78ms vs 95.17ms，平均延迟降低约 56.1% |
| 本地 HTTP 并发 | 40/40 成功；10.47 RPS；p50 359.87ms；p95 540.71ms；p99 554.20ms |

## 结论边界

验证证明当前代码的功能、迁移、异步任务、持久化检查点、固定评测与本地并发路径可运行。20 例真实模型结果来自 2026-07-14 保存产物，本轮没有再次使用已暴露的旧 Key。它不证明真实企业流量下的容量、SLO、开放世界准确率或完整安全合规；100 例仍是合成业务契约回归，30 例留出集仍是单人标注的小样本。
