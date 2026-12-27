"""UI 自动化测试：真实浏览器驱动 TaskFlow 页面，覆盖核心用户流程与响应式布局。"""

from __future__ import annotations

import uuid

from playwright.sync_api import expect

from suites.ui.conftest import wait_loaded


def _total(page) -> int:
    return int(page.locator("#stat-total").inner_text().strip())


def test_homepage_loads_cleanly(app_page):
    """首页加载：标题、统计与空状态正确，无横向溢出"""
    page = app_page.page
    expect(page).to_have_title("TaskFlow · 任务管理")
    expect(page.locator("h1")).to_contain_text("理清楚")
    expect(page.locator("#form-panel")).to_be_hidden()
    expect(page.locator('[data-status-filter="all"]')).to_have_attribute("aria-pressed", "true")

    total = _total(page)
    expect(page.locator(".task-item")).to_have_count(total)
    expect(page.locator("#list-meta")).to_have_text(f"共 {total} 个任务")
    if total == 0:
        expect(page.locator("#empty-state")).to_be_visible()
    else:
        expect(page.locator("#empty-state")).to_be_hidden()

    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0, f"首页出现横向溢出：{overflow}px"
    assert app_page.errors == [], f"首页存在浏览器错误：{app_page.errors}"
    page.screenshot(path=str(app_page.shots_dir / "ui-01-home.png"), full_page=True)


def test_create_task_with_all_fields(app_page, api_client):
    """新建任务：完整表单流程并展示所有字段"""
    page = app_page.page
    title = f"UI 冒烟任务 {uuid.uuid4().hex[:6]}"
    before_total = _total(page)
    before_todo = int(page.locator("#stat-todo").inner_text().strip())

    page.locator("#open-form").click()
    expect(page.locator("#form-panel")).to_be_visible()
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "title-input"

    page.locator("#title-input").fill(title)
    page.locator("#desc-input").fill("验证新建任务的完整表单流程")
    page.locator("#priority-select").select_option("high")
    page.locator("#due-input").fill("2030-05-20")
    page.locator("#tag-input").fill("ui-e2e")
    page.locator("#submit-task").click()

    expect(page.locator("#form-panel")).to_be_hidden()
    card = page.locator(".task-item", has_text=title)
    expect(card).to_have_count(1)
    expect(card).to_have_attribute("data-status", "todo")
    expect(card.locator(".task-title")).to_have_text(title)
    expect(card.locator(".badge")).to_have_text("高优先级")
    expect(card.locator(".task-desc")).to_have_text("验证新建任务的完整表单流程")
    expect(card.locator(".task-tag")).to_have_text("#ui-e2e")
    expect(card.locator(".status-chip")).to_have_text("待办")
    expect(card.locator(".due")).to_have_text("截止 2030-05-20")
    expect(page.locator("#toast")).to_have_text("任务已创建")
    expect(page.locator("#stat-total")).to_have_text(str(before_total + 1))
    expect(page.locator("#stat-todo")).to_have_text(str(before_todo + 1))

    page.screenshot(path=str(app_page.shots_dir / "ui-02-task-created.png"), full_page=True)
    task_id = int(card.get_attribute("data-task-id"))
    assert api_client.delete(f"/api/tasks/{task_id}").status_code == 204
    assert app_page.errors == [], f"新建任务流程存在浏览器错误：{app_page.errors}"


def test_search_filters_tasks_in_real_time(app_page, task_factory):
    """搜索：实时筛选、无结果提示与清空恢复"""
    page = app_page.page
    token = f"srch{uuid.uuid4().hex[:6]}"
    first = task_factory(title=f"{token} 苹果采购计划", description="搜索测试 A", tag="search-a")
    second = task_factory(title=f"{token} 香蕉发布清单", description="搜索测试 B", tag="search-b")
    page.reload(wait_until="domcontentloaded")
    wait_loaded(page)

    search = page.locator("#search-input")
    search.fill(token)
    expect(page.locator(".task-item")).to_have_count(2)
    expect(page.locator("#list-meta")).to_have_text("找到 2 个任务")
    titles = sorted(text.strip() for text in page.locator(".task-item .task-title").all_inner_texts())
    assert titles == sorted([first["title"], second["title"]])
    page.screenshot(path=str(app_page.shots_dir / "ui-03-search.png"), full_page=True)

    search.fill("苹果采购")
    expect(page.locator(".task-item")).to_have_count(1)
    expect(page.locator(".task-title")).to_have_text(first["title"])
    expect(page.locator("#list-meta")).to_have_text("找到 1 个任务")

    search.fill("绝对不存在的关键字-" + token)
    expect(page.locator(".task-item")).to_have_count(0)
    expect(page.locator("#empty-state")).to_be_visible()
    expect(page.locator("#empty-state strong")).to_have_text("没有找到匹配的任务")
    expect(page.locator("#list-meta")).to_have_text("找到 0 个任务")

    search.fill("")
    total = _total(page)
    expect(page.locator(".task-item")).to_have_count(total)
    expect(page.locator("#list-meta")).to_have_text(f"共 {total} 个任务")
    expect(page.locator("#empty-state")).to_be_hidden() if total else expect(page.locator("#empty-state")).to_be_visible()
    assert app_page.errors == [], f"搜索流程存在浏览器错误：{app_page.errors}"


def test_toggle_completion_across_status_tabs(app_page, task_factory):
    """完成任务：状态切换、统计更新与状态标签页联动"""
    page = app_page.page
    title = f"UI 完成流转 {uuid.uuid4().hex[:6]}"
    task_factory(title=title, status="todo")
    page.reload(wait_until="domcontentloaded")
    wait_loaded(page)

    before_done = int(page.locator("#stat-done").inner_text().strip())
    card = page.locator(".task-item", has_text=title)
    expect(card).to_have_count(1)
    card.locator('[data-action="toggle"]').click()
    expect(card).to_have_attribute("data-status", "done")
    expect(card.locator(".status-chip")).to_have_text("已完成")
    expect(page.locator("#toast")).to_have_text(f"已完成「{title}」")
    expect(page.locator("#stat-done")).to_have_text(str(before_done + 1))

    done_tab = page.locator('[data-status-filter="done"]')
    done_tab.click()
    expect(done_tab).to_have_attribute("aria-pressed", "true")
    expect(page.locator('[data-status-filter="all"]')).to_have_attribute("aria-pressed", "false")
    expect(card).to_be_visible()
    expect(page.locator('.task-item:not([data-status="done"])')).to_have_count(0)
    statuses = page.locator(".task-item").evaluate_all("els => els.map(el => el.dataset.status)")
    assert statuses and set(statuses) == {"done"}, f"已完成标签页混入了其他状态：{statuses}"

    card.locator('[data-action="toggle"]').click()
    expect(page.locator("#toast")).to_have_text("已恢复为待办")
    expect(card).to_have_count(0)

    page.locator('[data-status-filter="all"]').click()
    expect(card).to_be_visible()
    expect(card).to_have_attribute("data-status", "todo")
    expect(card.locator(".status-chip")).to_have_text("待办")
    expect(page.locator("#stat-done")).to_have_text(str(before_done))
    assert app_page.errors == [], f"完成流转存在浏览器错误：{app_page.errors}"


def test_delete_task_from_card(app_page, task_factory, api_client):
    """删除任务：移除卡片、更新统计且接口返回 404"""
    page = app_page.page
    title = f"UI 删除验证 {uuid.uuid4().hex[:6]}"
    task = task_factory(title=title)
    page.reload(wait_until="domcontentloaded")
    wait_loaded(page)

    before_total = _total(page)
    card = page.locator(".task-item", has_text=title)
    expect(card).to_have_count(1)
    card.locator('[data-action="delete"]').click()
    expect(card).to_have_count(0)
    expect(page.locator("#toast")).to_have_text(f"已删除「{title}」")
    expect(page.locator("#stat-total")).to_have_text(str(before_total - 1))
    assert api_client.get(f"/api/tasks/{task['id']}").status_code == 404
    assert app_page.errors == [], f"删除流程存在浏览器错误：{app_page.errors}"


def test_empty_and_overlong_title_validation(app_page, api_client):
    """表单校验：空标题与超长标题被阻止并给出提示"""
    page = app_page.page
    before = api_client.get("/api/tasks").json()["total"]
    page.locator("#open-form").click()
    expect(page.locator("#form-panel")).to_be_visible()

    page.locator("#title-input").fill("   ")
    page.locator("#submit-task").click()
    expect(page.locator("#form-error")).to_be_visible()
    expect(page.locator("#form-error")).to_have_text("请输入任务标题。")
    expect(page.locator("#form-panel")).to_be_visible()

    page.locator("#title-input").fill("测" * 81)
    page.locator("#submit-task").click()
    expect(page.locator("#form-error")).to_have_text("标题不能超过 80 个字符。")
    expect(page.locator("#form-panel")).to_be_visible()
    page.screenshot(path=str(app_page.shots_dir / "ui-04-form-validation.png"), full_page=True)
    assert api_client.get("/api/tasks").json()["total"] == before, "前端校验失败时不应创建任务"

    page.keyboard.press("Escape")
    expect(page.locator("#form-panel")).to_be_hidden()
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "open-form"
    assert app_page.errors == [], f"表单校验流程存在浏览器错误：{app_page.errors}"


def test_status_tabs_filter_list(app_page, task_factory):
    """状态标签页：各状态筛选结果准确"""
    page = app_page.page
    token = uuid.uuid4().hex[:6]
    created = {
        status: task_factory(title=f"UI 状态筛选 {token} {status}", status=status)
        for status in ("todo", "doing", "done")
    }
    page.reload(wait_until="domcontentloaded")
    wait_loaded(page)

    for status, label in (("todo", "待办"), ("doing", "进行中"), ("done", "已完成")):
        tab = page.locator(f'[data-status-filter="{status}"]')
        tab.click()
        expect(tab).to_have_attribute("aria-pressed", "true")
        # 列表通过接口异步刷新：先等旧状态的任务从 DOM 中消失，再校验整张列表。
        expect(page.locator(f'.task-item:not([data-status="{status}"])')).to_have_count(0)
        card = page.locator(".task-item", has_text=created[status]["title"])
        expect(card).to_have_count(1)
        expect(card.locator(".status-chip")).to_have_text(label)
        statuses = page.locator(".task-item").evaluate_all("els => els.map(el => el.dataset.status)")
        assert set(statuses) == {status}, f"{status} 标签页出现了其他状态：{set(statuses)}"

    page.locator('[data-status-filter="all"]').click()
    for status in ("todo", "doing", "done"):
        expect(page.locator(".task-item", has_text=created[status]["title"])).to_have_count(1)
    assert app_page.errors == [], f"状态筛选存在浏览器错误：{app_page.errors}"


def test_mobile_viewport_layout(browser, sut_url, shots_dir):
    """移动端 390px：无横向溢出且表单在视口内"""
    context = browser.new_context(viewport={"width": 390, "height": 844}, locale="zh-CN")
    page = context.new_page()
    page.set_default_timeout(8000)
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.on("pageerror", lambda exception: errors.append(str(exception)))
    try:
        page.goto(sut_url + "/", wait_until="domcontentloaded")
        wait_loaded(page)
        overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 0, f"390px 视口下首页出现横向溢出：{overflow}px"
        expect(page.locator("#open-form")).to_be_visible()

        page.locator("#open-form").click()
        expect(page.locator("#form-panel")).to_be_visible()
        overflow_open = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        assert overflow_open <= 0, f"390px 视口下打开表单后出现横向溢出：{overflow_open}px"
        box = page.locator("#form-panel").evaluate(
            "el => { const r = el.getBoundingClientRect(); return {left: r.left, right: r.right, width: r.width}; }"
        )
        assert box["left"] >= -1 and box["right"] <= 391, f"表单超出移动端视口：{box}"
        assert box["width"] > 250
        expect(page.locator("#title-input")).to_be_visible()
        expect(page.locator("#submit-task")).to_be_visible()
        page.screenshot(path=str(shots_dir / "ui-05-mobile.png"), full_page=True)
        assert errors == [], f"移动端存在浏览器错误：{errors}"
    finally:
        context.close()
