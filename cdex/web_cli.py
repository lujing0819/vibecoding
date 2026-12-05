"""独立 Web 客户端命令行入口。"""

from __future__ import annotations

import argparse
from pathlib import Path

from cdex.config import ConfigurationError, load_config
from cdex.mcp import preflight_remote_mcp
from cdex.web import serve


def run(*, project: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    """校验 Web 客户端配置并启动服务。"""
    settings = load_config(project)
    preflight_remote_mcp(settings.mcp)
    serve(host, port)


def main() -> None:
    parser = argparse.ArgumentParser(description="启动 cdex Web 客户端")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="启动时用于校验配置的项目")
    parser.add_argument("--host", default="127.0.0.1", help="Web 服务监听地址")
    parser.add_argument("--port", type=int, default=8765, help="Web 服务监听端口")
    args = parser.parse_args()
    try:
        run(project=args.project, host=args.host, port=args.port)
    except ConfigurationError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
