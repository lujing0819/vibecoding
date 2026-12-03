import threading

import pytest

from cdex.goal import GoalReview, GoalRunner, verify_result


def test_goal_retries_with_feedback_until_verified():
    calls = []
    events = []
    finished = threading.Event()

    def invoke_agent(message):
        calls.append(message)
        return f"结果 {len(calls)}"

    def on_event(event):
        events.append(event)
        if event["type"] == "goal_finished":
            finished.set()

    responses = iter([GoalReview(passed=False, feedback="缺少测试结果"), GoalReview(passed=True, feedback="")])
    review_prompts = []

    def review_agent(prompt):
        review_prompts.append(prompt)
        return next(responses)

    runner = GoalRunner("让测试通过", invoke_agent, review_agent, on_event)
    runner.start()
    assert finished.wait(2)
    runner.close()
    assert len(calls) == 2
    assert "缺少测试结果" in calls[1]
    assert all("目标：让测试通过" in prompt for prompt in review_prompts)
    assert "主 Agent 结果：结果 1" in review_prompts[0]
    assert [event["type"] for event in events] == [
        "goal_attempt", "goal_phase", "goal_phase", "goal_result",
        "goal_attempt", "goal_phase", "goal_phase", "goal_result", "goal_finished",
    ]
    assert [event["phase"] for event in events if event["type"] == "goal_phase"] == [
        "running", "reviewing", "running", "reviewing",
    ]
    assert [event["attempt"] for event in events if event["type"] == "goal_attempt"] == [1, 2]
    assert events[-1]["status"] == "passed"


def test_goal_streams_preview_without_truncating_review_answer():
    events = []
    finished = threading.Event()
    full_answer = "最终结果" + "内容" * 60

    def on_event(event):
        events.append(event)
        if event["type"] == "goal_finished":
            finished.set()

    def stream_agent(prompt):
        yield "正在处理"
        yield full_answer

    def review_agent(prompt):
        assert full_answer in prompt
        return GoalReview(passed=True, feedback="")

    runner = GoalRunner("完成任务", lambda prompt: pytest.fail("不应调用同步执行"),
                        review_agent, on_event, stream_agent=stream_agent)
    runner.start()
    assert finished.wait(2)
    runner.close()

    progress = [event for event in events if event["type"] == "goal_progress"]
    assert [event["text"] for event in progress] == ["正在处理", full_answer[:100]]
    assert all(len(event["text"]) <= 100 for event in progress)
    assert [event["attempt"] for event in progress] == [1, 1]
    assert next(event for event in events if event["type"] == "goal_result")["answer"] == full_answer


def test_verifier_rejects_missing_feedback():
    try:
        verify_result("目标", "结果", lambda prompt: GoalReview(passed=False, feedback=""))
    except ValueError as error:
        assert "改进原因" in str(error)
    else:
        raise AssertionError("缺少反馈应被拒绝")


def test_verifier_directs_reviewer_to_workspace_files():
    prompts = []

    def review_agent(prompt):
        prompts.append(prompt)
        return GoalReview(passed=True, feedback="")

    assert verify_result("按邮件规范.txt写邮件", "文件在 /shared/邮件规范.txt", review_agent) == (True, "")
    assert "优先按目标中给出的文件名读取" in prompts[0]
    assert "尝试读取的路径及错误" in prompts[0]


@pytest.mark.parametrize("max_attempts", [None, 2])
def test_goal_stops_at_attempt_limit(max_attempts):
    attempts = []
    events = []
    finished = threading.Event()

    def invoke_agent(message):
        attempts.append(message)
        return "尚未完成"

    def on_event(event):
        events.append(event)
        if event["type"] == "goal_finished":
            finished.set()

    limit = 5 if max_attempts is None else max_attempts
    responses = iter([GoalReview(passed=False, feedback="继续修复")] * limit)
    options = {} if max_attempts is None else {"max_attempts": max_attempts}
    runner = GoalRunner("修复问题", invoke_agent, lambda prompt: next(responses), on_event, **options)
    runner.start()
    assert finished.wait(2)
    runner.close()
    assert len(attempts) == limit
    attempt_events = [event for event in events if event["type"] == "goal_attempt"]
    result_events = [event for event in events if event["type"] == "goal_result"]
    assert [event["attempt"] for event in attempt_events] == list(range(1, limit + 1))
    assert all(event["max_attempts"] == limit for event in attempt_events)
    assert result_events[-1]["exhausted"] is True
    assert all(not event["exhausted"] for event in result_events[:-1])
    assert events[-1]["status"] == "exhausted"
    assert events[-1]["attempt"] == limit


def test_goal_reports_error_and_finish():
    events = []
    finished = threading.Event()

    def invoke_agent(message):
        raise RuntimeError("执行失败")

    def on_event(event):
        events.append(event)
        if event["type"] == "goal_finished":
            finished.set()

    runner = GoalRunner("修复问题", invoke_agent, lambda prompt: "", on_event)
    runner.start()
    assert finished.wait(2)
    runner.close()
    assert [event["type"] for event in events] == [
        "goal_attempt", "goal_phase", "goal_error", "goal_finished",
    ]
    assert events[-1]["status"] == "error"
    assert events[-1]["attempt"] == 1
