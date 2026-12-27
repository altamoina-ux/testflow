"""单元测试：直接验证 TaskFlow 的纯校验规则，不经过 HTTP、数据库或浏览器。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from demo_sut.rules import (  # noqa: E402
    DESCRIPTION_MAX,
    PRIORITIES,
    STATUSES,
    TAG_MAX,
    TITLE_MAX,
    normalize_description,
    normalize_due_date,
    normalize_priority,
    normalize_status,
    normalize_tag,
    normalize_title,
)


class TestTitleRule:
    def test_strips_outer_whitespace(self):
        """标题：去除首尾空白"""
        assert normalize_title("  整理迭代计划\t") == "整理迭代计划"

    def test_accepts_title_at_max_length(self):
        """标题：允许恰好 80 个字符"""
        title = "题" * TITLE_MAX
        assert normalize_title(title) == title

    @pytest.mark.parametrize("value", ["", "   ", "\n\t "])
    def test_rejects_blank_title(self, value):
        """标题：拒绝空白值"""
        with pytest.raises(ValueError, match="标题不能为空"):
            normalize_title(value)

    def test_rejects_title_over_max_length(self):
        """标题：超过 80 个字符被拒绝"""
        with pytest.raises(ValueError, match="标题不能超过 80 个字符"):
            normalize_title("题" * (TITLE_MAX + 1))

    @pytest.mark.parametrize("value", [None, 123, ["标题"]])
    def test_rejects_non_string_title(self, value):
        """标题：拒绝非字符串"""
        with pytest.raises(ValueError, match="标题必须是文本"):
            normalize_title(value)  # type: ignore[arg-type]

    def test_counting_uses_trimmed_length(self):
        """标题：按去除空白后的长度计数"""
        assert len(normalize_title("  " + "a" * TITLE_MAX + "  ")) == TITLE_MAX


class TestDescriptionRule:
    def test_empty_description_is_allowed(self):
        """描述：允许为空"""
        assert normalize_description("   ") == ""

    def test_keeps_inner_whitespace_but_strips_edges(self):
        """描述：保留内部空白并去除首尾空白"""
        assert normalize_description("  第一行\n  第二行  ") == "第一行\n  第二行"

    def test_accepts_description_at_max_length(self):
        """描述：允许恰好 500 个字符"""
        text = "述" * DESCRIPTION_MAX
        assert normalize_description(text) == text

    def test_rejects_description_over_max_length(self):
        """描述：超过 500 个字符被拒绝"""
        with pytest.raises(ValueError, match="描述不能超过 500 个字符"):
            normalize_description("述" * (DESCRIPTION_MAX + 1))

    def test_rejects_non_string_description(self):
        """描述：拒绝非字符串"""
        with pytest.raises(ValueError, match="描述必须是文本"):
            normalize_description(99)  # type: ignore[arg-type]


class TestEnumRules:
    @pytest.mark.parametrize("priority", PRIORITIES)
    def test_accepts_each_priority(self, priority):
        """优先级：接受合法枚举值"""
        assert normalize_priority(priority) == priority

    @pytest.mark.parametrize("priority", ["urgent", "HIGH", " medium ", "", None, 1])
    def test_rejects_unknown_priority(self, priority):
        """优先级：拒绝未知枚举值"""
        with pytest.raises(ValueError, match="优先级只能是"):
            normalize_priority(priority)  # type: ignore[arg-type]

    @pytest.mark.parametrize("status", STATUSES)
    def test_accepts_each_status(self, status):
        """状态：接受合法枚举值"""
        assert normalize_status(status) == status

    @pytest.mark.parametrize("status", ["pending", "Done", " done", "", None, 0])
    def test_rejects_unknown_status(self, status):
        """状态：拒绝未知枚举值"""
        with pytest.raises(ValueError, match="状态只能是"):
            normalize_status(status)  # type: ignore[arg-type]


class TestTagRule:
    def test_strips_tag_and_allows_empty(self):
        """标签：去除首尾空白且允许为空"""
        assert normalize_tag("  质量保障  ") == "质量保障"
        assert normalize_tag("   ") == ""

    def test_accepts_tag_at_max_length(self):
        """标签：允许恰好 20 个字符"""
        tag = "签" * TAG_MAX
        assert normalize_tag(tag) == tag

    def test_rejects_tag_over_max_length(self):
        """标签：超过 20 个字符被拒绝"""
        with pytest.raises(ValueError, match="标签不能超过 20 个字符"):
            normalize_tag("签" * (TAG_MAX + 1))

    def test_rejects_non_string_tag(self):
        """标签：拒绝非字符串"""
        with pytest.raises(ValueError, match="标签必须是文本"):
            normalize_tag(None)  # type: ignore[arg-type]


class TestDueDateRule:
    @pytest.mark.parametrize("value", ["2030-01-02", "2028-02-29", "2026-12-31"])
    def test_accepts_iso_dates(self, value):
        """截止日期：接受合法 ISO 日期"""
        assert normalize_due_date(value) == value

    @pytest.mark.parametrize("value", [None, ""])
    def test_empty_value_clears_due_date(self, value):
        """截止日期：空值表示清空"""
        assert normalize_due_date(value) is None

    @pytest.mark.parametrize(
        "value",
        ["2026-02-30", "2026-13-01", "2026-00-10", "2026-1-5", "2026/01/05", "05-01-2026", "tomorrow"],
    )
    def test_rejects_invalid_dates(self, value):
        """截止日期：拒绝非法日期"""
        with pytest.raises(ValueError, match="截止日期"):
            normalize_due_date(value)

    def test_rejects_non_string_due_date(self):
        """截止日期：拒绝非字符串"""
        with pytest.raises(ValueError, match="截止日期格式应为 YYYY-MM-DD"):
            normalize_due_date(20300102)  # type: ignore[arg-type]


def test_rule_constants_are_consistent():
    """规则常量与枚举集合保持一致"""
    assert TITLE_MAX == 80
    assert DESCRIPTION_MAX == 500
    assert TAG_MAX == 20
    assert set(PRIORITIES) == {"low", "medium", "high"}
    assert set(STATUSES) == {"todo", "doing", "done"}
