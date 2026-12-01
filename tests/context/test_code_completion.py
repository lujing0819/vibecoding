import json

from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import ToolMessage

from cdex.context.code_completion import CodeToolCompletionMiddleware


def test_main_agent_stops_after_successful_code_tool_result():
    middleware = CodeToolCompletionMiddleware()
    middleware.before_agent({}, None)
    request = ToolCallRequest(
        tool_call={
            "name": "code_tool",
            "args": {"requirement": "写快速排序"},
            "id": "code-1",
            "type": "tool_call",
        },
        tool=None,
        state={},
        runtime=None,
    )
    middleware.wrap_tool_call(
        request,
        lambda value: ToolMessage(
            content=json.dumps({
                "status": "ok",
                "reason": "",
                "retryable": False,
                "detail": {
                    "command": "python quicksort.py",
                    "exit_code": 0,
                    "output": "tests passed",
                },
            }, ensure_ascii=False),
            tool_call_id="code-1",
            name="code_tool",
        ),
    )

    update = middleware.before_model({}, None)

    assert update["jump_to"] == "end"
    assert update["messages"][0].content == (
        "沙箱命令执行成功：python quicksort.py\ntests passed"
    )
