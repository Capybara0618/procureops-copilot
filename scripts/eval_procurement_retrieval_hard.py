from __future__ import annotations

import json
import os
import time
from collections import Counter
from pathlib import Path

from eval_procurement_ablation import (
    DEFAULT_PIPELINES,
    HARD_PRIMARY_TITLES,
    PROCUREMENT_USER,
    _average,
    _doc_rank_metrics,
    _embedding_backend,
    _retrieve_for_strategy,
    _warm_up_embedding_if_needed,
    ingest_procurement_only,
)
from app.services.evaluation.procurement_review_cases import PROCUREMENT_REVIEW_EVAL_CASES


QUERY_STYLES = ("keyword", "paraphrase", "noisy", "multi_signal")


def _keyword_query_for_case(case) -> str:
    data_signals: list[str] = []
    if case.vendor.handles_company_data:
        data_signals.append("会接触客户资料、业务记录或员工信息")
    if case.vendor.requires_system_integration:
        data_signals.append("需要打通内部账号、接口或业务系统")
    if case.vendor.quoted_amount > case.project.budget_amount:
        data_signals.append("费用超过原预算，需要确认审批层级")
    if "source" in case.scenario_type:
        data_signals.append("来源链路不清，需要核验真实公司主体")
    if "capability" in case.scenario_type:
        data_signals.append("产品介绍偏通用，需要确认是否覆盖专业业务场景")

    return "\n".join(
        [
            f"采购需求：{case.project.department}引入{case.project.title}，{case.project.summary}",
            f"供应商描述：{case.vendor.profile_summary}",
            f"采购备注：{case.vendor.procurement_notes}",
            "风险线索：" + "；".join(data_signals or ["常规供应商准入核验"]),
            f"关注点：{case.vendor.focus_points or '根据企业采购制度查找主依据'}",
        ]
    )


def _plain_language_issue(case) -> str:
    if case.scenario_type == "analysis_clean":
        return "资料看起来比较完整，报价也在原计划内，不接内部系统，也不看用户或员工资料。"
    if case.scenario_type == "analysis_budget_attention":
        return "报价比一开始能批的钱高，业务还想继续谈，但不确定后面需要谁确认、要不要补充说明。"
    if case.scenario_type == "analysis_data_review":
        return "这个工具会接到内部流程里，可能看到用户工单、联系方式或业务记录，还要开账号或接口权限。"
    if case.scenario_type == "analysis_source_identity":
        return "供应商是别人转来的线索，现在只有截图、二手链接或简单介绍，正式主体和可信来源还没核清楚。"
    if case.scenario_type == "analysis_capability_gap":
        return "材料讲得很泛，像通用表单、任务流或协作工具，没有说清楚能不能覆盖这次业务里的专业场景。"
    return case.vendor.procurement_notes


def _paraphrase_query_for_case(case) -> str:
    return "\n".join(
        [
            f"业务同事想引入一个{case.project.category}类工具，用在{case.project.department}。",
            f"他们的目标是：{case.project.business_value}",
            f"现在采购需要先判断这个厂商能不能继续往下走。{_plain_language_issue(case)}",
            "请找制度依据，说明下一步采购需要重点核对什么。",
        ]
    )


def _noisy_query_for_case(case) -> str:
    return "\n".join(
        [
            "背景有点散：业务上午刚开完演示会，觉得页面还可以，但材料还没整理成正式包。",
            f"项目大概是{case.project.department}想买一个工具，预算写的是{int(case.project.budget_amount)}左右。",
            f"供应商名字暂记为{case.vendor.vendor_name}，报价是{int(case.vendor.quoted_amount)}。",
            f"业务口头描述：{_plain_language_issue(case)}",
            "先别直接给结论，帮采购把最该查的制度依据和风险方向找出来。",
        ]
    )


def _multi_signal_query_for_case(case) -> str:
    signals = [_plain_language_issue(case)]
    if case.vendor.quoted_amount > case.project.budget_amount:
        signals.append("金额已经超过原先口径，业务希望先不要重走预算。")
    if case.vendor.handles_company_data:
        signals.append("后续可能看到客户、员工或经营记录。")
    if case.vendor.requires_system_integration:
        signals.append("供应商说需要开接口、账号或接入内部流程。")
    if "source" in case.scenario_type:
        signals.append("来源不是官网直接找来的，主体还需要进一步核。")
    if "capability" in case.scenario_type:
        signals.append("功能介绍偏模板化，和业务要解决的问题不是一一对应。")

    return "\n".join(
        [
            f"请按采购初筛口径看这个项目：{case.project.title}",
            "现场信息：" + "；".join(dict.fromkeys(signals)),
            "我需要的不是泛泛建议，而是最可能命中的制度文件和证据片段。",
        ]
    )


def _query_style_for_index(index: int) -> str:
    return QUERY_STYLES[(index - 1) % len(QUERY_STYLES)]


def _mixed_query_for_case(case, *, index: int) -> tuple[str, str]:
    style = _query_style_for_index(index)
    if style == "keyword":
        return style, _keyword_query_for_case(case)
    if style == "paraphrase":
        return style, _paraphrase_query_for_case(case)
    if style == "noisy":
        return style, _noisy_query_for_case(case)
    return style, _multi_signal_query_for_case(case)


def _plain_baseline_plan() -> dict[str, object]:
    return {
        "task_mode": "procurement_fit_review",
        "query_variants": [],
        "source_type_hints": [],
        "document_hints": [],
        "domain_labels": ["baseline_plain_rag"],
    }


def _plan_for_pipeline(container, pipeline: str, query: str) -> dict[str, object]:
    if pipeline == "semantic_only":
        return _plain_baseline_plan()
    return container.agent_service.llm_client.build_retrieval_plan(query, "procurement_fit_review", 5)


def _metric_bucket() -> dict[str, list[float]]:
    return {"hit@1": [], "hit@5": [], "mrr": []}


def _summarize_bucket(bucket: dict[str, list[float]]) -> dict[str, float]:
    return {name: _average(scores) for name, scores in bucket.items()}


def run_hard_retrieval_eval() -> dict[str, object]:
    started = time.perf_counter()
    case_limit_raw = (os.getenv("PROC_RETRIEVAL_HARD_CASE_LIMIT") or "").strip()
    case_limit = int(case_limit_raw) if case_limit_raw.isdigit() and int(case_limit_raw) > 0 else 0
    cases = PROCUREMENT_REVIEW_EVAL_CASES[:case_limit] if case_limit else PROCUREMENT_REVIEW_EVAL_CASES
    print("[retrieval-hard] preparing temporary procurement index", flush=True)
    container, db, ingested_docs = ingest_procurement_only(
        skip_index_embeddings=True,
        tmp_dir_name=f"tmp_eval_procurement_retrieval_hard_work_{os.getpid()}",
    )
    print(f"[retrieval-hard] indexed docs={len(ingested_docs)} cases={len(cases)}", flush=True)
    _warm_up_embedding_if_needed(container, "semantic_only")
    summary: dict[str, object] = {
        "benchmark_version": "procurement_retrieval_mixed_realistic_v2",
        "case_count": len(cases),
        "baseline": "semantic_only with plain query and no procurement hints",
        "optimized_pipeline": "hybrid_rrf with procurement query variants, BM25, semantic retrieval and RRF",
        "query_styles": list(QUERY_STYLES),
        "query_style_breakdown": dict(Counter(_query_style_for_index(index) for index in range(1, len(cases) + 1))),
        "docs": list(ingested_docs),
        "doc_count": len(ingested_docs),
        "embedding_backend": _embedding_backend(container),
        "embedding_dimension": container.embedding_service.dimensions,
        "pipelines": {},
    }

    try:
        for pipeline in DEFAULT_PIPELINES:
            if pipeline != "bm25_only":
                _warm_up_embedding_if_needed(container, pipeline)
            pipeline_started = time.perf_counter()
            hit1_scores: list[float] = []
            hit5_scores: list[float] = []
            mrr_scores: list[float] = []
            style_metrics = {style: _metric_bucket() for style in QUERY_STYLES}
            failures: list[dict[str, object]] = []
            for index, case in enumerate(cases, start=1):
                if index == 1 or index == len(cases) or index % 10 == 0:
                    print(f"[retrieval-hard] pipeline={pipeline} progress={index}/{len(cases)}", flush=True)
                acceptable = HARD_PRIMARY_TITLES.get(case.scenario_type, case.expected.acceptable_titles)
                query_style, query = _mixed_query_for_case(case, index=index)
                retrieved, _debug = _retrieve_for_strategy(
                    container.retrieval_service,
                    strategy=pipeline,
                    db=db,
                    query=query,
                    user_role=PROCUREMENT_USER.role,
                    top_k=5,
                    plan=_plan_for_pipeline(container, pipeline, query),
                )
                returned_titles = [item.document_title for item in retrieved]
                hit1, hit5, mrr = _doc_rank_metrics(returned_titles, acceptable)
                hit1_scores.append(hit1)
                hit5_scores.append(hit5)
                mrr_scores.append(mrr)
                style_metrics[query_style]["hit@1"].append(hit1)
                style_metrics[query_style]["hit@5"].append(hit5)
                style_metrics[query_style]["mrr"].append(mrr)
                if hit5 == 0.0:
                    failures.append(
                        {
                            "case_id": case.case_id,
                            "scenario_type": case.scenario_type,
                            "query_style": query_style,
                            "acceptable_titles": list(acceptable),
                            "returned_titles": returned_titles,
                            "query": query,
                        }
                    )

            summary["pipelines"][pipeline] = {
                "hit@1": _average(hit1_scores),
                "hit@5": _average(hit5_scores),
                "mrr": _average(mrr_scores),
                "embedding_backend": _embedding_backend(container),
                "embedding_dimension": container.embedding_service.dimensions,
                "by_query_style": {
                    style: _summarize_bucket(bucket)
                    for style, bucket in style_metrics.items()
                },
                "failures": failures[:12],
                "elapsed_seconds": round(time.perf_counter() - pipeline_started, 2),
            }
    finally:
        db.close()

    summary["elapsed_seconds"] = round(time.perf_counter() - started, 2)
    return summary


if __name__ == "__main__":
    result = run_hard_retrieval_eval()
    out_dir = Path.cwd() / "tmp_eval_procurement_retrieval_hard"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "retrieval_hard_result.json"
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n[retrieval-hard] compact summary")
    print(f"  result_file: {out_path}")
    print(
        f"  cases={result['case_count']} docs={result.get('doc_count')} "
        f"embedding={result.get('embedding_backend')}({result.get('embedding_dimension')}) "
        f"elapsed={result['elapsed_seconds']}s"
    )
    for name, metrics in result["pipelines"].items():
        print(
            f"  {name}: hit@1={metrics['hit@1']} hit@5={metrics['hit@5']} "
            f"mrr={metrics['mrr']} embedding={metrics['embedding_backend']}({metrics['embedding_dimension']}) "
            f"elapsed={metrics['elapsed_seconds']}s"
        )
        for style, style_metrics in metrics.get("by_query_style", {}).items():
            print(
                f"    {style}: hit@1={style_metrics['hit@1']} "
                f"hit@5={style_metrics['hit@5']} mrr={style_metrics['mrr']}"
            )
