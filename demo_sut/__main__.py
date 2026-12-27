"""命令行入口：python -m demo_sut --port 8601 --db data/demo_sut.db"""

from __future__ import annotations

import argparse
import os

import uvicorn

from .app import create_app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m demo_sut", description="TaskFlow 示例被测系统")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("TASKFLOW_DEMO_PORT", "8601")))
    parser.add_argument("--db", default=None, help="SQLite 数据库文件路径")
    parser.add_argument("--seed", dest="seed", action="store_true", default=None, help="表为空时写入演示任务")
    parser.add_argument("--no-seed", dest="seed", action="store_false", help="不写入演示任务")
    args = parser.parse_args(argv)
    app = create_app(db_path=args.db, seed_tasks=args.seed)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()

