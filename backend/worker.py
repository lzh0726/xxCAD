"""M01 receives work over HTTP. The local demo only archives task inputs."""

import asyncio
import os

import httpx
from fastapi import HTTPException

from . import files


class Dispatcher:
    def __init__(self, db):
        self.db = db
        self.url = os.getenv("CAD_M01_URL", "").strip()
        self.token = os.getenv("CAD_SERVICE_TOKEN", "")
        if self.url:
            if not self.token or any(not 33 <= ord(c) <= 126 for c in self.token):
                raise RuntimeError("配置 M01 地址时必须同时设置不含空白的 ASCII 服务凭据")
            try:
                address = httpx.URL(self.url)
            except httpx.InvalidURL:
                raise RuntimeError("M01 地址格式错误") from None
            if address.scheme not in ("http", "https") or not address.host or address.userinfo:
                raise RuntimeError("请提供不含用户凭据的完整 M01 HTTP(S) 服务地址")
            self.http = httpx.AsyncClient(timeout=5, trust_env=False)
        self.jobs = set()
        self.slots = asyncio.Semaphore(8)

    def submit(self, task_id, version, action="submit", snapshot=None):
        if action != "submit" and not self.url:
            return
        job = asyncio.create_task(self.run(task_id, version, action, snapshot))
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    async def close(self):
        for job in self.jobs:
            job.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
        if self.url:
            await self.http.aclose()

    async def run(self, key, version, action, task):
        async with self.slots:
            try:
                if action == "submit":
                    task = await self.db.run(self.db.advance, key, version, "running", "任务分派", 10,
                                             "转交 M01" if self.url else "启动本地样例流程", "系统")
                if self.url:
                    response = await self.http.post(
                        self.url, headers={"Authorization": "Bearer " + self.token},
                        json={"action": action, "task": task})
                    response.raise_for_status()
                    await self.db.run(self.db.log, "M01", "已接收通知", key, f"v{version} · {action}")
                else:
                    await self.demo(task)
            except HTTPException as exc:
                if exc.status_code == 409:  # Already cancelled or superseded.
                    return
                await self.fail(key, version, action)
            except (httpx.HTTPError, httpx.InvalidURL, OSError):
                await self.fail(key, version, action)

    async def fail(self, key, version, action):
        if action != "submit":
            await self.db.run(self.db.log, "系统", "M01 通知失败", key, f"v{version} · {action}")
            return
        try:
            await self.db.run(self.db.advance, key, version, "failed", "分派失败", 10,
                              "M01 请求失败，请检查服务地址与鉴权" if self.url else "样例报告写入失败", "系统回报")
        except HTTPException as exc:
            if exc.status_code != 409:
                raise

    async def demo(self, task):
        key, version = task["id"], task["version"]
        await asyncio.sleep(1)
        await self.db.run(self.db.advance, key, version, "running", "整理任务资料", 55,
                          "样例流程仅归档输入，不执行建模与校核", "样例")
        await asyncio.sleep(1)
        file = await asyncio.to_thread(files.report, self.db.root, task)
        try:
            await self.db.run(self.db.advance, key, version, "review", "等待审批", 85,
                              "样例记录已就绪，请确认输入要求。", "样例", file)
        except Exception:
            (self.db.root / "files" / file[0]).unlink(missing_ok=True)
            raise
