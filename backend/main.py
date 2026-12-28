import asyncio
import json
import math
import os
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, files
from .store import Database
from .worker import Dispatcher

ROOT = Path(__file__).resolve().parent.parent


@asynccontextmanager
async def lifespan(app):
    state = app.state
    auth.initialize(state)
    state.latencies = deque(maxlen=1000)
    state.requests = state.errors = 0
    state.started = time.monotonic()
    db = state.db = Database(Path(os.getenv("CAD_DATA_DIR") or ROOT / "data"),
                             not os.getenv("CAD_M01_URL", "").strip())
    worker = state.worker = Dispatcher(db)
    queued = await asyncio.get_running_loop().run_in_executor(db.executor, db.open, ROOT / "frontend")
    for row in queued:
        worker.submit(row["id"], row["version"])
    try:
        yield
    finally:
        await worker.close()
        await asyncio.get_running_loop().run_in_executor(db.executor, db.conn.close)
        db.executor.shutdown()


app = FastAPI(title="CAD 平台 M10", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")


@app.exception_handler(RequestValidationError)
async def invalid_request(request, error):
    # Never echo an invalid password, prompt, file or service header.
    return JSONResponse({"detail": "请求字段缺失、超长或格式不正确"}, 422)


@app.middleware("http")
async def boundary(request, call_next):
    path = request.url.path
    start = time.monotonic()
    if path.startswith("/api/"):
        if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return JSONResponse({"detail": "只接受同源请求"}, 403)
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "请求来源与工作台不一致"}, 403)
        if request.method == "POST":
            length = request.headers.get("content-length", "")
            limit = files.MAX_FILE + 65536 if path == "/api/tasks" or path.endswith("/artifacts") else 65536
            if not length.isdigit() or len(length) > 10 or int(length) > limit:
                return JSONResponse({"detail": "请求过大或未指定请求长度"}, 413)
    count = path.startswith("/api/") and path not in ("/api/health", "/api/metrics", "/api/events")
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response
    finally:
        if count:
            app.state.requests += 1
            app.state.errors += int(status >= 500)
            app.state.latencies.append((time.monotonic() - start) * 1000)


@app.get("/api/health")
async def health():
    db = app.state.db
    await db.run(db.rows, "SELECT 1")
    return {"status": "ok", "mode": "demo" if db.demo else "m01"}


@app.get("/api/metrics")
async def metrics():
    state = app.state
    rows = await state.db.run(state.db.rows, "SELECT status,count(*) AS n FROM tasks WHERE owner IS NOT NULL GROUP BY status")
    counts = {r["status"]: r["n"] for r in rows}
    times = sorted(state.latencies)
    return {"uptime_seconds": int(time.monotonic() - state.started),
            "requests": state.requests, "errors": state.errors,
            "p95_ms": round(times[math.ceil(len(times) * .95) - 1], 2) if times else 0,
            "queue_depth": counts.get("queued", 0), "running": counts.get("running", 0),
            "review": counts.get("review", 0), "failed": counts.get("failed", 0) + counts.get("interrupted", 0),
            "mode": "demo" if state.db.demo else "m01"}


def stop_streams():
    """Wake idle SSE requests before the local launcher waits for graceful shutdown."""
    app.state.sessions.clear()
    app.state.db.changed.set()


async def require_service(request: Request):
    worker = app.state.worker
    authorization = request.headers.get("authorization", "")
    if not worker.url or not secrets.compare_digest(authorization.encode(), ("Bearer " + worker.token).encode()):
        raise HTTPException(401, "服务鉴权失败")


app.include_router(auth.router)
api = APIRouter(prefix="/api", dependencies=[Depends(auth.require_user)])


@api.get("/tasks")
async def tasks(request: Request):
    data = await app.state.db.run(app.state.db.list_json, request.state.user.username)
    return Response(data, media_type="application/json")


@api.get("/tasks/{task_id}")
async def task(request: Request, task_id: str):
    return await app.state.db.run(app.state.db.tasks, task_id, request.state.user.username)


@api.get("/audit")
async def audit(request: Request):
    return await app.state.db.run(app.state.db.audit, request.state.user.username)


async def with_upload(operation, args, upload, kind):
    db = app.state.db
    file = None
    if upload:
        data = await upload.read(files.MAX_FILE + 1)
        file = await asyncio.to_thread(files.store, db.root, upload.filename, data, kind)
    try:
        return await db.run(operation, *args, file)
    except Exception:
        if file:
            await asyncio.to_thread((db.root / "files" / file[0]).unlink, missing_ok=True)
        raise


@api.post("/tasks", status_code=202)
async def create(request: Request, name: Annotated[str, Form(max_length=80)],
                 module: Annotated[Literal["M02", "M04", "M06", "M07", "M08"], Form()],
                 prompt: Annotated[str, Form(max_length=4000)],
                 unit: Annotated[Literal["mm", "cm", "in"], Form()] = "mm",
                 file: UploadFile | None = File(None)):
    if not name.strip() or not prompt.strip():
        raise HTTPException(422, "请输入任务名称与要求")
    task = await with_upload(app.state.db.create, (name.strip(), module, prompt.strip(), unit,
                                                    request.state.user.username), file, "input")
    app.state.worker.submit(task["id"], task["version"])
    return task


class Decision(BaseModel):
    version: int | None = Field(None, ge=1)
    comment: str = Field("", max_length=1000)
    prompt: str = Field("", max_length=4000)


@api.post("/tasks/{task_id}/{action}")
async def decide(request: Request, task_id: str, action: Literal["approve", "reject", "retry", "cancel", "revise"],
                 response: Response, body: Decision = Body(default_factory=Decision)):
    if action == "revise" and not body.prompt.strip():
        raise HTTPException(422, "请填写新的任务要求")
    text = body.prompt.strip() if action == "revise" else body.comment.strip()
    db = app.state.db
    task = await db.run(db.decide, task_id, action, body.version, text, request.state.user.username)
    if action in ("retry", "revise"):
        response.status_code = 202
        app.state.worker.submit(task_id, task["version"])
    else:
        app.state.worker.submit(task_id, task["version"], action, task)
    return task


@app.get("/api/files/{key}")
async def download(request: Request, key: str):
    user = auth.current(request)
    if user:
        actor = user.name
    else:
        await require_service(request)
        actor = "M01"
    db = app.state.db
    name = await db.run(db.download, key, actor, user.username if user else None)
    return FileResponse(db.root / "files" / key, filename=name, media_type=files.TYPES[Path(name).suffix.lower()])


@app.post("/api/tasks/{task_id}/artifacts", dependencies=[Depends(require_service)], status_code=201)
async def artifact(task_id: str, version: Annotated[int, Form(ge=1)], file: UploadFile):
    return await with_upload(app.state.db.artifact, (task_id, version), file, "output")


class Callback(BaseModel):
    version: int = Field(ge=1)
    status: Literal["running", "review", "failed"]
    progress: int = Field(ge=0, le=99)
    stage: str = Field(min_length=1, max_length=80)
    detail: str = Field("", max_length=1000)


@app.post("/api/tasks/{task_id}/callback", dependencies=[Depends(require_service)])
async def callback(task_id: str, body: Callback):
    db = app.state.db
    return await db.run(db.advance, task_id, body.version, body.status, body.stage, body.progress, body.detail, "M01")


@api.get("/events")
async def stream(request: Request, last_event_id: Annotated[int | None, Header(ge=0, le=2**63 - 1)] = None):
    db = app.state.db

    async def generate():
        cursor = last_event_id if last_event_id is not None else max(0, db.last_id - 1)
        yield "retry: 2000\n\n"
        while auth.current(request):
            changed = db.changed
            rows = await db.run(db.events_after, cursor, request.state.user.username)
            if rows:
                for row in rows:
                    if not auth.current(request):
                        return
                    cursor = row["id"]
                    payload = json.dumps({"id": row["task_id"]})
                    yield f"id: {cursor}\ndata: {payload}\n\n"
            else:
                try:
                    await asyncio.wait_for(changed.wait(), timeout=15)
                except TimeoutError:
                    yield ": keep-alive\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


app.include_router(api)
dist = ROOT / "frontend" / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True))
