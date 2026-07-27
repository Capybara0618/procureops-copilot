# 发布验证报告

最新验证日期：2026-07-27（Asia/Shanghai）

## 代码质量与测试

| 检查 | 结果 |
| --- | --- |
| `ruff check app tests scripts` | 通过 |
| `ruff check app tests scripts migrations` | 通过 |
| `ruff format --check app tests scripts migrations` | 通过 |
| 全量 pytest + coverage gate | 153 passed，3 skipped，82.52% coverage（门槛 80%） |
| 精简字段契约 | OpenAPI 创建模型固定为 5 个字段；概要响应与 Workspace 集合自动化隔离 |
| 六阶段边界契约 | 公开阶段顺序、负责人、Agent/人工职责、角色动作和遗留阶段隔离均有自动化覆盖 |
| 状态机架构契约 | 12 条合法跳转逐条覆盖；非法动作、错误目标、错误角色和 Agent→Command 依赖均自动拒绝；Facade 不再继承 Agent 分析 Mixin |
| Agentic RAG 回归 | 输入驱动规划、主题/工具覆盖、逐步动作切换、领域隔离、blocked 证据互斥计数、跨语言语义证据、越界调查过滤、缺口护栏和预算停止均有自动化覆盖 |
| 文档版本与并发回归 | 原子版本切换、失败回退、同名上传隔离、项目乐观锁均通过 |
| SQLite Alembic upgrade → downgrade → upgrade | 通过，当前 revision `20260727_0002` |
| PostgreSQL/pgvector + Redis/RQ 集成测试 | 本轮全新数据库 3/3 passed，覆盖 vector(512)/HNSW、Redis 检索缓存和独立 RQ Worker |
| 前端 `tsc --noEmit && vite build` | 通过，Vite 8.1.5 转换 1666 modules |
| 浏览器布局验收 | 1274px 桌面与 384px 移动端无横向溢出；阶段卡片分别为双列/单列；控制台 0 warning/error |
| `uv lock --check` | 通过 |
| `uvx pip-audit` | 通过，未发现已知依赖漏洞 |
| `git diff --check` | 通过；仅 Windows LF/CRLF 提示 |
| `docker compose config --quiet` | 通过 |
| Docker image `procureops-copilot:hardening` | 2026-07-15 基线通过；本轮 Dockerfile 已加入前端多阶段构建，尚未在本机重建 |
| API Key/非占位 `OPENAI_API_KEY` 扫描 | 0 文件 |
| 前端第三方 CDN | 已移除，运行时 CSP 收紧为 self-only |

全量 pytest 中的 3 个 skip 是默认不连接外部服务的集成测试；本轮随后显式配置 PostgreSQL 16 + pgvector 与 Redis 7，在全新数据库上单独执行并 3/3 通过。V2 数据迁移也在 SQLite 完成 upgrade → downgrade → upgrade 往返。容器镜像本轮未重建，CI 仍应重跑容器构建。

## 业务与模型评测

| 评测 | 结果 |
| --- | --- |
| 32 条双领域检索 Top-3 | Adaptive Recall@3 0.8333、nDCG@3 0.8239、MRR 0.9219、平均 16.17ms |
| Adaptive vs 全量 Hybrid | 平均延迟 44.14ms → 16.17ms（-63.4%），三项质量指标均未下降 |
| 12 条真实 `gpt-4o-mini` Agent 契约 | 12/12；模型规划/工具决策路径 12/12；65 请求；81,889 tokens；P50/P95 22.86s/46.37s |
| Agent 生成来源 | 7 model、4 source-context guardrail、1 deterministic grounding fallback |
| 同一 4 条失败子集优化 | 2/4 → 4/4；请求/例 -68.2%；Token/例 -71.5%；平均延迟 -64.2% |
| 12 条确定性 Agent 契约 | 12/12；0 模型请求；仅作为边界回归 |
| 100 例确定性业务契约回归 | BM25 100/100；Hybrid 100/100 |
| 本地 HTTP 并发 | 40/40 成功；10.47 RPS；p50 359.87ms；p95 540.71ms；p99 554.20ms |

## 结论边界

验证证明当前代码的 Plan-Act-Observe 条件图、确定性证据契约、版本化索引、并发保护、前端构建、SQLite/PostgreSQL 迁移与覆盖率门槛可运行。最终 12 条真实模型 Agent 契约均通过动作、工具和证据检查，但集合为单人编写的小规模作品集数据；12/12 不能证明真实企业流量下的开放世界准确率、容量、SLO 或完整安全合规。P95 46.37s 仍受串行多轮模型调用和中转网关尾延迟影响，是明确待优化项。
