# 公开投递检查清单

## 仓库内容

- [ ] README 首屏在 30 秒内说清业务问题、Agent 边界、架构与可复现证据。
- [ ] `LICENSE`、`.env.example`、Dockerfile、Compose、Alembic 和 CI 均存在。
- [ ] 只保留最终评测产物；临时数据库、上传文件、缓存、日志和 Smoke 中间目录不提交。
- [ ] 仓库中没有 API Key、数据库密码、真实公司材料、个人邮箱或访问 Token。
- [ ] 所有简历数字都能在测试日志或 `artifacts/evaluation` 中定位。

## 发布前验证

```powershell
uv sync --extra dev --extra ml
uv run ruff check app tests scripts
uv run pytest --cov=app --cov-report=term-missing --cov-fail-under=80 -q
docker compose config --quiet
docker build -t procureops-copilot:verify .
```

另外执行 PostgreSQL/pgvector + Redis/RQ 集成测试、Alembic upgrade/downgrade/upgrade 往返、前端 JavaScript 语法检查和密钥扫描。评测时记录 Git commit、模型名、Embedding 模型、Case 数、数据版本、Token、失败数和延迟。

## GitHub 仓库设置

- [ ] 仓库描述：`Auditable RAG + Agent platform for procurement and contract review`。
- [ ] Topics：`rag`、`agent`、`langgraph`、`fastapi`、`pgvector`、`redis`、`llm-evaluation`。
- [ ] README 添加 3–5 分钟演示视频链接或 GIF；如果暂时没有视频，不放空链接。
- [ ] 创建 `v1.0.0-portfolio` Release，并附测试与评测摘要。
- [ ] 将项目置顶；个人主页简介与求职方向保持一致。

## 简历与投递

- [ ] 项目名统一写作 `ProcureOps Copilot`，不要同时使用多个旧名称。
- [ ] 每条项目经历采用“解决的问题 + 技术决策 + 可验证结果”。
- [ ] 不写“生产级”“零幻觉”“100% 准确”等无法证明的表述。
- [ ] 简历只保留 3–4 条最强 bullet，详细取舍放在 GitHub 和面试中。
- [ ] 投递前轮换开发期间使用过的 API Key，并删除本地终端/录屏中的泄露画面。

## 仍需企业化的边界

- OIDC/SSO、密钥托管、租户级隔离与数据库行级策略。
- 对象存储、病毒扫描、恶意文档隔离与异步 OCR 资源池。
- OpenTelemetry/集中日志、告警、SLO、容量压测与灾难恢复。
- 更大规模的人工标注集、对抗性 Prompt Injection 集和线上反馈闭环。
