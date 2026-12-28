# M10 接口约定

相对路径均从 `/api` 开始。响应为 JSON，异常返回 `{"detail":"中文说明"}`。时间为含时区的 ISO 8601 字符串。普通写操作与页面同源。用户身份取自会话，客户端无需传任务所有者。

| 方法与路径 | 请求 | 成功结果 |
|---|---|---|
| GET /auth/config | 公开 | 200 `{invite_required:boolean}` |
| POST /register | JSON `{username,password,invite_code?}` | 201 Session，注册并建立会话 |
| POST /session | JSON `{username,password}` | 200 Session，建立会话 |
| GET /session | 检查已有 Cookie | 200 Session，未登录时返回 401 |
| DELETE /session | 当前会话 | 204，注销并清除 Cookie |
| GET /tasks | 无 | Task[] 按最近更新时间降序 |
| GET /tasks/{id} | 无 | Task |
| POST /tasks | multipart，name (1–80)、module、prompt (1–4000)、unit、可选 file | 202 Task |
| POST /tasks/{id}/cancel | 无，允许 queued/running/review | Task |
| POST /tasks/{id}/retry | 无，允许 failed/interrupted/cancelled | 202 Task，新版本 |
| POST /tasks/{id}/revise | JSON `{prompt}`，允许 review/completed/rejected | 202 Task，新版本 |
| POST /tasks/{id}/approve 或 reject | JSON `{comment}`，最多 1000 字，限 review | Task |
| GET /files/{id} | 文件的 url | 附件 |
| GET /events | EventSource，支持 Last-Event-ID | SSE 默认事件，data 为 `{id:string}`，收到后重新拉取任务 |
| GET /audit | 无 | 最近 500 条 `{id,at,actor,action,task_id,detail}` |
| GET /health、GET /metrics | 公开，不含任务详情 | 健康状态、指标 |

用户名为 2–24 位中文、英文字母、数字、下划线或短横线，英文字母不区分大小写。密码为 8–128 个字符，不能全为空白。`invite_required` 为真时注册必须提供 `invite_code`。注册与登录通过 HttpOnly、SameSite=Strict Cookie 建立 8 小时会话。退出或服务重启后会话失效。

任务、文件、事件和审计按账号隔离。未登录返回 401，跨账号查询或操作指定任务及下载文件返回 404。用户名重复返回 409，邀请码校验失败返回 403，字段不合法返回 422，登录凭据错误返回 401。注册及登录共用按来源 IP 的频率限制，超限返回 429。静态样例属于公开资源，真实文件通过 `/files/{id}` 鉴权下载。

输入文件最多 20 MiB，支持 .step .stp .stl .png .jpg .jpeg .pdf .dxf。module 取 M02/M04/M06/M07/M08，unit 取 mm/cm/in。POST 必须提供 Content-Length。撤销、重试、改版、批准和退回都可在 JSON 中附加数字字段 version，推荐始终附加。状态或版本冲突返回 409。各版本共享原始输入文件。

```typescript
type Session = {name:string, username:string, mode:'demo'|'m01'}
type Task = {
  id:string, name:string, module:string, prompt:string, unit:string,
  status:'queued'|'running'|'review'|'completed'|'rejected'|'cancelled'|'failed'|'interrupted',
  progress:number, stage:string, version:number, created_at:string, updated_at:string, demo:boolean, sample:boolean,
  files:{id:string,name:string,size:number,version:number,kind:'input'|'output',url:string}[],
  events:{id:number,at:string,stage:string,detail:string,status:string,version:number}[]
}
```

`demo` 表示任务运行于本地联调模式，`sample` 标识预置轴承座任务。不同账号的样例编号不同。通过当前会话的任务列表取得实际编号。

## M01 编排服务

设置 `CAD_M01_URL` 为 M01 的完整任务接收地址，设置 `CAD_SERVICE_TOKEN` 为双方共享的高强度服务凭据。所有机器间调用均使用 `Authorization: Bearer <SERVICE_TOKEN>`，禁止将凭据传给浏览器。M01 需预配置 M10 的基址，在此基址下请求相对路径。

1. M10 异步 POST 到 CAD_M01_URL，JSON `{action,task}`，action 取 submit、cancel、approve、reject，task 为变更后的 Task（含审批记录、版本、文件 URL）。M01 应按 action + task.id + task.version 去重，并快速返回 2xx。
2. M01 用服务凭据 GET /api/files/{id} 拉取输入，POST /api/tasks/{id}/artifacts 上传 multipart 字段 version、file，返回注册的文件信息。除输入格式外也支持 .json。应在申请审批前完成所有上传。
3. M01 用服务凭据 POST /api/tasks/{id}/callback，JSON `{version,status,progress,stage,detail}`。status 取 running、review 或 failed，进度为 0–99，stage 1–80 字，detail 最多 1000 字。仅当前 running 版本接收回传，旧版本和撤销后的迟到消息返回 409。review 后由工作台审批，M10 登记审批结论并将动作异步通知 M01。
4. 不配置 M01 时仅运行样例流程，原始 STL 可以预览，不提供外部建模或真实尺寸校核。
