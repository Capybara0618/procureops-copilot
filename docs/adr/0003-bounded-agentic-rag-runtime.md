# ADR-0003：有界 Agentic RAG 运行时

- 状态：Accepted
- 日期：2026-07-27

## 背景

旧运行时虽然具备问题分解、检索和证据重试，但采购与法务服务会预先传入工具顺序，工作流也按固定节点一次性执行。这能称为自适应 RAG，却不足以证明 Agent 会根据观察改变下一动作。

## 决策

删除外部 `tool_sequence`、`requested_tools`、旧工具别名和固定工具选择逻辑，将共享运行时改为有界的 `Plan → Act → Observe → Re-plan` 条件循环：

```text
Goal Analyzer
  -> Investigation Planner
  -> Action Selector
  -> Tool Executor
  -> Observation Evaluator
       -> Action Selector   (仍有待办)
       -> Plan Reviser      (出现证据缺口)
       -> Answer Composer   (计划已解决或预算耗尽)
  -> Citation Verifier
       -> Plan Reviser      (最多一次最终补证)
       -> END
```

调查计划由本次结构化事实和用户目标生成，每个调查项显式保存 `question`、`required_evidence`、`recommended_tool`、`query`、优先级、状态和尝试次数。每轮只选择并执行一个动作，观察结果必须单独评价为 `supported`、`missing` 或 `blocked`。

## 工具与领域

| 工具 | 采购 | 法务 | 副作用 |
|---|---:|---:|---|
| `inspect_supplier_profile` | 是 | 否 | 无 |
| `inspect_contract_changes` | 否 | 是 | 无 |
| `search_knowledge` | 是 | 是 | 无 |
| `compare_evidence` | 否 | 是 | 无 |

工具注册表同时声明输入/输出 Schema、领域、副作用、幂等性和人工审批要求。运行时拒绝未知工具、跨领域工具以及任何自动执行的有副作用工具。

## 预算与停止条件

- 模型最多生成 4 个初始调查项，总调查项预算为 6；
- 最多 10 次迭代和工具调用；
- 最多 5 轮检索；
- Top-K 有硬上限；
- 同一调查最多尝试 3 次；
- 最终引用校验最多创建一次补证调查；
- 达到预算、缺少输入材料或仍无直接证据时返回澄清/拒答，不继续无限循环。

## 两种运行模式

配置 OpenAI-compatible 模型后，调查规划、行动选择、计划修订和有证据约束的生成使用结构化模型输出。观察充分性由类型化工具输出、引用集合和检索支持分组成的确定性证据契约裁决：模型不能升级不存在的源事实，也不能推翻已完成的结构化事实并制造无效重试。无模型或模型失败时仍走同一状态图的确定性降级。Trace 分别记录 planning、selection、evaluation 和 generation 来源，不得把降级路径冒充成模型能力。

## 结果

- Agentic 能力可由动态计划、逐轮动作、观察和计划版本直接审计；
- 采购与法务共享运行时但拥有不同事实输入和工具空间；
- “工具执行成功”不再自动等于“调查已解决”；
- 固定审批状态机与不确定分析 Agent 继续隔离，模型不能改变项目状态；
- 代价是模型模式会增加规划调用和延迟，因此必须配合执行预算、缓存、评测和成本观测。
