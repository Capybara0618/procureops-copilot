from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    Chunk,
    Document,
    ProcurementProject,
    ProcurementStage,
    ProjectArtifact,
    ProjectRisk,
    VendorCandidate,
    VendorCandidateStatus,
)
from app.repositories.project_repository import ProjectRepository
from app.schemas.auth import UserProfileRead
from app.schemas.chat import QueryRequest, QueryResponse
from app.schemas.project import (
    ProcurementAgentExtractResult,
    ProcurementAgentRunResult,
    ProcurementMaterialGateRead,
    ProcurementMaterialRead,
    ProcurementMaterialSessionRead,
    ProcurementAgentReviewRequest,
    ProcurementAgentReviewResult,
    ProcurementRequirementCheckRead,
    ProjectArtifactCreate,
    ProjectArtifactPreviewRead,
    ProjectArtifactRead,
    ProjectArtifactUpdate,
    ProjectCancelRequest,
    ProjectCreate,
    ProjectDecisionRead,
    ProjectDetailRead,
    ProjectFinalApproveRequest,
    ProjectFinalReturnRequest,
    ProjectLegalDecisionRequest,
    ProjectLegalReviewRequest,
    ProjectLegalReviewResult,
    ProjectManagerDecisionRequest,
    ProjectRiskRead,
    ProjectSignRequest,
    ProjectSubmitRequest,
    ProjectSummaryRead,
    ProjectTaskCreate,
    ProjectTaskRead,
    ProjectTaskUpdate,
    ProjectTimelineEvent,
    ProjectUpdate,
    ProjectWithdrawRequest,
    SupplierDossierRead,
    SupplierProfileRead,
    StructuredReviewRead,
    VendorCandidateCreate,
    VendorCandidateRead,
    VendorReviewRequest,
    VendorReviewResult,
    VendorSelectRequest,
)
from app.schemas.project_core import ProjectOverviewRead
from app.schemas.project_stage import (
    ProjectStageContextRead,
    ProjectStageDefinitionRead,
)
from app.services.agent.service import ProcureOpsAgentService
from app.services.ingestion.connectors import DocumentParser
from app.services.project_commands import ProjectCommandService
from app.services.project_domain import (
    ProcurementAgentVendorDraft,
    ProcurementMaterialGate,
    ProcurementMaterialText,
    ProcurementRequirementCheck,
    SupplierDossier,
    SupplierProfileInsights,
)
from app.services.project_legal import LegalAnalysisMixin
from app.services.project_procurement import ProcurementAnalysisMixin
from app.services.project_query import ProjectQueryService
from app.services.project_workflow import ProjectWorkflowService


class ProjectService(ProcurementAnalysisMixin, LegalAnalysisMixin):
    LEGAL_OUR_CONTRACT_ARTIFACT_TYPES = ("our_procurement_contract", "standard_contract_dispatch")
    LEGAL_COUNTERPARTY_CONTRACT_ARTIFACT_TYPES = ("counterparty_redline_contract", "vendor_redline_contract")
    LEGAL_DEFAULT_REVIEW_QUERY = (
        "请对比我方采购合同与对方修改后的采购合同，聚焦责任限制、赔偿或违约责任、解约条件、保密义务、"
        "争议解决与适用法律等核心红线，输出结构化结论、问题条款、建议动作，并给出引用依据。"
    )
    LEGAL_CONCERN_DESCRIPTIONS = {
        "责任上限": "整体赔付范围被明显压缩",
        "赔偿责任": "违约或侵权后的赔付责任被明显缩小",
        "审计权": "我方对供应商的核查与监督能力被削弱",
        "数据处理": "数据使用、存放或传输边界被放宽",
        "保密义务": "保密信息对外共享限制被放松",
        "安全事件通知": "安全事件通报时限从固定要求变成模糊表述",
        "分包限制": "供应商可自行引入第三方或子处理方",
        "便利终止": "我方提前退出合同的权利被压缩",
        "付款条款": "付款安排前置或预付款比例偏高",
        "服务水平": "量化服务承诺被改成尽力而为",
        "争议解决与适用法律": "适用法律或争议解决地点偏向境外",
    }

    def __init__(
        self,
        *,
        repository: ProjectRepository,
        agent_service: ProcureOpsAgentService,
        storage_dir: Path | str | None = None,
    ) -> None:
        self.repository = repository
        self.agent_service = agent_service
        base_storage_dir = Path(storage_dir) if storage_dir is not None else Path("data/uploads")
        self.procurement_material_dir = base_storage_dir / "procurement_materials"
        self.procurement_material_dir.mkdir(parents=True, exist_ok=True)
        self.document_parser = DocumentParser()
        self.workflow = ProjectWorkflowService(
            repository=repository,
            collect_legal_material_blockers=self._collect_legal_material_blockers,
            sync_legal_review_handoff_state=self._sync_legal_review_handoff_state,
        )
        self.query = ProjectQueryService(
            repository=repository,
            workflow=self.workflow,
            build_legal_handoff=self._build_legal_handoff,
            latest_legal_review=self._latest_legal_review,
            read_procurement_session=self._procurement_material_session_from_json,
            serialize_vendor=self._serialize_vendor,
            serialize_decision=self._serialize_decision,
            sync_legal_review_handoff_state=self._sync_legal_review_handoff_state,
        )
        self.commands = ProjectCommandService(
            repository=repository,
            workflow=self.workflow,
            query=self.query,
            sync_business_input_vendor=self._sync_business_input_vendor,
        )

    def create_project(
        self,
        db: Session,
        payload: ProjectCreate,
        *,
        created_by_user_id: str = "",
        requester_name: str = "",
        department: str = "",
    ) -> ProjectDetailRead:
        return self.commands.create_project(
            db,
            payload,
            created_by_user_id=created_by_user_id,
            requester_name=requester_name,
            department=department,
        )

    def create_demo_project(self, db: Session, *, created_by_user_id: str = "") -> ProjectDetailRead:
        detail = self.create_project(
            db,
            ProjectCreate(
                title="AlphaDesk 客服 SaaS 采购项目",
                category="customer-support-saas",
                budget_amount=1200000,
                summary="客户服务部计划采购在线客服与工单协同 SaaS。供应商将处理客户聊天记录与工单附件，因此需要经过业务申请、上级审批、采购筛选、法务审查与签署归档。",
                data_scope="customer_data",
            ),
            created_by_user_id=created_by_user_id,
            requester_name="王悦",
            department="客户服务部",
        )
        project = self._require_project(db, detail.id)
        existing_names = {vendor.vendor_name for vendor in self.repository.list_vendor_candidates(db, project.id)}
        if "AlphaDesk" not in existing_names:
            self.repository.create_vendor_candidate(
                db,
                project_id=project.id,
                vendor_name="AlphaDesk",
                source_platform="demo",
                source_url="https://example.com/alpha-desk",
                contact_name="",
                contact_email="alpha@example.com",
                contact_phone="",
                profile_summary="演示项目的主要客服 SaaS 候选供应商。",
                procurement_notes="演示数据。",
                handles_company_data=True,
                requires_system_integration=True,
                quoted_amount=1200000,
            )
        if "ServiceNova" not in existing_names:
            self.repository.create_vendor_candidate(
                db,
                project_id=project.id,
                vendor_name="ServiceNova",
                source_platform="1688",
                source_url="https://example.com/service-nova",
                contact_name="",
                contact_email="servicenova@example.com",
                contact_phone="400-800-9000",
                profile_summary="备选 SaaS 供应商，价格更低但合同条款较弱。",
                procurement_notes="演示项目中附带的备选供应商。",
                handles_company_data=True,
                requires_system_integration=True,
                quoted_amount=980000,
            )
        db.commit()
        return self.get_project_detail(db, detail.id)

    def list_projects(self, db: Session) -> list[ProjectSummaryRead]:
        return self.query.list_projects(db)

    def list_projects_for_user(self, db: Session, current_user: UserProfileRead) -> list[ProjectSummaryRead]:
        return self.query.list_projects_for_user(db, current_user)

    def get_project_detail(self, db: Session, project_id: str) -> ProjectDetailRead:
        return self.query.get_project_detail(db, project_id)

    def get_project_detail_for_user(
        self, db: Session, project_id: str, current_user: UserProfileRead
    ) -> ProjectDetailRead:
        return self.query.get_project_detail_for_user(db, project_id, current_user)

    def get_project_overview_for_user(
        self,
        db: Session,
        project_id: str,
        current_user: UserProfileRead,
    ) -> ProjectOverviewRead:
        return self.query.get_project_overview_for_user(db, project_id, current_user)

    def get_stage_catalog(self) -> list[ProjectStageDefinitionRead]:
        return self.query.get_stage_catalog()

    def get_project_stage_context_for_user(
        self,
        db: Session,
        project_id: str,
        current_user: UserProfileRead,
    ) -> ProjectStageContextRead:
        return self.query.get_project_stage_context_for_user(db, project_id, current_user)

    def update_project(self, db: Session, project_id: str, payload: ProjectUpdate) -> ProjectDetailRead:
        return self.commands.update_project(db, project_id, payload)

    def submit_project(self, db: Session, project_id: str, payload: ProjectSubmitRequest) -> ProjectDetailRead:
        return self.commands.submit_project(db, project_id, payload)

    def withdraw_project(self, db: Session, project_id: str, payload: ProjectWithdrawRequest) -> ProjectDetailRead:
        return self.commands.withdraw_project(db, project_id, payload)

    def manager_decision(
        self, db: Session, project_id: str, payload: ProjectManagerDecisionRequest
    ) -> ProjectDetailRead:
        return self.commands.manager_decision(db, project_id, payload)

    def create_task(self, db: Session, project_id: str, payload: ProjectTaskCreate) -> ProjectTaskRead:
        project = self._require_project(db, project_id)
        task = self.repository.create_task(
            db,
            project_id=project.id,
            stage=payload.stage,
            task_type=payload.task_type,
            title=payload.title,
            details=payload.details,
            assignee_role=payload.assignee_role,
            required=payload.required,
        )
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return ProjectTaskRead.model_validate(task)

    def update_task(self, db: Session, project_id: str, task_id: str, payload: ProjectTaskUpdate) -> ProjectTaskRead:
        project = self._require_project(db, project_id)
        task = self.repository.get_task(db, task_id)
        if task is None or task.project_id != project_id:
            raise ValueError("Project task not found.")
        task.status = payload.status
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        db.refresh(task)
        return ProjectTaskRead.model_validate(task)

    def create_vendor_candidate(
        self, db: Session, project_id: str, payload: VendorCandidateCreate
    ) -> VendorCandidateRead:
        project = self._require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.procurement_sourcing.value)
        candidate = self.repository.create_vendor_candidate(
            db,
            project_id=project.id,
            vendor_name=payload.vendor_name,
            source_platform=payload.source_platform,
            source_url=payload.source_url,
            contact_name=payload.contact_name,
            contact_email=payload.contact_email,
            contact_phone=payload.contact_phone,
            profile_summary=payload.profile_summary,
            procurement_notes=payload.procurement_notes,
            handles_company_data=payload.handles_company_data,
            requires_system_integration=payload.requires_system_integration,
            data_processing_description=payload.data_processing_description,
            integration_description=payload.integration_description,
            security_compliance_description=payload.security_compliance_description,
            quoted_amount=float(payload.quoted_amount or 0),
        )
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return VendorCandidateRead.model_validate(candidate)

    def review_vendor(
        self, db: Session, project_id: str, vendor_id: str, payload: VendorReviewRequest
    ) -> VendorReviewResult:
        project = self._require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.procurement_sourcing.value)
        vendor = self._require_vendor(db, project.id, vendor_id)
        review = self.agent_service.query(
            db,
            QueryRequest(
                query=payload.query,
                session_id=project.chat_session_id or None,
                user_role=payload.user_role,
                top_k=payload.top_k,
                task_mode="procurement_fit_review",
            ),
            current_user=UserProfileRead(
                id=f"project-{payload.user_role}",
                username=f"project-{payload.user_role}",
                display_name=f"Project {payload.user_role}",
                role=payload.user_role,
                department=project.department,
                status="active",
            ),
        )
        self._ensure_review_trace_id(review)
        project.chat_session_id = review.session_id
        vendor.ai_review_summary = review.answer
        vendor.ai_recommendation = self._derive_ai_recommendation(review.next_action, review.debug_summary)
        vendor.ai_review_trace_id = review.trace_id
        structured_review = self._build_vendor_structured_review(project, vendor, review)
        vendor.ai_review_json = json.dumps(structured_review.model_dump(), ensure_ascii=False)
        self.repository.create_decision(
            db,
            project_id=project.id,
            stage=project.current_stage,
            subject_type="vendor",
            subject_id=vendor.id,
            decision_type="vendor_ai_review",
            decision_by="system",
            ai_recommendation=vendor.ai_recommendation,
            manual_decision="",
            decision_summary=review.answer,
            structured_summary_json=json.dumps(structured_review.model_dump(), ensure_ascii=False),
            reason="",
            trace_id=review.trace_id,
        )
        self.repository.clear_stage_risks(db, project.id, project.current_stage, linked_vendor_id=vendor.id)
        risks = self._materialize_risks(db, project, review, linked_vendor_id=vendor.id)
        project.risk_level = self._derive_risk_level(risks, review.next_action)
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return VendorReviewResult(
            project=self.get_project_detail(db, project.id),
            vendor=self._serialize_vendor(self._require_vendor(db, project.id, vendor.id)),
            review=review,
            assessment=structured_review,
            risks=[ProjectRiskRead.model_validate(risk) for risk in risks],
        )

    def extract_procurement_vendor_materials(
        self,
        db: Session,
        project_id: str,
        *,
        uploaded_files: list[tuple[str, bytes]],
        current_user: UserProfileRead,
    ) -> ProcurementAgentExtractResult:
        project = self._require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.procurement_sourcing.value)
        stored_names = self._store_procurement_material_uploads(project.id, uploaded_files)
        materials = self._parse_procurement_materials(uploaded_files, stored_names=stored_names)
        draft, summary, warnings, supplier_profile = self._extract_vendor_draft_from_materials(
            project, materials, current_user
        )
        material_gate, requirement_checks, supplier_dossier = self._prepare_procurement_review_inputs(
            project=project,
            materials=materials,
            draft=draft,
            supplier_profile=supplier_profile,
        )
        result = ProcurementAgentExtractResult(
            vendor_draft=self._serialize_vendor_draft(draft),
            extraction_summary=summary,
            extracted_materials=self._serialize_procurement_materials(materials),
            warnings=warnings,
            supplier_profile=self._serialize_supplier_profile(supplier_profile),
            material_gate=self._serialize_material_gate(material_gate),
            requirement_checks=self._serialize_requirement_checks(requirement_checks),
            supplier_dossier=self._serialize_supplier_dossier(supplier_dossier),
        )
        self._persist_procurement_material_session(
            project,
            vendor_draft=result.vendor_draft,
            extracted_materials=result.extracted_materials,
            extraction_summary=summary,
            warnings=warnings,
            supplier_profile=result.supplier_profile,
            material_gate=result.material_gate,
            requirement_checks=result.requirement_checks,
            supplier_dossier=result.supplier_dossier,
            focus_points="",
        )
        db.commit()
        return result

    def procurement_agent_run_from_materials(
        self,
        db: Session,
        project_id: str,
        *,
        uploaded_files: list[tuple[str, bytes]],
        focus_points: str,
        top_k: int,
        current_user: UserProfileRead,
    ) -> ProcurementAgentRunResult:
        project = self._require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.procurement_sourcing.value)
        stored_names = self._store_procurement_material_uploads(project.id, uploaded_files)
        materials = self._parse_procurement_materials(uploaded_files, stored_names=stored_names)
        draft, summary, warnings, supplier_profile = self._extract_vendor_draft_from_materials(
            project, materials, current_user
        )
        material_gate, requirement_checks, supplier_dossier = self._prepare_procurement_review_inputs(
            project=project,
            materials=materials,
            draft=draft,
            supplier_profile=supplier_profile,
        )
        review, assessment, generated_query = self._run_procurement_agent_review(
            db,
            project=project,
            materials=materials,
            draft=draft,
            focus_points=focus_points,
            top_k=top_k,
            current_user=current_user,
            supplier_profile=supplier_profile,
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            supplier_dossier=supplier_dossier,
        )
        result = ProcurementAgentRunResult(
            vendor_draft=self._serialize_vendor_draft(draft),
            extraction_summary=summary,
            extracted_materials=self._serialize_procurement_materials(materials),
            warnings=warnings,
            supplier_profile=self._serialize_supplier_profile(supplier_profile),
            review=review,
            assessment=assessment,
            generated_query=generated_query,
            material_gate=self._serialize_material_gate(material_gate),
            requirement_checks=self._serialize_requirement_checks(requirement_checks),
            supplier_dossier=self._serialize_supplier_dossier(supplier_dossier),
        )
        self._persist_procurement_material_session(
            project,
            vendor_draft=result.vendor_draft,
            extracted_materials=result.extracted_materials,
            extraction_summary=summary,
            warnings=warnings,
            supplier_profile=result.supplier_profile,
            material_gate=result.material_gate,
            requirement_checks=result.requirement_checks,
            supplier_dossier=result.supplier_dossier,
            focus_points=focus_points,
        )
        db.commit()
        return result

    def procurement_agent_review(
        self,
        db: Session,
        project_id: str,
        payload: ProcurementAgentReviewRequest,
        *,
        current_user: UserProfileRead,
    ) -> ProcurementAgentReviewResult:
        project = self._require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.procurement_sourcing.value)
        existing_session = self._procurement_material_session_from_json(project.procurement_materials_json)
        supplier_profile = payload.supplier_profile
        if supplier_profile is None and existing_session is not None:
            supplier_profile = existing_session.supplier_profile
        draft = ProcurementAgentVendorDraft(
            vendor_name=payload.vendor_name.strip(),
            source_platform=payload.source_platform.strip(),
            source_url=payload.source_url.strip(),
            contact_name=payload.contact_name.strip(),
            contact_email=payload.contact_email.strip(),
            contact_phone=payload.contact_phone.strip(),
            profile_summary=payload.profile_summary.strip(),
            procurement_notes=payload.procurement_notes.strip(),
            handles_company_data=bool(payload.handles_company_data),
            requires_system_integration=bool(payload.requires_system_integration),
            data_processing_description=payload.data_processing_description.strip(),
            integration_description=payload.integration_description.strip(),
            security_compliance_description=payload.security_compliance_description.strip(),
            quoted_amount=float(payload.quoted_amount or 0),
        )
        existing_materials = (
            self._materials_from_reads(existing_session.extracted_materials) if existing_session is not None else []
        )
        if not existing_materials:
            existing_materials = self._build_procurement_form_materials(project, draft)
        material_gate, requirement_checks, supplier_dossier = self._prepare_procurement_review_inputs(
            project=project,
            materials=existing_materials,
            draft=draft,
            supplier_profile=self._supplier_profile_insights_from_read(supplier_profile),
        )
        review, assessment, generated_query = self._run_procurement_agent_review(
            db,
            project=project,
            materials=existing_materials,
            draft=draft,
            focus_points=payload.focus_points,
            top_k=payload.top_k,
            current_user=current_user,
            supplier_profile=self._supplier_profile_insights_from_read(supplier_profile),
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            supplier_dossier=supplier_dossier,
        )
        if existing_session is not None:
            self._persist_procurement_material_session(
                project,
                vendor_draft=self._serialize_vendor_draft(draft),
                extracted_materials=existing_session.extracted_materials,
                extraction_summary=existing_session.extraction_summary,
                warnings=existing_session.warnings,
                supplier_profile=supplier_profile,
                material_gate=self._serialize_material_gate(material_gate),
                requirement_checks=self._serialize_requirement_checks(requirement_checks),
                supplier_dossier=self._serialize_supplier_dossier(supplier_dossier),
                focus_points=payload.focus_points,
            )
            db.commit()
        return ProcurementAgentReviewResult(
            review=review,
            assessment=assessment,
            generated_query=generated_query,
            material_gate=self._serialize_material_gate(material_gate),
            requirement_checks=self._serialize_requirement_checks(requirement_checks),
            supplier_dossier=self._serialize_supplier_dossier(supplier_dossier),
        )

    def run_procurement_benchmark_review(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        focus_points: str = "",
        top_k: int = 6,
    ) -> tuple[StructuredReviewRead, QueryResponse]:
        """Run the production review pipeline without creating project/vendor rows."""
        materials = self._build_procurement_form_materials(project, draft)
        material_gate, requirement_checks, supplier_dossier = self._prepare_procurement_review_inputs(
            project=project,
            materials=materials,
            draft=draft,
            supplier_profile=None,
        )
        review, assessment, _query = self._run_procurement_agent_review(
            db,
            project=project,
            materials=materials,
            draft=draft,
            focus_points=focus_points,
            top_k=top_k,
            current_user=UserProfileRead(
                id="benchmark-procurement",
                username="benchmark-procurement",
                display_name="Procurement Benchmark",
                role="procurement",
                department="evaluation",
                status="active",
            ),
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            supplier_dossier=supplier_dossier,
            persist_result=False,
        )
        return assessment, review

    def _build_procurement_form_materials(
        self,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
    ) -> list[ProcurementMaterialText]:
        lines = [
            f"供应商名称：{draft.vendor_name or '未提供'}",
            f"联系邮箱：{draft.contact_email or '未提供'}",
            f"联系姓名：{draft.contact_name or '未提供'}",
            f"联系电话：{draft.contact_phone or '未提供'}",
            f"产品介绍：{draft.profile_summary or '未提供'}",
            f"使用场景与数据/系统说明：{draft.procurement_notes or '未提供'}",
            f"报价：{draft.quoted_amount:.2f} {project.currency}",
            f"是否处理公司或客户数据：{'是' if draft.handles_company_data else '否'}",
            f"是否需要系统对接：{'是' if draft.requires_system_integration else '否'}",
        ]
        if draft.data_processing_description:
            lines.append(f"数据处理补充说明：{draft.data_processing_description}")
        if draft.integration_description:
            lines.append(f"系统对接补充说明：{draft.integration_description}")
        if draft.security_compliance_description:
            lines.append(f"安全合规补充说明：{draft.security_compliance_description}")
        if draft.handles_company_data:
            lines.append("供应商将接触公司或客户业务数据，需要进一步确认数据边界。")
        if draft.requires_system_integration:
            lines.append("供应商需要与内部系统进行对接，后续需进一步确认接口与权限影响。")
        text = "\n".join(lines).strip()
        return [
            ProcurementMaterialText(
                name="structured_vendor_profile.txt",
                source_type="form",
                text=text,
            )
        ]

    def _parse_procurement_materials(
        self,
        uploaded_files: list[tuple[str, bytes]],
        *,
        stored_names: list[str] | None = None,
    ) -> list[ProcurementMaterialText]:
        if not uploaded_files:
            raise ValueError("Please upload at least one supplier material file.")

        parser = DocumentParser()
        materials: list[ProcurementMaterialText] = []
        for index, (file_name, content) in enumerate(uploaded_files):
            if not file_name or not content:
                continue
            source_type, sections = parser.parse_bytes(name=file_name, data=content)
            text_parts: list[str] = []
            for section in sections:
                if section.heading and section.heading not in {file_name, "DOCX"}:
                    text_parts.append(section.heading)
                if section.content.strip():
                    text_parts.append(section.content)
            combined_text = "\n".join(text_parts).strip()
            if not combined_text:
                continue
            materials.append(
                ProcurementMaterialText(
                    name=file_name,
                    source_type=source_type,
                    text=combined_text,
                    file_size=len(content),
                    stored_name=stored_names[index] if stored_names and index < len(stored_names) else "",
                )
            )

        if not materials:
            raise ValueError("Uploaded files could not be parsed into usable supplier text.")
        return materials

    def _store_procurement_material_uploads(
        self, project_id: str, uploaded_files: list[tuple[str, bytes]]
    ) -> list[str]:
        project_dir = self.procurement_material_dir / project_id
        project_dir.mkdir(parents=True, exist_ok=True)
        stored_names: list[str] = []
        timestamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        for index, (file_name, content) in enumerate(uploaded_files, start=1):
            safe_name = Path(file_name or f"material_{index}.bin").name
            safe_name = re.sub(r"[^0-9A-Za-z._-]+", "_", safe_name).strip("._") or f"material_{index}.bin"
            stored_name = f"{timestamp}_{uuid.uuid4().hex[:8]}_{safe_name}"
            (project_dir / stored_name).write_bytes(content)
            stored_names.append(stored_name)
        return stored_names

    def _serialize_vendor_draft(self, draft: ProcurementAgentVendorDraft) -> VendorCandidateCreate:
        return VendorCandidateCreate(
            vendor_name=draft.vendor_name,
            source_platform=draft.source_platform,
            source_url=draft.source_url,
            contact_name=draft.contact_name,
            contact_email=draft.contact_email,
            contact_phone=draft.contact_phone,
            profile_summary=draft.profile_summary,
            procurement_notes=draft.procurement_notes,
            handles_company_data=draft.handles_company_data,
            requires_system_integration=draft.requires_system_integration,
            data_processing_description=draft.data_processing_description,
            integration_description=draft.integration_description,
            security_compliance_description=draft.security_compliance_description,
            quoted_amount=draft.quoted_amount,
        )

    def _serialize_procurement_materials(
        self, materials: list[ProcurementMaterialText]
    ) -> list[ProcurementMaterialRead]:
        return [
            ProcurementMaterialRead(
                name=item.name,
                source_type=item.source_type,
                char_count=len(item.text),
                excerpt=item.text[:180],
                text=item.text,
                file_size=item.file_size,
                stored_name=item.stored_name,
            )
            for item in materials
        ]

    def _materials_from_reads(self, materials: list[ProcurementMaterialRead]) -> list[ProcurementMaterialText]:
        return [
            ProcurementMaterialText(
                name=item.name,
                source_type=item.source_type,
                text=item.text,
                file_size=item.file_size,
                stored_name=item.stored_name,
            )
            for item in materials
        ]

    def _supplier_profile_insights_from_read(
        self,
        supplier_profile: SupplierProfileRead | None,
    ) -> SupplierProfileInsights | None:
        if supplier_profile is None:
            return None
        return SupplierProfileInsights(
            extraction_mode=supplier_profile.extraction_mode,
            confidence=supplier_profile.confidence,
            vendor_name=supplier_profile.vendor_name,
            company_summary=supplier_profile.company_summary,
            products_services=supplier_profile.products_services,
            data_involvement=supplier_profile.data_involvement,
            security_signals=tuple(supplier_profile.security_signals),
            compliance_signals=tuple(supplier_profile.compliance_signals),
            legal_signals=tuple(supplier_profile.legal_signals),
            source_urls=tuple(supplier_profile.source_urls),
            missing_materials=tuple(supplier_profile.missing_materials),
            recommended_focus=supplier_profile.recommended_focus,
        )

    def _serialize_material_gate(self, gate: ProcurementMaterialGate | None) -> ProcurementMaterialGateRead | None:
        if gate is None:
            return None
        return ProcurementMaterialGateRead(
            decision=gate.decision,
            relevance_score=gate.relevance_score,
            matched_material_types=list(gate.matched_material_types),
            blocking_reasons=list(gate.blocking_reasons),
        )

    def _serialize_requirement_checks(
        self,
        checks: list[ProcurementRequirementCheck],
    ) -> list[ProcurementRequirementCheckRead]:
        return [
            ProcurementRequirementCheckRead(
                key=item.key,
                label=item.label,
                status=item.status,
                required=item.required,
                evidence_titles=list(item.evidence_titles),
                detail=item.detail,
            )
            for item in checks
        ]

    def _serialize_supplier_dossier(self, dossier: SupplierDossier | None) -> SupplierDossierRead | None:
        if dossier is None:
            return None
        return SupplierDossierRead(
            vendor_name=dossier.vendor_name,
            legal_entity=dossier.legal_entity,
            service_model=dossier.service_model,
            source_urls=list(dossier.source_urls),
            data_access_level=dossier.data_access_level,
            hosting_region=dossier.hosting_region,
            subprocessor_signal=dossier.subprocessor_signal,
            security_signal_summary=list(dossier.security_signal_summary),
        )

    def _persist_procurement_material_session(
        self,
        project: ProcurementProject,
        *,
        vendor_draft: VendorCandidateCreate,
        extracted_materials: list[ProcurementMaterialRead],
        extraction_summary: str,
        warnings: list[str],
        supplier_profile: SupplierProfileRead | None,
        material_gate: ProcurementMaterialGateRead | None,
        requirement_checks: list[ProcurementRequirementCheckRead],
        supplier_dossier: SupplierDossierRead | None,
        focus_points: str,
    ) -> None:
        session = ProcurementMaterialSessionRead(
            vendor_draft=vendor_draft,
            extraction_summary=extraction_summary,
            extracted_materials=extracted_materials,
            warnings=warnings,
            supplier_profile=supplier_profile,
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            supplier_dossier=supplier_dossier,
            focus_points=focus_points,
        )
        project.procurement_materials_json = json.dumps(session.model_dump(), ensure_ascii=False)

    def _procurement_material_session_from_json(self, raw_json: str) -> ProcurementMaterialSessionRead | None:
        if not raw_json or raw_json == "{}":
            return None
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            return None
        try:
            return ProcurementMaterialSessionRead.model_validate(payload)
        except Exception:
            return None

    def _run_procurement_agent_review(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        materials: list[ProcurementMaterialText],
        draft: ProcurementAgentVendorDraft,
        focus_points: str,
        top_k: int,
        current_user: UserProfileRead,
        supplier_profile: SupplierProfileInsights | None = None,
        material_gate: ProcurementMaterialGate,
        requirement_checks: list[ProcurementRequirementCheck],
        supplier_dossier: SupplierDossier,
        persist_result: bool = True,
    ):
        recommended_action = self._derive_procurement_precheck_recommendation(material_gate, requirement_checks)
        retrieval_context = self._build_procurement_agent_context(
            project,
            draft,
            focus_points,
            supplier_profile=supplier_profile,
            supplier_dossier=supplier_dossier,
            requirement_checks=requirement_checks,
        )
        if recommended_action in {"reject_invalid_supplier_info", "needs_required_info"}:
            generated_query = self._render_procurement_agent_query(retrieval_context)
            review = self._build_procurement_precheck_review(
                project=project,
                draft=draft,
                material_gate=material_gate,
                requirement_checks=requirement_checks,
                supplier_dossier=supplier_dossier,
                supplier_profile=supplier_profile,
            )
            review = self._attach_procurement_precheck_evidence(
                db,
                review=review,
                query=generated_query,
                retrieval_context=retrieval_context,
                user_role=current_user.role,
                top_k=top_k,
            )
            blocked_draft = ProcurementAgentVendorDraft(
                vendor_name=draft.vendor_name,
                source_platform=draft.source_platform,
                source_url=draft.source_url,
                contact_name=draft.contact_name,
                contact_email=draft.contact_email,
                contact_phone=draft.contact_phone,
                profile_summary=draft.profile_summary,
                procurement_notes=draft.procurement_notes,
                handles_company_data=draft.handles_company_data,
                requires_system_integration=draft.requires_system_integration,
                data_processing_description=draft.data_processing_description,
                integration_description=draft.integration_description,
                security_compliance_description=draft.security_compliance_description,
                quoted_amount=draft.quoted_amount,
                ai_recommendation=recommended_action,
            )
            assessment = self._build_procurement_agent_assessment(
                project,
                blocked_draft,
                review,
                focus_points,
                supplier_profile=supplier_profile,
                material_gate=material_gate,
                requirement_checks=requirement_checks,
                supplier_dossier=supplier_dossier,
            )
            if persist_result:
                self._upsert_procurement_reviewed_vendor(
                    db,
                    project=project,
                    draft=blocked_draft,
                    review=review,
                    assessment=assessment,
                )
            return review, assessment, generated_query

        generated_query = self._render_procurement_agent_query(retrieval_context)
        review = self.agent_service.query(
            db,
            QueryRequest(
                query=generated_query,
                session_id=None,
                user_role=current_user.role,
                top_k=max(1, min(int(top_k), 10)),
                task_mode="procurement_fit_review",
                tool_sequence=[
                    "retrieve_procurement_knowledge",
                ],
                retrieval_context=retrieval_context,
            ),
            current_user=current_user,
        )
        review = self._merge_procurement_tool_trace(
            review,
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            supplier_dossier=supplier_dossier,
        )
        self._ensure_review_trace_id(review)
        reviewed_draft = ProcurementAgentVendorDraft(
            vendor_name=draft.vendor_name,
            source_platform=draft.source_platform,
            source_url=draft.source_url,
            contact_name=draft.contact_name,
            contact_email=draft.contact_email,
            contact_phone=draft.contact_phone,
            profile_summary=draft.profile_summary,
            procurement_notes=draft.procurement_notes,
            handles_company_data=draft.handles_company_data,
            requires_system_integration=draft.requires_system_integration,
            data_processing_description=draft.data_processing_description,
            integration_description=draft.integration_description,
            security_compliance_description=draft.security_compliance_description,
            quoted_amount=draft.quoted_amount,
            ai_recommendation=self._derive_procurement_final_recommendation(
                project=project,
                draft=draft,
                review=review,
                material_gate=material_gate,
                requirement_checks=requirement_checks,
                supplier_dossier=supplier_dossier,
                supplier_profile=supplier_profile,
            ),
        )
        assessment = self._build_procurement_agent_assessment(
            project,
            reviewed_draft,
            review,
            focus_points,
            supplier_profile=supplier_profile,
            material_gate=material_gate,
            requirement_checks=requirement_checks,
            supplier_dossier=supplier_dossier,
        )
        review = self._finalize_procurement_tool_trace(
            review,
            assessment=assessment,
        )
        if persist_result:
            self._upsert_procurement_reviewed_vendor(
                db,
                project=project,
                draft=reviewed_draft,
                review=review,
                assessment=assessment,
            )
        return review, assessment, generated_query

    def _vendor_passed_procurement_baseline(self, vendor: VendorCandidate) -> bool:
        structured_review = self._structured_review_from_json(vendor.ai_review_json)
        if structured_review is None or structured_review.review_kind != "procurement_agent_review":
            return False
        return structured_review.recommendation in {"recommend_proceed", "review_with_risks"}

    def _find_matching_vendor_candidate(
        self,
        db: Session,
        *,
        project_id: str,
        draft: ProcurementAgentVendorDraft,
    ) -> VendorCandidate | None:
        normalized_name = re.sub(r"\s+", " ", draft.vendor_name.strip()).lower()
        normalized_url = draft.source_url.strip().lower()
        for vendor in self.repository.list_vendor_candidates(db, project_id):
            vendor_name = re.sub(r"\s+", " ", (vendor.vendor_name or "").strip()).lower()
            vendor_url = (vendor.source_url or "").strip().lower()
            if normalized_url and vendor_url and normalized_url == vendor_url:
                return vendor
            if normalized_name and vendor_name == normalized_name:
                return vendor
        return None

    def _upsert_procurement_reviewed_vendor(
        self,
        db: Session,
        *,
        project: ProcurementProject,
        draft: ProcurementAgentVendorDraft,
        review,
        assessment: StructuredReviewRead,
    ) -> VendorCandidate | None:
        existing = self._find_matching_vendor_candidate(db, project_id=project.id, draft=draft)
        eligible = assessment.recommendation in {"recommend_proceed", "review_with_risks"}
        if existing is None and not eligible:
            return None
        vendor = existing or self.repository.create_vendor_candidate(
            db,
            project_id=project.id,
            vendor_name=draft.vendor_name,
            source_platform=draft.source_platform,
            source_url=draft.source_url,
            contact_name=draft.contact_name,
            contact_email=draft.contact_email,
            contact_phone=draft.contact_phone,
            profile_summary=draft.profile_summary,
            procurement_notes=draft.procurement_notes,
            handles_company_data=draft.handles_company_data,
            requires_system_integration=draft.requires_system_integration,
            data_processing_description=draft.data_processing_description,
            integration_description=draft.integration_description,
            security_compliance_description=draft.security_compliance_description,
            quoted_amount=draft.quoted_amount,
        )
        vendor.vendor_name = draft.vendor_name
        vendor.source_platform = draft.source_platform
        vendor.source_url = draft.source_url
        vendor.contact_name = draft.contact_name
        vendor.contact_email = draft.contact_email
        vendor.contact_phone = draft.contact_phone
        vendor.profile_summary = draft.profile_summary
        vendor.procurement_notes = draft.procurement_notes
        vendor.handles_company_data = draft.handles_company_data
        vendor.requires_system_integration = draft.requires_system_integration
        vendor.data_processing_description = draft.data_processing_description
        vendor.integration_description = draft.integration_description
        vendor.security_compliance_description = draft.security_compliance_description
        vendor.quoted_amount = draft.quoted_amount
        vendor.ai_review_summary = review.answer
        vendor.ai_recommendation = assessment.recommendation
        vendor.ai_review_trace_id = review.trace_id
        vendor.ai_review_json = json.dumps(assessment.model_dump(), ensure_ascii=False)
        if existing is not None and not eligible and vendor.status == VendorCandidateStatus.selected.value:
            return vendor
        if eligible and vendor.status in {
            VendorCandidateStatus.rejected.value,
            VendorCandidateStatus.legal_rejected.value,
        }:
            vendor.status = VendorCandidateStatus.candidate.value
        return vendor

    def select_vendor(
        self, db: Session, project_id: str, vendor_id: str, payload: VendorSelectRequest
    ) -> ProjectDetailRead:
        project = self._require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.procurement_sourcing.value)
        vendor = self._require_vendor(db, project.id, vendor_id)
        for item in self.repository.list_vendor_candidates(db, project.id):
            if item.id == vendor.id:
                item.status = VendorCandidateStatus.selected.value
                item.manual_decision = "selected"
                item.manual_reason = payload.reason
            elif item.status == VendorCandidateStatus.selected.value:
                item.status = VendorCandidateStatus.shortlisted.value
        project.selected_vendor_id = vendor.id
        project.vendor_name = vendor.vendor_name
        self.commands.record_manual_decision(
            db,
            project=project,
            subject_type="vendor",
            subject_id=vendor.id,
            decision_type="vendor_selection",
            decision_by=payload.actor_role,
            manual_decision="selected",
            summary=f"已选择目标供应商：{vendor.vendor_name}。",
            reason=payload.reason,
        )
        self._sync_procurement_selection_state(db, project, vendor)
        self.workflow.ensure_stage_ready_to_leave(db, project, ProcurementStage.procurement_sourcing.value)
        self.workflow.move_project_to_stage(
            db,
            project=project,
            target_stage=ProcurementStage.legal_review.value,
            action="vendor_select",
            actor_role=payload.actor_role,
            reason=payload.reason,
        )
        db.commit()
        return self.get_project_detail(db, project.id)

    def create_artifact(self, db: Session, project_id: str, payload: ProjectArtifactCreate) -> ProjectArtifactRead:
        project = self._require_project(db, project_id)
        artifact = self.repository.create_artifact(
            db,
            project_id=project.id,
            stage=payload.stage,
            artifact_type=payload.artifact_type,
            title=payload.title,
            required=payload.required,
            document_id=payload.document_id,
            linked_vendor_id=payload.linked_vendor_id,
            direction=payload.direction,
            version_no=payload.version_no,
            status=payload.status,
            notes=payload.notes,
        )
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return ProjectArtifactRead.model_validate(artifact)

    def update_artifact(
        self, db: Session, project_id: str, artifact_id: str, payload: ProjectArtifactUpdate
    ) -> ProjectArtifactRead:
        project = self._require_project(db, project_id)
        artifact = self.repository.get_artifact(db, artifact_id)
        if artifact is None or artifact.project_id != project_id:
            raise ValueError("Project artifact not found.")
        artifact.status = payload.status
        if payload.notes is not None:
            artifact.notes = payload.notes
        if payload.direction is not None:
            artifact.direction = payload.direction
        if payload.version_no is not None:
            artifact.version_no = payload.version_no
        if payload.document_id:
            artifact.document_id = payload.document_id
        if payload.linked_vendor_id:
            artifact.linked_vendor_id = payload.linked_vendor_id
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        db.refresh(artifact)
        return ProjectArtifactRead.model_validate(artifact)

    def get_artifact_preview(self, db: Session, project_id: str, artifact_id: str) -> ProjectArtifactPreviewRead:
        project = self._require_project(db, project_id)
        artifact = self.repository.get_artifact(db, artifact_id)
        if artifact is None or artifact.project_id != project.id:
            raise ValueError("Project artifact not found.")
        if not artifact.document_id:
            raise ValueError("This artifact has not uploaded a contract file yet.")

        document = db.get(Document, artifact.document_id)
        if document is None:
            raise ValueError("Artifact document not found.")

        text_content = self._build_artifact_preview_text(db, document)
        return ProjectArtifactPreviewRead(
            artifact_id=artifact.id,
            document_id=artifact.document_id,
            title=artifact.title,
            source_title=document.title,
            text_content=text_content,
            content_excerpt=text_content[:400],
        )

    def legal_review(
        self, db: Session, project_id: str, payload: ProjectLegalReviewRequest
    ) -> ProjectLegalReviewResult:
        project = self._require_project(db, project_id)
        self.workflow.require_stage(project, ProcurementStage.legal_review.value)
        selected_vendor = self._require_selected_vendor(db, project)
        self._ensure_legal_review_materials_ready(db, project, selected_vendor)
        contract_comparison = self._build_uploaded_legal_contract_comparison(
            db, project=project, vendor=selected_vendor
        )
        retrieval_context: dict[str, object] | None = None
        query = payload.query.strip()
        if not query:
            retrieval_context = self._build_default_legal_review_context(
                db,
                project,
                selected_vendor,
                contract_comparison=contract_comparison,
            )
            query = self._render_legal_review_query(retrieval_context)
        review = self.agent_service.query(
            db,
            QueryRequest(
                query=query,
                session_id=project.chat_session_id or None,
                user_role=payload.user_role,
                top_k=payload.top_k,
                task_mode="legal_contract_review",
                tool_sequence=[
                    "retrieve_legal_redlines",
                    "compare_legal_clauses",
                ],
                retrieval_context=retrieval_context,
            ),
            current_user=UserProfileRead(
                id=f"project-{payload.user_role}",
                username=f"project-{payload.user_role}",
                display_name=f"Project {payload.user_role}",
                role=payload.user_role,
                department=project.department,
                status="active",
            ),
        )
        self._ensure_review_trace_id(review)
        project.chat_session_id = review.session_id
        review = self._attach_legal_contract_comparison(
            db,
            project=project,
            vendor=selected_vendor,
            review=review,
            contract_comparison=contract_comparison,
        )
        structured_review = self._build_legal_structured_review(project, selected_vendor, review)
        review = self._merge_legal_tool_trace(
            db,
            review=review,
            project=project,
            vendor=selected_vendor,
            structured_review=structured_review,
        )
        self._mark_legal_review_completed(db, project, structured_review)
        self.repository.create_decision(
            db,
            project_id=project.id,
            stage=project.current_stage,
            subject_type="vendor",
            subject_id=selected_vendor.id,
            decision_type="legal_ai_review",
            decision_by="system",
            ai_recommendation=self._derive_ai_recommendation(review.next_action, review.debug_summary),
            manual_decision="",
            decision_summary=review.answer,
            structured_summary_json=json.dumps(structured_review.model_dump(), ensure_ascii=False),
            reason="",
            trace_id=review.trace_id,
        )
        self.repository.clear_stage_risks(db, project.id, project.current_stage, linked_vendor_id=selected_vendor.id)
        risks = self._materialize_risks(db, project, review, linked_vendor_id=selected_vendor.id)
        project.risk_level = structured_review.risk_level or self._derive_risk_level(risks, review.next_action)
        self.workflow.refresh_active_stage_blocking_reason(db, project)
        db.commit()
        return ProjectLegalReviewResult(
            project=self.get_project_detail(db, project.id),
            review=review,
            assessment=structured_review,
            risks=[ProjectRiskRead.model_validate(risk) for risk in risks],
        )

    def _build_artifact_preview_text(self, db: Session, document: Document) -> str:
        source_path = (document.source_path or "").strip()
        if source_path:
            path = Path(source_path)
            if path.exists() and path.is_file():
                try:
                    source_name = path.name or document.title or "artifact.txt"
                    _, sections = self.document_parser.parse_bytes(name=source_name, data=path.read_bytes())
                    text = "\n\n".join(section.content.strip() for section in sections if section.content.strip())
                    if text:
                        return text[:12000]
                except Exception:
                    pass

        chunks = list(
            db.scalars(
                select(Chunk).where(Chunk.document_id == document.id).order_by(Chunk.order_index.asc()).limit(30)
            )
        )
        return "\n\n".join(chunk.content.strip() for chunk in chunks if chunk.content.strip())[:12000]

    def legal_decision(self, db: Session, project_id: str, payload: ProjectLegalDecisionRequest) -> ProjectDetailRead:
        return self.commands.legal_decision(db, project_id, payload)

    def final_approve(self, db: Session, project_id: str, payload: ProjectFinalApproveRequest) -> ProjectDetailRead:
        return self.commands.final_approve(db, project_id, payload)

    def final_return(self, db: Session, project_id: str, payload: ProjectFinalReturnRequest) -> ProjectDetailRead:
        return self.commands.final_return(db, project_id, payload)

    def cancel_project(self, db: Session, project_id: str, payload: ProjectCancelRequest) -> ProjectDetailRead:
        return self.commands.cancel_project(db, project_id, payload)

    def sign_project(self, db: Session, project_id: str, payload: ProjectSignRequest) -> ProjectDetailRead:
        return self.commands.sign_project(db, project_id, payload)

    def get_timeline(self, db: Session, project_id: str) -> list[ProjectTimelineEvent]:
        project = self._require_project(db, project_id)
        events: list[ProjectTimelineEvent] = []
        for stage in self.repository.list_stage_records(db, project.id):
            events.append(
                ProjectTimelineEvent(
                    kind="stage",
                    stage=stage.stage,
                    title=f"{stage.action}: {stage.to_stage or stage.stage}",
                    summary=stage.reason or stage.blocking_reason or f"Owner: {stage.owner_role}",
                    created_at=stage.started_at,
                )
            )
        for decision in self.repository.list_decisions(db, project.id):
            events.append(
                ProjectTimelineEvent(
                    kind="decision",
                    stage=decision.stage,
                    title=decision.decision_type,
                    summary=(decision.decision_summary or decision.reason)[:220],
                    created_at=decision.created_at,
                    trace_id=decision.trace_id,
                )
            )
        for risk in self.repository.list_risks(db, project.id):
            events.append(
                ProjectTimelineEvent(
                    kind="risk",
                    stage=risk.stage,
                    title=f"{risk.severity.title()} risk: {risk.risk_type}",
                    summary=risk.summary,
                    created_at=risk.created_at,
                    trace_id=risk.trace_id,
                )
            )
        for archive in self.repository.list_archive_snapshots(db, project.id):
            events.append(
                ProjectTimelineEvent(
                    kind="archive",
                    stage=archive.stage,
                    title="archive_snapshot",
                    summary="项目已生成归档快照。",
                    created_at=archive.created_at,
                )
            )
        events.sort(key=lambda item: item.created_at)
        return events

    def list_risks(self, db: Session, project_id: str) -> list[ProjectRiskRead]:
        self._require_project(db, project_id)
        return [ProjectRiskRead.model_validate(risk) for risk in self.repository.list_risks(db, project_id)]

    def _require_project(self, db: Session, project_id: str) -> ProcurementProject:
        return self.workflow.require_project(db, project_id)

    def _require_vendor(self, db: Session, project_id: str, vendor_id: str) -> VendorCandidate:
        return self.workflow.require_vendor(db, project_id, vendor_id)

    def _require_selected_vendor(self, db: Session, project: ProcurementProject) -> VendorCandidate:
        return self.workflow.require_selected_vendor(db, project)

    def assert_can_create_project(self, current_user: UserProfileRead) -> None:
        if current_user.role not in {"business", "admin"}:
            raise PermissionError("Only business or admin accounts can create projects.")

    def assert_can_create_demo_project(self, current_user: UserProfileRead) -> None:
        if current_user.role != "admin":
            raise PermissionError("Only admin accounts can create demo projects.")

    def assert_can_view_project(self, db: Session, project_id: str, current_user: UserProfileRead) -> None:
        project = self._require_project(db, project_id)
        if not self._can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")

    def assert_can_manage_stage(self, db: Session, project_id: str, current_user: UserProfileRead, action: str) -> None:
        project = self._require_project(db, project_id)
        if not self._can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")
        if action not in self._allowed_actions(project, current_user.role):
            raise PermissionError("Current account cannot perform this action at the current stage.")

    def assert_can_work_on_current_stage(self, db: Session, project_id: str, current_user: UserProfileRead) -> None:
        project = self._require_project(db, project_id)
        if not self._can_view_project(db, current_user, project):
            raise PermissionError("Project is not visible to the current account.")
        allowed_roles = {project.current_owner_role}
        if project.current_stage == ProcurementStage.final_approval.value:
            allowed_roles.add("admin")
        if project.current_stage == ProcurementStage.manager_review.value and current_user.role == "business":
            allowed_roles.add("business")
        if current_user.role not in allowed_roles:
            raise PermissionError("Current account cannot edit tasks or materials in this stage.")

    def _can_view_project(self, db: Session, current_user: UserProfileRead, project: ProcurementProject) -> bool:
        return self.query.can_view_project(db, current_user, project)

    def _sync_business_input_vendor(self, db: Session, project: ProcurementProject) -> None:
        vendors = self.repository.list_vendor_candidates(db, project.id)
        business_input_vendor = next((vendor for vendor in vendors if vendor.source_platform == "business_input"), None)
        if project.vendor_name:
            if business_input_vendor is None:
                self.repository.create_vendor_candidate(
                    db,
                    project_id=project.id,
                    vendor_name=project.vendor_name,
                    source_platform="business_input",
                    source_url="",
                    contact_name="",
                    contact_email="",
                    contact_phone="",
                    profile_summary=project.summary,
                    procurement_notes="业务草稿更新时同步的初始候选供应商。",
                    handles_company_data=bool(project.data_scope and project.data_scope != "none"),
                    requires_system_integration=project.category in {"software", "customer-support-saas"},
                    quoted_amount=float(project.budget_amount or 0),
                )
            elif business_input_vendor.status in {
                VendorCandidateStatus.candidate.value,
                VendorCandidateStatus.shortlisted.value,
            }:
                business_input_vendor.vendor_name = project.vendor_name
                business_input_vendor.profile_summary = project.summary
        elif (
            business_input_vendor is not None and business_input_vendor.status == VendorCandidateStatus.candidate.value
        ):
            business_input_vendor.status = VendorCandidateStatus.rejected.value
            business_input_vendor.manual_decision = "removed_from_draft"
            business_input_vendor.manual_reason = "业务草稿中移除了初始候选供应商。"

    def _sync_procurement_selection_state(
        self,
        db: Session,
        project: ProcurementProject,
        vendor: VendorCandidate,
    ) -> None:
        if project.current_stage != ProcurementStage.procurement_sourcing.value:
            return
        self.workflow.ensure_stage_defaults(db, project, ProcurementStage.procurement_sourcing.value)
        review = self._structured_review_from_json(vendor.ai_review_json)
        recommendation = (
            review.recommendation if review is not None else vendor.ai_recommendation or "review_with_risks"
        )
        conclusion = (
            review.conclusion
            if review is not None
            else vendor.ai_review_summary or "Procurement selected the supplier after the sourcing review."
        )
        for task in self.repository.list_tasks(db, project.id):
            if task.stage != ProcurementStage.procurement_sourcing.value or not task.required:
                continue
            if task.task_type == "sourcing" and "比选" not in task.title:
                task.status = "done"
                task.details = f"Supplier materials were collected and parsed for {vendor.vendor_name}."
            elif task.task_type == "sourcing":
                task.status = "done"
                task.details = f"System review finished. Current recommendation: {recommendation}."
            elif task.task_type == "selection":
                task.status = "done"
                task.details = f"Procurement selected {vendor.vendor_name} as the target supplier."
        for artifact in self.repository.list_artifacts(db, project.id):
            if artifact.stage != ProcurementStage.procurement_sourcing.value or not artifact.required:
                continue
            artifact.direction = "internal"
            artifact.version_no = max(int(artifact.version_no or 1), 1)
            if artifact.artifact_type == "vendor_comparison_sheet":
                artifact.status = "provided"
                artifact.notes = f"System comparison completed. Current target supplier: {vendor.vendor_name}."
            elif artifact.artifact_type == "procurement_recommendation":
                artifact.status = "provided"
                artifact.linked_vendor_id = vendor.id
                artifact.notes = conclusion

    def _vendor_contact_summary(self, vendor: VendorCandidate) -> str:
        contact_bits = [
            f"Contact: {vendor.contact_name}" if (vendor.contact_name or "").strip() else "",
            f"Email: {vendor.contact_email}" if (vendor.contact_email or "").strip() else "",
            f"Phone: {vendor.contact_phone}" if (vendor.contact_phone or "").strip() else "",
            f"Public source: {vendor.source_url}" if (vendor.source_url or "").strip() else "",
        ]
        summary = "; ".join(item for item in contact_bits if item)
        return (
            summary
            or "No direct contact details were captured yet. Legal can use the public source as the initial contact path."
        )

    def _has_stage_artifact(
        self,
        artifacts: list[ProjectArtifact],
        stage: str,
        artifact_type: str | tuple[str, ...],
        linked_vendor_id: str,
    ) -> bool:
        return self.workflow.has_stage_artifact(artifacts, stage, artifact_type, linked_vendor_id)

    def _materialize_risks(
        self, db: Session, project: ProcurementProject, review, *, linked_vendor_id: str
    ) -> list[ProjectRisk]:
        debug_summary = review.debug_summary or {}
        risk_flags = list(debug_summary.get("risk_flags", []))
        comparison_view = debug_summary.get("comparison_view")
        if isinstance(comparison_view, dict):
            risk_flags.extend(comparison_view.get("risk_flags", []))
        if not risk_flags and review.next_action != "answer":
            risk_flags.append("manual_follow_up_required")
        risks: list[ProjectRisk] = []
        for flag in dict.fromkeys(risk_flags):
            risks.append(
                self.repository.create_risk(
                    db,
                    project_id=project.id,
                    linked_vendor_id=linked_vendor_id,
                    stage=project.current_stage,
                    risk_type=str(flag),
                    severity=self._risk_severity_from_flag(str(flag)),
                    summary=self._risk_summary_from_flag(str(flag)),
                    status="open",
                    trace_id=review.trace_id,
                )
            )
        return risks

    def _derive_ai_recommendation(self, next_action: str, debug_summary: dict[str, object]) -> str:
        risk_flags = list(debug_summary.get("risk_flags", []))
        comparison_view = debug_summary.get("comparison_view")
        if isinstance(comparison_view, dict):
            risk_flags.extend(comparison_view.get("risk_flags", []))
        if next_action != "answer":
            return "needs_follow_up"
        if risk_flags:
            return "review_with_risks"
        return "recommend_proceed"

    def _risk_summary_from_flag(self, flag: str) -> str:
        mapping = {
            "missing_audit_rights": "Supplier response appears to weaken or remove audit rights.",
            "missing_security_incident_notice": "Security incident notification terms appear insufficient or missing.",
            "missing_data_processing_terms": "Data processing protections require legal or privacy review.",
            "liability_cap_weakened": "Liability cap language appears weaker than the standard template.",
            "unknown_data_residency": "Data hosting or residency location is not clear for a data-related supplier.",
            "unclear_subprocessor_arrangements": "Subprocessor or outsourcing arrangements are mentioned but not clearly explained.",
            "manual_follow_up_required": "Evidence is not strong enough for automatic progression and needs manual review.",
        }
        if re.search(r"[\u4e00-\u9fff]", flag):
            return flag
        return mapping.get(flag, f"Review flagged risk: {flag.replace('_', ' ')}.")

    def _risk_severity_from_flag(self, flag: str) -> str:
        if re.search(r"(缺少|弱化|红线|责任上限|数据处理|审计权)", flag):
            return "high"
        if flag in {
            "missing_audit_rights",
            "missing_data_processing_terms",
            "liability_cap_weakened",
            "unknown_data_residency",
        }:
            return "high"
        if flag in {
            "missing_security_incident_notice",
            "manual_follow_up_required",
            "unclear_subprocessor_arrangements",
        }:
            return "medium"
        return "low"

    def _derive_risk_level(self, risks: list[ProjectRisk], next_action: str) -> str:
        severities = {risk.severity for risk in risks}
        if "high" in severities:
            return "high"
        if next_action != "answer" or "medium" in severities:
            return "medium"
        return "low"

    def _allowed_actions(self, project: ProcurementProject, viewer_role: str) -> list[str]:
        return self.query.allowed_actions(project, viewer_role)

    def _serialize_vendor(self, vendor: VendorCandidate) -> VendorCandidateRead:
        payload = VendorCandidateRead.model_validate(vendor).model_dump()
        payload["structured_review"] = self._structured_review_from_json(vendor.ai_review_json)
        return VendorCandidateRead(**payload)

    def _serialize_decision(self, decision) -> ProjectDecisionRead:
        payload = ProjectDecisionRead.model_validate(decision).model_dump()
        payload["structured_summary"] = self._structured_review_from_json(decision.structured_summary_json)
        return ProjectDecisionRead(**payload)
