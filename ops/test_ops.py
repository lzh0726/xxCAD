import contextlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from ops.backup import backup, restore
from ops.monitor import probe


class MaintenanceTest(unittest.TestCase):
    def test_snapshot_includes_wal_but_skips_unregistered_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "files").mkdir()
            key = "b" * 32
            (data / "files" / key).write_bytes(b"component")
            (data / "files" / "unused").touch()
            archive = data / "snapshot.zip"
            target = data / "recovered"
            with contextlib.closing(sqlite3.connect(data / "platform.db")) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE files(id TEXT, size INTEGER)")
                db.execute("INSERT INTO files VALUES (?, ?)", (key, len(b"component")))
                db.commit()
                backup(data, archive)
                with self.assertRaises(FileExistsError):
                    backup(data, archive)
            restore(archive, target)
            self.assertEqual((target / "files" / key).read_bytes(), b"component")
            self.assertFalse((target / "files" / "unused").exists())
            with self.assertRaises(FileExistsError):
                restore(archive, target)
            with zipfile.ZipFile(archive, "w") as broken:
                broken.write(target / "platform.db", "platform.db")
            with self.assertRaises(KeyError):
                restore(archive, data / "incomplete")
            self.assertFalse((data / "incomplete").exists())

    @patch("ops.monitor.urllib.request.urlopen")
    def test_thresholds_and_new_failures(self, request):
        request.return_value.__enter__.return_value.read.return_value = (
            b'{"p95_ms":300, "queue_depth":30, "errors":1, "failed":2}'
        )
        issues, values = probe("http://local", 250, 20, {"failed": 1})
        self.assertEqual(issues, ["high_latency", "queue_backlog", "errors", "failed"])
        self.assertEqual(probe("http://local", 500, 50, values)[0], [])
        request.side_effect = TimeoutError
        self.assertEqual(probe("http://local", 500, 50, values)[0], ["service_unavailable"])
