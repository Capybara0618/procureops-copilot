from app.models.entities import ProcurementProject
from app.services.project_domain import (
    ProcurementAgentVendorDraft,
    ProcurementMaterialGate,
    ProcurementMaterialText,
    SupplierDossier,
)
from app.services.project_procurement import ProcurementAnalysisMixin


def _project() -> ProcurementProject:
    return ProcurementProject(
        id="rule-test-project",
        title="客户数据 SaaS 采购",
        department="客户服务部",
        category="software",
        budget_amount=200000,
        currency="CNY",
        summary="引入客服系统处理客户工单。",
        business_value="提升客服效率",
        data_scope="customer_data",
    )


def _draft(notes: str) -> ProcurementAgentVendorDraft:
    return ProcurementAgentVendorDraft(
        vendor_name="星云客服",
        source_platform="官网",
        source_url="https://vendor.example.com",
        contact_email="security@vendor.example.com",
        profile_summary="提供客服工单 SaaS 和 API 接入。",
        procurement_notes=notes,
        handles_company_data=True,
        requires_system_integration=True,
        quoted_amount=180000,
    )


def _statuses(notes: str) -> dict[str, str]:
    service = ProcurementAnalysisMixin()
    draft = _draft(notes)
    checks = service._build_procurement_requirement_checks(
        _project(),
        [ProcurementMaterialText(name="structured_vendor_profile.txt", source_type="form", text=notes)],
        draft,
        SupplierDossier(
            vendor_name=draft.vendor_name,
            legal_entity=draft.vendor_name,
            source_urls=(draft.source_url,),
            data_access_level="customer_data",
        ),
    )
    return {check.label: check.status for check in checks}


def test_data_supplier_requires_four_distinct_material_categories():
    statuses = _statuses("供应商会处理客户数据并通过 API 接入内部系统。")

    assert statuses["安全问卷或安全白皮书"] == "missing"
    assert statuses["数据处理说明或隐私/DPA材料"] == "missing"
    assert statuses["数据存储/部署/数据流说明"] == "missing"
    assert statuses["安全事件通知承诺"] == "missing"


def test_data_supplier_material_signals_satisfy_only_supported_categories():
    statuses = _statuses(
        "已提供安全白皮书和安全问卷、隐私政策和数据处理说明；"
        "材料说明部署区域、备份位置和主要数据流，并承诺安全事件通知时限和升级联系人。"
    )

    assert statuses["安全问卷或安全白皮书"] == "pass"
    assert statuses["数据处理说明或隐私/DPA材料"] == "pass"
    assert statuses["数据存储/部署/数据流说明"] == "pass"
    assert statuses["安全事件通知承诺"] == "pass"


def test_analysis_tag_contract_uses_public_material_gate_name():
    service = ProcurementAnalysisMixin()
    tags = service._build_procurement_analysis_tags(
        project=_project(),
        draft=_draft("基础说明"),
        material_gate=ProcurementMaterialGate(
            decision="fail",
            blocking_reasons=("当前来源不可追溯，建议补充官网。",),
        ),
        requirement_checks=[],
        raw_risk_flags=[],
        fit_status="pass",
    )

    assert "material_gate_failed" in tags
    assert "supplier_info_gate_failed" not in tags
    assert "source_reliability_risk" in tags


def test_domain_word_in_vendor_name_is_not_treated_as_placeholder():
    service = ProcurementAnalysisMixin()

    assert service._is_placeholder_vendor_name("棱镜合同台账检索11") is False
    assert service._is_placeholder_vendor_name("合同材料") is True


def test_generic_dashboard_overlap_does_not_prove_business_fit():
    service = ProcurementAnalysisMixin()
    project = ProcurementProject(
        id="capability-fit-project",
        title="采购管理部供应商绩效看板采购项目",
        department="采购管理部",
        category="software",
        budget_amount=300000,
        currency="CNY",
        summary="统计交付准时率、质量问题和价格波动。",
        business_value="提升供应商复盘效率",
        data_scope="none",
    )
    draft = ProcurementAgentVendorDraft(
        vendor_name="棱镜供应商绩效看板100",
        source_platform="官网",
        source_url="https://generic.example.com",
        contact_email="contact@generic.example.com",
        profile_summary="供应商提供通用表单配置、流程编排、任务看板和组织协作。",
        procurement_notes="材料只做了泛化介绍，需要业务补充功能对照。",
        handles_company_data=False,
        requires_system_integration=False,
        quoted_amount=258000,
    )

    status, _detail = service._assess_procurement_business_fit(
        project=project,
        draft=draft,
        supplier_dossier=SupplierDossier(
            vendor_name=draft.vendor_name,
            legal_entity=draft.vendor_name,
            service_model="software_saas",
            source_urls=(draft.source_url,),
            data_access_level="none",
        ),
    )

    assert status == "warn"
