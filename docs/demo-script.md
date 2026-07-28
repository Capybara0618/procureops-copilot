# 5 分钟演示脚本

## 演示目标

五分钟只证明四件事：

1. 这是采购与法务的完整业务系统，不是聊天壳。
2. Agent 的调查项来自本次输入，而不是固定问题清单。
3. 证据不足会绑定具体调查项修订，所有过程可在 Trace 中回放。
4. 项目结论有可复核实验和明确边界。

## 演示前准备

```bash
cp .env.example .env
# 设置强 POSTGRES_PASSWORD；本地演示设置 DEMO_MODE=true。
docker compose up --build
```

准备两个浏览器窗口：

- 普通业务/采购/法务角色：`http://localhost:8000/app/`
- 管理员 Trace：同一地址，以 `admin` 登录。

如果不调用外部模型，保持 Key 为空并主动说明 Trace 会显示 `deterministic_fallback`。如果调用兼容模型，先确认模型名、Base URL 和 Key 只存在本地环境变量。

## 0:00–0:35：一句话与边界

推荐话术：

> 这是一个面向供应商准入和合同审查的可审计 Agentic RAG。确定性状态机负责角色、材料 Gate 和最终业务动作；Agent 根据当前供应商事实或合同差异动态规划只读调查、寻找制度证据，并在具体证据缺口后定向修订。

打开项目列表，指出六阶段：

```text
业务草稿 → 经理审批 → 采购寻源 → 法务审查 → 签署 → 完成
```

强调 Agent 不能审批、选商或代替法务签字。

## 0:35–1:30：采购组合场景

可使用这段输入：

> 一个付费 AI 客服 POC 准备读取脱敏员工问答并调用测试 API，供应商却未说明基础模型、日志删除和数据保存位置；采购应补哪些审查并停在哪个边界？

展示：

- 创建项目只需要 5 个字段。
- 经理通过后进入采购阶段。
- 添加供应商和缺失材料。
- 资料 Gate 阻止在关键材料缺失时直接推进。
- Agent 不是执行“固定供应商能否通过”一个问题，而是从当前事实形成 AI 服务、数据处理和系统接入等独立 Investigation。
- 回答中的每个风险都能点回制度标题、版本和片段。

推荐追问：

> 如果把“AI 客服”改成两万元考勤 SaaS，并新增 SSO 与员工打卡记录，调查计划会变成小额路径、系统接入和数据处理，而不是继续跑 AI 专项。

## 1:30–2:35：Agent Trace

管理员打开刚才运行的 Trace，按顺序解释：

1. `goal_analyzer`：识别目标和输入边界。
2. `investigation_planner`：展示本次实际生成的调查项。
3. `action_selector`：每轮只选一个白名单工具。
4. `tool_executor`：展示 `investigation_id`、query、top-k 和路由策略。
5. `observation_evaluator`：工具成功后仍按 Evidence Contract 判 `supported/missing/blocked`。
6. `plan_reviser`：只在目标证据不足时出现，并记录 revision reason 和 query change。
7. `answer_composer` 与 `citation_verifier`：展示逐主张引用校验。

重点展示检索 debug：

- `bm25_candidate_count`
- `semantic_candidate_count`
- `selected_strategy`
- `strategy_decision.reason`
- `score_breakdown`
- `knowledge_fingerprint`

不要把每个 Case 都有多轮说成优点。单主题明确查询应一轮结束；只有组合主题或证据缺口才值得增加轮次。

## 2:35–3:30：法务组合审查

可使用这段输入：

> 生成式 AI 合同允许供应商拿客户提示词训练通用模型，把输出侵权全部甩给客户，并让知识产权侵权也受三个月服务费责任上限约束；应如何成套修改？

展示：

- 合同差异检查工具读取当前 Redline。
- Planner 拆出 AI 数据使用、知识产权和责任上限三个政策主题。
- 三个检索批次分别绑定自己的 Investigation。
- `compare_evidence` 优先选择各调查项明确指向且真实检索到的制度文档。
- 最终法务 Review 保存输入 fingerprint 和知识 fingerprint；合同或知识版本改变后旧结论自动失效。

## 3:30–4:25：为什么 Agentic 有用

打开 `artifacts/evaluation/agentic_rag_v4_sealed_formal/*.md`，只讲三组数字：

- 自然场景证据完整 Case：Agentic `100%`，single-pass Adaptive `87.5%`。
- 自然场景 win/tie/loss：`2/14/0`，说明不是为了多跑而牺牲证据。
- 8/8 受控缺口完成“同一调查项定向修订 → 查询变化 → Hybrid + semantic candidates → Missing 变 Supported”。

接着主动展示唯一失败：

> 正式 Agentic 对照评测是 23/24。失败 Case 的证据已检索完整，但比较工具 6 文档截断漏掉一份保密附件。我保留正式报告，在邻近逻辑快照后修复选择策略并加了回归测试，没有重跑成 24/24。

这比回避失败更能证明评测真的参与了工程决策。

## 4:25–5:00：RAG 成本取舍与工程化

打开检索策略对照报告：

- BM25：Recall@5 `0.8431`，平均 `24.21ms`。
- Hybrid：`0.8375`，平均 `155.82ms`。
- Adaptive：`0.8431`，平均 `92.49ms`，只在 35% 查询调用语义检索。
- Adaptive 相对全量 Hybrid 平均延迟降低 `40.64%`。

主动说明非劣检验 CI 下界 `-2.22pp` 略低于 `-2pp`，所以只写点估计持平，不声称统计证明。

最后扫过：

- PostgreSQL/pgvector + Redis/RQ
- Alembic 往返迁移
- 83.48% coverage
- 221 单元/服务测试 + 3 集成测试
- CI、CodeQL、Dependabot

## 演示失败时

按以下顺序降级：

1. UI 不可用：直接用 OpenAPI 调 `/auth/login`、`/projects`、`/chat/query` 和 `/trace/{id}`。
2. 外部模型不可用：清空 Key，使用 deterministic fallback，并展示真实运行模式字段。
3. BGE 下载不可用：只做产品演示，不重跑正式评测；正式检索与 Agentic 评测已固定模型 revision 和原始报告。
4. Docker 镜像源不可用：用本地 `uvicorn + npm build`，说明 CI 会执行容器构建。
5. 时间不足：只演示一个采购组合 Case、一个 Trace 和两张正式结果表。

不要为了现场效果临时修改数据集、关掉证据检查或隐藏失败报告。
