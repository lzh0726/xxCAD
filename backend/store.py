"""A single connection runs on a dedicated thread. No transaction spans an await."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
import sqlite3
import uuid

from fastapi import HTTPException

from . import files


def now():
    return datetime.now(timezone.utc)


class Database:
    def __init__(self, root, demo):
        self.root = root
        self.demo = demo
        self.executor = ThreadPoolExecutor(1)
        self.changed = asyncio.Event()
        self.last_id = 0
        self.snapshot = None

    async def run(self, operation, *args):
        def transaction():
            with self.conn:
                result = operation(*args)
            return result, self.last_id

        before = self.last_id
        value, latest = await asyncio.get_running_loop().run_in_executor(self.executor, transaction)
        if latest > before:
            self.changed.set()
            self.changed = asyncio.Event()
        return value

    def open(self, frontend):
        self.frontend = frontend
        for name in ("files", "tmp"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.root / "platform.db")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS accounts (
                username TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, salt BLOB NOT NULL,
                digest BLOB NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, name TEXT, module TEXT, prompt TEXT, unit TEXT, demo INTEGER,
                status TEXT, stage TEXT, progress INTEGER, version INTEGER, created_at TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, task_id TEXT REFERENCES tasks(id), at TEXT, version INTEGER,
                status TEXT, stage TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS files (
                id TEXT PRIMARY KEY, name TEXT, size INTEGER, kind TEXT,
                task_id TEXT REFERENCES tasks(id), version INTEGER);
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY, at TEXT, actor TEXT, action TEXT, task_id TEXT, detail TEXT);
            CREATE INDEX IF NOT EXISTS events_by_task ON events(task_id, id);
            CREATE INDEX IF NOT EXISTS files_by_task ON files(task_id);
            CREATE INDEX IF NOT EXISTS tasks_by_time ON tasks(updated_at DESC);
        """)
        with self.conn:
            # Existing, unassigned tasks and audit entries stay private after an upgrade.
            self.conn.execute("BEGIN")
            for table in ("tasks", "audit"):
                if not any(r["name"] == "owner" for r in self.rows(f"PRAGMA table_info({table})")):
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN owner TEXT REFERENCES accounts(username)")
            if not any(r["name"] == "sample" for r in self.rows("PRAGMA table_info(tasks)")):
                self.conn.execute("ALTER TABLE tasks ADD COLUMN sample INTEGER NOT NULL DEFAULT 0")
            self.conn.execute("CREATE INDEX IF NOT EXISTS tasks_by_owner ON tasks(owner, updated_at DESC)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS audit_by_owner ON audit(owner, id DESC)")
            self.last_id = self.conn.execute("SELECT coalesce(max(id),0) FROM events").fetchone()[0]
            for row in self.rows("SELECT * FROM tasks WHERE owner IS NOT NULL AND status IN ('running','queued')"):
                if row["status"] == "running" or bool(row["demo"]) != self.demo:
                    self.record(row["id"], "interrupted", "任务中断", row["progress"], "服务重启或模式变更，请手动重试")
        return self.rows("SELECT id,version FROM tasks WHERE owner IS NOT NULL AND status='queued' ORDER BY updated_at")

    def rows(self, sql, *params):
        return [dict(row) for row in self.conn.execute(sql, params)]

    def register(self, owner, name, salt, digest):
        cur = self.conn.execute("""
            INSERT INTO accounts(username,name,salt,digest,created_at) VALUES (?,?,?,?,?)
            ON CONFLICT(username) DO NOTHING""", (owner, name, salt, digest, now().isoformat()))
        if not cur.rowcount:
            raise HTTPException(409, "账号已被注册")
        self.log(name, "注册账号", owner=owner)
        if self.demo:
            self.seed(owner)

    def account(self, owner):
        row = self.conn.execute("SELECT name,salt,digest FROM accounts WHERE username=?", (owner,)).fetchone()
        return dict(row) if row else None

    def display_name(self, owner):
        return self.conn.execute("SELECT name FROM accounts WHERE username=?", (owner,)).fetchone()[0]

    def log(self, actor, action, task_id="", detail="", owner=None, at=None):
        self.conn.execute("""
            INSERT INTO audit(at,actor,action,task_id,detail,owner)
            VALUES (?,?,?,?,?,coalesce(?,(SELECT owner FROM tasks WHERE id=?)))""",
                          (at or now().isoformat(), actor, action, task_id, detail, owner, task_id))

    def audit(self, owner):
        return self.rows("SELECT id,at,actor,action,task_id,detail FROM audit WHERE owner=? ORDER BY id DESC LIMIT 500",
                         owner)

    def events_after(self, cursor, owner):
        return self.rows("""
            SELECT e.id,e.task_id FROM events e JOIN tasks t ON t.id=e.task_id
            WHERE e.id>? AND t.owner=? ORDER BY e.id LIMIT 200""", cursor, owner)

    def record(self, task_id, status, stage, progress, detail, actor="系统", at=None):
        self.snapshot = None
        at = at or now().isoformat()
        self.conn.execute("UPDATE tasks SET status=?,stage=?,progress=?,updated_at=? WHERE id=?",
                          (status, stage, progress, at, task_id))
        cur = self.conn.execute("""
            INSERT INTO events(task_id,at,version,status,stage,detail)
            SELECT id,?,version,status,stage,? FROM tasks WHERE id=?""", (at, detail, task_id))
        self.log(actor, stage, task_id, detail, at=at)
        self.last_id = cur.lastrowid

    def add_file(self, task_id, version, file):
        self.snapshot = None
        self.conn.execute("INSERT INTO files VALUES (?,?,?,?,?,?)", (*file, task_id, version))

    def list_json(self, owner):
        # Only clients of the same account may reuse a cached response.
        if self.snapshot is None or self.snapshot[0] != owner:
            data = json.dumps(self.tasks(owner=owner), ensure_ascii=False, separators=(",", ":")).encode()
            self.snapshot = (owner, data)
        return self.snapshot[1]

    def tasks(self, task_id=None, owner=None):
        where = " WHERE t.owner=?" if owner is not None else " WHERE t.owner IS NOT NULL"
        params = [owner] if owner is not None else []
        if task_id:
            where += " AND t.id=?"
            params.append(task_id)
        items = self.rows("SELECT t.* FROM tasks t" + where + " ORDER BY updated_at DESC", *params)
        if task_id and not items:
            raise HTTPException(404, "任务不存在")
        index = {t["id"]: t for t in items}
        for task in items:
            task.pop("owner")
            task.update(demo=bool(task["demo"]), sample=bool(task["sample"]), files=[], events=[])
        for key in ("files", "events"):
            sql = f"SELECT r.* FROM {key} r JOIN tasks t ON t.id=r.task_id" + where + " ORDER BY r.rowid"
            for row in self.rows(sql, *params):
                if key == "files":
                    row["url"] = "/api/files/" + row["id"]
                index[row.pop("task_id")][key].append(row)
        return items[0] if task_id else items

    def create(self, name, module, prompt, unit, owner, file=None, number=None, date=None, sample=False):
        if number is None:
            number = self.conn.execute("SELECT coalesce(max(rowid),0)+1 FROM tasks").fetchone()[0]
        task_id, at = f"CAD-{number:04d}", (date or now()).isoformat()
        self.conn.execute("""
            INSERT INTO tasks (rowid,id,name,module,prompt,unit,demo,version,created_at,owner,sample)
            VALUES (?,?,?,?,?,?,?,1,?,?,?)""", (number, task_id, name, module, prompt, unit, self.demo, at, owner, sample))
        if file:
            self.add_file(task_id, 1, file)
        self.record(task_id, "queued", "任务提交", 0, prompt, self.display_name(owner), at)
        return self.tasks(task_id, owner)

    def check(self, task_id, version, allowed, owner=None):
        task = self.tasks(task_id, owner)
        if task["demo"] != self.demo:
            raise HTTPException(409, "任务所属的服务模式与当前模式不同")
        if version is not None and task["version"] != version:
            raise HTTPException(409, "版本已更新，请刷新后重试")
        if task["status"] not in allowed:
            raise HTTPException(409, "任务状态已变化，当前操作不可用")
        return task

    def decide(self, task_id, action, version, text, owner):
        allowed = {
            "approve": ("review",), "reject": ("review",),
            "cancel": ("queued", "running", "review"),
            "retry": ("cancelled", "failed", "interrupted"),
            "revise": ("review", "completed", "rejected"),
        }
        task = self.check(task_id, version, allowed[action], owner)
        actor = self.display_name(owner)
        if action in ("retry", "revise"):
            prompt = task["prompt"] if action == "retry" else text
            self.conn.execute("UPDATE tasks SET version=version+1,prompt=? WHERE id=?", (prompt, task_id))
            self.record(task_id, "queued", "重试任务" if action == "retry" else "提交修订", 0, prompt, actor)
        elif action == "approve":
            self.record(task_id, "completed", "结果导出", 100, text or "审批通过", actor)
        elif action == "reject":
            self.record(task_id, "rejected", "审批退回", task["progress"], text or "退回修改", actor)
        else:
            self.record(task_id, "cancelled", "已取消", task["progress"], "用户取消任务", actor)
        return self.tasks(task_id, owner)

    def advance(self, task_id, version, status, stage, progress, detail, source, file=None):
        task = self.check(task_id, version, ("queued",) if source == "系统" else ("running",))
        if progress < task["progress"]:
            raise HTTPException(409, "不能回退已确认的任务进度")
        if file:
            self.add_file(task_id, version, file)
        self.record(task_id, status, stage, progress, detail, source)
        return self.tasks(task_id)

    def artifact(self, task_id, version, file):
        task = self.check(task_id, version, ("running",))
        self.add_file(task_id, version, file)
        self.record(task_id, "running", task["stage"], task["progress"], "已接收 " + file[1], "M01")
        return self.tasks(task_id)["files"][-1]

    def download(self, key, actor, owner):
        rows = self.rows("""
            SELECT f.name,f.task_id FROM files f JOIN tasks t ON t.id=f.task_id
            WHERE f.id=? AND t.owner IS NOT NULL AND (t.owner=? OR (? IS NULL AND t.demo=0))""", key, owner, owner)
        if not rows or not (self.root / "files" / key).is_file():
            raise HTTPException(404, "文件不存在")
        row = rows[0]
        self.log(actor, "下载文件", row["task_id"], row["name"])
        return row["name"]

    def seed(self, owner):
        specs = [
            (11, "行星齿轮减速器", "M08", "检查齿轮装配顺序。", "cancelled", "已取消", 30),
            (12, "联轴器法兰盘", "M02", "提取法兰孔位及轮廓。", "failed", "缺少输入图纸", 12),
            (13, "传动轴工艺规划", "M07", "制定传动轴工序与基准。", "completed", "结果导出", 100),
            (14, "直线导轨滑块", "M04", "生成滑块结构方案。", "rejected", "审批退回", 85),
            (15, "减速箱端盖", "M06", "生成端盖三视图。", "completed", "结果导出", 100),
            (16, "轴承座总成", "M04", "生成带座轴承三维模型，校核安装孔距与轴承内径。", "review", "等待审批", 85),
        ]
        first = self.conn.execute("SELECT coalesce(max(rowid)+1,11) FROM tasks").fetchone()[0]
        for number, name, module, prompt, status, stage, progress in specs:
            start = now() - timedelta(minutes=12 + (16 - number) * 43)
            task = self.create(name, module, prompt, "mm", owner, number=first + number - 11,
                               date=start, sample=number == 16)
            key = task["id"]
            if status in ("completed", "review"):
                self.add_file(key, 1, files.report(self.root, task))
            if number == 16:
                steps = [
                    ("rejected", "审批退回", 85, "补充安装孔与内径信息。"),
                    ("queued", "任务提交", 0, prompt),
                    ("running", "特征提取", 30, "样例参数 · 安装孔 Ø14 mm，孔距 140 mm"),
                    ("running", "三维建模", 70, "样例模型 · 180 × 64 × 112 mm，轴孔 Ø50 mm"),
                    ("review", stage, progress, "请确认样例尺寸与安装要求。"),
                ]
                for filename in ("bearing.stl", "bearing.step"):
                    self.seed_model(key, filename)
            else:
                steps = [(status, stage, progress, "样例任务 · " + stage)]
            for i, (state, label, pct, detail) in enumerate(steps, 1):
                if i == 2:
                    self.conn.execute("UPDATE tasks SET version=2 WHERE id=?", (key,))
                self.record(key, state, label, pct, detail, "样例", (start + timedelta(minutes=i)).isoformat())

    def seed_model(self, task_id, name):
        # Each account needs a distinct file ID, even if the immutable sample bytes are shared.
        existing = self.conn.execute("""
            SELECT f.id,f.size FROM files f JOIN tasks t ON t.id=f.task_id
            WHERE t.sample=1 AND f.version=2 AND f.name=? LIMIT 1""", (name,)).fetchone()
        if existing:
            key = uuid.uuid4().hex
            folder = self.root / "files"
            try:
                os.link(folder / existing["id"], folder / key)
            except OSError:
                pass
            else:
                self.add_file(task_id, 2, (key, name, existing["size"], "output"))
                return
        for folder in ("dist", "public"):
            path = self.frontend / folder / "models" / name
            if path.is_file():
                self.add_file(task_id, 2, files.store(self.root, name, path.read_bytes()))
                break
