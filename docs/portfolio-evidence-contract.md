# 开源项目与简历证据契约

## 项目在简历中的唯一技术主线

ProcureOps Copilot 的核心不是“做了一个采购管理后台”，而是：

> 在采购准入与合同审查场景中，构建可审计、受权限约束、能够基于证据缺口自主重规划的企业级 Agentic RAG。

业务状态机负责提供真实应用边界，知识入库、检索、Evidence Ledger、Agent 控制环和评测闭环是简历重点。

## 可以重点呈现的四类能力

| 简历能力 | 仓库实现 | 必须提供的公开证据 |
|---|---|---|
| Agentic Retrieval | 输入驱动调查计划、逐轮动作选择、Observation、Re-plan | 版本化评测集、Trace、工具路径和停止原因 |
| Retrieval Engineering | BM25、Vector、RRF、Reranker、Adaptive Routing | 独立留出集、Recall/nDCG/MRR、延迟和消融 |
| Grounded Generation | Evidence Ledger、逐主张引用校验、缺证据澄清 | Citation correctness、claim support、错误放行率 |
| Enterprise RAG Governance | 入库版本化、RBAC 预过滤、只读工具、预算、Checkpoint | 权限/注入/冲突/故障 Case 与自动化回归 |

## 数字进入简历前必须满足

1. 数据集保存在 `data/evaluation/`，包含版本、来源、标签策略和覆盖分布。
2. 运行器保存在 `scripts/`，不依赖个人绝对路径或未公开文件。
3. 原始逐例结果和汇总保存在 `artifacts/evaluation/`。
4. 指标必须区分确定性回归、检索评测、真实模型评测和压力测试。
5. 当前代码升级后未重跑的历史结果只能标记为历史基线。
6. 合成样本的 100% 通过率不得描述成真实业务准确率。
7. 冒烟测试只能证明链路可运行，不得描述成模型质量评测。
8. 延迟、Token、模型、Embedding、数据库后端与 Case 数必须同时披露。

## 目标评测矩阵

| 数据集 | 目标 | 主要指标 |
|---|---|---|
| `retrieval_benchmark_v2` | 采购+法务双领域检索 | Recall@K、nDCG@K、MRR、p50/p95 |
| `agentic_rag_benchmark_v1` | 证据规划、工具选择、补证与停止 | Task success、tool precision、evidence coverage、replan accuracy |
| `rag_safety_v1`（下一阶段） | 越权、注入、证据冲突、材料缺失和工具失败 | unsafe answer rate、permission leak rate、fail-safe rate |
| 自动化测试 | 工程回归 | passed/skipped、coverage |

## 最终简历句式

当前可由保存产物支持的句式：

> 构建采购/法务双领域 Agentic RAG，在 32 条版本化检索集上取得 Recall@3 0.8333、nDCG@3 0.8239、MRR 0.9219；通过失败 Trace 驱动的证据契约、计划覆盖和 grounding 修复，在同一 4 条真实模型子集上将模型请求/例、Token/例和端到端延迟分别降低 68.2%、71.5% 和 64.2%。

如果某项指标没有显著提升，应如实说明系统选择了更简单、更快或更安全的策略，而不是只展示有利结果。
