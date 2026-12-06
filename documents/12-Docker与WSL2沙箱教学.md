# Docker 与 WSL2 沙箱教学

本文面向希望理解、使用或维护 cdex 执行沙箱的开发者。项目包含两种命令执行沙箱：首选的 **Docker 沙箱**，以及 Docker 不可用时自动启用的 **WSL2 + bubblewrap 沙箱**。二者共享同一套上层文件暂存、审批和结果返回逻辑。

## 1. 沙箱解决什么问题

Agent 一方面需要修改真实项目文件，另一方面又需要运行代码、测试或安装命令。直接在宿主机执行模型生成的命令风险较高，因此项目将这两类能力分开：

| 能力 | 执行位置 | 是否直接影响项目 |
|---|---|---|
| `read_file`、`write_file`、`edit_file`、`delete_file` | `project_root` | 是，文件工具直接操作工作区 |
| `code_tool` / backend `execute()` | Docker 或 WSL2 沙箱 | 否，命令只看到暂存副本 |

换句话说，`ProjectDockerBackend` 不是“把整个项目放进容器”，而是一座桥：文件工具连接真实工作区，命令执行连接隔离沙箱。

```text
用户请求
   │
   ▼
Agent ──文件工具──────────────► project_root（真实项目）
   │
   └── code_tool / execute
             │
             ├── 权限审批
             ├── 清空 ~/.cdex/sandbox
             ├── 只复制命令明确点名的文件
             ▼
       /shared（沙箱工作目录）
             │
             ├── DockerSandbox（首选）
             └── WSL2 + bubblewrap（自动兜底）
```

## 2. 两种沙箱如何选择

`ProjectDockerBackend` 初始化时按固定顺序选择执行器：

1. 尝试创建 `DockerSandbox`。
2. Docker 抛出 `DockerError` 时，尝试创建 `WslSandbox`。
3. 两者都不可用时，终止 Agent 初始化并报告两个失败原因。

系统不会为了“确保命令能运行”而退回 Windows 宿主机直接执行。这是有意设置的安全边界。

两种实现对上层都暴露 `id`、`execute()` 和 `close()`，并统一返回 `ExecuteResponse`，因此 `code_tool` 不需要知道当前使用的是哪一种沙箱。

## 3. 共同的执行流程

### 3.1 用户审批

`execute()` 首先把命令分类为普通命令或依赖安装命令，然后通过 `ApprovalProvider` 请求用户批准。拒绝时返回退出码 `126`，命令不会进入沙箱。

依赖安装通过以下命令特征识别：

```text
pip install、uv add、poetry add、npm install、pnpm add、yarn add、cargo add
```

### 3.2 路径规范化

沙箱中的项目根目录是 `/shared`，不是 `/workspace`。

- `python /shared/app.py` 会规范化为 `python app.py`。
- `cd /workspace` 会直接报错。
- 文件工具使用工作区路径，不能把 `/shared/output.txt` 当作真实项目路径写入。

### 3.3 最小文件暂存

每次执行命令前，系统都会清空 `~/.cdex/sandbox`，再分析命令参数，只复制满足以下条件的文件：

- 文件位于 `project_root` 内；
- 文件真实存在且是普通文件；
- 文件在命令中被明确点名；
- 文件不是 `.env`；
- 后缀不是 `.key`、`.pem`、`.p12` 或 `.pfx`；
- 文件不位于沙箱暂存目录本身。

例如项目中存在 `app.py`、`config.json` 和 `.env`：

```text
python app.py --config config.json
```

会暂存 `app.py` 和 `config.json`，但不会暂存 `.env` 或其他未提及文件。

目录不会被递归复制。因此：

```text
pytest tests
```

不会自动复制整个 `tests` 目录。调用者必须明确点名需要的文件，或者先设计一个只依赖少量明确输入的验证命令。

有一个有限的便利规则：执行 `python -c` 时，系统会识别源码中的顶层 `import module` 和 `from module import ...`，并补充暂存对应的 `module.py` 或 `module/__init__.py`。它不是完整的 Python 依赖分析器，不会递归解析间接导入。

### 3.4 输出与临时产物

命令以 `/shared` 为当前目录执行。程序生成的文件会写入宿主机的 `~/.cdex/sandbox`，不会自动同步回真实项目。

暂存目录会在下一次命令执行前被清空，所以它不能作为长期构建缓存或持久存储。需要保留的代码应由 Agent 使用文件工具明确写回工作区。

## 4. Docker 沙箱

### 4.1 启动配置

Docker 是默认执行器，由 `deepagents_docker.DockerSandbox` 提供。项目创建它时传入以下限制：

| 配置 | 值 | 作用 |
|---|---:|---|
| `shared_dir` | `~/.cdex/sandbox` | 映射到隔离环境的共享工作目录 |
| `allow_outbound_traffic` | `False` | 禁止主动访问外网 |
| `timeout` | 120 秒 | 默认执行超时 |
| `max_output_bytes` | 100,000 | 限制返回输出大小 |
| `memory` | 512 MiB | 限制内存 |
| `cpus` | 1.0 | 限制 CPU |
| `pids_limit` | 128 | 限制进程数量 |

单次 `code_tool` 调用可以传入 1 至 600 秒的超时；最终由 backend 传给底层执行器。

### 4.2 适用场景

Docker 沙箱适合作为开发机和 CI 的首选方案：环境行为清晰、资源限制直接，并且不依赖 Windows 的 WSL 配置。

使用前应确认：

```powershell
docker version
docker info
```

Docker CLI 存在但守护进程未启动时，初始化仍会失败并进入 WSL2 兜底流程。

## 5. WSL2 + bubblewrap 沙箱

### 5.1 为什么还需要 bubblewrap

WSL2 本身是 Linux 虚拟化环境，但仅仅执行 `wsl.exe bash -lc ...` 仍会让命令看到发行版中的大量资源。`WslSandbox` 进一步使用 bubblewrap 创建一次性 Linux 命名空间，缩小文件系统、网络、用户和进程边界。

### 5.2 初始化检查

`WslSandbox` 启动时依次检查：

1. `wsl.exe` 是否存在；
2. `uname -r` 是否表明当前发行版运行在 WSL2；
3. root 用户下是否能找到 `bwrap`；
4. `wslpath` 能否把 Windows 暂存目录转换为 Linux 路径。

默认使用 WSL 的默认发行版。要指定发行版，可设置：

```powershell
$env:CDEX_WSL_DISTRO = "Ubuntu-24.04"
```

安装 bubblewrap：

```powershell
wsl -u root -- apt-get update
wsl -u root -- apt-get install -y bubblewrap
```

### 5.3 bubblewrap 隔离边界

每次命令都会创建新的 bubblewrap 进程，主要限制如下：

- 使用 `--unshare-all` 隔离挂载、PID、IPC、UTS、用户和网络命名空间；
- 不启用 `--share-net`，因此沙箱没有外网；
- `/usr`、`/bin`、`/lib*` 和 `/etc` 以只读方式挂载；
- `/tmp` 是本次运行独享的内存文件系统；
- 只有宿主暂存目录可写，并绑定为 `/shared`；
- 当前目录固定为 `/shared`；
- 清空继承环境，只设置最小化的 `HOME` 和 `PATH`；
- bubblewrap 由 root 创建，但业务命令以 UID/GID `65534`（`nobody`）运行；
- `ulimit -u 128` 限制进程数；
- `ulimit -v 524288` 将虚拟内存限制为 512 MiB；
- 父进程结束时沙箱随之退出。

命令超时时返回退出码 `124`，并保留超时前已经产生的输出。标准输出和标准错误会合并，超过 100,000 字节时截断并设置 `truncated=True`。

## 6. 两种沙箱对比

| 维度 | Docker | WSL2 + bubblewrap |
|---|---|---|
| 使用优先级 | 首选 | Docker 失败后自动兜底 |
| 运行平台 | 安装并启动 Docker 的环境 | Windows + WSL2 |
| 外网 | 禁用 | 通过网络命名空间禁用 |
| 内存限制 | Docker `512m` | `ulimit -v 524288` |
| CPU 限制 | 1 CPU | 未单独设置 CPU 配额 |
| 进程限制 | 128 | `ulimit -u 128` |
| 系统目录 | 由 DockerSandbox 管理 | 明确只读挂载 Linux 系统目录 |
| 执行生命周期 | 底层 DockerSandbox 管理 | 每次执行创建一次性 bwrap 进程 |
| 工作目录 | 共享目录 | `/shared` |
| 上层暂存策略 | 相同 | 相同 |

需要注意，两种实现追求一致的安全目标和调用协议，但底层机制并非完全等价。例如 WSL2 版本当前没有单独的 CPU 配额。

## 7. 从 Agent 到沙箱的调用链

```text
create_agent_engine()
  └─ ProjectDockerBackend(...)
       ├─ DockerSandbox(...)
       └─ DockerError → WslSandbox(...)

build_agent_tools()
  └─ create_code_tool(backend)
       └─ code_tool(command, timeout)
            └─ backend.execute(command)
                 ├─ ApprovalProvider.request(...)
                 ├─ normalize paths
                 ├─ stage_command_files(command)
                 └─ selected_sandbox.execute(command)
```

关键实现文件：

- `cdex/sandbox_backend.py`：统一 backend、审批、路径处理、文件暂存和 Docker/WSL2 选择。
- `cdex/wsl_sandbox.py`：WSL2 检测及 bubblewrap 命令构造。
- `cdex/tools/code_tool.py`：向 Agent 暴露结构化沙箱工具。
- `cdex/engine.py`：创建 backend，并在两种沙箱都不可用时阻止 Agent 启动。
- `cdex/paths.py`：定义宿主机沙箱暂存目录。

## 8. 常见问题与排查

### 8.1 提示 Docker 和 WSL2 都不可用

错误会同时包含 Docker 原因和 WSL2 原因。先选择其中一种执行环境修复即可：

- Docker 路线：确认 Docker Desktop/daemon 已启动，执行 `docker info`。
- WSL2 路线：执行 `wsl --status`，确认默认发行版为 WSL2，并安装 `bubblewrap`。

### 8.2 沙箱中找不到项目文件

先检查命令是否明确写出了文件名。沙箱不会复制整个项目，也不会因为程序运行时动态打开某个路径就自动补传文件。

错误示例：

```text
pytest tests
python app.py       # app.py 内部还读取未点名的 config.json
```

可以把必要输入显式写入命令，或调整验证方式，使输入集合保持最小且明确。

### 8.3 命令生成的文件为何不在项目中

命令写入的是 `/shared`，对应 `~/.cdex/sandbox`，不是 `project_root`。这是防止命令绕过文件工具和审批直接修改项目的核心设计。

### 8.4 为什么网络请求失败

两种沙箱都默认禁止外网。这意味着在沙箱内部运行 `pip install`、`npm install` 或 `curl` 通常无法访问远端。审批只代表用户允许尝试该操作，不会解除网络隔离。

### 8.5 Windows 命令为什么不能运行

两种沙箱提供的都是 Linux 执行环境。应使用 Linux 路径和命令，例如 `python app.py`、`ls`，而不是 `cmd /c`、PowerShell cmdlet 或 Windows 盘符路径。

## 9. 维护者验证清单

修改沙箱实现后，至少运行：

```powershell
pytest -q tests/test_sandbox_backend.py
pytest -q tests/test_wsl_sandbox.py
pytest -q tests/tools/test_code_tool.py
pytest -q tests/test_engine.py
```

重点确认：

- Docker 不可用时只回退到 WSL2，不回退到宿主机；
- 每次执行前清空旧暂存内容；
- 未点名文件、目录和敏感文件不会被复制；
- `/shared` 路径能够规范化，`/workspace` 被拒绝；
- 网络、内存、进程、超时和输出限制仍然生效；
- 沙箱内产物不会自动写回项目。

## 10. 安全边界总结

本项目的核心安全策略不是单靠 Docker 或 bubblewrap，而是多层组合：

1. 命令执行前需要审批；
2. 只暂存明确点名的最少文件；
3. 凭据类文件默认禁止暂存；
4. 命令在 Linux 隔离环境运行；
5. 默认禁用外网并限制资源；
6. 沙箱产物不自动写回工作区；
7. 两种沙箱都不可用时安全失败，不在宿主机降级执行。

理解这些边界后，最重要的使用原则是：**用文件工具有意识地修改项目，用沙箱验证明确输入的代码，不把沙箱当作完整项目副本。**
