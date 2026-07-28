from __future__ import annotations

from app.models.entities import ProcurementProject
from app.schemas.project import RequirementCheckRead
from app.schemas.project_core import CORE_PROJECT_FIELDS


class ProjectApplicationPolicy:
    """Single source of truth for the compact business application."""

    editable_fields = CORE_PROJECT_FIELDS

    @staticmethod
    def checks(project: ProcurementProject) -> list[RequirementCheckRead]:
        return [
            RequirementCheckRead(
                key="title",
                label="项目名称",
                checked=bool(project.title.strip()),
                detail="已填写项目名称。" if project.title.strip() else "请填写项目名称。",
            ),
            RequirementCheckRead(
                key="owner",
                label="发起人",
                checked=bool(project.requester_name.strip()) and bool(project.department.strip()),
                detail="发起人和部门由登录账号自动带入。"
                if project.requester_name.strip() and project.department.strip()
                else "当前账号缺少姓名或部门信息。",
            ),
            RequirementCheckRead(
                key="category",
                label="采购类别",
                checked=bool(project.category.strip()),
                detail="已选择采购类别。" if project.category.strip() else "请选择采购类别。",
            ),
            RequirementCheckRead(
                key="budget",
                label="预算金额",
                checked=project.budget_amount > 0,
                detail="已填写预算金额。" if project.budget_amount > 0 else "预算金额必须大于 0。",
            ),
            RequirementCheckRead(
                key="summary",
                label="采购需求",
                checked=bool(project.summary.strip()),
                detail="已说明采购需求。" if project.summary.strip() else "请说明要解决的问题和采购内容。",
            ),
            RequirementCheckRead(
                key="data_scope",
                label="数据范围",
                checked=project.data_scope in {"none", "internal", "customer_data", "sensitive_data"},
                detail="已确认数据范围。",
            ),
        ]

    @classmethod
    def ready(cls, project: ProcurementProject) -> bool:
        return all(item.checked for item in cls.checks(project))

    @classmethod
    def summary(cls, project: ProcurementProject) -> str:
        checks = cls.checks(project)
        passed = sum(item.checked for item in checks)
        if passed == len(checks):
            return f"核心申请信息已完整（{passed}/{len(checks)}），可以提交审批。"
        return f"核心申请信息完成 {passed}/{len(checks)}，请补齐标红项。"
