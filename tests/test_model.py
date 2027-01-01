import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from pydantic import BaseModel

from cdex import model
from cdex.config import ModelConfig


def test_chat_usage_survives_structured_output_and_streaming(tmp_path, monkeypatch):
    log_path = tmp_path / "model_usage.jsonl"
    monkeypatch.setattr(model, "MODEL_USAGE_LOG_PATH", log_path)
    usage = {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15}

    class Report(BaseModel):
        answer: str

    def generate(self, messages, **kwargs):
        message = AIMessage(content="", usage_metadata=usage, tool_calls=[{
            "name": "Report", "args": {"answer": "内部答案"}, "id": "call-1",
        }])
        return ChatResult(generations=[ChatGeneration(message=message)], llm_output={
            "token_usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        })

    def stream(self, messages, **kwargs):
        yield ChatGenerationChunk(message=AIMessageChunk(content="内部答案"))
        yield ChatGenerationChunk(message=AIMessageChunk(content="", usage_metadata=usage))

    monkeypatch.setattr(model.ChatOpenAI, "_generate", generate)
    monkeypatch.setattr(model.ChatOpenAI, "_stream", stream)
    chat = model.create_chat_model(ModelConfig("gpt-4o-mini", "内部密钥"))
    report = chat.with_structured_output(Report, method="function_calling").invoke("内部问题")
    assert report.answer == "内部答案"
    assert list(chat.stream("内部问题"))

    log_text = log_path.read_text(encoding="utf-8")
    entries = [json.loads(line) for line in log_text.splitlines()]
    assert [(entry["model"], entry["input_tokens"], entry["output_tokens"], entry["total_tokens"])
            for entry in entries] == [("gpt-4o-mini", 12, 3, 15)] * 2
    assert "内部" not in log_text


def test_embedding_usage_is_logged_per_api_batch(tmp_path, monkeypatch):
    log_path = tmp_path / "model_usage.jsonl"
    monkeypatch.setattr(model, "MODEL_USAGE_LOG_PATH", log_path)
    config = ModelConfig("chat", "test-key", embedding_model="test-embedding")

    def create(*, input, **kwargs):
        return {"data": [{"embedding": [1.0]} for _ in input], "usage": {"total_tokens": len(input) * 2}}

    async def create_async(**kwargs):
        response = create(**kwargs)
        response.pop("usage")
        return response

    embeddings = model.OpenAIEmbeddings(
        model=config.embedding_model,
        client=SimpleNamespace(create=create),
        async_client=SimpleNamespace(create=create_async),
        chunk_size=20,
        check_embedding_ctx_length=False,
    )
    monkeypatch.setattr(model, "OpenAIEmbeddings", lambda **kwargs: embeddings)
    tracked = model.create_embeddings(config)
    assert tracked.embed_documents(["内部文档"] * 21) == [[1.0]] * 21
    assert asyncio.run(tracked.aembed_query("内部查询")) == [1.0]

    entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert [entry["model"] for entry in entries] == ["test-embedding"] * 3
    assert [entry["input_tokens"] for entry in entries] == [40, 2, None]
    assert [entry["output_tokens"] for entry in entries] == [0, 0, 0]


def test_local_safeguard_uses_local_weights_and_logs_only_usage(tmp_path, monkeypatch):
    weights = tmp_path / "guard.gguf"
    weights.touch()
    log_path = tmp_path / "usage.jsonl"
    schema = {"type": "object", "properties": {"category": {"type": "string"}}}

    def complete(*, messages, response_format, **kwargs):
        assert messages == [{"role": "system", "content": "rules"}, {"role": "user", "content": "待审核内容"}]
        assert response_format == {"type": "json_object", "schema": schema}
        return {
            "choices": [{"message": {"content": '{"category":"safe"}'}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 4},
        }

    def load(path):
        assert path == weights.resolve()
        return SimpleNamespace(create_chat_completion=complete)

    monkeypatch.setattr(model, "_load_local_safeguard_model", load)
    monkeypatch.setattr(model, "MODEL_USAGE_LOG_PATH", log_path)
    assert model.run_local_safeguard(str(weights), policy="rules", query="待审核内容", schema=schema) == '{"category":"safe"}'
    log_text = log_path.read_text(encoding="utf-8")
    assert "待审核内容" not in log_text
    entry = json.loads(log_text)
    assert (entry["task"], entry["input_tokens"], entry["output_tokens"]) == ("safeguard", 10, 4)


def test_bailian_safeguard_reuses_config_and_structured_output(monkeypatch):
    class Decision(BaseModel):
        category: str

    class ChatModel:
        def with_structured_output(self, schema, *, method):
            assert schema is Decision
            assert method == "function_calling"
            return self

        def invoke(self, messages):
            assert messages == [("system", "rules"), ("human", "审核文本")]
            return Decision(category="safe")

    original = ModelConfig("primary", "test-key", "https://dashscope.aliyuncs.com/compatible-mode/v1", 0.5)
    settings = SimpleNamespace(model=original)
    monkeypatch.setattr(model, "load_config", lambda: settings)

    def create(config, *, task):
        assert config.api_key == original.api_key
        assert config.base_url == original.base_url
        assert config.model_name == "qwen-plus"
        assert config.temperature == 0
        assert task == "safeguard"
        return ChatModel()

    monkeypatch.setattr(model, "create_chat_model", create)
    decision = model.run_bailian_safeguard("qwen-plus", policy="rules", query="审核文本", schema=Decision)
    assert decision.category == "safe"

    settings.model = ModelConfig("primary", "test-key", "https://example.test/compatible-mode/v1")
    with pytest.raises(ValueError, match="百炼"):
        model.run_bailian_safeguard("qwen-plus", policy="rules", query="审核文本", schema=Decision)
