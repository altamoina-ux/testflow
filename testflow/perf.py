"""内置异步性能压测引擎：读取 YAML 场景，按并发施压并输出 SLA 检查结果。

场景文件结构（也可直接参考 suites/performance/scenarios.yaml）::

    scenarios:
      - id: tasks_list
        name: 任务列表读取
        duration_seconds: 8
        warmup_seconds: 1
        concurrency: 20
        think_time_ms: [0, 10]
        thresholds:
          error_rate_pct: 2
          p95_ms: 500
          min_rps: 20
        steps:
          - name: 列表查询
            method: GET
            path: /api/tasks
            weight: 1
            expect_status: [200]

字符串占位符：{uuid}、{uuid:8}、{seq}、{rand_int:1-5} 会在每次请求前渲染。
"""

from __future__ import annotations

import asyncio
import itertools
import math
import random
import re
import time
import uuid
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml

from .utils import now_iso


class ScenarioError(ValueError):
    """性能场景文件结构不合法。"""


@dataclass
class Sample:
    second: int
    latency_ms: float
    ok: bool
    step: str
    status_code: int | None = None
    error: str | None = None


_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)(?::([^{}]*))?\}")
_seq_counter = itertools.count(1)


def _render(value: Any, rng: random.Random) -> Any:
    """递归渲染请求模板中的动态占位符。"""
    if isinstance(value, str):

        def replace(match: re.Match[str]) -> str:
            key, arg = match.group(1), match.group(2)
            try:
                if key == "uuid":
                    raw = uuid.uuid4().hex
                    length = int(arg) if arg else len(raw)
                    return raw[: max(1, min(length, len(raw)))]
                if key == "seq":
                    return str(next(_seq_counter))
                if key == "rand_int" and arg and "-" in arg:
                    low, high = arg.split("-", 1)
                    return str(rng.randint(int(low), int(high)))
            except ValueError:
                return match.group(0)
            return match.group(0)

        return _PLACEHOLDER.sub(replace, value)
    if isinstance(value, dict):
        return {k: _render(v, rng) for k, v in value.items()}
    if isinstance(value, list):
        return [_render(v, rng) for v in value]
    return value


def load_scenarios(path: str | Path) -> list[dict[str, Any]]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("scenarios"), list) or not raw["scenarios"]:
        raise ScenarioError("性能场景文件必须包含非空的 scenarios 列表")

    scenarios: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw["scenarios"]):
        if not isinstance(item, dict):
            raise ScenarioError(f"第 {index + 1} 个场景必须是映射（mapping）")
        scenario = dict(item)
        sid = str(scenario.get("id") or f"scenario-{index + 1}")
        if sid in seen:
            raise ScenarioError(f"场景 id 重复：{sid}")
        seen.add(sid)
        scenario["id"] = sid
        scenario.setdefault("name", sid)
        scenario.setdefault("description", "")
        scenario.setdefault("warmup_seconds", 0)
        scenario.setdefault("request_timeout_seconds", 5)
        scenario.setdefault("think_time_ms", [0, 0])
        scenario.setdefault("thresholds", {})

        try:
            if float(scenario["duration_seconds"]) <= 0:
                raise ValueError
            if int(scenario["concurrency"]) <= 0:
                raise ValueError
            if float(scenario["warmup_seconds"]) < 0:
                raise ValueError
            if float(scenario["request_timeout_seconds"]) <= 0:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise ScenarioError(
                f"场景 {sid} 需要正的 duration_seconds / concurrency / request_timeout_seconds，"
                "warmup_seconds 不能为负"
            ) from None

        think = scenario["think_time_ms"]
        if isinstance(think, (int, float)):
            think = [think, think]
        if (
            not isinstance(think, (list, tuple))
            or len(think) != 2
            or any(not isinstance(x, (int, float)) or x < 0 for x in think)
            or think[0] > think[1]
        ):
            raise ScenarioError(f"场景 {sid} 的 think_time_ms 应为 [最小毫秒, 最大毫秒] 且最小值不大于最大值")
        scenario["think_time_ms"] = [think[0], think[1]]

        thresholds = scenario["thresholds"]
        if thresholds is None:
            thresholds = {}
        if not isinstance(thresholds, dict):
            raise ScenarioError(f"场景 {sid} 的 thresholds 必须是映射")
        for key, limit in thresholds.items():
            if key not in (
                "error_rate_pct",
                "p95_ms",
                "p99_ms",
                "max_ms",
                "avg_ms",
                "min_rps",
            ):
                raise ScenarioError(f"场景 {sid} 使用了未知阈值：{key}")
            if not isinstance(limit, (int, float)) or isinstance(limit, bool) or limit < 0:
                raise ScenarioError(f"场景 {sid} 的阈值 {key} 必须是非负数字")
        scenario["thresholds"] = thresholds

        steps = scenario.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ScenarioError(f"场景 {sid} 至少需要一个 steps 条目")
        for step in steps:
            if not isinstance(step, dict) or not step.get("method") or not step.get("path"):
                raise ScenarioError(f"场景 {sid} 的每个步骤都需要 method 和 path")
            step.setdefault("name", f"{str(step['method']).upper()} {step['path']}")
            step.setdefault("weight", 1)
            if not isinstance(step["weight"], (int, float)) or step["weight"] < 0:
                raise ScenarioError(f"场景 {sid} 的步骤权重必须是非负数字")
            expect = step.get("expect_status")
            if expect is not None and not isinstance(expect, int) and not isinstance(expect, list):
                raise ScenarioError(f"场景 {sid} 的 expect_status 应是整数或整数列表")
        if sum(float(step["weight"]) for step in steps) <= 0:
            raise ScenarioError(f"场景 {sid} 的步骤权重之和必须大于 0")

        scenarios.append(scenario)
    return scenarios


def percentile(sorted_values: list[float], p: float) -> float:
    """最近秩（nearest-rank）分位数；输入必须已升序排序。"""
    if not sorted_values:
        return 0.0
    if not 0 < p <= 100:
        raise ValueError("p 必须在 (0, 100] 之间")
    rank = max(0, math.ceil(p / 100.0 * len(sorted_values)) - 1)
    return float(sorted_values[min(rank, len(sorted_values) - 1)])


def _latency_stats(sorted_values: list[float]) -> dict[str, float]:
    if not sorted_values:
        return {"avg_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "max_ms": 0.0}
    return {
        "avg_ms": round(sum(sorted_values) / len(sorted_values), 1),
        "p50_ms": round(percentile(sorted_values, 50), 1),
        "p95_ms": round(percentile(sorted_values, 95), 1),
        "p99_ms": round(percentile(sorted_values, 99), 1),
        "max_ms": round(sorted_values[-1], 1),
    }


def build_checks(metrics: dict[str, Any], thresholds: dict[str, Any], success: int) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def add(key: str, name: str, actual: Any, threshold: Any, unit: str, passed: bool) -> None:
        checks.append(
            {
                "key": key,
                "name": name,
                "actual": actual,
                "threshold": threshold,
                "unit": unit,
                "passed": bool(passed),
            }
        )

    add("samples", "成功请求数 ≥ 1", success, "≥ 1", "次", success >= 1)

    def limit_of(key: str) -> float | None:
        value = thresholds.get(key)
        return None if value is None else float(value)

    limit = limit_of("error_rate_pct")
    if limit is not None:
        actual = metrics["error_rate_pct"]
        add("error_rate_pct", f"错误率 ≤ {limit:g}%", actual, f"≤ {limit:g}", "%", actual <= limit)
    for key, label in (
        ("p95_ms", "P95 延迟"),
        ("p99_ms", "P99 延迟"),
        ("avg_ms", "平均延迟"),
        ("max_ms", "最大延迟"),
    ):
        limit = limit_of(key)
        if limit is not None:
            actual = metrics[key]
            add(key, f"{label} ≤ {limit:g} ms", actual, f"≤ {limit:g}", "ms", actual <= limit)
    limit = limit_of("min_rps")
    if limit is not None:
        actual = metrics["rps"]
        add("min_rps", f"吞吐量 ≥ {limit:g} RPS", actual, f"≥ {limit:g}", "RPS", actual >= limit)
    return checks


def summarize_scenario(
    scenario: dict[str, Any],
    samples: list[Sample],
    *,
    started_at: str,
    finished_at: str,
) -> dict[str, Any]:
    """把请求样本汇总为场景指标、时间序列与 SLA 检查项（纯函数，便于单测）。"""
    duration = max(float(scenario.get("duration_seconds") or 0), 0.001)
    total = len(samples)
    failed = sum(1 for s in samples if not s.ok)
    success = total - failed
    sorted_latencies = sorted(s.latency_ms for s in samples)
    metrics: dict[str, Any] = {
        "total_requests": total,
        "success_requests": success,
        "failed_requests": failed,
        "error_rate_pct": round(failed / total * 100, 2) if total else 100.0,
        "rps": round(total / duration, 1),
        **_latency_stats(sorted_latencies),
    }

    buckets: dict[int, list[Sample]] = {}
    for sample in samples:
        buckets.setdefault(sample.second, []).append(sample)
    timeseries: list[dict[str, Any]] = []
    for second in range(max(1, int(math.ceil(duration)))):
        bucket = buckets.get(second, [])
        latencies = sorted(s.latency_ms for s in bucket)
        stats = _latency_stats(latencies)
        failed_in_bucket = sum(1 for s in bucket if not s.ok)
        timeseries.append(
            {
                "second": second,
                "rps": len(bucket),
                "p50_ms": stats["p50_ms"],
                "p95_ms": stats["p95_ms"],
                "avg_ms": stats["avg_ms"],
                "error_rate_pct": round(failed_in_bucket / len(bucket) * 100, 2) if bucket else 0.0,
            }
        )

    by_step: dict[str, dict[str, Any]] = {}
    for sample in samples:
        entry = by_step.setdefault(sample.step, {"name": sample.step, "total": 0, "failed": 0, "latencies": []})
        entry["total"] += 1
        entry["latencies"].append(sample.latency_ms)
        if not sample.ok:
            entry["failed"] += 1
    step_stats: list[dict[str, Any]] = []
    for entry in by_step.values():
        step_stats.append(
            {
                "name": entry["name"],
                "total": entry["total"],
                "failed": entry["failed"],
                "error_rate_pct": round(entry["failed"] / entry["total"] * 100, 2),
                **_latency_stats(sorted(entry["latencies"])),
            }
        )
    step_stats.sort(key=lambda item: -item["total"])

    error_counts: dict[str, int] = {}
    for sample in samples:
        if not sample.ok:
            key = sample.error or "未知错误"
            error_counts[key] = error_counts.get(key, 0) + 1
    errors = [
        {"message": message, "count": count}
        for message, count in sorted(error_counts.items(), key=lambda kv: -kv[1])[:5]
    ]

    thresholds = scenario.get("thresholds") or {}
    checks = build_checks(metrics, thresholds, success)
    passed = total > 0 and all(check["passed"] for check in checks)
    return {
        "id": scenario["id"],
        "name": scenario.get("name", scenario["id"]),
        "description": scenario.get("description", ""),
        "passed": passed,
        "error": None,
        "base_url": None,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_seconds": duration,
        "warmup_seconds": float(scenario.get("warmup_seconds") or 0),
        "concurrency": int(scenario.get("concurrency") or 0),
        "metrics": metrics,
        "thresholds": thresholds,
        "checks": checks,
        "steps": step_stats,
        "timeseries": timeseries,
        "errors": errors,
    }


async def run_scenario(scenario: dict[str, Any], base_url: str) -> dict[str, Any]:
    """执行单个性能场景：预热 → 计时窗口内多并发压测 → 汇总。"""
    started_at = now_iso()
    duration = float(scenario["duration_seconds"])
    warmup = float(scenario.get("warmup_seconds") or 0)
    concurrency = int(scenario["concurrency"])
    steps: list[dict[str, Any]] = scenario["steps"]
    weights = [float(step.get("weight", 1)) for step in steps]
    think_low, think_high = scenario.get("think_time_ms") or [0, 0]
    timeout = httpx.Timeout(float(scenario.get("request_timeout_seconds") or 5.0), connect=2.0)
    limits = httpx.Limits(
        max_connections=max(concurrency * 2, 10),
        max_keepalive_connections=max(concurrency, 10),
    )
    rng = random.Random(zlib.crc32(scenario["id"].encode("utf-8")))
    samples: list[Sample] = []
    clock_start = time.perf_counter()
    measure_start = clock_start + warmup
    end = measure_start + duration

    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        timeout=timeout,
        limits=limits,
        trust_env=False,
        follow_redirects=False,
    ) as client:

        async def worker() -> None:
            while True:
                now = time.perf_counter()
                if now >= end:
                    return
                step = rng.choices(steps, weights=weights, k=1)[0]
                method = str(step["method"]).upper()
                try:
                    path = _render(str(step["path"]), rng)
                    params = _render(step.get("params"), rng)
                    headers = _render(step.get("headers"), rng)
                    json_body = _render(step.get("json"), rng)
                except Exception as exc:  # 模板错误不应让整个压测崩溃
                    if now >= measure_start:
                        samples.append(
                            Sample(int(now - measure_start), 0.0, False, step["name"], None, f"模板渲染失败: {exc}")
                        )
                    return
                request_started = time.perf_counter()
                status_code: int | None = None
                ok = False
                error: str | None = None
                try:
                    response = await client.request(
                        method, path, params=params, headers=headers, json=json_body
                    )
                    status_code = response.status_code
                    expect = step.get("expect_status")
                    if expect is None:
                        ok = 200 <= status_code < 300
                        expected_text = "2xx"
                    elif isinstance(expect, int):
                        ok = status_code == expect
                        expected_text = str(expect)
                    else:
                        ok = status_code in expect
                        expected_text = "/".join(str(x) for x in expect)
                    if not ok:
                        error = f"HTTP {status_code}，期望 {expected_text}"
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    error = f"{type(exc).__name__}: {str(exc)[:180]}"
                latency_ms = (time.perf_counter() - request_started) * 1000
                if measure_start <= request_started < end:
                    samples.append(
                        Sample(
                            second=int(request_started - measure_start),
                            latency_ms=round(latency_ms, 2),
                            ok=ok,
                            step=str(step["name"]),
                            status_code=status_code,
                            error=error,
                        )
                    )
                if think_high > 0:
                    delay = rng.uniform(think_low, think_high) / 1000.0
                    remaining = end - time.perf_counter()
                    if remaining > 0:
                        await asyncio.sleep(min(delay, remaining))

        workers = [asyncio.create_task(worker(), name=f"{scenario['id']}-worker-{i}") for i in range(concurrency)]
        await asyncio.gather(*workers)

    summary = summarize_scenario(scenario, samples, started_at=started_at, finished_at=now_iso())
    summary["base_url"] = base_url.rstrip("/")
    return summary


def run_performance_suite(scenarios_path: str | Path, base_url: str) -> list[dict[str, Any]]:
    """顺序执行 YAML 中的全部场景，返回可序列化为 JSON 的场景汇总列表。"""
    summaries: list[dict[str, Any]] = []
    for scenario in load_scenarios(scenarios_path):
        try:
            summary = asyncio.run(run_scenario(scenario, base_url))
        except Exception as exc:
            timestamp = now_iso()
            summary = summarize_scenario(scenario, [], started_at=timestamp, finished_at=timestamp)
            summary["error"] = f"{type(exc).__name__}: {exc}"
            summary["base_url"] = base_url.rstrip("/")
        summaries.append(summary)
    return summaries


def summaries_to_cases(summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把每个场景的 SLA 检查项转成平台统一的用例记录。"""
    cases: list[dict[str, Any]] = []
    for scenario in summaries:
        for check in scenario.get("checks", []):
            passed = bool(check.get("passed"))
            unit = check.get("unit") or ""
            message = None
            if not passed:
                message = f"实际值 {check.get('actual')} {unit}，阈值 {check.get('threshold')}"
                if scenario.get("error"):
                    message += f"；场景错误：{scenario['error']}"
            cases.append(
                {
                    "name": f"{scenario['id']}::{check['key']}",
                    "display_name": f"{scenario['name']} · {check['name']}",
                    "classname": f"perf.{scenario['id']}",
                    "status": "passed" if passed else "failed",
                    "duration_ms": 0,
                    "message": message,
                    "file": None,
                }
            )
    return cases

