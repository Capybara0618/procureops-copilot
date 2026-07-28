# 公开发布检查清单

## 代码与仓库

- [ ] `git status` 只包含本次预期修改。
- [ ] README 首屏能在 30 秒内说明业务问题、Agent 边界和两个核心结果。
- [ ] 公开文档不再把旧 V5、旧 19/20 模型实验作为当前结论，也不引用已删除目录。
- [ ] `artifacts/evaluation` 只保留 V7、V3 failure discovery、V4 formal。
- [ ] Sealed Manifest 引用的 development datasets 全部进入 Git。
- [ ] `LICENSE`、`.env.example`、Dockerfile、Compose、Alembic、CI、CodeQL、Dependabot 完整。
- [ ] 仓库中没有真实 API Key、密码、Token、个人材料或企业数据。

## 自动验证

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

- [ ] PostgreSQL/pgvector/Redis/RQ integration：3/3。
- [ ] Alembic 隔离库 `head → 20260727_0002 → head`。
- [ ] `alembic check` 无新 upgrade。
- [ ] `docker compose config --quiet`。
- [ ] Docker image 在本机或 GitHub CI 至少一处真实构建成功。
- [ ] OpenAPI 登录、项目主链、Agent query、Trace 和前端至少完成一次 smoke。

## 评测证据

- [ ] V7 Dataset、Manifest、Corpus、源码哈希可校验。
- [ ] V7 只写 Top-5：BM25、Hybrid、Adaptive 三组当前数字。
- [ ] Adaptive 只写点估计持平与相对 Hybrid 延迟 -40.64%，不写非劣通过。
- [ ] V3 12/24 失败报告继续保留。
- [ ] V4 写 23/24，不回写成 24/24。
- [ ] 自然场景和 controlled recovery 分开报告。
- [ ] V4 标明 deterministic fallback、0 model requests。
- [ ] post-seal compare fix 指向 commit `6fee827` 后的回归测试。

## GitHub

- [ ] 仓库名统一为 `procureops-copilot`。
- [ ] Description：`Auditable Agentic RAG for procurement onboarding and contract review`。
- [ ] Topics：`agentic-rag`、`langgraph`、`fastapi`、`pgvector`、`redis`、`llm-evaluation`。
- [ ] 默认分支 CI 与 CodeQL 为绿色。
- [ ] PR 描述包含架构变化、正式实验、验证结果和已知边界。
- [ ] Release 只引用当前 canonical artifacts。
- [ ] 项目置顶；不保留旧名称和失效链接。

## 简历

- [ ] 项目名称、技术栈与 GitHub 一致。
- [ ] 只保留 4 条：Agent loop、Evidence/Trace、Adaptive Retrieval、工程验证。
- [ ] 每个数字都能定位到当前报告。
- [ ] 不写“生产级”“零幻觉”“大规模”“真实企业准确率”。
- [ ] 面试前能解释 23/24 失败、V3 失败和非劣检验未通过。
- [ ] 所有曾在聊天、终端或录屏中暴露的 Key 已轮换。

## 尚未企业化

- OIDC/SSO 与组织级多租户。
- 对象存储、病毒扫描和恶意文档隔离。
- Transactional Outbox 与队列补偿告警。
- OpenTelemetry、集中日志、SLO 和容量/灾备演练。
- 领域专家标注的真实脱敏集与真实模型多次重复评测。
