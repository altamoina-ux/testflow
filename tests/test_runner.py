"""调度器自测：隔离目录中真实执行内建 unit 套件，验证同步/后台执行与错误分支。"""

from __future__ import annotations

import dataclasses
import time

import pytest
import yaml

from testflow import config, runner
from testflow.db import Store
from testflow.runner import (
    BusyError,
    execute_run,
    run_suites_sync,
    submit_runs,
)
from testflow.utils import now_iso, resolve_project_path


def _store(tmp_path) -> Store:
    store = Store(tmp_path / "runner-test.db")
    store.init()
    return store


def test_sync_run_executes_unit_suite_and_builds_report(isolated_config, tmp_path):
    store = _store(tmp_path)
    run_ids = run_suites_sync(store, "unit")
    assert len(run_ids) == 1
    run = store.get_run(run_ids[0])
    assert run["status"] == "passed"
    assert run["suite"] == "unit" and run["suite_name"] == "单元测试" and run["category"] == "unit"
    assert run["trigger_type"] == "cli"
    assert run["total"] == 51 and run["passed"] == 51 and run["failed"] == 0 and run["errors"] == 0
    assert run["pass_rate"] == 100.0
    assert run["duration_ms"] > 0 and run["started_at"] and run["finished_at"]
    assert run["target_url"] is None

    cases = store.list_cases(run_ids[0])
    assert len(cases) == 51
    assert all(case["status"] == "passed" for case in cases)
    assert all(case["display_name"] != case["name"] for case in cases)
    assert any(case["display_name"] == "标题：去除首尾空白" for case in cases)

    run_dir = config.RUNS_DIR / run_ids[0]
    assert (run_dir / "junit.xml").is_file()
    log = run_dir / "pytest.log"
    assert log.is_file() and "passed" in log.read_text(encoding="utf-8", errors="replace")
    report = resolve_project_path(run["report_path"])
    assert report.is_file() and report.parent == config.REPORTS_DIR
    html = report.read_text(encoding="utf-8")
    assert run_ids[0] in html and "单元测试" in html and "标题：去除首尾空白" in html
    assert "自动化测试报告" in html


def test_submit_runs_executes_unit_suite_in_background_thread(isolated_config, tmp_path):
    store = _store(tmp_path)
    run_ids = submit_runs(store, "unit", trigger_type="web")
    assert len(run_ids) == 1
    run_id = run_ids[0]
    deadline = time.monotonic() + 120
    run = None
    while time.monotonic() < deadline:
        run = store.get_run(run_id)
        if run and run["status"] in ("passed", "failed", "error"):
            break
        time.sleep(0.2)
    assert run is not None and run["status"] == "passed", run
    assert run["trigger_type"] == "web"
    assert run["total"] == 51 and run["passed"] == 51
    assert (config.RUNS_DIR / run_id / "junit.xml").is_file()
    assert resolve_project_path(run["report_path"]).is_file()


def test_submit_rejects_active_run_and_unknown_suite(isolated_config, tmp_path):
    store = _store(tmp_path)
    store.create_run(
        {
            "id": "R-active",
            "suite": "unit",
            "suite_name": "单元测试",
            "status": "running",
            "created_at": now_iso(),
        }
    )
    with pytest.raises(BusyError, match="已有测试正在执行"):
        submit_runs(store, "api")
    with pytest.raises(ValueError, match="未知测试套件"):
        submit_runs(store, "ghost")
    assert [run["id"] for run in store.get_active_runs()] == ["R-active"]
    assert store.mark_interrupted() == 1
    assert store.get_active_runs() == []


def test_execute_run_handles_missing_id_and_unknown_suite(isolated_config, tmp_path):
    store = _store(tmp_path)
    assert execute_run("R-missing", store) is None
    store.create_run({"id": "R-ghost", "suite": "ghost", "suite_name": "幽灵套件", "created_at": now_iso()})
    result = execute_run("R-ghost", store)
    assert result["status"] == "error"
    assert "未知测试套件" in result["error_message"]
    assert result["finished_at"] is not None
    assert not (config.RUNS_DIR / "R-ghost").exists()


def test_execute_run_builds_perf_report_with_scenario_metrics(isolated_config, tmp_path, monkeypatch):
    """性能运行在写入终态前生成报告，且报告必须包含解析后的性能场景指标。"""
    scenarios = {
        "scenarios": [
            {
                "id": "tiny",
                "name": "微型场景",
                "warmup_seconds": 0.1,
                "duration_seconds": 0.4,
                "concurrency": 2,
                "steps": [{"name": "列表", "method": "GET", "path": "/api/tasks", "expect_status": [200]}],
            }
        ]
    }
    scenarios_path = tmp_path / "tiny-scenarios.yaml"
    scenarios_path.write_text(yaml.safe_dump(scenarios, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setitem(
        runner.SUITES, "perf", dataclasses.replace(runner.SUITES["perf"], path=str(scenarios_path))
    )
    store = _store(tmp_path)
    store.create_run(
        {
            "id": "R-perf-tiny",
            "suite": "perf",
            "suite_name": "性能测试",
            "category": "perf",
            "trigger_type": "cli",
            "status": "queued",
            "created_at": now_iso(),
        }
    )

    run = execute_run("R-perf-tiny", store)

    assert run is not None and run["status"] == "passed", run
    assert run["total"] == 1 and run["passed"] == 1 and run["pass_rate"] == 100.0
    assert run["metrics"]["kind"] == "perf"
    assert run["metrics"]["scenarios"][0]["id"] == "tiny"
    assert run["metrics"]["scenarios"][0]["metrics"]["total_requests"] > 0
    assert run["report_path"]
    report = resolve_project_path(run["report_path"]).read_text(encoding="utf-8")
    for needle in ("性能场景与 SLA 检查", "微型场景", "吞吐量 RPS", "请求步骤明细"):
        assert needle in report, f"性能报告缺少 {needle}"
