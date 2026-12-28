# M11 本地部署与运维

所有命令在 `cad-platform` 根目录运行。默认入口为 <http://127.0.0.1:8765>。每个数据目录只能运行一个后端进程，避免多个调度器重复领取任务。M09 构建后由 M10 同源提供。

## Windows

双击 `启动工作台.cmd`。首次安装需要 uv 和可访问的 Python 包源。启动器准备 Python 3.12 虚拟环境，已有相同版本的依赖和 `frontend/dist` 时可离线启动。仅在缺少构建产物时需要 Node.js 22.12+ 与 npm。启动器也能利用本机 Codex 随附的 Node.js。使用 `停止工作台.cmd` 结束服务。启动器不强制终止占用端口的其他程序。

首次进入工作台需要注册个人账号，注册成功后已登录。已有账号使用用户名和密码登录。账号数据存放在所选数据目录的 SQLite 中，会话在退出、服务重启或 8 小时后失效。更换数据目录或切换容器卷时请确认该库中已有相应账号。

用 PowerShell 开发、排错时可分别执行以下命令。更新前端源文件后要重新构建。

```powershell
.\.venv\Scripts\python.exe ops/local.py build
.\.venv\Scripts\python.exe ops/local.py start --no-browser
.\.venv\Scripts\python.exe ops/monitor.py
.\.venv\Scripts\python.exe ops/local.py stop
```

启动日志位于 `.run/8765.log`。如果单独设置过端口，停止时要使用相同配置。手动运行 uvicorn 时使用原控制台的 Ctrl+C 停止。

## 配置与模块边界

| 环境变量 | 用途 |
|---|---|
| `CAD_PORT` | 主机端口，默认 8765。始终只向 127.0.0.1 发布 |
| `CAD_DATA_DIR` | 原生部署使用的数据目录，默认项目下的 `data` |
| `CAD_PASSWORD` | 注册邀请码。本机回环默认无需邀请码，Docker Compose 必须设置。更换邀请码只影响后续注册，不更改已注册账号密码 |
| `CAD_M01_URL` | M01 接收任务的完整 HTTP(S) 地址。不设置时运行本地样例 |
| `CAD_SERVICE_TOKEN` | 与 M01 共享的服务凭据。启用 M01 时与接收地址一起配置 |
| `CAD_RELEASE` | Docker 镜像标签，默认 `local`。发布时使用唯一版本号 |
| `CAD_DATA_SLOT` | Docker 持久卷内的数据子目录名，默认 `current`。用于切换恢复副本 |

由宿主机受控环境注入邀请码与服务凭据。不要把值写入仓库、前端配置、命令历史或日志。Compose 校验使用 `docker compose config --quiet`，不要输出展开的配置。原生启动脚本只读取进程环境，不主动加载 .env 文件。

M01 至 M08 由各模块负责人提供服务或镜像。当前交付包含工作台、API 和可选监控。接入时按 [M01 接口约定](../backend/contract.md) 配置双向地址，M01 负责调用 M02 至 M08，M05 负责 CAD 软件适配。若 M01 在同一个 Compose 网络，M10 的回调基址为 `http://platform:8765`。若 M01 在宿主机，容器访问主机可用 `host.docker.internal`，主机服务需允许来自 Docker 网关的访问。回调到主机使用 `http://127.0.0.1:8765`。跨机接入应由受控网关或隧道提供双向连接和加密，保留本机端口约束。

## Docker Compose

安装 Docker 与 Compose v2，确认包源可用。在已通过环境注入注册邀请码的终端执行以下命令。

```powershell
$env:CAD_RELEASE = 'v1'
docker compose config --quiet
docker compose --profile monitor up -d --build
docker compose --profile monitor ps
docker compose --profile monitor logs --tail 20 monitor
```

只需要工作台时去掉 `--profile monitor`。后端以非 root 用户在只读根文件系统运行，数据在命名卷 `storage`，临时上传在容器临时目录。使用 `docker compose --profile monitor down` 停止并保留数据卷。请勿加 `-v`。主机的 `data` 与容器命名卷相互独立。

## 监控和告警

`GET /api/health` 检查可用性，`GET /api/metrics` 返回请求、延时及队列指标。单次检查正常退出码为 0，有告警为 1。持续监控示例

```powershell
.\.venv\Scripts\python.exe ops/monitor.py --interval 15 --max-p95 250 --max-queue 20
```

每 15 秒检查一次，首次及告警状态变化时向标准输出写一行 JSON，空的 `alerts` 表示本次检查正常。可由现有日志系统收集。默认阈值用于排查，实际指标以目标机器实测为准。

| 告警 | 排查步骤 |
|---|---|
| `service_unavailable` | 检查服务进程、端口、数据目录权限和磁盘空间 |
| `high_latency` | 最近请求 P95 超过 250 ms，检查磁盘延迟和大文件请求 |
| `queue_backlog` | 等待任务超过 20 个，检查调度器及 M01 可达性 |
| `errors`、`failed` | 新增 5xx 响应或失败任务时查服务日志及任务审计。首次检查会报告已有的 5xx 计数，历史失败任务只作为基线 |

## 在线备份和恢复

备份使用 SQLite 快照，包含 WAL 中已提交事务。只复制快照登记的不可变文件。环境变量和应用代码另行管理。备份包含所有账号的密码派生值、盐、工程数据及审计，请保存在访问受控的加密存储，另存一份至其他介质。只恢复可信的备份包。示例名称需按实际备份批次替换，脚本拒绝覆盖旧备份和已有恢复目录。

```powershell
.\.venv\Scripts\python.exe ops/backup.py backup --output backups/before-v2.zip
.\.venv\Scripts\python.exe ops/backup.py restore backups/before-v2.zip --to data-restored
.\.venv\Scripts\python.exe ops/local.py stop
$env:CAD_DATA_DIR = (Resolve-Path data-restored).Path
.\.venv\Scripts\python.exe ops/local.py start --no-browser
```

恢复后核对任务版本、审批历史、文件下载和监控。PowerShell 中的变量仅作用于当前终端及子进程。确认切换后，将新数据目录纳入长期启动配置。Docker 部署按以下方式操作。

```powershell
docker compose exec -T platform python ops/backup.py backup --output /app/storage/before-v2.zip
docker compose cp platform:/app/storage/before-v2.zip ./before-v2.zip
docker compose exec -T platform python ops/backup.py restore /app/storage/before-v2.zip --to /app/storage/recovered-v1
```

如果恢复包在主机，先用 `docker compose cp ./before-v2.zip platform:/tmp/before-v2.zip` 复制到容器，再使用对应路径。大于 128 MiB 的包请复制到持久卷中独立的可读路径。

## 升级与回滚

从无账号的旧版升级前先备份。新版保留旧记录，因其没有账号归属，注册人无法直接访问。若回滚到旧版，请配套使用升级前的数据库副本，避免旧版绕过账号隔离读取新版数据。

1. 停止接收生产任务，等待在途回调完成。记录当前镜像标签、数据目录及外部模块版本，执行在线备份并验证可恢复。
2. 新版本使用新标签。示例为设置 `$env:CAD_RELEASE = 'v2'` 后执行 `docker compose --profile monitor up -d --build`。保留旧镜像。原生部署保留旧代码目录，并在新目录重新构建。
3. 核对健康检查、注册登录、账号隔离、任务提交、SSE、审批及文件下载。若升级失败，先保存新增数据，再切回旧代码和与之兼容的数据副本。下例假定已存在上一步的恢复目录及 v1 镜像。

```powershell
$env:CAD_RELEASE = 'v1'
$env:CAD_DATA_SLOT = 'recovered-v1'
docker compose --profile monitor up -d --no-build
docker compose --profile monitor ps
```

恢复只反映备份时点。切换前对照 M01 确认任务版本和审批状态，避免重放已执行的外部操作。
