import threading

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from cdex.config import ContextCompressionConfig
from cdex.context.compression import AsyncContextCompressionMiddleware, _transcript


class BlockingSummaryModel:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.prompt = ""

    def invoke(self, messages):
        self.prompt = messages[0].content
        self.started.set()
        self.release.wait(timeout=5)
        return AIMessage(content="历史摘要")


def history(turns=5):
    messages = []
    for number in range(1, turns + 1):
        messages.extend([
            HumanMessage(id=f"u{number}", content=f"用户第{number}轮"),
            AIMessage(
                id=f"a{number}",
                content=f"助手第{number}轮",
                tool_calls=[{
                    "name": "demo",
                    "args": {"secret": f"call-{number}"},
                    "id": f"call-{number}",
                }],
            ),
            ToolMessage(
                id=f"t{number}",
                content=f"tool-result-{number}",
                tool_call_id=f"call-{number}",
            ),
        ])
    return messages


def test_transcript_discards_tool_calls_and_results():
    transcript = _transcript(history(1))

    assert "用户第1轮" in transcript
    assert "助手第1轮" in transcript
    assert "call-1" not in transcript
    assert "tool-result-1" not in transcript


def test_async_compression_does_not_block_and_keeps_recent_turns():
    model = BlockingSummaryModel()
    middleware = AsyncContextCompressionMiddleware(
        model,
        ContextCompressionConfig(total_tokens=1, token_threshold=1, keep_recent_turns=3),
    )
    messages = history(5)

    middleware._schedule_if_needed(messages, [])

    assert model.started.wait(timeout=1)
    usage = middleware.usage()
    assert usage["used_tokens"] > 0
    assert usage["total_tokens"] == 1
    assert usage["usage_ratio"] == usage["used_tokens"]
    assert usage["trigger_tokens"] == 1
    assert middleware._apply_completed(messages) == messages
    assert "用户第1轮" in model.prompt
    assert "用户第2轮" in model.prompt
    assert "用户第3轮" not in model.prompt
    assert "tool-result" not in model.prompt
    assert "第 1 到第 2 轮" in model.prompt

    model.release.set()
    middleware._future.result(timeout=2)
    compressed = middleware._apply_completed(messages)

    assert len(compressed) == 10
    assert compressed[0].content == "历史摘要"
    assert compressed[0].additional_kwargs["compressed_turn_range"] == [1, 2]
    assert [message.id for message in compressed[1:]] == [
        "u3", "a3", "t3", "u4", "a4", "t4", "u5", "a5", "t5"
    ]
    middleware.close()


def test_repeated_compression_accumulates_original_boundaries():
    model = BlockingSummaryModel()
    model.release.set()
    middleware = AsyncContextCompressionMiddleware(
        model,
        ContextCompressionConfig(total_tokens=1, token_threshold=1, keep_recent_turns=3),
    )
    original = history(5)
    middleware._schedule_if_needed(original, [])
    middleware._future.result(timeout=2)
    compressed = middleware._apply_completed(original)

    extended = [
        *compressed,
        HumanMessage(id="u6", content="用户第6轮"),
        AIMessage(id="a6", content="助手第6轮"),
    ]
    middleware._schedule_if_needed(extended, [])
    middleware._future.result(timeout=2)
    final_view = middleware._apply_completed([*original, extended[-2], extended[-1]])

    assert final_view[0].content == "历史摘要"
    assert final_view[0].additional_kwargs["compressed_turn_range"] == [1, 3]
    assert [message.id for message in final_view[1:]] == [
        "u4", "a4", "t4", "u5", "a5", "t5", "u6", "a6"
    ]
    middleware.close()


def test_manual_compression_uses_existing_summary_view():
    class MutableSummaryModel:
        response = "第一次摘要"

        def invoke(self, messages):
            return AIMessage(content=self.response)

    model = MutableSummaryModel()
    middleware = AsyncContextCompressionMiddleware(
        model,
        ContextCompressionConfig(total_tokens=1000, token_threshold=0.5, keep_recent_turns=1),
    )
    original = [
        HumanMessage(content="用户第1轮", id="u1"),
        AIMessage(content="助手第1轮", id="a1"),
        HumanMessage(content="用户第2轮", id="u2"),
        AIMessage(content="助手第2轮", id="a2"),
    ]

    assert middleware.compress_now(original) is True
    model.response = "第二次摘要"
    extended = [
        *original,
        HumanMessage(content="用户第3轮", id="u3"),
        AIMessage(content="助手第3轮", id="a3"),
    ]
    assert middleware.compress_now(extended) is True

    final_view = middleware._apply_completed(extended)
    assert final_view[0].additional_kwargs["compressed_turn_range"] == [1, 2]
    assert [message.id for message in final_view[1:]] == ["u3", "a3"]
    middleware.close()
