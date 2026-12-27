"""UI 自动化 fixtures：Playwright + Chromium（默认使用系统 Edge，可用 TESTFLOW_BROWSER_CHANNEL 覆盖）。"""

from __future__ import annotations

import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def screenshot_dir() -> Path:
    configured = os.environ.get("TESTFLOW_ARTIFACTS_DIR")
    base = Path(configured) if configured else PROJECT_ROOT / "artifacts" / "ui"
    target = base / "screenshots"
    target.mkdir(parents=True, exist_ok=True)
    return target


@pytest.fixture(scope="session")
def shots_dir() -> Path:
    return screenshot_dir()


@pytest.fixture(scope="session")
def browser():
    headless = os.environ.get("TESTFLOW_HEADED", "").lower() not in ("1", "true", "yes")
    requested = os.environ.get("TESTFLOW_BROWSER_CHANNEL", "").strip()
    candidates = [requested] if requested else ["msedge", "chrome", None]
    with sync_playwright() as playwright:
        launch_errors: list[str] = []
        browser = None
        for channel in candidates:
            try:
                if channel:
                    browser = playwright.chromium.launch(channel=channel, headless=headless)
                else:
                    browser = playwright.chromium.launch(headless=headless)
                break
            except Exception as exc:
                launch_errors.append(f"{channel or 'bundled'}: {str(exc).splitlines()[0]}")
        if browser is None:
            raise RuntimeError(
                "无法启动 Chromium 浏览器，可设置 TESTFLOW_BROWSER_CHANNEL=msedge 或 chrome。"
                + " | ".join(launch_errors)
            )
        yield browser
        browser.close()


def wait_loaded(page) -> None:
    page.wait_for_function(
        "() => { const meta = document.querySelector('#list-meta');"
        " return meta && meta.textContent.trim().length > 0; }"
    )


@pytest.fixture()
def app_page(browser, sut_url, shots_dir):
    context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
    page = context.new_page()
    page.set_default_timeout(8000)
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.on("pageerror", lambda exception: errors.append(str(exception)))
    page.goto(sut_url + "/", wait_until="domcontentloaded")
    wait_loaded(page)
    data = SimpleNamespace(page=page, errors=errors, shots_dir=shots_dir, base_url=sut_url)
    try:
        yield data
    finally:
        context.close()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """用例失败时自动保存整页截图，便于定位问题。"""
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" and report.failed:
        app_page = item.funcargs.get("app_page")
        if app_page is not None:
            try:
                safe_name = re.sub(r"[^0-9A-Za-z_-]+", "_", item.name)[:80] or "ui-failure"
                app_page.page.screenshot(path=str(app_page.shots_dir / f"FAILED-{safe_name}.png"), full_page=True)
            except Exception:
                pass

