from cdex.approval import ApprovalOperation
from cdex.clients.cli_approval import CliApprovalProvider


def test_cli_approval_accepts_only_explicit_yes():
    operation = ApprovalOperation("command", "执行命令？", "pytest", "execute")
    assert CliApprovalProvider(lambda prompt: "yes").request(operation) is True
    assert CliApprovalProvider(lambda prompt: "").request(operation) is False
