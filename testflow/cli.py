"""TestFlow 命令行入口：serve / run / list / doctor。"""

from __future__ import annotations

import argparse
import importlib
import shutil
import sys
import time
from pathlib import Path

from . import __version__, config
from .db import default_store
from .suites import SUITES, SUITE_KEYS
from .utils import resolve_project_path


def _shorten(text: object, limit: int = 160) -> str:
    compact = " ".join(str(text or "").split())
    return compact if len(compact) <= limit else compact[: limit - 1] + "…"


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn
    from .web.app import create_app

    app = create_app(start_demo=not args.no_demo)
    print(f"TestFlow 控制台：http://{args.host}:{args.port}", flush=True)
    if args.no_demo:
        print("示例被测系统：不自动启动（--no-demo）", flush=True)
    else:
        print(f"示例被测系统：http://127.0.0.1:{config.DEMO_PORT}（随控制台自动运行，按 Ctrl+C 停止）", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .runner import run_suites_sync

    store = default_store()
    started = time.perf_counter()
    if args.suite == "all":
        if args.system_id or args.erp_account_id:
            print("▶ 运行目标系统已配置的测试套件", flush=True)
        else:
            print("▶ 依次运行全部测试套件：" + " → ".join(SUITES[key].name for key in SUITE_KEYS), flush=True)
    else:
        print(f"▶ 运行【{SUITES[args.suite].name}】", flush=True)
    try:
        run_ids = run_suites_sync(
            store, args.suite, trigger_type="cli", system_id=args.system_id,
            erp_account_id=args.erp_account_id,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    all_ok = True
    failed_suites: list[str] = []
    for run_id in run_ids:
        run = store.get_run(run_id)
        if run is None:
            print(f"✗ 运行记录丢失：{run_id}")
            all_ok = False
            continue
        ok = run["status"] == "passed"
        all_ok = all_ok and ok
        if not ok:
            failed_suites.append(run["suite_name"])
        duration = f"{run['duration_ms'] / 1000:.2f}s" if run["duration_ms"] is not None else "—"
        print(
            f"{'✓' if ok else '✗'} [{str(run['status']).upper()}] {run['suite_name']} · "
            f"{run['passed']}/{run['total']} 通过 · {duration} · {run['id']}",
            flush=True,
        )
        if run.get("error_message"):
            print("   错误：" + _shorten(run["error_message"], 400))
        if not ok:
            failing = [case for case in store.list_cases(run_id) if case["status"] in ("failed", "error")]
            for case in failing[:8]:
                message = _shorten(case.get("message") or "", 180)
                print(f"   - {case['display_name']}" + (f" — {message}" if message else ""))
            if len(failing) > 8:
                print(f"   … 另有 {len(failing) - 8} 个未通过用例，详见报告")
        if run.get("report_path"):
            print("   报告：" + str(resolve_project_path(run["report_path"])))

    elapsed = time.perf_counter() - started
    if all_ok:
        print(f"全部完成：{len(run_ids)} 个套件全部通过，总耗时 {elapsed:.1f}s")
    else:
        names = "、".join(failed_suites) or "未知"
        print(f"执行结束：{len(failed_suites)}/{len(run_ids)} 个套件未通过（{names}），总耗时 {elapsed:.1f}s")
    return 0 if all_ok else 1


def cmd_list(args: argparse.Namespace) -> int:
    store = default_store()
    runs = store.list_runs(limit=args.limit)
    if not runs:
        print("还没有执行记录。运行 `python -m testflow run all` 开始第一次测试。")
        return 0
    print(f"最近 {len(runs)} 次执行（最新在前）：")
    for run in runs:
        label = {"passed": "通过", "failed": "失败", "error": "错误", "running": "运行中", "queued": "排队中"}.get(
            run["status"], run["status"]
        )
        duration = f"{run['duration_ms'] / 1000:.2f}s" if run["duration_ms"] is not None else "—"
        print(
            f"  {run['id']}  {run['suite_name']:<8}  {label:<4}  "
            f"{run['passed']}/{run['total']} 通过  {duration:>8}  {run['created_at'][:19].replace('T', ' ')} UTC"
        )
    return 0


def _find_browser() -> str | None:
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("chromium"),
        shutil.which("google-chrome"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def cmd_doctor(args: argparse.Namespace) -> int:
    ok = True

    def check(label: str, passed: bool, hint: str = "") -> None:
        nonlocal ok
        ok = ok and passed
        print(("  ✓ " if passed else "  ✗ ") + label + (f"——{hint}" if hint and not passed else ""))

    print(f"TestFlow {__version__} · Python {sys.version.split()[0]} · {sys.executable}")
    for name in ("fastapi", "uvicorn", "httpx", "jinja2", "pydantic", "yaml", "pytest", "playwright"):
        try:
            module = importlib.import_module(name)
            version = getattr(module, "__version__", None) or "已安装"
            check(f"依赖 {name} {version}", True)
        except Exception as exc:  # noqa: BLE001
            check(f"依赖 {name}", False, f"缺失：{exc}。请执行 pip install -r requirements.txt")
    try:
        from .perf import load_scenarios

        scenarios = load_scenarios(resolve_project_path(SUITES["perf"].path))
        check(f"性能场景 YAML 可解析（{len(scenarios)} 个场景）", True)
    except Exception as exc:  # noqa: BLE001
        check("性能场景 YAML 可解析", False, str(exc))
    try:
        from demo_sut.app import create_app as _demo_create_app  # noqa: F401

        check("示例被测系统 demo_sut 可导入", True)
    except Exception as exc:  # noqa: BLE001
        check("示例被测系统 demo_sut 可导入", False, str(exc))
    browser = _find_browser()
    check(
        f"Chromium 内核浏览器（{browser}）" if browser else "Chromium 内核浏览器（Edge / Chrome）",
        bool(browser),
        "未找到 Edge / Chrome；请安装浏览器后重试",
    )
    if ok:
        print("环境就绪 ✓ 下一步：python -m testflow run all  或  python -m testflow serve")
    else:
        print("环境不完整，请按上面的提示修复后重试。")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="testflow",
        description="TestFlow —— 接口 / 性能 / UI 自动化 / 单元测试 一体化自动化测试平台",
    )
    parser.add_argument("--version", action="version", version=f"TestFlow {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    p_serve = sub.add_parser("serve", help="启动 Web 控制台，并自动运行示例被测系统")
    p_serve.add_argument("--host", default=config.HOST, help="监听地址（默认 127.0.0.1）")
    p_serve.add_argument("--port", type=int, default=config.PORT, help="控制台端口（默认 8600）")
    p_serve.add_argument("--no-demo", action="store_true", help="不自动启动示例被测系统（适合对接外部被测系统）")
    p_serve.set_defaults(func=cmd_serve)

    p_run = sub.add_parser("run", help="运行测试套件（unit / api / ui / perf / erp / all）")
    p_run.add_argument(
        "suite",
        choices=[*SUITES, "all"],
        help="要运行的套件；all 仅运行四类内置套件，erp 为真实系统只读套件（需设置 ERP_PASSWORD）",
    )
    p_run.add_argument("--system-id", help="使用已配置的被测系统 ID（可在 Web 控制台“被测系统”页查看）")
    p_run.add_argument("--account-id", "--erp-account-id", dest="erp_account_id", help="使用已配置的测试账号 ID（可在 Web 控制台“测试账号”页查看）")
    p_run.set_defaults(func=cmd_run)

    p_list = sub.add_parser("list", help="查看最近的执行记录")
    p_list.add_argument("--limit", type=int, default=15, help="显示条数（默认 15）")
    p_list.set_defaults(func=cmd_list)

    p_doctor = sub.add_parser("doctor", help="检查运行环境、依赖与浏览器")
    p_doctor.set_defaults(func=cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    # Windows 下输出被重定向到管道时默认编码可能是 GBK，无法写出 ✓ / ▶ 等符号。
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\n已中断。")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
