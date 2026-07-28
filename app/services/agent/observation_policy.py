from __future__ import annotations


class ObservationPolicy:
    """Deterministically turns bounded tool output into an evidence status."""

    def evaluate(
        self,
        *,
        investigation: dict[str, object],
        execution: dict[str, object],
        evidence_assessment: dict[str, object],
    ) -> dict[str, object]:
        if str(execution.get("status", "error")) != "success":
            return {
                "status": "missing",
                "rationale": "工具执行失败，尚未取得可验证证据。",
                "evidence_gap": str(execution.get("output_summary") or "需要重新选择工具或调整查询"),
            }

        tool_name = str(execution.get("tool_name", ""))
        output = dict(execution.get("output", {}))
        if tool_name == "search_knowledge":
            support_score = float(evidence_assessment.get("support_score", 0.0) or 0.0)
            citation_ids = list(evidence_assessment.get("citation_ids", []))
            available_citation_count = int(evidence_assessment.get("available_citation_count", 0) or 0)
            requirement_coverage = float(evidence_assessment.get("required_evidence_coverage", 0.0) or 0.0)
            semantic_support = float(evidence_assessment.get("semantic_support_score", 0.0) or 0.0)
            support_basis = str(evidence_assessment.get("support_basis", "none"))
            supported = (
                bool(citation_ids)
                and available_citation_count > 0
                and support_basis
                in {
                    "lexical",
                    "semantic",
                    "expected_source",
                }
            )
            return {
                "status": "supported" if supported else "missing",
                "rationale": (
                    f"证据需求覆盖已验证（basis={support_basis}, score={support_score:.2f}, "
                    f"required_coverage={requirement_coverage:.2f}, semantic={semantic_support:.2f}）。"
                    if supported
                    else "检索虽然返回了片段，但未覆盖该调查项明确要求的证据。"
                ),
                "evidence_gap": "" if supported else str(investigation.get("required_evidence") or "直接制度依据"),
            }
        if tool_name == "inspect_supplier_profile":
            missing_materials = [str(item).strip().lower() for item in output.get("missing_materials", [])]
            investigation_text = " ".join(
                [str(investigation.get("question", "")), str(investigation.get("required_evidence", ""))]
            ).lower()
            known_missing = any(item and item in investigation_text for item in missing_materials)
            if known_missing:
                return {
                    "status": "blocked",
                    "rationale": "项目上下文已明确该项材料缺失，重复读取供应商画像无法补齐原始材料。",
                    "evidence_gap": "需要供应商或人工补充原始材料",
                }
            observed = bool(output.get("fact_count") or output.get("risk_signals") or output.get("missing_materials"))
            return {
                "status": "supported" if observed else "blocked",
                "rationale": (
                    "已读取与调查项相关的供应商事实与缺口。"
                    if observed
                    else "供应商事实为空，或该工具与调查证据类型不匹配。"
                ),
                "evidence_gap": "" if observed else "相关供应商画像、风险信号或材料清单",
            }
        if tool_name == "inspect_contract_changes":
            observed = bool(
                output.get("difference_count") or output.get("clause_descriptions") or output.get("contract_snippets")
            )
            return {
                "status": "supported" if observed else "blocked",
                "rationale": (
                    "已读取与调查项相关的合同差异或条款片段。"
                    if observed
                    else "合同差异为空，或该工具与调查证据类型不匹配。"
                ),
                "evidence_gap": "" if observed else "相关合同原文、标准模板或差异摘要",
            }
        if tool_name == "compare_evidence":
            skipped = bool(output.get("skipped"))
            return {
                "status": "missing" if skipped else "supported",
                "rationale": "可比较文档不足。" if skipped else "已完成跨文档条款与风险对比。",
                "evidence_gap": "至少两份可比较文档" if skipped else "",
            }
        return {
            "status": "missing",
            "rationale": "工具输出尚不能证明调查问题已解决。",
            "evidence_gap": str(investigation.get("required_evidence") or "直接证据"),
        }
