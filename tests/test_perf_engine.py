"""性能引擎真实链路自测：启动临时 TaskFlow 实例，跑一个很小的场景。"""

from __future__ import annotations

from pathlib import Path

import yaml

from testflow.perf import run_performance_suite
from testflow.runner import DemoServer

ROOT = Path(__file__).resolve().parent.parent


def test_performance_engine_runs_against_temporary_demo_system(tmp_path):
    document = {
        "scenarios": [
            {
                "id": "ok-list",
                "name": "读取任务列表",
                "duration_seconds": 0.5,
                "warmup_seconds": 0.2,
                "concurrency": 2,
                "request_timeout_seconds": 5,
                "steps": [
                    {"name": "列表", "method": "GET", "path": "/api/tasks", "expect_status": [200]}
                ],
            },
            {
                "id": "wrong-expect",
                "name": "错误期望验证",
                "duration_seconds": 0.4,
                "warmup_seconds": 0.15,
                "concurrency": 1,
                "steps": [
                    {"name": "列表", "method": "GET", "path": "/api/tasks", "expect_status": [201]}
                ],
            },
        ]
    }
    scenarios_path = tmp_path / "scenarios.yaml"
    scenarios_path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8")

    server = DemoServer(tmp_path / "sut.log", tmp_path / "sut.db")
    base_url = server.start()
    try:
        summaries = run_performance_suite(scenarios_path, base_url)
    finally:
        server.stop()

    assert [summary["id"] for summary in summaries] == ["ok-list", "wrong-expect"]
    ok, bad = summaries
    assert ok["passed"] is True and ok["error"] is None
    assert ok["base_url"] == base_url
    metrics = ok["metrics"]
    assert metrics["total_requests"] > 0
    assert metrics["failed_requests"] == 0 and metrics["error_rate_pct"] == 0.0
    assert metrics["success_requests"] == metrics["total_requests"]
    assert [check["key"] for check in ok["checks"]] == ["samples"]
    assert ok["checks"][0]["passed"] is True
    assert ok["steps"][0]["name"] == "列表" and ok["steps"][0]["failed"] == 0
    assert ok["timeseries"] and ok["timeseries"][0]["rps"] > 0

    assert bad["passed"] is False and bad["error"] is None
    bad_metrics = bad["metrics"]
    assert bad_metrics["total_requests"] > 0
    assert bad_metrics["success_requests"] == 0 and bad_metrics["failed_requests"] == bad_metrics["total_requests"]
    assert bad_metrics["error_rate_pct"] == 100.0
    assert bad["checks"][0]["key"] == "samples" and bad["checks"][0]["passed"] is False
    assert bad["steps"][0]["failed"] == bad["steps"][0]["total"]
    assert bad["errors"] and "HTTP 200，期望 201" in bad["errors"][0]["message"]
