"""测试智能体工具和 Web 对话入口。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from testflow.db import Store
from testflow.web.app import create_app


def test_agent_lists_systems_and_persists_task(tmp_path):
    store = Store(tmp_path / "agent.db")
    store.init()
    store.create_system({
        "id": "orders", "name": "订单系统", "base_url": "http://127.0.0.1:9000",
        "environment": "测试环境", "suite_dir": "suites/orders",
    })
    app = create_app(store=store, start_demo=False)
    with TestClient(app) as client:
        response = client.post("/api/agent/chat", json={"message": "列出系统"})
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "completed"
        assert "订单系统" in payload["message"]
        task = client.get(f"/api/agent/tasks/{payload['task_id']}")
        assert task.status_code == 200
        assert task.json()["status"] == "completed"


def test_agent_inspects_selected_system(tmp_path, monkeypatch):
    store = Store(tmp_path / "agent-probe.db")
    store.init()
    store.create_system({
        "id": "orders", "name": "订单系统", "base_url": "http://127.0.0.1:9000",
        "environment": "测试环境", "health_path": "/ready",
    })

    class Response:
        status_code = 200

    monkeypatch.setattr("testflow.agent.tools.httpx.get", lambda *args, **kwargs: Response())
    app = create_app(store=store, start_demo=False)
    with TestClient(app) as client:
        response = client.post("/api/agent/chat", json={
            "message": "检查连通性", "system_id": "orders",
        })
        assert response.status_code == 200
        assert "健康检查通过" in response.json()["message"]
        assert response.json()["result"]["url"] == "http://127.0.0.1:9000/ready"


def test_agent_page_and_capabilities(tmp_path):
    store = Store(tmp_path / "agent-page.db")
    store.init()
    app = create_app(store=store, start_demo=False)
    with TestClient(app) as client:
        page = client.get("/agent")
        assert page.status_code == 200
        for needle in ("测试智能体", "测试助手", "检查连通性", "生成测试模板", "运行接口测试"):
            assert needle in page.text
        assert 'id="target-system"' not in page.text
        assert 'id="agent-system"' in page.text and 'id="agent-account"' in page.text


def test_agent_analyzes_failed_run(tmp_path):
    store = Store(tmp_path / "agent-analysis.db")
    store.init()
    run_dir = tmp_path / "artifacts" / "runs" / "R-analysis"
    run_dir.mkdir(parents=True)
    (run_dir / "pytest.log").write_text("AssertionError: expected 200, got 500", encoding="utf-8")
    store.create_run({
        "id": "R-analysis", "suite": "api", "suite_name": "接口测试", "status": "failed",
        "created_at": "2026-01-01T00:00:00+00:00", "artifacts_dir": str(run_dir),
        "total": 2, "passed": 1, "failed": 1, "pass_rate": 50.0,
    })
    store.add_cases(store.get_run("R-analysis")["id"], [{
        "name": "test_order", "display_name": "订单查询", "status": "failed",
        "message": "AssertionError: expected 200, got 500", "duration_ms": 2,
    }])
    app = create_app(store=store, start_demo=False)
    with TestClient(app) as client:
        result = client.post("/api/agent/chat", json={"message": "分析失败原因"})
        assert result.status_code == 200
        assert "断言失败" in result.json()["message"]
        assert "订单查询" in result.json()["message"]
