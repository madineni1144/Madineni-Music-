"""Backfill report tests (synthetic, no DB or network)."""

import importlib
import sys
import types
import unittest
from unittest import mock


class _Anything(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return mock.MagicMock(name=name)


def load():
    stubs = {n: _Anything(n) for n in ("psycopg2", "psycopg2.extras", "dotenv")
             if n not in sys.modules}
    with mock.patch.dict(sys.modules, stubs):
        sys.modules.pop("audio_pipeline.scripts.backfill_report", None)
        return importlib.import_module("audio_pipeline.scripts.backfill_report")


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_correct_placement(self):
        r = self.m.classify_song("/m/Uppena/a.mp3", "Uppena", "Uppena (2021)")
        self.assertEqual(r[0], "")

    def test_misplaced_song(self):
        r = self.m.classify_song("/m/Uppena/b.mp3", "Uppena", "Love Story (2010)")
        self.assertEqual(r[0], "MISPLACED")
        self.assertEqual(r[2], "Love Story (2010)")

    def test_generic_or_missing_tag_not_judged(self):
        self.assertEqual(self.m.classify_song("/m/X/a.mp3", "X", "Unknown Album")[0],
                         "NO_USABLE_TAG")
        self.assertEqual(self.m.classify_song("/m/X/a.mp3", "X", None)[0],
                         "NO_USABLE_TAG")

    def test_db_album_mismatch(self):
        r = self.m.classify_song("/m/Uppena/a.mp3", "Other", "Uppena")
        self.assertEqual(r[0], "DB_ALBUM_MISMATCH")

    def test_source_has_no_write_statements(self):
        import inspect
        src = inspect.getsource(self.m).upper()
        for word in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER "):
            self.assertNotIn(word, src)
        self.assertIn("READONLY=TRUE", src.replace(" ", ""))


if __name__ == "__main__":
    unittest.main()
