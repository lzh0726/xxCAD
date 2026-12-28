"""Back up a consistent SQLite snapshot and its immutable, ID-addressed artifacts."""

import argparse
import contextlib
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DB = "platform.db"


def registered_files(snapshot):
    with contextlib.closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError("数据库完整性检查失败")
        for key, size in db.execute("SELECT id, size FROM files"):
            if not re.fullmatch(r"[0-9a-f]{32}", key):
                raise ValueError("存在无效文件标识")
            yield key, size


def backup(data, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        snapshot = Path(work) / DB
        uri = (data / DB).as_uri() + "?mode=ro"
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as src, \
             contextlib.closing(sqlite3.connect(snapshot)) as dst:
            src.backup(dst, pages=256)
        archive = Path(work) / "backup.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as bundle:
            bundle.write(snapshot, DB)
            for key, size in registered_files(snapshot):
                path = data / "files" / key
                if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                    raise ValueError(f"登记文件缺失或大小异常 {key}")
                bundle.write(path, f"files/{key}")
        # The staging directory is on the same filesystem. Never replace an old archive.
        os.link(archive, output)
    print(f"备份完成  {output}")


def restore(archive, target):
    if target.exists():
        raise FileExistsError("恢复目录必须是未使用的新路径，以保留原数据")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        stage = Path(work) / "data"
        (stage / "files").mkdir(parents=True)
        with zipfile.ZipFile(archive) as bundle:
            # Only extract names derived from validated database IDs, never from ZIP paths.
            with bundle.open(DB) as src, (stage / DB).open("xb") as dst:
                shutil.copyfileobj(src, dst)
            for key, size in registered_files(stage / DB):
                if bundle.getinfo(f"files/{key}").file_size != size:
                    raise ValueError(f"备份文件大小异常 {key}")
                with bundle.open(f"files/{key}") as src, (stage / "files" / key).open("xb") as dst:
                    shutil.copyfileobj(src, dst)
        stage.rename(target)
    print(f"恢复完成  {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest="action", required=True)
    save = actions.add_parser("backup")
    save.add_argument("--data", type=Path, default=Path(os.getenv("CAD_DATA_DIR", ROOT / "data")))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    save.add_argument("--output", type=Path, default=ROOT / "backups" / f"xxcad-{stamp}.zip")
    load = actions.add_parser("restore")
    load.add_argument("archive", type=Path)
    load.add_argument("--to", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "backup":
        backup(args.data.resolve(), args.output.resolve())
    else:
        restore(args.archive.resolve(), args.to.resolve())
