from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from app.models.entities import (
    Document,
    IndexingTaskStatus,
    ProcurementProject,
    ProcurementStage,
    ProjectArtifact,
    VendorCandidate,
)
from app.schemas.chat import QueryResponse
from app.schemas.common import Citation, ToolCallRead
from app.schemas.project import (
    LegalHandoffRead,
    StructuredCheckItemRead,
    StructuredEvidenceRead,
    StructuredReviewRead,
)
from app.services.legal.clause_rules import LEGAL_CLAUSE_RULES, find_clause_snippet, has_weak_clause_signal


class LegalAnalysisMixin:
    def _sync_legal_review_handoff_state(
        self,
        db: Session,
        project: ProcurementProject,
        vendor: VendorCandidate,
    ) -> None:
        if project.current_stage != ProcurementStage.legal_review.value:
            return
        contract_summary = self._vendor_contact_summary(vendor)
        for task in self.repository.list_tasks(db, project.id):
            if task.stage != ProcurementStage.legal_review.value or not task.required:
                continue
            task.details = (
                "请先确认已上传我方采购合同与对方修改后的采购合同，再运行法务红线审查。"
                f" 当前供应商信息：{contract_summary}"
            )
        for artifact in self.repository.list_artifacts(db, project.id):
            if artifact.stage != ProcurementStage.legal_review.value:
                continue
            if artifact.artifact_type in self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES:
                artifact.linked_vendor_id = vendor.id
                artifact.direction = "internal"
                artifact.notes = "请上传本公司采购合同版本，作为法务红线对比的基准文本。"
            elif artifact.artifact_type in self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES:
                artifact.linked_vendor_id = vendor.id
                artifact.direction = "inbound"
                artifact.notes = "请上传对方修改后的采购合同版本，系统将与我方合同做逐条对比。"

    def _build_default_legal_review_context(
        self,
        db: Session,
        project: ProcurementProject,
        vendor: VendorCandidate,
        *,
        contract_comparison: dict[str, object] | None = None,
    ) -> dict[str, object]:
        vendor_name = vendor.vendor_name.strip() or "当前供应商"
        artifacts = self.repository.list_artifacts(db, project.id)
        our_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        counterparty_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        our_title = self._legal_artifact_document_title(db, our_artifact, fallback_title="我方采购合同")
        counterparty_title = self._legal_artifact_document_title(
            db, counterparty_artifact, fallback_title="对方修改后的采购合同"
        )
        compact_differences = self._legal_compact_difference_summary(contract_comparison or {})
        semantic_differences = self._legal_semantic_difference_summary(contract_comparison or {})
        key_snippets = self._legal_compact_evidence_summary(contract_comparison or {})
        retrieval_topics = self._legal_retrieval_topics(contract_comparison or {})
        project_context = self._legal_project_context_summary(project)
        return {
            "review_node": "legal_contract_redline_review",
            "project": {
                "name": project.title,
                "category": project.category,
                "budget_amount": float(project.budget_amount or 0),
                "data_scope": project.data_scope or "",
                "our_contract": our_title,
                "counterparty_contract": counterparty_title,
            },
            "supplier": {
                "vendor_name": vendor_name,
            },
            "business_context": [item.strip() for item in re.split(r"[；;|]", project_context) if item.strip()],
            "clause_differences": [item.strip() for item in re.split(r"[；;|]", compact_differences) if item.strip()],
            "clause_descriptions": [item.strip() for item in re.split(r"[；;|]", semantic_differences) if item.strip()],
            "contract_snippets": [item.strip() for item in key_snippets.split("|") if item.strip()],
            "focus_terms": [item.strip() for item in re.split(r"[、,，;；|]", retrieval_topics) if item.strip()],
            "document_hints": ["法务核心", "合同边界", "模板要求", "风险处理", "审查说明"],
        }

    def _build_default_legal_review_query(
        self,
        db: Session,
        project: ProcurementProject,
        vendor: VendorCandidate,
        *,
        contract_comparison: dict[str, object] | None = None,
    ) -> dict[str, object]:
        context = self._build_default_legal_review_context(
            db,
            project,
            vendor,
            contract_comparison=contract_comparison,
        )
        return self._render_legal_review_query(context)

    @staticmethod
    def _render_legal_review_query(context: dict[str, object]) -> str:
        project = context.get("project") if isinstance(context.get("project"), dict) else {}
        supplier = context.get("supplier") if isinstance(context.get("supplier"), dict) else {}
        compact_differences = "；".join(
            str(item).strip() for item in context.get("clause_differences", []) if str(item).strip()
        )
        semantic_differences = "；".join(
            str(item).strip() for item in context.get("clause_descriptions", []) if str(item).strip()
        )
        key_snippets = " | ".join(
            str(item).strip() for item in context.get("contract_snippets", []) if str(item).strip()
        )
        retrieval_topics = "、".join(str(item).strip() for item in context.get("focus_terms", []) if str(item).strip())
        project_context = "；".join(
            str(item).strip() for item in context.get("business_context", []) if str(item).strip()
        )
        lines = [
            "法务合同红线审查",
            f"项目={project.get('name') or '未提供'}",
            f"供应商={supplier.get('vendor_name') or '当前供应商'}",
            f"我方合同={project.get('our_contract') or '我方采购合同'}",
            f"对方合同={project.get('counterparty_contract') or '对方修改后的采购合同'}",
            f"业务场景={project_context}",
            f"差异摘要={compact_differences or '未识别到明确缺失或弱化条款，按核心红线复核'}",
        ]
        if semantic_differences:
            lines.append(f"差异描述={semantic_differences}")
        if key_snippets:
            lines.append(f"合同片段={key_snippets}")
        lines.extend(
            [
                f"检索主题={retrieval_topics}",
                "审查关注=需要判断这些改动是否突破公司在赔付边界、监督核查、数据控制、服务承诺、付款安排或争议处理上的底线",
                "输出要求=结合合同差异和制度依据，给出风险原因、引用依据、建议动作；仅作为法务辅助审查，不替代最终法律意见",
            ]
        )
        return "\n".join(lines)

    def _legal_project_context_summary(self, project: ProcurementProject) -> str:
        parts: list[str] = []
        if project.summary:
            parts.append(project.summary.strip())
        data_scope_label = self._legal_data_scope_label(project.data_scope)
        if data_scope_label:
            parts.append(data_scope_label)
        budget_label = self._legal_budget_label(project.budget_amount)
        if budget_label:
            parts.append(budget_label)
        if project.category:
            parts.append(f"采购类型为{project.category}")
        return "；".join(list(dict.fromkeys(part for part in parts if part))[:5])

    @staticmethod
    def _legal_data_scope_label(data_scope: str) -> str:
        normalized = (data_scope or "").strip().lower()
        mapping = {
            "none": "当前项目原则上不涉及正式客户或生产业务数据",
            "customer_data": "项目会涉及客户服务记录、工单内容或相关业务数据",
            "employee_data": "项目会涉及员工或内部运营数据",
            "customer_support_data": "项目会涉及客服会话、工单附件和服务记录",
            "cross_border_customer_data": "项目会涉及跨境流转的客户服务或业务数据",
            "migration_data": "项目包含历史业务数据迁移和过渡期处理安排",
        }
        if not normalized:
            return ""
        return mapping.get(normalized, f"项目数据范围为{data_scope}")

    @staticmethod
    def _legal_budget_label(budget_amount: float | int | None) -> str:
        amount = float(budget_amount or 0)
        if amount <= 0:
            return ""
        if amount <= 50000:
            return "预算规模较小，属于试运行或轻量验证级别"
        if amount <= 300000:
            return "预算规模中等，需要兼顾交付效率与合同风险"
        return "预算规模较大，按正式采购和标准红线审查"

    def _legal_compact_difference_summary(self, comparison_view: dict[str, object]) -> str:
        entries: list[str] = []
        for label, key in (("缺失", "strict_missing_clauses"), ("弱化", "weakened_clauses")):
            clauses_by_doc = comparison_view.get(key, {})
            if not isinstance(clauses_by_doc, dict):
                continue
            for clauses in clauses_by_doc.values():
                if not isinstance(clauses, list):
                    continue
                for clause in clauses[:6]:
                    clause_name = str(clause).strip()
                    if clause_name:
                        entries.append(f"{clause_name}{label}")
        return "；".join(list(dict.fromkeys(entries))[:8])

    def _legal_semantic_difference_summary(self, comparison_view: dict[str, object]) -> str:
        entries: list[str] = []
        for label, key in (("缺失", "strict_missing_clauses"), ("弱化", "weakened_clauses")):
            clauses_by_doc = comparison_view.get(key, {})
            if not isinstance(clauses_by_doc, dict):
                continue
            for clauses in clauses_by_doc.values():
                if not isinstance(clauses, list):
                    continue
                for clause in clauses[:6]:
                    clause_name = str(clause).strip()
                    concern = self.LEGAL_CONCERN_DESCRIPTIONS.get(clause_name, clause_name)
                    if not concern:
                        continue
                    if label == "缺失":
                        entries.append(f"对方版本没有保留“{concern}”相关约束")
                    else:
                        entries.append(f"对方版本在“{concern}”方面做了更宽松的修改")
        return "；".join(list(dict.fromkeys(entries))[:6])

    def _legal_compact_evidence_summary(self, comparison_view: dict[str, object]) -> str:
        snippets: list[str] = []
        clause_evidence = comparison_view.get("clause_evidence", {})
        if not isinstance(clause_evidence, dict):
            return ""
        for clause_name, doc_map in clause_evidence.items():
            if not isinstance(doc_map, dict):
                continue
            for snippet in doc_map.values():
                text = re.sub(r"\s+", " ", str(snippet).strip())
                if not text:
                    continue
                snippets.append(text[:70])
                break
        return " | ".join(list(dict.fromkeys(snippets))[:4])

    def _legal_retrieval_topics(self, comparison_view: dict[str, object]) -> str:
        topics = ["云服务合同底线", "标准模板要求", "供应商回传修改处理"]
        focus_clauses = self._legal_focus_clauses(comparison_view)
        clause_topic_map = {
            "数据处理": "数据与安全边界",
            "安全事件通知": "事故响应与通知时效",
            "保密义务": "保密信息使用边界",
            "争议解决与适用法律": "争议处理与适用法律",
            "付款条款": "付款节奏与商业合理性",
            "服务水平": "服务承诺与违约责任",
            "审计权": "监督核查与证据配合",
            "责任上限": "责任承担范围",
            "赔偿责任": "违约或侵权后的赔付安排",
            "便利终止": "退出机制与提前解约",
        }
        for clause in focus_clauses:
            mapped = clause_topic_map.get(clause)
            if mapped:
                topics.append(mapped)
        return "、".join(list(dict.fromkeys(topics))[:6])

    def _legal_focus_clauses(self, comparison_view: dict[str, object]) -> list[str]:
        clauses: list[str] = []
        for key in ("blocking_clauses", "watch_clauses", "strict_missing_clauses", "weakened_clauses"):
            clauses_by_doc = comparison_view.get(key, {})
            if not isinstance(clauses_by_doc, dict):
                continue
            for values in clauses_by_doc.values():
                if not isinstance(values, list):
                    continue
                clauses.extend(str(item).strip() for item in values if str(item).strip())
        return list(dict.fromkeys(clauses))

    def _legal_artifact_document_title(
        self,
        db: Session,
        artifact: ProjectArtifact | None,
        *,
        fallback_title: str,
    ) -> str:
        if artifact is None or not artifact.document_id:
            return fallback_title
        document = db.get(Document, artifact.document_id)
        return document.title if document else artifact.title or fallback_title

    def _collect_legal_material_blockers(
        self,
        artifacts: list[ProjectArtifact],
        linked_vendor_id: str,
    ) -> list[str]:
        blockers: list[str] = []
        if not self._has_stage_artifact(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            linked_vendor_id,
        ):
            blockers.append("法务审查缺少我方采购合同。")
        if not self._has_stage_artifact(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
            linked_vendor_id,
        ):
            blockers.append("法务审查缺少对方修改后的采购合同。")
        contract_types = {
            *self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            *self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
        }
        for artifact in artifacts:
            if artifact.stage != ProcurementStage.legal_review.value:
                continue
            if linked_vendor_id and artifact.linked_vendor_id not in {"", linked_vendor_id}:
                continue
            if artifact.artifact_type not in contract_types:
                continue
            if artifact.status in {"provided", "approved"} and not artifact.document_id:
                blockers.append(f"{artifact.title} 尚未上传并完成索引。")
        return blockers

    def _ensure_legal_review_materials_ready(
        self,
        db: Session,
        project: ProcurementProject,
        vendor: VendorCandidate,
    ) -> None:
        artifacts = self.repository.list_artifacts(db, project.id)
        blockers = self._collect_legal_material_blockers(artifacts, vendor.id)
        contract_types = {
            *self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            *self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
        }
        for artifact in artifacts:
            if artifact.stage != ProcurementStage.legal_review.value:
                continue
            if artifact.linked_vendor_id not in {"", vendor.id}:
                continue
            if artifact.artifact_type not in contract_types:
                continue
            document = db.get(Document, artifact.document_id) if artifact.document_id else None
            if document is None or document.status != IndexingTaskStatus.indexed.value:
                blockers.append(f"{artifact.title} 尚未完成知识索引。")
        if blockers:
            raise ValueError("；".join(dict.fromkeys(blockers)))

    def _mark_legal_review_completed(
        self,
        db: Session,
        project: ProcurementProject,
        structured_review: StructuredReviewRead,
    ) -> None:
        for task in self.repository.list_tasks(db, project.id):
            if task.stage != ProcurementStage.legal_review.value or not task.required:
                continue
            task.status = "done"
            task.details = (
                f"法务红线审查已完成。建议动作：{structured_review.decision_suggestion or 'manual_review'}；"
                f"风险等级：{structured_review.risk_level}。"
            )

    def _build_legal_material_tool_trace(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        vendor: VendorCandidate,
    ) -> list[ToolCallRead]:
        artifacts = self.repository.list_artifacts(db, project.id)
        our_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        counterparty_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        return [
            self._build_tool_call_read(
                tool_name="load_our_contract",
                purpose="读取我方采购合同，为后续法务红线比对提供基准文本。",
                status="success" if our_artifact and our_artifact.document_id else "fail",
                input_summary=f"vendor={vendor.vendor_name}",
                output_summary=self._legal_artifact_summary(db, our_artifact, fallback_title="我方采购合同"),
            ),
            self._build_tool_call_read(
                tool_name="load_counterparty_contract",
                purpose="读取对方修改后的采购合同，为后续红线比对提供对照文本。",
                status="success" if counterparty_artifact and counterparty_artifact.document_id else "fail",
                input_summary=f"vendor={vendor.vendor_name}",
                output_summary=self._legal_artifact_summary(
                    db, counterparty_artifact, fallback_title="对方修改后的采购合同"
                ),
            ),
        ]

    def _legal_artifact_summary(
        self,
        db: Session,
        artifact: ProjectArtifact | None,
        *,
        fallback_title: str,
    ) -> str:
        if artifact is None:
            return f"{fallback_title} 缺失"
        if not artifact.document_id:
            return f"{artifact.title or fallback_title} 尚未绑定文件"
        document = db.get(Document, artifact.document_id)
        document_title = document.title if document else artifact.title or fallback_title
        return f"{document_title} 状态={artifact.status}"

    def _merge_legal_tool_trace(
        self,
        db: Session,
        *,
        review: QueryResponse,
        project: ProcurementProject,
        vendor: VendorCandidate,
        structured_review: StructuredReviewRead,
    ) -> QueryResponse:
        material_trace = self._build_legal_material_tool_trace(db, project=project, vendor=vendor)
        merged_trace = [*material_trace, *list(review.tool_calls or [])]
        merged_trace.append(
            self._build_tool_call_read(
                tool_name="synthesize_legal_decision",
                purpose="结合合同证据、红线依据和差异结果生成结构化法务结论。",
                status="success",
                input_summary=f"citations={len(review.citations or [])}",
                output_summary=f"recommendation={structured_review.recommendation} risk_level={structured_review.risk_level}",
            )
        )
        debug_summary = dict(review.debug_summary or {})
        debug_summary["tool_calls"] = [item.model_dump() for item in merged_trace]
        debug_summary["legal_tool_trace"] = [item.model_dump() for item in merged_trace]
        review.tool_calls = merged_trace
        review.debug_summary = debug_summary
        return review

    def _attach_legal_contract_comparison(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        vendor: VendorCandidate,
        review: QueryResponse,
        contract_comparison: dict[str, object] | None = None,
    ) -> QueryResponse:
        artifacts = self.repository.list_artifacts(db, project.id)
        our_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        counterparty_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        if (
            not our_artifact
            or not counterparty_artifact
            or not our_artifact.document_id
            or not counterparty_artifact.document_id
        ):
            return review

        document_ids = [our_artifact.document_id, counterparty_artifact.document_id]
        sections = self.agent_service.retrieval_service.fetch_document_sections(db, document_ids=document_ids)
        if not sections:
            return review

        our_title = self._legal_artifact_document_title(db, our_artifact, fallback_title="我方采购合同")
        counterparty_title = self._legal_artifact_document_title(
            db, counterparty_artifact, fallback_title="对方修改后的采购合同"
        )
        comparison_view = contract_comparison or self._compare_uploaded_legal_contracts(
            sections=sections,
            our_document_id=our_artifact.document_id,
            counterparty_document_id=counterparty_artifact.document_id,
            our_title=our_title,
            counterparty_title=counterparty_title,
        )

        debug_summary = dict(review.debug_summary or {})
        previous_comparison = debug_summary.get("comparison_view", {})
        if previous_comparison:
            debug_summary["retrieval_comparison_view"] = previous_comparison
            retrieval_flags = [str(item) for item in debug_summary.get("risk_flags", [])]
            if retrieval_flags:
                debug_summary["retrieval_risk_flags"] = retrieval_flags
        debug_summary["comparison_view"] = comparison_view
        debug_summary["legal_contract_documents"] = {
            "our_contract": our_title,
            "counterparty_contract": counterparty_title,
        }
        contract_flags = [str(item) for item in comparison_view.get("risk_flags", [])]
        debug_summary["risk_flags"] = list(dict.fromkeys(contract_flags))
        debug_summary["legal_contract_comparison_source"] = "uploaded_project_artifacts"

        existing_citation_keys = {(citation.document_id, citation.location) for citation in review.citations or []}
        contract_citations: list[Citation] = []
        for chunk in sections:
            if chunk.document_id not in set(document_ids):
                continue
            citation_key = (chunk.document_id, chunk.location)
            if citation_key in existing_citation_keys:
                continue
            contract_citations.append(
                Citation(
                    document_id=chunk.document_id,
                    document_title=chunk.document_title,
                    location=chunk.location,
                    snippet=chunk.content[:220],
                    score=1.0,
                    score_breakdown={"contract_compare": 1.0},
                )
            )
            existing_citation_keys.add(citation_key)
            if len(contract_citations) >= 4:
                break

        review.citations = [*contract_citations, *list(review.citations or [])][:8]
        review.debug_summary = debug_summary
        review.answer = self._build_legal_contract_final_answer(
            base_answer=review.answer,
            comparison_view=comparison_view,
            citations=review.citations,
        )
        return review

    def _build_uploaded_legal_contract_comparison(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        vendor: VendorCandidate,
    ) -> dict[str, object]:
        artifacts = self.repository.list_artifacts(db, project.id)
        our_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        counterparty_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        if (
            not our_artifact
            or not counterparty_artifact
            or not our_artifact.document_id
            or not counterparty_artifact.document_id
        ):
            return {}
        sections = self.agent_service.retrieval_service.fetch_document_sections(
            db,
            document_ids=[our_artifact.document_id, counterparty_artifact.document_id],
        )
        if not sections:
            return {}
        return self._compare_uploaded_legal_contracts(
            sections=sections,
            our_document_id=our_artifact.document_id,
            counterparty_document_id=counterparty_artifact.document_id,
            our_title=self._legal_artifact_document_title(db, our_artifact, fallback_title="我方采购合同"),
            counterparty_title=self._legal_artifact_document_title(
                db, counterparty_artifact, fallback_title="对方修改后的采购合同"
            ),
        )

    def _legal_comparison_query_lines(self, comparison_view: dict[str, object]) -> list[str]:
        lines: list[str] = []
        strict_missing = comparison_view.get("strict_missing_clauses", {})
        weakened = comparison_view.get("weakened_clauses", {})
        clause_evidence = comparison_view.get("clause_evidence", {})
        if isinstance(strict_missing, dict):
            for doc_title, clauses in list(strict_missing.items())[:2]:
                for clause in list(clauses)[:4]:
                    lines.append(f"- {doc_title} 缺失「{clause}」，需要查询该条款是否属于法务红线。")
        if isinstance(weakened, dict):
            for doc_title, clauses in list(weakened.items())[:2]:
                for clause in list(clauses)[:4]:
                    evidence = ""
                    if isinstance(clause_evidence, dict):
                        detail = clause_evidence.get(clause, {})
                        if isinstance(detail, dict):
                            evidence = str(detail.get(doc_title, ""))[:120]
                    suffix = f" 对方条款片段：{evidence}" if evidence else ""
                    lines.append(f"- {doc_title} 弱化「{clause}」，需要查询企业合同红线和处理建议。{suffix}")
        return lines[:8]

    def _build_legal_contract_final_answer(
        self,
        *,
        base_answer: str,
        comparison_view: dict[str, object],
        citations: list[Citation],
    ) -> str:
        difference_lines = self._legal_comparison_query_lines(comparison_view)
        risk_flags = [str(item) for item in comparison_view.get("risk_flags", [])]
        watch_lines: list[str] = []
        watch_clauses = comparison_view.get("watch_clauses", {})
        if isinstance(watch_clauses, dict):
            for doc_title, clauses in list(watch_clauses.items())[:2]:
                if clauses:
                    watch_lines.append(f"- {doc_title} 还存在观察项：{', '.join(list(clauses)[:4])}")
        if not difference_lines and not risk_flags:
            return base_answer
        citation_titles = list(dict.fromkeys(citation.document_title for citation in citations))
        lines = ["合同差异驱动审查结果："]
        if difference_lines:
            lines.append("识别到的关键差异：")
            lines.extend(difference_lines[:5])
        if risk_flags:
            lines.append("风险判断：")
            lines.extend(f"- {item}" for item in risk_flags[:5])
        if watch_lines:
            lines.append("补充观察项：")
            lines.extend(watch_lines[:3])
        if citation_titles:
            lines.append(f"已结合知识库依据：{'、'.join(citation_titles[:5])}。")
        lines.append(
            "建议动作：优先要求对方恢复被删除或弱化的核心红线条款；如对方坚持修改，应由法务人工确认是否接受该偏离。"
        )
        if base_answer:
            lines.extend(["", "RAG 召回依据摘要：", base_answer])
        return "\n".join(lines)

    def _compare_uploaded_legal_contracts(
        self,
        *,
        sections: list,
        our_document_id: str,
        counterparty_document_id: str,
        our_title: str,
        counterparty_title: str,
    ) -> dict[str, object]:
        our_text = "\n".join(chunk.content for chunk in sections if chunk.document_id == our_document_id)
        counterparty_text = "\n".join(
            chunk.content for chunk in sections if chunk.document_id == counterparty_document_id
        )
        clause_matrix: dict[str, dict[str, str]] = {}
        missing_clauses: dict[str, list[str]] = {counterparty_title: []}
        weakened_clauses: dict[str, list[str]] = {counterparty_title: []}
        blocking_clauses: dict[str, list[str]] = {counterparty_title: []}
        watch_clauses: dict[str, list[str]] = {counterparty_title: []}
        clause_evidence: dict[str, dict[str, str]] = {}
        risk_flags: list[str] = []

        for rule in self._legal_clause_rules():
            clause_name = rule["name"]
            patterns = list(rule["patterns"])
            weak_patterns = list(rule.get("weak_patterns", []))
            our_snippet = self._find_clause_snippet(our_text, patterns)
            counterparty_snippet = self._find_clause_snippet(counterparty_text, patterns)
            our_status = "存在" if our_snippet else "缺失"
            if not counterparty_snippet:
                counterparty_status = "缺失"
            elif self._has_weak_clause_signal(counterparty_snippet, weak_patterns):
                counterparty_status = "弱化"
            else:
                counterparty_status = "存在"

            if our_status == "缺失" and counterparty_status == "缺失":
                continue

            clause_matrix[clause_name] = {
                our_title: our_status,
                counterparty_title: counterparty_status,
            }
            clause_evidence[clause_name] = {
                our_title: our_snippet[:180],
                counterparty_title: counterparty_snippet[:180],
            }
            if counterparty_status == "缺失":
                missing_clauses[counterparty_title].append(clause_name)
                if rule.get("critical", True):
                    blocking_clauses[counterparty_title].append(clause_name)
                    risk_flags.append(
                        f"{counterparty_title} 缺少「{clause_name}」红线条款，建议退回采购补充或要求对方恢复。"
                    )
                else:
                    watch_clauses[counterparty_title].append(clause_name)
            elif counterparty_status == "弱化":
                weakened_clauses[counterparty_title].append(clause_name)
                if rule.get("critical", True):
                    blocking_clauses[counterparty_title].append(clause_name)
                    risk_flags.append(f"{counterparty_title} 弱化「{clause_name}」条款，建议法务重点复核。")
                else:
                    watch_clauses[counterparty_title].append(clause_name)

        missing_clauses = {title: clauses for title, clauses in missing_clauses.items() if clauses}
        weakened_clauses = {title: clauses for title, clauses in weakened_clauses.items() if clauses}
        blocking_clauses = {title: clauses for title, clauses in blocking_clauses.items() if clauses}
        watch_clauses = {title: clauses for title, clauses in watch_clauses.items() if clauses}
        combined_gaps: dict[str, list[str]] = {}
        for title in set(missing_clauses) | set(weakened_clauses):
            combined_gaps[title] = list(
                dict.fromkeys([*missing_clauses.get(title, []), *weakened_clauses.get(title, [])])
            )

        return {
            "documents": {
                our_title: [our_text[:180]],
                counterparty_title: [counterparty_text[:180]],
            },
            "clause_matrix": clause_matrix,
            "missing_clauses": combined_gaps,
            "strict_missing_clauses": missing_clauses,
            "weakened_clauses": weakened_clauses,
            "blocking_clauses": blocking_clauses,
            "watch_clauses": watch_clauses,
            "clause_evidence": clause_evidence,
            "risk_flags": list(dict.fromkeys(risk_flags)),
        }

    @staticmethod
    def _legal_clause_rules() -> list[dict[str, object]]:
        return [dict(rule) for rule in LEGAL_CLAUSE_RULES]

    @staticmethod
    def _find_clause_snippet(text: str, patterns: list[str]) -> str:
        return find_clause_snippet(text, patterns)

    @staticmethod
    def _has_weak_clause_signal(snippet: str, weak_patterns: list[str]) -> bool:
        return has_weak_clause_signal(snippet, weak_patterns)

    def _build_legal_structured_review(
        self,
        project: ProcurementProject,
        vendor: VendorCandidate,
        review,
    ) -> StructuredReviewRead:
        risk_flags = self._extract_risk_flags(review)
        blocking_risk_flags = [flag for flag in risk_flags if flag != "manual_follow_up_required"]
        watch_risk_flags = [flag for flag in risk_flags if flag == "manual_follow_up_required"]
        comparison_view = (
            review.debug_summary.get("comparison_view", {}) if isinstance(review.debug_summary, dict) else {}
        )
        blocking_clauses = comparison_view.get("blocking_clauses", {}) if isinstance(comparison_view, dict) else {}
        watch_clauses = comparison_view.get("watch_clauses", {}) if isinstance(comparison_view, dict) else {}
        blocking_details: list[str] = []
        watch_details: list[str] = []
        for doc_title, clauses in list(blocking_clauses.items())[:2]:
            if clauses:
                blocking_details.append(f"{doc_title} 存在关键条款风险：{', '.join(clauses[:4])}")
        for doc_title, clauses in list(watch_clauses.items())[:2]:
            if clauses:
                watch_details.append(f"{doc_title} 存在观察项：{', '.join(clauses[:4])}")
        clause_details = [*blocking_details, *watch_details]
        recommendation = "review_with_risks" if (blocking_risk_flags or blocking_details) else "recommend_proceed"
        if watch_details and recommendation == "recommend_proceed":
            recommendation = "needs_follow_up"
        if watch_risk_flags and recommendation == "recommend_proceed":
            recommendation = "needs_follow_up"
        if not review.citations and recommendation == "recommend_proceed":
            recommendation = "needs_follow_up"
        if blocking_risk_flags or blocking_details:
            risk_level = "high"
        elif watch_details or watch_risk_flags or not review.citations or review.next_action != "answer":
            risk_level = "medium"
        else:
            risk_level = "low"
        decision_suggestion = "return" if recommendation == "review_with_risks" else "approve"
        blocking_issues = list(blocking_details)
        if not review.citations:
            blocking_issues.append("当前缺少足够条款引用，建议法务谨慎复核。")
        if review.next_action != "answer":
            blocking_issues.append("模型未形成完全确定结论，建议结合人工判断。")
        summary = review.answer or (
            "发现合同红线风险，建议退回采购处理。"
            if decision_suggestion == "return"
            else "两份合同已完成初步红线审查。"
        )
        if clause_details:
            summary = f"{summary}\n\n合同红线差异摘要：{'；'.join(clause_details[:3])}"
        return StructuredReviewRead(
            review_kind="legal_contract_review",
            conclusion="发现合同红线风险，建议退回采购处理"
            if decision_suggestion == "return"
            else "合同可进入人工法务决策",
            recommendation=recommendation,
            summary=summary,
            risk_level=risk_level,
            decision_suggestion=decision_suggestion,
            clause_gaps=clause_details,
            blocking_issues=blocking_issues[:6],
            next_step="法务确认结论后，可直接通过或退回采购。"
            if decision_suggestion == "approve"
            else "建议退回采购修订条款或重新处理供应商合同。",
            check_items=[
                StructuredCheckItemRead(
                    label="合同材料齐备",
                    status="pass",
                    detail=f"已将 {vendor.vendor_name} 的我方采购合同与对方修改版合同纳入审查。",
                ),
                StructuredCheckItemRead(
                    label="红线条款差异",
                    status="fail" if blocking_details else "warn" if watch_details else "pass",
                    detail="；".join(clause_details[:2]) if clause_details else "未识别到明确的红线条款缺失或弱化。",
                ),
                StructuredCheckItemRead(
                    label="法务建议动作",
                    status="fail"
                    if decision_suggestion == "return"
                    else "warn"
                    if recommendation == "needs_follow_up"
                    else "pass",
                    detail="建议退回采购处理当前合同风险。"
                    if decision_suggestion == "return"
                    else "建议法务复核观察项后再决定是否通过。"
                    if recommendation == "needs_follow_up"
                    else "可进入法务人工通过判断。",
                ),
            ],
            risk_flags=risk_flags,
            open_questions=self._legal_open_questions(review, clause_details),
            evidence=self._build_evidence_items(review),
        )

    def _extract_risk_flags(self, review) -> list[str]:
        debug_summary = review.debug_summary or {}
        risk_flags = list(debug_summary.get("risk_flags", []))
        comparison_view = debug_summary.get("comparison_view")
        if isinstance(comparison_view, dict):
            risk_flags.extend(comparison_view.get("risk_flags", []))
        if not risk_flags and review.next_action != "answer":
            risk_flags.append("manual_follow_up_required")
        return list(dict.fromkeys(str(flag) for flag in risk_flags))

    def _build_evidence_items(self, review) -> list[StructuredEvidenceRead]:
        return [
            StructuredEvidenceRead(
                document_title=citation.document_title,
                location=citation.location,
                snippet=citation.snippet,
            )
            for citation in list(review.citations or [])[:4]
        ]

    def _vendor_open_questions(self, project: ProcurementProject, vendor: VendorCandidate, review) -> list[str]:
        questions: list[str] = []
        if not vendor.source_url:
            questions.append("补充供应商官网或第三方平台链接。")
        if not vendor.profile_summary:
            questions.append("补充供应商业务能力与准入资料摘要。")
        if project.data_scope != "none":
            questions.append("补充供应商数据处理、存储与安全事件响应说明。")
        if review.next_action != "answer":
            questions.append("当前证据不足，建议继续收集公开信息或准入材料。")
        return questions[:4]

    def _legal_open_questions(self, review, clause_details: list[str]) -> list[str]:
        questions: list[str] = []
        if clause_details:
            questions.append("逐条确认缺失或弱化条款是否可接受。")
        if review.next_action != "answer":
            questions.append("补充标准模板或对方回传合同中的缺失证据。")
        if not review.citations:
            questions.append("当前缺少足够条款证据，建议重新上传合同材料。")
        return questions[:4]

    def _structured_review_from_json(self, raw_json: str) -> StructuredReviewRead | None:
        if not raw_json:
            return None
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            return None
        if not payload:
            return None
        return StructuredReviewRead.model_validate(payload)

    def _latest_legal_review(self, decisions: list) -> StructuredReviewRead | None:
        for decision in decisions:
            if decision.decision_type == "legal_ai_review":
                return self._structured_review_from_json(decision.structured_summary_json)
        return None

    def _artifact_for_vendor(
        self,
        artifacts: list[ProjectArtifact],
        stage: str,
        artifact_type: str | tuple[str, ...],
        linked_vendor_id: str,
    ) -> ProjectArtifact | None:
        artifact_types = {artifact_type} if isinstance(artifact_type, str) else set(artifact_type)
        fallback: ProjectArtifact | None = None
        for artifact in artifacts:
            if artifact.stage != stage or artifact.artifact_type not in artifact_types:
                continue
            if linked_vendor_id and artifact.linked_vendor_id not in {"", linked_vendor_id}:
                continue
            if artifact.status in {"provided", "approved"}:
                return artifact
            if fallback is None:
                fallback = artifact
        return fallback

    def _build_legal_handoff(
        self,
        project: ProcurementProject,
        vendors: list[VendorCandidate],
        artifacts: list[ProjectArtifact],
    ) -> LegalHandoffRead | None:
        if not project.selected_vendor_id:
            return None
        vendor = next((item for item in vendors if item.id == project.selected_vendor_id), None)
        if vendor is None:
            return None
        dispatch_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_OUR_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        redline_artifact = self._artifact_for_vendor(
            artifacts,
            ProcurementStage.legal_review.value,
            self.LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES,
            vendor.id,
        )
        return LegalHandoffRead(
            vendor_id=vendor.id,
            vendor_name=vendor.vendor_name,
            contact_name=vendor.contact_name,
            contact_email=vendor.contact_email,
            contact_phone=vendor.contact_phone,
            source_url=vendor.source_url,
            our_contract_status=dispatch_artifact.status if dispatch_artifact else "missing",
            our_contract_notes=dispatch_artifact.notes if dispatch_artifact else "",
            counterparty_contract_status=redline_artifact.status if redline_artifact else "missing",
            counterparty_contract_notes=redline_artifact.notes if redline_artifact else "",
            standard_contract_status=dispatch_artifact.status if dispatch_artifact else "missing",
            standard_contract_notes=dispatch_artifact.notes if dispatch_artifact else "",
            vendor_redline_status=redline_artifact.status if redline_artifact else "missing",
            vendor_redline_notes=redline_artifact.notes if redline_artifact else "",
            ready_for_legal_review=bool(
                dispatch_artifact
                and redline_artifact
                and dispatch_artifact.status in {"provided", "approved"}
                and redline_artifact.status in {"provided", "approved"}
            ),
        )
