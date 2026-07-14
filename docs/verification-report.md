# 发布验证报告

验证日期：2026-07-14（Asia/Shanghai）

## 代码质量与测试

| 检查 | 结果 |
| --- | --- |
| `ruff check app tests scripts` | 通过 |
| 全量 pytest + coverage gate | 70 passed，3 skipped，81.15% coverage（门槛 80%） |
| PostgreSQL/pgvector + Redis/RQ 集成测试 | 3 passed |
| PostgreSQL Alembic downgrade base → upgrade head | 通过 |
| 9 个前端 JavaScript 文件 `node --check` | 通过 |
| `uv lock --check` | 通过 |
| `git diff --check` | 通过；仅 Windows LF/CRLF 提示 |
| `docker compose config --quiet` | 通过 |
| Docker image `procureops-copilot:verify` | 通过 |
| API Key/非占位 `OPENAI_API_KEY` 扫描 | 0 文件 |

全量 pytest 中的 3 个 skip 是需要显式外部服务环境变量的集成测试；它们随后在独立的 PostgreSQL 16 + pgvector 与 Redis 7 测试库上运行并全部通过。

## 业务与模型评测

| 评测 | 结果 |
| --- | --- |
| 100 例确定性业务契约回归 | BM25 100/100；Hybrid 100/100 |
| 20 例真实 `gpt-4o-mini` 分层回归 | 20/20；32/32 请求成功；0 失败；51,778 tokens |
| 20 例难检索 BM25 | Hit@1 50%；Hit@5 95%；MRR 0.6667；16.27ms |
| 20 例难检索 Hybrid RRF | Hit@1 50%；Hit@5 100%；MRR 0.6833；148.91ms |

## 结论边界

验证证明当前 commit 的功能、迁移、异步任务、真实模型路径和固定评测可运行。它不证明真实企业流量下的容量、SLO、开放世界准确率或完整安全合规。100 例是合成业务契约回归；20 例真实模型与难检索集规模较小，公开展示时必须保留这一限定。
