"""Web 控制台使用的持久示例被测系统进程管理（默认 127.0.0.1:8601）。"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

from . import config
from .utils import now_iso


class DemoAppManager:
    def __init__(self, port: int, db_path: Path, log_path: Path):
        self.port = port
        self.db_path = Path(db_path)
        self.log_path = Path(log_path)
        self.proc: subprocess.Popen[bytes] | None = None
        self._log_file = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def is_healthy(self, timeout: float = 0.6) -> bool:
        try:
            with httpx.Client(trust_env=False, timeout=timeout) as client:
                return client.get(self.url + "/health").status_code == 200
        except httpx.HTTPError:
            return False

    def ensure_running(self) -> bool:
        """已有实例直接复用；否则启动一个带演示数据的持久实例。"""
        if self.is_healthy():
            return True
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["TASKFLOW_SEED"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = str(config.PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        try:
            self._log_file = open(self.log_path, "ab")
            self._log_file.write(f"\n--- TestFlow 启动示例被测系统 {now_iso()} ---\n".encode("utf-8"))
            self._log_file.flush()
        except OSError:
            self._log_file = None
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            [
                sys.executable, "-m", "demo_sut",
                "--port", str(self.port),
                "--db", str(self.db_path),
                "--seed",
            ],
            cwd=str(config.PROJECT_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=self._log_file if self._log_file is not None else subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                break
            if self.is_healthy(timeout=0.4):
                return True
            time.sleep(0.15)
        self.stop()
        return False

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

