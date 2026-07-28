# ADR-0001：项目编排边界

- 状态：Accepted
- 日期：2026-07-27

## 背景

早期 Demo 由 `ProjectService` 同时承担项目读模型、角色脱敏、阶段默认任务、门禁判断、状态跳转、人工决策记录和 Agent 分析编排。功能可以运行，但任何人修改一个流程动作时都必须理解整个大文件，也无法从代码结构证明“模型不能直接推进审批”。

## 决策

保留 `ProjectService` 作为 API 兼容 Facade，但把确定性业务能力拆成四个明确模块：

| 模块 | 唯一职责 | 明确禁止 |
|---|---|---|
| `project_commands.py` | 创建、提交、审批、退回、取消、签署及人工决策记录 | 调用 LLM、生成模型决策 |
| `project_query.py` | 构建项目概要、Workspace、阶段上下文和角色脱敏读模型 | 作出审批或供应商选择 |
| `project_workflow.py` | 阶段默认任务/材料、门禁、阻塞项和状态变更 | 自定义新的阶段顺序 |
| `project_transitions.py` | 声明合法的 source/action/target/role 组合 | 访问数据库、调用 Agent |

阶段元数据继续由 `project_stages.py` 唯一维护。任何状态变更必须经过：

```text
Command
  → Workflow Gate
  → Transition Table
  → Stage Record
  → Query Read Model
```

Agent 只通过采购和法务分析入口产生证据、风险与建议。Agent 工具注册表没有 `ProjectCommandService`，因此模型输出不能直接提交、审批、选定供应商、签署或归档。

`cancel` 是当前阶段上的终止状态变更，不产生新的业务阶段，因此不进入阶段转移表；它仍需通过阶段角色动作表校验。

## 兼容策略

FastAPI 路由暂时继续依赖 `ProjectService`，避免一次重构同时修改全部接口和测试。Facade 内部显式组合 `commands`、`query` 和 `workflow`，旧公开方法只做委托。

旧项目可能缺少系统默认任务或材料。最初过渡方案曾由 `ProjectQueryService.get_project_detail` 在读取前补全；2026-07-28 起，兼容补全已迁入写路径和 Alembic 数据迁移，Query 不再提交任何数据。

## 结果

- 合法跳转可以作为纯函数单独测试。
- 角色正确但目标阶段错误的跳转也会被拒绝。
- 查询脱敏不再与 Agent 采购分析混在一起。
- 面试中可以用代码证明 Human-in-the-loop 边界，而不是只依赖口头描述。

## 后续

供应商材料 Agent 与法务审查适配已在 ADR-0002 中分别迁入 `ProcurementReviewService` 和 `LegalReviewService`。`ProjectService` 现在仅保留 API 兼容入口与依赖装配；新的确定性流程规则和 Agent 分析实现都不得写回 Facade。

2026-07-28 修订：兼容补全已迁入写路径和 Alembic 数据迁移，`ProjectQueryService` 现在保持只读；上文“查询前补全并提交”仅记录当时的过渡方案，不再是当前实现。
