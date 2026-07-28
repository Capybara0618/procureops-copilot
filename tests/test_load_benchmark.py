from scripts.benchmark_api_load import summarize


def test_load_summary_reports_tail_latency_throughput_and_errors():
    payload = summarize(
        [
            {"ok": True, "status_code": 200, "latency_ms": 100.0},
            {"ok": True, "status_code": 200, "latency_ms": 200.0},
            {"ok": False, "status_code": 503, "latency_ms": 500.0},
        ],
        elapsed_seconds=1.5,
    )
    assert payload["success_rate"] == 0.6667
    assert payload["throughput_rps"] == 2.0
    assert payload["latency_p50_ms"] == 200.0
    assert payload["latency_p95_ms"] == 470.0
    assert payload["status_counts"] == {"200": 2, "503": 1}
