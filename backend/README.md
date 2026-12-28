# M10 后端基础服务

本机工作台使用单个 FastAPI 进程。M09 通过同源 `/api` 访问服务，M01 通过服务凭据接收任务并回传进度和产物。接口字段与调用顺序见 [接口约定](contract.md)，启动、备份、恢复和监控见 [本地运维](../ops/README.md)。

## 启动与验收

在 `cad-platform` 目录执行。已经建好 Python 3.12 环境时可跳过第一条命令。后端加载启动时已有的 `frontend/dist`，单独开发 API 时可不构建前端。

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest backend -q
.\.venv\Scripts\python.exe -m backend.bench
.\.venv\Scripts\python.exe -m backend.bench --stl --concurrency 4 --count 12
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8765 --no-proxy-headers --no-access-log --timeout-graceful-shutdown 5
```

访问 [健康状态](http://127.0.0.1:8765/api/health) 和 [OpenAPI 描述](http://127.0.0.1:8765/api/openapi.json)。运行时只需 `backend/requirements.txt`。测试与压测使用独立临时目录和回环端口，不会调用已配置的 M01 或修改现有任务。

## 一次请求经过哪些步骤

1. 先检查来源、声明长度和身份。提交表单后校验文件名、扩展名及格式标记。每个文件最多 20 MiB，原文件名仅用作显示和下载名称。文件先写入 `tmp`，再原子改名到 `files/{随机编号}`。格式检查不证明模型几何、尺寸或图纸内容正确。
2. 独立数据库线程持有一个 SQLite WAL 连接。任务、版本事件、文件索引及审计记录在同一事务中写入。提交成功即可返回 202。列表使用序列化快照，每次写入任务事件或产物即失效。
3. 后台最多同时执行 8 个分派操作，等待 M01 HTTP 响应时不占用数据库线程。M01 需要快速确认接收，计算结果通过回调提供。未启用 M01 时，本地样例将输入要求归档为 JSON 并进入待审批，只有预置的轴承座样例附带 STEP 与 STL 模型。新上传的 STL 可预览原文件。
4. 前端通过 SSE 收到递增事件号和任务 ID，再读取最新状态。连接空闲时每 15 秒发送心跳，断线后可按 Last-Event-ID 重放。审批、取消或改版后，旧版本或已终止的进度回传会被拒绝。
5. 数据库默认保存在 `data/platform.db`。正常重启恢复队列，执行中任务标为中断，需要核对 M01 后手动重试。重试与改版生成递增版本，历史事件和下载仍保留。切换演示与真实模式后，旧模式任务只读。正式联调建议指定新的 `CAD_DATA_DIR`。

## 鉴权与范围

- 首次访问先注册，已有账号用用户名和密码登录。本机回环默认开放注册。若设置 `CAD_PASSWORD`，注册时需另填邀请码，Docker Compose 要求设置该变量。登录始终使用个人账号密码。
- SQLite 保存账号、独立随机盐及 PBKDF2-HMAC-SHA256 派生值（600,000 次迭代），不保存明文密码。参数参考 [OWASP 密码存储指南](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#pbkdf2)。密码计算使用后台线程。同一来源地址每 60 秒最多提交 10 次登录与注册请求。会话由服务进程维护，8 小时过期，退出或服务重启后失效。
- 任务、审批、已登记文件、SSE 和审计均按当前账号过滤。联调模式下每个账号有独立样例，静态模型资源公开。旧库升级时，未分配账号的历史记录保留在库内，不会授权给首个注册人。当前没有跨账号审批角色。
- 普通接口使用 HttpOnly、SameSite=Strict Cookie。回调和产物上传必须持有独立的服务凭据。配置 `CAD_M01_URL` 时必须同时设置 `CAD_SERVICE_TOKEN`。本地调试代理需保留原始 Host 和协议，跨机器传输应使用 HTTPS 或可信隧道。请通过部署环境注入凭据，禁止将其放入 URL、前端或仓库。
- M01 提交失败会进入失败状态。审批、退回和取消是本地工作台的决定，异步通知 M01，结果记录在审计中。通知失败或服务意外中断时，需在 M01 侧核对后再继续，当前没有跨服务事务和持久通知重发机制。单进程是当前会话和任务分派的运行边界，请勿开启多个 worker 共享同一个库。

## 账号版本机延迟记录

运行 `python -m backend.bench`，独立 Uvicorn 经回环 HTTP 接受请求。M01 测试桩持续挂起首批分派，等待这一轮任务提交结束才放行。每个端点发出 96 个请求，并发 8，任务列表共 97 项，提交为无附件 multipart。一次测量中三个端点均返回成功，M01 在整个提交阶段均未返回。

| 路径 | P50 毫秒 | P95 毫秒 | 请求每秒 |
|---|---:|---:|---:|
| POST /api/tasks | 18.43 | 28.40 | 404.5 |
| GET /api/tasks/{id} | 16.01 | 28.36 | 452.1 |
| GET /api/tasks | 15.88 | 25.81 | 480.8 |

另一次运行使用 `--stl --concurrency 4 --count 12`，每个任务上传 2,217,284 字节的 `bearing.stl`，不包含热身提交。M01 同样保持阻塞直至全部提交返回。12 次上传均成功登记，上传 P50 为 56.72 毫秒，P95 为 82.83 毫秒，每秒 67.3 个任务。单查 P95 为 13.65 毫秒，13 项列表 P95 为 6.12 毫秒。样本数有限，12 次测量的 P95 即最慢一次。两组任务测试均在登录后开始计时。

以上为客户端收到响应体的耗时，受并发、主机负载、列表长度和文件大小影响。没有计入 CAD 推理与外部服务完成时间。`/api/metrics` 的 P95 统计最近 1000 个普通 API 请求从服务端接收到生成响应头的耗时，排除健康检查、指标和事件流。
