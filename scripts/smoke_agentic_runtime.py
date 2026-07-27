from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient

from app.core.config import build_settings
from app.main import create_app


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DIR = PROJECT_ROOT / ".runtime" / "agentic-model-smoke"


def _login(client: TestClient, username: str) -> dict[str, str]:
    response = client.post("/auth/login", json={"username": username, "password": username})
    response.raise_for_status()
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _upload_knowledge(client: TestClient, headers: dict[str, str]) -> None:
    documents = {
        "采购核心-供应商准入与数据安全.md": (
            "# 供应商准入与数据安全\n\n"
            "供应商必须提交主体信息、产品说明、联系人、安全能力说明和数据流说明。"
            "处理客户数据或接入内部系统时，必须完成安全评审；缺少安全材料时不得进入最终选商。\n"
        ),
        "采购核心-审批矩阵.md": (
            "# 采购审批矩阵\n\n超出已批准预算时，采购不得自行放行，应重新议价或提交更高层级审批。\n"
        ),
        "法务核心-合同红线.md": (
            "# 合同红线\n\n责任上限原则上不低于过去十二个月服务费。删除审计权或弱化安全事件通知时，必须升级法务复核。\n"
        ),
        "法务核心-标准合同模板.md": (
            "# 标准合同模板\n\n我方可在合理通知后开展安全审计。供应商应在确认安全事件后二十四小时内通知我方。\n"
        ),
    }
    for name, content in documents.items():
        response = client.post(
            "/knowledge/upload",
            headers=headers,
            files={"file": (name, content.encode("utf-8"), "text/markdown")},
            data={"allowed_roles": "employee,procurement,legal,admin", "tags": "agentic-model-smoke"},
        )
        response.raise_for_status()
        task_id = response.json()["task_id"]
        task = client.get(f"/knowledge/tasks/{task_id}", headers=headers)
        task.raise_for_status()
        if task.json()["status"] != "indexed":
            raise RuntimeError(f"knowledge indexing failed: {name}")


def _run_case(
    client: TestClient,
    *,
    headers: dict[str, str],
    admin_headers: dict[str, str],
    payload: dict[str, object],
) -> dict[str, object]:
    response = client.post("/chat/query", headers=headers, json=payload)
    response.raise_for_status()
    body = response.json()
    debug = body["debug_summary"]
    trace_response = client.get(f"/trace/{body['trace_id']}", headers=admin_headers)
    trace_response.raise_for_status()

    selection_sources: list[str] = []
    for step in trace_response.json()["steps"]:
        if step["node_name"] != "行动选择":
            continue
        parsed = json.loads(step["output_summary"])
        source = str(parsed.get("selection", {}).get("selection_source", ""))
        if source:
            selection_sources.append(source)
    evaluation_sources = [
        str(item.get("evaluation_debug", {}).get("evaluation_source", ""))
        for item in debug.get("observations", [])
        if item.get("evaluation_debug")
    ]
    result = {
        "task_mode": body["task_mode"],
        "trace_id": body["trace_id"],
        "next_action": body["next_action"],
        "confidence": body["confidence"],
        "citation_count": len(body["citations"]),
        "investigation_count": len(debug.get("investigation_plan", [])),
        "investigations": [item.get("question", "") for item in debug.get("investigation_plan", [])],
        "planning_source": debug.get("planning", {}).get("planning_source"),
        "selection_sources": selection_sources,
        "evaluation_sources": evaluation_sources,
        "generation_source": debug.get("generation", {}).get("generation_source"),
        "tool_names": [item.get("canonical_tool_name", "") for item in body.get("tool_calls", [])],
        "plan_revision_count": debug.get("plan_revision", {}).get("count", 0),
        "run_outcome": debug.get("run_outcome", {}),
    }
    if result["planning_source"] != "model":
        raise RuntimeError(f"planning fell back: {result}")
    if "model" not in selection_sources:
        raise RuntimeError(f"action selection fell back: {result}")
    if "model" not in evaluation_sources:
        raise RuntimeError(f"observation evaluation fell back: {result}")
    if result["generation_source"] != "model":
        raise RuntimeError(f"generation fell back: {result}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a real-model Agentic RAG smoke test.")
    parser.add_argument("--case", choices=("procurement", "legal", "both"), default="both")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not os.getenv("OPENAI_API_KEY") or not (os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE")):
        raise RuntimeError("OPENAI_API_KEY and OPENAI_BASE_URL/OPENAI_API_BASE are required")

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    database_path = RUNTIME_DIR / "smoke.sqlite3"
    database_path.unlink(missing_ok=True)
    settings = build_settings(
        database_url=f"sqlite:///{database_path.as_posix()}",
        storage_dir=str(RUNTIME_DIR / "uploads"),
        embedding_backend="stable_hash",
        embedding_model="",
        embedding_dimensions=64,
        reranker_enabled=False,
        reranker_prewarm=False,
        redis_url="",
        task_queue_mode="inline",
        demo_mode=True,
        openai_timeout_seconds=45,
        openai_max_retries=1,
        openai_max_concurrency=1,
        openai_max_output_tokens=1200,
    )
    app = create_app(settings)
    started = perf_counter()
    with TestClient(app) as client:
        admin_headers = _login(client, "admin")
        _upload_knowledge(client, admin_headers)
        cases: list[dict[str, object]] = []
        if args.case in {"procurement", "both"}:
            print("[agentic-smoke] running procurement case", flush=True)
            cases.append(
                _run_case(
                    client,
                    headers=_login(client, "procurement"),
                    admin_headers=admin_headers,
                    payload={
                        "query": "评估云协作供应商的数据接入风险，并指出当前证据缺口。",
                        "top_k": 4,
                        "task_mode": "procurement_fit_review",
                        "retrieval_context": {
                            "project": {
                                "name": "客户工单协作平台",
                                "category": "SaaS",
                                "data_scope": "客户工单与联系方式",
                            },
                            "supplier": {
                                "vendor_name": "CloudDesk",
                                "service_model": "SaaS",
                                "integration_description": "通过 API 接入内部系统",
                            },
                            "risk_signals": ["API 接入内部系统"],
                            "missing_materials": ["SOC 2 报告"],
                        },
                    },
                )
            )
        if args.case in {"legal", "both"}:
            print("[agentic-smoke] running legal case", flush=True)
            cases.append(
                _run_case(
                    client,
                    headers=_login(client, "legal"),
                    admin_headers=admin_headers,
                    payload={
                        "query": "核验责任上限修改是否突破合同红线。",
                        "top_k": 5,
                        "task_mode": "legal_contract_review",
                        "retrieval_context": {
                            "project": {"name": "客户工单协作平台"},
                            "clause_differences": [
                                "责任上限从十二个月服务费降低为三个月",
                            ],
                            "clause_descriptions": [
                                "对方版本明显降低赔偿责任",
                            ],
                            "contract_snippets": [
                                "供应商责任总额不超过最近三个月服务费",
                            ],
                        },
                    },
                )
            )
        runtime = app.state.container.agent_service.llm_client.runtime_info()
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "model": runtime["model"],
            "provider": runtime["provider"],
            "structured_output": runtime["structured_output"],
            "elapsed_seconds": round(perf_counter() - started, 2),
            "metrics": runtime["metrics"],
            "cases": cases,
        }
        serialized = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            output_path = args.output if args.output.is_absolute() else PROJECT_ROOT / args.output
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(serialized + "\n", encoding="utf-8")
        print(serialized)


if __name__ == "__main__":
    main()
