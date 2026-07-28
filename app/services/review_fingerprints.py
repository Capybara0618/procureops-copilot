from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    Document,
    IndexingTaskStatus,
    ProcurementProject,
    ProjectArtifact,
    VendorCandidate,
)
from app.services.project_domain import ProcurementAgentVendorDraft, ProcurementMaterialText


LEGAL_OUR_CONTRACT_TYPES = ("our_procurement_contract",)
LEGAL_COUNTERPARTY_CONTRACT_TYPES = ("counterparty_redline_contract",)


def _fingerprint(payload: dict[str, object]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _knowledge_snapshot(db: Session, *, domain: str) -> list[dict[str, object]]:
    prefix = "采购核心-" if domain == "procurement" else "法务核心-"
    statement = (
        select(Document)
        .where(
            Document.title.startswith(prefix),
            Document.status == IndexingTaskStatus.indexed.value,
        )
        .order_by(Document.title.asc())
    )
    return [
        {
            "id": document.id,
            "title": document.title,
            "version": document.version,
            "sha256": document.sha256,
        }
        for document in db.scalars(statement)
    ]


def procurement_review_fingerprint(
    db: Session,
    *,
    project: ProcurementProject,
    draft: ProcurementAgentVendorDraft,
    materials: list[ProcurementMaterialText],
) -> str:
    return _fingerprint(
        {
            "schema": "procurement-review-v1",
            "project": {
                "id": project.id,
                "category": project.category,
                "budget_amount": project.budget_amount,
                "currency": project.currency,
                "summary": project.summary,
                "data_scope": project.data_scope,
            },
            "supplier": {
                "vendor_name": draft.vendor_name,
                "source_platform": draft.source_platform,
                "source_url": draft.source_url,
                "contact_name": draft.contact_name,
                "contact_email": draft.contact_email,
                "contact_phone": draft.contact_phone,
                "profile_summary": draft.profile_summary,
                "procurement_notes": draft.procurement_notes,
                "handles_company_data": draft.handles_company_data,
                "requires_system_integration": draft.requires_system_integration,
                "data_processing_description": draft.data_processing_description,
                "integration_description": draft.integration_description,
                "security_compliance_description": draft.security_compliance_description,
                "quoted_amount": draft.quoted_amount,
            },
            "materials": [
                {
                    "name": material.name,
                    "source_type": material.source_type,
                    "sha256": hashlib.sha256(material.text.encode("utf-8")).hexdigest(),
                }
                for material in materials
            ],
            "knowledge": _knowledge_snapshot(db, domain="procurement"),
        }
    )


def legal_review_fingerprint(
    db: Session,
    *,
    project: ProcurementProject,
    vendor: VendorCandidate,
    artifacts: list[ProjectArtifact],
    our_contract_types: tuple[str, ...],
    counterparty_contract_types: tuple[str, ...],
) -> str:
    contract_types = set((*our_contract_types, *counterparty_contract_types))
    contract_inputs: list[dict[str, object]] = []
    for artifact in sorted(
        (
            item
            for item in artifacts
            if item.stage == "legal_review"
            and item.artifact_type in contract_types
            and item.linked_vendor_id in {"", vendor.id}
        ),
        key=lambda item: (item.artifact_type, item.id),
    ):
        document = db.get(Document, artifact.document_id) if artifact.document_id else None
        contract_inputs.append(
            {
                "artifact_id": artifact.id,
                "artifact_type": artifact.artifact_type,
                "artifact_version": artifact.version_no,
                "document_id": artifact.document_id,
                "document_version": document.version if document else 0,
                "document_sha256": document.sha256 if document else "",
                "document_status": document.status if document else "",
            }
        )
    return _fingerprint(
        {
            "schema": "legal-review-v1",
            "project_id": project.id,
            "supplier": {
                "id": vendor.id,
                "vendor_name": vendor.vendor_name,
                "source_url": vendor.source_url,
            },
            "contracts": contract_inputs,
            "knowledge": _knowledge_snapshot(db, domain="legal"),
        }
    )
