"""本地可运行的测试智能体编排器。

第一版使用规则解析保证离线可用。后续可在同一工具接口上接入外部大模型，
不会改变测试运行器和结果模型。
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..db import Store
from ..utils import new_agent_task_id, now_iso
from .tools import AgentTools


SUITE_ALIASES = {
    "unit": ("unit", "单元"),
    "api": ("api", "接口"),
    "ui": ("ui", "UI", "浏览器"),
    "perf": ("perf", "性能", "压测"),
    "erp": ("erp", "ERP"),
    "all": ("all", "全部", "全量"),
}


class AgentEngine:
    def __init__(self, store: Store):
        self.store = store
        self.tools = AgentTools(store)

    def _find_system(self, text: str, system_id: str | None) -> dict[str, Any] | None:
        systems = self.tools.list_systems()
        if system_id:
            return next((item for item in systems if item["id"] == system_id), None)
        for item in systems:
            if item["name"].casefold() in text.casefold():
                return item
        return systems[0] if len(systems) == 1 else None

    def _find_account(self, text: str, system_id: str | None, account_id: str | None) -> dict[str, Any] | None:
        accounts = self.tools.list_accounts(system_id)
        if account_id:
            return next((item for item in accounts if item["id"] == account_id), None)
        for item in accounts:
            if item["username"].casefold() in text.casefold() or item["name"].casefold() in text.casefold():
                return item
        return None

    @staticmethod
    def _suite(text: str) -> str | None:
        lowered = text.casefold()
        for suite, aliases in SUITE_ALIASES.items():
            if any(alias.casefold() in lowered for alias in aliases):
                return suite
        return None

    def _answer(self, text: str, system_id: str | None, account_id: str | None) -> tuple[str, str, dict[str, Any]]:
        lowered = text.casefold()
        system = self._find_system(text, system_id)
        account = self._find_account(text, system["id"] if system else system_id, account_id)
        if any(word in lowered for word in ("有哪些系统", "列出系统", "系统列表")):
            systems = self.tools.list_systems()
            if not systems:
                return "当前还没有配置被测系统，请先到“被测系统”页面添加目标。", "list_systems", {"systems": []}
            lines = [f"- {item['name']}（{item['environment']}） · {item['base_url']}" for item in systems]
            return "当前可用被测系统：\n" + "\n".join(lines), "list_systems", {"systems": systems}
        if any(word in lowered for word in ("账号", "用户")) and "系统" not in lowered:
            accounts = self.tools.list_accounts(system["id"] if system else None)
            if not accounts:
                return "当前没有可用测试账号。", "list_accounts", {"accounts": []}
            lines = [f"- {item['name']}（{item['username']}）" for item in accounts]
            return "可用测试账号：\n" + "\n".join(lines), "list_accounts", {"accounts": accounts}
        if any(word in lowered for word in ("生成", "模板", "测试用例")):
            if not system:
                return "请先选择一个被测系统，我才能生成该系统的 API、UI 和性能测试模板。", "answer", {}
            result = self.tools.generate_scaffold(system["id"])
            return f"已为 {system['name']} 准备测试模板，目录是 {result['suite_dir']}。现在可以运行接口、UI 或性能测试。", "generate_scaffold", result
        if any(word in lowered for word in ("连通", "健康", "可用", "探测")):
            if not system:
                return "请先选择或配置一个被测系统。", "answer", {}
            result = self.tools.inspect_system(system["id"])
            return f"{result['system']}：{result['message']}（{result['url']}）", "inspect_system", result
        if any(word in lowered for word in ("最近", "历史", "失败", "结果", "报告")):
            if any(word in lowered for word in ("分析", "原因", "为什么", "失败")):
                run_match = re.search(r"R\d{8}-\d{6}-[0-9a-f]+", text, re.IGNORECASE)
                result = self.tools.analyze_run(run_match.group(0) if run_match else None, system["id"] if system else None)
                if not result.get("found"):
                    return result["message"], "analyze_run", result
                failed = result.get("failed_cases") or []
                lines = [f"运行 {result['run_id']} · {result['suite']} · {result['category']}", result["suggestion"]]
                if failed:
                    lines.append("失败用例：" + "；".join(item["name"] for item in failed))
                return "\n".join(lines), "analyze_run", result
            if any(word in lowered for word in ("趋势", "对比", "回归")):
                result = self.tools.compare_recent(system["id"] if system else None)
                return result.get("message", result.get("message", "没有足够数据。")), "compare_recent", result
            result = self.tools.recent_results(system["id"] if system else None)
            if not result:
                return "当前没有匹配的执行记录。", "recent_results", {"runs": []}
            lines = [f"- {item['id']} · {item['suite']} · {item['status']} · {item['passed']}/{item['total']}" for item in result]
            return "最近执行结果：\n" + "\n".join(lines), "recent_results", {"runs": result}
        suite = self._suite(text)
        if suite and any(word in lowered for word in ("运行", "执行", "测试", "检查")):
            if suite in ("api", "ui", "erp") and account is None and self.tools.list_accounts(system["id"] if system else None):
                return "请先在顶部选择测试账号，再运行需要登录身份的测试。", "answer", {"suite": suite}
            if suite in ("api", "ui", "perf", "all") and not system:
                return "请先在顶部选择被测系统。选择后我会按该系统已配置的测试入口执行。", "answer", {"suite": suite}
            try:
                result = self.tools.run_suite(suite, system["id"] if system else None, account["id"] if account else None)
            except Exception as exc:
                return f"测试没有提交成功：{exc}", "run_suite", {"suite": suite, "error": str(exc)}
            target = system["name"] if system else "默认示例系统"
            return f"已提交 {target} 的 {suite} 测试，运行编号：{', '.join(result['run_ids'])}。详情会自动更新。", "run_suite", result
        return (
            "我可以帮你检查被测系统、生成测试模板、运行 API/UI/性能测试、查看最近结果并分析失败。"
            "请告诉我目标系统和要执行的动作，例如“检查当前系统连通性”或“运行接口测试”。",
            "answer", {},
        )

    def respond(self, text: str, system_id: str | None = None, account_id: str | None = None) -> dict[str, Any]:
        task_id = new_agent_task_id()
        self.store.create_agent_task({
            "id": task_id, "request_text": text, "status": "running",
            "system_id": system_id, "account_id": account_id, "started_at": now_iso(),
        })
        try:
            message, action, result = self._answer(text, system_id, account_id)
            self.store.update_agent_task(
                task_id, status="completed", action=action, finished_at=now_iso(), result={"message": message, **result}
            )
            return {"task_id": task_id, "status": "completed", "message": message, "action": action, "result": result}
        except Exception as exc:
            message = f"智能体处理失败：{type(exc).__name__}: {exc}"
            self.store.update_agent_task(task_id, status="error", finished_at=now_iso(), error_message=message)
            return {"task_id": task_id, "status": "error", "message": message, "action": "error", "result": {}}
