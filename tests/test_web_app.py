"""Web 控制台自测：页面渲染、运行 API、详情/报告/产物访问与安全边界。"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from testflow import __version__, config
from testflow.db import Store
from testflow.web.app import create_app, read_log_excerpt


@pytest.fixture()
def web(tmp_path):
    store = Store(tmp_path / "web-test.db")
    store.init()
    app = create_app(store=store, start_demo=False)
    with TestClient(app) as client:
        yield client, store, tmp_path


def test_empty_console_pages_and_static_assets(web):
    client, store, _ = web
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    for needle in ("质量总览", "还没有测试结果", "单元测试", "接口测试", "UI 自动化测试", "性能测试"):
        assert needle in dashboard.text, f"仪表盘缺少 {needle}"
    assert "TestFlow" in dashboard.text

    suites = client.get("/suites")
    assert suites.status_code == 200
    for needle in ("测试套件", "单元测试", "接口测试", "UI 自动化测试", "性能测试", "TaskFlow · 示例被测系统"):
        assert needle in suites.text, f"套件页缺少 {needle}"
    runs = client.get("/runs")
    assert runs.status_code == 200 and "还没有执行记录" in runs.text

    css = client.get("/static/console.css")
    assert css.status_code == 200 and "chart-grid" in css.text
    assert css.headers["content-type"].startswith("text/css")
    js = client.get("/static/console.js")
    assert js.status_code == 200 and "[data-run-suite]" in js.text

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "app": "TestFlow", "version": __version__}
    assert client.get("/api/active").json() == []
    assert store.list_runs() == []


def test_run_api_validation_and_busy_protection(web):
    client, store, _ = web
    invalid = client.post("/api/runs", json={"suite": "ghost"})
    assert invalid.status_code == 422
    assert "未知测试套件：ghost" in invalid.json()["detail"]
    assert client.post("/api/runs", json={}).status_code == 422
    assert client.post("/api/runs", json={"suite": ""}).status_code == 422

    store.create_run(
        {
            "id": "R-busy",
            "suite": "unit",
            "suite_name": "单元测试",
            "status": "running",
            "created_at": "2026-01-01T00:00:00+00:00",
        }
    )
    busy = client.post("/api/runs", json={"suite": "api"})
    assert busy.status_code == 409
    assert "已有测试正在执行" in busy.json()["detail"]
    assert client.get("/api/active").json() == [
        {"id": "R-busy", "suite": "unit", "suite_name": "单元测试", "status": "running"}
    ]


def test_suites_follow_selected_system_and_account(web, monkeypatch):
    client, store, tmp_path = web
    (tmp_path / "order-tests" / "api").mkdir(parents=True)
    (tmp_path / "stock-tests" / "ui").mkdir(parents=True)
    for key, name in (("order", "订单系统"), ("stock", "库存系统")):
        store.create_system({
            "id": key, "name": name, "base_url": "http://127.0.0.1:9000",
            "environment": "联调环境", "suite_dir": str(tmp_path / f"{key}-tests"),
        })
    for account_id, system_id in (("buyer", "order"), ("reviewer", "order"), ("clerk", "stock")):
        store.create_test_account({
            "id": account_id, "system_id": system_id, "name": account_id, "username": account_id,
        })
    for index, (run_id, system_id, account_id) in enumerate((
        ("order-buyer-run", "order", "buyer"),
        ("order-reviewer-run", "order", "reviewer"),
        ("stock-run", "stock", "clerk"),
        ("demo-run", None, None),
    )):
        store.create_run({
            "id": run_id, "suite": "api", "suite_name": "接口测试", "status": "passed",
            "system_id": system_id, "erp_account_id": account_id,
            "created_at": f"2026-01-01T00:00:0{index}+00:00",
        })

    orders = client.get("/suites", params={"system_id": "order", "account_id": "buyer"})
    assert orders.status_code == 200
    assert "order-tests/api" in orders.text and "本次测试账号" in orders.text
    assert 'href="/runs/order-buyer-run"' in orders.text
    assert 'href="/runs/order-reviewer-run"' not in orders.text
    assert 'href="/runs/stock-run"' not in orders.text
    assert 'href="/runs/demo-run"' not in orders.text
    assert 'data-run-suite="ui" disabled' in orders.text
    stock = client.get("/suites", params={"system_id": "stock", "account_id": "clerk"})
    assert "stock-tests/ui" in stock.text and "order-tests/api" not in stock.text
    assert 'href="/runs/stock-run"' in stock.text
    assert 'href="/runs/demo-run"' in client.get("/suites").text

    missing = client.post("/api/runs", json={"suite": "ui", "system_id": "order"})
    assert missing.status_code == 422
    monkeypatch.setattr("testflow.runner._run_worker", lambda *_: None)
    batches = client.post("/api/runs", json={"suite": "all", "account_id": "buyer"})
    assert batches.status_code == 200
    [run_id] = batches.json()["run_ids"]
    run = store.get_run(run_id)
    assert (run["suite"], run["system_id"], run["erp_account_id"]) == ("api", "order", "buyer")


def test_accounts_page_matches_system_and_account_filters(web):
    client, store, _ = web
    for system_id in ("orders", "inventory", "empty"):
        store.create_system({"id": system_id, "name": system_id, "base_url": "http://127.0.0.1:9000"})
    for account_id, system_id in (
        ("buyer", "orders"), ("reviewer", "orders"), ("clerk", "inventory"), ("shared", None),
    ):
        store.create_test_account({
            "id": account_id, "system_id": system_id, "name": account_id, "username": account_id,
        })

    all_accounts = client.get("/accounts")
    assert all_accounts.text.count("data-test-account-card=") == 4
    assert "所有被测系统" in all_accounts.text
    orders = client.get("/accounts", params={"system_id": "orders"})
    assert orders.text.count("data-test-account-card=") == 2
    assert 'data-test-account-card="buyer"' in orders.text
    assert 'data-test-account-card="reviewer"' in orders.text
    assert 'value="orders" selected' in orders.text.split('id="account-system"', 1)[1]
    assert 'value="shared" data-system-id="" hidden disabled' in orders.text
    buyer = client.get("/accounts", params={"account_id": "buyer"})
    assert buyer.text.count("data-test-account-card=") == 1
    assert 'class="system-card is-selected" data-test-account-card="buyer"' in buyer.text
    assert 'value="orders" selected' in buyer.text.split('id="account-system"', 1)[1]
    empty = client.get("/accounts", params={"system_id": "empty"})
    assert "当前系统还没有测试账号" in empty.text
    assert "data-test-account-card=" not in empty.text


def test_unknown_routes_render_json_or_html_404(web):
    client, store, _ = web
    assert client.get("/api/missing").status_code == 404
    assert client.get("/api/missing").json() == {"detail": "Not Found"}
    missing_run = client.get("/api/runs/nope")
    assert missing_run.status_code == 404 and "执行记录不存在" in missing_run.json()["detail"]
    html = client.get("/runs/nope", headers={"accept": "text/html"})
    assert html.status_code == 404 and "页面走丢了" in html.text and "没有找到这个页面" in html.text
    assert client.get("/definitely-not-here").status_code == 404
    assert client.get("/runs/nope").status_code == 404


def test_run_detail_report_artifacts_and_path_traversal(web):
    client, store, tmp_path = web
    run_id = "R-demo-0001"
    artifact_root = tmp_path / "artifacts"
    run_dir = artifact_root / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "notes.txt").write_text("产物内容", encoding="utf-8")
    (run_dir / "secret.db").write_text("db content", encoding="utf-8")
    (run_dir / "tmp").mkdir()
    (run_dir / "tmp" / "ignored.txt").write_text("ignored", encoding="utf-8")
    (run_dir / "pytest.log").write_text("日志第一行\n日志最后一行", encoding="utf-8")
    (run_dir / "error.log").write_text("ERROR LOG", encoding="utf-8")
    report_file = artifact_root / "reports" / f"{run_id}.html"
    report_file.parent.mkdir(parents=True)
    report_file.write_text("<!DOCTYPE html><html><body>独立报告正文</body></html>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP-SECRET", encoding="utf-8")

    store.create_run(
        {
            "id": run_id,
            "suite": "unit",
            "suite_name": "单元测试",
            "category": "unit",
            "trigger_type": "web",
            "status": "passed",
            "created_at": "2026-01-01T00:00:00+00:00",
            "started_at": "2026-01-01T00:00:01+00:00",
            "finished_at": "2026-01-01T00:00:02+00:00",
            "duration_ms": 1234,
            "total": 1,
            "passed": 1,
            "pass_rate": 100.0,
            "report_path": str(report_file),
            "artifacts_dir": str(run_dir),
        }
    )
    store.add_cases(
        run_id,
        [
            {
                "name": "test_demo",
                "display_name": "中文用例标题",
                "classname": "suite.unit",
                "status": "passed",
                "duration_ms": 1.2,
            }
        ],
    )

    page = client.get(f"/runs/{run_id}")
    assert page.status_code == 200
    for needle in (run_id, "中文用例标题", "notes.txt", "日志最后一行"):
        if needle == "junit.xml":
            assert needle not in page.text
        else:
            assert needle in page.text, f"详情页缺少 {needle}"
    assert "junit.xml" not in page.text
    assert "ignored.txt" not in page.text and "secret.db" not in page.text and "ERROR LOG" not in page.text

    api_run = client.get(f"/api/runs/{run_id}")
    assert api_run.status_code == 200
    payload = api_run.json()
    assert payload["id"] == run_id and payload["suite"] == "unit" and payload["status"] == "passed"
    assert payload["total"] == 1 and payload["passed"] == 1 and payload["pass_rate"] == 100.0
    assert payload["duration_ms"] == 1234 and payload["failed"] == 0

    report = client.get(f"/runs/{run_id}/report")
    assert report.status_code == 200 and report.text == report_file.read_text(encoding="utf-8")
    assert report.headers["content-type"].startswith("text/html")
    assert report.headers.get("cache-control") == "no-store"

    artifact = client.get(f"/runs/{run_id}/artifacts/notes.txt")
    assert artifact.status_code == 200 and artifact.text == "产物内容"
    assert client.get(f"/runs/{run_id}/artifacts/tmp/ignored.txt").status_code == 200
    assert client.get(f"/runs/{run_id}/artifacts/missing.txt").status_code == 404
    for traversal in (
        f"/runs/{run_id}/artifacts/..%2F..%2F..%2Fsecret.txt",
        f"/runs/{run_id}/artifacts/..%5C..%5C..%5Csecret.txt",
    ):
        response = client.get(traversal)
        assert response.status_code == 404, (traversal, response.status_code)
        assert "TOP-SECRET" not in response.text

    store.create_run(
        {
            "id": "R-no-report",
            "suite": "unit",
            "suite_name": "单元测试",
            "status": "passed",
            "created_at": "2026-01-01T00:00:00+00:00",
        }
    )
    no_report = client.get("/runs/R-no-report/report")
    assert no_report.status_code == 404 and "HTML 报告尚未生成" in no_report.json()["detail"]
    no_artifacts = client.get("/runs/R-no-report")
    assert no_artifacts.status_code == 200 and "此次执行尚未生成产物" in no_artifacts.text


def test_read_log_excerpt_prefers_pytest_log_and_truncates(tmp_path):
    assert read_log_excerpt(tmp_path) == (None, "")
    (tmp_path / "error.log").write_text("boom", encoding="utf-8")
    assert read_log_excerpt(tmp_path) == ("error.log", "boom")
    (tmp_path / "pytest.log").write_text("  pytest-line\n", encoding="utf-8")
    assert read_log_excerpt(tmp_path) == ("pytest.log", "pytest-line")
    (tmp_path / "pytest.log").write_text("x" * 100, encoding="utf-8")
    name, text = read_log_excerpt(tmp_path, limit=20)
    assert name == "pytest.log" and "仅显示末尾 20 个字符" in text and text.endswith("x" * 20)
    (tmp_path / "pytest.log").write_text("   \n", encoding="utf-8")
    assert read_log_excerpt(tmp_path) == ("error.log", "boom")


def test_post_run_executes_unit_in_background_and_serves_report(isolated_config, tmp_path):
    store = Store(tmp_path / "api-test.db")
    store.init()
    app = create_app(store=store, start_demo=False)
    with TestClient(app) as client:
        response = client.post("/api/runs", json={"suite": "unit"})
        assert response.status_code == 200
        payload = response.json()
        run_id = payload["run_ids"][0]
        assert payload["run_ids"] == [run_id]
        assert payload["redirect"] == f"/runs/{run_id}"

        deadline = time.monotonic() + 120
        data: dict = {}
        while time.monotonic() < deadline:
            polled = client.get(f"/api/runs/{run_id}")
            assert polled.status_code == 200
            data = polled.json()
            if data.get("status") in ("passed", "failed", "error"):
                break
            time.sleep(0.25)
        assert data.get("status") == "passed", data
        assert data["suite"] == "unit" and data["total"] == 51 and data["passed"] == 51
        assert data["pass_rate"] == 100.0

        page = client.get(payload["redirect"])
        assert page.status_code == 200
        assert "单元测试" in page.text and "标题：去除首尾空白" in page.text
        report = client.get(f"/runs/{run_id}/report")
        assert report.status_code == 200 and "自动化测试报告" in report.text
        assert (config.RUNS_DIR / run_id / "junit.xml").is_file()
