"""TaskFlow 的 SQLite 数据访问层。"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from .rules import PRIORITIES, STATUSES

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'medium',
    status TEXT NOT NULL DEFAULT 'todo',
    tag TEXT NOT NULL DEFAULT '',
    due_date TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TaskStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 30000")
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------ seed
    def seed_if_empty(self) -> bool:
        """仅在表为空时写入演示任务；重复启动不会重复插入。"""
        with self._connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            if count:
                return False
            today = date.today()
            now = _now()
            samples = [
                ("整理本周迭代计划", "梳理需求池，确认下个迭代要交付的范围和优先级。", "high", "doing", "迭代", 1),
                ("补充接口自动化用例", "覆盖任务创建、更新、删除以及参数校验的异常路径。", "high", "todo", "质量", 2),
                ("回归登录与权限模块", "验证三种角色在任务列表和详情页的可见范围。", "medium", "todo", "质量", 3),
                ("评审新版看板设计稿", "确认状态列、卡片信息密度与移动端断点。", "medium", "todo", "设计", 4),
                ("更新发布说明", "补充本次版本的变更点与升级注意事项。", "low", "todo", "发布", 6),
                ("完成性能基线报告", "整理接口 P95 延迟与吞吐量基线，归档到团队文档。", "medium", "done", "性能", -1),
            ]
            conn.executemany(
                "INSERT INTO tasks (title, description, priority, status, tag, due_date, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (title, description, priority, status, tag,
                     (today + timedelta(days=days)).isoformat(), now, now)
                    for title, description, priority, status, tag, days in samples
                ],
            )
            return True

    # ------------------------------------------------------------------ CRUD
    def get_task(self, task_id: int) -> dict[str, Any] | None:
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return dict(row) if row else None

    def list_tasks(
        self,
        *,
        status: str | None = None,
        priority: str | None = None,
        q: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        args: list[Any] = []
        if status:
            clauses.append("status = ?")
            args.append(status)
        if priority:
            clauses.append("priority = ?")
            args.append(priority)
        keyword = (q or "").strip()
        if keyword:
            escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            clauses.append("(title LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\' OR tag LIKE ? ESCAPE '\\')")
            args.extend([like, like, like])
        sql = "SELECT * FROM tasks"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC"
        with self._connection() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [dict(row) for row in rows]

    def create_task(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        with self._connection() as conn:
            cursor = conn.execute(
                "INSERT INTO tasks (title, description, priority, status, tag, due_date, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    data["title"],
                    data.get("description", ""),
                    data.get("priority", "medium"),
                    data.get("status", "todo"),
                    data.get("tag", ""),
                    data.get("due_date"),
                    now,
                    now,
                ),
            )
            task_id = int(cursor.lastrowid)
        task = self.get_task(task_id)
        assert task is not None
        return task

    def update_task(self, task_id: int, changes: dict[str, Any]) -> dict[str, Any] | None:
        allowed = ("title", "description", "priority", "status", "tag", "due_date")
        fields = {key: value for key, value in changes.items() if key in allowed}
        with self._connection() as conn:
            exists = conn.execute("SELECT id FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not exists:
                return None
            assignments = ["updated_at = ?"]
            values: list[Any] = [_now()]
            for key, value in fields.items():
                assignments.append(f"{key} = ?")
                values.append(value)
            values.append(task_id)
            conn.execute(f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ?", values)
        return self.get_task(task_id)

    def delete_task(self, task_id: int) -> bool:
        with self._connection() as conn:
            cursor = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cursor.rowcount > 0

    def count_by_status(self) -> dict[str, int]:
        counts = {status: 0 for status in STATUSES}
        with self._connection() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status").fetchall()
        for row in rows:
            counts[row["status"]] = int(row["n"])
        return counts
