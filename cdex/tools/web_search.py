"""封装 DeepSeek Web 搜索请求并转换为统一工具结果。"""

from __future__ import annotations

import json
import socket
from collections.abc import Callable
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from cdex.config import SearchConfig
from cdex.tools.contracts import result


class WebSearchInput(BaseModel):
    """定义 WebSearchInput 的结构化数据契约。"""
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=128, description="搜索关键词")
    count: int = Field(default=10, ge=1, le=50, description="返回结果数")
    need_content: bool = Field(default=False, description="是否返回网页正文")
    original_question: str | None = Field(default=None, min_length=1, max_length=128)


Transport = Callable[[str, dict[str, Any], dict[str, str], float], dict[str, Any]]


class DeepSeekSearchClient:
    """封装 DeepSeekSearchClient 相关状态与操作。"""
    def __init__(self, config: SearchConfig, transport: Transport | None = None) -> None:
        """实现 init__ 对应的内部处理逻辑。"""
        self.config = config
        self._transport = transport or _post_json

    def search(self, request: WebSearchInput) -> dict[str, Any]:
        """根据查询条件检索并返回匹配结果。"""
        if not self.config.api_key:
            return result(status="unavailable", reason="deepseek_search_not_configured")
        payload = {
            "query": request.query,
            "count": request.count,
            "need_content": request.need_content,
        }
        if request.original_question:
            payload["ori_question"] = request.original_question
        try:
            response = self._transport(
                f"{self.config.base_url}/v1/tools/search",
                payload,
                {"Authorization": f"Bearer {self.config.api_key}"},
                self.config.timeout_seconds,
            )
        except (TimeoutError, socket.timeout):
            return result(status="timeout", reason="deepseek_search_timeout")
        except HTTPError as error:
            return result(
                status="unavailable",
                reason=(
                    "deepseek_search_auth_failed"
                    if error.code in (401, 403)
                    else "deepseek_search_unavailable"
                ),
                detail={"http_status": error.code},
            )
        except (URLError, OSError, ValueError) as error:
            return result(
                status="unavailable",
                reason="deepseek_search_unavailable",
                detail={"error": str(error)},
            )

        results = []
        for item in response.get("results", []):
            url = str(item.get("url", ""))
            results.append(
                {
                    "title": str(item.get("title", "")),
                    "url": url,
                    "snippet": str(item.get("snippet", "")),
                    "summary": str(item.get("summary", "")),
                    "content": str(item.get("content", "")),
                    "published_at": item.get("date"),
                    "site_name": item.get("site_name"),
                    "authority": item.get("authority", -1),
                    "score": item.get("rerank_score", 0),
                    "citation": url,
                }
            )
        return result(status="ok", detail={"query": request.query, "results": results})


def create_web_search_tool(client: DeepSeekSearchClient) -> BaseTool:
    """创建绑定指定 DeepSeek 客户端的 LangChain Web 搜索工具。"""

    @tool(args_schema=WebSearchInput)
    def web_search(
        query: str,
        count: int = 10,
        need_content: bool = False,
        original_question: str | None = None,
    ) -> dict[str, Any]:
        """使用 DeepSeek 搜索互联网，返回带原文 URL citation 的结构化结果。"""
        return client.search(
            WebSearchInput(
                query=query,
                count=count,
                need_content=need_content,
                original_question=original_question,
            )
        )

    return web_search


def _post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
) -> dict[str, Any]:
    """实现 post_json 对应的内部处理逻辑。"""
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))
    if not isinstance(body, dict):
        raise ValueError("DeepSeek search response must be an object")
    return body

