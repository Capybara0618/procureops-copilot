from __future__ import annotations

# ruff: noqa: E402 -- this script is runnable directly from the repository root.

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.evaluation.procurement_review_cases import ProcurementReviewEvalCase
from app.services.retrieval.rerankers import _select_top_chunks
from evaluate_portfolio import _build_container, _ingest_procurement_docs, _run_migrations, select_stratified_cases


QUERY_STYLES = ("keyword", "paraphrase", "noisy", "multi_signal")
PIPELINES = ("bm25_only", "hybrid_rrf")
PRIMARY_TITLES = {
    "analysis_clean": ("采购核心-供应商准入办法.md", "采购核心-供应商背景核验清单.md"),
    "analysis_budget_attention": ("采购核心-预算例外处理说明.md", "采购核心-采购审批矩阵.md"),
    "analysis_data_review": ("采购核心-安全评审操作流程.md", "采购核心-系统接入类采购补充要求.md"),
    "analysis_source_identity": ("采购核心-供应商背景核验清单.md", "采购核心-供应商准入办法.md"),
    "analysis_capability_gap": ("采购核心-外包与服务类供应商筛选要点.md", "采购核心-供应商准入办法.md"),
}


def _plain_language_issue(case: ProcurementReviewEvalCase) -> str:
    return {
        "analysis_clean": "资料比较完整，报价在计划内，不接内部系统，也不看用户或员工资料。",
        "analysis_budget_attention": "报价超过原先能批的钱，业务仍想推进，但不知道该由谁确认以及补什么说明。",
        "analysis_data_review": "工具会进入内部流程，可能看到工单、联系方式或业务记录，还需要账号或接口权限。",
        "analysis_source_identity": "线索来自转发，只有截图或二手链接，正式公司主体和可信来源还没核清楚。",
        "analysis_capability_gap": "介绍像通用表单或协作工具，没说明能否覆盖这次业务的专业场景。",
    }[case.scenario_type]


def _query_for(case: ProcurementReviewEvalCase, style: str) -> str:
    issue = _plain_language_issue(case)
    if style == "keyword":
        return (
            f"采购需求：{case.project.department}引入{case.project.title}。"
            f"供应商描述：{case.vendor.profile_summary}。风险线索：{issue} 请查找主制度依据。"
        )
    if style == "paraphrase":
        return (
            f"业务想在{case.project.department}买一个{case.project.category}类工具，目标是"
            f"{case.project.business_value}。{issue} 请说明采购下一步重点核对什么，并给制度依据。"
        )
    if style == "noisy":
        return (
            "背景比较散：上午刚做完演示，页面看着还行，材料没整理成正式包。"
            f"项目预算约{int(case.project.budget_amount)}，厂商暂记为{case.vendor.vendor_name}，"
            f"报价{int(case.vendor.quoted_amount)}。业务口头说：{issue} 最该查哪份制度？"
        )
    signals = [issue]
    if case.vendor.quoted_amount > case.project.budget_amount:
        signals.append("金额超过原预算，业务希望暂时不重走审批。")
    if case.vendor.handles_company_data:
        signals.append("以后可能接触客户、员工或经营记录。")
    if case.vendor.requires_system_integration:
        signals.append("需要开接口、账号或接入内部流程。")
    return f"请初筛项目：{case.project.title}。现场信息：{'；'.join(signals)} 请找最相关制度和证据片段。"


def _rank_metrics(returned: list[str], acceptable: tuple[str, ...]) -> tuple[float, float, float]:
    accepted = set(acceptable)
    hit1 = float(bool(returned) and returned[0] in accepted)
    hit5 = float(any(title in accepted for title in returned[:5]))
    mrr = next((1.0 / rank for rank, title in enumerate(returned, 1) if title in accepted), 0.0)
    return hit1, hit5, mrr


def _retrieve(container, db, *, pipeline: str, query: str, top_k: int):
    plan = {
        "task_mode": "procurement_fit_review",
        "query_variants": [],
        "source_type_hints": [],
        "document_hints": [],
        "domain_labels": ["hard_retrieval_ablation"],
    }
    if pipeline == "hybrid_rrf":
        return container.retrieval_service.retrieve(
            db,
            query=query,
            user_role="procurement",
            top_k=top_k,
            plan=plan,
        )

    service = container.retrieval_service
    variants = service.build_query_variants(query, plan)
    records = service._load_accessible_chunks(db, user_role="procurement")
    records = service._filter_accessible_chunks_for_task(
        records,
        task_mode="procurement_fit_review",
        document_hints=[],
    )
    candidates = service._bm25_retrieve(
        variants=variants,
        records=records,
        candidate_limit=max(top_k * 6, 12),
        source_type_hints=[],
        document_hints=[],
    )
    return _select_top_chunks(candidates, top_k=top_k), {"strategy": "bm25_only"}


def _average(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def _summarize(rows: list[dict[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for pipeline in PIPELINES:
        selected = [row for row in rows if row["pipeline"] == pipeline]
        by_style: dict[str, object] = {}
        for style in QUERY_STYLES:
            styled = [row for row in selected if row["query_style"] == style]
            by_style[style] = {
                metric: _average([float(row[metric]) for row in styled])
                for metric in ("hit@1", "hit@5", "mrr")
            }
        result[pipeline] = {
            "case_count": len(selected),
            **{
                metric: _average([float(row[metric]) for row in selected])
                for metric in ("hit@1", "hit@5", "mrr")
            },
            "average_latency_ms": round(
                sum(float(row["elapsed_ms"]) for row in selected) / max(len(selected), 1),
                2,
            ),
            "by_query_style": by_style,
            "failed_case_ids": [row["case_id"] for row in selected if float(row["hit@5"]) == 0.0],
        }
    return result


def _write_outputs(output_dir: Path, payload: dict[str, object], rows: list[dict[str, object]]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "retrieval_hard_result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (output_dir / "retrieval_hard_cases.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        "# Hard Retrieval Ablation",
        "",
        "This benchmark isolates retrieval from answer generation and uses four realistic query styles.",
        "Primary-document labels are fixed before running the pipelines.",
        "",
        "| Pipeline | Hit@1 | Hit@5 | MRR | Avg latency (ms) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for pipeline, metrics in payload["pipelines"].items():
        lines.append(
            f"| {pipeline} | {metrics['hit@1']:.1%} | {metrics['hit@5']:.1%} | "
            f"{metrics['mrr']:.4f} | {metrics['average_latency_ms']:.2f} |"
        )
    lines.extend(["", "## Query-style breakdown", ""])
    for pipeline, metrics in payload["pipelines"].items():
        lines.extend([f"### {pipeline}", "", "| Style | Hit@1 | Hit@5 | MRR |", "| --- | ---: | ---: | ---: |"])
        for style, style_metrics in metrics["by_query_style"].items():
            lines.append(
                f"| {style} | {style_metrics['hit@1']:.1%} | {style_metrics['hit@5']:.1%} | "
                f"{style_metrics['mrr']:.4f} |"
            )
        lines.append("")
    (output_dir / "retrieval_hard_summary.md").write_text("\n".join(lines), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a realistic BM25 vs hybrid retrieval ablation.")
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "artifacts" / "evaluation" / "retrieval_hard")
    parser.add_argument("--runtime-dir", type=Path, default=PROJECT_ROOT / ".runtime" / "retrieval_hard")
    parser.add_argument("--embedding-model", default="BAAI/bge-small-zh-v1.5")
    parser.add_argument("--embedding-device", default="cpu")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--max-cases", type=int, default=20)
    # Kept compatible with the shared container builder; this evaluation never calls an LLM.
    parser.add_argument("--api-base", default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--model", default="gpt-4o-mini")
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    parser.add_argument("--max-output-tokens", type=int, default=256)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.runtime_dir = args.runtime_dir.resolve()
    cases = select_stratified_cases(args.max_cases)
    _run_migrations(args.database_url)
    container = _build_container(args, use_real_model=False)
    documents = _ingest_procurement_docs(container)
    db = container.session_factory()
    rows: list[dict[str, object]] = []
    started = perf_counter()
    try:
        for pipeline in PIPELINES:
            for index, case in enumerate(cases):
                style = QUERY_STYLES[index % len(QUERY_STYLES)]
                query = _query_for(case, style)
                case_started = perf_counter()
                chunks, _debug = _retrieve(container, db, pipeline=pipeline, query=query, top_k=args.top_k)
                returned = list(dict.fromkeys(chunk.document_title for chunk in chunks))
                acceptable = PRIMARY_TITLES[case.scenario_type]
                hit1, hit5, mrr = _rank_metrics(returned, acceptable)
                rows.append(
                    {
                        "pipeline": pipeline,
                        "case_id": case.case_id,
                        "scenario_type": case.scenario_type,
                        "query_style": style,
                        "hit@1": hit1,
                        "hit@5": hit5,
                        "mrr": round(mrr, 4),
                        "elapsed_ms": round((perf_counter() - case_started) * 1000, 2),
                        "acceptable_titles": " | ".join(acceptable),
                        "returned_titles": " | ".join(returned),
                        "query": query,
                    }
                )
                print(
                    f"[retrieval-hard] pipeline={pipeline} case={index + 1}/{len(cases)} "
                    f"id={case.case_id} hit@5={hit5:.0f}",
                    flush=True,
                )
    finally:
        db.close()
        engine = container.session_factory.kw.get("bind")
        if engine is not None:
            engine.dispose()

    payload = {
        "benchmark_version": "procurement_hard_retrieval_v3",
        "case_count": len(cases),
        "scenario_breakdown": dict(Counter(case.scenario_type for case in cases)),
        "query_style_breakdown": dict(Counter(QUERY_STYLES[index % len(QUERY_STYLES)] for index in range(len(cases)))),
        "documents": documents,
        "embedding_model": args.embedding_model,
        "embedding_dimensions": 512,
        "label_policy": "two predeclared primary policy documents per scenario",
        "pipelines": _summarize(rows),
        "elapsed_seconds": round(perf_counter() - started, 2),
    }
    _write_outputs(args.output_dir.resolve(), payload, rows)
    print(json.dumps(payload["pipelines"], ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
