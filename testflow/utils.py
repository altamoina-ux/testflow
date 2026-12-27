"""通用小工具：时间、编号、路径与展示格式。"""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import config


def now_iso() -> str:
    """当前 UTC 时间（ISO 8601，带时区偏移）。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_run_id() -> str:
    local = datetime.now(ZoneInfo(config.TIMEZONE))
    return "R" + local.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def new_system_id() -> str:
    local = datetime.now(ZoneInfo(config.TIMEZONE))
    return "S" + local.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def new_erp_account_id() -> str:
    local = datetime.now(ZoneInfo(config.TIMEZONE))
    return "A" + local.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def new_agent_task_id() -> str:
    local = datetime.now(ZoneInfo(config.TIMEZONE))
    return "T" + local.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def local_dt(value: Any, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    if not value:
        return "—"
    try:
        if isinstance(value, datetime):
            dt = value
        else:
            dt = datetime.fromisoformat(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo(config.TIMEZONE)).strftime(fmt)
    except Exception:
        return str(value)


def human_duration(ms: Any) -> str:
    if ms is None:
        return "—"
    ms = float(ms)
    if ms < 1000:
        return f"{ms:.0f} ms"
    seconds = ms / 1000
    if seconds < 60:
        return f"{seconds:.2f} s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{int(minutes)} 分 {seconds:.0f} 秒"
    hours, minutes = divmod(minutes, 60)
    return f"{int(hours)} 小时 {int(minutes)} 分"


def human_size(size: Any) -> str:
    if size is None:
        return "—"
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def resolve_project_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (config.PROJECT_ROOT / path)


def store_path(path: str | Path) -> str:
    """尽量存成相对项目根目录的路径，便于整体迁移。"""
    path = Path(path).resolve()
    try:
        return path.relative_to(config.PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)


def list_artifacts(directory: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not directory.exists():
        return items
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(directory).as_posix()
        if rel.startswith("tmp/"):
            continue
        if path.suffix in (".db", ".db-wal", ".db-shm"):
            continue
        items.append({"name": rel, "size": path.stat().st_size})
    return items


def shorten(text: str, limit: int = 140) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"

