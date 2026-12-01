"""在线程安全边界内转发主 Agent 与嵌套 Agent 的结构化执行事件。"""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import contextmanager
from typing import Any, Iterator


EventCallback = Callable[[dict[str, Any]], None]


class EventDispatcher:
    """在同一个 Engine 内把嵌套 Agent 事件转发给当前调用方。"""

    def __init__(self) -> None:
        """创建可重入锁，并将当前回调初始化为空。"""
        self._lock = threading.RLock()
        self._callback: EventCallback | None = None

    @contextmanager
    def bind(self, callback: EventCallback | None) -> Iterator[None]:
        """在上下文范围内绑定回调，退出时恢复之前的嵌套绑定。"""
        with self._lock:
            previous = self._callback
            self._callback = callback
        try:
            yield
        finally:
            with self._lock:
                self._callback = previous

    def emit(self, event: dict[str, Any]) -> None:
        """向当前订阅方发送结构化事件。"""
        with self._lock:
            callback = self._callback
        if callback is not None:
            callback(event)
