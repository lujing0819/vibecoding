from cdex.approval import ApprovalOperation
from cdex.clients.cli_approval import CliApprovalProvider


def test_cli_approval_accepts_only_explicit_yes():
    operation = ApprovalOperation("command", "执行命令？", "pytest", "execute")
    assert CliApprovalProvider(lambda prompt: "yes").request(operation) is True
    assert CliApprovalProvider(lambda prompt: "").request(operation) is False


def test_cli_approval_all_applies_only_to_current_request():
    answers = iter(["all", ""])
    provider = CliApprovalProvider(lambda prompt: next(answers))
    operation = ApprovalOperation("command", "执行命令？", "pytest", "execute")
    provider.begin_request()
    assert provider.request(operation) is True
    assert provider.request(operation) is True
    provider.end_request()
    assert provider.request(operation) is False
