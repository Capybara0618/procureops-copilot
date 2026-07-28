from __future__ import annotations

import re


LEGAL_CLAUSE_RULES: tuple[dict[str, object], ...] = (
    {
        "name": "责任上限",
        "patterns": ["责任上限", "赔偿上限", "liability cap", "limitation of liability"],
        "weak_patterns": ["三个月", "3个月", "不超过三个月", "不超过3个月", "仅限", "不超过.*服务费"],
        "critical": True,
    },
    {
        "name": "赔偿责任",
        "patterns": ["赔偿", "违约责任", "indemnity", "indemnification"],
        "weak_patterns": ["不承担赔偿", "仅退还费用", "间接损失免责", "排除.*赔偿"],
        "critical": True,
    },
    {
        "name": "审计权",
        "patterns": ["审计权", "审计", "审计证明", "audit right", "audit rights"],
        "weak_patterns": ["不接受审计", "不接受.*审计", "不得审计", "仅提供自评", "仅提供.*自评", "无需提供"],
        "critical": True,
    },
    {
        "name": "数据处理",
        "patterns": ["数据处理", "个人信息", "处理目的", "跨境传输", "data processing", "dpa"],
        "weak_patterns": ["自行安排分包", "关联部署地点", "运营需要", "改变处理目的", "可.*跨境", "可.*传输"],
        "critical": True,
    },
    {
        "name": "保密义务",
        "patterns": ["保密义务", "保密信息", "confidential", "confidentiality"],
        "weak_patterns": ["无需承担保密义务", "仅尽合理努力", "可向第三方披露", "保密期限.*终止"],
        "critical": True,
    },
    {
        "name": "安全事件通知",
        "patterns": ["安全事件", "通知时限", "二十四小时", "24小时", "breach notice", "security incident"],
        "weak_patterns": ["合理可行", "尽快通知", "不承诺", "无固定", "不保证"],
        "critical": True,
    },
    {
        "name": "分包限制",
        "patterns": ["分包", "转包", "子处理", "subcontractor", "sub-processor"],
        "weak_patterns": ["自行安排分包", "无需同意", "可.*分包", "自行.*转包"],
        "critical": True,
    },
    {
        "name": "便利终止",
        "patterns": ["便利终止", "无因终止", "解除合同", "termination for convenience"],
        "weak_patterns": [
            "不得无故终止",
            "不接受便利终止",
            "只能.*违约.*终止",
            "不得提前解除合同",
            "除非.*违约.*解除合同",
        ],
        "critical": True,
    },
    {
        "name": "付款条款",
        "patterns": ["付款", "发票", "payment terms", "invoice", "net 45"],
        "weak_patterns": ["预付款", "立即付款", "逾期.*高额", "四十五日", "45日"],
        "critical": False,
    },
    {
        "name": "服务水平",
        "patterns": ["服务水平", "服务赔偿", "SLA", "service level", "service credit"],
        "weak_patterns": ["不承诺.*服务水平", "不提供.*赔偿", "仅尽力"],
        "critical": False,
    },
    {
        "name": "争议解决与适用法律",
        "patterns": ["争议解决", "适用法律", "管辖法院", "governing law", "jurisdiction"],
        "weak_patterns": ["供应商所在地法院", "适用境外法律", "境外仲裁", "单方选择管辖"],
        "critical": False,
    },
)


def find_clause_snippet(text: str, patterns: list[str]) -> str:
    normalized = text or ""
    lowered_text = normalized.lower()
    for pattern in patterns:
        index = lowered_text.find(pattern.lower())
        if index < 0:
            continue
        start = max(0, index - 80)
        end = min(len(normalized), index + len(pattern) + 180)
        return re.sub(r"\s+", " ", normalized[start:end]).strip()
    return ""


def has_weak_clause_signal(snippet: str, weak_patterns: list[str]) -> bool:
    for pattern in weak_patterns:
        if ".*" not in pattern:
            if pattern.lower() in snippet.lower():
                return True
            continue
        try:
            if re.search(pattern, snippet, re.IGNORECASE):
                return True
        except re.error:
            if pattern.lower().replace(".*", "") in snippet.lower():
                return True
    return False
