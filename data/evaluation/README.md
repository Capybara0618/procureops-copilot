# RAG 评测数据

本目录保存可版本化、可复现的离线评测集。数据全部基于仓库内 16 份构造制度文档人工编写，不包含真实企业、供应商或合同数据。

## 当前版本

| 数据集 | 规模 | 领域 | 划分 | 主要用途 |
|---|---:|---|---|---|
| `retrieval_benchmark_v5.jsonl` | 180 | 采购 90 / 法务 90 | dev 140 / frozen_test 40 | graded relevance 的 Recall、MRR、nDCG 与延迟评测 |
| `agentic_rag_benchmark_v4.jsonl` | 90 | 采购 45 / 法务 45 | dev 70 / frozen_test 20 | 动作、工具、证据、重规划与真实模型路径契约 |

使用 `python scripts/build_rag_datasets.py` 可从人工维护的场景矩阵和上一版回归集确定性生成当前文件。构建脚本会校验总量、领域均衡、冻结集数量、ID/问题唯一性和证据来源。仓库同时保留 v3/v4 的中间数据和失败报告，以展示扩充语料后发现路由缺口、修复并换用新冻结集的过程。

## 字段语义

- `split`：`dev` 用于开发和失败分析；`frozen_test` 仅用于最终验收；
- `difficulty`：按事实是否完整、是否需要跨文档证据及是否包含复合风险，分为 `easy`、`medium`、`hard`；
- `source_basis`：编写该样本时依据的制度文档，不等于系统实际检索结果；
- `relevant_documents`：检索任务的 1–3 级人工相关性；
- `expectations`：Agent 任务的可执行验收契约，包括允许动作、必需/禁止工具、最低引用和证据文档组。

## 冻结策略

1. 先只运行 `dev`，允许根据失败样本修改检索、规划或提示词；
2. 代码和配置确定后，再运行 `frozen_test`；
3. 冻结集结果无论好坏均保存；不依据同版本冻结集失败继续调参后覆盖成绩；
4. 若必须根据冻结集修改系统，应发布新的数据集版本，并在报告中披露版本变化。

示例：

```powershell
uv run python scripts/evaluate_rag.py --suite retrieval --split dev ...
uv run python scripts/evaluate_rag.py --suite retrieval --split frozen_test ...
uv run python scripts/evaluate_rag.py --suite agentic --split frozen_test --real-model ...
```

## 诚实边界

- 当前知识库为 30 份构造制度（采购 16 / 法务 14），数据集由项目作者单人编写，未做双人标注一致性；
- 语料是面向作品集的构造制度，不代表真实企业分布；
- 冻结集是开发流程上的 held-out，不是第三方盲测；
- Agent 契约通过率衡量行为约束，不等于回答正确率、业务审批准确率或“零幻觉”；
- 当前规模适合项目级回归和架构对比，不足以支持生产泛化结论。
