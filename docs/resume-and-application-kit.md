# 简历与投递材料

## 项目名称

**ProcureOps Copilot｜可审计采购与合同审查 Agentic RAG 平台**

项目链接填写 GitHub 仓库地址；演示链接只在录屏真实可访问后添加。

## 简历版本（推荐直接使用）

**ProcureOps Copilot｜个人项目｜Python / FastAPI / LangGraph / PostgreSQL / pgvector / Redis**

- 面向供应商准入与合同红线审查，设计五角色状态机与 8 类节点 LangGraph `Plan-Act-Observe-Re-plan` Agent；模型按项目事实生成调查计划并逐轮选择只读工具，Evidence Ledger、执行预算、角色白名单和 Human-in-the-loop 约束自治边界。
- 构建 30 份采购/法务制度语料与版本化入库链路，支持 Markdown、CSV、PDF/OCR、DOCX 和受控网页解析；通过标题保留切分、SHA-256 去重、文档原子版本切换和检索前角色过滤保证引用可追溯与权限隔离。
- 实现 BM25 + BGE/pgvector + RRF 自适应检索，建立 180 条分层检索样本；最终 40 条冻结集上 Adaptive 取得 nDCG@3 0.7305、MRR 0.8542，平均 39.06ms，较全量 Hybrid 降低 71.4% 延迟，并公开 Recall@3 下降 2.91pp 与 bootstrap 95% CI。
- 建立 90 条动作/工具/证据 Agent 契约；最终 20 条真实 `gpt-4o-mini` 冻结集通过 19/20（Wilson 95% CI 76.39%–99.11%），模型规划与工具决策路径 20/20，保存 120 次请求、159,337 Tokens、P50/P95 及失败 Trace；早期 4 条失败子集优化后模型请求/例、Token/例和延迟分别降低 68.2%、71.5%、64.2%。

注意：如果简历空间紧张，保留第一、三、四条。`19/20` 必须写成“小规模版本化契约通过”，不能改写为“模型准确率 95%”。

## BOSS/招聘软件项目简介（约 120 字）

独立实现采购与合同审查 Agentic RAG：五角色状态机 + 8 类节点 Plan-Act-Observe 条件循环，支持动态只读工具、Evidence Ledger、缺口护栏与完整 Trace。基于 30 份制度构建 180 条检索样本、90 条 Agent 契约；最终 20 条真实模型冻结集通过 19 条，Adaptive 较全量 Hybrid 降低 71.4% 平均检索延迟。

## GitHub 仓库简介

中文：

> 面向采购与合同审查的可审计 RAG + Agent 平台：条件式工作流、持久化检查点、自适应检索、逐主张引用验证、Human-in-the-loop、可复现评测与 Trace。

English:

> Auditable Agentic RAG platform for procurement and contract review, featuring a bounded plan-act-observe loop, dynamic read-only tool selection, evidence-ledger-driven replanning, hybrid retrieval, human-in-the-loop decisions, and reproducible evaluation.

## 30 秒自我介绍中的项目段落

> 我最近重点做的是 ProcureOps Copilot，一个采购和合同审查场景的可审计 Agentic RAG 项目。我把五角色采购状态机和 8 类节点的 Plan-Act-Observe 条件循环结合：Agent 根据供应商或合同事实制定调查计划，每轮选择受控只读工具，并依据观察结果继续、修订或停止，同时由执行预算和人工审批限制自主性。项目有 30 份制度、180 条检索样本和 90 条 Agent 契约；最终真实模型冻结集通过 19/20，且保留唯一失败 Trace。

## 2 分钟项目介绍

> 我选择采购与合同审查，是因为这个场景不仅要回答问题，还涉及角色权限、材料完整性、制度证据、合同版本和人工审批。普通 RAG Demo 很难说明结论为何可信。
>
> 架构上，我用 FastAPI 和 PostgreSQL 建业务状态机，五种角色推动申请、审批、供应商准入、法务审查到归档；不确定的分析交给 LangGraph Agent。它从实际供应商画像、材料缺口或合同风险生成带证据要求的调查项，每轮选择事实检查、知识检索或跨文档对比中的一个只读工具；观察评估器区分“调用成功”和“证据充分”，缺口才触发计划修订。最终审批始终由人完成，每次运行记录计划、观察、节点来源、耗时、预算、工具输入输出、Token 和引用。
>
> 为了验证质量，我把检索与 Agent 端到端行为分开。180 条检索样本中保留 40 条最终冻结题，用 Recall@3、nDCG@3、MRR、95% CI 和延迟比较 BM25、全量 Hybrid 与 Adaptive；90 条 Agent 契约中保留 20 条真实模型冻结场景，检查动作、必需/禁用工具、证据组和模型控制路径。Adaptive 的 MRR 为 0.8542，平均 39.06ms，比全量 Hybrid 低 71.4%，但 Recall 少 2.91pp；真实模型通过 19/20，唯一失败是漏调跨文档比较工具并漏引 DPA 基线，我没有补跑覆盖它。
>
> 最有价值的一次迭代来自失败 Trace：首轮 4 条真实模型任务只有 2 条通过且平均调用 16.5 次模型。我修复证据账本重复计数、越界任务、跨语言支持和无效重检索后，同一子集达到 4/4，模型请求、Token 和延迟分别降低 68.2%、71.5% 和 64.2%。这不是单变量算法实验，但能完整展示如何用数据定位和修复 Agent 系统。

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
- “模型准确率 95%”：19/20 与 100 例业务回归都是固定契约测试，不是开放世界准确率。
- “百万级知识库”或“高并发”：当前只有 40 请求、并发 4 的本地基准，不足以声称高并发。
- “独创算法”：BM25、Embedding、RRF 和 LangGraph 都是工程组合，亮点在边界设计、可审计性与评测闭环。

## 投递顺序

1. 轮换开发期间使用过的 API Key，完成仓库密钥扫描。
2. 将当前验证分支合并到公开主分支并打 `v1.0.0-portfolio` 标签。
3. 录制 3–5 分钟演示，置顶仓库并补 GitHub 个人主页简介。
4. 使用本页推荐版本更新一页简历，项目经历控制在 4 条以内。
5. 优先投递 Agent/RAG/LLM 应用开发实习，每个 JD 只调整 bullet 顺序和开场消息，不虚构新指标。
6. 建立投递表，记录公司、JD、日期、进度、面试问题和需要补强的知识点，每 10 次投递复盘一次。
