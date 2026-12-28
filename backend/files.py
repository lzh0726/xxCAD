"""Opaque file identifiers, format screening and publication by atomic rename."""

import json
import os
import re
import struct
import uuid
from pathlib import Path

from fastapi import HTTPException

MAX_FILE = 20 * 1024 * 1024
TYPES = {
    ".step": "model/step", ".stp": "model/step", ".stl": "model/stl",
    ".pdf": "application/pdf", ".dxf": "image/vnd.dxf", ".png": "image/png",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".json": "application/json",
}


def matches(ext, data, output):
    header = data[:4096].lstrip()
    if ext == ".stl":
        if len(data) >= 134 and 84 + 50 * struct.unpack_from("<I", data, 80)[0] == len(data):
            return True
        return (header.startswith(b"solid") and b"facet normal" in header
                and b"vertex" in header and b"endsolid" in data[-1024:])
    if ext in (".step", ".stp"):
        return header.startswith(b"ISO-10303-21;") and b"END-ISO-10303-21;" in data[-4096:]
    if ext == ".dxf":
        return header.startswith(b"AutoCAD Binary DXF") or bool(re.search(rb"0\s+SECTION\s+2\s", header))
    if ext == ".pdf":
        return header.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in data[-64:]
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff") and b"\xff\xd9" in data[-64:]
    if output and ext == ".json":
        try:
            json.loads(data)
            return True
        except (ValueError, RecursionError):
            return False
    return False


def store(root, name, data, kind="output"):
    if not name or len(name) > 180 or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', name):
        raise HTTPException(422, "请使用不含特殊字符的文件名")
    if len(data) > MAX_FILE:
        raise HTTPException(413, "文件不能超过 20 MiB")
    if not data or not matches(Path(name).suffix.lower(), data, kind == "output"):
        raise HTTPException(422, "文件为空、格式不支持或内容与扩展名不符")
    key = uuid.uuid4().hex
    temp = root / "tmp" / key
    try:
        temp.write_bytes(data)
        os.replace(temp, root / "files" / key)
    finally:
        temp.unlink(missing_ok=True)
    return key, name, len(data), kind


def report(root, task):
    fields = {k: task[k] for k in ("id", "version", "name", "module", "unit", "prompt")}
    fields["说明"] = "本地样例，仅记录任务输入与流程联调，未调用外部推理或校核服务。"
    data = json.dumps(fields, ensure_ascii=False, indent=2).encode()
    return store(root, f"任务记录-v{task['version']}.json", data)
