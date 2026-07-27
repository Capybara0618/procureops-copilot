# 发布验证报告

最新验证日期：2026-07-27（Asia/Shanghai）

## 代码质量与测试

| 检查 | 结果 |
| --- | --- |
| `ruff check app tests scripts` | 通过 |
| `ruff check app tests scripts migrations` | 通过 |
| `ruff format --check app tests scripts migrations` | 通过 |
| 全量 pytest + coverage gate | 130 passed，3 skipped，81.81% coverage（门槛 80%） |
| 精简字段契约 | OpenAPI 创建模型固定为 5 个字段；概要响应与 Workspace 集合自动化隔离 |
| 六阶段边界契约 | 公开阶段顺序、负责人、Agent/人工职责、角色动作和遗留阶段隔离均有自动化覆盖 |
| 状态机架构契约 | 12 条合法跳转逐条覆盖；非法动作、错误目标、错误角色和 Agent→Command 依赖均自动拒绝；Facade 不再继承 Agent 分析 Mixin |
| Agentic RAG 回归 | 输入驱动调查规划、逐步动作切换、领域工具隔离、观察充分性、缺口重规划、最终补证上限和预算停止均有自动化覆盖 |
| 文档版本与并发回归 | 原子版本切换、失败回退、同名上传隔离、项目乐观锁均通过 |
| SQLite Alembic upgrade → downgrade → upgrade | 通过，当前 revision `20260727_0002` |
| PostgreSQL/pgvector + Redis/RQ 集成测试 | 2026-07-15 基线 3 passed；本轮未重跑外部服务集成 |
| 前端 `tsc --noEmit && vite build` | 通过，Vite 8.1.5 转换 1666 modules |
| 浏览器布局验收 | 1274px 桌面与 384px 移动端无横向溢出；阶段卡片分别为双列/单列；控制台 0 warning/error |
| `uv lock --check` | 通过 |
| `uvx pip-audit` | 通过，未发现已知依赖漏洞 |
| `git diff --check` | 通过；仅 Windows LF/CRLF 提示 |
| `docker compose config --quiet` | 通过 |
| Docker image `procureops-copilot:hardening` | 2026-07-15 基线通过；本轮 Dockerfile 已加入前端多阶段构建，尚未在本机重建 |
| API Key/非占位 `OPENAI_API_KEY` 扫描 | 0 文件 |
| 前端第三方 CDN | 已移除，运行时 CSP 收紧为 self-only |

全量 pytest 中的 3 个 skip 是需要显式外部服务环境变量的集成测试。它们曾在 2026-07-15 的 PostgreSQL 16 + pgvector 与 Redis 7 测试库上通过；V2 数据迁移本轮已在 SQLite 完成升级、回滚、再次升级验证，合并前仍应由 CI 重跑 PostgreSQL 集成任务与容器构建。

## 业务与模型评测

| 评测 | 结果 |
| --- | --- |
| 100 例确定性业务契约回归 | BM25 100/100；Hybrid 100/100 |
| 20 例真实 `gpt-4o-mini` 分层回归 | 20/20；32/32 请求成功；0 失败；51,778 tokens |
| 新版 Agentic RAG 真实模型冒烟 | 采购 + 法务 2/2 完整运行；32/32 模型请求成功；0 失败/重试；38,516 tokens；总耗时 126.74s |
| 30 例人工留出检索 | 三管线 Hit@1 80%；Hit@5 100%（95% CI 88.65%–100%）；MRR 0.8944 |
| 自适应检索 | 与 Hybrid 指标相同；41.78ms vs 95.17ms，平均延迟降低约 56.1% |
| 本地 HTTP 并发 | 40/40 成功；10.47 RPS；p50 359.87ms；p95 540.71ms；p99 554.20ms |

## 结论边界

验证证明当前代码的 Plan-Act-Observe 条件图、版本化索引、并发保护、前端构建、SQLite 迁移与覆盖率门槛可运行。2026-07-27 的两场景冒烟已证明新版运行时会由真实 `gpt-4o-mini` 生成调查计划、逐轮选择工具、评估观察并生成结论；采购场景因主张支持率不足而诚实返回 `clarify`，法务场景完成验证并返回 `answer`。该冒烟只有两个精心构造的端到端场景，不能替代独立 Agentic 留出集，也不证明真实企业流量下的容量、SLO、开放世界准确率或完整安全合规；当前网关单次模型调用 p50 3.46s、p95 6.49s，总链路 126.74s，性能仍是明确待优化项。
