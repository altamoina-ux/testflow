"""运行配置：所有路径都可以通过环境变量覆盖，方便接入 CI。"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _path_from_env(name: str, default: Path) -> Path:
    raw = os.environ.get(name)
    return Path(raw).expanduser().resolve() if raw else default.resolve()


DATA_DIR = _path_from_env("TESTFLOW_DATA_DIR", PROJECT_ROOT / "data")
ARTIFACTS_DIR = _path_from_env("TESTFLOW_ARTIFACTS_DIR", PROJECT_ROOT / "artifacts")
DB_PATH = _path_from_env("TESTFLOW_DB", DATA_DIR / "testflow.db")
RUNS_DIR = ARTIFACTS_DIR / "runs"
REPORTS_DIR = ARTIFACTS_DIR / "reports"

HOST = os.environ.get("TESTFLOW_HOST", "127.0.0.1")
PORT = int(os.environ.get("TESTFLOW_PORT", "8600"))
DEMO_PORT = int(os.environ.get("TESTFLOW_DEMO_PORT", "8601"))
TIMEZONE = os.environ.get("TESTFLOW_TZ", "Asia/Shanghai")

PYTEST_TIMEOUT_SECONDS = int(os.environ.get("TESTFLOW_PYTEST_TIMEOUT", "300"))

# 真实系统接入：ERP 只读套件。密码只从环境变量读取，不写入仓库或产物。
ERP_BASE_URL_DEFAULT = "http://172.18.20.158"


def erp_settings() -> dict[str, object]:
    """当前生效的 ERP 连接参数（动态读取环境变量，便于测试与重启后切换目标）。"""
    try:
        timeout = float(os.environ.get("ERP_TIMEOUT", "20"))
    except ValueError:
        timeout = 20.0
    return {
        "base_url": os.environ.get("ERP_BASE_URL", ERP_BASE_URL_DEFAULT).strip().rstrip("/"),
        "username": os.environ.get("ERP_USERNAME", "admin").strip(),
        "password": os.environ.get("ERP_PASSWORD", ""),
        "role_id": os.environ.get("ERP_ROLE_ID", "1").strip(),
        "timeout": timeout,
    }


def erp_missing_settings() -> list[str]:
    """返回缺失的必填环境变量名；用户名与地址有安全的默认值。"""
    current = erp_settings()
    missing: list[str] = []
    if not current["base_url"]:
        missing.append("ERP_BASE_URL")
    if not current["username"]:
        missing.append("ERP_USERNAME")
    if not current["password"]:
        missing.append("ERP_PASSWORD")
    return missing


def ensure_dirs() -> None:
    for directory in (DATA_DIR, DB_PATH.parent, ARTIFACTS_DIR, RUNS_DIR, REPORTS_DIR):
        directory.mkdir(parents=True, exist_ok=True)
