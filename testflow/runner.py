"""测试执行调度：自动启动被测系统、运行 pytest / 性能引擎、回写结果与报告。"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx

from . import config
from .db import Store, default_store
from .junit import parse_junit, summarize_cases
from .perf import run_performance_suite, summaries_to_cases
from .reporting import build_report
from .secrets import reveal_password
from .suites import SUITES, SUITE_KEYS, SuiteDef
from .utils import list_artifacts, new_run_id, now_iso, resolve_project_path, store_path


class BusyError(RuntimeError):
    """已有测试任务正在执行时，拒绝重复提交。"""


_RUN_LOCK = threading.Lock()
_SUBMIT_LOCK = threading.Lock()


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _log_tail(path: Path, limit: int = 1200) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text[-limit:] if len(text) > limit else text


def _wait_healthy(base_url: str, timeout: float = 20.0, process: subprocess.Popen | None = None) -> bool:
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False, timeout=1.0) as client:
        while time.monotonic() < deadline:
            if process is not None and process.poll() is not None:
                return False
            try:
                if client.get(base_url.rstrip("/") + "/health").status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(0.15)
    return False


def _wait_reachable(base_url: str, timeout: float = 6.0) -> bool:
    """真实系统没有 /health 约定：只要首页给出合理的 HTTP 响应即视为可达。"""
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False, timeout=2.0, follow_redirects=False) as client:
        while time.monotonic() < deadline:
            try:
                if client.get(base_url.rstrip("/") + "/").status_code < 500:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
    return False


def _wait_target(base_url: str, health_path: str, timeout: float = 6.0) -> bool:
    """按被测系统配置的健康检查路径等待目标可用。"""
    deadline = time.monotonic() + timeout
    endpoint = base_url.rstrip("/") + "/" + health_path.lstrip("/")
    with httpx.Client(trust_env=False, timeout=2.0) as client:
        while time.monotonic() < deadline:
            try:
                if client.get(endpoint).status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
    return False


class DemoServer:
    """为单次运行拉起独立的 TaskFlow 实例：空闲端口 + 独立数据库 + 日志。"""

    def __init__(self, log_path: Path, db_path: Path):
        self.log_path = Path(log_path)
        self.db_path = Path(db_path)
        self.port = free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen[bytes] | None = None
        self._log_file = None

    def start(self) -> str:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["TASKFLOW_SEED"] = "0"
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = str(config.PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        self._log_file = open(self.log_path, "wb")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            [
                sys.executable, "-m", "demo_sut",
                "--port", str(self.port),
                "--db", str(self.db_path),
                "--no-seed",
            ],
            cwd=str(config.PROJECT_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        if _wait_healthy(self.base_url, timeout=20.0, process=self.proc):
            return self.base_url
        tail = _log_tail(self.log_path)
        self.stop()
        raise RuntimeError(f"示例被测系统启动失败：{tail or '健康检查超时'}")

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                with contextlib.suppress(Exception):
                    proc.wait(timeout=3)
        if self._log_file is not None:
            with contextlib.suppress(Exception):
                self._log_file.close()
            self._log_file = None


def _run_pytest(
    suite, run_dir: Path, target_url: str | None, health_path: str | None = None,
    env_overrides: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    junit_path = run_dir / "junit.xml"
    log_path = run_dir / "pytest.log"
    tmp_dir = run_dir / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-m", "pytest", str(resolve_project_path(suite.path)),
        "-q", "--tb=short",
        "-o", "junit_family=xunit2",
        "--junitxml", str(junit_path),
        "-p", "no:cacheprovider",
    ]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(config.PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["TESTFLOW_SUITE"] = suite.key
    env["TESTFLOW_ARTIFACTS_DIR"] = str(run_dir)
    # 浏览器/驱动产生的临时文件也放进本次运行的目录，既隔离又避免系统临时目录权限问题
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(tmp_dir)
    if target_url:
        env["TESTFLOW_BASE_URL"] = target_url
    if health_path:
        env["TESTFLOW_HEALTH_PATH"] = health_path
    if env_overrides:
        env.update(env_overrides)

    output = ""
    try:
        proc = subprocess.run(
            command,
            cwd=str(config.PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=config.PYTEST_TIMEOUT_SECONDS,
        )
        exit_code = proc.returncode
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    except subprocess.TimeoutExpired as exc:
        exit_code = -9
        stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        output = stdout + ("\n" + stderr if stderr else "")
        output += f"\n[TestFlow] 执行超时（超过 {config.PYTEST_TIMEOUT_SECONDS} 秒），已终止。\n"
    log_path.write_text(output, encoding="utf-8")

    cases: list[dict[str, Any]] = []
    if junit_path.exists():
        try:
            cases = [asdict(case) for case in parse_junit(junit_path)]
        except Exception:
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write("\n[TestFlow] 解析 junit.xml 失败：\n" + traceback.format_exc())
    return cases, exit_code


def suite_for_system(suite: SuiteDef, system: dict[str, Any] | None) -> SuiteDef | None:
    """返回本次运行使用的入口。指定系统时只使用它的专用入口。"""
    if system is None or suite.external:
        return suite
    if not system.get("suite_dir"):
        return None
    root = Path(str(system["suite_dir"])).expanduser()
    if not root.is_absolute():
        root = (config.PROJECT_ROOT / root).resolve()
    if suite.category == "perf":
        candidates = [root / "perf" / "scenarios.yaml", root / "performance" / "scenarios.yaml"]
        if root.is_file() and root.suffix.lower() in (".yaml", ".yml"):
            candidates.insert(0, root)
        elif root.is_dir() and root.name in ("perf", "performance"):
            candidates.insert(0, root / "scenarios.yaml")
    else:
        candidates = [root / suite.key]
        if root.is_dir() and root.name == suite.key:
            candidates.insert(0, root)
    for candidate in candidates:
        if (candidate.is_file() if suite.category == "perf" else candidate.is_dir()):
            return dataclasses.replace(suite, path=str(candidate))
    return None


def execute_run(run_id: str, store: Store | None = None) -> dict[str, Any] | None:
    """真正执行一次已入队的运行：写用例、统计、状态与独立报告。"""
    store = store or default_store()
    with _RUN_LOCK:
        run = store.get_run(run_id)
        if run is None:
            return None
        suite = SUITES.get(run["suite"])
        if suite is None:
            store.update_run(run_id, status="error", error_message=f"未知测试套件：{run['suite']}", finished_at=now_iso())
            return store.get_run(run_id)

        config.ensure_dirs()
        run_dir = config.RUNS_DIR / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        start_clock = time.perf_counter()
        store.update_run(
            run_id,
            status="running",
            started_at=now_iso(),
            artifacts_dir=store_path(run_dir),
            error_message=None,
        )

        target_url: str | None = None
        system = store.get_system(run.get("system_id")) if run.get("system_id") else None
        selected_account = None
        account_password = ""
        account_username = ""
        account_role_id = ""
        account_env_name = ""
        account_env: dict[str, str] | None = None
        cases: list[dict[str, Any]] = []
        metrics: dict[str, Any] | None = None
        error_message: str | None = None
        exit_code: int | None = None
        server: DemoServer | None = None

        try:
            account_config = json.loads(run.get("run_config_json") or "{}")
            if run.get("system_id") and system is None:
                raise RuntimeError(f"被测系统配置不存在或已删除：{run['system_id']}")
            if system and not system.get("enabled"):
                raise RuntimeError(f"被测系统已停用：{system['name']}")
            configured_suite = suite_for_system(suite, system)
            if configured_suite is None:
                raise RuntimeError(f"{system['name']}尚未配置{suite.name}入口")
            account_id = account_config.get("account_id") or account_config.get("erp_account_id")
            if account_id:
                selected_account = store.get_test_account(str(account_id))
                if selected_account is None:
                    raise RuntimeError(f"测试账号配置不存在或已删除：{account_id}")
                if not selected_account["enabled"]:
                    raise RuntimeError(f"测试账号已停用：{selected_account['name']}")
                if selected_account.get("system_id") and selected_account["system_id"] != run.get("system_id"):
                    raise RuntimeError("测试账号与本次运行的被测系统不匹配")
                account_env_name = str(
                    account_config.get("password_env_var")
                    or account_config.get("erp_password_env_var")
                    or selected_account["password_env_var"]
                )
                account_password = (
                    reveal_password(selected_account["password_encrypted"])
                    if selected_account.get("password_encrypted")
                    else os.environ.get(account_env_name, "")
                )
                account_username = str(account_config.get("username") or selected_account["username"])
                account_role_id = str(account_config.get("role_id") or selected_account["role_id"])
                if not account_password:
                    raise RuntimeError(f"测试账号未配置密码，请填写密码或设置环境变量 {account_env_name}")
                account_env = {
                    "TESTFLOW_ACCOUNT_USERNAME": account_username,
                    "TESTFLOW_ACCOUNT_PASSWORD": account_password,
                    "TESTFLOW_ACCOUNT_ROLE_ID": account_role_id,
                }
                if suite.external:
                    account_env.update({
                        "ERP_USERNAME": account_username,
                        "ERP_PASSWORD": account_password,
                        "ERP_ROLE_ID": account_role_id,
                    })
            if suite.external:
                # 真实系统只读套件：不自动拉起被测系统，也不走 /health 约定；
                # 缺少凭据时在启动浏览器 / 发请求之前给出可操作的错误。
                target_url = str(system["base_url"] if system else config.erp_settings()["base_url"])
                store.update_run(run_id, target_url=target_url)
                account_username = account_username or str(config.erp_settings()["username"])
                account_role_id = account_role_id or str(config.erp_settings()["role_id"])
                account_password = account_password or str(config.erp_settings()["password"])
                account_env_name = account_env_name or "ERP_PASSWORD"
                missing = []
                if not target_url:
                    missing.append("ERP_BASE_URL")
                if not account_username:
                    missing.append("ERP_USERNAME")
                if not account_password:
                    missing.append(account_env_name)
                if missing:
                    raise RuntimeError(
                        "ERP 只读测试未配置：缺少环境变量 " + "、".join(missing)
                        + "；请设置后再运行。"
                    )
                if not _wait_reachable(target_url, timeout=6.0):
                    raise RuntimeError(f"ERP 目标不可达：{target_url}（请确认当前网络能够访问该地址）")
                if system:
                    account_env = {**(account_env or {}), "ERP_BASE_URL": target_url}

            if system and suite.requires_sut and not suite.external:
                target_url = str(system["base_url"]).rstrip("/")
                health_path = str(system.get("health_path") or "/health")
                if not health_path.startswith("/"):
                    health_path = "/" + health_path
                if not _wait_target(target_url, health_path, timeout=6.0):
                    raise RuntimeError(f"被测系统不可用：{target_url}{health_path}")
                store.update_run(run_id, target_url=target_url)

            if suite.requires_sut and not system:
                external = os.environ.get("TESTFLOW_BASE_URL", "").strip()
                if external:
                    target_url = external.rstrip("/")
                    if not _wait_healthy(target_url, timeout=5.0):
                        raise RuntimeError(f"外部被测系统不可用：{target_url}/health")
                else:
                    server = DemoServer(run_dir / "sut.log", run_dir / "sut.db")
                    target_url = server.start()
                store.update_run(run_id, target_url=target_url)

            if suite.category == "perf":
                perf_path = configured_suite.path
                summaries = run_performance_suite(resolve_project_path(perf_path), target_url or "")
                metrics = {"kind": "perf", "scenarios": summaries}
                cases = summaries_to_cases(summaries)
                (run_dir / "perf_result.json").write_text(
                    json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            else:
                if suite.category == "ui" or suite.external:
                    try:
                        import playwright  # noqa: F401
                    except ImportError as exc:
                        raise RuntimeError("未安装 playwright，请先执行 pip install -r requirements.txt") from exc
                cases, exit_code = _run_pytest(
                    configured_suite,
                    run_dir,
                    target_url,
                    str(system.get("health_path") or "/health") if system else None,
                    account_env,
                )
        except Exception as exc:
            error_message = f"{type(exc).__name__}: {exc}"
            (run_dir / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        finally:
            if server is not None:
                server.stop()

        counts = summarize_cases(cases)
        if suite.category == "perf":
            if error_message is not None:
                status = "error"
            elif not cases:
                status = "error"
                error_message = "性能场景没有产生任何检查项"
            else:
                status = "passed" if all(case["status"] == "passed" for case in cases) else "failed"
        else:
            if error_message is not None:
                status = "error"
            elif exit_code in (0, 1):
                if counts["failed"] or counts["errors"]:
                    status = "failed"
                elif counts["total"] == 0:
                    status = "error"
                    error_message = "没有收集到任何测试用例，请查看 pytest.log"
                elif exit_code != 0:
                    status = "error"
                    error_message = "pytest 异常退出但没有解析到失败用例，请查看 pytest.log"
                else:
                    status = "passed"
            else:
                status = "error"
                error_message = error_message or f"pytest 异常退出（exit code {exit_code}），请查看 pytest.log"

        duration_ms = int(round((time.perf_counter() - start_clock) * 1000))
        fields: dict[str, Any] = {
            "status": status,
            "finished_at": now_iso(),
            "duration_ms": duration_ms,
            "total": counts["total"],
            "passed": counts["passed"],
            "failed": counts["failed"],
            "errors": counts["errors"],
            "skipped": counts["skipped"],
            "pass_rate": counts["pass_rate"],
            "error_message": error_message,
            "target_url": target_url,
        }
        if metrics is not None:
            fields["metrics_json"] = json.dumps(metrics, ensure_ascii=False)
        store.add_cases(run_id, cases)

        report_path = config.REPORTS_DIR / f"{run_id}.html"
        try:
            # 先把最终状态合并到内存里的记录来渲染报告，再一次性写入终态：
            # 这样轮询方看到 passed/failed 时，用例、报告和 report_path 都已就绪。
            finished = store.get_run(run_id) or {"id": run_id}
            finished.update(fields)
            finished["artifacts"] = list_artifacts(run_dir)
            if metrics is not None:
                # 数据库里存的是 metrics_json；报告模板需要解析后的 metrics 字典。
                finished["metrics"] = metrics
            build_report(finished, cases, report_path)
            fields["report_path"] = store_path(report_path)
        except Exception:
            (run_dir / "report_error.log").write_text(traceback.format_exc(), encoding="utf-8")
        store.update_run(run_id, **fields)
        return store.get_run(run_id)


def _resolve_run_selection(store: Store, system_id: str | None, account_id: str | None):
    system = store.get_system(system_id) if system_id else None
    if system_id and system is None:
        raise ValueError(f"未知被测系统：{system_id}")
    account = store.get_test_account(account_id) if account_id else None
    if account_id and account is None:
        raise ValueError(f"未知测试账号：{account_id}")
    if account and not account.get("enabled"):
        raise ValueError(f"测试账号已停用：{account['name']}")
    if account and account.get("system_id"):
        if system and system["id"] != account["system_id"]:
            raise ValueError("测试账号与所选被测系统不匹配")
        if system is None:
            system = store.get_system(account["system_id"])
            if system is None:
                raise ValueError(f"测试账号关联的被测系统不存在：{account['system_id']}")
    if system and not system["enabled"]:
        raise ValueError(f"被测系统已停用：{system['name']}")
    return system, account


def create_queued_run(
    store: Store, suite_key: str, trigger_type: str = "web", system_id: str | None = None,
    erp_account_id: str | None = None,
) -> str:
    suite = SUITES[suite_key]
    run_id = new_run_id()
    system, account = _resolve_run_selection(store, system_id, erp_account_id)
    if suite_for_system(suite, system) is None:
        raise ValueError(f"{system['name']}尚未配置{suite.name}入口")
    system_id = system["id"] if system else None
    snapshot = {"system_id": system_id, "suite_path": system.get("suite_dir")} if system else {}
    if account:
        snapshot.update({
            "account_id": account["id"],
            "account_name": account["name"],
            "username": account["username"],
            "role_id": account["role_id"],
            "password_env_var": account["password_env_var"],
            "erp_account_id": account["id"],
            "erp_account_name": account["name"],
            "erp_username": account["username"],
            "erp_role_id": account["role_id"],
            "erp_password_env_var": account["password_env_var"],
        })
    store.create_run(
        {
            "id": run_id,
            "suite": suite.key,
            "suite_name": suite.name,
            "category": suite.category,
            "trigger_type": trigger_type,
            "status": "queued",
            "created_at": now_iso(),
            "system_id": system_id,
            "system_name": system["name"] if system else None,
            "environment": system["environment"] if system else None,
            "run_config_json": json.dumps(snapshot, ensure_ascii=False),
            "erp_account_id": account["id"] if account else None,
            "erp_account_name": account["name"] if account else None,
            "erp_username": account["username"] if account else None,
        }
    )
    return run_id


def _run_worker(run_ids: list[str], store: Store) -> None:
    for run_id in run_ids:
        try:
            execute_run(run_id, store)
        except Exception as exc:
            with contextlib.suppress(Exception):
                store.update_run(
                    run_id, status="error", error_message=f"{type(exc).__name__}: {exc}", finished_at=now_iso()
                )


def _run_plan(store: Store, suite_key: str, system_id: str | None, account_id: str | None):
    if suite_key != "all" and suite_key not in SUITES:
        raise ValueError(f"未知测试套件：{suite_key}")
    if account_id and suite_key in ("unit", "perf"):
        raise ValueError("此套件不使用测试账号")
    system, _ = _resolve_run_selection(store, system_id, account_id)
    if suite_key != "all":
        return [suite_key], system["id"] if system else None
    keys = [key for key in SUITE_KEYS if suite_for_system(SUITES[key], system) is not None]
    if not keys:
        raise ValueError(f"{system['name']}尚未配置可运行的测试套件")
    return keys, system["id"] if system else None


def submit_runs(
    store: Store, suite_key: str, trigger_type: str = "web", system_id: str | None = None,
    erp_account_id: str | None = None,
) -> list[str]:
    """Web/API 入口：创建排队记录并在后台线程中执行，调用方立即返回。"""
    keys, system_id = _run_plan(store, suite_key, system_id, erp_account_id)
    with _SUBMIT_LOCK:
        if store.get_active_runs():
            raise BusyError("已有测试正在执行，请等待当前任务完成后再试。")
        run_ids = [
            create_queued_run(
                store, key, trigger_type, system_id,
                erp_account_id if key not in ("unit", "perf") else None,
            )
            for key in keys
        ]
        thread = threading.Thread(
            target=_run_worker, args=(run_ids, store), daemon=True, name=f"testflow-worker-{run_ids[0]}"
        )
        thread.start()
    return run_ids


def run_suites_sync(
    store: Store, suite_key: str, trigger_type: str = "cli", system_id: str | None = None,
    erp_account_id: str | None = None,
) -> list[str]:
    """CLI 入口：逐个创建并同步执行，执行完一个再开始下一个。"""
    keys, system_id = _run_plan(store, suite_key, system_id, erp_account_id)
    run_ids: list[str] = []
    for key in keys:
        account_id = erp_account_id if key not in ("unit", "perf") else None
        run_id = (
            create_queued_run(store, key, trigger_type, system_id, account_id)
            if system_id or account_id
            else create_queued_run(store, key, trigger_type)
        )
        execute_run(run_id, store)
        run_ids.append(run_id)
    return run_ids
