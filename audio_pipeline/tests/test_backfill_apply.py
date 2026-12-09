"""Backfill apply tests: real temp files, fake DB. No network or server."""

import importlib
import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


class _Anything(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return mock.MagicMock(name=name)


class FakeCursor:
    def __init__(self, db):
        self.db, self.row, self.rowcount = db, None, 1

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        self.db.statements.append(sql)
        if sql.startswith("SELECT file_path, album_id FROM songs"):
            self.row = self.db.song
        elif sql.startswith("UPDATE songs") and self.db.fail_update:
            raise RuntimeError("db boom")
        elif sql.startswith("UPDATE songs SET file_path"):
            self.db.song = (params[0], params[1])
            self.rowcount = 1

    def fetchone(self):
        return self.row


class FakeDB:
    def __init__(self, path, album_id=1):
        self.song = (str(path), album_id)
        self.statements, self.commits, self.rollbacks = [], 0, 0
        self.fail_update = False

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def load():
    stubs = {n: _Anything(n) for n in ("psycopg2", "psycopg2.extras", "dotenv")
             if n not in sys.modules}
    with mock.patch.dict(sys.modules, stubs):
        sys.modules.pop("audio_pipeline.scripts.backfill_apply", None)
        return importlib.import_module("audio_pipeline.scripts.backfill_apply")


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "Wrong").mkdir()
        self.src = self.root / "Wrong" / "a.mp3"
        self.src.write_bytes(b"audio")
        self.row = {"song_id": "5", "file_path": str(self.src),
                    "suggested_folder": "Right (2021)"}
        patcher = mock.patch.object(self.m, "get_or_create_album", return_value=9)
        patcher.start()
        self.addCleanup(patcher.stop)

    def plan(self):
        plan, reason = self.m.plan_move(self.row, self.root)
        self.assertIsNone(reason)
        return plan

    def test_plan_skips_unsafe_cases(self):
        outside = dict(self.row, file_path="/etc/passwd.mp3")
        self.assertIsNotNone(self.m.plan_move(outside, self.root)[1])
        (self.root / "Right (2021)").mkdir()
        (self.root / "Right (2021)" / "a.mp3").write_bytes(b"x")
        self.assertIn("never overwritten", self.m.plan_move(self.row, self.root)[1])

    def test_move_and_rollback(self):
        plan = self.plan()
        db = FakeDB(self.src)
        with open(self.root / "m.jsonl", "x") as manifest:
            self.assertEqual(self.m.apply_move(db, plan, manifest), "moved")
        dest = Path(plan["new_path"])
        self.assertTrue(dest.is_file())
        self.assertFalse(self.src.exists())
        self.assertEqual(db.song, (str(dest), 9))
        self.assertEqual(db.commits, 1)

        results = self.m.rollback_moves(db, self.root / "m.jsonl", True)
        self.assertEqual(results[0][1], "restored")
        self.assertTrue(self.src.is_file())
        self.assertFalse(dest.exists())

    def test_db_failure_leaves_everything_unchanged(self):
        plan = self.plan()
        db = FakeDB(self.src)
        db.fail_update = True
        with open(self.root / "m.jsonl", "x") as manifest:
            result = self.m.apply_move(db, plan, manifest)
        self.assertTrue(result.startswith("failed"))
        self.assertTrue(self.src.is_file())
        self.assertFalse(Path(plan["new_path"]).exists())
        self.assertEqual(db.commits, 0)

    def test_song_changed_since_report_is_skipped(self):
        plan = self.plan()
        db = FakeDB("/somewhere/else.mp3")
        with open(self.root / "m.jsonl", "x") as manifest:
            self.assertIn("changed", self.m.apply_move(db, plan, manifest))
        self.assertTrue(self.src.is_file())

    def test_no_delete_or_overwrite_statements(self):
        import inspect
        src = inspect.getsource(self.m).upper()
        self.assertNotIn("DELETE FROM", src)
        self.assertNotIn("DROP ", src)
        self.assertNotIn("SHUTIL.MOVE", src)

    def test_dry_run_changes_nothing(self):
        report = self.root / "r.csv"
        report.write_text("finding,song_id,file_path,suggested_folder,db_album_id\n"
                          f"MISPLACED,5,{self.src},Right (2021),1\n")
        with mock.patch.object(self.m, "MUSIC_ROOT", self.root), \
                mock.patch.object(sys, "argv", ["x", "--report", str(report)]), \
                mock.patch.object(self.m, "get_connection") as gc:
            self.assertEqual(self.m.main(), 0)
            gc.assert_not_called()
        self.assertTrue(self.src.is_file())


if __name__ == "__main__":
    unittest.main()
