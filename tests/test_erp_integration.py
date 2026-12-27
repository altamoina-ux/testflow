"""ERP 真实系统只读套件接入自测：注册表、配置、失败分支与页面呈现（不访问真实目标）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from testflow import config, runner
from testflow.db import Store
from testflow.runner import create_queued_run, execute_run
from testflow.suites import SUITES, SUITE_KEYS
from testflow.utils import resolve_project_path
from testflow.web.app import create_app


def test_erp_is_registered_as_external_and_excluded_from_all():
    suite = SUITES["erp"]
    assert suite.external is True and suite.requires_sut is False
    assert suite.category == "erp" and suite.key == "erp"
    assert suite.path == "suites/erp"
    assert suite.name == "ERP 只读测试"
    assert SUITE_KEYS == ("unit", "api", "ui", "perf")
    assert list(SUITE_KEYS) == [key for key, item in SUITES.items() if not item.external]
    suite_dir = Path(suite.path)
    assert (suite_dir / "test_api_readonly.py").is_file()
    assert (suite_dir / "test_ui_readonly.py").is_file()
    assert (suite_dir / "conftest.py").is_file()


def test_cli_accepts_erp_and_all():
    from testflow.cli import build_parser

    parser = build_parser()
    assert parser.parse_args(["run", "erp"]).suite == "erp"
    assert parser.parse_args(["run", "all"]).suite == "all"
    for key in SUITE_KEYS:
        assert parser.parse_args(["run", key]).suite == key
    with pytest.raises(SystemExit):
        parser.parse_args(["run", "ghost"])


def test_erp_settings_are_read_dynamically_and_password_is_required(monkeypatch):
    for name in ("ERP_BASE_URL", "ERP_USERNAME", "ERP_PASSWORD", "ERP_ROLE_ID", "ERP_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    current = config.erp_settings()
    assert current["base_url"] == "http://172.18.20.158"
    assert current["username"] == "admin"
    assert current["password"] == ""
    assert current["role_id"] == "1"
    assert current["timeout"] == 20.0
    assert config.erp_missing_settings() == ["ERP_PASSWORD"]

    monkeypatch.setenv("ERP_PASSWORD", "ephemeral-test-secret")
    monkeypatch.setenv("ERP_BASE_URL", " http://erp.example.test/ ")
    monkeypatch.setenv("ERP_USERNAME", " tester ")
    monkeypatch.setenv("ERP_ROLE_ID", " 7 ")
    monkeypatch.setenv("ERP_TIMEOUT", "5.5")
    current = config.erp_settings()
    assert current["base_url"] == "http://erp.example.test"
    assert current["username"] == "tester"
    assert current["password"] == "ephemeral-test-secret"
    assert current["role_id"] == "7"
    assert current["timeout"] == 5.5
    assert config.erp_missing_settings() == []

    monkeypatch.setenv("ERP_TIMEOUT", "not-a-number")
    assert config.erp_settings()["timeout"] == 20.0


def test_all_expands_to_four_builtin_suites_only(isolated_config, tmp_path, monkeypatch):
    store = Store(tmp_path / "expand.db")
    store.init()
    created: list[str] = []
    executed: list[str] = []

    def fake_create(_store, key, trigger_type):
        created.append(key)
        return f"R-{key}"

    def fake_execute(run_id, _store=None):
        executed.append(run_id)

    monkeypatch.setattr(runner, "create_queued_run", fake_create)
    monkeypatch.setattr(runner, "execute_run", fake_execute)
    run_ids = runner.run_suites_sync(store, "all", trigger_type="cli")
    assert run_ids == ["R-unit", "R-api", "R-ui", "R-perf"]
    assert created == ["unit", "api", "ui", "perf"]
    assert executed == run_ids
    assert "erp" not in created


def test_erp_run_without_password_fails_fast_with_actionable_message(
    isolated_config, tmp_path, monkeypatch
):
    for name in ("ERP_PASSWORD", "ERP_USERNAME", "ERP_BASE_URL", "ERP_ROLE_ID"):
        monkeypatch.delenv(name, raising=False)
    store = Store(tmp_path / "erp-missing.db")
    store.init()
    run_id = create_queued_run(store, "erp", "cli")
    run = execute_run(run_id, store)

    assert run is not None and run["status"] == "error"
    assert run["suite"] == "erp" and run["category"] == "erp" and run["trigger_type"] == "cli"
    assert run["target_url"] == "http://172.18.20.158"
    assert run["total"] == 0 and run["passed"] == 0
    assert "ERP 只读测试未配置" in run["error_message"]
    assert "ERP_PASSWORD" in run["error_message"]
    run_dir = config.RUNS_DIR / run_id
    error_log = run_dir / "error.log"
    assert error_log.is_file() and "RuntimeError" in error_log.read_text(encoding="utf-8")
    assert not (run_dir / "junit.xml").exists(), "缺少凭据时不应启动 pytest"
    report = resolve_project_path(run["report_path"]).read_text(encoding="utf-8")
    assert "ERP 只读测试" in report and "ERP_PASSWORD" in report


def test_erp_run_reports_unreachable_target_before_running_tests(
    isolated_config, tmp_path, monkeypatch
):
    monkeypatch.setenv("ERP_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ERP_PASSWORD", "ephemeral-test-secret")
    monkeypatch.setenv("ERP_USERNAME", "admin")
    calls: list[tuple[str, float]] = []

    def unreachable(base_url: str, timeout: float = 6.0) -> bool:
        calls.append((base_url, timeout))
        return False

    monkeypatch.setattr(runner, "_wait_reachable", unreachable)
    store = Store(tmp_path / "erp-unreachable.db")
    store.init()
    run_id = create_queued_run(store, "erp", "cli")
    run = execute_run(run_id, store)

    assert calls == [("http://127.0.0.1:9", 6.0)]
    assert run is not None and run["status"] == "error"
    assert run["target_url"] == "http://127.0.0.1:9"
    assert "ERP 目标不可达" in run["error_message"]
    assert "http://127.0.0.1:9" in run["error_message"]
    assert not (config.RUNS_DIR / run_id / "junit.xml").exists()
    assert "ephemeral-test-secret" not in (config.RUNS_DIR / run_id / "error.log").read_text(
        encoding="utf-8"
    )


def test_console_uses_generic_accounts_without_exposing_password(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTFLOW_ACCOUNT_PASSWORD", "ephemeral-test-secret-xyz")
    store = Store(tmp_path / "web-erp.db")
    store.init()
    app = create_app(store=store, start_demo=False)
    with TestClient(app) as client:
        dashboard = client.get("/")
        assert dashboard.status_code == 200
        assert "ERP 测试账号" not in dashboard.text
        suites = client.get("/suites")
        assert suites.status_code == 200
        for name in ("单元测试", "接口测试", "UI 自动化测试", "性能测试"):
            assert name in suites.text
        assert "ERP 只读测试" not in suites.text
        assert client.get("/erp-accounts", follow_redirects=False).headers["location"] == "/accounts"

        systems = []
        for name in ("订单系统", "库存系统"):
            target = client.post("/api/systems", json={
                "name": name, "base_url": "http://127.0.0.1:9000",
            })
            assert target.status_code == 200
            systems.append(target.json()["id"])

        response = client.post("/api/accounts", json={
            "name": "采购测试账号",
            "username": "buyer-test",
            "role_id": "4",
            "password_env_var": "TESTFLOW_ACCOUNT_PASSWORD",
            "system_id": systems[0],
        })
        assert response.status_code == 200
        assert response.json()["password_ready"] is True
        assert response.json()["system_id"] == systems[0]
        mismatch = client.post("/api/runs", json={
            "suite": "api", "system_id": systems[1], "account_id": response.json()["id"],
        })
        assert mismatch.status_code == 422
        assert "不匹配" in mismatch.json()["detail"]
        assert store.list_runs() == []
        assert "password_encrypted" not in response.json()
        assert "ephemeral-test-secret-xyz" not in str(response.json())
        assert "测试账号（可选）" in client.get("/").text
        accounts_page = client.get("/accounts")
        assert accounts_page.status_code == 200
        assert "测试账号" in accounts_page.text and "采购测试账号" in accounts_page.text
        assert "ephemeral-test-secret-xyz" not in accounts_page.text
        account_id = response.json()["id"]
        disabled = client.post(f"/api/accounts/{account_id}/status", json={"enabled": False})
        assert disabled.status_code == 200 and disabled.json()["enabled"] == 0
        assert all(row["id"] != account_id for row in client.get("/api/accounts").json() if row["enabled"])
        enabled = client.post(f"/api/accounts/{account_id}/status", json={"enabled": True})
        assert enabled.status_code == 200 and enabled.json()["enabled"] == 1


def test_system_configuration_can_be_edited_and_probed(tmp_path, monkeypatch):
    store = Store(tmp_path / "systems.db")
    store.init()
    app = create_app(store=store, start_demo=False)
    with TestClient(app) as client:
        created = client.post("/api/systems", json={
            "name": "订单系统", "base_url": "http://127.0.0.1:9000",
            "environment": "测试环境", "health_path": "healthz",
        })
        assert created.status_code == 200
        system_id = created.json()["id"]
        edited = client.put(f"/api/systems/{system_id}", json={
            "name": "订单中心", "base_url": "http://127.0.0.1:9001/",
            "environment": "预发布", "health_path": "/ready",
        })
        assert edited.status_code == 200
        assert edited.json()["base_url"] == "http://127.0.0.1:9001"
        assert edited.json()["health_path"] == "/ready"

        calls = []

        class Response:
            status_code = 200

        def reachable(url, **kwargs):
            calls.append((url, kwargs))
            return Response()

        monkeypatch.setattr("testflow.web.app.httpx.get", reachable)
        checked = client.post(f"/api/systems/{system_id}/probe")
        assert checked.status_code == 200
        assert checked.json() == {
            "ok": True, "url": "http://127.0.0.1:9001/ready",
            "status_code": 200, "message": "健康检查通过",
        }
        assert calls == [("http://127.0.0.1:9001/ready", {
            "timeout": 5.0, "trust_env": False, "follow_redirects": True,
        })]

        page = client.get("/systems")
        assert "检查连通性" in page.text and "选择并测试" in page.text
        assert "生成 / 补全 API、UI、性能模板" in page.text
