"""pytest 生成的 JUnit XML 解析，以及用例汇总。"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class JUnitCase:
    name: str
    display_name: str
    classname: str
    status: str
    duration_ms: float
    message: str | None = None
    file: str | None = None


def _node_text(node: ET.Element) -> str:
    parts: list[str] = []
    message = node.get("message")
    if message:
        parts.append(message.strip())
    if node.text and node.text.strip():
        parts.append(node.text.strip())
    return "\n".join(parts).strip()


def parse_junit(path: str | Path) -> list[JUnitCase]:
    """解析 JUnit XML；pytest 的 record_property("title", ...) 会成为中文显示名。"""
    root = ET.parse(str(path)).getroot()
    results: list[JUnitCase] = []
    for testcase in root.iter("testcase"):
        status = "passed"
        message: str | None = None
        for child in testcase:
            if child.tag == "failure":
                status = "failed"
                message = _node_text(child) or "测试失败"
                break
            if child.tag == "error":
                status = "error"
                message = _node_text(child) or "测试执行错误"
                break
            if child.tag == "skipped" and status == "passed":
                status = "skipped"
                message = _node_text(child) or "已跳过"

        title: str | None = None
        properties = testcase.find("properties")
        if properties is not None:
            for prop in properties.findall("property"):
                if prop.get("name") == "title" and prop.get("value"):
                    title = prop.get("value")

        raw_name = testcase.get("name") or "未命名用例"
        try:
            duration_ms = round(float(testcase.get("time") or 0) * 1000, 1)
        except ValueError:
            duration_ms = 0.0
        results.append(
            JUnitCase(
                name=raw_name,
                display_name=title or raw_name,
                classname=testcase.get("classname") or "",
                status=status,
                duration_ms=duration_ms,
                message=message,
                file=testcase.get("file"),
            )
        )
    return results


def _field(case: Any, name: str, default: Any = None) -> Any:
    if isinstance(case, dict):
        return case.get(name, default)
    return getattr(case, name, default)


def summarize_cases(cases: list[Any]) -> dict[str, Any]:
    counts: dict[str, Any] = {
        "total": len(cases),
        "passed": 0,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
    }
    for case in cases:
        status = _field(case, "status")
        if status == "passed":
            counts["passed"] += 1
        elif status == "failed":
            counts["failed"] += 1
        elif status == "error":
            counts["errors"] += 1
        elif status == "skipped":
            counts["skipped"] += 1
    executed = counts["passed"] + counts["failed"] + counts["errors"]
    counts["pass_rate"] = round(counts["passed"] / executed * 100, 1) if executed else 0.0
    return counts

