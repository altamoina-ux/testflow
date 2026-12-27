"""独立 HTML 报告生成与模板过滤器（Web 控制台复用同一套过滤器）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import __version__, config
from .charts import perf_charts
from .utils import human_duration, human_size, local_dt, now_iso

TEMPLATE_DIR = Path(__file__).resolve().parent / "web" / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"

STATUS_LABELS = {
    "passed": "通过",
    "failed": "失败",
    "error": "错误",
    "running": "运行中",
    "queued": "排队中",
    "skipped": "跳过",
}
TRIGGER_LABELS = {"cli": "命令行", "web": "控制台", "ci": "CI"}


def status_label(value: Any) -> str:
    return STATUS_LABELS.get(str(value), str(value))


def trigger_label(value: Any) -> str:
    return TRIGGER_LABELS.get(str(value), str(value))


FILTERS = {
    "localtime": local_dt,
    "duration": human_duration,
    "filesize": human_size,
    "status_label": status_label,
    "trigger_label": trigger_label,
}


def template_env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters.update(FILTERS)
    env.globals.update({"APP_VERSION": __version__, "TIMEZONE": config.TIMEZONE})
    return env


def build_report(run: dict[str, Any], cases: list[dict[str, Any]], out_path: Path) -> Path:
    """把一次运行渲染为可离线打开的独立 HTML 报告。"""
    env = template_env()
    metrics = run.get("metrics") or {}
    is_perf = metrics.get("kind") == "perf"
    scenarios = metrics.get("scenarios") or [] if is_perf else []
    charts = perf_charts(scenarios) if is_perf else {}
    report_css = (STATIC_DIR / "report.css").read_text(encoding="utf-8")
    html = env.get_template("report.html").render(
        run=run,
        cases=cases,
        is_perf=is_perf,
        scenarios=scenarios,
        charts=charts,
        generated_at=local_dt(now_iso()),
        artifact_list=run.get("artifacts") or [],
        report_css=report_css,
    )
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path
