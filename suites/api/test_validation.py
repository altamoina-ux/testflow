"""接口测试：入参校验与错误响应。"""

from __future__ import annotations

import uuid

import pytest


def _detail_text(response) -> str:
    payload = response.json()
    detail = payload.get("detail", [])
    if isinstance(detail, str):
        return detail
    return " ".join(str(item.get("msg", "")) for item in detail)


@pytest.mark.parametrize(
    ("payload", "keyword"),
    [
        ({}, "Field required"),
        ({"title": ""}, "标题不能为空"),
        ({"title": "   "}, "标题不能为空"),
        ({"title": "题" * 81}, "标题不能超过 80 个字符"),
        ({"title": "合法标题", "priority": "urgent"}, "优先级只能是"),
        ({"title": "合法标题", "status": "pending"}, "状态只能是"),
        ({"title": "合法标题", "description": "述" * 501}, "描述不能超过 500 个字符"),
        ({"title": "合法标题", "tag": "签" * 21}, "标签不能超过 20 个字符"),
        ({"title": "合法标题", "due_date": "2026/01/01"}, "截止日期格式应为 YYYY-MM-DD"),
        ({"title": "合法标题", "due_date": "2026-02-30"}, "截止日期不是有效的日期"),
    ],
)
def test_create_rejects_invalid_payload(api_client, payload, keyword):
    """创建任务：非法参数返回 422 且不写库"""
    before = api_client.get("/api/tasks").json()["total"]
    response = api_client.post("/api/tasks", json=payload)
    assert response.status_code == 422, response.text
    assert keyword in _detail_text(response)
    assert api_client.get("/api/tasks").json()["total"] == before, "非法请求不应写入数据"


def test_create_accepts_boundary_lengths(api_client, created_task_ids):
    """创建任务：边界长度均被接受"""
    title = "题" * 80
    response = api_client.post(
        "/api/tasks",
        json={
            "title": title,
            "description": "述" * 500,
            "tag": "签" * 20,
            "due_date": "2028-02-29",
        },
    )
    assert response.status_code == 201, response.text
    task = response.json()
    created_task_ids.append(task["id"])
    assert task["title"] == title
    assert task["tag"] == "签" * 20
    assert task["due_date"] == "2028-02-29"


@pytest.mark.parametrize(
    ("field", "value", "keyword"),
    [
        ("title", None, "标题不能为 null"),
        ("title", "", "标题不能为空"),
        ("title", "x" * 81, "标题不能超过 80 个字符"),
        ("description", None, "描述不能为 null"),
        ("priority", None, "优先级不能为 null"),
        ("priority", "critical", "优先级只能是"),
        ("status", None, "状态不能为 null"),
        ("status", "archived", "状态只能是"),
        ("tag", None, "标签不能为 null"),
        ("tag", "x" * 21, "标签不能超过 20 个字符"),
        ("due_date", "2026-02-30", "截止日期不是有效的日期"),
    ],
)
def test_update_rejects_invalid_payload(api_client, task_factory, field, value, keyword):
    """更新任务：非法参数返回 422 且不改数据"""
    task = task_factory()
    response = api_client.put(f"/api/tasks/{task['id']}", json={field: value})
    assert response.status_code == 422, response.text
    assert keyword in _detail_text(response)
    assert api_client.get(f"/api/tasks/{task['id']}").json() == task, "校验失败不应修改任务"


@pytest.mark.parametrize("param", ["status", "priority"])
def test_list_rejects_unknown_filter_value(api_client, param):
    """列表查询：非法枚举筛选返回 422"""
    response = api_client.get("/api/tasks", params={param: "not-a-valid-value"})
    assert response.status_code == 422
    assert response.json()["detail"]


def test_unexpected_method_is_rejected(api_client):
    """不支持的方法返回 405"""
    response = api_client.patch("/api/tasks/1", json={"title": "不支持的方法"})
    assert response.status_code == 405


def test_non_json_body_is_rejected(api_client):
    """非 JSON 请求体返回 422"""
    response = api_client.post(
        "/api/tasks", content="title=纯文本", headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    assert response.status_code == 422
