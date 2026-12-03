"""在 WSL2 中使用 bubblewrap 运行经过暂存的沙箱命令。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from uuid import uuid4

from deepagents.backends.protocol import ExecuteResponse


class WslSandboxError(RuntimeError):
    """WSL2 兜底沙箱无法初始化或执行命令时抛出的统一异常。"""


class WslSandbox:
    """通过 WSL2 和 bubblewrap 的文件系统、进程及网络命名空间执行命令。"""

    def __init__(
        self,
        shared_dir: str | Path,
        *,
        timeout: int = 120,
        max_output_bytes: int = 100_000,
        distro: str | None = None,
    ) -> None:
        # shared_dir 是宿主机上的暂存目录；只有其中的文件会映射到沙箱 /shared。
        self.shared_dir = Path(shared_dir).resolve()
        self.timeout = timeout
        self.max_output_bytes = max_output_bytes
        # 未显式传入发行版时允许通过环境变量覆盖 WSL 的默认发行版。
        self.distro = distro or os.getenv("CDEX_WSL_DISTRO")
        # 保持与 DockerSandbox 一致的可识别实例接口，便于上层记录与诊断。
        self.id = f"wsl2-{uuid4()}"
        # 初始化阶段一次性校验 WSL2、bubblewrap，并缓存 Linux 格式的共享目录路径。
        self._wsl_shared_dir = self._initialize()

    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        """在一次性 bubblewrap 沙箱中执行命令并返回统一执行结果。"""
        effective_timeout = timeout if timeout is not None else self.timeout
        # 限制最多 128 个进程及 512 MiB 虚拟内存，随后由 bash 执行原始命令。
        # 命令通过位置参数 $1 传入，避免先拼接到外层 shell 字符串造成额外展开。
        limits = "ulimit -u 128; ulimit -v 524288; exec /bin/bash -lc \"$1\""
        arguments = [
            # 创建挂载、PID、IPC、UTS、用户和网络命名空间；不使用 --share-net 即禁用外网。
            *self._wsl_prefix(user="root"), "--exec", "bwrap",
            "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            # 运行时和系统配置只读，避免被待执行代码篡改。
            "--ro-bind", "/usr", "/usr", "--ro-bind", "/bin", "/bin",
            "--ro-bind-try", "/lib", "/lib", "--ro-bind-try", "/lib64", "/lib64",
            "--ro-bind", "/etc", "/etc", "--proc", "/proc", "--dev", "/dev",
            # 临时目录仅存在于本次沙箱；宿主暂存目录是唯一可写的持久挂载点。
            "--tmpfs", "/tmp", "--dir", "/home",
            "--bind", self._wsl_shared_dir, "/shared", "--chdir", "/shared",
            # 清空继承环境后只恢复执行程序所需的最小环境变量。
            "--setenv", "HOME", "/tmp",
            "--setenv", "PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            # bwrap 需要 root 创建隔离环境，但沙箱内命令最终以 nobody 身份运行。
            "--uid", "65534", "--gid", "65534",
            "/bin/bash", "-c", limits, "cdex-wsl-sandbox", command,
        ]
        try:
            completed = subprocess.run(
                arguments,
                capture_output=True,
                timeout=effective_timeout,
                check=False,
                # 强制 WSL 使用 UTF-8，避免中文 Windows 环境下 stderr 解码为乱码。
                env={**os.environ, "WSL_UTF8": "1"},
            )
            # 与 Docker backend 保持一致：标准输出和标准错误合并后交给 Agent。
            return self._response(completed.stdout + completed.stderr, completed.returncode)
        except subprocess.TimeoutExpired as error:
            # 超时仍保留已经产生的输出，并使用常见的 124 退出码表示超时。
            output = (error.stdout or b"") + (error.stderr or b"")
            output += f"\nCommand timed out after {effective_timeout} seconds.\n".encode()
            return self._response(output, 124)
        except OSError as error:
            raise WslSandboxError(f"WSL2 沙箱执行失败: {error}") from error

    def close(self) -> None:
        """WSL2 runner 每次启动独立进程，不持有需要释放的常驻资源。"""

    def _initialize(self) -> str:
        """校验 WSL2 运行条件，并返回 shared_dir 对应的 Linux 绝对路径。"""
        try:
            # WSL1 与 WSL2 的隔离能力不同，只允许带 WSL2 内核标识的发行版。
            kernel = self._run([*self._wsl_prefix(), "--exec", "uname", "-r"])
        except OSError as error:
            raise WslSandboxError("未找到 wsl.exe，请先启用并安装 WSL2") from error
        if kernel.returncode != 0:
            raise WslSandboxError(self._failure("WSL2 不可用", kernel))
        if "wsl2" not in kernel.stdout.lower() and "microsoft-standard" not in kernel.stdout.lower():
            raise WslSandboxError(f"默认发行版不是 WSL2: {kernel.stdout.strip() or 'unknown'}")

        # 使用 root 仅用于创建命名空间和挂载；实际业务命令会在 bwrap 内降权。
        bubblewrap = self._run(
            [*self._wsl_prefix(user="root"), "--exec", "/bin/sh", "-lc", "command -v bwrap"]
        )
        if bubblewrap.returncode != 0:
            raise WslSandboxError(
                "WSL2 中未安装 bubblewrap；请运行 "
                "`wsl -u root -- apt-get update && wsl -u root -- apt-get install -y bubblewrap`"
            )

        # Windows 路径不能直接交给 Linux 挂载参数，必须先通过 wslpath 转换。
        translated = self._run(
            [*self._wsl_prefix(), "--exec", "wslpath", "-a", "-u", str(self.shared_dir)]
        )
        if translated.returncode != 0 or not translated.stdout.strip():
            raise WslSandboxError(self._failure("无法转换沙箱目录路径", translated))
        return translated.stdout.strip()

    def _wsl_prefix(self, *, user: str | None = None) -> list[str]:
        """构造包含可选发行版和用户参数的 wsl.exe 命令前缀。"""
        arguments = ["wsl.exe"]
        if self.distro:
            arguments.extend(["--distribution", self.distro])
        if user:
            arguments.extend(["--user", user])
        return arguments

    @staticmethod
    def _run(arguments: list[str]) -> subprocess.CompletedProcess[str]:
        """运行短生命周期的 WSL 探测命令，并稳定地按 UTF-8 解码输出。"""
        return subprocess.run(
            arguments,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
            env={**os.environ, "WSL_UTF8": "1"},
        )

    @staticmethod
    def _failure(message: str, process: subprocess.CompletedProcess[str]) -> str:
        """从失败进程中提取最有诊断价值的错误信息。"""
        detail = process.stderr.strip() or process.stdout.strip() or f"exit code {process.returncode}"
        return f"{message}: {detail}"

    def _response(self, output: bytes, exit_code: int) -> ExecuteResponse:
        """限制输出体积并转换为 Deep Agents 使用的统一响应结构。"""
        truncated = len(output) > self.max_output_bytes
        if truncated:
            output = output[: self.max_output_bytes]
        return ExecuteResponse(
            output=output.decode("utf-8", errors="replace"),
            exit_code=exit_code,
            truncated=truncated,
        )
