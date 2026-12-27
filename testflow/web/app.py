"""TestFlow Web 控制台：总览、套件、执行记录、运行详情与独立 HTML 报告。"""

from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, SecretStr
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__, config
from ..charts import line_chart, perf_charts
from ..agent import AgentEngine
from ..db import Store, default_store
from ..demo_manager import DemoAppManager
from ..reporting import FILTERS, STATIC_DIR, TEMPLATE_DIR
from ..runner import BusyError, submit_runs, suite_for_system
from ..secrets import protect_password
from ..scaffolds import create_scaffold
from ..suites import SUITES, SUITE_KEYS
from ..utils import (
    list_artifacts, local_dt, new_erp_account_id, new_system_id, now_iso, resolve_project_path, store_path,
)

RUN_STATUSES = ("passed", "failed", "error", "running", "queued")
LOG_EXCERPT_LIMIT = 6000


class RunRequest(BaseModel):
    suite: str = Field(..., min_length=1, max_length=32)
    system_id: str | None = Field(default=None, max_length=80)
    erp_account_id: str | None = Field(default=None, max_length=80)
    account_id: str | None = Field(default=None, max_length=80)


class SystemRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    base_url: str = Field(..., min_length=4, max_length=500)
    environment: str = Field(default="默认环境", min_length=1, max_length=80)
    health_path: str = Field(default="/health", max_length=200)
    suite_dir: str | None = Field(default=None, max_length=500)
    enabled: bool = True


class TestAccountRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    username: str = Field(..., min_length=1, max_length=120)
    role_id: str = Field(default="1", min_length=1, max_length=40)
    password_env_var: str = Field(default="TESTFLOW_ACCOUNT_PASSWORD", min_length=1, max_length=80)
    password: SecretStr | None = None
    system_id: str | None = Field(default=None, max_length=80)


class TestAccountStatusRequest(BaseModel):
    enabled: bool


class AgentChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    system_id: str | None = Field(default=None, max_length=80)
    account_id: str | None = Field(default=None, max_length=80)


def public_test_account(account: dict[str, Any]) -> dict[str, Any]:
    item = dict(account)
    encrypted = item.pop("password_encrypted", None)
    item["has_password"] = bool(encrypted)
    item["password_ready"] = bool(encrypted or os.environ.get(item["password_env_var"], ""))
    return item


def probe_demo(url: str, timeout: float = 0.4) -> bool:
    """探测示例被测系统是否在线（短超时，不影响页面打开速度）。"""
    try:
        response = httpx.get(url + "/health", timeout=timeout, trust_env=False)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


def read_log_excerpt(run_dir: Path, limit: int = LOG_EXCERPT_LIMIT) -> tuple[str | None, str]:
    """返回 (日志文件名, 末尾若干字符)，用于在运行详情页快速定位问题。"""
    for name in ("pytest.log", "error.log"):
        path = run_dir / name
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            if not text:
                continue
            if len(text) > limit:
                text = f"……（仅显示末尾 {limit} 个字符）……\n" + text[-limit:]
            return name, text
    return None, ""


def create_app(store: Store | None = None, start_demo: bool = True) -> FastAPI:
    store = store or default_store()
    store.init()
    agent = AgentEngine(store)
    demo = None
    if start_demo:
        demo = DemoAppManager(
            port=config.DEMO_PORT,
            db_path=config.ARTIFACTS_DIR / "demo_sut.db",
            log_path=config.ARTIFACTS_DIR / "demo_sut.log",
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # 服务重启后，上一次遗留的 queued/running 记录已不可能继续执行，标记为错误。
        store.mark_interrupted()
        if demo is not None:
            demo.ensure_running()
        try:
            yield
        finally:
            if demo is not None:
                demo.stop()

    app = FastAPI(
        title="TestFlow",
        description="轻量级自动化测试平台：接口 / 性能 / UI 自动化 / 单元测试",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.store = store
    app.state.demo = demo
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
    templates.env.filters.update(FILTERS)
    templates.env.globals.update({"SUITES": SUITES, "SUITE_KEYS": SUITE_KEYS, "APP_VERSION": __version__})

    def demo_url() -> str:
        return f"http://127.0.0.1:{config.DEMO_PORT}"

    def demo_online() -> bool:
        if demo is not None:
            return demo.is_healthy()
        return probe_demo(demo_url())

    def selected_context(system_id: str | None, account_id: str | None):
        system = store.get_system(system_id) if system_id else None
        account = store.get_test_account(account_id) if account_id else None
        if system and not system["enabled"]:
            system = None
        if account and not account["enabled"]:
            account = None
        if account and account["system_id"]:
            if not system_id:
                system = store.get_system(account["system_id"])
                if system and not system["enabled"]:
                    system = None
            if not system or account["system_id"] != system["id"]:
                account = None
        return system, account

    def render(request: Request, name: str, context: dict[str, Any] | None = None, *, status_code: int = 200):
        payload: dict[str, Any] = {
            "active_nav": "",
            "has_active": bool(store.get_active_runs()),
            "demo_ok": demo_online(),
            "demo_url": demo_url(),
            "builtin_suites": [SUITES[key] for key in SUITE_KEYS],
            "target_systems": store.list_systems(enabled_only=True),
            "test_accounts": [
                public_test_account(account)
                for account in store.list_test_accounts(enabled_only=True)
            ],
            "agent_enabled": True,
            "generated_at": local_dt(now_iso()),
        }
        if context:
            payload.update(context)
        return templates.TemplateResponse(
            request=request, name=name, context=payload, status_code=status_code
        )

    # ------------------------------------------------------------------ pages
    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request):
        stats = store.overview_stats()
        recent = store.list_runs(limit=8)
        history = list(reversed(store.list_runs(limit=40)))
        completed = [
            run for run in history
            if run["status"] in ("passed", "failed", "error") and run["pass_rate"] is not None
        ][-16:]
        trend = line_chart(
            [run["pass_rate"] for run in completed], width=720, height=236, unit="%", ceiling=100
        )
        if completed and trend.get("has_data"):
            trend["x_labels"] = [
                {"x": trend["left"], "y": trend["height"] - 8, "label": "较早"},
                {"x": trend["right"], "y": trend["height"] - 8, "label": "最近"},
            ]
        return render(request, "index.html", {
            "active_nav": "overview",
            "stats": stats,
            "latest": store.latest_runs_by_suite(),
            "recent": recent,
            "trend": trend,
            "trend_runs": len(completed),
            "has_active": bool(stats["active"]),
        })

    @app.get("/suites", response_class=HTMLResponse)
    def suites_page(request: Request, system_id: str | None = None, account_id: str | None = None):
        system, account = selected_context(system_id, account_id)
        entries = {}
        for key in SUITE_KEYS:
            configured = suite_for_system(SUITES[key], system)
            entries[key] = Path(store_path(resolve_project_path(configured.path))).as_posix() if configured else None
        return render(request, "suites.html", {
            "active_nav": "suites",
            "selection_context": True,
            "selected_system": system,
            "selected_account": public_test_account(account) if account else None,
            "suite_entries": entries,
            "latest": store.latest_runs_by_suite(
                scoped=True, system_id=system["id"] if system else None,
                account_id=account["id"] if account else None,
            ),
        })

    @app.get("/systems", response_class=HTMLResponse)
    def systems_page(request: Request):
        return render(request, "systems.html", {
            "active_nav": "systems",
            "systems": store.list_systems(),
        })

    @app.get("/erp-accounts", include_in_schema=False)
    def legacy_accounts_page():
        return RedirectResponse("/accounts")

    @app.get("/accounts", response_class=HTMLResponse)
    def test_accounts_page(request: Request, system_id: str | None = None, account_id: str | None = None):
        system, selected_account = selected_context(system_id, account_id)
        if system and selected_account and selected_account["system_id"] != system["id"]:
            selected_account = None
        systems = store.list_systems()
        accounts = [
            public_test_account(account)
            for account in store.list_test_accounts()
            if (not system or account["system_id"] == system["id"])
            and (not selected_account or account["id"] == selected_account["id"])
        ]
        return render(request, "accounts.html", {
            "active_nav": "accounts",
            "selection_context": True,
            "selected_system": system,
            "selected_account": selected_account,
            "accounts": accounts,
            "systems": systems,
            "system_names": {item["id"]: item["name"] for item in systems},
        })

    @app.get("/agent", response_class=HTMLResponse)
    def agent_page(request: Request):
        return render(request, "agent.html", {
            "active_nav": "agent",
            "agent_systems": store.list_systems(enabled_only=True),
            "agent_accounts": store.list_test_accounts(enabled_only=True),
            "agent_tasks": store.list_agent_tasks(limit=8),
        })

    @app.get("/runs", response_class=HTMLResponse)
    def runs_page(request: Request, suite: str | None = None, status: str | None = None):
        selected_suite = suite if suite in SUITES else None
        selected_status = status if status in RUN_STATUSES else None
        runs = store.list_runs(limit=200, suite=selected_suite, status=selected_status)
        return render(request, "runs.html", {
            "active_nav": "runs",
            "runs": runs,
            "suite": selected_suite,
            "status": selected_status,
            "filtered": bool(selected_suite or selected_status),
            "total_runs": store.overview_stats()["total_runs"],
        })

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def run_detail(request: Request, run_id: str):
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="执行记录不存在")
        run_dir = (
            resolve_project_path(run["artifacts_dir"])
            if run.get("artifacts_dir")
            else config.RUNS_DIR / run_id
        )
        metrics = run.get("metrics") or {}
        is_perf = metrics.get("kind") == "perf"
        scenarios = (metrics.get("scenarios") or []) if is_perf else []
        charts = perf_charts(scenarios) if is_perf else {}
        log_name, log_excerpt = read_log_excerpt(run_dir)
        return render(request, "run_detail.html", {
            "active_nav": "runs",
            "run": run,
            "cases": store.list_cases(run_id),
            "artifacts": list_artifacts(run_dir),
            "is_perf": is_perf,
            "scenarios": scenarios,
            "charts": charts,
            "log_name": log_name,
            "log_excerpt": log_excerpt,
        })

    @app.get("/runs/{run_id}/report")
    def run_report(run_id: str):
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="执行记录不存在")
        if not run.get("report_path"):
            raise HTTPException(status_code=404, detail="HTML 报告尚未生成")
        path = resolve_project_path(run["report_path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="报告文件不存在")
        return FileResponse(path, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})

    @app.get("/runs/{run_id}/artifacts/{file_path:path}")
    def run_artifact(run_id: str, file_path: str):
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="执行记录不存在")
        base = (
            resolve_project_path(run["artifacts_dir"])
            if run.get("artifacts_dir")
            else config.RUNS_DIR / run_id
        )
        base = base.resolve()
        target = (base / file_path).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            raise HTTPException(status_code=404, detail="文件不存在") from None
        if not target.is_file():
            raise HTTPException(status_code=404, detail="文件不存在")
        return FileResponse(target, headers={"Cache-Control": "no-store"})

    # -------------------------------------------------------------------- api
    @app.get("/api/health")
    def api_health():
        return {"status": "ok", "app": "TestFlow", "version": __version__}

    @app.get("/api/active")
    def api_active():
        return [
            {
                "id": run["id"],
                "suite": run["suite"],
                "suite_name": run["suite_name"],
                "status": run["status"],
            }
            for run in store.get_active_runs()
        ]

    @app.post("/api/runs")
    def api_create_run(payload: RunRequest):
        suite_key = payload.suite.strip()
        if suite_key != "all" and suite_key not in SUITES:
            raise HTTPException(status_code=422, detail=f"未知测试套件：{suite_key or '（空）'}")
        account_id = payload.account_id or payload.erp_account_id
        try:
            run_ids = submit_runs(
                store, suite_key, trigger_type="web", system_id=payload.system_id,
                erp_account_id=account_id,
            )
        except BusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        redirect = f"/runs/{run_ids[0]}" if len(run_ids) == 1 else "/runs"
        return {"run_ids": run_ids, "redirect": redirect}

    @app.get("/api/systems")
    def api_list_systems():
        return store.list_systems()

    @app.post("/api/systems")
    def api_create_system(payload: SystemRequest):
        base_url = payload.base_url.strip().rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise HTTPException(status_code=422, detail="目标地址必须以 http:// 或 https:// 开头")
        health_path = payload.health_path.strip() or "/health"
        if not health_path.startswith("/"):
            health_path = "/" + health_path
        system_id = new_system_id()
        store.create_system({
            "id": system_id,
            "name": payload.name.strip(),
            "base_url": base_url,
            "environment": payload.environment.strip(),
            "health_path": health_path,
            "suite_dir": payload.suite_dir.strip() if payload.suite_dir else None,
            "enabled": payload.enabled,
        })
        return store.get_system(system_id)

    @app.put("/api/systems/{system_id}")
    def api_update_system(system_id: str, payload: SystemRequest):
        system = store.get_system(system_id)
        if system is None:
            raise HTTPException(status_code=404, detail="被测系统配置不存在")
        base_url = payload.base_url.strip().rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise HTTPException(status_code=422, detail="目标地址必须以 http:// 或 https:// 开头")
        health_path = payload.health_path.strip() or "/health"
        if not health_path.startswith("/"):
            health_path = "/" + health_path
        store.update_system(
            system_id,
            name=payload.name.strip(),
            base_url=base_url,
            environment=payload.environment.strip(),
            health_path=health_path,
            suite_dir=payload.suite_dir.strip() if payload.suite_dir else None,
            enabled=payload.enabled,
        )
        return store.get_system(system_id)

    @app.post("/api/systems/{system_id}/probe")
    def api_probe_system(system_id: str):
        system = store.get_system(system_id)
        if system is None:
            raise HTTPException(status_code=404, detail="被测系统配置不存在")
        endpoint = system["base_url"].rstrip("/") + "/" + str(system["health_path"] or "/health").lstrip("/")
        try:
            response = httpx.get(endpoint, timeout=5.0, trust_env=False, follow_redirects=True)
        except httpx.HTTPError as exc:
            return {"ok": False, "url": endpoint, "message": f"连接失败：{type(exc).__name__}"}
        return {
            "ok": response.status_code == 200,
            "url": endpoint,
            "status_code": response.status_code,
            "message": "健康检查通过" if response.status_code == 200 else f"健康检查返回 HTTP {response.status_code}",
        }

    @app.delete("/api/systems/{system_id}")
    def api_delete_system(system_id: str):
        if not store.delete_system(system_id):
            raise HTTPException(status_code=404, detail="被测系统配置不存在")
        return {"deleted": True, "id": system_id}

    @app.post("/api/systems/{system_id}/scaffold")
    def api_create_scaffold(system_id: str):
        system = store.get_system(system_id)
        if system is None:
            raise HTTPException(status_code=404, detail="被测系统配置不存在")
        root, created = create_scaffold(
            system_id, system["name"], str(system.get("health_path") or "/health")
        )
        relative = root.relative_to(config.PROJECT_ROOT).as_posix()
        if not system.get("suite_dir") or system["suite_dir"] != relative:
            store.update_system(system_id, suite_dir=relative)
            system = store.get_system(system_id)
        return {"system": system, "suite_dir": relative, "created": created}

    @app.get("/api/accounts")
    @app.get("/api/erp-accounts", include_in_schema=False)
    def api_list_test_accounts():
        return [
            public_test_account(account)
            for account in store.list_test_accounts()
        ]

    @app.post("/api/accounts")
    @app.post("/api/erp-accounts", include_in_schema=False)
    def api_create_test_account(payload: TestAccountRequest):
        env_name = payload.password_env_var.strip()
        if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", env_name):
            raise HTTPException(status_code=422, detail="密码环境变量名只能包含大写字母、数字和下划线")
        if payload.system_id and store.get_system(payload.system_id) is None:
            raise HTTPException(status_code=422, detail="被测系统配置不存在")
        name, username = payload.name.strip(), payload.username.strip()
        if not name or not username:
            raise HTTPException(status_code=422, detail="显示名称和登录账号不能为空")
        password = payload.password.get_secret_value() if payload.password else ""
        account_id = new_erp_account_id()
        store.create_test_account({
            "id": account_id,
            "system_id": payload.system_id,
            "name": name,
            "username": username,
            "role_id": payload.role_id.strip(),
            "password_env_var": env_name,
            "password_encrypted": protect_password(password) if password else None,
        })
        return public_test_account(store.get_test_account(account_id))

    @app.delete("/api/accounts/{account_id}")
    @app.delete("/api/erp-accounts/{account_id}", include_in_schema=False)
    def api_delete_test_account(account_id: str):
        if not store.delete_test_account(account_id):
            raise HTTPException(status_code=404, detail="测试账号配置不存在")
        return {"deleted": True, "id": account_id}

    @app.post("/api/accounts/{account_id}/status")
    def api_set_test_account_status(account_id: str, payload: TestAccountStatusRequest):
        account = store.get_test_account(account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="测试账号配置不存在")
        store.update_test_account(account_id, enabled=payload.enabled)
        return public_test_account(store.get_test_account(account_id))

    @app.post("/api/agent/chat")
    def api_agent_chat(payload: AgentChatRequest):
        return agent.respond(payload.message.strip(), payload.system_id, payload.account_id)

    @app.get("/api/agent/tasks/{task_id}")
    def api_agent_task(task_id: str):
        task = store.get_agent_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="智能体任务不存在")
        return task

    @app.get("/api/runs/{run_id}")
    def api_get_run(run_id: str):
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="执行记录不存在")
        return {
            "id": run["id"],
            "suite": run["suite"],
            "suite_name": run["suite_name"],
            "system_id": run.get("system_id"),
            "system_name": run.get("system_name"),
            "environment": run.get("environment"),
            "account_id": run.get("erp_account_id"),
            "account_name": run.get("erp_account_name"),
            "account_username": run.get("erp_username"),
            "erp_account_id": run.get("erp_account_id"),
            "erp_account_name": run.get("erp_account_name"),
            "erp_username": run.get("erp_username"),
            "status": run["status"],
            "total": run["total"],
            "passed": run["passed"],
            "failed": run["failed"],
            "errors": run["errors"],
            "skipped": run["skipped"],
            "pass_rate": run["pass_rate"],
            "duration_ms": run["duration_ms"],
            "finished_at": run["finished_at"],
            "error_message": run["error_message"],
        }

    # ------------------------------------------------------------ error pages
    @app.exception_handler(404)
    async def not_found_handler(request: Request, exc: StarletteHTTPException):
        detail = getattr(exc, "detail", "页面不存在")
        accept = request.headers.get("accept", "")
        if request.url.path.startswith("/api/") or "text/html" not in accept:
            return JSONResponse({"detail": detail}, status_code=404)
        return render(request, "not_found.html", {"active_nav": "", "detail": detail}, status_code=404)

    return app
