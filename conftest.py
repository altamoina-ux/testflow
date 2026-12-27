"""公共 pytest fixtures：优先使用外部注入的 TESTFLOW_BASE_URL，否则自启一个示例被测系统。"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent


def pytest_collection_modifyitems(items):
    """把测试函数首行中文 docstring 记录为 JUnit 展示标题（参数化用例追加参数 id）。"""
    for item in items:
        obj = getattr(item, "obj", None)
        doc = (getattr(obj, "__doc__", None) or "").strip() if obj is not None else ""
        if not doc:
            continue
        title = doc.splitlines()[0].strip()
        callspec = getattr(item, "callspec", None)
        if callspec is not None:
            suffix = callspec.id
            if not suffix.strip() or not suffix.isprintable() or suffix != suffix.strip():
                suffix = ascii(suffix)
            title = f"{title} · {suffix}"
        item.user_properties.append(("title", title))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def sut_url():
    """被测系统地址。TestFlow 运行器会通过环境变量传入一次运行的独立实例。"""
    external = os.environ.get("TESTFLOW_BASE_URL", "").strip()
    if external:
        yield external.rstrip("/")
        return

    artifacts = os.environ.get("TESTFLOW_ARTIFACTS_DIR")
    base_dir = Path(artifacts) if artifacts else ROOT / "artifacts" / "standalone"
    base_dir.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="sut-", dir=str(base_dir)))
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["TASKFLOW_SEED"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    log_path = run_dir / "sut.log"
    log_handle = open(log_path, "wb")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "demo_sut",
            "--port", str(port),
            "--db", str(run_dir / "demo_sut.db"),
            "--seed",
        ],
        cwd=str(ROOT),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )
    try:
        deadline = time.monotonic() + 20
        ready = False
        with httpx.Client(trust_env=False, timeout=1.0) as client:
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                try:
                    if client.get(url + "/health").status_code == 200:
                        ready = True
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.15)
        if not ready:
            log_handle.flush()
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
            raise RuntimeError(f"示例被测系统启动失败：{tail or '健康检查超时'}")
        yield url
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        log_handle.close()


@pytest.fixture()
def api_client(sut_url):
    with httpx.Client(base_url=sut_url, timeout=10.0, trust_env=False) as client:
        yield client


@pytest.fixture()
def created_task_ids(api_client):
    """登记测试中创建的任意任务，用例结束后统一删除，避免污染被测系统。"""
    ids: list[int] = []
    yield ids
    for task_id in ids:
        api_client.delete(f"/api/tasks/{task_id}")


@pytest.fixture()
def task_factory(api_client, created_task_ids):
    """通过 API 快速准备一条任务数据，并自动登记清理。"""

    def _create(**overrides):
        payload = {
            "title": f"测试任务 {uuid.uuid4().hex[:8]}",
            "description": "由自动化测试创建",
            "priority": "medium",
            "tag": "auto-test",
        }
        payload.update(overrides)
        response = api_client.post("/api/tasks", json=payload)
        assert response.status_code == 201, response.text
        task = response.json()
        created_task_ids.append(task["id"])
        return task

    return _create
