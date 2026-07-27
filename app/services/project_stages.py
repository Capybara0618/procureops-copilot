from __future__ import annotations

from dataclasses import dataclass

from app.models.entities import ProcurementStage
from app.services.project_domain import StageBlueprint


@dataclass(frozen=True)
class StageDefinition:
    """Single source of truth for one procurement workflow stage."""

    stage: ProcurementStage
    label: str
    owner_role: str
    purpose: str
    inputs: tuple[str, ...]
    activities: tuple[str, ...]
    agent_responsibility: str
    human_decision: str
    exit_criteria: tuple[str, ...]
    output: str
    next_stage: ProcurementStage | None
    required_tasks: tuple[tuple[str, str, str], ...] = ()
    required_artifacts: tuple[tuple[str, str, str], ...] = ()
    actions_by_role: tuple[tuple[str, tuple[str, ...]], ...] = ()
    public: bool = True
    legacy: bool = False
    terminal: bool = False

    @property
    def key(self) -> str:
        return self.stage.value

    def actions_for(self, role: str) -> list[str]:
        for configured_role, actions in self.actions_by_role:
            if configured_role == role:
                return list(actions)
        return []

    def to_blueprint(self) -> StageBlueprint:
        return StageBlueprint(
            stage=self.stage,
            owner_role=self.owner_role,
            required_tasks=list(self.required_tasks),
            required_artifacts=list(self.required_artifacts),
        )


STAGE_DEFINITIONS: tuple[StageDefinition, ...] = (
    StageDefinition(
        stage=ProcurementStage.business_draft,
        label="业务申请",
        owner_role="business",
        purpose="把采购想法整理成可审批、可执行的最小申请。",
        inputs=("项目名称、类别、预算", "采购需求说明", "涉及的数据范围"),
        activities=("补齐 5 个核心业务字段", "确认申请完整性", "提交经理审批"),
        agent_responsibility="仅做表单完整性校验，不替业务编造需求或预算。",
        human_decision="业务发起人确认内容真实，并决定是否提交。",
        exit_criteria=("核心字段通过校验", "采购申请表已就绪"),
        output="一份可供经理判断必要性和预算合理性的采购申请。",
        next_stage=ProcurementStage.manager_review,
        required_tasks=(("intake", "填写并确认采购申请表", "business"),),
        required_artifacts=(("procurement_application_form", "采购申请表", "internal"),),
        actions_by_role=(("business", ("update", "submit", "cancel")),),
    ),
    StageDefinition(
        stage=ProcurementStage.manager_review,
        label="经理审批",
        owner_role="manager",
        purpose="判断采购是否必要、预算是否合理，以及是否允许进入寻源。",
        inputs=("已提交的采购申请", "部门与发起人信息", "预算和数据范围"),
        activities=("审查采购必要性", "确认预算与立项合理性", "通过或退回"),
        agent_responsibility="可辅助归纳申请事实，但不能代替经理作出审批决定。",
        human_decision="经理选择通过或退回；业务只能在审批前撤回。",
        exit_criteria=("经理已给出明确审批结论",),
        output="获批的寻源任务，或带退回原因的业务草稿。",
        next_stage=ProcurementStage.procurement_sourcing,
        required_tasks=(
            ("review", "审查采购必要性与内部替代方案", "manager"),
            ("review", "确认预算与立项是否合理", "manager"),
        ),
        required_artifacts=(("manager_review_note", "上级审批意见", "internal"),),
        actions_by_role=(
            ("business", ("withdraw",)),
            ("manager", ("manager_approve", "manager_return", "cancel")),
        ),
    ),
    StageDefinition(
        stage=ProcurementStage.procurement_sourcing,
        label="采购寻源",
        owner_role="procurement",
        purpose="基于真实供应商材料完成准入审查、比较和人工选型。",
        inputs=("获批的采购申请", "供应商原始材料", "采购制度与准入知识库"),
        activities=("收集候选供应商", "Agent 证据化审查", "比较候选方案", "人工选定目标供应商"),
        agent_responsibility="抽取材料、检索制度、生成带引用的风险结论；不得自行选定供应商。",
        human_decision="采购人员核验 Agent 证据并最终选择供应商。",
        exit_criteria=("至少一个候选供应商完成审查", "已人工选定目标供应商", "比选表和采购建议已形成"),
        output="包含目标供应商、审查证据和采购建议的法务交接包。",
        next_stage=ProcurementStage.legal_review,
        required_tasks=(
            ("sourcing", "收集候选供应商资料", "procurement"),
            ("sourcing", "完成候选供应商比选", "procurement"),
            ("selection", "选择目标供应商", "procurement"),
        ),
        required_artifacts=(
            ("vendor_comparison_sheet", "候选供应商比选表", "internal"),
            ("procurement_recommendation", "采购建议说明", "internal"),
        ),
        actions_by_role=(("procurement", ("add_vendor", "review_vendor", "select_vendor", "cancel")),),
    ),
    StageDefinition(
        stage=ProcurementStage.legal_review,
        label="法务审查",
        owner_role="legal",
        purpose="比较我方合同与对方修改稿，用可追溯证据识别合同风险。",
        inputs=("已选供应商与采购交接包", "我方采购合同 PDF", "对方修改稿 PDF", "法务红线知识库"),
        activities=("解析并索引合同", "Agent 对比条款与检索红线", "核验引用和风险", "法务通过或退回采购"),
        agent_responsibility="定位差异、检索红线、输出结构化风险和引用；不得作出法律批准。",
        human_decision="法务对风险结论负责，并决定通过或退回采购。",
        exit_criteria=("两份合同均已成功索引", "Agent 审查结果可追溯", "法务已给出明确结论"),
        output="可签署的合同包，或带整改理由的采购退回单。",
        next_stage=ProcurementStage.signing,
        required_tasks=(("review", "完成法务审查并给出结论", "legal"),),
        required_artifacts=(
            ("our_procurement_contract", "我方采购合同", "internal"),
            ("counterparty_redline_contract", "对方修改后的采购合同", "inbound"),
        ),
        actions_by_role=(("legal", ("review_legal", "legal_approve", "return_to_procurement", "cancel")),),
    ),
    StageDefinition(
        stage=ProcurementStage.signing,
        label="签署归档",
        owner_role="admin",
        purpose="确认线下签署完成，并固化完整审计快照。",
        inputs=("法务通过的合同包", "最终签署合同", "归档摘要"),
        activities=("确认合同签署", "补齐归档材料", "生成不可变归档快照"),
        agent_responsibility="只辅助汇总交接信息，不执行签署、不伪造归档材料。",
        human_decision="管理员确认真实签署结果并完成归档。",
        exit_criteria=("签署合同已提供", "归档摘要已完成", "归档快照生成成功"),
        output="可审计、可回放的已完成采购项目。",
        next_stage=ProcurementStage.completed,
        required_tasks=(("execution", "完成签署并整理归档材料", "operations"),),
        required_artifacts=(
            ("signed_contract", "已签署合同", "internal"),
            ("archive_summary", "归档摘要", "internal"),
        ),
        actions_by_role=(("admin", ("sign", "cancel")),),
    ),
    StageDefinition(
        stage=ProcurementStage.completed,
        label="已完成",
        owner_role="admin",
        purpose="提供只读审计、时间线回放和结果复盘。",
        inputs=("完整项目记录", "决策、风险、证据和归档快照"),
        activities=("查看时间线", "复核 Agent 轨迹", "用于审计与复盘"),
        agent_responsibility="不再修改业务状态；仅支持基于历史证据的查询和解释。",
        human_decision="无新的流程决策；如需变更，应创建新项目或正式变更流程。",
        exit_criteria=("终态，无后续流转",),
        output="完整、只读、可追溯的采购档案。",
        next_stage=None,
        actions_by_role=(("admin", ()),),
        terminal=True,
    ),
    StageDefinition(
        stage=ProcurementStage.final_approval,
        label="历史终审",
        owner_role="manager",
        purpose="兼容旧版本中法务审查与签署之间的终审节点。",
        inputs=("旧版本终审材料包",),
        activities=("完成遗留终审", "进入签署或退回前序阶段"),
        agent_responsibility="不新增 Agent 决策，仅保持历史项目可继续流转。",
        human_decision="经理完成旧项目终审；管理员可直接接续签署。",
        exit_criteria=("遗留终审已处理",),
        output="签署任务，或退回法务/采购的旧项目。",
        next_stage=ProcurementStage.signing,
        required_tasks=(("approval", "完成终审审批并确认项目落地", "executive"),),
        required_artifacts=(("approval_package", "终审材料包", "internal"),),
        actions_by_role=(
            ("manager", ("final_approve", "final_return_legal", "final_return_procurement", "cancel")),
            ("admin", ("sign", "cancel")),
        ),
        public=False,
        legacy=True,
    ),
)


STAGE_BY_KEY = {definition.key: definition for definition in STAGE_DEFINITIONS}
PUBLIC_STAGE_DEFINITIONS = tuple(definition for definition in STAGE_DEFINITIONS if definition.public)
PUBLIC_STAGE_ORDER = tuple(definition.key for definition in PUBLIC_STAGE_DEFINITIONS)
STAGE_BLUEPRINTS = {
    definition.key: definition.to_blueprint()
    for definition in STAGE_DEFINITIONS
    if definition.required_tasks or definition.required_artifacts
}


def get_stage_definition(stage: str) -> StageDefinition:
    try:
        return STAGE_BY_KEY[stage]
    except KeyError as exc:
        raise ValueError(f"Unknown procurement stage: {stage}") from exc


def stage_progress_index(stage: str) -> int:
    definition = get_stage_definition(stage)
    normalized_stage = ProcurementStage.signing.value if definition.legacy else stage
    return PUBLIC_STAGE_ORDER.index(normalized_stage)


def allowed_actions_for(stage: str, role: str) -> list[str]:
    return get_stage_definition(stage).actions_for(role)
