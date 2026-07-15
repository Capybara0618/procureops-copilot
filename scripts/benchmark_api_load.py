from __future__ import annotations

# ruff: noqa: E402 -- this script is runnable directly from the repository root.

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from time import perf_counter

import httpx


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.evaluation.statistics import percentile


DEFAULT_QUERIES = (
    "供应商准入前必须收集哪些基础材料？",
    "小额 SaaS 需要接入 SSO，是否仍可走快速路径？",
    "合同删除审计权并降低责任上限，应如何升级？",
    "试用已经处理真实客户数据，何时转正式采购？",
)


def _login(base_url: str, username: str, password: str, timeout: float) -> str:
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        response = client.post(
            f"{base_url.rstrip('/')}/auth/login",
            json={"username": username, "password": password},
        )
    response.raise_for_status()
    return str(response.json()["token"])


def _request(base_url: str, token: str, query: str, timeout: float) -> dict[str, object]:
    started = perf_counter()
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            response = client.post(
                f"{base_url.rstrip('/')}/chat/query",
                headers={"Authorization": f"Bearer {token}"},
                json={"query": query, "top_k": 5, "task_mode": "auto"},
            )
        elapsed_ms = (perf_counter() - started) * 1000
        return {"ok": response.is_success, "status_code": response.status_code, "latency_ms": elapsed_ms}
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "status_code": 0,
            "latency_ms": (perf_counter() - started) * 1000,
            "error": type(exc).__name__,
        }


def summarize(rows: list[dict[str, object]], *, elapsed_seconds: float) -> dict[str, object]:
    latencies = [float(row["latency_ms"]) for row in rows]
    successes = sum(bool(row["ok"]) for row in rows)
    return {
        "requests": len(rows),
        "successes": successes,
        "errors": len(rows) - successes,
        "success_rate": round(successes / max(len(rows), 1), 4),
        "throughput_rps": round(len(rows) / max(elapsed_seconds, 1e-9), 2),
        "latency_p50_ms": round(percentile(latencies, 0.5), 2),
        "latency_p95_ms": round(percentile(latencies, 0.95), 2),
        "latency_p99_ms": round(percentile(latencies, 0.99), 2),
        "elapsed_seconds": round(elapsed_seconds, 2),
        "status_counts": {
            str(code): sum(int(row["status_code"]) == code for row in rows)
            for code in sorted({int(row["status_code"]) for row in rows})
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a bounded concurrent load smoke test against /chat/query.")
    parser.add_argument("--base-url", default=os.getenv("API_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--token", default=os.getenv("PROCUREOPS_BENCH_TOKEN", ""))
    parser.add_argument("--username", default=os.getenv("PROCUREOPS_BENCH_USERNAME", "procurement"))
    parser.add_argument("--password", default=os.getenv("PROCUREOPS_BENCH_PASSWORD", ""))
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.requests < 1 or not 1 <= args.concurrency <= 32:
        parser.error("--requests must be positive and --concurrency must be between 1 and 32")
    token = args.token or _login(args.base_url, args.username, args.password, args.timeout)

    started = perf_counter()
    rows: list[dict[str, object]] = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        futures = [
            executor.submit(_request, args.base_url, token, DEFAULT_QUERIES[index % len(DEFAULT_QUERIES)], args.timeout)
            for index in range(args.requests)
        ]
        for future in as_completed(futures):
            rows.append(future.result())
    payload = summarize(rows, elapsed_seconds=perf_counter() - started)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    print(serialized)


if __name__ == "__main__":
    main()
