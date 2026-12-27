"""为被测系统生成可直接编辑的 API、UI 与性能测试骨架。"""

from __future__ import annotations

import re
from pathlib import Path

from . import config


TEMPLATES: dict[str, str] = {
    "README.md": """# 被测系统测试模板

这个目录由 TestFlow 生成，已绑定到一个被测系统配置。测试运行时会通过
`TESTFLOW_BASE_URL` 注入目标地址，API / UI 用例可以直接读取 `sut_url` fixture。

目录说明：

- `api/` 放置 httpx 接口测试
- `ui/` 放置 Playwright 浏览器测试
- `perf/scenarios.yaml` 放置性能场景和 SLA 阈值

请把示例断言替换为目标系统的实际契约。保存后，在控制台顶部选择该系统即可运行。
""",
    "api/conftest.py": '''"""API 模板夹具。"""

import os

import httpx
import pytest


@pytest.fixture(scope="session")
def sut_url():
    value = os.environ.get("TESTFLOW_BASE_URL", "").strip().rstrip("/")
    if not value:
        pytest.fail("缺少 TESTFLOW_BASE_URL，无法连接被测系统", pytrace=False)
    return value


@pytest.fixture(scope="session")
def test_account():
    return {
        "username": os.environ.get("TESTFLOW_ACCOUNT_USERNAME", ""),
        "password": os.environ.get("TESTFLOW_ACCOUNT_PASSWORD", ""),
        "role_id": os.environ.get("TESTFLOW_ACCOUNT_ROLE_ID", ""),
    }


@pytest.fixture()
def api_client(sut_url):
    with httpx.Client(base_url=sut_url, timeout=10.0, trust_env=False) as client:
        yield client
''',
    "api/test_health.py": '''"""目标系统 API 冒烟测试模板。"""

import os


def test_health_endpoint(api_client):
    """健康检查接口返回成功。"""
    path = os.environ.get("TESTFLOW_HEALTH_PATH", "/health")
    response = api_client.get(path)
    assert response.status_code == 200, response.text


def test_selected_account_is_available_when_configured(test_account):
    """所选测试账号的用户名和密码已注入本次运行。"""
    if not test_account["username"]:
        return
    assert test_account["password"], "当前账号未提供密码"
''',
    "ui/conftest.py": '''"""UI 模板夹具。"""

import os

import pytest
from playwright.sync_api import sync_playwright


@pytest.fixture(scope="session")
def sut_url():
    value = os.environ.get("TESTFLOW_BASE_URL", "").strip().rstrip("/")
    if not value:
        pytest.fail("缺少 TESTFLOW_BASE_URL，无法连接被测系统", pytrace=False)
    return value


@pytest.fixture(scope="session")
def test_account():
    return {
        "username": os.environ.get("TESTFLOW_ACCOUNT_USERNAME", ""),
        "password": os.environ.get("TESTFLOW_ACCOUNT_PASSWORD", ""),
        "role_id": os.environ.get("TESTFLOW_ACCOUNT_ROLE_ID", ""),
    }


@pytest.fixture(scope="session")
def browser():
    requested = os.environ.get("TESTFLOW_BROWSER_CHANNEL", "").strip()
    channels = [requested] if requested else ["msedge", "chrome", None]
    with sync_playwright() as playwright:
        browser = None
        errors = []
        for channel in channels:
            try:
                browser = playwright.chromium.launch(channel=channel, headless=True) if channel else playwright.chromium.launch(headless=True)
                break
            except Exception as exc:
                errors.append(f"{channel or 'bundled'}: {exc}")
        if browser is None:
            pytest.fail("无法启动 Chromium 浏览器：" + " | ".join(errors), pytrace=False)
        yield browser
        browser.close()


@pytest.fixture()
def page(browser):
    context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
    current = context.new_page()
    current.set_default_timeout(8000)
    try:
        yield current
    finally:
        context.close()
''',
    "ui/test_homepage.py": '''"""目标系统浏览器冒烟测试模板。"""


def test_homepage_loads(page, sut_url):
    """首页可以打开并有页面标题。"""
    response = page.goto(sut_url + "/", wait_until="domcontentloaded")
    assert response is not None and response.ok, f"首页访问失败：{response.status if response else '无响应'}"
    assert page.title().strip(), "页面标题为空"


def test_selected_account_is_available_when_configured(test_account):
    """所选测试账号的用户名和密码已注入本次运行。"""
    if not test_account["username"]:
        return
    assert test_account["password"], "当前账号未提供密码"
''',
    "perf/scenarios.yaml": """# 性能测试模板。请按目标系统实际接口修改 path、请求体和阈值。
scenarios:
  - id: health-read
    name: 健康检查读取
    description: 以低并发验证目标系统健康检查接口的基础响应能力。
    warmup_seconds: 1
    duration_seconds: 5
    concurrency: 2
    request_timeout_seconds: 5
    thresholds:
      error_rate_pct: 0
      p95_ms: 1000
      min_rps: 1
    steps:
      - name: 健康检查
        method: GET
        path: /health
        expect_status: [200]
""",
}


def _safe_component(value: str) -> str:
    value = re.sub(r"[^0-9A-Za-z_-]+", "-", value).strip("-")
    return value[:60] or "system"


def create_scaffold(system_id: str, system_name: str, health_path: str = "/health") -> tuple[Path, bool]:
    """创建系统测试骨架。返回目录和是否新建，已有目录不会覆盖。"""
    root = (config.PROJECT_ROOT / "suites" / "generated" / _safe_component(system_id)).resolve()
    root.parent.mkdir(parents=True, exist_ok=True)
    created = not root.exists()
    root.mkdir(parents=True, exist_ok=True)
    for relative, content in TEMPLATES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            rendered = content.replace("被测系统测试模板", f"{system_name} 测试模板")
            if relative == "perf/scenarios.yaml":
                rendered = rendered.replace("path: /health", f"path: {health_path}")
            path.write_text(rendered, encoding="utf-8")
    return root, created
