"""平台核心自测：存储、JUnit 解析、图表数据、性能纯函数与独立报告。"""

from __future__ import annotations

import random
import re
from pathlib import Path

import pytest
import yaml

from testflow.charts import line_chart, perf_charts
from testflow.db import Store
from testflow.junit import JUnitCase, parse_junit, summarize_cases
from testflow.perf import (
    Sample,
    ScenarioError,
    _render,
    build_checks,
    load_scenarios,
    percentile,
    summarize_scenario,
    summaries_to_cases,
)
from testflow.reporting import build_report, status_label, trigger_label

ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------- store
def test_store_lifecycle_and_statistics(tmp_path):
    store = Store(tmp_path / "testflow.db")
    store.init()
    store.create_run(
        {"id": "R-a", "suite": "unit", "suite_name": "单元测试", "created_at": "2026-01-01T00:00:00+00:00"}
    )
    store.create_run(
        {
            "id": "R-b",
            "suite": "api",
            "suite_name": "接口测试",
            "status": "passed",
            "created_at": "2026-01-01T00:01:00+00:00",
            "total": 2,
            "passed": 1,
            "failed": 1,
            "pass_rate": 50.0,
            "duration_ms": 2000,
        }
    )
    store.create_run(
        {
            "id": "R-c",
            "suite": "api",
            "suite_name": "接口测试",
            "status": "failed",
            "created_at": "2026-01-01T00:02:00+00:00",
            "total": 1,
            "failed": 1,
            "pass_rate": 0.0,
            "duration_ms": 3000,
        }
    )
    store.update_run("R-b", metrics={"kind": "perf", "scenarios": [{"id": "s1"}]})
    store.add_cases(
        "R-b",
        [
            {"name": "a", "display_name": "甲", "status": "passed", "duration_ms": 1.5},
            JUnitCase(name="b", display_name="乙", classname="c", status="failed", duration_ms=2.5, message="坏了"),
        ],
    )

    run_b = store.get_run("R-b")
    assert run_b["metrics"] == {"kind": "perf", "scenarios": [{"id": "s1"}]}
    assert run_b["report_path"] is None
    cases = store.list_cases("R-b")
    assert [c["display_name"] for c in cases] == ["甲", "乙"]
    assert [c["status"] for c in cases] == ["passed", "failed"]
    assert cases[1]["message"] == "坏了"

    assert [r["id"] for r in store.list_runs(suite="api")] == ["R-c", "R-b"]
    assert [r["id"] for r in store.list_runs(status="passed")] == ["R-b"]
    assert [r["id"] for r in store.list_runs(limit=1)] == ["R-c"]
    latest = store.latest_runs_by_suite()
    assert latest["api"]["id"] == "R-c" and latest["unit"]["id"] == "R-a"
    assert [r["id"] for r in store.get_active_runs()] == ["R-a"]

    assert store.mark_interrupted() == 1
    interrupted = store.get_run("R-a")
    assert interrupted["status"] == "error"
    assert interrupted["error_message"] == "服务重启，执行被中断"
    assert interrupted["finished_at"] is not None
    assert store.get_active_runs() == []

    stats = store.overview_stats()
    assert stats["total_runs"] == 3
    assert stats["active"] == 0
    assert stats["recent_runs"] == 3
    assert stats["passed_cases"] == 1
    assert stats["executed_cases"] == 3
    assert stats["pass_rate"] == 33.3
    assert stats["avg_duration_ms"] == 2500
    assert stats["failed_runs"] == 2
    assert store.get_run("missing") is None
    assert store.list_cases("missing") == []


# --------------------------------------------------------------------- junit
JUNIT_XML = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="4">
  <testcase classname="test_a" name="test_alpha" file="test_a.py" time="0.25">
    <properties><property name="title" value="中文标题"/></properties>
  </testcase>
  <testcase classname="test_a" name="test_beta" file="test_a.py" time="0.10">
    <failure message="断言失败">详细堆栈</failure>
  </testcase>
  <testcase classname="test_a" name="test_gamma" file="test_a.py" time="0.02">
    <error message="运行错误">堆栈</error>
  </testcase>
  <testcase classname="test_a" name="test_delta" file="test_a.py" time="0.01">
    <skipped type="pytest.skip" message="跳过原因"/>
  </testcase>
</testsuite></testsuites>
"""


def test_junit_parser_reads_titles_messages_and_summary(tmp_path):
    path = tmp_path / "junit.xml"
    path.write_text(JUNIT_XML, encoding="utf-8")
    cases = parse_junit(path)
    assert len(cases) == 4
    assert cases[0].display_name == "中文标题"
    assert cases[0].name == "test_alpha" and cases[0].status == "passed"
    assert cases[0].duration_ms == 250.0
    assert cases[1].status == "failed" and "断言失败" in cases[1].message and "详细堆栈" in cases[1].message
    assert cases[2].status == "error" and "运行错误" in cases[2].message
    assert cases[3].status == "skipped" and "跳过原因" in cases[3].message
    assert cases[3].display_name == "test_delta"
    summary = summarize_cases(cases)
    assert summary == {
        "total": 4,
        "passed": 1,
        "failed": 1,
        "errors": 1,
        "skipped": 1,
        "pass_rate": 33.3,
    }
    assert summarize_cases([])["pass_rate"] == 0.0


# --------------------------------------------------------------------- charts
def test_line_chart_ceiling_and_empty_state():
    empty = line_chart([], unit="%")
    assert empty["has_data"] is False and empty["points"] == ""
    assert empty["dots"] == [] and empty["y_ticks"] == []

    chart = line_chart([100, 50, 100], ceiling=100, unit="%")
    assert chart["has_data"] is True
    assert [tick["label"] for tick in chart["y_ticks"]] == ["0", "50%", "100%"]
    assert chart["dots"][0]["y"] == 16.0
    assert chart["dots"][1]["y"] == 16.0 + 146 * 0.5
    assert chart["dots"][0]["value"] == 100.0
    assert chart["left"] == 46 and chart["right"] == 744
    assert len(chart["dots"]) == 3
    default = line_chart([100])
    assert default["y_ticks"][-1]["label"] == "120"
    assert default["dots"][0]["x"] == 395.0


def test_perf_charts_have_two_readable_charts():
    summaries = [
        {
            "id": "s1",
            "timeseries": [
                {"second": 0, "rps": 10, "p95_ms": 20.5},
                {"second": 1, "rps": 12, "p95_ms": 18.0},
            ],
        }
    ]
    charts = perf_charts(summaries)
    assert set(charts) == {"s1"}
    assert set(charts["s1"]) == {"rps", "p95"}
    assert charts["s1"]["rps"]["width"] == 560 and charts["s1"]["rps"]["height"] == 200
    assert charts["s1"]["rps"]["has_data"] is True
    assert charts["s1"]["rps"]["max_value"] == 12.0
    assert charts["s1"]["p95"]["max_value"] == 20.5
    assert perf_charts([]) == {}
    assert perf_charts([{"id": "s2", "timeseries": []}])["s2"]["rps"]["has_data"] is False


# ----------------------------------------------------------------------- perf
def test_request_template_placeholders_are_rendered():
    rng = random.Random(1)
    rendered = _render(
        {"title": "任务-{uuid:8}-{seq}-{rand_int:3-3}", "nested": ["{unknown}", "{uuid}", "{uuid:100}"]},
        rng,
    )
    assert re.fullmatch(r"任务-[0-9a-f]{8}-\d+-3", rendered["title"])
    assert rendered["nested"][0] == "{unknown}"
    assert re.fullmatch(r"[0-9a-f]{32}", rendered["nested"][1])
    assert re.fullmatch(r"[0-9a-f]{32}", rendered["nested"][2])
    assert _render(42, rng) == 42


def test_shipped_scenarios_are_valid():
    scenarios = load_scenarios(ROOT / "suites" / "performance" / "scenarios.yaml")
    assert [s["id"] for s in scenarios] == ["task-list-read", "task-write-mix"]
    assert all(s["steps"] and s["concurrency"] > 0 and s["duration_seconds"] > 0 for s in scenarios)
    assert scenarios[0]["thresholds"]["p95_ms"] == 500


def _valid_doc(**overrides):
    scenario = {
        "id": "s1",
        "duration_seconds": 1,
        "concurrency": 1,
        "steps": [{"method": "GET", "path": "/health"}],
    }
    scenario.update(overrides)
    return {"scenarios": [scenario]}


BAD_DOCUMENTS = [
    pytest.param({"scenarios": []}, id="empty-list"),
    pytest.param(
        {"scenarios": [_valid_doc()["scenarios"][0], _valid_doc()["scenarios"][0]]}, id="duplicate-id"
    ),
    pytest.param(_valid_doc(thresholds={"unknown": 1}), id="unknown-threshold"),
    pytest.param(_valid_doc(thresholds={"p95_ms": -1}), id="negative-threshold"),
    pytest.param(_valid_doc(concurrency=0), id="zero-concurrency"),
    pytest.param(_valid_doc(duration_seconds=0), id="zero-duration"),
    pytest.param(_valid_doc(steps=[]), id="no-steps"),
    pytest.param(_valid_doc(think_time_ms=[30, 10]), id="bad-think-time"),
    pytest.param(_valid_doc(steps=[{"method": "GET", "path": "/health", "weight": 0}]), id="zero-weight"),
]


@pytest.mark.parametrize("document", BAD_DOCUMENTS)
def test_load_scenarios_rejects_invalid_documents(tmp_path, document):
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with pytest.raises(ScenarioError):
        load_scenarios(path)


def test_load_scenarios_applies_defaults(tmp_path):
    path = tmp_path / "ok.yaml"
    path.write_text(yaml.safe_dump(_valid_doc(), allow_unicode=True), encoding="utf-8")
    scenario = load_scenarios(path)[0]
    assert scenario["name"] == "s1"
    assert scenario["description"] == ""
    assert scenario["warmup_seconds"] == 0
    assert scenario["request_timeout_seconds"] == 5
    assert scenario["think_time_ms"] == [0, 0]
    assert scenario["thresholds"] == {}
    assert scenario["steps"][0]["name"] == "GET /health"
    assert scenario["steps"][0]["weight"] == 1


def test_percentile_uses_nearest_rank():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert percentile(values, 50) == 3.0
    assert percentile(values, 95) == 5.0
    assert percentile(values, 100) == 5.0
    assert percentile([], 95) == 0.0
    with pytest.raises(ValueError):
        percentile(values, 0)
    with pytest.raises(ValueError):
        percentile(values, 101)


def test_build_checks_applies_thresholds():
    metrics = {
        "error_rate_pct": 2.5,
        "p95_ms": 620.0,
        "p99_ms": 800.0,
        "avg_ms": 100.0,
        "max_ms": 900.0,
        "rps": 9.5,
    }
    checks = build_checks(metrics, {"error_rate_pct": 1, "p95_ms": 500, "min_rps": 10}, success=100)
    by_key = {check["key"]: check for check in checks}
    assert list(by_key) == ["samples", "error_rate_pct", "p95_ms", "min_rps"]
    assert by_key["samples"]["passed"] is True and by_key["samples"]["actual"] == 100
    assert by_key["error_rate_pct"]["name"] == "错误率 ≤ 1%"
    assert by_key["error_rate_pct"]["passed"] is False
    assert by_key["p95_ms"]["actual"] == 620.0
    assert by_key["p95_ms"]["threshold"] == "≤ 500" and by_key["p95_ms"]["passed"] is False
    assert by_key["min_rps"]["threshold"] == "≥ 10" and by_key["min_rps"]["passed"] is False
    no_samples = build_checks(metrics, {}, success=0)
    assert len(no_samples) == 1 and no_samples[0]["passed"] is False


def _summary():
    scenario = {
        "id": "s1",
        "name": "只读基线",
        "description": "demo",
        "duration_seconds": 2,
        "concurrency": 2,
        "warmup_seconds": 0,
        "thresholds": {"error_rate_pct": 20, "p95_ms": 1000, "min_rps": 1},
        "steps": [{"name": "列表"}],
    }
    samples = [
        Sample(0, 10.0, True, "列表", 200),
        Sample(0, 20.0, True, "列表", 200),
        Sample(1, 30.0, False, "列表", 500, "HTTP 500，期望 200"),
    ]
    return summarize_scenario(scenario, samples, started_at="2026-01-01T00:00:00+00:00", finished_at="2026-01-01T00:00:02+00:00")


def test_summarize_scenario_builds_metrics_series_and_checks():
    summary = _summary()
    assert summary["passed"] is False
    metrics = summary["metrics"]
    assert metrics["total_requests"] == 3 and metrics["success_requests"] == 2
    assert metrics["failed_requests"] == 1 and metrics["error_rate_pct"] == 33.33
    assert metrics["rps"] == 1.5
    assert metrics["avg_ms"] == 20.0 and metrics["p50_ms"] == 20.0
    assert metrics["p95_ms"] == 30.0 and metrics["p99_ms"] == 30.0 and metrics["max_ms"] == 30.0
    assert len(summary["timeseries"]) == 2
    assert summary["timeseries"][0]["rps"] == 2 and summary["timeseries"][0]["p95_ms"] == 20.0
    assert summary["timeseries"][1]["error_rate_pct"] == 100.0
    assert summary["steps"][0]["name"] == "列表" and summary["steps"][0]["total"] == 3
    assert summary["steps"][0]["failed"] == 1
    assert summary["errors"] == [{"message": "HTTP 500，期望 200", "count": 1}]
    checks = {check["key"]: check for check in summary["checks"]}
    assert list(checks) == ["samples", "error_rate_pct", "p95_ms", "min_rps"]
    assert checks["samples"]["passed"] is True
    assert checks["error_rate_pct"]["passed"] is False
    assert checks["p95_ms"]["passed"] is True and checks["min_rps"]["passed"] is True

    empty = summarize_scenario(
        {"id": "s2", "duration_seconds": 1, "thresholds": {}}, [], started_at="a", finished_at="b"
    )
    assert empty["passed"] is False
    assert empty["metrics"]["total_requests"] == 0
    assert empty["metrics"]["error_rate_pct"] == 100.0
    assert empty["checks"][0]["key"] == "samples" and empty["checks"][0]["passed"] is False


def test_summaries_to_cases_maps_checks_to_unified_cases():
    summary = _summary()
    cases = summaries_to_cases([summary])
    assert len(cases) == 4
    failed = {case["name"]: case for case in cases}["s1::error_rate_pct"]
    assert failed["status"] == "failed"
    assert failed["display_name"] == "只读基线 · 错误率 ≤ 20%"
    assert failed["classname"] == "perf.s1"
    assert "实际值 33.33 %" in failed["message"] and "阈值 ≤ 20" in failed["message"]
    assert "场景错误" not in failed["message"]
    passed = {case["name"]: case for case in cases}["s1::p95_ms"]
    assert passed["status"] == "passed" and passed["message"] is None

    broken = dict(summary)
    broken["error"] = "ConnectError: boom"
    broken_case = {case["name"]: case for case in summaries_to_cases([broken])}["s1::error_rate_pct"]
    assert "场景错误：ConnectError: boom" in broken_case["message"]


# -------------------------------------------------------------------- report
def test_build_report_is_standalone_and_escapes_safely(tmp_path):
    run = {
        "id": "R20260101-000000-abcd",
        "suite": "unit",
        "suite_name": "单元测试",
        "category": "unit",
        "trigger_type": "cli",
        "status": "passed",
        "target_url": None,
        "created_at": "2026-01-01T00:00:00+00:00",
        "started_at": "2026-01-01T00:00:01+00:00",
        "finished_at": "2026-01-01T00:00:02+00:00",
        "duration_ms": 1234,
        "total": 1,
        "passed": 1,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
        "pass_rate": 100.0,
        "report_path": None,
        "artifacts_dir": None,
        "metrics_json": None,
        "error_message": None,
        "metrics": None,
        "artifacts": [{"name": "junit.xml", "size": 100}],
    }
    cases = [
        {
            "name": "test_x",
            "display_name": "展示标题：中文 <script>",
            "classname": "tests.test_x",
            "status": "passed",
            "duration_ms": 12.0,
            "message": None,
            "file": "x.py",
        }
    ]
    out = build_report(run, cases, tmp_path / "report.html")
    html = out.read_text(encoding="utf-8")
    assert run["id"] in html and "单元测试" in html and "自动化测试报告" in html
    assert "展示标题：中文 &lt;script&gt;" in html and "<script>" not in html
    assert "<style>" in html and '<link rel="stylesheet"' not in html and "<script" not in html
    assert 'rel="icon" href="data:image/svg+xml' in html
    assert "junit.xml" in html
    assert status_label("passed") == "通过" and status_label("unknown") == "unknown"
    assert trigger_label("web") == "控制台" and trigger_label("x") == "x"
