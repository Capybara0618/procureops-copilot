from __future__ import annotations

import re


INSTRUCTION_PREFIXES = (
    "你是",
    "请基于",
    "请结合",
    "请判断",
    "请输出",
    "请给出",
    "你的任务",
    "重点回答",
    "请说明",
    "respond with",
    "return a",
    "you are",
)


class QueryRewriter:
    """Converts compact domain context into deterministic retrieval queries."""

    def rewrite(self, query: str) -> str:
        normalized = " ".join(query.strip().split())
        if not normalized:
            return ""

        structured_rewrite = self.rewrite_structured_procurement_query(query)
        if structured_rewrite:
            return structured_rewrite
        legal_rewrite = self.rewrite_structured_legal_query(query)
        if legal_rewrite:
            return legal_rewrite

        fragments = self.extract_query_fragments(normalized)
        deduped = self.dedupe_fragments(fragments)
        concise = " ".join(deduped[:5]).strip()
        if not concise:
            return normalized[:240]
        if concise == normalized:
            return concise
        if len(concise) >= max(24, int(len(normalized) * 0.9)):
            return normalized[:240]
        return concise

    def build_variants(self, query: str, plan: dict[str, object] | None = None) -> list[str]:
        context = dict((plan or {}).get("retrieval_context", {}) or {})
        plan_variants = [
            str(variant).strip() for variant in (plan or {}).get("query_variants", []) if str(variant).strip()
        ]
        investigation_scoped = bool(str((plan or {}).get("investigation_id", "")).strip())
        variants: list[str] = []
        if investigation_scoped:
            variants.append(query.strip())
            variants.extend(plan_variants)
            if context:
                variants.extend(self.build_context_variants(context))
        elif context:
            variants.extend(self.build_context_variants(context))
        else:
            variants.append(query.strip())
            rewritten = self.rewrite(query)
            if rewritten and rewritten not in variants:
                variants.append(rewritten)

        for variant_text in plan_variants:
            if variant_text not in variants:
                variants.append(variant_text)
        if not variants and query.strip():
            variants.append(query.strip())
        cleaned = [variant[:240] for variant in variants if variant]
        if context and "legal" not in str(context.get("review_node", "")):
            return cleaned[:3]
        return cleaned

    @classmethod
    def build_context_variants(cls, context: dict[str, object]) -> list[str]:
        explicit = cls.context_list(context, "query_variants")
        if explicit:
            return list(dict.fromkeys(item[:240] for item in explicit if item.strip()))[:8]

        focus_terms = cls.context_list(context, "focus_terms")
        risk_signals = cls.context_list(context, "risk_signals")
        missing_materials = cls.context_list(context, "missing_fields") or cls.context_list(
            context, "missing_materials"
        )
        business_context = cls.context_list(context, "business_context")
        clause_differences = cls.context_list(context, "clause_differences")
        clause_descriptions = cls.context_list(context, "clause_descriptions")
        contract_snippets = cls.context_list(context, "contract_snippets")
        project = context.get("project") if isinstance(context.get("project"), dict) else {}
        supplier = context.get("supplier") if isinstance(context.get("supplier"), dict) else {}

        variants: list[str] = []
        review_node = str(context.get("review_node", ""))
        if "legal" in review_node:
            variants.extend(
                [
                    " ".join([*business_context[:2], *clause_descriptions[:2], *focus_terms[:2]]),
                    " ".join([*clause_differences[:4], *focus_terms[:3]]),
                    " ".join([*clause_descriptions[:3], *contract_snippets[:2]]),
                    " ".join([*focus_terms[:5], "合同红线", "标准模板要求"]),
                ]
            )
        else:
            project_terms = [
                str(project.get("category", "")).strip(),
                str(project.get("data_scope", "")).strip(),
                str(project.get("summary", "")).strip(),
            ]
            supplier_baseline_terms = [
                str(supplier.get("service_model", "")).strip(),
                str(supplier.get("profile_summary", "")).strip(),
            ]
            supplier_usage_terms = [
                str(supplier.get("usage_context", "")).strip(),
                str(supplier.get("data_processing_description", "")).strip(),
                str(supplier.get("integration_description", "")).strip(),
                str(supplier.get("security_compliance_description", "")).strip(),
            ]
            variants.extend(
                [
                    " ".join([*project_terms[:3], *supplier_baseline_terms, "供应商准入", "采购制度依据"]),
                    " ".join([*risk_signals[:5], *focus_terms[:8]]),
                ]
            )
            if missing_materials:
                variants.append(" ".join([*missing_materials[:4], "供应商信息完整性", "必填字段", "信息补充要求"]))
            else:
                variants.append(" ".join([*supplier_usage_terms, *business_context[:2], *focus_terms[:6]]))

        cleaned = [re.sub(r"\s+", " ", item).strip() for item in variants]
        return list(dict.fromkeys(item[:240] for item in cleaned if item.strip()))[:3]

    @staticmethod
    def context_list(context: dict[str, object], key: str) -> list[str]:
        value = context.get(key, [])
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    @staticmethod
    def dedupe_fragments(fragments: list[str]) -> list[str]:
        results: list[str] = []
        seen: set[str] = set()
        for fragment in fragments:
            cleaned = fragment.strip().strip(",;，；")
            if len(cleaned) < 2:
                continue
            lowered = cleaned.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            results.append(cleaned)
        return results

    @classmethod
    def rewrite_structured_procurement_query(cls, query: str) -> str:
        if "采购场景" not in query or "检索重点" not in query:
            return ""

        priority_keys = (
            "项目名称",
            "项目摘要",
            "服务类型",
            "产品/服务简介",
            "风险信号",
            "缺失材料",
            "采购额外关注点",
            "检索重点",
        )
        section = ""
        fragments: list[str] = []
        for raw_line in query.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.endswith("：") and not line.startswith("-"):
                section = line[:-1]
                continue
            if not line.startswith("-"):
                continue

            item = line[1:].strip()
            parts = re.split(r"[:：]\s*", item, maxsplit=1)
            if len(parts) == 2:
                key, value = parts[0].strip(), parts[1].strip()
            else:
                key, value = section, item
            if not value or value in {"未提供", "未识别", "none", "unknown"}:
                continue
            if key in priority_keys or section in priority_keys:
                fragments.append(value)

        return " ".join(cls.dedupe_fragments(fragments)[:14])[:420].strip()

    @classmethod
    def rewrite_structured_legal_query(cls, query: str) -> str:
        if "法务合同红线审查" not in query and "差异摘要=" not in query and "差异描述=" not in query:
            return ""

        fragments: list[str] = []
        for raw_line in query.splitlines():
            line = raw_line.strip()
            if not line or "=" not in line:
                continue
            key, value = (item.strip() for item in line.split("=", 1))
            if not value or key in {"项目", "供应商", "输出要求"}:
                continue
            if key in {"业务场景", "差异描述", "差异摘要"}:
                fragments.extend(part.strip() for part in re.split(r"[；;|]", value) if part.strip())
            elif key in {"检索主题", "审查关注"}:
                fragments.extend(part.strip() for part in re.split(r"[、,，;；|]", value) if part.strip())
            elif key == "合同片段":
                fragments.extend(part.strip() for part in value.split("|") if part.strip())
        return " ".join(cls.dedupe_fragments(fragments)[:8])[:280].strip()

    @staticmethod
    def extract_legal_focus_terms(text: str) -> list[str]:
        return [
            term
            for term in (
                "责任上限",
                "赔偿责任",
                "审计权",
                "数据处理",
                "保密义务",
                "安全事件通知",
                "分包限制",
                "便利终止",
                "付款条款",
                "服务水平",
                "争议解决与适用法律",
                "合同审查红线",
                "标准主服务协议",
                "供应商回传红线",
                "数据处理检查清单",
            )
            if term in text
        ]

    @staticmethod
    def extract_query_fragments(normalized: str) -> list[str]:
        working_text = normalized.replace("。", "\n").replace("；", "\n")
        coarse_lines = re.split(r"[\n\r]+|\s+-\s+", working_text)
        fragments: list[str] = []
        for raw_line in coarse_lines:
            line = re.sub(r"^[\-\*\u2022]+\s*", "", raw_line.strip())
            if not line:
                continue
            lowered = line.lower()
            if any(lowered.startswith(prefix) for prefix in INSTRUCTION_PREFIXES):
                continue
            parts = re.split(r"[:：]\s*", line, maxsplit=1)
            if len(parts) == 2:
                key, value = parts[0].strip(), parts[1].strip()
                if value and len(value) > 2:
                    fragments.append(value)
                    continue
                if key and len(key) > 2:
                    fragments.append(key)
                    continue
            fragments.append(line)
        return fragments
