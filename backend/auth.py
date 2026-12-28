"""Account registration and single-process, revocable browser sessions."""

import asyncio
from collections import deque
import hashlib
import os
import re
import secrets
import time
from typing import NamedTuple

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, SecretStr

router = APIRouter(prefix="/api")
COOKIE = "cad_session"
LOCAL = ("127.0.0.1", "::1", "localhost")


class Credentials(BaseModel):
    username: str
    password: SecretStr


class Registration(Credentials):
    invite_code: SecretStr = SecretStr("")


class Session(NamedTuple):
    username: str
    name: str
    expires: float


def initialize(state):
    state.invite = os.getenv("CAD_PASSWORD", "")
    state.sessions = {}
    state.attempts = {}
    state.hash_slots = asyncio.Semaphore(2)


def local(request):
    return request.client and request.client.host in LOCAL and request.url.hostname in LOCAL


def current(request):
    state = request.app.state
    session = state.sessions.get(request.cookies.get(COOKIE))
    if session and session.expires > time.monotonic() and (state.invite or local(request)):
        return session
    return None


async def require_user(request: Request):
    session = current(request)
    if not session:
        raise HTTPException(401, "请先登录工作台")
    request.state.user = session


def profile(state, session):
    return {"name": session.name, "username": session.username, "mode": "demo" if state.db.demo else "m01"}


def check_input(request, body):
    state = request.app.state
    if not state.invite and not local(request):
        raise HTTPException(403, "当前仅允许在本机访问")
    name = body.username.strip()
    if not re.fullmatch(r"[\u3400-\u4dbf\u4e00-\u9fffA-Za-z0-9_-]{2,24}", name):
        raise HTTPException(422, "账号需为 2–24 位，仅支持中文、字母、数字、下划线和短横线")
    password = body.password.get_secret_value()
    if not 8 <= len(password) <= 128 or not password.strip():
        raise HTTPException(422, "密码需为 8–128 个字符，不能全部为空格")

    # Limit expensive work before submitting it to the hashing pool.
    host = request.client.host if request.client else "local"
    now = time.monotonic()
    state.attempts = {ip: times for ip, times in state.attempts.items() if now - times[-1] < 60}
    attempts = state.attempts.setdefault(host, deque(maxlen=10))
    if len(attempts) == 10 and now - attempts[0] < 60:
        raise HTTPException(429, "登录或注册过于频繁，请稍后重试")
    attempts.append(now)
    return name, password


async def derive(state, password, salt):
    async with state.hash_slots:
        return await asyncio.to_thread(hashlib.pbkdf2_hmac, "sha256", password.encode(), salt, 600_000)


def revoke(request):
    state = request.app.state
    if state.sessions.pop(request.cookies.get(COOKIE), None):
        state.db.changed.set()
        state.db.changed = asyncio.Event()


async def establish(request, response, username, name):
    state = request.app.state
    await state.db.run(state.db.log, name, "登录工作台", "", "", username)
    revoke(request)
    now = time.monotonic()
    state.sessions = {k: s for k, s in state.sessions.items() if s.expires > now}
    key = secrets.token_urlsafe(32)
    session = Session(username, name, now + 28800)
    state.sessions[key] = session
    response.set_cookie(COOKIE, key, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/api")
    return profile(state, session)


@router.get("/auth/config")
async def config(request: Request):
    return {"invite_required": bool(request.app.state.invite)}


@router.post("/register", status_code=201)
async def register(request: Request, response: Response, body: Registration):
    state = request.app.state
    name, password = check_input(request, body)
    if state.invite and not secrets.compare_digest(state.invite.encode(), body.invite_code.get_secret_value().encode()):
        raise HTTPException(403, "注册邀请码无效")
    username = name.casefold()
    salt = secrets.token_bytes(16)
    digest = await derive(state, password, salt)
    await state.db.run(state.db.register, username, name, salt, digest)
    return await establish(request, response, username, name)


@router.post("/session")
async def login(request: Request, response: Response, body: Credentials):
    state = request.app.state
    name, password = check_input(request, body)
    username = name.casefold()
    account = await state.db.run(state.db.account, username)
    salt = account["salt"] if account else secrets.token_bytes(16)
    digest = await derive(state, password, salt)
    if not account or not secrets.compare_digest(account["digest"], digest):
        await state.db.run(state.db.log, "访客", "登录失败")
        raise HTTPException(401, "账号或密码错误")
    return await establish(request, response, username, account["name"])


@router.get("/session")
async def session(request: Request):
    await require_user(request)
    return profile(request.app.state, request.state.user)


@router.delete("/session", status_code=204)
async def logout(request: Request, response: Response):
    await require_user(request)
    user = request.state.user
    revoke(request)
    response.delete_cookie(COOKIE, path="/api")
    db = request.app.state.db
    await db.run(db.log, user.name, "退出工作台", "", "", user.username)
