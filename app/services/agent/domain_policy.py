from __future__ import annotations


LEGAL_THEME_EVIDENCE_HINTS: dict[str, tuple[str, ...]] = {
    "责任上限与责任限制": (
        "法务核心-合同审查红线指引.md",
        "法务核心-标准主服务协议模板.md",
    ),
    "审计权与安全事件": (
        "法务核心-数据处理协议条款基线.md",
        "法务核心-数据处理供应商检查清单.md",
        "法务核心-保密与信息安全附件基线.md",
    ),
    "保密与信息安全": ("法务核心-保密与信息安全附件基线.md",),
    "数据处理与删除": (
        "法务核心-数据处理协议条款基线.md",
        "法务核心-数据处理供应商检查清单.md",
        "法务核心-续约终止与退出迁移指引.md",
    ),
    "跨境与子处理方": ("法务核心-跨境传输与子处理方规则.md",),
    "知识产权与侵权": ("法务核心-知识产权与侵权赔偿指引.md",),
    "AI数据与输出责任": ("法务核心-AI数据与模型条款指引.md",),
    "服务水平与连续性": ("法务核心-服务水平与业务连续性条款.md",),
    "续约终止与退出": ("法务核心-续约终止与退出迁移指引.md",),
    "付款税务与发票": ("法务核心-付款税务与发票条款指引.md",),
    "变更控制与验收": ("法务核心-变更控制与验收条款指引.md",),
    "适用法律与争议": ("法务核心-适用法律与争议解决红线.md",),
}

PROCUREMENT_THEME_EVIDENCE_HINTS: dict[str, tuple[str, ...]] = {
    "竞争性比选与单一来源": ("采购核心-竞争性比选与单一来源规则.md",),
    "预算与审批层级": (
        "采购核心-预算例外处理说明.md",
        "采购核心-采购审批矩阵.md",
    ),
    "AI服务准入": ("采购核心-AI服务采购专项要求.md",),
    "试用转正式采购": ("采购核心-试用转正式采购规则.md",),
    "续费与价格治理": ("采购核心-软件续费与价格治理.md",),
    "验收变更与付款": ("采购核心-验收变更与付款控制.md",),
    "外包与服务交付": ("采购核心-外包与服务类供应商筛选要点.md",),
    "系统接入与权限控制": ("采购核心-系统接入类采购补充要求.md",),
    "数据处理与跨境存储": ("采购核心-第三方数据处理补充说明.md",),
    "子处理方与分包": ("采购核心-第三方数据处理补充说明.md",),
    "安全与合规能力": ("采购核心-安全评审操作流程.md",),
    "小额快速引入边界": ("采购核心-小额SaaS快速引入指引.md",),
    "主体与来源核验": (
        "采购核心-供应商背景核验清单.md",
        "采购核心-供应商准入办法.md",
    ),
}


def task_defaults(task_mode: str) -> dict[str, list[str]]:
    if task_mode == "legal_contract_review":
        return {
            "source_type_hints": ["markdown", "text"],
            "document_hints": ["法务核心", "合同边界", "模板要求", "风险处理", "审查说明"],
            "domain_labels": ["legal", "contract_review"],
        }
    return {
        "source_type_hints": ["faq_csv", "markdown", "text"],
        "document_hints": ["采购核心", "供应商准入", "采购审批矩阵", "安全评审"],
        "domain_labels": ["procurement", "vendor_fit"],
    }


def procurement_document_hints(query: str) -> list[str]:
    normalized = " ".join(str(query).split())
    rules = (
        (("报价", "预算", "超过", "超预算", "批的钱", "金额", "谁确认"), ("预算例外处理说明", "采购审批矩阵")),
        (
            ("客户", "员工", "业务记录", "用户工单", "联系方式", "资料", "数据", "存储", "删除", "分包"),
            ("安全评审操作流程", "第三方数据处理补充说明"),
        ),
        (
            ("接口", "API", "SSO", "插件", "日志", "账号", "内部系统", "内部流程", "接入", "权限"),
            ("系统接入类采购补充要求", "安全评审操作流程"),
        ),
        (("截图", "转发", "二手", "来源", "主体", "官网", "线索"), ("供应商背景核验清单", "供应商准入办法")),
        (
            ("通用", "泛", "表单", "任务流", "协作", "专业场景", "匹配"),
            ("外包与服务类供应商筛选要点", "供应商准入办法"),
        ),
        (
            ("外包", "驻场", "工作室", "培训", "线下服务", "换人", "人员"),
            ("外包与服务类供应商筛选要点", "供应商准入办法"),
        ),
        (("试用", "POC", "免费", "生产环境", "持续使用", "转正式"), ("试用转正式采购规则", "采购升级判断案例集")),
        (("常见问题", "补交", "报价单", "发起准入"), ("常见问答", "供应商准入办法")),
        (("审批", "签约", "下单", "口头同意", "加签"), ("采购审批矩阵",)),
        (("小额", "几千", "一万", "快速通道", "快速引入"), ("小额SaaS快速引入指引",)),
        (("单一来源", "三家", "比选", "市场扫描", "不可替代", "拆单"), ("竞争性比选与单一来源规则",)),
        (("续费", "席位", "使用率", "涨价", "多年预付", "锁定"), ("软件续费与价格治理",)),
        (("验收", "里程碑", "开票", "变更单", "缺陷", "验收款"), ("验收变更与付款控制",)),
        (("完整", "低风险", "常规", "不接", "不看"), ("供应商准入办法", "小额SaaS快速引入指引")),
    )
    hints = [hint for markers, values in rules if any(term in normalized for term in markers) for hint in values]
    if any(term in normalized.lower() for term in ("ai", "模型", "训练", "提示词", "自动决策")):
        hints.append("AI服务采购专项要求")
    return list(dict.fromkeys(hints))


def legal_document_hints(query: str) -> list[str]:
    normalized = " ".join(str(query).split()).lower()
    topic_hints = (
        (("处理目的", "保存期限", "dpa", "删除证明"), "数据处理协议条款基线"),
        (("知识产权", "侵权", "定制成果", "训练素材"), "知识产权与侵权赔偿指引"),
        (("sla", "可用性", "rto", "恢复", "服务抵扣"), "服务水平与业务连续性条款"),
        (("自动续约", "退出", "迁移", "便利终止"), "续约终止与退出迁移指引"),
        (("保密", "多因素", "根因分析"), "保密与信息安全附件基线"),
        (("发票", "付款", "税", "涨价", "停服"), "付款税务与发票条款指引"),
        (("子处理", "分包", "存储国家", "跨境", "全球基础设施"), "跨境传输与子处理方规则"),
        (("适用法律", "法院", "仲裁", "禁令", "争议"), "适用法律与争议解决红线"),
        (("ai", "模型", "提示词", "自动执行", "人工复核"), "AI数据与模型条款指引"),
        (("变更", "验收", "默示", "缺陷"), "变更控制与验收条款指引"),
    )
    return [hint for markers, hint in topic_hints if any(marker in normalized for marker in markers)]


def build_fallback_investigations(
    *,
    query: str,
    task_mode: str,
    retrieval_context: dict[str, object],
) -> tuple[str, list[dict[str, object]]]:
    """Create domain-derived investigation candidates before generic validation."""
    context = retrieval_context or {}
    project = context.get("project") if isinstance(context.get("project"), dict) else {}
    supplier = context.get("supplier") if isinstance(context.get("supplier"), dict) else {}
    risk_signals = [str(item) for item in context.get("risk_signals", []) if str(item).strip()]
    missing = [
        str(item)
        for item in [*context.get("missing_fields", []), *context.get("missing_materials", [])]
        if str(item).strip()
    ]
    focus_terms = [str(item) for item in context.get("focus_terms", []) if str(item).strip()]
    raw_items: list[dict[str, object]] = []

    if task_mode == "legal_contract_review":
        differences = [str(item) for item in context.get("clause_differences", []) if str(item).strip()]
        descriptions = [str(item) for item in context.get("clause_descriptions", []) if str(item).strip()]
        snippets = [str(item) for item in context.get("contract_snippets", []) if str(item).strip()]
        goal = f"判断合同修改是否突破公司红线：{project.get('name') or query[:120]}"
        if (
            differences
            or descriptions
            or snippets
            or any(key in context for key in ("clause_differences", "clause_descriptions", "contract_snippets"))
        ):
            raw_items.append(
                {
                    "question": "确认本次合同实际发生了哪些关键变化",
                    "required_evidence": "待审条款、差异描述与合同原文片段",
                    "recommended_tool": "inspect_contract_changes",
                    "query": "合同差异与原始条款",
                    "priority": 1,
                }
            )

        facts = list(dict.fromkeys([*differences, *descriptions, *focus_terms]))
        normalized = " ".join([query, *facts, *snippets]).lower()
        legal_themes = (
            (
                "责任上限与责任限制",
                ("责任上限", "责任限制", "赔偿上限"),
                "责任上限 责任限制 例外责任 不得免责",
            ),
            (
                "审计权与安全事件",
                ("审计权", "审计", "安全事件", "事件通知", "数据泄露"),
                "审计范围 频率 通知 安全事件时限 处置义务",
            ),
            (
                "保密与信息安全",
                ("保密条款", "保密义务", "保密信息", "机密", "商业秘密", "多因素", "根因分析"),
                "保密信息定义 保密期限 商业秘密持续保护 信息安全",
            ),
            (
                "数据处理与删除",
                (
                    "处理目的",
                    "保存期限",
                    "数据删除",
                    "删除数据",
                    "删除副本",
                    "删除证明",
                    "删除义务",
                    "删除协助",
                    "副本",
                    "法定留存",
                    "个人信息",
                ),
                "处理目的 数据清单 保存期限 删除证明 法定留存隔离",
            ),
            (
                "跨境与子处理方",
                ("跨境", "存储国家", "境外", "分包", "子处理", "全球基础设施"),
                "存储国家 跨境机制 子处理方清单 事前批准",
            ),
            (
                "知识产权与侵权",
                ("知识产权", "侵权", "定制成果", "背景技术", "权利来源", "可撤销使用许可"),
                "既有知识产权 定制成果 权利来源 许可边界 侵权赔偿",
            ),
            (
                "AI数据与输出责任",
                ("ai", "模型", "生成内容", "输出复核", "人工监督", "提示词"),
                "AI数据用途 模型训练 输出监督 人工复核 责任分配",
            ),
            (
                "服务水平与连续性",
                ("sla", "服务水平", "可用性", "rto", "恢复", "灾备", "连续性", "服务抵扣"),
                "可用性 服务抵扣 连续未达标终止 灾备演练 RTO RPO",
            ),
            (
                "续约终止与退出",
                ("自动续约", "解约", "退出", "迁移", "导出", "便利终止", "违约终止"),
                "自动续约 便利终止 标准格式导出 接口文档 迁移协助",
            ),
            (
                "付款税务与发票",
                ("发票", "付款条款", "付款期", "付款起算", "开票", "税", "账期", "里程碑", "拒付"),
                "合格发票 里程碑完成 付款起算 标准账期 税费",
            ),
            (
                "变更控制与验收",
                ("变更", "上线", "验收", "默示", "测试款", "缺陷"),
                "书面变更单 默示验收 验收窗口 严重缺陷拒付",
            ),
            (
                "适用法律与争议",
                ("适用法律", "法院", "仲裁", "禁令", "争议", "管辖"),
                "适用法律 争议地点 仲裁 管辖 临时禁令救济",
            ),
        )
        search_items: list[dict[str, object]] = []
        for label, markers, required in legal_themes:
            if not any(marker in normalized for marker in markers):
                continue
            matched_facts = [fact for fact in facts if any(marker in fact.lower() for marker in markers)]
            issue = "；".join(matched_facts[:2]) or label
            search_items.append(
                {
                    "question": f"{issue}是否满足{label}要求",
                    "required_evidence": required,
                    "recommended_tool": "search_knowledge",
                    "query": f"{label} {required} {issue}",
                    "policy_theme": label,
                    "evidence_hints": list(LEGAL_THEME_EVIDENCE_HINTS.get(label, ())),
                    "priority": len(search_items) + 2,
                }
            )
        if not search_items:
            search_items.append(
                {
                    "question": "当前合同问题适用哪些公司红线和升级条件",
                    "required_evidence": "合同红线 标准模板 升级条件 风险处理",
                    "recommended_tool": "search_knowledge",
                    "query": f"{query} 合同红线 标准模板 升级条件",
                    "policy_theme": "通用合同红线",
                    "evidence_hints": [
                        "法务核心-合同审查红线指引.md",
                        "法务核心-标准主服务协议模板.md",
                    ],
                    "priority": 2,
                }
            )
        raw_items.extend(search_items)
        if len(search_items) >= 2:
            raw_items.append(
                {
                    "question": "不同主题的制度证据之间是否存在冲突或缺失",
                    "required_evidence": "至少两个已支持调查主题的制度证据",
                    "recommended_tool": "compare_evidence",
                    "query": "合同条款差异 缺失 弱化 冲突",
                    "priority": len(search_items) + 2,
                }
            )
        return goal, raw_items

    vendor_name = str(supplier.get("vendor_name") or "当前供应商")
    goal = f"判断 {vendor_name} 是否具备进入下一采购阶段的证据条件"
    if supplier or risk_signals or missing:
        raw_items.append(
            {
                "question": "核实已提交的供应商事实和材料缺口",
                "required_evidence": "供应商画像、风险信号与材料完整性",
                "recommended_tool": "inspect_supplier_profile",
                "query": vendor_name,
                "priority": 1,
            }
        )
    facts = list(dict.fromkeys([*risk_signals, *missing, *focus_terms]))
    normalized = " ".join(
        [
            query,
            *facts,
            *(str(value) for value in project.values() if isinstance(value, str)),
            *(str(value) for value in supplier.values() if isinstance(value, str)),
        ]
    ).lower()
    themes = (
        (
            "竞争性比选与单一来源",
            ("单一来源", "不可替代", "兼容", "比选", "三家", "排他", "利益关系", "拆单"),
            "竞争性比选 单一来源论证 排他参数 利益冲突回避 禁止拆单",
        ),
        (
            "预算与审批层级",
            ("预算", "超预算", "金额", "额度", "追加费用", "审批层级"),
            "采购审批矩阵 预算例外 审批层级 书面确认",
        ),
        (
            "AI服务准入",
            ("ai", "模型", "生成式", "训练用途", "提示词", "自动决策"),
            "模型来源 训练用途 人工复核 日志删除 插件与高影响决策边界",
        ),
        (
            "试用转正式采购",
            ("试用", "poc", "概念验证", "付费体验", "正式协议", "生产环境", "持续使用"),
            "付费 真实数据 生产接入 持续使用 正式协议 触发正式采购",
        ),
        (
            "续费与价格治理",
            ("续费", "涨价", "席位", "使用率", "多年预付", "超量费", "账号关闭"),
            "软件续费 用量核验 费用拆分 价格基准 数据导出 删除证明 退出能力",
        ),
        (
            "验收变更与付款",
            ("验收", "里程碑", "开票", "变更单", "缺陷", "尾款", "范围变更"),
            "书面变更 验收标准 严重缺陷拒付 里程碑付款",
        ),
        (
            "外包与服务交付",
            ("外包", "驻场", "工作室", "培训", "线下服务", "人员轮换", "交付边界"),
            "团队能力 人员稳定 交付边界 公司账号 数据访问",
        ),
        (
            "系统接入与权限控制",
            ("api", "接口", "系统", "账号", "权限", "sso", "接入环境"),
            "接口清单 权限范围 环境边界 数据字段 越权测试 回滚方案",
        ),
        (
            "数据处理与跨境存储",
            ("客户数据", "员工", "个人信息", "内部订单", "业务数据", "跨境", "境外", "存储"),
            "数据类别 存储位置 保留期限 删除机制 跨境与访问范围",
        ),
        (
            "子处理方与分包",
            ("子处理", "分包", "第三方处理"),
            "子处理方清单 分包边界 事前披露与责任传递",
        ),
        (
            "安全与合规能力",
            ("安全", "iso27001", "soc2", "加密", "架构图", "数据流"),
            "安全能力 架构与数据流 加密 日志保留 安全评审材料",
        ),
        (
            "小额快速引入边界",
            ("小额", "快速引入", "快速通道"),
            "小额SaaS快速引入指引 适用条件 排除条件 最小材料与审批边界",
        ),
        (
            "主体与来源核验",
            ("主体不明", "来源不明", "截图", "转发", "二手", "销售微信", "非官方来源"),
            "主体身份 官方来源 产品能力 公开信息交叉核验",
        ),
    )
    priority = 2
    search_count = 0
    for label, markers, required in themes:
        if not any(marker in normalized for marker in markers):
            continue
        if label == "系统接入与权限控制":
            negated_system_only = any(
                phrase in normalized for phrase in ("不接公司系统", "不接生产系统", "不接内部系统")
            ) and not any(marker in normalized for marker in ("api", "接口", "账号", "权限", "sso", "接入环境"))
            if negated_system_only:
                continue
        matched_facts = [fact for fact in facts if any(marker in fact.lower() for marker in markers)]
        issue = "；".join(matched_facts[:2]) or label
        raw_items.append(
            {
                "question": f"{vendor_name} 的{label}是否满足本项目要求",
                "required_evidence": required,
                "recommended_tool": "search_knowledge",
                "query": f"{label} {required} {issue}",
                "policy_theme": label,
                "evidence_hints": list(PROCUREMENT_THEME_EVIDENCE_HINTS.get(label, ())),
                "priority": priority,
            }
        )
        priority += 1
        search_count += 1
    if search_count == 0:
        raw_items.append(
            {
                "question": f"{vendor_name} 需要满足哪些基础准入和审批要求",
                "required_evidence": "主体身份 官方来源 基础材料 采购审批",
                "recommended_tool": "search_knowledge",
                "query": f"{query} 供应商准入 采购审批 制度依据",
                "policy_theme": "基础准入与审批",
                "evidence_hints": [
                    "采购核心-供应商准入办法.md",
                    "采购核心-采购审批矩阵.md",
                ],
                "priority": priority,
            }
        )
    return goal, raw_items
