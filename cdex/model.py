"""统一创建模型并记录服务端报告的 token 用量。"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import math
import os
import re
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache, wraps
from pathlib import Path
from threading import Lock
from typing import Any, TypeVar
from urllib.parse import urlsplit

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.outputs import LLMResult
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langsmith import tracing_context
from pydantic import BaseModel

from cdex.config import ModelConfig, load_config
from cdex.memory.environment import load_memory_env
from cdex.paths import MODEL_USAGE_LOG_PATH


# 记忆任务共用环境变量 MODEL 指定的聊天模型，按用途设置生成温度。
_MEMORY_TEMPERATURES = {
    "extract": 0.1,  # 从新增对话提取可长期复用的碎片记忆，写入 Notes。
    "build_wiki": 0.1,  # 将碎片记忆整理成主题 Wiki，并更新记忆读取路由。
    "personalize": 0.1,  # 根据近期完整问答更新记忆筛选和重要性规则。
    "audit": 0,  # 根据来源笔记和原始对话核验 Wiki 中的事实。
    "merge": 0,  # 识别并合并重叠的 Wiki 主题，更新读取路由。
    "generate_test_dialogues": 0.8,  # 生成用于测试长期记忆流程的模拟对话。
}

_logger = logging.getLogger(__name__)
_usage_lock = Lock()


def _append_usage_line(line: bytes) -> None:
    with _usage_lock:
        MODEL_USAGE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with MODEL_USAGE_LOG_PATH.open("ab", buffering=0) as log:
            if os.name == "nt":
                import msvcrt

                log.seek(0)
                msvcrt.locking(log.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    log.write(line)
                finally:
                    log.seek(0)
                    msvcrt.locking(log.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                log.write(line)


def _token_count(usage: Mapping[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = usage.get(key)
        if type(value) is int and value >= 0:
            return value
    return None


def record_model_usage(
    model: str, kind: str, task: str, usage: Any = None, *, status: str = "ok",
) -> None:
    """追加一条用量记录，缺失的计数保留为 null。"""
    usage = usage if isinstance(usage, Mapping) else {}
    input_tokens = _token_count(usage, "input_tokens", "prompt_tokens")
    output_tokens = _token_count(usage, "output_tokens", "completion_tokens")
    total_tokens = _token_count(usage, "total_tokens")
    if kind in {"embedding", "rerank"} and status == "ok":
        if output_tokens is None:
            output_tokens = 0
        if input_tokens is None and output_tokens == 0:
            input_tokens = total_tokens
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "kind": kind,
        "task": task,
        "status": status,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }
    try:
        _append_usage_line((json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
    except OSError as error:
        _logger.warning("无法写入模型用量日志：%s", error)


def log_token_usage(kind: str, task: str):
    """为返回服务端 usage 的模型接口记录用量，支持同步和异步接口。"""
    def decorate(call):
        def record_response(client, response):
            if isinstance(response, Mapping):
                usage = response.get("usage")
            else:
                usage = getattr(response, "usage", None)
                if hasattr(usage, "model_dump"):
                    usage = usage.model_dump()
            record_model_usage(client.model, kind, task, usage)
            return response

        if inspect.iscoroutinefunction(call):
            @wraps(call)
            async def async_call(client, *args, **kwargs):
                try:
                    response = await call(client, *args, **kwargs)
                except Exception:
                    record_model_usage(client.model, kind, task, status="error")
                    raise
                return record_response(client, response)

            return async_call

        @wraps(call)
        def sync_call(client, *args, **kwargs):
            try:
                response = call(client, *args, **kwargs)
            except Exception:
                record_model_usage(client.model, kind, task, status="error")
                raise
            return record_response(client, response)

        return sync_call

    return decorate


class _ChatUsageCallback(BaseCallbackHandler):
    def __init__(self, model: str, task: str) -> None:
        self.model = model
        self.task = task

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        usage = (response.llm_output or {}).get("token_usage")
        if not usage:
            usage = next((
                generation.message.usage_metadata
                for generations in response.generations
                for generation in generations
                if getattr(getattr(generation, "message", None), "usage_metadata", None)
            ), None)
        record_model_usage(self.model, "chat", self.task, usage)

    def on_llm_error(self, error: BaseException, **kwargs: Any) -> None:
        record_model_usage(self.model, "chat", self.task, status="error")


@dataclass(frozen=True, slots=True)
class MemoryModelConfig:
    model_name: str
    api_key: str
    base_url: str | None


def create_chat_model(config: ModelConfig, *, task: str = "chat") -> ChatOpenAI:
    """为 Agent 推理、请求分类和文档问答创建聊天模型。

    主 Agent 将模型复用于子任务、技能执行和会话摘要。Goal 的只读审核引擎也使用此工厂。
    """
    return ChatOpenAI(
        model=config.model_name,
        api_key=config.api_key,
        base_url=config.base_url,
        temperature=config.temperature,
        use_responses_api=False,
        callbacks=[_ChatUsageCallback(config.model_name, task)],
    )


_Decision = TypeVar("_Decision", bound=BaseModel)


def run_bailian_safeguard(
    model_name: str, *, policy: str, query: str, schema: type[_Decision],
) -> _Decision:
    """用现有百炼连接对已完成本地筛查的文本做语义分类。"""
    config = load_config().model
    endpoint = urlsplit(config.base_url)
    if endpoint.scheme != "https" or endpoint.netloc.lower() not in {
        "dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com", "dashscope-us.aliyuncs.com",
    } or endpoint.path != "/compatible-mode/v1" or endpoint.query or endpoint.fragment:
        raise ValueError("语义护栏需要阿里云百炼的 HTTPS 兼容端点")
    model = create_chat_model(replace(config, model_name=model_name, temperature=0), task="safeguard")
    with tracing_context(enabled=False):
        classifier = model.with_structured_output(schema, method="function_calling")
        return classifier.invoke([("system", policy), ("human", query)])


_local_safeguard_lock = Lock()


@lru_cache(maxsize=1)
def _load_local_safeguard_model(path: Path) -> Any:
    from llama_cpp import Llama

    return Llama(model_path=str(path), n_ctx=8192, verbose=False)


def run_local_safeguard(
    model_path: str, *, policy: str, query: str, schema: dict[str, Any],
) -> str:
    """用本地 GGUF 权重分类输入，并将生成结果限制为所给 JSON 结构。"""
    path = Path(model_path).expanduser().resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != ".gguf":
        raise ValueError("护栏模型必须是本地 GGUF 文件")
    with _local_safeguard_lock:
        model = _load_local_safeguard_model(path)
        response = model.create_chat_completion(
            messages=[{"role": "system", "content": policy}, {"role": "user", "content": query}],
            response_format={"type": "json_object", "schema": schema},
            temperature=0,
            max_tokens=64,
        )
    record_model_usage(path.stem, "chat", "safeguard", response.get("usage"))
    return response["choices"][0]["message"]["content"]


def create_skill_review_model(config: ModelConfig) -> ChatOpenAI:
    """用固定温度分析任务执行记录，判断是否应提炼为可复用技能。"""
    return create_chat_model(replace(config, temperature=0), task="skill_review")


def load_memory_model_config() -> MemoryModelConfig:
    """读取记忆脚本的模型配置，保留进程环境变量优先级。"""
    load_memory_env()
    api_key = os.environ.get("BAILIAN_API_KEY") or os.environ.get("OPENAI_API_KEY")
    model_name = os.environ.get("MODEL")
    if not api_key or not model_name:
        raise SystemExit(".env 中必须配置 BAILIAN_API_KEY（或 OPENAI_API_KEY）和 MODEL")
    return MemoryModelConfig(model_name, api_key, os.environ.get("BAILIAN_BASE_URL"))


def create_memory_model(config: MemoryModelConfig, *, task: str) -> ChatOpenAI:
    """为记忆提取、Wiki 维护或测试对话生成创建聊天模型。"""
    return ChatOpenAI(
        model=config.model_name,
        api_key=config.api_key,
        base_url=config.base_url,
        temperature=_MEMORY_TEMPERATURES[task],
        callbacks=[_ChatUsageCallback(config.model_name, task)],
    )


def create_embeddings(config: ModelConfig) -> OpenAIEmbeddings:
    """将长文档的分块和查询转换为向量，供 RAG 初步召回相关片段。"""
    embeddings = OpenAIEmbeddings(
        model=config.embedding_model,
        api_key=config.api_key,
        base_url=config.base_url,
        chunk_size=20,
        check_embedding_ctx_length=False,
    )
    embeddings.client = _EmbeddingClient(embeddings.client, embeddings.model)
    embeddings.async_client = _AsyncEmbeddingClient(embeddings.async_client, embeddings.model)
    return embeddings


class _EmbeddingClient:
    def __init__(self, client: Any, model: str) -> None:
        self.client = client
        self.model = model

    @log_token_usage("embedding", "document_retrieval")
    def create(self, **kwargs: Any) -> Any:
        return self.client.create(**kwargs)


class _AsyncEmbeddingClient(_EmbeddingClient):
    @log_token_usage("embedding", "document_retrieval")
    async def create(self, **kwargs: Any) -> Any:
        return await self.client.create(**kwargs)


class LocalHashEmbeddings(Embeddings):
    """为未注入嵌入客户端的文档检索提供本地字符 n-gram 哈希向量。"""

    dimensions = 384

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        normalized = re.sub(r"\s+", " ", text.lower()).strip()
        features = normalized.split()
        features.extend(normalized[index : index + 2] for index in range(len(normalized) - 1))
        vector = [0.0] * self.dimensions
        for feature in features:
            digest = hashlib.md5(feature.encode("utf-8"), usedforsecurity=False).digest()
            position = int.from_bytes(digest[:4], "big") % self.dimensions
            vector[position] += -1.0 if digest[4] & 1 else 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector


class BailianReranker:
    """调用百炼重排模型，从候选文档中选出最相关的结果。"""

    def __init__(self, api_key: str, model: str, base_url: str, timeout: float = 30.0) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.timeout = timeout

    def rerank(self, query: str, documents: list[Document], *, top_n: int) -> list[Document]:
        body = self._request(query, documents, top_n)
        results = body.get("output", {}).get("results", [])
        ranked: list[Document] = []
        for item in results:
            index = item.get("index")
            if isinstance(index, int) and 0 <= index < len(documents):
                ranked.append(documents[index])
        if not ranked:
            raise RuntimeError("百炼 rerank 未返回有效结果")
        return ranked[:top_n]

    @log_token_usage("rerank", "document_retrieval")
    def _request(self, query: str, documents: list[Document], top_n: int) -> dict[str, Any]:
        payload = json.dumps(
            {
                "model": self.model,
                "input": {
                    "query": query,
                    "documents": [document.page_content for document in documents],
                },
                "parameters": {"top_n": top_n, "return_documents": False},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            self.base_url,
            data=payload,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))


def create_reranker(config: ModelConfig) -> BailianReranker:
    """按查询相关性重排向量召回的片段，供聊天模型生成答案。"""
    return BailianReranker(config.api_key, config.rerank_model, config.rerank_base_url)


def mineru_model_version() -> str:
    """获取发送给 MinerU 文档解析请求的模型版本。"""
    return os.environ.get("MINERU_MODEL_VERSION", "vlm").strip() or "vlm"
