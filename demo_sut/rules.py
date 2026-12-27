"""TaskFlow 的纯业务校验规则：不依赖数据库、网络或 Web 框架，便于快速单元测试。"""

from __future__ import annotations

import re
from datetime import datetime

PRIORITIES = ("low", "medium", "high")
STATUSES = ("todo", "doing", "done")
TITLE_MAX = 80
DESCRIPTION_MAX = 500
TAG_MAX = 20

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def normalize_title(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("标题必须是文本")
    title = value.strip()
    if not title:
        raise ValueError("标题不能为空")
    if len(title) > TITLE_MAX:
        raise ValueError(f"标题不能超过 {TITLE_MAX} 个字符")
    return title


def normalize_description(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("描述必须是文本")
    text = value.strip()
    if len(text) > DESCRIPTION_MAX:
        raise ValueError(f"描述不能超过 {DESCRIPTION_MAX} 个字符")
    return text


def normalize_priority(value: str) -> str:
    if not isinstance(value, str) or value not in PRIORITIES:
        raise ValueError("优先级只能是 low、medium、high")
    return value


def normalize_status(value: str) -> str:
    if not isinstance(value, str) or value not in STATUSES:
        raise ValueError("状态只能是 todo、doing、done")
    return value


def normalize_tag(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("标签必须是文本")
    text = value.strip()
    if len(text) > TAG_MAX:
        raise ValueError(f"标签不能超过 {TAG_MAX} 个字符")
    return text


def normalize_due_date(value: str | None) -> str | None:
    """接受 YYYY-MM-DD（且必须是真实存在的日期）或空值；空字符串折算为 None。"""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not _DATE_PATTERN.match(value):
        raise ValueError("截止日期格式应为 YYYY-MM-DD")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValueError("截止日期不是有效的日期") from None
    return value

