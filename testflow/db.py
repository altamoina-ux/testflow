"""SQLite 持久化：执行记录、用例明细与统计查询。"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import config
from .utils import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    suite TEXT NOT NULL,
    suite_name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    trigger_type TEXT NOT NULL DEFAULT 'web',
    status TEXT NOT NULL DEFAULT 'queued',
    target_url TEXT,
    system_id TEXT,
    system_name TEXT,
    environment TEXT,
    run_config_json TEXT,
    erp_account_id TEXT,
    erp_account_name TEXT,
    erp_username TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    duration_ms INTEGER,
    total INTEGER NOT NULL DEFAULT 0,
    passed INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    pass_rate REAL,
    report_path TEXT,
    artifacts_dir TEXT,
    metrics_json TEXT,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    display_name TEXT,
    classname TEXT,
    status TEXT NOT NULL DEFAULT 'passed',
    duration_ms REAL NOT NULL DEFAULT 0,
    message TEXT,
    file TEXT
);

CREATE INDEX IF NOT EXISTS idx_runs_suite_created ON runs(suite, created_at);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);
CREATE INDEX IF NOT EXISTS idx_cases_run ON cases(run_id);

CREATE TABLE IF NOT EXISTS systems (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    environment TEXT NOT NULL DEFAULT '默认环境',
    health_path TEXT NOT NULL DEFAULT '/health',
    suite_dir TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS erp_accounts (
    id TEXT PRIMARY KEY,
    system_id TEXT,
    name TEXT NOT NULL,
    username TEXT NOT NULL,
    role_id TEXT NOT NULL DEFAULT '1',
    password_env_var TEXT NOT NULL DEFAULT 'ERP_PASSWORD',
    password_encrypted TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_systems_enabled ON systems(enabled);

CREATE TABLE IF NOT EXISTS agent_tasks (
    id TEXT PRIMARY KEY,
    request_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    action TEXT NOT NULL DEFAULT 'answer',
    system_id TEXT,
    account_id TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    result_json TEXT,
    error_message TEXT
);

CREATE INDEX IF NOT EXISTS idx_agent_tasks_created ON agent_tasks(created_at);
"""

RUN_COLUMNS = (
    "id",
    "suite",
    "suite_name",
    "category",
    "trigger_type",
    "status",
    "target_url",
    "system_id",
    "system_name",
    "environment",
    "run_config_json",
    "erp_account_id",
    "erp_account_name",
    "erp_username",
    "created_at",
    "started_at",
    "finished_at",
    "duration_ms",
    "total",
    "passed",
    "failed",
    "errors",
    "skipped",
    "pass_rate",
    "report_path",
    "artifacts_dir",
    "metrics_json",
    "error_message",
)

_UPDATABLE = set(RUN_COLUMNS) - {"id", "created_at"}


def _status_of(case: Any) -> str:
    if isinstance(case, dict):
        return str(case.get("status") or "")
    return str(getattr(case, "status", "") or "")


def _run_from_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    try:
        item["metrics"] = json.loads(item["metrics_json"]) if item.get("metrics_json") else None
    except (TypeError, ValueError):
        item["metrics"] = None
    return item


class Store:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 30000")
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            pass
        return conn

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        with self._conn() as conn:
            conn.executescript(SCHEMA)
            # 兼容 0.1.0 已存在的 SQLite 文件。SQLite 不会因为 CREATE TABLE
            # 的新字段自动迁移，所以启动时补齐新增列。
            columns = {row[1] for row in conn.execute("PRAGMA table_info(runs)")}
            for name, definition in (
                ("system_id", "TEXT"),
                ("system_name", "TEXT"),
                ("environment", "TEXT"),
                ("run_config_json", "TEXT"),
                ("erp_account_id", "TEXT"),
                ("erp_account_name", "TEXT"),
                ("erp_username", "TEXT"),
            ):
                if name not in columns:
                    conn.execute(f"ALTER TABLE runs ADD COLUMN {name} {definition}")
            account_columns = {row[1] for row in conn.execute("PRAGMA table_info(erp_accounts)")}
            if "password_encrypted" not in account_columns:
                conn.execute("ALTER TABLE erp_accounts ADD COLUMN password_encrypted TEXT")
            if "system_id" not in account_columns:
                conn.execute("ALTER TABLE erp_accounts ADD COLUMN system_id TEXT")

    # ---------------------------------------------------------------- runs
    def create_run(self, data: dict[str, Any]) -> None:
        record: dict[str, Any] = {
            "trigger_type": "web",
            "status": "queued",
            "created_at": now_iso(),
            "total": 0,
            "passed": 0,
            "failed": 0,
            "errors": 0,
            "skipped": 0,
        }
        record.update({k: v for k, v in data.items() if k in RUN_COLUMNS})
        if not record.get("id") or not record.get("suite") or not record.get("suite_name"):
            raise ValueError("create_run 需要 id、suite、suite_name")
        columns = [k for k in record if k in RUN_COLUMNS]
        placeholders = ", ".join("?" for _ in columns)
        sql = f"INSERT INTO runs ({', '.join(columns)}) VALUES ({placeholders})"
        with self._conn() as conn:
            conn.execute(sql, [record[k] for k in columns])

    def update_run(self, run_id: str, **fields: Any) -> None:
        if "metrics" in fields and "metrics_json" not in fields:
            metrics = fields.pop("metrics")
            fields["metrics_json"] = json.dumps(metrics, ensure_ascii=False) if metrics is not None else None
        clean = {k: v for k, v in fields.items() if k in _UPDATABLE}
        if not clean:
            return
        assignments = ", ".join(f"{key} = ?" for key in clean)
        with self._conn() as conn:
            conn.execute(f"UPDATE runs SET {assignments} WHERE id = ?", [*clean.values(), run_id])

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return _run_from_row(row) if row else None

    def list_runs(
        self,
        limit: int = 100,
        *,
        suite: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if suite:
            where.append("suite = ?")
            args.append(suite)
        if status:
            where.append("status = ?")
            args.append(status)
        sql = "SELECT * FROM runs"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        args.append(int(limit))
        with self._conn() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [_run_from_row(r) for r in rows]

    def latest_runs_by_suite(
        self, *, scoped: bool = False, system_id: str | None = None, account_id: str | None = None
    ) -> dict[str, dict[str, Any]]:
        filters = ""
        parameters: list[str | None] = []
        if scoped:
            filters = " AND r2.system_id IS ?"
            parameters.append(system_id)
        if account_id:
            filters += " AND (r2.suite NOT IN ('api', 'ui') OR r2.erp_account_id = ?)"
            parameters.append(account_id)
        sql = (
            "SELECT * FROM runs r WHERE r.rowid = ("
            "SELECT r2.rowid FROM runs r2 WHERE r2.suite = r.suite"
            f"{filters} ORDER BY r2.created_at DESC, r2.rowid DESC LIMIT 1)"
        )
        with self._conn() as conn:
            rows = conn.execute(sql, parameters).fetchall()
        return {row["suite"]: _run_from_row(row) for row in rows}

    def get_active_runs(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM runs WHERE status IN ('queued', 'running') ORDER BY rowid"
            ).fetchall()
        return [_run_from_row(r) for r in rows]

    def mark_interrupted(self) -> int:
        with self._conn() as conn:
            cursor = conn.execute(
                "UPDATE runs SET status = 'error', "
                "error_message = COALESCE(error_message, '服务重启，执行被中断'), "
                "finished_at = COALESCE(finished_at, ?) "
                "WHERE status IN ('queued', 'running')",
                (now_iso(),),
            )
            return cursor.rowcount

    def overview_stats(self, limit: int = 20) -> dict[str, Any]:
        with self._conn() as conn:
            total_runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            active = conn.execute(
                "SELECT COUNT(*) FROM runs WHERE status IN ('queued', 'running')"
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT status, passed, failed, errors, skipped, duration_ms FROM runs "
                "WHERE status IN ('passed', 'failed', 'error') "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        passed_cases = sum(int(r["passed"] or 0) for r in rows)
        failed_cases = sum(int(r["failed"] or 0) + int(r["errors"] or 0) for r in rows)
        executed = passed_cases + failed_cases
        durations = [r["duration_ms"] for r in rows if r["duration_ms"] is not None]
        return {
            "total_runs": total_runs,
            "active": active,
            "recent_runs": len(rows),
            "pass_rate": round(passed_cases / executed * 100, 1) if executed else None,
            "passed_cases": passed_cases,
            "executed_cases": executed,
            "avg_duration_ms": int(sum(durations) / len(durations)) if durations else None,
            "failed_runs": sum(1 for r in rows if r["status"] in ("failed", "error")),
        }

    # --------------------------------------------------------------- cases
    def add_cases(self, run_id: str, cases: list[Any]) -> None:
        rows = []
        for seq, case in enumerate(cases):
            if dataclasses.is_dataclass(case):
                case = dataclasses.asdict(case)
            rows.append(
                (
                    run_id,
                    seq,
                    str(case.get("name") or "未命名用例"),
                    str(case.get("display_name") or case.get("name") or "未命名用例"),
                    case.get("classname") or "",
                    case.get("status") or "passed",
                    float(case.get("duration_ms") or 0),
                    case.get("message"),
                    case.get("file"),
                )
            )
        if not rows:
            return
        with self._conn() as conn:
            conn.executemany(
                "INSERT INTO cases (run_id, seq, name, display_name, classname, status, "
                "duration_ms, message, file) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

    def list_cases(self, run_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM cases WHERE run_id = ? ORDER BY seq, id", (run_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------- systems
    def list_systems(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM systems"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY enabled DESC, name COLLATE NOCASE, created_at"
        with self._conn() as conn:
            return [dict(row) for row in conn.execute(sql).fetchall()]

    def get_system(self, system_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM systems WHERE id = ?", (system_id,)).fetchone()
        return dict(row) if row else None

    def create_system(self, data: dict[str, Any]) -> None:
        record = {
            "id": data.get("id"),
            "name": data.get("name"),
            "base_url": data.get("base_url"),
            "environment": data.get("environment") or "默认环境",
            "health_path": data.get("health_path") or "/health",
            "suite_dir": data.get("suite_dir") or None,
            "enabled": 1 if data.get("enabled", True) else 0,
            "created_at": data.get("created_at") or now_iso(),
            "updated_at": data.get("updated_at") or now_iso(),
        }
        if not record["id"] or not record["name"] or not record["base_url"]:
            raise ValueError("create_system 需要 id、name、base_url")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO systems (id, name, base_url, environment, health_path, suite_dir, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                tuple(record.values()),
            )

    def update_system(self, system_id: str, **fields: Any) -> None:
        allowed = {"name", "base_url", "environment", "health_path", "suite_dir", "enabled"}
        clean = {key: value for key, value in fields.items() if key in allowed}
        clean["updated_at"] = now_iso()
        assignments = ", ".join(f"{key} = ?" for key in clean)
        with self._conn() as conn:
            conn.execute(f"UPDATE systems SET {assignments} WHERE id = ?", [*clean.values(), system_id])

    def delete_system(self, system_id: str) -> bool:
        with self._conn() as conn:
            cursor = conn.execute("DELETE FROM systems WHERE id = ?", (system_id,))
            return cursor.rowcount > 0

    # ----------------------------------------------------------- ERP accounts
    def list_erp_accounts(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM erp_accounts"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY enabled DESC, name COLLATE NOCASE, created_at"
        with self._conn() as conn:
            return [dict(row) for row in conn.execute(sql).fetchall()]

    def get_erp_account(self, account_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM erp_accounts WHERE id = ?", (account_id,)).fetchone()
        return dict(row) if row else None

    def create_erp_account(self, data: dict[str, Any]) -> None:
        record = {
            "id": data.get("id"),
            "system_id": data.get("system_id"),
            "name": data.get("name"),
            "username": data.get("username"),
            "role_id": data.get("role_id") or "1",
            "password_env_var": data.get("password_env_var") or "ERP_PASSWORD",
            "password_encrypted": data.get("password_encrypted"),
            "enabled": 1 if data.get("enabled", True) else 0,
            "created_at": data.get("created_at") or now_iso(),
            "updated_at": data.get("updated_at") or now_iso(),
        }
        if not record["id"] or not record["name"] or not record["username"]:
            raise ValueError("create_erp_account 需要 id、name、username")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO erp_accounts (id, system_id, name, username, role_id, password_env_var, password_encrypted, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", tuple(record.values())
            )

    def list_test_accounts(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        return self.list_erp_accounts(enabled_only=enabled_only)

    def get_test_account(self, account_id: str) -> dict[str, Any] | None:
        return self.get_erp_account(account_id)

    def create_test_account(self, data: dict[str, Any]) -> None:
        self.create_erp_account(data)

    def delete_test_account(self, account_id: str) -> bool:
        return self.delete_erp_account(account_id)

    # -------------------------------------------------------------- agent
    def create_agent_task(self, data: dict[str, Any]) -> None:
        record = {
            "id": data.get("id"),
            "request_text": data.get("request_text") or "",
            "status": data.get("status") or "queued",
            "action": data.get("action") or "answer",
            "system_id": data.get("system_id"),
            "account_id": data.get("account_id"),
            "created_at": data.get("created_at") or now_iso(),
            "started_at": data.get("started_at"),
            "finished_at": data.get("finished_at"),
            "result_json": json.dumps(data.get("result"), ensure_ascii=False)
            if data.get("result") is not None else None,
            "error_message": data.get("error_message"),
        }
        if not record["id"]:
            raise ValueError("create_agent_task 需要 id")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO agent_tasks (id, request_text, status, action, system_id, account_id, created_at, "
                "started_at, finished_at, result_json, error_message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                tuple(record.values()),
            )

    def update_agent_task(self, task_id: str, **fields: Any) -> None:
        if "result" in fields and "result_json" not in fields:
            fields["result_json"] = json.dumps(fields.pop("result"), ensure_ascii=False)
        allowed = {
            "status", "action", "system_id", "account_id", "started_at", "finished_at",
            "result_json", "error_message",
        }
        clean = {key: value for key, value in fields.items() if key in allowed}
        if not clean:
            return
        assignments = ", ".join(f"{key} = ?" for key in clean)
        with self._conn() as conn:
            conn.execute(f"UPDATE agent_tasks SET {assignments} WHERE id = ?", [*clean.values(), task_id])

    def get_agent_task(self, task_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM agent_tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        try:
            item["result"] = json.loads(item["result_json"]) if item.get("result_json") else None
        except (TypeError, ValueError):
            item["result"] = None
        return item

    def list_agent_tasks(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_tasks ORDER BY created_at DESC, rowid DESC LIMIT ?", (int(limit),)
            ).fetchall()
        return [dict(row) for row in rows]

    def update_erp_account_password(self, account_id: str, password_encrypted: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE erp_accounts SET password_encrypted = ?, updated_at = ? WHERE id = ?",
                (password_encrypted, now_iso(), account_id),
            )

    def update_test_account(self, account_id: str, **fields: Any) -> None:
        allowed = {"system_id", "name", "username", "role_id", "password_env_var", "enabled"}
        clean = {key: value for key, value in fields.items() if key in allowed}
        if not clean:
            return
        clean["updated_at"] = now_iso()
        assignments = ", ".join(f"{key} = ?" for key in clean)
        with self._conn() as conn:
            conn.execute(f"UPDATE erp_accounts SET {assignments} WHERE id = ?", [*clean.values(), account_id])

    def delete_erp_account(self, account_id: str) -> bool:
        with self._conn() as conn:
            cursor = conn.execute("DELETE FROM erp_accounts WHERE id = ?", (account_id,))
            return cursor.rowcount > 0


def default_store() -> Store:
    config.ensure_dirs()
    store = Store(config.DB_PATH)
    store.init()
    return store

