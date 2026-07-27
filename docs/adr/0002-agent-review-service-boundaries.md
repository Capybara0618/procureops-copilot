# ADR-0002：Agent 审查服务边界

- 状态：Accepted
- 日期：2026-07-27

## 背景

ADR-0001 已将确定性的命令、查询、工作流和状态转移从 `ProjectService` 拆出，但 Facade 仍继承采购与法务分析 Mixin。采购材料解析、供应商准入、合同红线审查、风险落库和工作区附件因此共享大量隐式方法，修改任意 Agent 流程都可能破坏另一条流程。

## 决策

`ProjectService` 只保留 API 兼容入口与依赖装配，不再继承分析 Mixin。Agent 与工作区能力按业务边界拆为：

| 模块 | 职责 | 不负责 |
|---|---|---|
| `project_procurement_service.py` | 供应商材料解析、准入门禁、采购 Agent 调用、评估落库与选商 | 法务合同审查、项目通用查询 |
| `project_legal_service.py` | 合同材料门禁、双合同差异比较、法务 Agent 调用与结构化审查 | 采购材料提取、供应商选择 |
| `project_workspace.py` | 任务、附件、合同预览、时间线与风险读取 | Agent 推理、项目状态转移 |
| `project_review_support.py` | 风险、证据、工具轨迹与审查结果的共享持久化适配 | 具体采购或法务策略 |

确定性审批仍只能通过 `ProjectCommandService -> ProjectWorkflowService -> project_transitions.py` 执行。采购与法务 Agent 只能生成证据、风险和建议，不能直接批准、签署或归档。

```text
FastAPI Route
    -> ProjectService (Facade)
        -> Query / Command / Workspace
        -> ProcurementReviewService -> Agent Runtime
        -> LegalReviewService       -> Agent Runtime

Agent recommendation
    -> structured review + risks
    -> human decision
    -> command
    -> workflow gate
    -> transition table
```

## 依赖装配

法务材料门禁是工作流的确定性输入，因此 `LegalReviewService` 先提供无状态的材料检查端口，再由 Facade 创建 `ProjectWorkflowService` 并显式绑定。查询服务创建后再作为只读端口绑定给两个审查服务，用于构建 API 返回模型。该绑定只发生在组合根，模块之间不通过全局容器取依赖。

## 架构护栏

自动化测试保证：

- `ProjectService` 不继承采购或法务分析 Mixin；
- Facade 不包含采购/法务分析实现；
- 查询、命令、工作流、工作区和共享支撑层不导入 Agent Runtime；
- 状态转移表不依赖数据库、Repository 或 Agent；
- 只有采购和法务审查服务可以调用 Agent Runtime。

## 结果

- Agent 评估与确定性审批边界可以从代码和测试直接证明；
- 采购、法务、附件/任务三个变化方向互不污染；
- API 路由保持兼容，重构不要求前端改接口；
- 单个 Facade 从约 1,578 行缩减到约 370 行，剩余公开方法主要为委托。
