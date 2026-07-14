from __future__ import annotations

from dataclasses import dataclass

from app.models.entities import ProcurementStage


@dataclass(frozen=True)
class StageBlueprint:
    stage: ProcurementStage
    owner_role: str
    required_tasks: list[tuple[str, str, str]]
    required_artifacts: list[tuple[str, str, str]]


@dataclass(frozen=True)
class ProcurementAgentVendorDraft:
    vendor_name: str
    source_platform: str = ""
    source_url: str = ""
    contact_name: str = ""
    contact_email: str = ""
    contact_phone: str = ""
    profile_summary: str = ""
    procurement_notes: str = ""
    handles_company_data: bool = False
    requires_system_integration: bool = False
    data_processing_description: str = ""
    integration_description: str = ""
    security_compliance_description: str = ""
    quoted_amount: float = 0.0
    ai_recommendation: str = ""


@dataclass(frozen=True)
class ProcurementMaterialText:
    name: str
    source_type: str
    text: str
    file_size: int = 0
    stored_name: str = ""


@dataclass(frozen=True)
class SupplierProfileInsights:
    extraction_mode: str = "rules_only"
    confidence: float = 0.0
    vendor_name: str = ""
    company_summary: str = ""
    products_services: str = ""
    data_involvement: str = ""
    security_signals: tuple[str, ...] = ()
    compliance_signals: tuple[str, ...] = ()
    legal_signals: tuple[str, ...] = ()
    source_urls: tuple[str, ...] = ()
    missing_materials: tuple[str, ...] = ()
    recommended_focus: str = ""


@dataclass(frozen=True)
class ProcurementMaterialGate:
    decision: str = "fail"
    relevance_score: float = 0.0
    matched_material_types: tuple[str, ...] = ()
    blocking_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProcurementRequirementCheck:
    key: str
    label: str
    status: str
    required: bool = True
    evidence_titles: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class SupplierDossier:
    vendor_name: str = ""
    legal_entity: str = ""
    service_model: str = ""
    source_urls: tuple[str, ...] = ()
    data_access_level: str = "unknown"
    hosting_region: str = ""
    subprocessor_signal: str = "unknown"
    security_signal_summary: tuple[str, ...] = ()
