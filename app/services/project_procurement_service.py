from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.models.entities import (
    ProcurementProject,
    ProcurementStage,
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
    ProjectDetailRead,
    ProjectRiskRead,
    SupplierDossierRead,
    SupplierProfileRead,
    StructuredReviewRead,
    VendorCandidateCreate,
    VendorCandidateRead,
    VendorReviewRequest,
    VendorReviewResult,
    VendorSelectRequest,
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
from app.services.project_procurement import ProcurementAnalysisMixin
from app.services.project_query import ProjectQueryService
from app.services.project_workflow import ProjectWorkflowService


from app.services.project_review_support import ProjectReviewSupport


class ProcurementReviewService(ProcurementAnalysisMixin, ProjectReviewSupport):
    def __init__(
        self,
        *,
        repository: ProjectRepository,
        agent_service: ProcureOpsAgentService,
        workflow: ProjectWorkflowService,
        storage_dir: Path,
    ) -> None:
        super().__init__(repository=repository, workflow=workflow)
        self.agent_service = agent_service
        self.query: ProjectQueryService | None = None
        self._commands: ProjectCommandService | None = None
        self.procurement_material_dir = storage_dir / "procurement_materials"
        self.procurement_material_dir.mkdir(parents=True, exist_ok=True)
        self.document_parser = DocumentParser()

    def bind_application_services(
        self,
        *,
        query: ProjectQueryService,
        commands: ProjectCommandService,
    ) -> None:
        self.query = query
        self._commands = commands

    @property
    def commands(self) -> ProjectCommandService:
        if self._commands is None:
            raise RuntimeError("ProcurementReviewService command port has not been bound.")
        return self._commands

    def get_project_detail(self, db: Session, project_id: str) -> ProjectDetailRead:
        if self.query is None:
            raise RuntimeError("ProcurementReviewService query port has not been bound.")
        return self.query.get_project_detail(db, project_id)

    def read_material_session(self, raw_json: str) -> ProcurementMaterialSessionRead | None:
        return self._procurement_material_session_from_json(raw_json)

    def serialize_vendor(self, vendor: VendorCandidate) -> VendorCandidateRead:
        return self._serialize_vendor(vendor)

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
