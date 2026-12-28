"""Local-only HTTP benchmark. Uses a new database, a separate server and a slow M01 stub."""

import argparse
import asyncio
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time

import httpx


@contextmanager
def isolated_server():
    started, released, timed_out = Event(), Event(), Event()

    class SlowM01(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            started.set()
            if not released.wait(4):
                timed_out.set()
            self.send_response_only(202)
            self.end_headers()

    with tempfile.TemporaryDirectory() as data, ThreadingHTTPServer(("127.0.0.1", 0), SlowM01) as stub:
        Thread(target=stub.serve_forever, daemon=True).start()
        with socket.socket() as local:
            local.bind(("127.0.0.1", 0))
            port = str(local.getsockname()[1])
        env = dict(os.environ, CAD_DATA_DIR=data, CAD_PASSWORD="", CAD_SERVICE_TOKEN=secrets.token_urlsafe(),
                   CAD_M01_URL=f"http://127.0.0.1:{stub.server_port}/tasks")
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", port,
             "--no-access-log", "--no-proxy-headers", "--log-level", "error"],
            cwd=Path(__file__).resolve().parent.parent, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            yield f"http://127.0.0.1:{port}/api/", started, released, timed_out
        finally:
            released.set()
            process.terminate()
            process.wait(timeout=10)
            stub.shutdown()


async def benchmark(count, concurrency, stl):
    slots = asyncio.Semaphore(concurrency)
    form = {"name": (None, "法兰盘"), "module": (None, "M04"), "unit": (None, "mm"), "prompt": (None, "检查孔距")}
    if stl:
        model = Path(__file__).resolve().parent.parent / "frontend/public/models/bearing.stl"
        form["file"] = (model.name, model.read_bytes(), "model/stl")
    with isolated_server() as (url, started, released, timed_out):
        async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=10) as client:
            async with asyncio.timeout(15):
                while True:
                    try:
                        (await client.get("health")).raise_for_status()
                        break
                    except httpx.ConnectError:
                        await asyncio.sleep(.1)
            (await client.post("register", json={
                "username": "bench", "password": secrets.token_urlsafe()
            })).raise_for_status()

            async def measure(name, method, path):
                async def once():
                    async with slots:
                        start = time.perf_counter()
                        res = await client.request(method, path, files=form if method == "POST" else None)
                        elapsed = (time.perf_counter() - start) * 1000
                        res.raise_for_status()
                        return elapsed, len(res.content)

                start = time.perf_counter()
                runs = await asyncio.gather(*(once() for _ in range(count)))
                total = time.perf_counter() - start
                times = sorted(ms for ms, _ in runs)
                result[name] = {"p50_ms": round(times[math.ceil(count * .50)-1], 2),
                                "p95_ms": round(times[math.ceil(count * .95)-1], 2),
                                "rps": round(count / total, 1), "bytes": runs[-1][1]}

            result = {"requests_per_route": count, "concurrency": concurrency,
                      "input_file_bytes": len(form["file"][1]) if stl else 0}
            first = (await client.post("tasks", files=form)).raise_for_status().json()
            if not await asyncio.to_thread(started.wait, 3):
                raise RuntimeError("M01 stub was not reached")
            await measure("post_tasks", "POST", "tasks")
            result["m01_blocked_during_posts"] = not timed_out.is_set()
            released.set()
            await measure("get_task", "GET", "tasks/" + first["id"])
            await measure("get_tasks", "GET", "tasks")
            tasks = (await client.get("tasks")).json()
            if len(tasks) != count + 1 or any(t["status"] == "failed" for t in tasks):
                raise RuntimeError("Task count or status mismatch")
            if stl and any(t["files"][0]["size"] != result["input_file_bytes"] for t in tasks):
                raise RuntimeError("STL registration mismatch")
            result["tasks_in_list"] = len(tasks)
            result["errors"] = (await client.get("metrics")).json()["errors"]
            return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=96)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--stl", action="store_true", help="Attach the bundled bearing.stl to each request")
    args = parser.parse_args()
    if args.count < 1 or not 1 <= args.concurrency <= 100:
        parser.error("count must be positive and concurrency between 1 and 100")
    print(json.dumps(asyncio.run(benchmark(args.count, args.concurrency, args.stl)), indent=2))
