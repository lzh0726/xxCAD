"""Run from cad-platform with python -m pytest backend -q. All data is temporary."""

import asyncio
from contextlib import asynccontextmanager, closing
import json
import secrets
import socket
import sqlite3

import httpx
import pytest
import uvicorn

from backend.main import app, stop_streams

FORM = {"name": "测试法兰", "module": "M04", "unit": "mm", "prompt": "核对轴孔"}
STL = (b"solid a\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\n"
       b"vertex 0 1 0\nendloop\nendfacet\nendsolid a\n")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("CAD_DATA_DIR", str(tmp_path))
    for key in ("CAD_PASSWORD", "CAD_M01_URL", "CAD_SERVICE_TOKEN"):
        monkeypatch.delenv(key, raising=False)


@asynccontextmanager
async def client(peer="127.0.0.1"):
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=(peer, 3456))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1/api/") as c:
            yield c


async def register(c, username="工作台A", invite=None):
    credentials = {"username": username, "password": secrets.token_urlsafe()}
    payload = credentials if invite is None else credentials | {"invite_code": invite}
    response = await c.post("register", json=payload)
    assert response.status_code == 201
    assert response.json()["username"].casefold() == username.casefold()
    http_only = "httponly" in response.headers.get("set-cookie", "").lower()
    assert http_only
    return credentials


def test_registration_validation():
    async def checks():
        async with client() as c:
            for username in ("a", "a b", "test@demo", "x" * 25):
                res = await c.post("register", json={"username": username, "password": secrets.token_urlsafe()})
                assert res.status_code == 422
            for invalid in ("", " " * 10, secrets.token_hex(3), secrets.token_hex(65)):
                res = await c.post("register", json={"username": "工作台A", "password": invalid})
                assert res.status_code == 422
            assert (await c.get("session")).status_code == 401
    asyncio.run(checks())


def test_login_and_boundaries():
    async def checks():
        async with client() as c:
            assert not (await c.get("auth/config")).json()["invite_required"]
            async with asyncio.timeout(3):
                for path in ("session", "tasks", "tasks/CAD-0016", "audit", "files/unknown", "events"):
                    assert (await c.get(path)).status_code == 401
            assert (await c.post("tasks", data=FORM)).status_code == 401
            assert (await c.post("tasks/CAD-0016/approve")).status_code == 401
            account = await register(c)
            cookies = httpx.Cookies(c.cookies)
            assert (await c.get("session")).status_code == 200
            assert (await c.post("tasks", data=FORM, headers={"Origin": "https://untrusted.invalid"})).status_code == 403
            assert (await c.get("files/unknown")).status_code == 404
            assert (await c.delete("session")).status_code == 204
            c.cookies = cookies  # Browser deletion alone must not leave a usable server session.
            assert (await c.get("tasks")).status_code == 401
            duplicate = await c.post("register", json=account | {"username": "工作台a", "password": secrets.token_urlsafe()})
            assert duplicate.status_code == 409
            wrong = await c.post("session", json=account | {"password": secrets.token_urlsafe()})
            assert wrong.status_code == 401
            assert (await c.get("session")).status_code == 401
            login = await c.post("session", json=account | {"username": "工作台a"})
            assert login.status_code == 200
            assert (await c.get("tasks")).status_code == 200
            leaked = account["password"] in login.text + (await c.get("audit")).text
            assert not leaked
    asyncio.run(checks())


def test_expired_session_requires_login():
    async def checks():
        async with client() as c:
            account = await register(c)
            app.state.sessions = {key: session._replace(expires=0) for key, session in app.state.sessions.items()}
            assert (await c.get("session")).status_code == 401
            assert (await c.get("tasks")).status_code == 401
            assert (await c.post("session", json=account)).status_code == 200
    asyncio.run(checks())


def test_registration_and_login_share_attempt_limit(monkeypatch):
    monkeypatch.setenv("CAD_PASSWORD", secrets.token_urlsafe())

    async def checks():
        async with client() as c:
            body = {"username": "联调用户", "password": secrets.token_urlsafe()}
            for _ in range(10):
                assert (await c.post("register", json=body)).status_code == 403
            assert (await c.post("session", json=body)).status_code == 429
            assert (await c.get("session")).status_code == 401
    asyncio.run(checks())


def test_invite_required_only_at_registration(monkeypatch):
    invite = secrets.token_urlsafe()
    monkeypatch.setenv("CAD_PASSWORD", invite)

    async def checks():
        async with client("172.18.0.1") as c:
            assert (await c.get("auth/config")).json()["invite_required"]
            assert (await c.get("session")).status_code == 401
            for extra in ({}, {"invite_code": secrets.token_urlsafe()}):
                res = await c.post("register", json={"username": "访客1", "password": secrets.token_urlsafe(), **extra})
                assert res.status_code == 403
            account = await register(c, "访客1", invite)
            assert (await c.delete("session")).status_code == 204
            login = await c.post("session", json=account)
            assert login.status_code == 200
            assert (await c.get("tasks")).status_code == 200
            leaked = invite in (await c.get("audit")).text
            assert not leaked
    asyncio.run(checks())


def test_account_isolation():
    async def checks():
        async with client() as a, httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                   base_url="http://127.0.0.1/api/") as b:
            await register(a)
            await register(b, "工作台B")
            res = await a.post("tasks", data=FORM, files={"file": ("样件.stl", STL)})
            assert res.status_code == 202
            own = res.json()
            path = "tasks/" + own["id"]
            file_url = "http://127.0.0.1" + own["files"][0]["url"]
            assert (await a.get(file_url)).content == STL
            assert (await b.get(file_url)).status_code == 404
            assert (await b.get(path)).status_code == 404
            assert (await b.post(path + "/cancel")).status_code == 404
            assert (await b.post("tasks/CAD-0016/approve")).status_code == 404
            assert (await a.get("tasks/CAD-0016")).json()["status"] == "review"
            first = {t["id"] for t in (await a.get("tasks")).json()}
            second = {t["id"] for t in (await b.get("tasks")).json()}
            assert len(first) == 7 and len(second) == 6
            assert not first.intersection(second)
            assert (await a.get("tasks")).json()[0]["id"] == own["id"]
            assert (await a.post(path + "/cancel")).status_code == 200
            assert (await a.post("tasks/CAD-0016/approve", json={"comment": "仅限本人查看"})).status_code == 200
            assert "仅限本人查看" in (await a.get("audit")).text
            assert not any(row["task_id"] in first for row in (await b.get("audit")).json())
            assert "仅限本人查看" not in (await b.get("audit")).text
    asyncio.run(checks())


def test_upgrade_keeps_unassigned_tasks_private(tmp_path):
    with closing(sqlite3.connect(tmp_path / "platform.db")) as old:
        old.executescript("""
            CREATE TABLE tasks (
                id TEXT PRIMARY KEY, name TEXT, module TEXT, prompt TEXT, unit TEXT, demo INTEGER,
                status TEXT, stage TEXT, progress INTEGER, version INTEGER, created_at TEXT, updated_at TEXT);
            INSERT INTO tasks(rowid,id,name,status) VALUES(17,'CAD-0017','旧版项目','completed');
            CREATE TABLE audit (
                id INTEGER PRIMARY KEY, at TEXT, actor TEXT, action TEXT, task_id TEXT, detail TEXT);
            INSERT INTO audit(task_id,detail) VALUES('CAD-0017','旧版记录');
        """)

    async def checks():
        async with client() as c:
            await register(c)
            assert (await c.get("tasks/CAD-0017")).status_code == 404
            tasks = (await c.get("tasks")).json()
            assert len(tasks) == 6 and tasks[0]["sample"]
            assert all(task["id"] != "CAD-0017" for task in tasks)
            assert "旧版记录" not in (await c.get("audit")).text
            kept = await app.state.db.run(app.state.db.rows, "SELECT name FROM tasks WHERE id='CAD-0017'")
            assert kept == [{"name": "旧版项目"}]
    asyncio.run(checks())


def test_validation():
    async def checks():
        async with client() as c:
            await register(c)
            for field in ({"module": "M01"}, {"name": " "}, {"unit": "ft"}, {"prompt": ""}):
                assert (await c.post("tasks", data=FORM | field)).status_code == 422
            for name in ("bad.pdf", "../test.stl", "test.py", "test.png", "test.step"):
                res = await c.post("tasks", data=FORM, files={"file": (name, STL)})
                assert res.status_code == 422
            big = b"x" * (20 * 1024 * 1024 + 1)
            res = await c.post("tasks", data=FORM, files={"file": ("big.stl", big)})
            assert res.status_code == 413
            assert len((await c.get("tasks")).json()) == 6
    asyncio.run(checks())


def test_submit_review_versions_and_recovery():
    async def checks():
        async with client() as c:
            account = await register(c)
            assert len((await c.get("tasks")).json()) == 6
            result = await c.post("tasks", data=FORM, files={"file": ("样件.stl", STL)})
            assert result.status_code == 202
            task = result.json()
            assert task["demo"] and task["status"] == "queued"
            path = "tasks/" + task["id"]
            source = task["files"][0]["url"]
            assert (await c.get("http://127.0.0.1" + source)).content == STL
            await asyncio.wait_for(asyncio.gather(*app.state.worker.jobs), timeout=5)
            review = (await c.get(path)).json()
            assert review["status"] == "review" and len(review["files"]) == 2
            assert (await c.get("tasks")).json()[0] == review
            output = review["files"][1]["url"]
            assert (await c.get("http://127.0.0.1" + output)).json()["prompt"] == FORM["prompt"]
            assert (await c.post(path + "/approve", json={"version": 2})).status_code == 409
            approvals = await asyncio.gather(c.post(path + "/approve"), c.post(path + "/reject", json={"comment": "修订"}))
            assert sorted(r.status_code for r in approvals) == [200, 409]
            resp = await c.post(path + "/revise", json={"version": 1, "prompt": "修改孔距"})
            assert resp.status_code == 202 and resp.json()["version"] == 2
            assert (await c.post(path + "/cancel")).json()["status"] == "cancelled"
            assert (await c.post(path + "/retry")).json()["version"] == 3
            assert (await c.get(path)).json()["status"] == "running"
        async with client() as c:
            assert (await c.get("session")).status_code == 401
            response = await c.post("session", json=account)
            assert response.status_code == 200
            task = (await c.get(path)).json()
            assert task["status"] == "interrupted" and len(task["files"]) == 2
            assert (await c.get("http://127.0.0.1" + source)).content == STL
    asyncio.run(checks())


def test_m01_integration(monkeypatch):
    token = secrets.token_urlsafe()
    monkeypatch.setenv("CAD_M01_URL", "http://m01.invalid/tasks")
    monkeypatch.setenv("CAD_SERVICE_TOKEN", token)
    actions = []
    auth = {"Authorization": "Bearer " + token}

    async def accept(request):
        if not secrets.compare_digest(request.headers["authorization"], auth["Authorization"]):
            return httpx.Response(401)
        actions.append(json.loads(request.content)["action"])
        return httpx.Response(202)

    async def checks():
        async with client() as c:
            worker = app.state.worker
            await worker.http.aclose()
            worker.http = httpx.AsyncClient(transport=httpx.MockTransport(accept))
            await register(c)
            assert (await c.get("tasks")).json() == []
            task = (await c.post("tasks", data=FORM)).json()
            assert not task["demo"]
            await asyncio.gather(*worker.jobs)
            assert actions == ["submit"]
            path = "tasks/" + task["id"]
            cb = path + "/callback"
            body = {"version": 1, "stage": "建模", "status": "running", "progress": 60}
            assert (await c.post(cb, json=body)).status_code == 401
            assert (await c.post(cb, json=body, headers={"Authorization": "Bearer INVALID"})).status_code == 401
            denied = await c.post(path + "/artifacts", data={"version": 1}, files={"file": ("fake.stl", STL)})
            assert denied.status_code == 401
            assert (await c.post(cb, json=body, headers=auth)).status_code == 200
            assert (await c.post(cb, json=body | {"progress": 55}, headers=auth)).status_code == 409
            result = await c.post(path + "/artifacts", data={"version": 1},
                                  files={"file": ("result.stl", STL)}, headers=auth)
            assert result.status_code == 201
            assert result.json()["kind"] == "output"
            assert (await c.post(cb, json=body | {"status": "review"}, headers=auth)).status_code == 200
            assert (await c.post(path + "/approve", json={"comment": "已核对"})).json()["progress"] == 100
            await asyncio.gather(*worker.jobs)
            assert actions == ["submit", "approve"]
            assert (await c.post(cb, json=body, headers=auth)).status_code == 409
            leaked = token in (await c.get("audit")).text
            assert not leaked

            await worker.http.aclose()
            worker.http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(503)))
            queued = await c.post(path + "/revise", json={"prompt": "更新孔距"})
            assert queued.status_code == 202
            await asyncio.gather(*worker.jobs)
            failed = (await c.get(path)).json()
            assert failed["status"] == "failed" and failed["version"] == 2
            assert failed["files"][0]["version"] == 1
            assert (await c.post(cb, json=body, headers=auth)).status_code == 409
    asyncio.run(checks())


def test_concurrent_submission():
    async def checks():
        async with client() as c:
            await register(c)
            results = await asyncio.gather(*(c.post("tasks", data=FORM) for _ in range(32)))
            assert all(r.status_code == 202 for r in results)
            assert len({r.json()["id"] for r in results}) == 32
            status = (await c.get("metrics")).json()
            assert status["queue_depth"] + status["running"] == 32
            assert status["errors"] == 0
    asyncio.run(checks())


def test_sse_replay():
    async def checks():
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            process = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(10):
                    while not server.started:
                        await asyncio.sleep(.01)
                    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/api/", trust_env=False) as c:
                        await register(c)
                        before = (await c.get("tasks/CAD-0016")).json()["events"][-1]["id"]
                        # Replay starts before another account's events; none may reach this stream.
                        async with httpx.AsyncClient(base_url=c.base_url, trust_env=False) as other:
                            await register(other, "工作台B")
                            assert (await other.post("tasks", data=FORM)).status_code == 202
                        await c.post("tasks/CAD-0016/approve")
                        async with c.stream("GET", "events", headers={"Last-Event-ID": str(before)}) as result:
                            assert result.status_code == 200
                            received = False
                            async for line in result.aiter_lines():
                                if line.startswith("id:"):
                                    assert int(line[3:]) > before
                                if line.startswith("data:"):
                                    assert json.loads(line[5:])["id"] == "CAD-0016"
                                    received = True
                                    assert (await c.delete("session")).status_code == 204
                            assert received
            finally:
                stop_streams()
                server.should_exit = True
                await asyncio.wait_for(process, timeout=5)
    asyncio.run(checks())
