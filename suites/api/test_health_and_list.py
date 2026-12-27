"""接口测试：健康检查、列表、统计与筛选。"""

from __future__ import annotations

import uuid

TASK_FIELDS = {"id", "title", "description", "priority", "status", "tag", "due_date", "created_at", "updated_at"}


def test_health_endpoint(api_client):
    """健康检查返回 ok"""
    response = api_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_task_list_matches_stats(api_client):
    """任务列表结构与统计一致"""
    response = api_client.get("/api/tasks")
    assert response.status_code == 200
    body = response.json()

    assert set(body) >= {"items", "total", "stats"}
    items = body["items"]
    assert isinstance(items, list)
    assert body["total"] == len(items)
    assert set(body["stats"]) == {"todo", "doing", "done"}
    assert sum(body["stats"].values()) == body["total"]
    for item in items:
        assert TASK_FIELDS <= set(item)
        assert item["status"] in {"todo", "doing", "done"}
        assert item["priority"] in {"low", "medium", "high"}
    ids = [item["id"] for item in items]
    assert ids == sorted(ids, reverse=True), "列表应按 id 倒序返回"


def test_filter_by_status(api_client, task_factory):
    """按状态筛选只返回对应状态"""
    doing_task = task_factory(title=f"接口筛选-进行中 {uuid.uuid4().hex[:6]}", status="doing")
    todo_task = task_factory(title=f"接口筛选-待办 {uuid.uuid4().hex[:6]}", status="todo")
    done_task = task_factory(title=f"接口筛选-完成 {uuid.uuid4().hex[:6]}", status="done")

    for status, expected in (("doing", doing_task), ("todo", todo_task), ("done", done_task)):
        response = api_client.get("/api/tasks", params={"status": status})
        assert response.status_code == 200
        body = response.json()
        assert body["items"], f"{status} 筛选结果不应为空"
        assert all(item["status"] == status for item in body["items"])
        assert expected["id"] in {item["id"] for item in body["items"]}
        assert body["total"] == len(body["items"])
        # stats 始终是全局统计，不受筛选影响
        all_stats = api_client.get("/api/tasks").json()["stats"]
        assert body["stats"] == all_stats


def test_filter_by_priority(api_client, task_factory):
    """按优先级筛选只返回对应优先级"""
    high = task_factory(title=f"接口筛选-高优 {uuid.uuid4().hex[:6]}", priority="high")
    low = task_factory(title=f"接口筛选-低优 {uuid.uuid4().hex[:6]}", priority="low")

    high_items = api_client.get("/api/tasks", params={"priority": "high"}).json()["items"]
    low_items = api_client.get("/api/tasks", params={"priority": "low"}).json()["items"]

    assert all(item["priority"] == "high" for item in high_items)
    assert all(item["priority"] == "low" for item in low_items)
    assert high["id"] in {item["id"] for item in high_items}
    assert low["id"] in {item["id"] for item in low_items}
    assert high["id"] not in {item["id"] for item in low_items}


def test_keyword_search_covers_title_and_description(api_client, task_factory):
    """关键字搜索覆盖标题与描述"""
    token = f"kw{uuid.uuid4().hex[:8]}"
    title_task = task_factory(title=f"搜索标题 {token}", description="普通描述")
    desc_task = task_factory(title="搜索描述任务", description=f"描述里包含 {token} 关键字")

    response = api_client.get("/api/tasks", params={"q": token})
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["items"]}
    assert ids == {title_task["id"], desc_task["id"]}


def test_keyword_search_combines_with_status(api_client, task_factory):
    """关键字搜索可与状态筛选组合"""
    token = f"mix{uuid.uuid4().hex[:8]}"
    todo_task = task_factory(title=f"组合筛选 {token} A", status="todo")
    done_task = task_factory(title=f"组合筛选 {token} B", status="done")

    response = api_client.get("/api/tasks", params={"q": token, "status": "done"})
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["items"]}
    assert ids == {done_task["id"]}
    assert todo_task["id"] not in ids


def test_unknown_keyword_returns_empty_list(api_client):
    """不存在的关键字返回空列表"""
    response = api_client.get("/api/tasks", params={"q": f"不存在-{uuid.uuid4().hex}"})
    assert response.status_code == 200
    body = response.json()
    assert body["items"] == []
    assert body["total"] == 0
