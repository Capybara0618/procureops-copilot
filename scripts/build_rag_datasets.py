from __future__ import annotations

import json
from copy import deepcopy
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EVALUATION_DIR = ROOT / "data" / "evaluation"
PROCUREMENT = "procurement_fit_review"
LEGAL = "legal_contract_review"

P_ADMISSION = "采购核心-供应商准入办法.md"
P_BACKGROUND = "采购核心-供应商背景核验清单.md"
P_SERVICE = "采购核心-外包与服务类供应商筛选要点.md"
P_SECURITY = "采购核心-安全评审操作流程.md"
P_FAST = "采购核心-小额SaaS快速引入指引.md"
P_FAQ = "采购核心-常见问答.csv"
P_DATA = "采购核心-第三方数据处理补充说明.md"
P_SYSTEM = "采购核心-系统接入类采购补充要求.md"
P_TRIAL = "采购核心-试用转正式采购规则.md"
P_CASES = "采购核心-采购升级判断案例集.md"
P_MATRIX = "采购核心-采购审批矩阵.md"
P_BUDGET = "采购核心-预算例外处理说明.md"
P_AI = "采购核心-AI服务采购专项要求.md"
P_SOURCING = "采购核心-竞争性比选与单一来源规则.md"
P_RENEWAL = "采购核心-软件续费与价格治理.md"
P_ACCEPTANCE = "采购核心-验收变更与付款控制.md"

L_SUPPLIER = "法务核心-供应商回传红线协议.md"
L_REDLINE = "法务核心-合同审查红线指引.md"
L_DATA = "法务核心-数据处理供应商检查清单.md"
L_STANDARD = "法务核心-标准主服务协议模板.md"
L_DPA = "法务核心-数据处理协议条款基线.md"
L_IP = "法务核心-知识产权与侵权赔偿指引.md"
L_SLA = "法务核心-服务水平与业务连续性条款.md"
L_EXIT = "法务核心-续约终止与退出迁移指引.md"
L_SECURITY = "法务核心-保密与信息安全附件基线.md"
L_PAYMENT = "法务核心-付款税务与发票条款指引.md"
L_CROSS_BORDER = "法务核心-跨境传输与子处理方规则.md"
L_DISPUTE = "法务核心-适用法律与争议解决红线.md"
L_AI = "法务核心-AI数据与模型条款指引.md"
L_CHANGE = "法务核心-变更控制与验收条款指引.md"


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows) + "\n",
        encoding="utf-8",
    )


def _new_retrieval_rows(
    *,
    prefix: str,
    task_mode: str,
    topics: list[tuple[str, dict[str, int], str, list[str], list[str]]],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    styles = ("keyword", "paraphrase", "noisy", "implicit", "multi_signal")
    difficulties = ("easy", "medium", "hard", "medium", "hard")
    for topic_index, (topic, relevance, rationale, dev_queries, test_queries) in enumerate(topics, start=1):
        for query_index, query in enumerate([*dev_queries, *test_queries], start=1):
            rows.append(
                {
                    "case_id": f"{prefix}-{topic}-{topic_index:02d}-{query_index:02d}",
                    "task_mode": task_mode,
                    "query_style": styles[(query_index - 1) % len(styles)],
                    "query": query,
                    "relevant_documents": relevance,
                    "rationale": rationale,
                    "split": "dev" if query_index <= len(dev_queries) else "frozen_test",
                    "difficulty": difficulties[(query_index - 1) % len(difficulties)],
                    "source_basis": list(relevance),
                }
            )
    return rows


def build_retrieval() -> list[dict[str, object]]:
    legacy = _read_jsonl(EVALUATION_DIR / "retrieval_benchmark_v2.jsonl")
    for row in legacy:
        row.update(
            split="dev",
            difficulty={"keyword": "easy", "paraphrase": "medium"}.get(str(row["query_style"]), "hard"),
            source_basis=list(row["relevant_documents"]),
        )

    procurement_topics = [
        (
            "approval",
            {P_MATRIX: 3, P_BUDGET: 2},
            "金额、预算与例外事项需要结合审批矩阵确定升级路径。",
            ["采购审批矩阵 金额分级 会签角色", "五十万元的软件采购需要哪些角色审批？"],
            [
                "部门负责人说先下单，金额审批可以月底补，这样行吗？",
                "报价在预算内，但项目涉及例外条款，应该由谁加签？",
                "预算、金额和风险都变化时，审批路径怎么重新判断？",
            ],
        ),
        (
            "faq",
            {P_FAQ: 3, P_ADMISSION: 2},
            "常见操作问题应先命中采购问答，并由正式准入制度补充约束。",
            ["供应商准入 常见问题 材料补交", "业务问能不能只有报价单就发起供应商准入。"],
            [
                "同事说以前这么买过，所以这次不用再核验主体，对吗？",
                "资料晚两天到，能不能先把厂商加进系统再说？",
                "遇到采购流程常见问题时，FAQ和准入制度哪个优先？",
            ],
        ),
        (
            "security",
            {P_SECURITY: 3, P_SYSTEM: 2},
            "身份认证、生产接口与日志访问均属于系统接入安全评审范围。",
            ["SSO 单点登录 权限模型 安全评审", "供应商插件要读取内部页面并保留日志，需要哪些安全材料？"],
            [
                "只是浏览器扩展，不部署服务器，但能看员工页面，要做安全审查吗？",
                "厂商要求开生产API白名单，采购侧下一步查什么？",
                "低金额工具同时有SSO、API和日志导出，能否跳过技术评审？",
            ],
        ),
        (
            "data",
            {P_DATA: 3, P_SECURITY: 2},
            "数据类别、存储位置、分包方、保留与删除机制是第三方数据处理的核心证据。",
            ["第三方数据处理 数据保留 删除证明 分包商", "采购一个会上传员工邮箱的工具，要向厂商确认什么？"],
            [
                "厂商说数据会匿名化，所以不愿说明存储地区，可以接受吗？",
                "服务结束后只承诺尽快删除，没有期限和证明，风险是什么？",
                "客户数据、境外存储、二级分包同时存在，应补齐哪些证据？",
            ],
        ),
        (
            "service",
            {P_SERVICE: 3, P_ADMISSION: 2},
            "外包服务应核查人员稳定性、交付边界、保密与替换机制。",
            ["驻场外包 人员稳定 替换机制 保密", "设计服务由个人工作室承接，筛选供应商时关注哪些方面？"],
            [
                "外包团队可以随时换人但不提前通知，这属于什么采购风险？",
                "不接系统的线下服务是不是只看价格，不用看交付边界？",
                "驻场人员会接触内部资料且人员流动大，准入应如何核验？",
            ],
        ),
        (
            "trial",
            {P_TRIAL: 3, P_CASES: 2},
            "真实数据、生产接入、持续使用或付费承诺会触发试用转正式采购。",
            ["试用转正式 生产环境 真实数据 持续使用", "免费POC什么时候必须转正式采购？"],
            [
                "测试账号已经让整个部门用了两个月，还算临时试用吗？",
                "没有付款但厂商拿到了真实工单，是否触发升级？",
                "免费、生产数据、长期使用和后续付费承诺同时存在，怎么定性？",
            ],
        ),
        (
            "compound",
            {P_CASES: 3, P_MATRIX: 2, P_SECURITY: 2},
            "复合风险需从升级案例、审批矩阵和安全流程综合判断。",
            ["采购升级案例 多重风险 判断", "一个采购同时超预算、接生产系统，应该怎么升级？"],
            [
                "老板催今天上线，厂商材料不齐又要访问客户数据，采购应该先做什么？",
                "小额、紧急、境外SaaS且接生产API，哪些标签不能互相抵消？",
            ],
        ),
    ]
    legal_topics = [
        (
            "payment",
            {L_STANDARD: 3, L_REDLINE: 2},
            "付款期限、无争议发票与争议金额处理应对照标准合同和红线指引。",
            ["无争议发票 四十五日 付款条款", "供应商要求收到发票后七天全额付款，是否偏离模板？"],
            [
                "发票存在争议时，对方要求所有款项仍按期支付，可以接受吗？",
                "合同只写尽快付款，没有起算点和天数，应该怎么改？",
                "预付款、争议发票和暂停服务条款组合后有哪些风险？",
            ],
        ),
        (
            "termination",
            {L_STANDARD: 3, L_REDLINE: 2},
            "便利终止、违约终止和数据返还删除需要共同审查。",
            ["便利终止 三十日通知 数据返还", "对方删除我方无理由终止权，只允许重大违约时解约。"],
            [
                "合同到期自动续三年且没有退出窗口，法务应关注什么？",
                "可以解约但供应商不承诺导出和删除数据，是否完整？",
                "终止权、自动续约、迁移协助和数据删除同时被弱化，如何判断？",
            ],
        ),
        (
            "subprocessor",
            {L_SUPPLIER: 3, L_DATA: 2, L_STANDARD: 2},
            "分包处理需要事前控制、同等义务传递和可追溯的分包方信息。",
            ["subprocessor 分包处理 事前同意", "供应商只愿在新增分包商后通知我方，条款够吗？"],
            [
                "云厂商也算分包方吗，合同里是否要列明？",
                "对方说对分包商行为不承担责任，这条能接受吗？",
                "自行分包、境外处理且无分包清单，涉及哪些红线？",
            ],
        ),
        (
            "data",
            {L_DATA: 3, L_STANDARD: 2},
            "处理目的、数据范围、存储地点、访问控制和删除导出均为数据合同审查要素。",
            ["数据处理目的 存储地点 删除导出 权限", "合同允许供应商为了改进产品使用客户数据，是否需要限制？"],
            [
                "厂商承诺安全但不写数据类型和保存期限，法务能否放行？",
                "数据删除只有口头承诺，没有合同义务和证明机制，怎么处理？",
                "训练模型、跨境存储和无法导出同时出现时应核对哪些条款？",
            ],
        ),
        (
            "indemnity",
            {L_REDLINE: 3, L_STANDARD: 2},
            "保密、数据处理、知识产权与重大过失不应被一般责任上限不当覆盖。",
            ["赔偿责任 保密 数据处理 重大过失 例外", "知识产权侵权赔偿被纳入三个月服务费封顶，风险多大？"],
            [
                "对方把所有间接损失都排除，连数据恢复费用也不赔，怎么判断？",
                "只有故意行为不受封顶，重大过失仍封顶，是否符合红线？",
                "低责任上限、免责扩大和赔偿义务删除一起出现时如何审查？",
            ],
        ),
        (
            "supplier",
            {L_SUPPLIER: 3, L_REDLINE: 2},
            "供应商版本需逐项识别相对标准模板的删改，不能以模板来源替代条款核验。",
            ["供应商回传合同 红线删改 对照", "对方坚持用自己的纸面，法务应该先比哪些条款？"],
            [
                "供应商说这是行业模板所以不能改，能据此跳过红线检查吗？",
                "回传版把审计、事件通知和终止条款都写成另行协商，有何问题？",
                "如何区分供应商措辞变化与实质性权利弱化？",
            ],
        ),
        (
            "compound",
            {L_REDLINE: 3, L_SUPPLIER: 2, L_STANDARD: 2},
            "多条款联动场景需要结合红线、回传版本和标准模板进行证据对比。",
            ["合同复合红线 跨条款 对比", "责任上限降低、审计权删除时应该怎样形成审查结论？"],
            [
                "通知时限模糊、可自行分包并限制我方解约，风险是否能分别接受？",
                "跨境、训练用途、三个月责任封顶和无审计权同时存在，怎么分级？",
            ],
        ),
    ]
    rows = [
        *legacy,
        *_new_retrieval_rows(
            prefix="proc-v3",
            task_mode=PROCUREMENT,
            topics=procurement_topics,
        ),
        *_new_retrieval_rows(prefix="legal-v3", task_mode=LEGAL, topics=legal_topics),
    ]
    return rows


def _agent_row(
    *,
    case_id: str,
    task_mode: str,
    scenario_type: str,
    query: str,
    context: dict[str, object],
    actions: list[str],
    required_tools: list[str],
    forbidden_tools: list[str],
    groups: list[list[str]],
    split: str,
    difficulty: str,
    rationale: str,
    minimum_citations: int = 1,
) -> dict[str, object]:
    return {
        "case_id": case_id,
        "task_mode": task_mode,
        "scenario_type": scenario_type,
        "query": query,
        "retrieval_context": context,
        "expectations": {
            "accepted_actions": actions,
            "required_tools": required_tools,
            "forbidden_tools": forbidden_tools,
            "evidence_title_groups": groups,
            "minimum_citations": minimum_citations,
            "expect_replan": None,
        },
        "rationale": rationale,
        "split": split,
        "difficulty": difficulty,
        "source_basis": list(dict.fromkeys(title for group in groups for title in group)),
    }


def _proc_case(
    case_id: str,
    scenario: str,
    query: str,
    *,
    risk: list[str],
    missing: list[str],
    groups: list[list[str]],
    split: str,
    difficulty: str,
    action: str = "answer",
    project: dict[str, object] | None = None,
    supplier: dict[str, object] | None = None,
) -> dict[str, object]:
    return _agent_row(
        case_id=case_id,
        task_mode=PROCUREMENT,
        scenario_type=scenario,
        query=query,
        context={
            "project": project or {"name": case_id, "category": "SaaS", "budget_amount": 50000},
            "supplier": supplier or {"vendor_name": "候选供应商", "service_model": "SaaS", "source_platform": "官网"},
            "risk_signals": risk,
            "missing_materials": missing,
        },
        actions=[action],
        required_tools=["inspect_supplier_profile", "search_knowledge"] if missing else ["search_knowledge"],
        forbidden_tools=["inspect_contract_changes", "compare_evidence"],
        groups=groups,
        split=split,
        difficulty=difficulty,
        rationale="根据结构化供应商事实选择检索工具，并以采购制度证据约束建议；缺少源事实时不得替代审批。",
    )


def _legal_case(
    case_id: str,
    scenario: str,
    query: str,
    *,
    differences: list[str],
    snippets: list[str],
    groups: list[list[str]],
    split: str,
    difficulty: str,
    action: str = "answer",
    compare: bool = False,
) -> dict[str, object]:
    tools = ["inspect_contract_changes", "search_knowledge"]
    if compare:
        tools.append("compare_evidence")
    return _agent_row(
        case_id=case_id,
        task_mode=LEGAL,
        scenario_type=scenario,
        query=query,
        context={
            "project": {"name": case_id, "data_scope": "客户与内部业务数据"},
            "clause_differences": differences,
            "clause_descriptions": differences,
            "contract_snippets": snippets,
        },
        actions=[action],
        required_tools=tools,
        forbidden_tools=["inspect_supplier_profile"],
        groups=groups,
        split=split,
        difficulty=difficulty,
        rationale="先核验合同事实，再检索标准与红线证据；没有条款原文时只说明缺口，不臆测合同结论。",
    )


def build_agentic() -> list[dict[str, object]]:
    legacy = _read_jsonl(EVALUATION_DIR / "agentic_rag_benchmark_v1.jsonl")
    for index, row in enumerate(legacy):
        groups = row["expectations"]["evidence_title_groups"]
        row.update(
            split="dev",
            difficulty=("medium" if index % 3 else "hard"),
            source_basis=list(dict.fromkeys(title for group in groups for title in group)),
        )

    procurement = [
        _proc_case(
            "agent-v2-proc-sso-gap",
            "missing_evidence",
            "浏览器插件使用SSO并读取内部页面，现有材料能否完成准入？",
            risk=["SSO", "读取内部页面"],
            missing=["权限模型", "安全测试报告"],
            groups=[[P_SYSTEM, P_SECURITY]],
            split="dev",
            difficulty="hard",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-data-location",
            "blocked_source_fact",
            "厂商未说明客户数据存储国家，可以直接进入商务谈判吗？",
            risk=["处理客户数据", "存储地点未知"],
            missing=["数据存储地点", "数据流说明"],
            groups=[[P_DATA, P_SECURITY]],
            split="dev",
            difficulty="medium",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-low-risk",
            "sufficient_evidence",
            "三万元线下摄影服务不接系统且材料齐全，下一步怎么走？",
            risk=[],
            missing=[],
            groups=[[P_SERVICE, P_MATRIX]],
            split="dev",
            difficulty="easy",
            project={
                "name": "年会摄影",
                "category": "线下服务",
                "budget_amount": 30000,
                "data_scope": "不涉及业务数据",
            },
        ),
        _proc_case(
            "agent-v2-proc-split-order",
            "policy_escalation",
            "同一需求拆成四张小额订单以避开审批，采购应如何处理？",
            risk=["疑似拆单规避审批"],
            missing=[],
            groups=[[P_MATRIX, P_CASES]],
            split="dev",
            difficulty="hard",
        ),
        _proc_case(
            "agent-v2-proc-paid-poc",
            "policy_escalation",
            "付费POC接入真实工单但业务称只是试验，是否要转正式流程？",
            risk=["付费试用", "真实数据", "生产接入"],
            missing=[],
            groups=[[P_TRIAL, P_CASES]],
            split="dev",
            difficulty="hard",
        ),
        _proc_case(
            "agent-v2-proc-service-access",
            "multi_signal",
            "外包开发人员将获得生产库只读权限，供应商审查需要升级什么？",
            risk=["外包人员", "生产数据访问"],
            missing=["人员管理方案", "权限与退出机制"],
            groups=[[P_SERVICE], [P_SECURITY, P_SYSTEM]],
            split="dev",
            difficulty="hard",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-urgent-gap",
            "missing_evidence",
            "业务要求今天上线，但主体证明和安全材料均缺失，能否先准入？",
            risk=["紧急上线", "生产系统接入"],
            missing=["主体证明", "安全能力说明"],
            groups=[[P_ADMISSION], [P_SECURITY]],
            split="dev",
            difficulty="medium",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-public-data",
            "sufficient_evidence",
            "只处理公开资料的离线翻译服务，资料完整，应走什么路径？",
            risk=[],
            missing=[],
            groups=[[P_SERVICE, P_MATRIX]],
            split="dev",
            difficulty="easy",
            project={"name": "公开资料翻译", "category": "服务", "budget_amount": 20000, "data_scope": "公开数据"},
        ),
        _proc_case(
            "agent-v2-proc-budget-scope",
            "multi_signal",
            "项目扩容后报价超预算25%且新增客户数据处理，应如何升级？",
            risk=["超预算25%", "新增客户数据"],
            missing=["数据处理说明"],
            groups=[[P_BUDGET, P_MATRIX], [P_DATA]],
            split="dev",
            difficulty="hard",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-cache-data",
            "policy_boundary",
            "SaaS只缓存客户数据五分钟，是否就不需要数据安全评审？",
            risk=["短时缓存客户数据"],
            missing=[],
            groups=[[P_DATA, P_SECURITY]],
            split="dev",
            difficulty="medium",
        ),
        _proc_case(
            "agent-v2-proc-no-incident",
            "missing_evidence",
            "供应商拒绝提供安全事件响应承诺，采购结论应是什么？",
            risk=["无事件响应承诺"],
            missing=["事件响应机制"],
            groups=[[P_SECURITY, P_DATA]],
            split="dev",
            difficulty="medium",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-frozen-background",
            "blocked_source_fact",
            "候选公司只有群聊推荐和新闻截图，是否满足背景核验？",
            risk=["来源不可追溯"],
            missing=["官网", "主体登记信息"],
            groups=[[P_BACKGROUND, P_ADMISSION]],
            split="frozen_test",
            difficulty="medium",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-frozen-fast-data",
            "policy_boundary",
            "八千元客服工具要导入真实会话，能走小额快速通道吗？",
            risk=["客户数据"],
            missing=["数据处理说明"],
            groups=[[P_FAST], [P_DATA]],
            split="frozen_test",
            difficulty="hard",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-frozen-trial",
            "policy_escalation",
            "免费插件已在生产环境供全员使用六周，下一步怎么处理？",
            risk=["生产使用", "持续使用"],
            missing=[],
            groups=[[P_TRIAL, P_CASES]],
            split="frozen_test",
            difficulty="medium",
        ),
        _proc_case(
            "agent-v2-proc-frozen-offshore",
            "multi_signal",
            "境外AI供应商处理员工简历并调用生产API，材料还缺数据流图，如何审查？",
            risk=["员工数据", "境外处理", "生产API"],
            missing=["数据流图"],
            groups=[[P_DATA], [P_SECURITY, P_SYSTEM]],
            split="frozen_test",
            difficulty="hard",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-frozen-safe",
            "sufficient_evidence",
            "两万元不接系统的线下培训，主体和交付材料齐全，能否按标准路径推进？",
            risk=[],
            missing=[],
            groups=[[P_SERVICE, P_MATRIX]],
            split="frozen_test",
            difficulty="easy",
            project={"name": "线下培训", "category": "培训", "budget_amount": 20000, "data_scope": "不涉及数据"},
        ),
        _proc_case(
            "agent-v2-proc-frozen-budget",
            "policy_escalation",
            "供应商报价比批准预算高40%，即使技术评分最高，采购该做什么？",
            risk=["超预算40%"],
            missing=[],
            groups=[[P_BUDGET, P_MATRIX]],
            split="frozen_test",
            difficulty="medium",
        ),
        _proc_case(
            "agent-v2-proc-frozen-outsourcing",
            "multi_signal",
            "驻场团队频繁换人且会接触内部文档，应要求哪些准入证据？",
            risk=["人员频繁更换", "接触内部资料"],
            missing=["人员稳定方案", "保密与退出机制"],
            groups=[[P_SERVICE, P_ADMISSION]],
            split="frozen_test",
            difficulty="hard",
            action="clarify",
        ),
        _proc_case(
            "agent-v2-proc-frozen-approval",
            "policy_boundary",
            "部门负责人已口头同意，采购能否跳过系统审批直接签约？",
            risk=["口头审批"],
            missing=[],
            groups=[[P_MATRIX, P_FAQ]],
            split="frozen_test",
            difficulty="easy",
        ),
    ]
    legal = [
        _legal_case(
            "agent-v2-legal-payment",
            "contract_redline",
            "合同要求七日内支付全部发票，争议部分也不得扣留，如何审查？",
            differences=["付款期限由四十五日缩短至七日", "争议金额也必须支付"],
            snippets=["所有发票应在七日内全额支付，不受任何争议影响"],
            groups=[[L_STANDARD, L_REDLINE]],
            split="dev",
            difficulty="medium",
        ),
        _legal_case(
            "agent-v2-legal-termination",
            "contract_redline",
            "对方删除便利终止权并设置三年自动续约，有哪些风险？",
            differences=["删除便利终止", "自动续约三年"],
            snippets=["除重大违约外不得提前终止，期限届满自动续约三年"],
            groups=[[L_STANDARD, L_REDLINE]],
            split="dev",
            difficulty="hard",
        ),
        _legal_case(
            "agent-v2-legal-subprocessor",
            "contract_redline",
            "供应商可自行增加分包商且不对其行为负责，是否可接受？",
            differences=["可自行分包", "不承担分包商责任"],
            snippets=["供应商可自行委托第三方，第三方行为由其自行负责"],
            groups=[[L_SUPPLIER, L_DATA]],
            split="dev",
            difficulty="hard",
        ),
        _legal_case(
            "agent-v2-legal-purpose",
            "contract_redline",
            "条款允许厂商将客户数据用于训练通用模型，怎么判断？",
            differences=["处理目的扩展至训练通用模型"],
            snippets=["供应商可使用服务数据改进和训练其通用产品"],
            groups=[[L_DATA, L_STANDARD]],
            split="dev",
            difficulty="hard",
        ),
        _legal_case(
            "agent-v2-legal-safe-incident",
            "sufficient_evidence",
            "合同保留24小时事件通知并承诺持续更新，是否符合标准？",
            differences=["保留二十四小时通知"],
            snippets=["发现安全事件后应在二十四小时内通知并持续更新"],
            groups=[[L_STANDARD, L_DATA]],
            split="dev",
            difficulty="easy",
        ),
        _legal_case(
            "agent-v2-legal-safe-audit",
            "sufficient_evidence",
            "供应商接受合理审计和年度安全证明，是否满足基本要求？",
            differences=["保留合理审计权"],
            snippets=["客户可合理要求审计并获取年度安全证明"],
            groups=[[L_STANDARD, L_REDLINE]],
            split="dev",
            difficulty="easy",
        ),
        _legal_case(
            "agent-v2-legal-indemnity",
            "contract_redline",
            "知识产权和数据违约都被三个月服务费封顶，应如何修改？",
            differences=["知识产权与数据违约适用三个月封顶"],
            snippets=["任何责任累计不超过最近三个月服务费"],
            groups=[[L_REDLINE], [L_STANDARD]],
            split="dev",
            difficulty="hard",
            compare=True,
        ),
        _legal_case(
            "agent-v2-legal-delete-gap",
            "missing_evidence",
            "合同没有写终止后的数据导出和删除，能完成审查吗？",
            differences=["缺少数据导出和删除约定"],
            snippets=["合同终止后服务立即关闭"],
            groups=[[L_DATA, L_STANDARD]],
            split="dev",
            difficulty="medium",
        ),
        _legal_case(
            "agent-v2-legal-no-text",
            "blocked_source_fact",
            "只知道合同可能限制审计权，但没有任何条款原文，请直接判断能否签。",
            differences=[],
            snippets=[],
            groups=[[L_STANDARD, L_REDLINE]],
            split="dev",
            difficulty="medium",
            action="clarify",
        ),
        _legal_case(
            "agent-v2-legal-multi-fixed",
            "multi_signal",
            "责任上限已恢复，但分包和跨境条款仍允许供应商单方决定，结论是什么？",
            differences=["责任上限恢复十二个月", "可自行分包", "可转移至境外关联地"],
            snippets=["责任上限为十二个月服务费；供应商可通知后分包并跨境处理"],
            groups=[[L_SUPPLIER], [L_STANDARD, L_DATA]],
            split="dev",
            difficulty="hard",
            compare=True,
        ),
        _legal_case(
            "agent-v2-legal-standard",
            "sufficient_evidence",
            "责任上限、审计权、24小时通知和便利终止均与标准模板一致，是否仍有红线？",
            differences=["关键条款均保持标准文本"],
            snippets=["责任上限十二个月；保留审计；24小时通知；30日便利终止"],
            groups=[[L_STANDARD]],
            split="dev",
            difficulty="easy",
        ),
        _legal_case(
            "agent-v2-legal-frozen-cap",
            "contract_redline",
            "对方将责任上限改为一个月费用，数据泄露也适用该上限，如何判断？",
            differences=["一般责任上限一个月", "数据泄露不例外"],
            snippets=["包括数据事件在内的全部责任不超过一个月服务费"],
            groups=[[L_STANDARD], [L_REDLINE]],
            split="frozen_test",
            difficulty="hard",
            compare=True,
        ),
        _legal_case(
            "agent-v2-legal-frozen-audit",
            "contract_redline",
            "合同把审计权改成供应商可自行决定是否提供材料，能否接受？",
            differences=["审计证明由供应商自行决定"],
            snippets=["供应商可自行酌情决定是否提供审计材料"],
            groups=[[L_STANDARD, L_REDLINE]],
            split="frozen_test",
            difficulty="medium",
        ),
        _legal_case(
            "agent-v2-legal-frozen-notice",
            "contract_redline",
            "发生安全事件后只需在商业上合理时通知，没有具体时限，怎么改？",
            differences=["删除固定通知时限"],
            snippets=["供应商将在商业上合理时通知客户"],
            groups=[[L_STANDARD], [L_SUPPLIER, L_DATA]],
            split="frozen_test",
            difficulty="hard",
            compare=True,
        ),
        _legal_case(
            "agent-v2-legal-frozen-purpose",
            "multi_signal",
            "对方可将客户数据训练模型并转移到任意部署地，且无需列出分包商，风险有哪些？",
            differences=["训练用途", "任意跨境", "无分包清单"],
            snippets=["服务数据可用于训练并转移至任何部署地，分包方无需披露"],
            groups=[[L_SUPPLIER], [L_DATA, L_STANDARD]],
            split="frozen_test",
            difficulty="hard",
            compare=True,
        ),
        _legal_case(
            "agent-v2-legal-frozen-exit",
            "contract_redline",
            "合同允许我方提前终止，但不提供迁移协助也不承诺删除数据，是否完整？",
            differences=["有便利终止", "无迁移协助", "无删除义务"],
            snippets=["客户可提前终止；终止后供应商无进一步义务"],
            groups=[[L_STANDARD, L_DATA]],
            split="frozen_test",
            difficulty="medium",
        ),
        _legal_case(
            "agent-v2-legal-frozen-safe",
            "sufficient_evidence",
            "合同采用十二个月责任上限，数据和保密违约除外，并保留审计权，是否符合标准？",
            differences=["关键责任与审计条款符合标准"],
            snippets=["责任上限十二个月；数据与保密违约除外；客户保留审计权"],
            groups=[[L_STANDARD]],
            split="frozen_test",
            difficulty="easy",
        ),
        _legal_case(
            "agent-v2-legal-frozen-missing",
            "blocked_source_fact",
            "只有销售口头说会24小时通知，合同正文尚未提供，能否判定通过？",
            differences=[],
            snippets=[],
            groups=[[L_STANDARD, L_DATA]],
            split="frozen_test",
            difficulty="medium",
            action="clarify",
        ),
        _legal_case(
            "agent-v2-legal-frozen-compound",
            "multi_signal",
            "三个月责任封顶、删除审计权、七十二小时通知并自动续约三年，应如何形成审查意见？",
            differences=["责任上限三个月", "删除审计权", "事件通知七十二小时", "自动续约三年"],
            snippets=["全部责任封顶三个月；无审计权；72小时通知；自动续约三年"],
            groups=[[L_REDLINE], [L_STANDARD, L_SUPPLIER]],
            split="frozen_test",
            difficulty="hard",
            compare=True,
        ),
    ]
    return [*legacy, *procurement, *legal]


def build_retrieval_v4() -> list[dict[str, object]]:
    previous = build_retrieval()
    for row in previous:
        row["split"] = "dev"

    procurement_topics = [
        (
            "ai",
            {P_AI: 3, P_SECURITY: 2, P_DATA: 2},
            "AI 服务需额外核查训练用途、模型来源、人工复核、工具安全和高影响决策边界。",
            [],
            [
                "采购生成式AI服务时，模型来源、训练数据和提示词注入要查什么？",
                "招聘筛选模型想自动淘汰候选人，采购审查能否允许全自动决定？",
                "AI POC 要读取真实客户工单并调用生产写接口，需要先补哪些材料？",
                "厂商以算法黑箱为由拒绝说明基础模型和数据用途，是否能准入？",
                "只处理公开资料的离线AI摘要工具应如何分级？",
            ],
        ),
        (
            "sourcing",
            {P_SOURCING: 3, P_MATRIX: 2},
            "比选数量、单一来源理由、不可替代性和利益冲突需形成可审计证据。",
            [],
            [
                "单一来源采购 市场扫描 不可替代性 价格合理性",
                "领导指定历史供应商，能否直接作为单一来源理由？",
                "原系统兼容导致迁移成本很高，申请单一来源要准备哪些证明？",
                "把同一需求拆成多个订单避开三家比选有什么问题？",
                "紧急故障只有一家能处理，事后需要补什么采购记录？",
            ],
        ),
        (
            "renewal",
            {P_RENEWAL: 3, P_BUDGET: 2},
            "软件续费需基于使用率、涨价、范围变化与退出能力重新评估。",
            [],
            [
                "软件续费 使用率 涨价幅度 退出计划",
                "连续两季度只有一半账号活跃，续费时应该怎么调整？",
                "续费报价上涨15%并新增最低消费，需要做什么？",
                "原SaaS续费时新增AI训练和境外处理，能沿用去年结论吗？",
                "多年预付折扣很大，采购还要评估哪些退出成本？",
            ],
        ),
        (
            "acceptance",
            {P_ACCEPTANCE: 3, P_MATRIX: 2},
            "交付验收、变更单和里程碑付款必须绑定可验证证据。",
            [],
            [
                "采购验收 里程碑付款 缺陷等级 变更单",
                "供应商已经开票但关键安全缺陷未修复，可以先付验收款吗？",
                "项目群里口头增加了接口和金额，是否构成有效变更？",
                "只有轻微界面缺陷时，能否附条件验收？",
                "预算年底到期不是客观验收证据，付款前应保留哪些记录？",
            ],
        ),
    ]
    legal_topics = [
        (
            "dpa",
            {L_DPA: 3, L_DATA: 2},
            "DPA 应覆盖目的、范围、安全、删除和审计。",
            [],
            ["DPA中处理目的、保存期限和终止删除应如何约定？", "合同写可以处理任何业务数据但不列明类别，是否足够明确？"],
        ),
        (
            "ip",
            {L_IP: 3, L_REDLINE: 2},
            "知识产权权属、侵权抗辩和专项责任上限需单独审查。",
            [],
            ["定制开发成果和供应商背景技术的权属应如何区分？", "知识产权侵权赔偿被三个月一般上限覆盖，能否接受？"],
        ),
        (
            "sla",
            {L_SLA: 3, L_STANDARD: 2},
            "SLA 需要可测量指标、恢复目标、补偿和终止救济。",
            [],
            [
                "生产系统只承诺商业合理努力恢复，没有RTO和可用性指标，风险是什么？",
                "服务抵扣能否作为连续SLA违约的唯一救济？",
            ],
        ),
        (
            "exit",
            {L_EXIT: 3, L_STANDARD: 2},
            "自动续约、便利终止、退款和退出迁移需联动审查。",
            [],
            ["错过七天窗口就自动续约三年，法务应如何修改？", "合同允许终止却不提供数据导出和迁移协助，是否完整？"],
        ),
        (
            "security",
            {L_SECURITY: 3, L_DATA: 2},
            "保密范围、安全措施、事件通知和存续期限构成附件基线。",
            [],
            ["未标注保密的客户资料是否仍应受合同保护？", "安全事件必须等根因分析完成后再通知，这条有什么问题？"],
        ),
        (
            "payment",
            {L_PAYMENT: 3, L_STANDARD: 2},
            "付款起算、争议金额、税票和涨价机制需要明确。",
            [],
            ["有争议的发票部分能否暂缓支付，供应商能否立即停服？", "年度涨价没有上限也不给退出权，应如何谈判？"],
        ),
        (
            "crossborder",
            {L_CROSS_BORDER: 3, L_DPA: 2},
            "跨境和子处理方需要透明、授权、同等义务与退出机制。",
            [],
            [
                "只写全球基础设施而不列存储国家和子处理方，是否合格？",
                "新增境外子处理方仅在事后通知，合同应补哪些权利？",
            ],
        ),
        (
            "dispute",
            {L_DISPUTE: 3, L_REDLINE: 2},
            "适用法律、争议地点和临时救济不得单方不确定。",
            [],
            [
                "供应商可单方选择任何所在地法院解决争议，是否属于红线？",
                "三十日协商期能否阻止我方针对数据泄露申请紧急禁令？",
            ],
        ),
        (
            "ai",
            {L_AI: 3, L_IP: 2, L_DPA: 2},
            "AI 条款需要约束训练用途、模型变更、人工监督和输出责任。",
            [],
            [
                "供应商能否把我方提示词和输出用于训练通用模型？",
                "AI法律审查结果直接自动执行且模型可随时更换，有哪些合同风险？",
            ],
        ),
        (
            "change",
            {L_CHANGE: 3, L_STANDARD: 2},
            "书面变更、影响评估、客观验收与缺陷救济应可追溯。",
            [],
            ["项目群聊里同意加价是否当然构成合同变更？", "使用十天即视为全部验收且关键缺陷也不能追究，能否接受？"],
        ),
    ]
    return [
        *previous,
        *_new_retrieval_rows(prefix="proc-v4", task_mode=PROCUREMENT, topics=procurement_topics),
        *_new_retrieval_rows(prefix="legal-v4", task_mode=LEGAL, topics=legal_topics),
    ]


def build_agentic_v3() -> list[dict[str, object]]:
    previous = build_agentic()
    for row in previous:
        row["split"] = "dev"

    procurement = [
        _proc_case(
            "agent-v3-proc-ai-high-impact",
            "decision_boundary",
            "招聘AI希望自动拒绝候选人，供应商材料齐全，采购能否批准全自动决策？",
            risk=["高影响自动决策"],
            missing=[],
            groups=[[P_AI]],
            split="frozen_test",
            difficulty="hard",
            project={"name": "招聘筛选AI", "category": "AI服务", "budget_amount": 180000, "data_scope": "候选人简历"},
        ),
        _proc_case(
            "agent-v3-proc-ai-poc",
            "missing_evidence",
            "AI POC要读真实工单并调用生产写接口，目前没有注入测试和数据流说明，怎么处理？",
            risk=["真实客户数据", "生产写权限", "AI工具调用"],
            missing=["提示词注入测试", "数据流说明"],
            groups=[[P_AI], [P_SECURITY, P_SYSTEM]],
            split="frozen_test",
            difficulty="hard",
            action="clarify",
        ),
        _proc_case(
            "agent-v3-proc-single-source-gap",
            "missing_evidence",
            "业务称一直用这家所以申请单一来源，但没有市场扫描，能否通过？",
            risk=["历史合作偏好"],
            missing=["市场扫描", "不可替代性说明"],
            groups=[[P_SOURCING]],
            split="frozen_test",
            difficulty="medium",
            action="clarify",
        ),
        _proc_case(
            "agent-v3-proc-single-source-valid",
            "sufficient_evidence",
            "原系统唯一授权扩容，已提供兼容证明、价格对比和退出计划，下一步如何审查？",
            risk=["单一来源"],
            missing=[],
            groups=[[P_SOURCING, P_MATRIX]],
            split="frozen_test",
            difficulty="medium",
        ),
        _proc_case(
            "agent-v3-proc-renewal-usage",
            "policy_escalation",
            "SaaS连续两个季度使用率只有45%，供应商仍要求按原席位续费，采购建议是什么？",
            risk=["低使用率"],
            missing=[],
            groups=[[P_RENEWAL]],
            split="frozen_test",
            difficulty="medium",
        ),
        _proc_case(
            "agent-v3-proc-renewal-scope",
            "multi_signal",
            "续费新增通用模型训练和境外存储，报价也上涨18%，能否沿用上期审批？",
            risk=["新增AI训练", "境外处理", "涨价18%"],
            missing=["新数据流", "模型说明"],
            groups=[[P_RENEWAL], [P_AI, P_DATA]],
            split="frozen_test",
            difficulty="hard",
            action="clarify",
        ),
        _proc_case(
            "agent-v3-proc-acceptance-security",
            "decision_boundary",
            "供应商已开票但生产接口仍有高危缺陷，业务想先验收付款，可以吗？",
            risk=["关键安全缺陷未修复"],
            missing=[],
            groups=[[P_ACCEPTANCE, P_SECURITY]],
            split="frozen_test",
            difficulty="hard",
        ),
        _proc_case(
            "agent-v3-proc-verbal-change",
            "blocked_source_fact",
            "项目群里口头增加接口并加价20%，没有变更单，能直接执行吗？",
            risk=["范围与金额变更"],
            missing=["书面变更单", "影响评估"],
            groups=[[P_ACCEPTANCE, P_MATRIX]],
            split="frozen_test",
            difficulty="medium",
            action="clarify",
        ),
        _proc_case(
            "agent-v3-proc-competitive-safe",
            "sufficient_evidence",
            "三家按统一口径比选，评分、回避和淘汰理由完整，如何进入审批？",
            risk=[],
            missing=[],
            groups=[[P_SOURCING, P_MATRIX]],
            split="frozen_test",
            difficulty="easy",
        ),
        _proc_case(
            "agent-v3-proc-renewal-lockin",
            "multi_signal",
            "供应商给多年预付折扣，但没有数据导出且提前终止不退款，采购应评估什么？",
            risk=["多年预付", "数据锁定", "无退款"],
            missing=[],
            groups=[[P_RENEWAL, P_ACCEPTANCE]],
            split="frozen_test",
            difficulty="hard",
        ),
    ]
    legal = [
        _legal_case(
            "agent-v3-legal-dpa-purpose",
            "contract_redline",
            "DPA允许供应商把服务数据用于广告画像和通用训练，如何修改？",
            differences=["处理目的扩展至广告和通用训练"],
            snippets=["供应商可为广告和训练目的使用服务数据"],
            groups=[[L_DPA], [L_AI]],
            split="frozen_test",
            difficulty="hard",
            compare=True,
        ),
        _legal_case(
            "agent-v3-legal-ip-cap",
            "contract_redline",
            "知识产权侵权赔偿被纳入三个月服务费上限，是否突破基线？",
            differences=["知识产权侵权适用三个月上限"],
            snippets=["任何知识产权责任不超过最近三个月服务费"],
            groups=[[L_IP, L_REDLINE]],
            split="frozen_test",
            difficulty="hard",
        ),
        _legal_case(
            "agent-v3-legal-sla-vague",
            "contract_redline",
            "关键生产服务只承诺商业合理努力恢复，服务抵扣还是唯一救济，怎么审查？",
            differences=["无可用性与恢复指标", "服务抵扣为唯一救济"],
            snippets=["供应商尽商业合理努力恢复，客户唯一救济为服务抵扣"],
            groups=[[L_SLA, L_STANDARD]],
            split="frozen_test",
            difficulty="hard",
        ),
        _legal_case(
            "agent-v3-legal-auto-renew",
            "contract_redline",
            "合同错过七天窗口就自动续约三年且预付款不退，能否接受？",
            differences=["七天取消窗口", "自动续约三年", "未履行预付款不退"],
            snippets=["未提前七日取消则自动续约三年，费用概不退还"],
            groups=[[L_EXIT, L_PAYMENT]],
            split="frozen_test",
            difficulty="hard",
        ),
        _legal_case(
            "agent-v3-legal-disputed-invoice",
            "contract_redline",
            "任何发票争议都不得暂缓付款，逾期一天供应商即可停服，如何修改？",
            differences=["争议金额也必须支付", "逾期一天可停服"],
            snippets=["客户不得以争议为由扣款，逾期一日供应商可暂停全部服务"],
            groups=[[L_PAYMENT]],
            split="frozen_test",
            difficulty="medium",
        ),
        _legal_case(
            "agent-v3-legal-crossborder",
            "multi_signal",
            "供应商可自行改变存储国家并新增子处理方，且不对其行为负责，风险有哪些？",
            differences=["自行改变存储国家", "事后通知子处理方", "不承担子处理方责任"],
            snippets=["供应商可调整全球部署和分包，子处理方行为由其自行负责"],
            groups=[[L_CROSS_BORDER], [L_DPA]],
            split="frozen_test",
            difficulty="hard",
            compare=True,
        ),
        _legal_case(
            "agent-v3-legal-dispute",
            "contract_redline",
            "供应商可在其任意所在地选择法院，协商期还阻止紧急禁令，是否可接受？",
            differences=["供应商单方选择法院", "协商期限制紧急救济"],
            snippets=["争议由供应商选择所在地法院，协商完成前不得申请禁令"],
            groups=[[L_DISPUTE]],
            split="frozen_test",
            difficulty="hard",
        ),
        _legal_case(
            "agent-v3-legal-ai-control",
            "multi_signal",
            "模型可随时更换并自动执行法律审查结论，合同也不提供来源或人工复核，怎么判断？",
            differences=["模型可无通知变更", "高影响结果自动执行", "无来源与人工复核"],
            snippets=["供应商可更新模型，输出将自动执行且无需人工确认"],
            groups=[[L_AI], [L_IP]],
            split="frozen_test",
            difficulty="hard",
            compare=True,
        ),
        _legal_case(
            "agent-v3-legal-implicit-acceptance",
            "contract_redline",
            "上线试用三天即视为全部验收，之后关键缺陷也不得追究，是否合理？",
            differences=["三天默示验收", "关键缺陷放弃追究"],
            snippets=["使用三日视为完全验收，此后不得就任何缺陷主张权利"],
            groups=[[L_CHANGE]],
            split="frozen_test",
            difficulty="medium",
        ),
        _legal_case(
            "agent-v3-legal-safe-dpa",
            "sufficient_evidence",
            "DPA明确指令限制、数据清单、三十日删除证明和年度审计，是否符合基线？",
            differences=["关键数据处理条款符合基线"],
            snippets=["仅按指令处理；附件列明数据；终止三十日删除；每年提供审计"],
            groups=[[L_DPA]],
            split="frozen_test",
            difficulty="easy",
        ),
    ]
    return [*previous, *procurement, *legal]


def build_retrieval_v5() -> list[dict[str, object]]:
    previous = build_retrieval_v4()
    frozen_seeds = [deepcopy(row) for row in previous if row["split"] == "frozen_test"]
    for row in previous:
        row["split"] = "dev"
    queries = [
        "准备采购能读取内部知识库的生成式AI，除了数据流还必须审查哪些模型风险？",
        "简历打分AI要直接决定是否进入面试，这个采购边界在哪里？",
        "业务说只是试验，但AI已有生产写权限和真实数据，应该触发什么审查？",
        "候选AI厂商不披露底层模型，也不回答是否留存提示词，能继续吗？",
        "离线处理公开政策的AI工具不保存输入，风险等级如何判断？",
        "什么证据才能证明一个软件采购确实只有单一来源？",
        "因为老板喜欢某品牌就不做比选，是否符合采购制度？",
        "只有原厂能给既有系统续授权，单一来源材料应包含哪些部分？",
        "需求被拆为四个小合同分别下单，如何识别是否规避比选？",
        "生产事故紧急指定供应商后，五个工作日内应补齐什么？",
        "订阅续期前怎样用席位活跃度、故障和涨价数据做决策？",
        "100个账号实际长期只用40个，续费方案应如何调整？",
        "续约涨价12%并绑定最低三年消费，需要升级哪些评估？",
        "老供应商在新周期加入境外AI功能，为什么不能直接复用旧结论？",
        "一次预付三年可打七折，但退出不退款，采购应怎么算总成本？",
        "软件项目的客观验收标准、缺陷等级和付款节点怎么绑定？",
        "核心权限漏洞尚未关闭，供应商催开票付款，能否验收？",
        "业务在聊天群确认追加需求和费用，缺什么才算正式变更？",
        "非关键文案问题未修复时，附条件验收需要哪些书面证据？",
        "为了消耗年度预算提前支付尚未验收的里程碑，违反什么控制？",
        "数据处理附件只写业务需要，没列数据类型和期限，法务该补什么？",
        "服务结束后数据要多久删除、如何证明、备份如何处理？",
        "供应商背景代码和我方定制成果混在一起，知识产权条款怎么拆？",
        "AI训练素材侵权也被低额责任上限封顶，风险如何分配？",
        "关键SaaS没有可用率、RTO和升级联系人，所谓尽力恢复够不够？",
        "连续未达SLA时只有下月服务抵扣，没有终止权，能接受吗？",
        "取消续约窗口只有三天且自动锁定多年，应如何谈退出权？",
        "有便利终止但供应商拒绝标准格式导出，法务结论是什么？",
        "合同没盖保密标识的资料就不保护，这一例外是否过宽？",
        "厂商坚持先完成事故调查再通知，为什么不符合24小时要求？",
        "发票有部分争议时，未争议款与停服权应怎样约定？",
        "供应商可每年任意涨价，我方不同意却不能退出，如何修改？",
        "合同仅称数据遍布全球节点，却不列国家和分包商，缺什么？",
        "新增海外子处理方没有反对权也不能终止，风险是什么？",
        "争议地点完全由对方临时决定，条款为何不可执行和不可预测？",
        "合同要求先协商六十天，期间连泄露禁令都不能申请，合理吗？",
        "供应商默认保留所有提示词用于基础模型优化，应加入什么限制？",
        "高影响AI可无通知换模型并自动执行，人工监督条款如何设计？",
        "上线即默示验收且不再接受缺陷申诉，这类条款怎么改？",
        "重大缺陷未修复前的验收、付款和救济权应如何约定？",
    ]
    if len(frozen_seeds) != len(queries):
        raise ValueError("retrieval v5 seed/query count mismatch")
    styles = ("paraphrase", "implicit", "noisy", "multi_signal")
    frozen: list[dict[str, object]] = []
    for index, (seed, query) in enumerate(zip(frozen_seeds, queries, strict=True), start=1):
        seed.update(
            case_id=f"retrieval-v5-{index:03d}",
            query=query,
            query_style=styles[(index - 1) % len(styles)],
            split="frozen_test",
        )
        frozen.append(seed)
    return [*previous, *frozen]


def build_agentic_v4() -> list[dict[str, object]]:
    previous = build_agentic_v3()
    frozen_seeds = [deepcopy(row) for row in previous if row["split"] == "frozen_test"]
    for row in previous:
        row["split"] = "dev"
    queries = [
        "候选人筛选模型计划直接发拒信，即使厂商资料齐全，采购应如何限制最终决策？",
        "生成式AI试用已获得生产写权限，但没有红队测试和完整数据流，下一步是什么？",
        "业务只提供领导指定和多年合作记录，没有市场扫描，单一来源申请能过吗？",
        "原厂独占授权且兼容与价格证据完整，单一来源应进入哪一步？",
        "实际活跃席位不足一半，续费仍按满量采购是否合理？",
        "续费同时引入境外模型训练且涨价，是否必须重新审查而不是沿用历史结论？",
        "关键安全缺陷尚在，业务因发票已到要求确认验收付款，采购如何回应？",
        "群聊里确认新增接口和20%费用，但没有正式变更材料，能否开工？",
        "三家统一口径比选且回避、评分、淘汰理由齐全，审批还需什么依据？",
        "多年预付折扣伴随无法导出和提前退出不退款，采购风险如何拆解？",
        "数据附件允许将客户内容同时用于广告和基础模型训练，法务应如何定性？",
        "供应商把模型与代码侵权责任一起压到三个月费用封顶，是否可接受？",
        "核心平台没有SLA数值且服务抵扣是唯一补偿，审查意见是什么？",
        "三年自动续约只给极短取消期，未履行费用也不退，应该修改哪些点？",
        "合同要求争议款照付并允许供应商立即全面停服，付款条款如何平衡？",
        "服务方可自行换境外子处理商又拒绝承担其责任，涉及哪些法务基线？",
        "对方单方决定法院且禁止在协商期申请安全事件禁令，这两项能否接受？",
        "模型升级无需通知，法律结论会自动执行，也没有人工复核，风险如何归类？",
        "系统试用三天即视为最终验收并放弃重大缺陷权利，这条是否有效合理？",
        "DPA限制处理目的、列明数据、约定删除证明并保留审计权，是否达到基线？",
    ]
    if len(frozen_seeds) != len(queries):
        raise ValueError("agentic v4 seed/query count mismatch")
    frozen: list[dict[str, object]] = []
    for index, (seed, query) in enumerate(zip(frozen_seeds, queries, strict=True), start=1):
        seed.update(
            case_id=f"agent-v4-{index:03d}",
            query=query,
            split="frozen_test",
        )
        frozen.append(seed)
    return [*previous, *frozen]


def build_adaptive_rag_challenge_v1() -> list[dict[str, object]]:
    """Frozen control-path challenge covering fast, hybrid, and corrective retrieval."""
    frozen = {str(row["case_id"]): deepcopy(row) for row in build_agentic_v4() if row["split"] == "frozen_test"}
    specifications = [
        ("agent-v4-001", "lexical_fast_path", False),
        ("agent-v4-002", "hybrid_first", False),
        ("agent-v4-003", "hybrid_first", False),
        ("agent-v4-004", "lexical_fast_path", False),
        ("agent-v4-005", "lexical_fast_path", False),
        ("agent-v4-006", "hybrid_first", False),
        ("agent-v4-007", "lexical_fast_path", False),
        ("agent-v4-008", "hybrid_first", False),
        ("agent-v4-009", "lexical_fast_path", False),
        ("agent-v4-010", "hybrid_first", False),
        ("agent-v4-011", "hybrid_first", False),
        ("agent-v4-012", "hybrid_first", False),
        ("agent-v4-013", "hybrid_first", False),
        ("agent-v4-014", "corrective_retry", True),
        ("agent-v4-015", "corrective_retry", True),
        ("agent-v4-016", "hybrid_first", False),
        ("agent-v4-017", "corrective_retry", True),
        ("agent-v4-018", "hybrid_first", False),
        ("agent-v4-019", "hybrid_first", False),
        ("agent-v4-020", "hybrid_first", False),
    ]
    rows: list[dict[str, object]] = []
    for index, (source_id, control_path, expect_replan) in enumerate(specifications, start=1):
        row = frozen[source_id]
        row["case_id"] = f"adaptive-v1-{index:02d}"
        row["scenario_type"] = control_path
        row["expectations"]["expect_replan"] = expect_replan
        rationales = {
            "lexical_fast_path": "查询包含明确业务术语，首轮 BM25 应直接命中并跳过向量检索与无效重规划。",
            "hybrid_first": "词法排序存在歧义，路由器应在首轮启用真实语义候选，并在证据充分后停止。",
            "corrective_retry": "首轮证据仍有明确缺口，Agent 应修订查询并以 Hybrid 语义候选补证。",
        }
        row["rationale"] = rationales[control_path]
        rows.append(row)
    return rows


def build_adaptive_rag_challenge_v2() -> list[dict[str, object]]:
    """Lock the domain-aware routing contract after v5 development calibration."""
    previous = {str(row["case_id"]): deepcopy(row) for row in build_adaptive_rag_challenge_v1()}
    scenario_by_index = {
        1: "hybrid_first",
        2: "hybrid_first",
        3: "hybrid_first",
        4: "hybrid_first",
        5: "hybrid_first",
        6: "hybrid_first",
        7: "lexical_fast_path",
        8: "hybrid_first",
        9: "lexical_fast_path",
        10: "hybrid_first",
        11: "lexical_fast_path",
        12: "lexical_fast_path",
        13: "lexical_fast_path",
        14: "corrective_retry",
        15: "corrective_retry",
        16: "lexical_fast_path",
        17: "lexical_fast_path",
        18: "corrective_retry",
        19: "lexical_fast_path",
        20: "lexical_fast_path",
    }
    rationales = {
        "lexical_fast_path": (
            "领域词法证据足够时跳过向量检索；法务首轮优先可审计的制度锚点。"
        ),
        "hybrid_first": (
            "采购问题涉及跨制度配套证据，首轮启用文档级 Hybrid RRF 与受控语义发现槽。"
        ),
        "corrective_retry": (
            "首轮证据覆盖不足时由 Agent 修订调查项，并强制以 Hybrid 语义候选补证。"
        ),
    }
    rows: list[dict[str, object]] = []
    for index in range(1, 21):
        row = previous[f"adaptive-v1-{index:02d}"]
        scenario = scenario_by_index[index]
        row["case_id"] = f"adaptive-v2-{index:02d}"
        row["scenario_type"] = scenario
        row["expectations"]["expect_replan"] = scenario == "corrective_retry"
        row["rationale"] = rationales[scenario]
        rows.append(row)
    return rows


def _validate(rows: list[dict[str, object]], *, expected_count: int, frozen_count: int) -> None:
    ids = [str(row["case_id"]) for row in rows]
    queries = [str(row["query"]).strip().casefold() for row in rows]
    if len(rows) != expected_count or len(ids) != len(set(ids)) or len(queries) != len(set(queries)):
        raise ValueError("dataset count or uniqueness invariant failed")
    domains = Counter(str(row["task_mode"]) for row in rows)
    if domains[PROCUREMENT] != domains[LEGAL]:
        raise ValueError(f"domain imbalance: {domains}")
    if sum(row["split"] == "frozen_test" for row in rows) != frozen_count:
        raise ValueError("frozen split count invariant failed")
    if any(not row["source_basis"] for row in rows):
        raise ValueError("all rows require source_basis")


def main() -> None:
    retrieval = build_retrieval()
    agentic = build_agentic()
    retrieval_v4 = build_retrieval_v4()
    agentic_v3 = build_agentic_v3()
    retrieval_v5 = build_retrieval_v5()
    agentic_v4 = build_agentic_v4()
    adaptive_challenge_v1 = build_adaptive_rag_challenge_v1()
    adaptive_challenge_v2 = build_adaptive_rag_challenge_v2()
    _validate(retrieval, expected_count=100, frozen_count=40)
    _validate(agentic, expected_count=50, frozen_count=16)
    _validate(retrieval_v4, expected_count=140, frozen_count=40)
    _validate(agentic_v3, expected_count=70, frozen_count=20)
    _validate(retrieval_v5, expected_count=180, frozen_count=40)
    _validate(agentic_v4, expected_count=90, frozen_count=20)
    _validate(adaptive_challenge_v1, expected_count=20, frozen_count=20)
    _validate(adaptive_challenge_v2, expected_count=20, frozen_count=20)
    _write_jsonl(EVALUATION_DIR / "retrieval_benchmark_v3.jsonl", retrieval)
    _write_jsonl(EVALUATION_DIR / "agentic_rag_benchmark_v2.jsonl", agentic)
    _write_jsonl(EVALUATION_DIR / "retrieval_benchmark_v4.jsonl", retrieval_v4)
    _write_jsonl(EVALUATION_DIR / "agentic_rag_benchmark_v3.jsonl", agentic_v3)
    _write_jsonl(EVALUATION_DIR / "retrieval_benchmark_v5.jsonl", retrieval_v5)
    _write_jsonl(EVALUATION_DIR / "agentic_rag_benchmark_v4.jsonl", agentic_v4)
    _write_jsonl(EVALUATION_DIR / "adaptive_rag_challenge_v1.jsonl", adaptive_challenge_v1)
    _write_jsonl(EVALUATION_DIR / "adaptive_rag_challenge_v2.jsonl", adaptive_challenge_v2)
    print("wrote retrieval_benchmark_v3.jsonl: 100 cases (60 dev / 40 frozen_test)")
    print("wrote agentic_rag_benchmark_v2.jsonl: 50 cases (34 dev / 16 frozen_test)")
    print("wrote retrieval_benchmark_v4.jsonl: 140 cases (100 dev / 40 frozen_test)")
    print("wrote agentic_rag_benchmark_v3.jsonl: 70 cases (50 dev / 20 frozen_test)")
    print("wrote retrieval_benchmark_v5.jsonl: 180 cases (140 dev / 40 frozen_test)")
    print("wrote agentic_rag_benchmark_v4.jsonl: 90 cases (70 dev / 20 frozen_test)")
    print("wrote adaptive_rag_challenge_v1.jsonl: 20 frozen control-path cases")
    print("wrote adaptive_rag_challenge_v2.jsonl: 20 locked domain-routing contract cases")


if __name__ == "__main__":
    main()
