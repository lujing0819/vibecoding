"""提供 cdex 命令行入口、交互循环和终端进度展示。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from cdex.config import ConfigurationError, load_config
from cdex.engine import create_agent_engine
from cdex.mcp import preflight_remote_mcp
from cdex.web import serve


def main() -> None:
    """解析入口参数并执行该模块的主流程。"""
    parser = argparse.ArgumentParser(description="Deep Agents 编码助手")
    parser.add_argument("message", nargs="*", help="要交给 Agent 的任务；省略后进入交互模式")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="Agent 可访问的项目根目录")
    parser.add_argument("--web", action="store_true", help="启动网页交互模式")
    parser.add_argument("--host", default="127.0.0.1", help="Web 服务监听地址")
    parser.add_argument("--port", type=int, default=8765, help="Web 服务监听端口")
    args = parser.parse_args()

    try:
        if args.web:
            # Web 模式按需创建 workspace Engine，因此先独立校验远程 MCP，
            # 让 401、URL 或 headers 错误在 cdex --web 启动时立即出现在后端。
            settings = load_config(args.project)
            preflight_remote_mcp(settings.mcp)
            serve(args.host, args.port)
            return
        engine = create_agent_engine(project_root=args.project)
        for warning in engine.startup_warnings:
            print(f"提醒: {warning}", file=sys.stderr)
        try:
            if args.message:
                print(engine.invoke(" ".join(args.message), progress_callback=_print_progress))
                return
            _interactive_loop(engine)
        finally:
            engine.close()
    except (ConfigurationError, KeyboardInterrupt) as error:
        if isinstance(error, ConfigurationError):
            print(f"配置错误: {error}", file=sys.stderr)
            raise SystemExit(2) from error
        print("\n已退出。")


def _interactive_loop(engine: object) -> None:
    """实现 interactive_loop 对应的内部处理逻辑。"""
    print("cdex Agent 已启动。输入 exit 或 quit 退出；支持 /clear 和 /compress。")
    while True:
        message = input("\n你> ").strip()
        if message.lower() in {"exit", "quit"}:
            return
        if message:
            print(f"\nAgent> {engine.invoke(message, progress_callback=_print_progress)}")


def _print_progress(event: dict[str, Any]) -> None:
    """实现 print_progress 对应的内部处理逻辑。"""
    mode = event.get("mode", "普通模式")
    event_type = event.get("type")
    if event_type == "tool_start":
        print(f"\n[{mode}][调用工具] {event.get('tool', 'unknown')}: 执行中", flush=True)
    elif event_type == "tool_end":
        status = "失败" if event.get("status") == "failed" else "成功"
        print(f"[{mode}][工具状态] {event.get('tool', 'unknown')}: {status}", flush=True)
    elif event_type == "nested_model":
        print(f"[code_tool][模型] 第 {event.get('call')} 次推理", flush=True)
    elif event_type == "nested_tool_start":
        print(f"[code_tool][调用工具] {event.get('tool', 'unknown')}: 执行中", flush=True)
    elif event_type == "nested_tool_end":
        status = "失败" if event.get("status") == "failed" else "成功"
        print(f"[code_tool][工具状态] {event.get('tool', 'unknown')}: {status}", flush=True)


if __name__ == "__main__":
    main()

