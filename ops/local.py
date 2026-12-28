"""Windows launcher. Only the process that owns the ready file handles stop requests."""

import argparse
import asyncio
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
PORT = int(os.getenv("CAD_PORT", "8765"))
URL = f"http://127.0.0.1:{PORT}"
RUN = ROOT / ".run"
READY = RUN / f"{PORT}.ready"
STOP = RUN / f"{PORT}.stop"
LOG = RUN / f"{PORT}.log"


def install_backend():
    pins = (ROOT / "backend/requirements.txt").read_text(encoding="utf-8").splitlines()
    try:
        if all("==" in pin and version(pin.split("==")[0]) == pin.split("==")[1]
               for pin in pins if pin.strip() and not pin.startswith("#")):
            return
    except PackageNotFoundError:
        pass
    subprocess.run(["uv", "pip", "install", "--quiet", "--python", sys.executable,
                    "-r", "backend/requirements.txt"], cwd=ROOT, check=True)


def build():
    node = shutil.which("node")
    npm = shutil.which("npm.cmd")
    bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe"
    if bundled.exists():
        node = str(bundled)
    if not node or not npm:
        sys.exit("缺少前端构建工具，请安装 Node.js 22.12+ 和 npm。")
    env = {k: v for k, v in os.environ.items() if not k.startswith("CAD_")}
    env["PATH"] = str(Path(node).parent) + os.pathsep + env["PATH"]
    cli = Path(npm).parent / "node_modules/npm/bin/npm-cli.js"
    command = [node, str(cli)] if cli.is_file() else [npm]
    for args in (["ci", "--no-fund", "--no-audit"], ["run", "build"]):
        subprocess.run(command + args, env=env, cwd=FRONTEND, check=True)


def listening():
    with socket.socket() as client:
        client.settimeout(0.25)
        return client.connect_ex(("127.0.0.1", PORT)) == 0


async def serve():
    import uvicorn

    sys.path.insert(0, str(ROOT))
    config = uvicorn.Config("backend.main:app", host="127.0.0.1", port=PORT,
                            access_log=False, proxy_headers=False, timeout_graceful_shutdown=5)
    server = uvicorn.Server(config)
    worker = asyncio.create_task(server.serve())
    try:
        while not worker.done():
            if server.started:
                if not READY.exists():
                    READY.write_text(str(os.getpid()), encoding="ascii")
                if STOP.exists():
                    from backend.main import stop_streams
                    stop_streams()
                    server.should_exit = True
            await asyncio.sleep(0.25)
        await worker
    finally:
        if server.started:
            READY.unlink(missing_ok=True)
            STOP.unlink(missing_ok=True)


def start():
    if listening():
        if not READY.exists():
            sys.exit(f"端口 {PORT} 正被其他程序占用，可改用 CAD_PORT 指定空闲端口。")
    else:
        RUN.mkdir(exist_ok=True)
        READY.unlink(missing_ok=True)
        STOP.unlink(missing_ok=True)
        install_backend()
        if not (FRONTEND / "dist/index.html").exists():
            build()
        with LOG.open("ab") as log:
            child = subprocess.Popen(
                [sys.executable, __file__, "serve"], cwd=ROOT, stdin=subprocess.DEVNULL,
                stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        for _ in range(150):
            if child.poll() is not None:
                sys.exit(f"启动失败，请查看 {LOG}")
            if READY.exists():
                break
            time.sleep(0.2)
        else:
            sys.exit(f"服务尚未就绪，请查看 {LOG}")
    with urllib.request.urlopen(URL + "/api/health", timeout=3):
        print(f"工作台已启动  {URL}")


def stop():
    if not listening():
        print("工作台已停止。")
        return
    if not READY.exists():
        sys.exit("此服务由其他方式启动，请在原启动环境中停止。")
    STOP.touch()
    for _ in range(100):
        time.sleep(0.2)
        if not READY.exists():
            print("工作台已停止。")
            return
    sys.exit(f"正在等待服务结束，请查看 {LOG}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "stop", "serve", "build"])
    parser.add_argument("--no-browser", action="store_true")
    opts = parser.parse_args()
    if opts.action == "serve":
        asyncio.run(serve())
    elif opts.action == "build":
        build()
    elif opts.action == "stop":
        stop()
    else:
        start()
        if not opts.no_browser:
            webbrowser.open(URL)
