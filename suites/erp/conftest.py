"""ERP 只读套件公共夹具：环境配置、登录会话、真实浏览器与失败截图。

凭据只来自环境变量（ERP_BASE_URL / ERP_USERNAME / ERP_PASSWORD / ERP_ROLE_ID），
不写入源码、不保存到产物。套件内所有用例都不得调用会改变业务数据的接口或按钮。
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from testflow import config


@pytest.fixture(scope="session")
def erp_settings() -> dict[str, Any]:
    missing = config.erp_missing_settings()
    if missing:
        pytest.fail(
            "缺少 ERP 只读测试配置："
            + "、".join(missing)
            + "。请设置环境变量后重试（例如 PowerShell：$env:ERP_PASSWORD='…'; pytest suites/erp）。",
            pytrace=False,
        )
    current = dict(config.erp_settings())
    current["api_base_url"] = str(current["base_url"]).rstrip("/") + "/prod-api"
    return current


@pytest.fixture(scope="session")
def api_client(erp_settings):
    with httpx.Client(
        base_url=erp_settings["api_base_url"],
        timeout=float(erp_settings["timeout"]),
        trust_env=False,
        follow_redirects=True,
    ) as client:
        yield client


@pytest.fixture(scope="session")
def login_payload(api_client, erp_settings):
    response = api_client.post(
        "/auth/login",
        json={
            "username": erp_settings["username"],
            "password": erp_settings["password"],
            "roleId": erp_settings["role_id"],
        },
    )
    assert response.status_code == 200, f"登录接口 HTTP 状态异常：{response.status_code}"
    payload = response.json()
    assert payload.get("code") == 200, f"登录失败：{payload.get('msg') or payload}"
    return payload


@pytest.fixture(scope="session")
def auth_headers(login_payload) -> dict[str, str]:
    token = (login_payload.get("data") or {}).get("access_token")
    assert isinstance(token, str) and len(token) >= 20, "登录响应缺少 access_token"
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = None
        launch_errors: list[str] = []
        for channel in ("msedge", "chrome"):
            try:
                browser = playwright.chromium.launch(channel=channel, headless=True)
                break
            except Exception as exc:  # 未安装该渠道浏览器时换下一个
                launch_errors.append(f"{channel}: {type(exc).__name__}")
        if browser is None:
            browser = playwright.chromium.launch(headless=True)
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture(scope="session")
def shots_dir() -> Path:
    artifacts_env = os.environ.get("TESTFLOW_ARTIFACTS_DIR")
    root = Path(artifacts_env) if artifacts_env else config.ARTIFACTS_DIR / "erp"
    path = root / "screenshots"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture()
def erp_page(browser, erp_settings, shots_dir):
    context = browser.new_context(
        viewport={"width": 1440, "height": 900},
        locale="zh-CN",
        ignore_https_errors=True,
    )
    page = context.new_page()
    page.set_default_timeout(8000)
    page.set_default_navigation_timeout(20000)
    errors: list[str] = []
    page.on(
        "console",
        lambda message: errors.append(f"console.{message.type}: {message.text}")
        if message.type == "error"
        else None,
    )
    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
    state = SimpleNamespace(
        page=page, context=context, errors=errors, settings=erp_settings, shots_dir=shots_dir
    )
    try:
        yield state
    finally:
        context.close()


@pytest.fixture()
def logged_in_page(erp_page):
    """通过真实登录页登录并等待用户管理表格出现；只执行登录本身（不写业务数据）。"""
    page = erp_page.page
    settings = erp_page.settings
    page.goto(str(settings["base_url"]).rstrip("/") + "/login", wait_until="domcontentloaded")
    page.wait_for_selector("#username")
    page.fill("#username", str(settings["username"]))
    page.fill("#password", str(settings["password"]))
    page.click("#signIn")
    page.wait_for_url(re.compile(r"/system/user"), timeout=20000)
    page.locator(".el-table__body-wrapper .el-table__row").first.wait_for(state="visible")
    return erp_page


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" and report.failed:
        state = getattr(item, "funcargs", {}).get("erp_page")
        if state is None:
            return
        try:
            if not state.page.is_closed():
                path = state.shots_dir / f"failed-{item.name}.png"
                state.page.screenshot(path=str(path), full_page=True)
                report.sections.append(("ERP failure screenshot", str(path)))
        except Exception as exc:  # 截图失败不影响原始断言结果
            report.sections.append(("ERP failure screenshot error", repr(exc)))
