"""TestFlow 环境自检（供 Windows 批处理脚本调用，只依赖标准库）。

用法：
    python scripts/check_env.py --base          # 只检查 Python 版本（用于选择宿主解释器）
    .venv\\Scripts\\python.exe scripts/check_env.py --deps   # 再检查运行/测试所需依赖是否可导入
退出码：0 正常；2 Python 版本过低；3 依赖缺失或损坏。
"""

from __future__ import annotations

import importlib
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MIN_PYTHON = (3, 10)
REQUIRED = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "httpx": "httpx",
    "jinja2": "jinja2",
    "pydantic": "pydantic",
    "pytest": "pytest",
    "playwright": "playwright",
    "yaml": "PyYAML",
    "tzdata": "tzdata",
}


def main() -> int:
    if sys.version_info < MIN_PYTHON:
        print(f"需要 Python 3.10+，当前为 {sys.version.split()[0]}（{sys.executable}）")
        return 2
    if "--deps" in sys.argv[1:]:
        broken: list[str] = []
        for module, package in REQUIRED.items():
            try:
                importlib.import_module(module)
            except Exception as exc:  # 依赖缺失或二进制不兼容都视为环境不完整
                broken.append(f"{package}（{type(exc).__name__}）")
        try:
            # 仅导入 tzdata 还不够：确认本机真的能解析项目默认时区
            ZoneInfo("Asia/Shanghai")
        except ZoneInfoNotFoundError:
            broken.append("IANA 时区数据（无法解析 Asia/Shanghai）")
        if broken:
            print("依赖缺失或无法导入：" + "、".join(broken))
            return 3
    if "--quiet" not in sys.argv[1:]:
        print(f"Python {sys.version.split()[0]}（{sys.executable}）环境检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
