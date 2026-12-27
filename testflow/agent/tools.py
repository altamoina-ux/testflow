"""智能体可调用的测试平台工具。"""

from __future__ import annotations

import httpx
from pathlib import Path
from typing import Any

from .. import config
from ..db import Store
from ..runner import submit_runs, suite_for_system
from ..scaffolds import create_scaffold
from ..suites import SUITES, SUITE_KEYS
from ..utils import resolve_project_path, store_path


class AgentTools:
    def __init__(self, store: Store):
        self.store = store

    def list_systems(self) -> list[dict[str, Any]]:
        return [
            {
                "id": item["id"],
                "name": item["name"],
                "environment": item["environment"],
                "base_url": item["base_url"],
                "enabled": bool(item["enabled"]),
                "suite_dir": item.get("suite_dir"),
            }
            for item in self.store.list_systems(enabled_only=True)
        ]

    def list_accounts(self, system_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.store.list_test_accounts(enabled_only=True)
        return [
            {
                "id": item["id"],
                "name": item["name"],
                "username": item["username"],
                "system_id": item.get("system_id"),
                "password_ready": bool(item.get("password_encrypted")),
            }
            for item in rows
            if not system_id or not item.get("system_id") or item.get("system_id") == system_id
        ]

    def inspect_system(self, system_id: str) -> dict[str, Any]:
        system = self.store.get_system(system_id)
        if system is None:
            raise ValueError("被测系统配置不存在")
        endpoint = system["base_url"].rstrip("/") + "/" + str(system["health_path"] or "/health").lstrip("/")
        try:
            response = httpx.get(endpoint, timeout=5.0, trust_env=False, follow_redirects=True)
            ok = response.status_code == 200
            return {
                "ok": ok,
                "system": system["name"],
                "environment": system["environment"],
                "url": endpoint,
                "status_code": response.status_code,
                "message": "健康检查通过" if ok else f"健康检查返回 HTTP {response.status_code}",
            }
        except httpx.HTTPError as exc:
            return {
                "ok": False,
                "system": system["name"],
                "environment": system["environment"],
                "url": endpoint,
                "status_code": None,
                "message": f"连接失败：{type(exc).__name__}",
            }

    def suite_entries(self, system_id: str) -> list[dict[str, Any]]:
        system = self.store.get_system(system_id)
        if system is None:
            raise ValueError("被测系统配置不存在")
        entries: list[dict[str, Any]] = []
        for key in SUITE_KEYS:
            suite = suite_for_system(SUITES[key], system)
            entries.append({
                "key": key,
                "name": SUITES[key].name,
                "configured": suite is not None,
                "path": store_path(resolve_project_path(suite.path)) if suite else None,
            })
        return entries

    def generate_scaffold(self, system_id: str) -> dict[str, Any]:
        system = self.store.get_system(system_id)
        if system is None:
            raise ValueError("被测系统配置不存在")
        root, created = create_scaffold(system_id, system["name"], system.get("health_path") or "/health")
        relative = root.relative_to(config.PROJECT_ROOT).as_posix()
        if system.get("suite_dir") != relative:
            self.store.update_system(system_id, suite_dir=relative)
        return {"suite_dir": relative, "created": created, "system": system["name"]}

    def run_suite(self, suite: str, system_id: str | None, account_id: str | None) -> dict[str, Any]:
        run_ids = submit_runs(
            self.store, suite, trigger_type="agent", system_id=system_id, erp_account_id=account_id
        )
        return {"suite": suite, "run_ids": run_ids, "redirect": f"/runs/{run_ids[0]}" if len(run_ids) == 1 else "/runs"}

    def recent_results(self, system_id: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
        rows = self.store.list_runs(limit=100)
        if system_id:
            rows = [row for row in rows if row.get("system_id") == system_id]
        return [
            {
                "id": row["id"], "suite": row["suite_name"], "status": row["status"],
                "passed": row["passed"], "total": row["total"],
                "pass_rate": row["pass_rate"], "error": row.get("error_message"),
            }
            for row in rows[:limit]
        ]

    def analyze_run(self, run_id: str | None = None, system_id: str | None = None) -> dict[str, Any]:
        runs = self.store.list_runs(limit=100, status=None)
        if system_id:
            runs = [row for row in runs if row.get("system_id") == system_id]
        run = self.store.get_run(run_id) if run_id else next(
            (row for row in runs if row["status"] in ("failed", "error")), None
        )
        if run is None:
            return {"found": False, "message": "没有找到失败或错误的运行记录。"}
        cases = self.store.list_cases(run["id"])
        failed = [case for case in cases if case.get("status") in ("failed", "error")]
        run_dir = resolve_project_path(run["artifacts_dir"]) if run.get("artifacts_dir") else config.RUNS_DIR / run["id"]
        log_text = ""
        for name in ("error.log", "pytest.log"):
            path = run_dir / name
            if path.is_file():
                log_text = path.read_text(encoding="utf-8", errors="replace")[-3000:]
                break
        combined = " ".join(
            [str(run.get("error_message") or ""), log_text]
            + [str(case.get("message") or "") for case in failed]
        ).casefold()
        if "timeout" in combined or "超时" in combined:
            category, suggestion = "超时", "检查目标系统响应时间、网络连通性和测试超时设置。"
        elif "connection" in combined or "连接" in combined or "connecterror" in combined:
            category, suggestion = "连接失败", "先检查目标地址和健康检查接口，再确认目标系统是否允许当前机器访问。"
        elif "assert" in combined or "断言" in combined or "expected" in combined:
            category, suggestion = "断言失败", "查看失败用例的实际响应和预期值，确认接口或页面契约是否发生变化。"
        elif "performance" in combined or "p95" in combined or "延迟" in combined:
            category, suggestion = "性能阈值", "比较最近多次运行的延迟和错误率，再决定调整系统或性能基线。"
        else:
            category, suggestion = "待定位", "查看失败用例详情和日志末尾，补充目标系统的业务上下文后再分析。"
        return {
            "found": True,
            "run_id": run["id"],
            "suite": run["suite_name"],
            "status": run["status"],
            "failed_cases": [
                {"name": case.get("display_name") or case.get("name"), "message": case.get("message") or ""}
                for case in failed[:8]
            ],
            "category": category,
            "suggestion": suggestion,
            "log_tail": log_text,
        }

    def compare_recent(self, system_id: str | None = None) -> dict[str, Any]:
        rows = self.store.list_runs(limit=40)
        if system_id:
            rows = [row for row in rows if row.get("system_id") == system_id]
        completed = [row for row in rows if row["status"] in ("passed", "failed", "error")]
        if len(completed) < 2:
            return {"found": False, "message": "至少需要两次完成的运行才能比较趋势。"}
        current, previous = completed[0], completed[1]
        current_rate = float(current.get("pass_rate") or 0)
        previous_rate = float(previous.get("pass_rate") or 0)
        delta = round(current_rate - previous_rate, 1)
        return {
            "found": True,
            "current": {"id": current["id"], "suite": current["suite_name"], "rate": current_rate},
            "previous": {"id": previous["id"], "suite": previous["suite_name"], "rate": previous_rate},
            "delta": delta,
            "message": f"最近两次运行通过率变化 {delta:+.1f} 个百分点。",
        }
