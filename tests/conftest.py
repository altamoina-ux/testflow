"""平台自测公共 fixtures。"""

from __future__ import annotations

import pytest

from testflow import config


@pytest.fixture()
def isolated_config(tmp_path, monkeypatch):
    """把数据、产物与报告目录重定向到临时目录，避免平台自测污染真实运行记录。"""
    data = tmp_path / "data"
    artifacts = tmp_path / "artifacts"
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "DB_PATH", data / "testflow.db")
    monkeypatch.setattr(config, "ARTIFACTS_DIR", artifacts)
    monkeypatch.setattr(config, "RUNS_DIR", artifacts / "runs")
    monkeypatch.setattr(config, "REPORTS_DIR", artifacts / "reports")
    config.ensure_dirs()
    return artifacts
