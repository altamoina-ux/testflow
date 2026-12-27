"""TaskFlow 的 FastAPI 应用：任务 CRUD 接口 + 静态页面。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator

from .rules import (
    PRIORITIES,
    STATUSES,
    normalize_description,
    normalize_due_date,
    normalize_priority,
    normalize_status,
    normalize_tag,
    normalize_title,
)
from .store import TaskStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _default_db_path() -> Path:
    raw = os.environ.get("TASKFLOW_DB")
    return Path(raw) if raw else Path(__file__).resolve().parent.parent / "data" / "demo_sut.db"


class TaskCreate(BaseModel):
    title: str
    description: str = ""
    priority: str = "medium"
    status: str = "todo"
    tag: str = ""
    due_date: str | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        return normalize_title(value)

    @field_validator("description")
    @classmethod
    def _description(cls, value: str) -> str:
        return normalize_description(value)

    @field_validator("priority")
    @classmethod
    def _priority(cls, value: str) -> str:
        return normalize_priority(value)

    @field_validator("status")
    @classmethod
    def _status(cls, value: str) -> str:
        return normalize_status(value)

    @field_validator("tag")
    @classmethod
    def _tag(cls, value: str) -> str:
        return normalize_tag(value)

    @field_validator("due_date")
    @classmethod
    def _due_date(cls, value: str | None) -> str | None:
        return normalize_due_date(value)


class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    priority: str | None = None
    status: str | None = None
    tag: str | None = None
    due_date: str | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("标题不能为 null")
        return normalize_title(value)

    @field_validator("description")
    @classmethod
    def _description(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("描述不能为 null")
        return normalize_description(value)

    @field_validator("priority")
    @classmethod
    def _priority(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("优先级不能为 null")
        return normalize_priority(value)

    @field_validator("status")
    @classmethod
    def _status(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("状态不能为 null")
        return normalize_status(value)

    @field_validator("tag")
    @classmethod
    def _tag(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("标签不能为 null")
        return normalize_tag(value)

    @field_validator("due_date")
    @classmethod
    def _due_date(cls, value: str | None) -> str | None:
        return normalize_due_date(value)


def create_app(db_path: str | Path | None = None, seed_tasks: bool | None = None) -> FastAPI:
    """创建 TaskFlow 应用；测试时可传入独立的数据库路径与 seed 开关。"""
    store = TaskStore(db_path or _default_db_path())
    if seed_tasks is None:
        flag = os.environ.get("TASKFLOW_SEED", "1").strip().lower()
        seed_tasks = flag not in ("0", "false", "no", "off", "")
    if seed_tasks:
        store.seed_if_empty()

    app = FastAPI(
        title="TaskFlow",
        version="1.0.0",
        description="TestFlow 附带的示例被测系统：一个轻量的任务管理应用。",
    )
    app.state.store = store

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/tasks/stats")
    def task_stats() -> dict[str, int]:
        return store.count_by_status()

    @app.get("/api/tasks")
    def list_tasks(
        status: str | None = Query(default=None),
        priority: str | None = Query(default=None),
        q: str | None = Query(default=None),
    ) -> dict[str, Any]:
        if status is not None and status not in STATUSES:
            raise HTTPException(status_code=422, detail="status 只能是 todo、doing、done")
        if priority is not None and priority not in PRIORITIES:
            raise HTTPException(status_code=422, detail="priority 只能是 low、medium、high")
        items = store.list_tasks(status=status, priority=priority, q=q)
        return {"items": items, "total": len(items), "stats": store.count_by_status()}

    @app.post("/api/tasks", status_code=201)
    def create_task(payload: TaskCreate, response: Response) -> dict[str, Any]:
        task = store.create_task(payload.model_dump())
        response.headers["Location"] = f"/api/tasks/{task['id']}"
        return task

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: int) -> dict[str, Any]:
        task = store.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        return task

    @app.put("/api/tasks/{task_id}")
    def update_task(task_id: int, payload: TaskUpdate) -> dict[str, Any]:
        changes = payload.model_dump(exclude_unset=True)
        task = store.update_task(task_id, changes)
        if task is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        return task

    @app.delete("/api/tasks/{task_id}", status_code=204)
    def delete_task(task_id: int) -> Response:
        if not store.delete_task(task_id):
            raise HTTPException(status_code=404, detail="任务不存在")
        return Response(status_code=204)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html; charset=utf-8")

    return app
