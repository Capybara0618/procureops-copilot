# 代码框架与字段边界

## 一条主线

```text
项目申请（5 个字段）
  → 确定性采购状态机
  → 采购/法务需要分析时调用 Agentic RAG
  → 人工审批
  → 签署归档
```

项目不再使用一个 DTO 同时服务所有场景。默认接口只返回概要；角色工作台和审计数据按需展开。

## 用户只填写 5 个字段

| 字段 | 含义 |
|---|---|
| `title` | 项目名称 |
| `category` | 采购类别 |
| `budget_amount` | 预算金额 |
| `summary` | 要解决的问题和采购内容 |
| `data_scope` | 不涉及数据 / 内部数据 / 客户数据 / 敏感数据 |

以下字段由系统维护，不再要求用户输入：

- 发起人、部门：来自登录账号。
- 币种：当前统一为 CNY。
- 供应商：进入采购寻源阶段后录入。
- 当前阶段、负责人、风险等级、状态：由状态机计算。
- 任务、材料、决策、Trace：由流程和 Agent 运行生成。

## API 分层

| 接口 | 返回内容 | 使用场景 |
|---|---|---|
| `GET /projects` | 10 字段项目列表项 | 首页与项目选择器 |
| `POST /projects` | `ProjectOverviewRead` | 创建核心申请 |
| `GET /projects/{id}` | `ProjectOverviewRead` | 普通项目概要 |
| `GET /projects/{id}/workspace` | `ProjectWorkspaceRead` | 角色工作台 |
| `GET /projects/{id}/timeline` | 时间线事件 | 审计与回放 |
| `/trace/*` | Agent 节点、工具与证据 | 管理员调试 |

`ProjectOverviewRead` 不包含任务、材料、供应商数组、风险数组和决策数组。只有明确进入工作台时才加载这些集合。

## 后端入口

```text
app/
├─ api/routes/projects.py          # HTTP：鉴权、参数、响应
├─ schemas/project_core.py         # 5 个输入字段 + 紧凑概要
├─ schemas/project.py              # Workspace/采购/法务高级 DTO
├─ services/project_application.py # 申请字段与完整性规则
├─ services/project_domain.py      # 阶段和领域规则
├─ services/project_procurement.py # 供应商材料与准入分析
├─ services/project_legal.py       # 合同条款与法务审查
├─ services/project_service.py     # 兼容 Facade 与流程编排；不要从这里开始阅读
└─ services/agent/
   ├─ workflow.py                  # 9 节点 Agentic RAG 图
   ├─ evidence.py                  # 证据台账和执行预算
   ├─ tools.py                     # 只读工具注册表
   └─ llm.py                       # 模型调用与确定性降级
```

阅读顺序：

1. `project_core.py`：先看系统让用户输入什么。
2. `project_application.py`：再看提交需要满足什么。
3. `project_domain.py`：理解阶段流转。
4. `agent/workflow.py`：最后看 Agent 如何辅助分析。

不要从 `entities.py` 或完整 Workspace DTO 开始阅读；它们是持久化和高级工作台模型，不代表用户操作复杂度。

`project_service.py` 仍保留历史流程编排和兼容入口，因此文件较长；新增业务规则不得继续直接堆入该文件，应分别进入 application、procurement、legal 或 agent 模块。此次重构先切断用户字段和前端巨型页面，后续可在不改变 API 的前提下继续搬移内部方法。

## 前端入口

```text
frontend/js/
├─ pages-projects.js # 五角色页面，只负责状态与渲染
├─ project-api.js    # 所有项目 HTTP 调用
├─ project-ui.js     # 纯展示辅助函数
└─ api.js            # 统一鉴权和请求处理
```

项目页面已经删除旧版重复工作台。核心表单只显示 5 个字段，供应商和合同分别只在采购、法务阶段出现。

这是一次明确的 V2 接口收敛：创建或更新项目时再传 `vendor_name`、`requester_name`、`department`、`currency`、`business_value` 或 `target_go_live_date` 会返回 422。调用方应只发送核心字段，供应商改由采购阶段接口维护。

## 字段增加规则

新增字段前必须判断它属于哪一层：

1. 用户必须做决策：可以进入 `ProjectCreate`。
2. 可由账号、规则或状态推导：放系统字段，不进入表单。
3. 只在某阶段使用：放对应采购/法务 DTO。
4. 只用于排障：只进入 Trace，不进入项目详情。
5. 只是原始模型输出：保存在审计记录，不直接扩张业务实体。
