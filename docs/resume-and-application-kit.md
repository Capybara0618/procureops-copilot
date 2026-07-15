# 简历与投递材料

## 项目名称

**ProcureOps Copilot｜可审计采购与合同审查 RAG + Agent 平台**

项目链接填写 GitHub 仓库地址；演示链接只在录屏真实可访问后添加。

## 简历版本（推荐直接使用）

**ProcureOps Copilot｜个人项目｜Python / FastAPI / LangGraph / PostgreSQL / pgvector / Redis**

- 面向采购申请、供应商准入与合同红线审查，设计五角色业务状态机与 7 节点条件式 LangGraph Agent；实现证据不足回环、PostgreSQL 持久化 Checkpoint、只读工具白名单和 Human-in-the-loop 审批边界。
- 构建 BM25 + BGE + pgvector + RRF 自适应检索与角色级权限过滤；在 30 条独立人工标注留出集上取得 Hit@5 100%（95% CI 88.65%–100%）、MRR 0.8944，并在同指标下较全量 Hybrid 降低约 56.1% 平均检索延迟。
- 实现 OpenAI-compatible `gpt-4o-mini` 结构化输出、超时重试/并发限制/熔断及逐主张引用校验，识别引用越界、数字不一致和义务极性反转；20 例历史真实模型回归完成 32 次调用、0 失败并保存逐例 Trace/Token。
- 以 PostgreSQL/pgvector、Redis/RQ、Alembic、Docker Compose、CodeQL 和 GitHub Actions 完成交付；88 个测试通过、覆盖率 81.26%，本地 40 请求并发基准成功率 100%、p95 540.71ms。

注意：如果简历空间紧张，保留前三条；第四条可压缩到技术栈行。不要把“20 例回归 100%”改写成“模型准确率 100%”。

## BOSS/招聘软件项目简介（约 120 字）

独立实现面向企业采购与合同审查的可审计 RAG + Agent 平台：五角色确定性审批状态机 + 7 节点条件式 Agent，支持持久化检查点、自适应混合检索、逐主张引用校验和完整 Trace。采用 FastAPI、LangGraph、PostgreSQL/pgvector、Redis/RQ 与 Docker；30 条独立留出检索集 Hit@5 100%，同指标下自适应路由较全量 Hybrid 降低约 56.1% 平均延迟。

## GitHub 仓库简介

中文：

> 面向采购与合同审查的可审计 RAG + Agent 平台：条件式工作流、持久化检查点、自适应检索、逐主张引用验证、Human-in-the-loop、可复现评测与 Trace。

English:

> Auditable RAG + Agent platform for procurement and contract review, featuring a constrained 7-node workflow, hybrid retrieval, citation validation, human-in-the-loop decisions, durable background jobs, and reproducible evaluation.

## 30 秒自我介绍中的项目段落

> 我最近重点做的是 ProcureOps Copilot，一个采购和合同审查场景的可审计 RAG + Agent 项目。我把五角色采购状态机和 7 节点条件图结合：流程与最终决策由规则和人控制，Agent 负责路由、受控工具、证据重试和引用式生成。系统有 PostgreSQL 持久化检查点、逐主张引用校验和独立留出评测；自适应检索在同等指标下比全量 Hybrid 降低约 56.1% 平均延迟，所以我能具体解释质量、成本和失败边界。

## 2 分钟项目介绍

> 我选择采购与合同审查，是因为这个场景不仅要回答问题，还涉及角色权限、材料完整性、制度证据、合同版本和人工审批。普通 RAG Demo 很难说明结论为何可信。
>
> 架构上，我用 FastAPI 和 PostgreSQL 建业务状态机，五种角色推动申请、审批、供应商准入、法务审查到归档；不确定的分析交给 7 节点 LangGraph Agent，依次做路由、检索规划、工具选择、BM25 与 pgvector 混合召回、RRF 融合、带引用生成和引用验证。证据不够时只允许扩大召回重试一次，最终审批始终由人完成。每次运行记录节点来源、耗时、工具输入输出、Token 和引用，所以不是黑盒。
>
> 为了验证质量，我把业务契约回归与独立检索留出集分开。100 例合成业务 Case 用来防回归，不冒充泛化准确率；30 条人工标注 Query 单独版本化并报告置信区间。留出集上 BM25、Hybrid 和 Adaptive 都是 Hit@5 100%、MRR 0.8944，但 Hybrid 平均 95.17ms，Adaptive 41.78ms，因此我最终按查询置信度路由，而不是所有请求都堆语义检索。
>
> 工程上还有 Redis/RQ 异步索引、Alembic、Docker Compose、CodeQL、限流、熔断和覆盖率门槛。88 个测试通过，覆盖率 81.26%，并保存了 40 请求并发基准。它仍是可复现作品集系统，不宣称已经经历真实企业流量；生产化下一步是 OIDC、多租户隔离、对象存储/恶意文件扫描和 OpenTelemetry/SLO。

## 给招聘方的开场消息

> 您好，我在寻找 Agent 开发实习。近期独立完成了一个采购/合同审查场景的可审计 RAG + Agent 项目：不是单纯文档问答，而是包含五角色流程、7 节点受约束 Agent、混合检索、引用验证、Trace、真实模型回归与检索消融。我比较关注 Agent 自主性与确定性业务边界、评测可复现性和工程可靠性。项目仓库：`<GitHub URL>`。如果岗位方向匹配，希望有机会进一步交流。

## 针对 JD 的三种强调方式

### 偏 Agent / LangGraph

把第一条放最前，重点讲状态图、路由来源、工具白名单、证据重试和 Human-in-the-loop。准备回答“为什么这不是普通 Workflow”。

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
