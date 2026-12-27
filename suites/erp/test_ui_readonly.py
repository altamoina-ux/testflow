"""ERP 真实系统 UI 只读冒烟：登录页、登录落地、菜单与用户查询。"""

from __future__ import annotations

import re

from playwright.sync_api import expect

ROWS = ".el-table__body-wrapper .el-table__row"
TOTAL = ".el-pagination__total"


def _assert_clean(erp_page) -> None:
    assert erp_page.errors == [], "浏览器出现错误：\n" + "\n".join(erp_page.errors)


def test_login_page_renders_cleanly(erp_page):
    """登录页：标题、输入框与登录按钮正常，无错误、无横向溢出"""
    page = erp_page.page
    settings = erp_page.settings
    page.goto(str(settings["base_url"]).rstrip("/") + "/login", wait_until="domcontentloaded")
    username = page.locator("#username")
    password = page.locator("#password")
    expect(username).to_be_visible()
    assert "ERP（资源协同）管理平台" in page.title()
    assert (username.get_attribute("placeholder") or "").strip() == "请输入账号"
    assert password.get_attribute("type") == "password"
    assert (password.get_attribute("placeholder") or "").strip() == "请输入密码"
    sign_in = page.locator("#signIn")
    expect(sign_in).to_be_visible()
    assert "".join(sign_in.inner_text().split()) == "登录"
    assert page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    ) <= 1
    page.screenshot(path=str(erp_page.shots_dir / "erp-login.png"), full_page=True)
    _assert_clean(erp_page)


def test_admin_login_opens_user_management(logged_in_page):
    """登录：管理员进入用户管理并展示分页与用户数据"""
    page = logged_in_page.page
    expect(page).to_have_url(re.compile(r"/system/user"))
    body = page.locator("body").inner_text()
    assert "系统管理" in body and "用户管理" in body
    rows = page.locator(ROWS)
    expect(rows).to_have_count(10)
    expect(page.locator(TOTAL)).to_have_text(re.compile(r"共\s*11\s*条"))
    table_text = page.locator(".el-table__body-wrapper").inner_text()
    assert "CGZY01" in table_text and "采购专员" in table_text
    assert page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth"
    ) <= 1
    page.screenshot(path=str(logged_in_page.shots_dir / "erp-user-management.png"), full_page=True)
    _assert_clean(logged_in_page)


def test_sidebar_lists_business_modules(logged_in_page):
    """菜单巡检：侧栏包含系统管理与采购、销售、库存等业务模块"""
    page = logged_in_page.page
    menu = page.locator(
        ".sidebar-container .el-menu-item, .sidebar-container .el-submenu__title, "
        ".sidebar-container .el-sub-menu__title"
    )
    items = [text.strip() for text in menu.all_inner_texts() if text.strip()]
    combined = " | ".join(items)
    for expected in (
        "系统管理", "系统监控", "基础信息管理", "系统工具", "采购管理", "销售管理", "库存管理",
        "用户管理", "角色管理", "采购入库", "销售出库", "入库审核",
    ):
        assert expected in combined, f"侧栏菜单缺少 {expected}；实际菜单：{combined[:400]}"
    assert len(items) >= 20, f"侧栏菜单数量异常：{len(items)}"
    _assert_clean(logged_in_page)


def test_search_user_by_login_account(logged_in_page):
    """用户查询：按登录账号搜索 admin 只返回管理员一条记录"""
    page = logged_in_page.page
    rows = page.locator(ROWS)
    expect(rows).to_have_count(10)
    page.locator("input[placeholder='请输入登录账号查询']").fill("admin")
    page.locator("button", has_text="查询").first.click()
    expect(rows).to_have_count(1)
    expect(page.locator(TOTAL)).to_have_text(re.compile(r"共\s*1\s*条"))
    row_text = rows.first.inner_text()
    assert "admin" in row_text and "管理员" in row_text
    _assert_clean(logged_in_page)


def test_pagination_switches_to_second_page(logged_in_page):
    """分页：切换到第二页展示剩余记录并保持总数不变"""
    page = logged_in_page.page
    rows = page.locator(ROWS)
    expect(rows).to_have_count(10)
    first_page_first = rows.first.inner_text()
    total_text = page.locator(TOTAL).inner_text()
    match = re.search(r"\d+", total_text)
    assert match is not None, f"无法读取分页总数：{total_text}"
    total = int(match.group())
    assert total > 10
    second = page.locator(".el-pager li.number").filter(has_text=re.compile(r"^2$"))
    expect(second).to_have_count(1)
    second.click()
    expect(page.locator(".el-pager li.number.active")).to_have_text(re.compile(r"^\s*2\s*$"))
    expect(rows).to_have_count(total - 10)
    expect(page.locator(TOTAL)).to_have_text(re.compile(rf"共\s*{total}\s*条"))
    second_page_first = rows.first.inner_text()
    assert "XSZG" in second_page_first and "销售主管" in second_page_first
    assert second_page_first != first_page_first
    _assert_clean(logged_in_page)


def test_root_redirects_to_login_when_signed_out(erp_page):
    """访问控制：未登录访问首页会被重定向到登录页"""
    page = erp_page.page
    settings = erp_page.settings
    page.goto(str(settings["base_url"]).rstrip("/") + "/", wait_until="domcontentloaded")
    page.wait_for_url(re.compile(r"/login"), timeout=10000)
    expect(page.locator("#username")).to_be_visible()
    _assert_clean(erp_page)
