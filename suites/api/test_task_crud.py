"""接口测试：任务的创建、读取、更新、删除及错误语义。"""

from __future__ import annotations

import uuid
from datetime import datetime


def test_create_task_with_defaults(api_client, created_task_ids):
    """创建任务：填充默认值并返回 Location"""
    title = f"  接口新建任务 {uuid.uuid4().hex[:6]}  "
    response = api_client.post("/api/tasks", json={"title": title})
    assert response.status_code == 201, response.text
    task = response.json()
    created_task_ids.append(task["id"])

    assert response.headers["location"] == f"/api/tasks/{task['id']}"
    assert task["id"] > 0
    assert task["title"] == title.strip()
    assert task["description"] == ""
    assert task["priority"] == "medium"
    assert task["status"] == "todo"
    assert task["tag"] == ""
    assert task["due_date"] is None
    # 时间戳为可解析的 ISO 8601
    created = datetime.fromisoformat(task["created_at"])
    updated = datetime.fromisoformat(task["updated_at"])
    assert created.tzinfo is not None and updated >= created

    fetched = api_client.get(f"/api/tasks/{task['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == task


def test_create_task_with_all_fields(api_client, created_task_ids):
    """创建任务：完整字段写入并可按标题搜索"""
    payload = {
        "title": f"接口完整字段 {uuid.uuid4().hex[:6]}",
        "description": "带描述、优先级、状态、截止日期与标签的任务",
        "priority": "high",
        "status": "doing",
        "tag": "regression",
        "due_date": "2030-05-20",
    }
    response = api_client.post("/api/tasks", json=payload)
    assert response.status_code == 201, response.text
    task = response.json()
    created_task_ids.append(task["id"])
    for key, value in payload.items():
        assert task[key] == value

    query = api_client.get("/api/tasks", params={"q": payload["title"]}).json()
    assert payload["title"] in {item["title"] for item in query["items"]}


def test_update_task_changes_only_given_fields(api_client, task_factory):
    """更新任务：仅修改提交的字段"""
    task = task_factory(description="原始描述")
    task_id = task["id"]
    new_title = f"已更新标题 {uuid.uuid4().hex[:6]}"
    response = api_client.put(
        f"/api/tasks/{task_id}",
        json={"title": new_title, "status": "done", "priority": "high", "due_date": "2031-01-02"},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["id"] == task_id
    assert updated["title"] == new_title
    assert updated["status"] == "done"
    assert updated["priority"] == "high"
    assert updated["due_date"] == "2031-01-02"
    assert updated["description"] == "原始描述", "未提交的字段应保持原值"
    assert updated["created_at"] == task["created_at"]
    assert updated["updated_at"] >= task["updated_at"]

    fetched = api_client.get(f"/api/tasks/{task_id}").json()
    assert fetched == updated


def test_update_can_clear_due_date(api_client, task_factory):
    """更新任务：传 null 清空截止日期"""
    task = task_factory(due_date="2030-01-01")
    response = api_client.put(f"/api/tasks/{task['id']}", json={"due_date": None})
    assert response.status_code == 200
    assert response.json()["due_date"] is None
    assert response.json()["title"] == task["title"]


def test_update_with_empty_payload_is_a_noop(api_client, task_factory):
    """更新任务：空请求体不改变字段"""
    task = task_factory()
    response = api_client.put(f"/api/tasks/{task['id']}", json={})
    assert response.status_code == 200
    updated = response.json()
    for key in ("id", "title", "description", "priority", "status", "tag", "due_date", "created_at"):
        assert updated[key] == task[key], f"空更新不应改变字段 {key}"
    assert updated["updated_at"] >= task["updated_at"]


def test_delete_task_then_it_is_gone(api_client, task_factory):
    """删除任务：204 后不可再查询或删除"""
    task = task_factory()
    task_id = task["id"]

    response = api_client.delete(f"/api/tasks/{task_id}")
    assert response.status_code == 204
    assert response.content == b""

    missing = api_client.get(f"/api/tasks/{task_id}")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "任务不存在"

    again = api_client.delete(f"/api/tasks/{task_id}")
    assert again.status_code == 404


def test_missing_task_returns_404_on_all_methods(api_client):
    """不存在的任务：GET / PUT / DELETE 均返回 404"""
    missing_id = 987_654_321
    get_response = api_client.get(f"/api/tasks/{missing_id}")
    put_response = api_client.put(f"/api/tasks/{missing_id}", json={"title": "不会写入"})
    delete_response = api_client.delete(f"/api/tasks/{missing_id}")
    for response in (get_response, put_response, delete_response):
        assert response.status_code == 404
        assert response.json()["detail"] == "任务不存在"


def test_created_task_appears_in_list_and_stats(api_client, created_task_ids):
    """新建任务后列表与统计同步变化"""
    before = api_client.get("/api/tasks").json()
    task = api_client.post(
        "/api/tasks", json={"title": f"统计变化 {uuid.uuid4().hex[:6]}", "status": "doing"}
    ).json()
    created_task_ids.append(task["id"])
    after = api_client.get("/api/tasks").json()

    assert after["total"] == before["total"] + 1
    assert after["stats"]["doing"] == before["stats"]["doing"] + 1
    assert after["items"][0]["id"] == task["id"], "最新创建的任务应排在列表首位"
