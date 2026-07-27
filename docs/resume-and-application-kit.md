# 简历与投递材料

## 项目名称

**ProcureOps Copilot｜可审计采购与合同审查 Agentic RAG 平台**

项目链接填写 GitHub 仓库地址；演示链接只在录屏真实可访问后添加。

## 简历版本（推荐直接使用）

**ProcureOps Copilot｜个人项目｜Python / FastAPI / LangGraph / PostgreSQL / pgvector / Redis**

- 面向采购申请、供应商准入与合同红线审查，设计五角色业务状态机与 8 类节点 LangGraph `Plan-Act-Observe-Re-plan` Agent；基于本次项目事实动态生成调查项，逐轮选择只读工具并按观察充分性修订计划，以执行预算和 Human-in-the-loop 限制自治边界。
- 构建 BM25 + BGE + pgvector + RRF 自适应检索与角色级权限过滤；在 30 条独立人工标注留出集上取得 Hit@5 100%（95% CI 88.65%–100%）、MRR 0.8944，并在同指标下较全量 Hybrid 降低约 56.1% 平均检索延迟。
- 实现 OpenAI-compatible `gpt-4o-mini` 结构化输出、超时重试/并发限制/熔断及逐主张引用校验，识别引用越界、数字不一致和义务极性反转；升级前 20 例真实模型基线完成 32 次调用、0 失败并保存逐例 Trace/Token，新版多轮运行时不沿用该结果冒充当前准确率。
- 设计文档版本暂存—原子切换—失败回退机制，引用携带版本与权威等级；以乐观锁防止采购项目并发覆盖，并用 PostgreSQL/pgvector、Redis/RQ、Alembic、Vite、Docker 与 CI 完成交付。

注意：如果简历空间紧张，保留前三条；第四条可压缩到技术栈行。不要把“20 例回归 100%”改写成“模型准确率 100%”。

## BOSS/招聘软件项目简介（约 120 字）

独立实现面向企业采购与合同审查的可审计 Agentic RAG：五角色审批状态机 + 8 类节点 Plan-Act-Observe 条件循环，支持输入驱动调查规划、逐步工具选择、观察评估、缺口重规划、执行预算与完整 Trace。采用 FastAPI、PostgreSQL/pgvector、Redis/RQ 与 Docker；30 条独立留出检索集 Hit@5 100%，同指标下自适应路由较全量 Hybrid 降低约 56.1% 平均延迟。

## GitHub 仓库简介

中文：

> 面向采购与合同审查的可审计 RAG + Agent 平台：条件式工作流、持久化检查点、自适应检索、逐主张引用验证、Human-in-the-loop、可复现评测与 Trace。

English:

> Auditable Agentic RAG platform for procurement and contract review, featuring a bounded plan-act-observe loop, dynamic read-only tool selection, evidence-ledger-driven replanning, hybrid retrieval, human-in-the-loop decisions, and reproducible evaluation.

## 30 秒自我介绍中的项目段落

> 我最近重点做的是 ProcureOps Copilot，一个采购和合同审查场景的可审计 Agentic RAG 项目。我把五角色采购状态机和 8 类节点的 Plan-Act-Observe 条件循环结合：Agent 根据本次供应商或合同事实制定调查计划，每轮选择一个受控工具，并依据观察结果继续、修订或停止，同时由预算和人工审批限制自主性。系统有持久化检查点、版本化引用和独立留出评测；自适应检索在同等指标下比全量 Hybrid 降低约 56.1% 平均延迟。

## 2 分钟项目介绍

> 我选择采购与合同审查，是因为这个场景不仅要回答问题，还涉及角色权限、材料完整性、制度证据、合同版本和人工审批。普通 RAG Demo 很难说明结论为何可信。
>
> 架构上，我用 FastAPI 和 PostgreSQL 建业务状态机，五种角色推动申请、审批、供应商准入、法务审查到归档；不确定的分析交给 LangGraph Agent。它从实际供应商画像、材料缺口或合同风险生成带证据要求的调查项，每轮选择事实检查、知识检索或跨文档对比中的一个只读工具；观察评估器区分“调用成功”和“证据充分”，缺口才触发计划修订。最终审批始终由人完成，每次运行记录计划、观察、节点来源、耗时、预算、工具输入输出、Token 和引用。
>
> 为了验证质量，我把业务契约回归与独立检索留出集分开。100 例合成业务 Case 用来防回归，不冒充泛化准确率；30 条人工标注 Query 单独版本化并报告置信区间。留出集上 BM25、Hybrid 和 Adaptive 都是 Hit@5 100%、MRR 0.8944，但 Hybrid 平均 95.17ms，Adaptive 41.78ms，因此我最终按查询置信度路由，而不是所有请求都堆语义检索。
>
> 工程上还有 Redis/RQ 异步索引、Alembic、Docker Compose、CodeQL、限流、熔断和覆盖率门槛，并保存了 40 请求并发基准。它仍是可复现作品集系统，不宣称已经经历真实企业流量；生产化下一步是 OIDC、多租户隔离、对象存储/恶意文件扫描和 OpenTelemetry/SLO。

## 给招聘方的开场消息

> 您好，我在寻找 Agent 开发实习。近期独立完成了一个采购/合同审查场景的可审计 Agentic RAG 项目：不是单纯文档问答，而是包含五角色流程、Plan-Act-Observe 条件循环、动态只读工具选择、观察驱动重规划、引用验证、Trace、真实模型回归与检索消融。我比较关注 Agent 自主性与确定性业务边界、评测可复现性和工程可靠性。项目仓库：`<GitHub URL>`。如果岗位方向匹配，希望有机会进一步交流。

## 针对 JD 的三种强调方式

### 偏 Agent / LangGraph

把第一条放最前，重点讲条件循环、决策来源、工具白名单、观察驱动重规划和 Human-in-the-loop。准备回答“为什么这不是普通 Workflow”。

### 偏 RAG / 搜索

把第二条放最前，展示难检索 CSV，重点讲 lexical/semantic 互补、RRF、权限前置过滤、Chunk metadata 和 Hit@K/MRR/延迟。

### 偏 LLM 应用工程

把第三、四条放最前，重点讲结构化输出、失败降级、并发/重试/熔断、Token 观测、异步任务、迁移和 CI。

## 不能写进简历的表述

- “生产级平台”：没有真实组织接入、线上流量和 SLO 证据。
- “消除幻觉”或“零幻觉”：引用校验只能降低风险，不能证明事实完全正确。
- “准确率 100%”：20 例业务回归是固定契约测试，不是开放世界准确率。
- “百万级知识库”或“高并发”：当前只有 40 请求、并发 4 的本地基准，不足以声称高并发。
- “独创算法”：BM25、Embedding、RRF 和 LangGraph 都是工程组合，亮点在边界设计、可审计性与评测闭环。

## 投递顺序

1. 轮换开发期间使用过的 API Key，完成仓库密钥扫描。
2. 将当前验证分支合并到公开主分支并打 `v1.0.0-portfolio` 标签。
3. 录制 3–5 分钟演示，置顶仓库并补 GitHub 个人主页简介。
4. 使用本页推荐版本更新一页简历，项目经历控制在 4 条以内。
5. 优先投递 Agent/RAG/LLM 应用开发实习，每个 JD 只调整 bullet 顺序和开场消息，不虚构新指标。
6. 建立投递表，记录公司、JD、日期、进度、面试问题和需要补强的知识点，每 10 次投递复盘一次。
