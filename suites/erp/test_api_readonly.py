"""ERP（资源协同）管理平台：只读接口冒烟与契约检查。

所有请求只读取展示数据，或在登录接口用测试账号换取令牌；不调用新增、编辑、删除、
重置密码、启停账号等写接口，也不对共享环境做并发压测。
"""

from __future__ import annotations

import httpx


def _ok(response: httpx.Response) -> dict:
    assert response.status_code == 200, f"HTTP {response.status_code}：{response.text[:200]}"
    try:
        payload = response.json()
    except ValueError as exc:  # pragma: no cover - 仅在目标返回非 JSON 时给出更清晰的报错
        raise AssertionError(f"响应不是 JSON：{response.text[:200]}") from exc
    assert payload.get("code") == 200, f"业务码 {payload.get('code')}：{payload.get('msg') or payload}"
    return payload


def _page(api_client, auth_headers, page_num: int, page_size: int = 10, **filters):
    body = {"pageNum": page_num, "pageSize": page_size, **filters}
    response = api_client.post(
        "/system/user/list",
        params={"pageNum": page_num, "pageSize": page_size},
        json=body,
        headers=auth_headers,
    )
    return _ok(response)


def test_login_returns_admin_session(login_payload):
    """登录：管理员账号成功返回令牌与身份信息"""
    assert login_payload.get("code") == 200
    data = login_payload.get("data") or {}
    token = data.get("access_token")
    assert isinstance(token, str) and len(token) >= 20
    assert token.count("-") == 4, "access_token 形态与探查结果不一致"
    assert data.get("name") == "管理员"
    assert int(data.get("expires_in") or 0) > 0


def test_get_info_without_token_is_rejected(api_client):
    """鉴权：未携带令牌访问用户信息被业务拒绝"""
    response = api_client.get("/system/user/getInfo")
    assert response.status_code == 200
    payload = response.json()
    assert payload.get("code") != 200
    assert "令牌" in str(payload.get("msg"))
    assert not payload.get("roles") and not payload.get("permissions")


def test_get_info_with_invalid_token_is_rejected(api_client):
    """鉴权：伪造或过期令牌访问用户信息被业务拒绝"""
    response = api_client.get(
        "/system/user/getInfo", headers={"Authorization": "Bearer testflow-invalid-token"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload.get("code") != 200
    assert "过期" in str(payload.get("msg")) or "令牌" in str(payload.get("msg"))
    assert not payload.get("permissions")


def test_get_info_returns_admin_identity_and_permissions(api_client, auth_headers):
    """用户信息：管理员身份、角色、权限与状态符合预期"""
    payload = _ok(api_client.get("/system/user/getInfo", headers=auth_headers))
    assert payload.get("roles") == ["admin"]
    assert set(payload.get("permissions") or []) == {"*:*:*"}
    user = payload.get("user") or {}
    assert user.get("userId") == 1
    assert user.get("userName") == "admin"
    assert user.get("name") == "管理员"
    assert user.get("roleName") == "管理员"
    assert str(user.get("status")) == "0"


def test_router_tree_exposes_expected_business_modules(api_client, auth_headers):
    """菜单路由：返回完整的一级业务模块与关键子菜单"""
    payload = _ok(api_client.get("/system/menu/getRouters", headers=auth_headers))
    data = payload.get("data")
    assert isinstance(data, list) and data
    expected_top = {
        "系统管理", "系统监控", "基础信息管理", "系统工具", "采购管理", "销售管理", "库存管理",
    }
    by_title = {}
    for node in data:
        meta = node.get("meta") or {}
        title = meta.get("title")
        assert title and node.get("name") and node.get("path")
        by_title[title] = node
    assert expected_top <= set(by_title), f"缺少一级菜单：{expected_top - set(by_title)}"

    expected_children = {
        "系统管理": {"用户管理", "系统设置", "日志管理", "角色管理", "菜单管理"},
        "系统监控": {"在线用户", "定时任务", "会员信息"},
        "基础信息管理": {"商品信息", "仓库信息", "客户信息", "供应商信息"},
        "系统工具": {"表单构建", "代码生成", "系统接口"},
        "采购管理": {"采购入库", "采购退货"},
        "销售管理": {"销售出库", "销售退货"},
        "库存管理": {"出库审核", "入库审核"},
    }
    for parent, children in expected_children.items():
        node = by_title[parent]
        assert node.get("component") == "Layout"
        child_titles = {(child.get("meta") or {}).get("title") for child in node.get("children") or []}
        assert children <= child_titles, f"{parent} 缺少子菜单：{children - child_titles}"


def test_role_list_contains_all_business_roles(api_client, auth_headers):
    """角色数据：八个业务角色及关键字段存在且启用"""
    payload = _ok(api_client.get("/system/role/list", headers=auth_headers))
    rows = payload.get("rows") or []
    assert payload.get("total") == len(rows) and len(rows) >= 8
    expected = {
        "管理员", "系统管理员", "采购主管", "采购专员", "仓库主管", "仓库专员", "销售主管", "销售专员",
    }
    assert expected <= {row.get("roleName") for row in rows}
    for row in rows:
        assert isinstance(row.get("roleId"), int)
        assert row.get("roleKey")
        assert str(row.get("status")) == "0"


def test_user_list_first_page_contract(api_client, auth_headers):
    """用户列表：第一页返回 10 条、总数不少于 11 且字段完整"""
    payload = _page(api_client, auth_headers, 1, 10)
    total = payload.get("total")
    rows = payload.get("rows") or []
    assert isinstance(total, int) and total >= 11
    assert len(rows) == 10
    assert len({row.get("userId") for row in rows}) == 10
    for field in ("userId", "userName", "name", "roleName", "roleId", "status"):
        assert all(field in row for row in rows), f"用户列表行缺少字段 {field}"
    assert all(row.get("userName") and row.get("name") for row in rows)


def test_user_list_second_page_returns_remaining_rows(api_client, auth_headers):
    """用户列表分页：第二页返回剩余记录且与第一页不重复"""
    first = _page(api_client, auth_headers, 1, 10)
    total = first.get("total")
    assert isinstance(total, int) and total > 10
    second = _page(api_client, auth_headers, 2, 10)
    rows_first = first.get("rows") or []
    rows_second = second.get("rows") or []
    assert len(rows_second) == total - 10
    ids_first = {row.get("userId") for row in rows_first}
    ids_second = {row.get("userId") for row in rows_second}
    assert ids_first.isdisjoint(ids_second)
    assert any(row.get("userName") == "XSZG" for row in rows_second)


def test_user_list_search_by_login_account(api_client, auth_headers):
    """用户查询：按登录账号 admin 精确搜索只返回管理员"""
    payload = _page(api_client, auth_headers, 1, 10, userName="admin")
    rows = payload.get("rows") or []
    assert payload.get("total") == 1 and len(rows) == 1
    row = rows[0]
    assert row.get("userName") == "admin"
    assert row.get("name") == "管理员"
    assert row.get("roleName") == "管理员"


def test_user_list_filter_by_role(api_client, auth_headers):
    """用户筛选：按采购专员角色过滤出两名专员"""
    roles = _ok(api_client.get("/system/role/list", headers=auth_headers)).get("rows") or []
    role = next((row for row in roles if row.get("roleName") == "采购专员"), None)
    assert role is not None, "未找到采购专员角色"
    payload = _page(api_client, auth_headers, 1, 10, roleId=role["roleId"])
    rows = payload.get("rows") or []
    assert payload.get("total") == 2 and len(rows) == 2
    assert {row.get("roleId") for row in rows} == {role["roleId"]}
    assert {row.get("userName") for row in rows} == {"CGZY01", "CGZY02"}


def test_dept_tree_exposes_company_root(api_client, auth_headers):
    """部门树：根节点为「四合天地」并含子部门"""
    payload = _ok(api_client.get("/system/dept/treeselect", headers=auth_headers))
    data = payload.get("data") or []
    assert data
    root = data[0]
    assert root.get("id") == 100 and root.get("label") == "四合天地"
    children = root.get("children") or []
    assert len(children) >= 2
    assert all(child.get("label") for child in children)


def test_public_branding_setting_is_available(api_client):
    """公开配置：登录页品牌标题无需令牌即可读取"""
    payload = _ok(api_client.get("/system/setting/list"))
    setting = payload.get("data") or {}
    assert setting.get("browserTitle") == "ERP（资源协同）管理平台"


def test_entry_page_is_reachable_and_titled(erp_settings):
    """入口页面：根地址返回可用的 HTML 且标题正确"""
    with httpx.Client(
        trust_env=False, timeout=float(erp_settings["timeout"]), follow_redirects=True
    ) as client:
        response = client.get(str(erp_settings["base_url"]).rstrip("/") + "/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "ERP（资源协同）管理平台" in response.text
