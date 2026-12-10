"""Album identity and artwork tests using only synthetic data.

    PYTHONPATH=. python3 -m unittest discover -s audio_pipeline/tests -v
No network, database or Drive access.
"""

import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

STUBS = [
    "psycopg2", "psycopg2.extras", "dotenv",
]


class _Anything(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return mock.MagicMock(name=name)


def load(module, env=None):
    stubs = {n: _Anything(n) for n in STUBS if n not in sys.modules}
    with mock.patch.dict(sys.modules, stubs), \
            mock.patch.dict(os.environ, env or {}, clear=False):
        full = f"audio_pipeline.scripts.{module}"
        sys.modules.pop(full, None)
        return importlib.import_module(full)


class AlbumIdentityTests(unittest.TestCase):
    def setUp(self):
        self.ident = load("album_identity")
        self.norm = load("normalize_metadata")

    def test_split_and_join(self):
        self.assertEqual(self.ident.split_album_year("Love Story (2021)"),
                         ("Love Story", 2021))
        self.assertEqual(self.ident.split_album_year("Love Story"),
                         ("Love Story", None))
        self.assertEqual(self.ident.join_album_year("Love Story", 2010),
                         "Love Story (2010)")

    def test_same_title_different_year_stay_separate(self):
        a = self.norm.clean_album("Love Story (2010)")
        b = self.norm.clean_album("Love  Story (2021) ")
        self.assertEqual(a, "Love Story (2010)")
        self.assertEqual(b, "Love Story (2021)")
        self.assertNotEqual(a, b)

    def test_year_optional_and_idempotent(self):
        once = self.norm.clean_album("Uppena")
        self.assertEqual(once, "Uppena")
        twice = self.norm.clean_album(self.norm.clean_album("Uppena (2021)"))
        self.assertEqual(twice, "Uppena (2021)")

    def test_generic_album_rejected(self):
        for tag in ("Unknown Album", "singles", "Various Artists (2020)"):
            with self.assertRaises(ValueError):
                self.norm.clean_album(tag)

    def test_mapping_keeps_year(self):
        self.assertEqual(self.norm.clean_album("Telugu Folk Songs"),
                         "Private Songs")

    def test_watermark_only_album_is_empty(self):
        self.assertIsNone(self.norm.clean_album("SenSongsMp3.Co"))


class FakeCursor:
    """Returns the same-title albums for the SELECT; records the INSERT."""

    def __init__(self, albums):
        self.albums, self.rows, self.inserted = albums, [], None

    def execute(self, sql, params=()):
        sql = " ".join(sql.split())
        if sql.startswith("SELECT id, title, artist_id, year FROM albums"):
            self.rows = [(a["id"], a["title"], a["artist_id"], a["year"])
                         for a in self.albums
                         if a["title"].lower() == params[0].strip().lower()]
        elif sql.startswith("INSERT INTO albums"):
            self.inserted = params
            self.rows = [(99,)]

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


class RegisterAlbumTests(unittest.TestCase):
    def setUp(self):
        self.reg = load("register_songs")

    def album(self, id_, title, artist, year):
        return {"id": id_, "title": title, "artist_id": artist, "year": year}

    def test_same_title_different_year_creates_new_album(self):
        cur = FakeCursor([self.album(1, "Love Story", 7, 2010)])
        self.assertEqual(
            self.reg.get_or_create_album(cur, "Love Story (2021)", 7), 99)
        self.assertEqual(cur.inserted, ("Love Story", 7, 2021))

    def test_same_title_artist_year_is_reused(self):
        cur = FakeCursor([self.album(1, "Love Story", 7, 2021)])
        self.assertEqual(
            self.reg.get_or_create_album(cur, "Love Story (2021)", 7), 1)
        self.assertIsNone(cur.inserted)

    def test_unprovable_year_goes_to_manual_review(self):
        cur = FakeCursor([self.album(1, "Uppena", 7, None)])
        with self.assertRaises(self.reg.AmbiguousAlbumError):
            self.reg.get_or_create_album(cur, "Uppena (2021)", 7)

    def test_legacy_yearless_album_reused_for_yearless_tag(self):
        cur = FakeCursor([self.album(1, "Uppena", 7, None)])
        self.assertEqual(self.reg.get_or_create_album(cur, "Uppena", 7), 1)


class PolicyYearTests(unittest.TestCase):
    def setUp(self):
        self.p = load("album_policy")

    def test_three_tuples_still_work(self):
        self.assertEqual(self.p.choose_album([(10, "X", 1)], "x", 1),
                         (self.p.REUSE, 10))

    def test_different_known_year_not_merged_even_with_unowned(self):
        rows = [(10, "X", None, 2010)]
        self.assertEqual(self.p.choose_album(rows, "X", 1, 2021),
                         (self.p.CREATE, None))


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class ArtworkTests(unittest.TestCase):
    def setUp(self):
        self.art = load("extract_artwork")
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def make_song(self, with_cover):
        from PIL import Image
        song = self.tmp / ("with.mp3" if with_cover else "without.mp3")
        tone = self.tmp / "tone.mp3"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
             "sine=frequency=440:duration=1", "-c:a", "libmp3lame", str(tone)],
            check=True)
        if not with_cover:
            tone.rename(song)
            return song
        cover = self.tmp / "cover.png"
        Image.new("RGB", (1200, 900), (200, 80, 20)).save(cover)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(tone), "-i", str(cover),
             "-map", "0:a", "-map", "1:v", "-c", "copy",
             "-id3v2_version", "3", str(song)], check=True)
        return song

    def test_extract_full_and_thumb(self):
        from PIL import Image
        song = self.make_song(True)
        raw = self.tmp / "raw.jpg"
        self.assertTrue(self.art.extract_embedded_art(song, raw))
        full, thumb = self.tmp / "7.jpg", self.tmp / "7_thumb.jpg"
        self.art.write_cover_files(raw, full, thumb)
        with Image.open(full) as f, Image.open(thumb) as t:
            self.assertLessEqual(max(f.size), self.art.FULL_MAX_PX)
            self.assertLessEqual(max(t.size), self.art.THUMB_MAX_PX)
            self.assertLess(t.size[0], f.size[0] + 1)

    def test_no_art_is_skipped_not_failed(self):
        song = self.make_song(False)
        self.assertFalse(self.art.extract_embedded_art(song, self.tmp / "x.jpg"))

    def test_existing_cover_file_not_overwritten(self):
        song = self.make_song(True)
        raw = self.tmp / "raw.jpg"
        self.art.extract_embedded_art(song, raw)
        full, thumb = self.tmp / "9.jpg", self.tmp / "9_thumb.jpg"
        full.write_bytes(b"KEEP")
        self.art.write_cover_files(raw, full, thumb)
        self.assertEqual(full.read_bytes(), b"KEEP")

    def test_cover_url(self):
        self.assertEqual(self.art.cover_url(12), "/covers/albums/12.jpg")


if __name__ == "__main__":
    unittest.main()
