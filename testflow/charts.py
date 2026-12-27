"""不依赖前端库的 SVG 折线图数据：后端算坐标，Jinja 模板直接渲染。"""

from __future__ import annotations

from typing import Any, Iterable


def line_chart(
    values: Iterable[Any],
    *,
    width: int = 760,
    height: int = 190,
    left: int = 46,
    right: int = 16,
    top: int = 16,
    bottom: int = 28,
    unit: str = "",
    ceiling: float | None = None,
) -> dict[str, Any]:
    """把一组数值映射到 SVG 坐标；ceiling 用于通过率等有固定上限的指标。"""
    vals = [float(v or 0) for v in values]
    blank = {
        "points": "",
        "area": "",
        "dots": [],
        "y_ticks": [],
        "x_labels": [],
        "width": width,
        "height": height,
        "base_y": top + height - top - bottom,
        "left": left,
        "right": width - right,
        "has_data": bool(vals),
    }
    if not vals:
        return blank

    hi = max(vals)
    if ceiling is not None and hi <= ceiling:
        top_value = float(ceiling)
    else:
        top_value = hi * 1.2 if hi > 0 else 1.0
    n = len(vals)
    plot_w = width - left - right
    plot_h = height - top - bottom
    base_y = top + plot_h
    coords: list[tuple[float, float]] = []
    for i, value in enumerate(vals):
        x = left + (plot_w * i / (n - 1) if n > 1 else plot_w / 2)
        y = top + plot_h * (1 - value / top_value)
        coords.append((round(x, 1), round(y, 1)))
    points = " ".join(f"{x},{y}" for x, y in coords)
    area = f"{coords[0][0]},{base_y} " + points + f" {coords[-1][0]},{base_y}"
    dots = [
        {"x": x, "y": y, "value": round(vals[i], 1), "index": i}
        for i, (x, y) in enumerate(coords)
    ]
    y_ticks = []
    for frac in (0.0, 0.5, 1.0):
        value = top_value * frac
        y = top + plot_h * (1 - frac)
        label = f"{value:.0f}" if top_value >= 10 or value == 0 else f"{value:.1f}"
        y_ticks.append({"y": round(y, 1), "label": label + (unit if frac else "")})
    x_labels = [{"x": coords[0][0], "y": height - 8, "label": "0 s"}]
    if n > 1:
        x_labels.append({"x": coords[-1][0], "y": height - 8, "label": f"{n - 1} s"})
    return {
        "points": points,
        "area": area,
        "dots": dots,
        "y_ticks": y_ticks,
        "x_labels": x_labels,
        "width": width,
        "height": height,
        "base_y": base_y,
        "left": left,
        "right": width - right,
        "has_data": True,
        "max_value": round(hi, 1),
    }


def perf_charts(summaries: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """为每个性能场景生成 RPS 与 P95 延迟两张图的数据。"""
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for scenario in summaries or []:
        points = scenario.get("timeseries") or []
        result[scenario["id"]] = {
            "rps": line_chart([p.get("rps", 0) for p in points], width=560, height=200, left=44, right=10),
            "p95": line_chart([p.get("p95_ms", 0) for p in points], width=560, height=200, left=44, right=10),
        }
    return result
