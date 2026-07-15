from __future__ import annotations

import re
import uuid
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.models.entities import ProcurementProject, VendorCandidate
from app.schemas.auth import UserProfileRead
from app.schemas.chat import QueryResponse
from app.schemas.common import ToolCallRead
from app.schemas.project import (
    StructuredCheckItemRead,
    StructuredReviewRead,
    SupplierProfileRead,
)
from app.services.project_domain import (
    ProcurementAgentVendorDraft,
    ProcurementMaterialGate,
    ProcurementMaterialText,
    ProcurementRequirementCheck,
    SupplierDossier,
    SupplierProfileInsights,
)
from app.services.retrieval.embeddings import tokenize_text


class ProcurementAnalysisMixin:
    def _build_procurement_precheck_review(
        self,
        *,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        material_gate: ProcurementMaterialGate,
        requirement_checks: list[ProcurementRequirementCheck],
        supplier_dossier: SupplierDossier,
        supplier_profile: SupplierProfileInsights | None = None,
    ):
        missing_items = [check.label for check in requirement_checks if check.required and check.status != "pass"]
        next_action = "collect_info" if missing_items else "refuse"
        answer_lines = [f"供应商信息预检未进入正式审查：{project.title}"]
        if missing_items:
            answer_lines.append("请先补充以下表格信息：")
            answer_lines.extend(f"- {item}" for item in missing_items[:6])
        if material_gate.blocking_reasons:
            answer_lines.append(f"阻塞原因：{'；'.join(material_gate.blocking_reasons[:3])}")
        if missing_items:
            answer_lines.append("补齐后可继续同一个采购项目的供应商审查。")
        debug_summary = {
            "risk_flags": [],
            "comparison_view": {"risk_flags": [], "missing_clauses": {}},
            "material_gate": {
                "decision": material_gate.decision,
                "relevance_score": material_gate.relevance_score,
                "matched_material_types": list(material_gate.matched_material_types),
                "blocking_reasons": list(material_gate.blocking_reasons),
            },
            "requirement_checks": [
                {
                    "key": check.key,
                    "label": check.label,
                    "status": check.status,
                    "required": check.required,
                    "evidence_titles": list(check.evidence_titles),
                    "detail": check.detail,
                }
                for check in requirement_checks
            ],
            "supplier_dossier": {
                "vendor_name": supplier_dossier.vendor_name,
                "legal_entity": supplier_dossier.legal_entity,
                "service_model": supplier_dossier.service_model,
                "source_urls": list(supplier_dossier.source_urls),
                "data_access_level": supplier_dossier.data_access_level,
                "hosting_region": supplier_dossier.hosting_region,
                "subprocessor_signal": supplier_dossier.subprocessor_signal,
                "security_signal_summary": list(supplier_dossier.security_signal_summary),
            },
        }
        precheck_trace = self._build_procurement_precheck_tool_trace(
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            supplier_dossier=supplier_dossier,
        )
        debug_summary["tool_calls"] = [item.model_dump() for item in precheck_trace]
        debug_summary["procurement_tool_trace"] = [item.model_dump() for item in precheck_trace]
        return QueryResponse(
            session_id="",
            answer="\n".join(answer_lines),
            citations=[],
            confidence=0.18 if missing_items else 0.0,
            trace_id=str(uuid.uuid4()),
            next_action=next_action,
            intent="procurement_fit_review",
            task_mode="procurement_fit_review",
            tool_calls=precheck_trace,
            debug_summary=debug_summary,
        )

    def _build_procurement_agent_context(
        self,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        focus_points: str,
        supplier_profile: SupplierProfileInsights | None = None,
        supplier_dossier: SupplierDossier | None = None,
        requirement_checks: list[ProcurementRequirementCheck] | None = None,
    ) -> dict[str, object]:
        dossier = supplier_dossier or SupplierDossier(vendor_name=draft.vendor_name)
        missing_fields = [
            check.label for check in list(requirement_checks or []) if check.required and check.status != "pass"
        ]
        risk_signals: list[str] = []
        if draft.handles_company_data:
            risk_signals.append("是否处理公司/客户数据：是")
        else:
            risk_signals.append("是否处理公司/客户数据：否")
        if draft.requires_system_integration:
            risk_signals.append("是否需要系统对接：是")
        else:
            risk_signals.append("是否需要系统对接：否")
        if dossier.data_access_level not in {"unknown", "none", ""}:
            risk_signals.append(f"涉及数据处理：{dossier.data_access_level}")
        if dossier.hosting_region:
            risk_signals.append(f"数据存储地点：{dossier.hosting_region}")
        elif draft.handles_company_data or dossier.data_access_level not in {"unknown", "none", ""}:
            risk_signals.append("数据存储地点未说明")
        if dossier.subprocessor_signal not in {"", "unknown", "none"}:
            risk_signals.append(f"分包情况：{dossier.subprocessor_signal}")
        if dossier.security_signal_summary:
            risk_signals.append(f"安全信号：{', '.join(dossier.security_signal_summary[:3])}")
        elif supplier_profile and supplier_profile.security_signals:
            risk_signals.append(f"安全信号：{', '.join(supplier_profile.security_signals[:3])}")
        if draft.procurement_notes:
            risk_signals.append(f"使用场景说明：{draft.procurement_notes[:80]}")
        if draft.data_processing_description:
            risk_signals.append(f"数据处理场景：{draft.data_processing_description[:80]}")
        if draft.integration_description:
            risk_signals.append(f"系统对接场景：{draft.integration_description[:80]}")
        if draft.security_compliance_description:
            risk_signals.append(f"安全合规能力：{draft.security_compliance_description[:80]}")

        retrieval_focus = ["供应商准入", "供应商背景核验", "采购制度依据"]
        if draft.handles_company_data or dossier.data_access_level not in {"unknown", "none", ""}:
            retrieval_focus.extend(["第三方数据处理", "安全评审", "数据处理边界", "隐私合规要求"])
        if draft.requires_system_integration:
            retrieval_focus.extend(["系统接入", "接口权限", "安全评审", "接入风险"])
        budget_amount = float(getattr(project, "budget_amount", 0) or 0)
        if draft.quoted_amount > 0 and budget_amount > 0 and draft.quoted_amount > budget_amount:
            retrieval_focus.extend(["预算例外", "采购审批矩阵", "超预算审批"])
        if self._looks_like_unreliable_source_platform(draft.source_platform) or (
            draft.source_url and self._looks_like_social_source(draft.source_url)
        ):
            retrieval_focus.extend(["可追溯公开来源", "供应商主体核验", "背景核验"])
        supplier_detail_text = " ".join(
            item
            for item in [
                draft.profile_summary,
                draft.procurement_notes,
                draft.data_processing_description,
                draft.integration_description,
                draft.security_compliance_description,
            ]
            if item
        ).lower()
        for keyword, terms in [
            ("跨境", ["跨境传输", "数据出境", "数据存储地点"]),
            ("新加坡", ["境外存储", "数据出境", "跨境传输"]),
            ("美国", ["境外存储", "数据出境", "跨境传输"]),
            ("子处理", ["子处理方", "分包处理", "第三方处理"]),
            ("分包", ["子处理方", "分包处理", "第三方处理"]),
            ("api", ["API接入", "接口权限", "系统接入"]),
            ("接口", ["API接入", "接口权限", "系统接入"]),
            ("sso", ["单点登录", "账号权限", "系统接入"]),
            ("账号", ["账号权限", "访问控制", "最小权限"]),
            ("日志", ["审计日志", "访问日志", "安全留痕"]),
            ("加密", ["传输加密", "存储加密", "安全控制"]),
            ("iso27001", ["安全认证", "安全合规", "供应商安全能力"]),
            ("soc2", ["安全认证", "安全合规", "供应商安全能力"]),
        ]:
            if keyword in supplier_detail_text:
                retrieval_focus.extend(terms)
        if missing_fields:
            retrieval_focus.extend(["供应商信息完整性", "供应商准入字段要求"])

        public_source = ", ".join(dossier.source_urls) or draft.source_url or "未提供"
        service_summary = (
            draft.profile_summary or (supplier_profile.company_summary if supplier_profile else "") or "未提供"
        )
        return {
            "review_node": "procurement_supplier_fit_review",
            "project": {
                "name": project.title,
                "category": project.category,
                "data_scope": project.data_scope or "none",
                "summary": project.summary or "",
                "budget_amount": float(getattr(project, "budget_amount", 0) or 0),
                "currency": project.currency,
            },
            "supplier": {
                "vendor_name": dossier.vendor_name or draft.vendor_name,
                "service_model": dossier.service_model or "",
                "source_platform": draft.source_platform,
                "source_urls": list(dossier.source_urls) or ([draft.source_url] if draft.source_url else []),
                "public_source": public_source,
                "quoted_amount": float(draft.quoted_amount or 0),
                "profile_summary": service_summary,
                "usage_context": draft.procurement_notes,
                "handles_company_data": bool(draft.handles_company_data),
                "requires_system_integration": bool(draft.requires_system_integration),
                "data_processing_description": draft.data_processing_description,
                "integration_description": draft.integration_description,
                "security_compliance_description": draft.security_compliance_description,
                "data_access_level": dossier.data_access_level,
                "hosting_region": dossier.hosting_region,
                "subprocessor_signal": dossier.subprocessor_signal,
            },
            "business_context": [
                item
                for item in (
                    project.summary or "",
                    service_summary,
                    draft.procurement_notes,
                    draft.data_processing_description,
                    draft.integration_description,
                    draft.security_compliance_description,
                    focus_points.strip(),
                )
                if item
            ],
            "risk_signals": risk_signals,
            "missing_fields": missing_fields,
            "missing_materials": missing_fields,
            "focus_points": focus_points.strip(),
            "focus_terms": list(dict.fromkeys(retrieval_focus))[:12],
            "document_hints": list(dict.fromkeys(retrieval_focus))[:12],
        }

    def _build_procurement_agent_query(
        self,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        focus_points: str,
        supplier_profile: SupplierProfileInsights | None = None,
        supplier_dossier: SupplierDossier | None = None,
        requirement_checks: list[ProcurementRequirementCheck] | None = None,
    ) -> str:
        context = self._build_procurement_agent_context(
            project,
            draft,
            focus_points,
            supplier_profile=supplier_profile,
            supplier_dossier=supplier_dossier,
            requirement_checks=requirement_checks,
        )
        return self._render_procurement_agent_query(context)

    @staticmethod
    def _render_procurement_agent_query(context: dict[str, object]) -> str:
        project = context.get("project") if isinstance(context.get("project"), dict) else {}
        supplier = context.get("supplier") if isinstance(context.get("supplier"), dict) else {}
        risk_signals = [str(item) for item in context.get("risk_signals", []) if str(item).strip()]
        missing_items = [
            str(item)
            for item in context.get("missing_fields", context.get("missing_materials", []))
            if str(item).strip()
        ]
        retrieval_focus = [str(item) for item in context.get("focus_terms", []) if str(item).strip()]
        focus_points = str(context.get("focus_points") or "").strip()
        quoted_amount = float(supplier.get("quoted_amount") or 0)
        quote_label = f"{quoted_amount:.2f} {project.get('currency')}" if quoted_amount > 0 else "未提供"
        lines = [
            "采购场景：",
            f"- 项目名称：{project.get('name') or '未提供'}",
            f"- 采购类别：{project.get('category') or '未提供'}",
            f"- 数据范围：{project.get('data_scope') or 'none'}",
            f"- 项目摘要：{project.get('summary') or '未提供'}",
            "",
            "供应商服务：",
            f"- 供应商名称：{supplier.get('vendor_name') or '未提供'}",
            f"- 服务类型：{supplier.get('service_model') or '未识别'}",
            f"- 公开来源：{supplier.get('public_source') or '未提供'}",
            f"- 报价/预计合作金额：{quote_label}",
            f"- 产品/服务简介：{supplier.get('profile_summary') or '未提供'}",
            f"- 使用场景与数据/系统说明：{supplier.get('usage_context') or '未提供'}",
            "",
            "风险信号：",
            *[f"- {item}" for item in risk_signals[:5]],
        ]
        if missing_items:
            lines.extend(["", "待补充表格信息：", *[f"- {item}" for item in missing_items[:6]]])
        if focus_points.strip():
            lines.extend(["", "采购额外关注点：", focus_points.strip()])
        lines.extend(["", "检索重点：", *[f"- {item}" for item in list(dict.fromkeys(retrieval_focus))[:12]]])
        return "\n".join(lines)

    def _derive_procurement_final_recommendation(
        self,
        *,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        review,
        material_gate: ProcurementMaterialGate,
        requirement_checks: list[ProcurementRequirementCheck],
        supplier_dossier: SupplierDossier,
        supplier_profile: SupplierProfileInsights | None = None,
    ) -> str:
        precheck = self._derive_procurement_precheck_recommendation(material_gate, requirement_checks)
        if precheck != "review_ready":
            return precheck
        fit_status, _fit_detail = self._assess_procurement_business_fit(
            project=project,
            draft=draft,
            supplier_profile=supplier_profile,
            supplier_dossier=supplier_dossier,
        )
        if fit_status == "fail":
            return "needs_required_info"
        risk_flags = self._extract_procurement_hard_risk_flags(review, material_gate, supplier_dossier)
        if risk_flags:
            return "review_with_risks"
        return "recommend_proceed"

    def _assess_procurement_business_fit(
        self,
        *,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        supplier_dossier: SupplierDossier,
        supplier_profile: SupplierProfileInsights | None = None,
    ) -> tuple[str, str]:
        project_text = " ".join(
            item
            for item in [
                project.title,
                project.category,
                project.summary,
                project.data_scope,
            ]
            if item
        )
        supplier_text = " ".join(
            item
            for item in [
                draft.profile_summary,
                draft.procurement_notes,
                draft.data_processing_description,
                draft.integration_description,
                draft.security_compliance_description,
                supplier_dossier.service_model,
                supplier_profile.company_summary if supplier_profile else "",
                supplier_profile.products_services if supplier_profile else "",
            ]
            if item
        )

        generic_fit_tokens = {
            "软件",
            "系统",
            "平台",
            "工具",
            "流程",
            "管理",
            "业务",
            "数据",
            "报表",
            "配置",
            "任务",
            "协同",
            "审批",
            "分析",
            "能力",
            "服务",
            "项目",
            "日常",
            "支持",
            "采购",
            "供应",
            "应商",
            "供应商",
            "需要",
            "继续",
            "推进",
            "续推",
            "覆盖",
            "当前",
            "介绍",
            "关键",
            "功能",
            "专业",
            "提醒",
            "表单",
            "看板",
        }
        project_tokens = {token for token in tokenize_text(project_text.lower()) if len(token) >= 2}
        supplier_tokens = {token for token in tokenize_text(supplier_text.lower()) if len(token) >= 2}
        overlap = (project_tokens & supplier_tokens) - generic_fit_tokens

        software_like = {"software", "saas", "system", "platform", "系统", "平台"}
        service_model = (supplier_dossier.service_model or "").lower()
        category = (project.category or "").lower()
        software_match = category == "software" and any(token in service_model for token in software_like)

        if overlap:
            if overlap:
                matched = "、".join(sorted(list(overlap))[:4])
                fit_detail = f"供应商产品描述与当前项目需求存在直接匹配信号：{matched}。"
            else:
                fit_detail = "供应商服务形态与当前采购类别基本一致，可作为候选供应商继续推进。"
            if draft.quoted_amount > 0 and float(project.budget_amount or 0) > 0:
                budget = float(project.budget_amount or 0)
                if draft.quoted_amount > budget * 1.2:
                    return (
                        "fail",
                        f"供应商能力初步匹配，但报价 {draft.quoted_amount:.2f} {project.currency} 明显高于项目预算 {budget:.2f} {project.currency}，当前不建议继续推进。",
                    )
                if draft.quoted_amount > budget:
                    return (
                        "warn",
                        f"{fit_detail} 但当前报价 {draft.quoted_amount:.2f} {project.currency} 已高于项目预算 {budget:.2f} {project.currency}，建议先确认商务可行性。",
                    )
                fit_detail = f"{fit_detail} 当前报价 {draft.quoted_amount:.2f} {project.currency} 在预算范围内。"
            return "pass", fit_detail

        if not supplier_text.strip():
            return "fail", "当前缺少可用于判断需求匹配度的产品或服务说明，暂不建议直接推进。"

        if software_match:
            return (
                "warn",
                "供应商属于软件或平台类服务，但当前描述没有体现和本项目核心场景的直接匹配点，建议采购要求业务补充功能对照。",
            )

        return (
            "warn",
            "已能识别供应商主体和基础能力，但与当前项目需求的直接匹配信号较弱，建议采购补充使用场景或功能对照后再确认。",
        )

    def _build_procurement_agent_assessment(
        self,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        review,
        focus_points: str,
        supplier_profile: SupplierProfileInsights | None = None,
        material_gate: ProcurementMaterialGate | None = None,
        requirement_checks: list[ProcurementRequirementCheck] | None = None,
        supplier_dossier: SupplierDossier | None = None,
    ) -> StructuredReviewRead:
        material_gate = material_gate or ProcurementMaterialGate()
        requirement_checks = list(requirement_checks or [])
        supplier_dossier = supplier_dossier or SupplierDossier(vendor_name=draft.vendor_name)
        raw_risk_flags = self._extract_procurement_hard_risk_flags(review, material_gate, supplier_dossier)
        readable_risks = [self._risk_summary_from_flag(flag) for flag in raw_risk_flags]
        missing_items = [check.label for check in requirement_checks if check.required and check.status != "pass"]
        fit_status, fit_detail = self._assess_procurement_business_fit(
            project=project,
            draft=draft,
            supplier_profile=supplier_profile,
            supplier_dossier=supplier_dossier,
        )
        legal_handoff = self._derive_procurement_legal_handoff(
            project,
            review,
            raw_risk_flags,
            recommendation=draft.ai_recommendation,
        )

        recommendation = draft.ai_recommendation or "needs_required_info"
        conclusion_map = {
            "reject_invalid_supplier_info": "当前识别到供应商主体或来源存在明显问题，建议采购重点核实相关风险后再决定是否继续。",
            "needs_required_info": "当前识别到若干待补充信息，建议采购补齐表格信息后再做人工判断。",
            "review_with_risks": "当前识别到需要重点关注的风险信号，建议采购结合制度依据进一步判断。",
            "recommend_proceed": "当前未识别到明显阻塞项，但仍建议采购结合制度依据做人工确认。",
        }
        conclusion = conclusion_map.get(recommendation, "当前供应商信息不足以支持继续推进。")
        analysis_tags = self._build_procurement_analysis_tags(
            project=project,
            draft=draft,
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            raw_risk_flags=raw_risk_flags,
            fit_status=fit_status,
        )
        blocking_issues = list(material_gate.blocking_reasons)
        if fit_status in {"warn", "fail"} and fit_detail:
            blocking_issues.append(fit_detail)
        if draft.handles_company_data and "data_handling_risk" in analysis_tags:
            blocking_issues.append("该供应商会接触公司或客户数据，需重点确认数据处理边界。")
        if draft.requires_system_integration and "system_integration_risk" in analysis_tags:
            blocking_issues.append("该供应商需要与内部系统对接，需重点确认接口、权限和实施影响。")
        fit_reason = self._build_procurement_analysis_summary(
            material_gate=material_gate,
            fit_detail=fit_detail,
            readable_risks=readable_risks,
            missing_items=missing_items,
            recommendation=recommendation,
        )
        escalation = ""
        fit_decision = ""

        check_items = [
            StructuredCheckItemRead(
                label="主体与来源是否成立",
                status="pass" if material_gate.decision == "pass" else "fail",
                detail="；".join(material_gate.blocking_reasons[:3])
                if material_gate.blocking_reasons
                else "已识别到供应商主体、来源和基础服务能力。",
            )
        ]
        check_items.append(
            StructuredCheckItemRead(
                label="需求匹配度",
                status="pass" if fit_status == "pass" else "warn" if fit_status == "warn" else "fail",
                detail=fit_detail,
            )
        )
        for check in requirement_checks:
            check_items.append(
                StructuredCheckItemRead(
                    label=check.label,
                    status="pass" if check.status == "pass" else "warn",
                    detail=check.detail,
                )
            )
        check_items.append(
            StructuredCheckItemRead(
                label="风险分析摘要",
                status="pass" if not blocking_issues and not readable_risks else "warn",
                detail=fit_reason,
            )
        )

        open_questions: list[str] = []
        for reason in material_gate.blocking_reasons:
            open_questions.append(reason)
        for check in requirement_checks:
            if check.required and check.status != "pass":
                open_questions.append(f"补充信息：{check.label}")
        if readable_risks:
            open_questions.append(f"升级复核：{readable_risks[0]}")
        if focus_points.strip():
            open_questions.append(f"结合采购关注点继核：{focus_points.strip()}")
        summary = fit_reason
        return StructuredReviewRead(
            review_kind="procurement_agent_review",
            conclusion=conclusion,
            recommendation=recommendation,
            summary=summary,
            analysis_tags=analysis_tags,
            fit_decision=fit_decision,
            fit_reason=fit_reason,
            missing_materials=missing_items[:6],
            escalation=escalation,
            decision_suggestion="manual_review",
            next_step=legal_handoff["next_step"],
            legal_handoff_recommendation=legal_handoff["recommendation"],
            legal_handoff_reason=legal_handoff["reason"],
            blocking_issues=list(dict.fromkeys(blocking_issues))[:6],
            check_items=check_items,
            risk_flags=readable_risks,
            open_questions=open_questions[:6],
            evidence=self._build_evidence_items(review),
        )

    def _derive_procurement_legal_handoff(
        self,
        project: ProcurementProject,
        review,
        raw_risk_flags: list[str],
        *,
        recommendation: str,
    ) -> dict[str, str]:
        if recommendation in {"reject_invalid_supplier_info", "needs_required_info"}:
            return {
                "recommendation": "wait_for_more_info",
                "reason": "当前供应商信息尚未通过采购准入预检，必须先补充关键表格信息后再决定是否转法务。",
                "next_step": "补充供应商主体、公开来源、服务简介、联系人或报价等信息后重新运行审查。",
            }
        if review.next_action != "answer":
            return {
                "recommendation": "wait_for_more_info",
                "reason": "知识库未给出足够明确的制度依据，建议先补充供应商说明或采购背景再继续。",
                "next_step": "补充供应商说明或采购背景后重新运行供应商审查。",
            }

        evidence_text = "\n".join(
            [review.answer, *(citation.snippet for citation in list(review.citations or [])[:4])]
        ).lower()
        escalation_terms = (
            "legal review",
            "legal approval",
            "审计权",
            "责任上限",
            "赔偿",
            "数据处理",
            "跨境",
            "个人信息",
            "security incident",
            "incident notification",
            "subprocessor",
            "分包",
            "子处理",
        )
        if raw_risk_flags or any(term in evidence_text for term in escalation_terms):
            reason = "审查结果命中了安全或法务升级信号，建议采购确认后提交法务复核。"
            if raw_risk_flags:
                reason = f"{reason} 首个风险点：{self._risk_summary_from_flag(raw_risk_flags[0])}"
            return {
                "recommendation": "suggest_legal_review",
                "reason": reason,
                "next_step": "由采购确认相关信息后，提交法务或安全团队进一步复核。",
            }
        return {
            "recommendation": "hold_for_procurement",
            "reason": "系统未识别到必须立即升级法务的红线，可先由采购部门结合业务背景做最终确认。",
            "next_step": "采购确认供应商信息无误后，再决定是否上传给法务。",
        }

    def _procurement_missing_info_tag(self, label: str) -> str:
        mapping = {
            "供应商名称/主体信息": "missing_subject_identity",
            "产品/服务说明": "missing_service_description",
            "供应商服务简介": "missing_service_description",
            "采购用途/商务背景": "missing_procurement_context",
            "供应商联系邮箱": "missing_contact_email",
            "报价或预计合作金额": "missing_commercial_quote",
            "安全问卷或安全白皮书": "missing_security_materials",
            "数据处理说明或隐私/DPA材料": "missing_data_processing_materials",
            "数据存储/部署/数据流说明": "missing_hosting_details",
            "安全事件通知承诺": "missing_incident_commitment",
        }
        return mapping.get(label, f"missing_{label}".replace("/", "_").replace(" ", "_"))

    def _build_procurement_analysis_tags(
        self,
        *,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        material_gate: ProcurementMaterialGate,
        requirement_checks: list[ProcurementRequirementCheck],
        raw_risk_flags: list[str],
        fit_status: str,
    ) -> list[str]:
        tags: list[str] = []
        if material_gate.decision != "pass":
            tags.append("material_gate_failed")
        if any("主体" in reason for reason in material_gate.blocking_reasons):
            tags.append("subject_identity_gap")
        if any("来源" in reason or "社交平台" in reason for reason in material_gate.blocking_reasons):
            tags.append("source_reliability_risk")
        if any("产品" in reason or "服务能力" in reason for reason in material_gate.blocking_reasons):
            tags.append("service_capability_gap")
        if fit_status == "warn":
            tags.append("business_fit_gap")
        elif fit_status == "fail":
            tags.extend(["budget_or_fit_blocker", "manual_replacement_recommended"])
        if float(project.budget_amount or 0) > 0 and draft.quoted_amount > float(project.budget_amount or 0):
            tags.append("budget_overrun")
        if draft.handles_company_data:
            tags.append("data_handling_risk")
        if draft.requires_system_integration:
            tags.append("system_integration_risk")
        for check in requirement_checks:
            if check.required and check.status != "pass":
                tags.append(self._procurement_missing_info_tag(check.label))
        risk_flag_map = {
            "unknown_data_residency": "unknown_data_residency",
            "unclear_subprocessor_arrangements": "unclear_subprocessor_arrangements",
            "missing_audit_rights": "missing_audit_rights",
            "missing_security_incident_notice": "missing_incident_commitment",
            "missing_data_processing_terms": "missing_data_processing_materials",
            "liability_cap_weakened": "liability_cap_weakened",
            "manual_follow_up_required": "manual_follow_up_required",
        }
        for flag in raw_risk_flags:
            tags.append(risk_flag_map.get(flag, flag))
        return list(dict.fromkeys(tags))

    def _build_procurement_analysis_summary(
        self,
        *,
        material_gate: ProcurementMaterialGate,
        fit_detail: str,
        readable_risks: list[str],
        missing_items: list[str],
        recommendation: str,
    ) -> str:
        parts: list[str] = []
        if material_gate.blocking_reasons:
            parts.append(material_gate.blocking_reasons[0])
        if fit_detail:
            parts.append(fit_detail)
        if readable_risks:
            parts.append(f"重点风险：{readable_risks[0]}")
        if missing_items:
            parts.append(f"待补充：{'、'.join(missing_items[:3])}")
        if not parts:
            default_map = {
                "reject_invalid_supplier_info": "当前供应商信息不足以支撑采购推进，需要采购人工确认是否更换候选供应商。",
                "needs_required_info": "当前供应商存在待确认项，建议采购结合制度依据人工判断。",
                "review_with_risks": "当前供应商存在风险信号，建议采购结合制度依据进一步核实。",
                "recommend_proceed": "当前供应商未发现明显阻塞项，但仍建议采购结合制度依据人工判断。",
            }
            parts.append(default_map.get(recommendation, "请采购结合制度依据和当前信息做人工判断。"))
        return " ".join(part for part in parts if part).strip()

    def _build_vendor_structured_review(
        self,
        project: ProcurementProject,
        vendor: VendorCandidate,
        review,
    ) -> StructuredReviewRead:
        risk_flags = self._extract_risk_flags(review)
        conclusion = (
            "建议继续进入人工比选"
            if vendor.ai_recommendation == "recommend_proceed"
            else "建补充调查后再决定"
            if vendor.ai_recommendation == "needs_follow_up"
            else "存在风险，需谨慎评估"
        )
        open_questions = self._vendor_open_questions(project, vendor, review)
        return StructuredReviewRead(
            review_kind="vendor_onboarding",
            conclusion=conclusion,
            recommendation=vendor.ai_recommendation or "needs_follow_up",
            summary=review.answer,
            check_items=[
                StructuredCheckItemRead(
                    label="Supplier baseline information",
                    status="pass" if vendor.profile_summary or vendor.source_url else "warn",
                    detail="Source information or supplier summary is available."
                    if vendor.profile_summary or vendor.source_url
                    else "Please add a public source link or supplier summary.",
                ),
                StructuredCheckItemRead(
                    label="Onboarding recommendation",
                    status="pass"
                    if vendor.ai_recommendation == "recommend_proceed"
                    else "warn"
                    if vendor.ai_recommendation == "needs_follow_up"
                    else "fail",
                    detail=conclusion,
                ),
                StructuredCheckItemRead(
                    label="Data and compliance risks",
                    status="fail" if risk_flags else "pass",
                    detail="; ".join(risk_flags[:3])
                    if risk_flags
                    else "No structured data or compliance risk flags were detected.",
                ),
            ],
            risk_flags=risk_flags,
            open_questions=open_questions,
            evidence=self._build_evidence_items(review),
        )

    def _extract_vendor_draft_from_materials(
        self,
        project: ProcurementProject,
        materials: list[ProcurementMaterialText],
        current_user: UserProfileRead,
    ) -> tuple[ProcurementAgentVendorDraft, str, list[str], SupplierProfileInsights]:
        combined_text = "\n\n".join(item.text for item in materials)
        urls = list(self._find_valid_source_urls(combined_text))
        supplier_profile = self._build_rule_supplier_profile(project, materials, combined_text)
        vendor_name = self._extract_vendor_name(combined_text, materials) or supplier_profile.vendor_name
        source_url = (urls[0] if urls else "") or (
            supplier_profile.source_urls[0] if supplier_profile.source_urls else ""
        )
        source_platform = self._extract_source_platform(source_url, materials)
        contact_name = self._extract_contact_name(combined_text)
        contact_email = self._extract_contact_email(combined_text)
        contact_phone = self._extract_contact_phone(combined_text)
        profile_summary = self._merge_profile_summary(self._extract_profile_summary(combined_text), supplier_profile)
        procurement_notes = self._build_procurement_notes(
            project,
            materials,
            combined_text,
            current_user,
            supplier_profile=supplier_profile,
        )
        warnings: list[str] = []

        if not vendor_name:
            warnings.append("未能稳定识别供应商名称，建议人工补充。")
            vendor_name = materials[0].name.rsplit(".", 1)[0][:60]
        if not source_url:
            warnings.append("材料中未识别出明确来源链接，建议补充官网或第三方平台链接。")
        if len(profile_summary) < 20:
            warnings.append("提取到的供应商简介较少，建议补充公司介绍、官网简介或白皮书。")

        summary = (
            f"Parsed {len(materials)} supplier material(s) and generated a draft profile. "
            f"Identified supplier: {vendor_name or 'manual confirmation required'}. "
            "The procurement draft fields were populated automatically."
        )
        return (
            ProcurementAgentVendorDraft(
                vendor_name=vendor_name,
                source_platform=source_platform,
                source_url=source_url,
                contact_name=contact_name,
                contact_email=contact_email,
                contact_phone=contact_phone,
                profile_summary=profile_summary,
                procurement_notes=procurement_notes,
            ),
            summary,
            list(dict.fromkeys(warnings)),
            supplier_profile,
        )

    def _extract_vendor_name(self, combined_text: str, materials: list[ProcurementMaterialText]) -> str:
        direct_match = re.search(
            r"(?:Vendor Name|Company Name|供应商名称|公司名称|企业名称)\s*[:：]\s*([^\n\r;]{2,80})",
            combined_text,
            flags=re.IGNORECASE,
        )
        if direct_match:
            return direct_match.group(1).strip(" ：:;；。")

        patterns = [
            r"(?:Vendor Name|Company Name|Vendor|Supplier)\s*:\s*([^\n\r;]{2,80})",
            r"(?:Vendor|Supplier)\s*:\s*([^\n\r;]{2,80})",
        ]
        for pattern in patterns:
            match = re.search(pattern, combined_text, flags=re.IGNORECASE)
            if match:
                return match.group(1).strip(" :;")

        first_meaningful_line = ""
        for item in materials:
            for line in item.text.splitlines():
                cleaned = line.strip(" #*-")
                if 3 <= len(cleaned) <= 80:
                    first_meaningful_line = cleaned
                    break
            if first_meaningful_line:
                break
        trailing_ascii_name = ""
        if first_meaningful_line:
            ascii_name_match = re.search(r"([A-Z][A-Za-z0-9 .,&-]{2,80})$", first_meaningful_line)
            if ascii_name_match:
                trailing_ascii_name = ascii_name_match.group(1).strip(" :;,.")
        if trailing_ascii_name:
            return trailing_ascii_name
        if first_meaningful_line and not re.search(
            r"(whitepaper|policy|contract|terms)", first_meaningful_line, flags=re.IGNORECASE
        ):
            return first_meaningful_line
        return ""

    def _extract_source_platform(self, source_url: str, materials: list[ProcurementMaterialText]) -> str:
        if source_url:
            host = urlparse(source_url).netloc.lower().replace("www.", "")
            if host:
                return host
        source_types = {item.source_type for item in materials}
        if "pdf" in source_types or "docx" in source_types:
            return "uploaded_material"
        return materials[0].source_type or "uploaded_material"

    def _extract_contact_name(self, combined_text: str) -> str:
        patterns = [
            r"(?:Contact|Contact Person|Business Contact|Procurement Contact)\s*:\s*([^\n\r:;]{2,40})",
        ]
        for pattern in patterns:
            match = re.search(pattern, combined_text, flags=re.IGNORECASE)
            if match:
                return match.group(1).strip(" :;")
        return ""

    def _extract_contact_email(self, combined_text: str) -> str:
        match = re.search(r"([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})", combined_text, flags=re.IGNORECASE)
        return match.group(1).strip() if match else ""

    def _extract_contact_phone(self, combined_text: str) -> str:
        patterns = [
            r"(?:Phone|Tel|Mobile)\s*:?\s*([+\d][\d\s\-()]{6,20})",
            r"(\+?\d[\d\s\-()]{8,20}\d)",
        ]
        for pattern in patterns:
            match = re.search(pattern, combined_text, flags=re.IGNORECASE)
            if not match:
                continue
            phone = re.sub(r"\s+", " ", match.group(1)).strip()
            if len(re.sub(r"\D", "", phone)) >= 7:
                return phone
        return ""

    def _extract_profile_summary(self, combined_text: str) -> str:
        segments = re.split(r"[\n。；;!?！？]+", combined_text)
        picked: list[str] = []
        for segment in segments:
            cleaned = re.sub(r"\s+", " ", segment).strip(" -:#")
            if len(cleaned) < 12:
                continue
            if any(token in cleaned.lower() for token in ["报价", "price", "invoice", "发票"]):
                continue
            if cleaned in picked:
                continue
            picked.append(cleaned)
            if len(picked) >= 3:
                break
        return "；".join(picked)[:400]

    def _build_procurement_notes(
        self,
        project: ProcurementProject,
        materials: list[ProcurementMaterialText],
        combined_text: str,
        current_user: UserProfileRead,
        supplier_profile: SupplierProfileInsights | None = None,
    ) -> str:
        note_lines = [
            f"{current_user.display_name or 'Procurement'} uploaded {len(materials)} supplier material(s). Review the extracted draft before continuing.",
            f"Current project: {project.title}. Category: {project.category or 'unspecified'}.",
            f"Materials: {', '.join(item.name for item in materials[:4])}",
        ]
        lowered = combined_text.lower()
        if "price" in lowered or "fee" in lowered or "报价" in combined_text:
            note_lines.append("Commercial or pricing terms were detected in the materials.")
        if project.data_scope != "none" or "data" in lowered or "数据" in combined_text:
            note_lines.append(
                "The project or materials suggest a data-processing scenario, so compliance and security should be checked closely."
            )
        if "agreement" in lowered or "msa" in lowered or "合同" in combined_text:
            note_lines.append("Contract-related content was detected and can be reused in the legal review stage.")
        if supplier_profile:
            if supplier_profile.data_involvement:
                note_lines.append(f"Detected data signal: {supplier_profile.data_involvement}")
            if supplier_profile.security_signals:
                note_lines.append(f"Detected security signals: {'; '.join(supplier_profile.security_signals[:3])}")
            if supplier_profile.legal_signals:
                note_lines.append(f"Detected legal signals: {'; '.join(supplier_profile.legal_signals[:3])}")
        return " ".join(note_lines)[:500]

    def _build_rule_supplier_profile(
        self,
        project: ProcurementProject,
        materials: list[ProcurementMaterialText],
        combined_text: str,
    ) -> SupplierProfileInsights:
        lowered = combined_text.lower()
        source_urls = tuple(list(self._find_valid_source_urls(combined_text))[:4])
        security_signals: list[str] = []
        for token, label in [
            ("iso27001", "ISO27001"),
            ("iso 27001", "ISO27001"),
            ("soc2", "SOC2"),
            ("soc 2", "SOC2"),
            ("penetration", "penetration testing"),
            ("encryption", "encryption capability"),
            ("incident", "security incident response"),
            ("privacy", "privacy statement"),
        ]:
            if token in lowered and label not in security_signals:
                security_signals.append(label)

        compliance_signals: list[str] = []
        for token, label in [
            ("gdpr", "GDPR"),
            ("dpa", "DPA"),
            ("data processing agreement", "DPA"),
            ("iso27001", "ISO27001"),
            ("soc2", "SOC2"),
            ("soc 2", "SOC2"),
        ]:
            if token in lowered and label not in compliance_signals:
                compliance_signals.append(label)

        legal_signals: list[str] = []
        for token, label in [
            ("msa", "MSA"),
            ("agreement", "agreement"),
            ("liability", "liability terms"),
            ("indemnity", "indemnity terms"),
            ("合同", "合同材料"),
        ]:
            if token in lowered or token in combined_text:
                legal_signals.append(label)

        data_involvement = ""
        if (project.data_scope or "none") != "none":
            data_involvement = project.data_scope
        elif any(
            token in lowered
            for token in ["customer data", "personal data", "data processing", "api", "saas", "login", "account"]
        ):
            data_involvement = "customer_data"

        return SupplierProfileInsights(
            extraction_mode="rules_only",
            confidence=0.72
            if any([source_urls, security_signals, compliance_signals, legal_signals, data_involvement])
            else 0.45,
            vendor_name="",
            company_summary="",
            products_services="",
            data_involvement=data_involvement,
            security_signals=tuple(security_signals[:6]),
            compliance_signals=tuple(compliance_signals[:6]),
            legal_signals=tuple(dict.fromkeys(legal_signals))[:6],
            source_urls=source_urls,
            missing_materials=(),
            recommended_focus="",
        )

    def _merge_profile_summary(self, rule_summary: str, supplier_profile: SupplierProfileInsights) -> str:
        segments = [
            rule_summary.strip(),
            supplier_profile.company_summary.strip(),
            supplier_profile.products_services.strip(),
        ]
        merged: list[str] = []
        for segment in segments:
            if not segment:
                continue
            if segment in merged:
                continue
            merged.append(segment)
        return "?".join(merged)[:500]

    def _serialize_supplier_profile(
        self, supplier_profile: SupplierProfileInsights | None
    ) -> SupplierProfileRead | None:
        if supplier_profile is None:
            return None
        return SupplierProfileRead(
            extraction_mode=supplier_profile.extraction_mode,
            confidence=supplier_profile.confidence,
            vendor_name=supplier_profile.vendor_name,
            company_summary=supplier_profile.company_summary,
            products_services=supplier_profile.products_services,
            data_involvement=supplier_profile.data_involvement,
            security_signals=list(supplier_profile.security_signals),
            compliance_signals=list(supplier_profile.compliance_signals),
            legal_signals=list(supplier_profile.legal_signals),
            source_urls=list(supplier_profile.source_urls),
            missing_materials=list(supplier_profile.missing_materials),
            recommended_focus=supplier_profile.recommended_focus,
        )

    def _prepare_procurement_review_inputs(
        self,
        project: ProcurementProject,
        materials: list[ProcurementMaterialText],
        draft: ProcurementAgentVendorDraft,
        supplier_profile: SupplierProfileInsights | None = None,
    ) -> tuple[ProcurementMaterialGate, list[ProcurementRequirementCheck], SupplierDossier]:
        material_gate = self._evaluate_procurement_material_gate(materials, draft, supplier_profile=supplier_profile)
        supplier_dossier = self._build_supplier_dossier(project, materials, draft, supplier_profile=supplier_profile)
        requirement_checks = self._build_procurement_requirement_checks(
            project,
            materials,
            draft,
            supplier_dossier,
            supplier_profile=supplier_profile,
        )
        return material_gate, requirement_checks, supplier_dossier

    def _classify_material_types(self, material: ProcurementMaterialText) -> tuple[str, ...]:
        text = f"{material.name}\n{material.text}".lower()
        matched: list[str] = []

        if any(
            token in text
            for token in [
                "营业执照",
                "统一社会信用代码",
                "法定代表人",
                "bank account",
                "tax registration",
                "audit report",
                "company name",
                "legal entity",
                "inc.",
                "ltd",
                "llc",
                "corp",
                "co., ltd",
            ]
        ):
            matched.append("supplier_identity")

        if self._find_valid_source_urls(text) or any(
            token in text for token in ["官网", "official site", "company website"]
        ):
            matched.append("public_source")

        if any(
            token in text
            for token in [
                "saas",
                "software",
                "platform",
                "api",
                "integration",
                "工单",
                "客服",
                "ticket",
                "dashboard",
                "产品介绍",
                "服务说明",
                "product overview",
                "service overview",
                "whitepaper",
            ]
        ):
            matched.append("product_service")

        if any(
            token in text
            for token in [
                "报价",
                "quote",
                "pricing",
                "费用",
                "fee",
                "商业方案",
                "proposal",
                "sow",
                "poc",
                "采购说明",
                "采购用途",
                "使用场景",
            ]
        ):
            matched.append("commercial")

        if any(
            token in text
            for token in [
                "安全",
                "security",
                "iso27001",
                "soc 2",
                "soc2",
                "privacy",
                "隐",
                "penetration",
                "encryption",
                "questionnaire",
                "白皮书",
                "compliance",
                "合规",
                "数据处理说明",
                "安全合规说明",
            ]
        ):
            matched.append("security_compliance")

        if any(token in text for token in ["系统对接说明", "系统对接", "接口", "权限", "sso", "webhook", "sdk"]):
            matched.append("technical_integration")

        if any(
            token in text
            for token in [
                "合同",
                "协议",
                "msa",
                "dpa",
                "条款",
                "审计权",
                "责任上限",
                "赔偿",
                "incident notice",
                "security incident",
                "data processing",
                "subprocessor",
                "分包",
                "子处理",
            ]
        ):
            matched.append("contract_terms")

        if self._looks_like_academic_material(material.name, material.text):
            return ("irrelevant",)
        if not matched:
            return ("irrelevant",)
        return tuple(dict.fromkeys(matched))

    def _find_valid_source_urls(self, text: str) -> tuple[str, ...]:
        found = re.findall(r"(?:https?://|ttps?://)[^\s)>\"]+", text or "")
        urls: list[str] = []
        for raw_url in found:
            url = raw_url.rstrip(".,;)]}")
            if url.startswith("ttp://") or url.startswith("ttps://"):
                url = f"h{url}"
            if self._looks_like_social_source(url) or self._looks_like_academic_source(url):
                continue
            urls.append(url)
        return tuple(dict.fromkeys(urls))

    def _looks_like_social_source(self, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return any(
            domain in host
            for domain in [
                "social.example.com",
                "douyin.com",
                "xiaohongshu.com",
                "xhslink.com",
                "bilibili.com",
                "weixin.qq.com",
                "mp.weixin.qq.com",
                "weibo.com",
                "tiktok.com",
                "instagram.com",
                "facebook.com",
            ]
        )

    def _looks_like_academic_source(self, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return any(
            domain in host
            for domain in [
                "doi.org",
                "arxiv.org",
                "sciencedirect.com",
                "springer.com",
                "ieee.org",
                "acm.org",
                "nature.com",
                "researchgate.net",
            ]
        )

    def _looks_like_academic_material(self, name: str, text: str) -> bool:
        lowered = f"{name}\n{text}".lower()
        academic_tokens = [
            "abstract",
            "keywords",
            "introduction",
            "references",
            "citation",
            "doi",
            "journal",
            "conference",
            "论文",
            "摘要",
            "参考文献",
            "基金项目",
        ]
        return sum(1 for token in academic_tokens if token in lowered) >= 2

    def _is_placeholder_vendor_name(self, vendor_name: str) -> bool:
        normalized = re.sub(r"\s+", " ", (vendor_name or "")).strip().lower()
        if len(normalized) < 3:
            return True
        if normalized in {
            "待确认供应商",
            "未确认供应商",
            "未知供应商",
            "待定供应商",
            "tbd",
            "unknown",
            "unknown vendor",
        }:
            return True
        if re.fullmatch(r"(page|document|scan|image|screenshot|file)[\s_-]*\d*", normalized):
            return True
        if any(token in normalized for token in ["待确认", "未确认", "未知"]):
            return True
        return bool(
            re.fullmatch(
                r"(?:供应商)?(?:报价|白皮书|合同|协议|附件|扫描件|截图|paper|report)"
                r"(?:文件|材料|文档)?[\s_-]*\d*",
                normalized,
            )
        )

    def _looks_like_unreliable_source_platform(self, source_platform: str) -> bool:
        normalized = re.sub(r"\s+", "", (source_platform or "").strip().lower())
        if not normalized:
            return False
        return any(
            token in normalized
            for token in [
                "社交平台",
                "朋友圈",
                "短视频",
                "小红书",
                "抖音",
                "微博",
                "公众号",
                "微信",
                "转发",
                "转载",
                "合作伙伴转发",
                "social",
                "wechat",
                "weibo",
                "douyin",
                "xhs",
            ]
        )

    def _evaluate_procurement_material_gate(
        self,
        materials: list[ProcurementMaterialText],
        draft: ProcurementAgentVendorDraft,
        supplier_profile: SupplierProfileInsights | None = None,
    ) -> ProcurementMaterialGate:
        if not materials:
            return ProcurementMaterialGate(
                decision="fail",
                relevance_score=0.0,
                blocking_reasons=("未提供供应商表格信息。",),
            )

        matched_types: list[str] = []
        valid_source_urls: list[str] = []
        irrelevant_count = 0
        academic_count = 0
        social_only_count = 0

        for material in materials:
            classified = self._classify_material_types(material)
            if classified == ("irrelevant",):
                irrelevant_count += 1
            matched_types.extend(item for item in classified if item != "irrelevant")
            if self._looks_like_academic_material(material.name, material.text):
                academic_count += 1
            urls = self._find_valid_source_urls(material.text)
            if urls:
                valid_source_urls.extend(urls)
            raw_urls = re.findall(r"https?://[^\s)>\"]+", material.text or "")
            if raw_urls and not urls:
                social_only_count += 1

        if (
            draft.source_url
            and not self._looks_like_social_source(draft.source_url)
            and not self._looks_like_academic_source(draft.source_url)
        ):
            valid_source_urls.append(draft.source_url)
        if supplier_profile:
            for url in supplier_profile.source_urls:
                if not self._looks_like_social_source(url) and not self._looks_like_academic_source(url):
                    valid_source_urls.append(url)

        matched_types = list(dict.fromkeys(matched_types))
        valid_source_urls = list(dict.fromkeys(valid_source_urls))
        vendor_name = draft.vendor_name or (supplier_profile.vendor_name if supplier_profile else "")
        vendor_name_valid = bool(vendor_name.strip()) and not self._is_placeholder_vendor_name(vendor_name)
        subject_evidence = bool(
            vendor_name_valid or valid_source_urls or {"supplier_identity", "public_source"}.intersection(matched_types)
        )
        capability_evidence = bool({"product_service", "commercial"}.intersection(matched_types))

        blocking_reasons: list[str] = []
        if irrelevant_count == len(materials):
            blocking_reasons.append("供应商信息不足，未识别到主体名称、公开来源或产品服务说明。")
        if academic_count == len(materials):
            blocking_reasons.append("当前信息更像论文或研究资料，不能作为供应商准入依据。")
        if self._looks_like_unreliable_source_platform(draft.source_platform) or (
            draft.source_url and self._looks_like_social_source(draft.source_url)
        ):
            blocking_reasons.append("当前来源平台更像社交平台、转发渠道或不可追溯来源，建议补充官网或正式公开来源。")
        if social_only_count == len(materials) and not valid_source_urls:
            blocking_reasons.append("当前仅识别到社交平台或不可追溯来源，不能单独作为准入依据。")
        if vendor_name.strip() and not vendor_name_valid:
            blocking_reasons.append("无法确认供应商主体身份，当前供应商名称像占位信息或待确认名称。")
        if not subject_evidence:
            blocking_reasons.append("无法确认供应商主体身份，缺少主体名称或可追溯公开来源。")
        if not capability_evidence:
            blocking_reasons.append("无法确认供应商产品或服务能力，缺少产品说明、使用场景或报价信息。")

        evidence_hits = 0
        evidence_hits += 1 if vendor_name_valid else 0
        evidence_hits += 1 if valid_source_urls else 0
        evidence_hits += 1 if subject_evidence else 0
        evidence_hits += 1 if capability_evidence else 0
        evidence_hits += min(len(matched_types), 4)
        relevance_score = round(min(evidence_hits / 8, 1.0), 2)

        return ProcurementMaterialGate(
            decision="pass" if not blocking_reasons else "fail",
            relevance_score=relevance_score,
            matched_material_types=tuple(matched_types),
            blocking_reasons=tuple(dict.fromkeys(blocking_reasons)),
        )

    def _build_supplier_dossier(
        self,
        project: ProcurementProject,
        materials: list[ProcurementMaterialText],
        draft: ProcurementAgentVendorDraft,
        supplier_profile: SupplierProfileInsights | None = None,
    ) -> SupplierDossier:
        combined_text = "\n\n".join(item.text for item in materials)
        vendor_name = (draft.vendor_name or (supplier_profile.vendor_name if supplier_profile else "")).strip()
        lowered = combined_text.lower()

        legal_entity = ""
        legal_match = re.search(
            r"([A-Z][A-Za-z0-9 .,&-]{2,80}(?:Ltd|Limited|LLC|Inc|Corp|Corporation|Company))",
            combined_text,
            flags=re.IGNORECASE,
        )
        if legal_match:
            legal_entity = legal_match.group(1).strip(" :;,.??")
        elif vendor_name:
            legal_entity = vendor_name

        source_urls = list(self._find_valid_source_urls(combined_text))
        if (
            draft.source_url
            and draft.source_url not in source_urls
            and not self._looks_like_social_source(draft.source_url)
            and not self._looks_like_academic_source(draft.source_url)
        ):
            source_urls.append(draft.source_url)
        if supplier_profile:
            for url in supplier_profile.source_urls:
                if (
                    url not in source_urls
                    and not self._looks_like_social_source(url)
                    and not self._looks_like_academic_source(url)
                ):
                    source_urls.append(url)

        if any(token in lowered for token in ["saas", "cloud", "hosting", "multi-tenant"]):
            service_model = "software_saas"
        elif draft.requires_system_integration:
            service_model = "software_platform"
        elif any(token in lowered for token in ["api", "platform", "integration", "sdk"]):
            service_model = "software_platform"
        else:
            service_model = "software_or_service"

        if project.data_scope and project.data_scope != "none":
            data_access_level = project.data_scope
        elif draft.handles_company_data:
            data_access_level = "customer_data"
        elif any(
            token in lowered
            for token in [
                "personal information",
                "personal data",
                "customer data",
                "data processing",
                "api",
                "saas",
                "login",
                "account",
                "客户数据",
                "个人信息",
                "账号",
                "日志",
                "附件",
            ]
        ):
            data_access_level = "customer_data"
        else:
            data_access_level = "none"

        hosting_region = ""
        hosting_patterns = [
            (
                "mainland_china",
                r"(mainland china|china mainland|beijing region|shanghai region|cn-north|cn-east|中国大陆|境内|北京|上海)",
            ),
            ("china", r"(china|domestic deployment|中国)"),
            ("singapore", r"(singapore|新加坡)"),
            ("united_states", r"(united states|us-east|us-west|美国)"),
            ("europe", r"(eu|europe|frankfurt|ireland|欧盟|欧洲|法兰克福|爱尔兰)"),
        ]
        for label, pattern in hosting_patterns:
            if re.search(pattern, combined_text, flags=re.IGNORECASE):
                hosting_region = label
                break

        subprocessor_signal = (
            "mentioned"
            if any(
                token in lowered
                for token in [
                    "subprocessor",
                    "subprocessors",
                    "third-party processor",
                    "outsourced processing",
                    "子处理",
                    "分包",
                    "外包处理",
                ]
            )
            or draft.requires_system_integration
            else "not_mentioned"
        )

        security_signal_summary: list[str] = []
        if supplier_profile:
            security_signal_summary.extend(list(supplier_profile.security_signals))
        for token, label in [
            ("iso27001", "ISO27001"),
            ("soc2", "SOC2"),
            ("soc 2", "SOC2"),
            ("penetration", "penetration testing"),
            ("encryption", "encryption capability"),
            ("加密", "encryption capability"),
            ("权限", "access control"),
            ("日志", "audit logging"),
            ("incident", "security incident response"),
            ("事件", "security incident response"),
            ("privacy", "privacy statement"),
            ("隐私", "privacy statement"),
        ]:
            if token in lowered and label not in security_signal_summary:
                security_signal_summary.append(label)

        return SupplierDossier(
            vendor_name=vendor_name,
            legal_entity=legal_entity,
            service_model=service_model,
            source_urls=tuple(source_urls[:4]),
            data_access_level=data_access_level,
            hosting_region=hosting_region,
            subprocessor_signal=subprocessor_signal,
            security_signal_summary=tuple(security_signal_summary[:6]),
        )

    def _is_data_related_supplier(
        self,
        project: ProcurementProject,
        supplier_dossier: SupplierDossier,
        combined_text: str,
        supplier_profile: SupplierProfileInsights | None = None,
    ) -> bool:
        if (project.data_scope or "none") != "none":
            return True
        if supplier_dossier.data_access_level not in {"none", "unknown", ""}:
            return True
        lowered = combined_text.lower()
        if any(
            token in lowered
            for token in [
                "saas",
                "api",
                "customer data",
                "personal information",
                "data processing",
                "hosting",
                "cloud service",
                "宸ュ崟",
                "鐧诲綍",
                "为信息",
                "瀹㈡埛鏁版嵁",
            ]
        ):
            return True
        return bool(supplier_profile and supplier_profile.data_involvement.strip())

    def _build_procurement_requirement_checks(
        self,
        project: ProcurementProject,
        materials: list[ProcurementMaterialText],
        draft: ProcurementAgentVendorDraft,
        supplier_dossier: SupplierDossier,
        supplier_profile: SupplierProfileInsights | None = None,
    ) -> list[ProcurementRequirementCheck]:
        material_types = {item.name: set(self._classify_material_types(item)) for item in materials}

        def evidence_titles(predicate) -> tuple[str, ...]:
            titles = [name for name, kinds in material_types.items() if predicate(name, kinds)]
            return tuple(titles[:4])

        checks: list[ProcurementRequirementCheck] = []
        checks.append(
            ProcurementRequirementCheck(
                key="supplier_identity",
                label="供应商名称/主体信息",
                status="pass"
                if bool(
                    supplier_dossier.legal_entity
                    or evidence_titles(lambda _n, kinds: "supplier_identity" in kinds)
                    or (draft.vendor_name and not self._is_placeholder_vendor_name(draft.vendor_name))
                )
                else "missing",
                evidence_titles=evidence_titles(lambda _n, kinds: "supplier_identity" in kinds),
                detail="表格中至少需要明确供应商名称或可确认的主体信息。",
            )
        )
        checks.append(
            ProcurementRequirementCheck(
                key="service_capability",
                label="供应商服务简介",
                status="pass" if bool(draft.profile_summary.strip()) else "missing",
                evidence_titles=evidence_titles(lambda _n, kinds: "product_service" in kinds or "commercial" in kinds),
                detail="表格中需要说明供应商提供的产品、服务范围或核心能力。",
            )
        )
        checks.append(
            ProcurementRequirementCheck(
                key="public_source",
                label="可追溯公开来源",
                status="pass" if supplier_dossier.source_urls else "missing",
                evidence_titles=evidence_titles(lambda _n, kinds: "public_source" in kinds),
                detail="表格中至少需要官网或其他可追溯公开来源，社交平台和论文链接不能单独作为依据。",
            )
        )
        checks.append(
            ProcurementRequirementCheck(
                key="procurement_context",
                label="采购用途/商务背景",
                status="pass" if bool(project.summary.strip()) else "missing",
                evidence_titles=evidence_titles(lambda _n, kinds: "commercial" in kinds),
                detail="项目表单中需要说明为何采购该供应商、业务场景和采购背景。",
            )
        )
        checks.append(
            ProcurementRequirementCheck(
                key="supplier_contact_email",
                label="供应商联系邮箱",
                status="pass" if bool(draft.contact_email.strip()) else "missing",
                detail="表格中需要一个可用于采购或法务跟进的供应商联系邮箱。",
            )
        )
        checks.append(
            ProcurementRequirementCheck(
                key="commercial_quote",
                label="报价或预计合作金额",
                status="pass" if draft.quoted_amount > 0 else "missing",
                detail="表格中需要提供报价或预计合作金额，用于判断商务可行性和预算匹配度。",
            )
        )
        if draft.handles_company_data or draft.requires_system_integration:
            combined_text = "\n".join(
                [
                    *(material.text for material in materials),
                    draft.procurement_notes,
                    draft.data_processing_description,
                    draft.integration_description,
                    draft.security_compliance_description,
                ]
            ).lower()
            data_material_checks = (
                (
                    "security_materials",
                    "安全问卷或安全白皮书",
                    (
                        "安全问卷",
                        "安全白皮书",
                        "security questionnaire",
                        "security whitepaper",
                        "iso27001",
                        "soc 2",
                        "soc2",
                    ),
                    "涉及数据或系统接入时，需要安全问卷、安全白皮书或等价安全能力材料。",
                ),
                (
                    "data_processing_materials",
                    "数据处理说明或隐私/DPA材料",
                    ("数据处理说明", "隐私政策", "dpa", "data processing", "privacy policy", "个人信息保护"),
                    "需要说明数据处理目的、范围和责任，或提供隐私/DPA材料。",
                ),
                (
                    "hosting_and_data_flow",
                    "数据存储/部署/数据流说明",
                    (
                        "部署区域",
                        "部署位置",
                        "存储地点",
                        "备份位置",
                        "数据流",
                        "hosting region",
                        "data flow",
                        "data residency",
                    ),
                    "需要明确数据存储、部署、备份位置或主要数据流。",
                ),
                (
                    "incident_notification",
                    "安全事件通知承诺",
                    ("安全事件通知", "事件通知", "通知时限", "升级联系人", "incident notification", "incident notice"),
                    "需要安全事件通知时限、升级方式或明确联系人。",
                ),
            )
            for key, label, signals, detail in data_material_checks:
                checks.append(
                    ProcurementRequirementCheck(
                        key=key,
                        label=label,
                        status="pass" if any(signal in combined_text for signal in signals) else "missing",
                        evidence_titles=evidence_titles(
                            lambda _n, kinds: bool(
                                {"data_security", "technical_integration", "security_compliance"} & kinds
                            )
                        ),
                        detail=detail,
                    )
                )
        return checks

    def _derive_procurement_precheck_recommendation(
        self,
        material_gate: ProcurementMaterialGate,
        requirement_checks: list[ProcurementRequirementCheck],
    ) -> str:
        missing_required = [check for check in requirement_checks if check.required and check.status != "pass"]
        hard_reject_markers = (
            "供应商信息不足",
            "论文或研究资料",
            "社交平台",
            "不可追溯来源",
            "不能单独作为准入依据",
        )
        if missing_required and not any(
            marker in reason for reason in material_gate.blocking_reasons for marker in hard_reject_markers
        ):
            return "needs_required_info"
        if material_gate.decision != "pass":
            return "reject_invalid_supplier_info"
        return "review_ready"

    def _extract_dossier_risk_flags(self, supplier_dossier: SupplierDossier) -> list[str]:
        risk_flags: list[str] = []
        if supplier_dossier.data_access_level not in {"none", "unknown", ""} and not supplier_dossier.hosting_region:
            risk_flags.append("unknown_data_residency")
        if supplier_dossier.subprocessor_signal == "mentioned":
            risk_flags.append("unclear_subprocessor_arrangements")
        return risk_flags

    def _extract_procurement_hard_risk_flags(
        self,
        review,
        material_gate: ProcurementMaterialGate,
        supplier_dossier: SupplierDossier,
    ) -> list[str]:
        hard_flags = list(self._extract_dossier_risk_flags(supplier_dossier))
        contract_flag_set = {
            "missing_audit_rights",
            "missing_security_incident_notice",
            "missing_data_processing_terms",
            "liability_cap_weakened",
        }
        has_contract_material = "contract_terms" in set(material_gate.matched_material_types)
        for flag in self._extract_risk_flags(review):
            if flag in {"unknown_data_residency", "unclear_subprocessor_arrangements"}:
                hard_flags.append(flag)
                continue
            if flag in contract_flag_set and has_contract_material:
                hard_flags.append(flag)
        return list(dict.fromkeys(hard_flags))

    def _build_tool_call_read(
        self,
        *,
        tool_name: str,
        purpose: str,
        status: str,
        input_summary: str,
        output_summary: str,
    ) -> ToolCallRead:
        return ToolCallRead(
            tool_name=tool_name,
            purpose=purpose,
            status=status,
            input_summary=input_summary,
            output_summary=output_summary,
        )

    def _build_procurement_precheck_tool_trace(
        self,
        *,
        material_gate: ProcurementMaterialGate,
        requirement_checks: list[ProcurementRequirementCheck],
        supplier_dossier: SupplierDossier,
    ) -> list[ToolCallRead]:
        missing_required = [check.label for check in requirement_checks if check.required and check.status != "pass"]
        return [
            self._build_tool_call_read(
                tool_name="build_supplier_dossier",
                purpose="根据供应商表格信息提炼主体、服务模型、数据接触和风险画像。",
                status="success",
                input_summary=f"vendor={supplier_dossier.vendor_name or 'unknown'}",
                output_summary=(
                    f"主体={supplier_dossier.legal_entity or 'unknown'} "
                    f"服务模型={supplier_dossier.service_model or 'unknown'} "
                    f"数据级别={supplier_dossier.data_access_level}"
                ),
            ),
            self._build_tool_call_read(
                tool_name="check_supplier_info_gate",
                purpose="判断供应商表格信息是否足够支撑正式制度审查。",
                status="success" if material_gate.decision == "pass" else "fail",
                input_summary=f"matched_types={len(material_gate.matched_material_types)}",
                output_summary=(
                    f"decision={material_gate.decision} "
                    f"relevance={material_gate.relevance_score} "
                    f"blockers={'; '.join(material_gate.blocking_reasons[:2]) or 'none'}"
                ),
            ),
            self._build_tool_call_read(
                tool_name="check_required_info",
                purpose="核对供应商审查所需的关键表格字段是否齐备。",
                status="success" if not missing_required else "warn",
                input_summary=f"required_checks={len([check for check in requirement_checks if check.required])}",
                output_summary=("missing=" + (", ".join(missing_required[:4]) if missing_required else "none")),
            ),
        ]

    def _merge_procurement_tool_trace(
        self,
        review: QueryResponse,
        *,
        material_gate: ProcurementMaterialGate,
        requirement_checks: list[ProcurementRequirementCheck],
        supplier_dossier: SupplierDossier,
    ) -> QueryResponse:
        precheck_trace = self._build_procurement_precheck_tool_trace(
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            supplier_dossier=supplier_dossier,
        )
        merged_trace = [*precheck_trace, *list(review.tool_calls or [])]
        debug_summary = dict(review.debug_summary or {})
        debug_summary["tool_calls"] = [item.model_dump() for item in merged_trace]
        debug_summary["procurement_tool_trace"] = [item.model_dump() for item in merged_trace]
        debug_summary["material_gate"] = {
            "decision": material_gate.decision,
            "relevance_score": material_gate.relevance_score,
            "matched_material_types": list(material_gate.matched_material_types),
            "blocking_reasons": list(material_gate.blocking_reasons),
        }
        debug_summary["requirement_checks"] = [
            {
                "key": check.key,
                "label": check.label,
                "status": check.status,
                "required": check.required,
                "evidence_titles": list(check.evidence_titles),
                "detail": check.detail,
            }
            for check in requirement_checks
        ]
        debug_summary["supplier_dossier"] = {
            "vendor_name": supplier_dossier.vendor_name,
            "legal_entity": supplier_dossier.legal_entity,
            "service_model": supplier_dossier.service_model,
            "source_urls": list(supplier_dossier.source_urls),
            "data_access_level": supplier_dossier.data_access_level,
            "hosting_region": supplier_dossier.hosting_region,
            "subprocessor_signal": supplier_dossier.subprocessor_signal,
            "security_signal_summary": list(supplier_dossier.security_signal_summary),
        }
        review.tool_calls = merged_trace
        review.debug_summary = debug_summary
        return review

    def _attach_procurement_precheck_evidence(
        self,
        db: Session,
        *,
        review: QueryResponse,
        query: str,
        retrieval_context: dict[str, object] | None = None,
        user_role: str,
        top_k: int,
    ) -> QueryResponse:
        plan = self.agent_service.llm_client.build_retrieval_plan(
            query,
            "procurement_fit_review",
            max(1, min(int(top_k), 10)),
            retrieval_context or {},
        )
        document_hints = list(plan.get("document_hints", []))
        for hint in ("供应商准入", "供应商背景核验", "可追溯公开来源", "主体信息", "常见问答"):
            if hint not in document_hints:
                document_hints.append(hint)
        plan["document_hints"] = document_hints

        retrieved, retrieval_debug = self.agent_service.retrieval_service.retrieve(
            db,
            query=query,
            user_role=user_role,
            top_k=max(1, min(int(top_k), 10)),
            plan=plan,
        )
        citations = self.agent_service.retrieval_service.to_citations(retrieved)
        retrieval_trace = self._build_tool_call_read(
            tool_name="retrieve_procurement_knowledge",
            purpose="预检未通过时仍召回采购制度依据，供采购查看风险原因和补充方向。",
            status="success" if citations else "warn",
            input_summary=f"query={query[:80]} top_k={plan.get('top_k')}",
            output_summary=f"召回 {len(retrieved)} 个片段，生成 {len(citations)} 条引用",
        )

        merged_trace = [*list(review.tool_calls or []), retrieval_trace]
        debug_summary = dict(review.debug_summary or {})
        debug_summary["retrieval_plan"] = plan
        debug_summary["retrieval"] = retrieval_debug
        debug_summary["tool_calls"] = [item.model_dump() for item in merged_trace]
        debug_summary["procurement_tool_trace"] = [item.model_dump() for item in merged_trace]
        review.citations = citations
        review.tool_calls = merged_trace
        review.debug_summary = debug_summary
        return review

    def _finalize_procurement_tool_trace(
        self,
        review: QueryResponse,
        *,
        assessment: StructuredReviewRead,
    ) -> QueryResponse:
        merged_trace = [*list(review.tool_calls or [])]
        merged_trace.append(
            self._build_tool_call_read(
                tool_name="synthesize_procurement_decision",
                purpose="根据信息预检结果、知识证据和风险信号生成采购结构化结论。",
                status="success",
                input_summary=f"citations={len(review.citations or [])}",
                output_summary=f"recommendation={assessment.recommendation} legal_handoff={assessment.legal_handoff_recommendation}",
            )
        )
        debug_summary = dict(review.debug_summary or {})
        debug_summary["tool_calls"] = [item.model_dump() for item in merged_trace]
        debug_summary["procurement_tool_trace"] = [item.model_dump() for item in merged_trace]
        review.tool_calls = merged_trace
        review.debug_summary = debug_summary
        return review
