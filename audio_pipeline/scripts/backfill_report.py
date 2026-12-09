"""READ-ONLY backfill report for existing songs and albums.

Finds (1) songs sitting in the wrong album folder and (2) albums without a
cover that could get one from embedded art. It never changes the database,
the music library or the covers folder; it only writes one CSV report.

Run on the server:
    PYTHONPATH=/opt/musicapp/app python3 -m audio_pipeline.scripts.backfill_report \
        --out /tmp/backfill_report.csv [--limit 500]

The database session is opened read-only, so any accidental write fails.
"""

import argparse
import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from audio_pipeline.scripts.album_identity import split_album_year
from audio_pipeline.scripts.db import get_connection
from audio_pipeline.scripts.extract_artwork import extract_embedded_art
from audio_pipeline.scripts.normalize_metadata import clean_album

FIELDS = [
    "finding", "song_id", "song_title", "file_path", "folder",
    "db_album_id", "db_album", "tag_album", "suggested_folder", "note",
]


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="CSV file to create.")
    parser.add_argument("--limit", type=int, default=None)
    return parser.parse_args()


def read_album_tag(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags=album",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        return None
    try:
        tags = json.loads(result.stdout).get("format", {}).get("tags", {})
    except json.JSONDecodeError:
        return None
    return tags.get("album") or tags.get("ALBUM")


def normalized_tag(raw):
    """Same cleaning the importer uses; None if empty or too generic."""
    try:
        return clean_album(raw)
    except ValueError:
        return None


def classify_song(file_path, db_album, tag_raw):
    """Return (finding, tag_album, suggested_folder, note) for one song.

    finding is "" when the song looks correctly placed.
    """
    folder = Path(file_path).parent.name
    folder_title, _ = split_album_year(folder)
    tag = normalized_tag(tag_raw) if tag_raw else None

    if tag is None:
        return "NO_USABLE_TAG", None, None, "cannot judge placement from tags"

    tag_title, _ = split_album_year(tag)

    if tag_title.casefold() != (folder_title or "").casefold():
        return ("MISPLACED", tag, tag,
                "album tag differs from the folder the song is stored in")

    db_title = split_album_year(db_album)[0] if db_album else None
    if db_title and db_title.casefold() != tag_title.casefold():
        return ("DB_ALBUM_MISMATCH", tag, None,
                "database album differs from the album tag")

    return "", tag, None, ""


def get_songs(limit):
    connection = get_connection()
    try:
        connection.set_session(readonly=True)
        with connection.cursor() as cursor:
            sql = """
                SELECT s.id, s.title, s.file_path,
                       a.id, a.title, a.year, a.cover_path
                FROM songs s
                LEFT JOIN albums a ON a.id = s.album_id
                ORDER BY s.id
            """
            if limit:
                sql += " LIMIT %s"
                cursor.execute(sql, (limit,))
            else:
                cursor.execute(sql)
            return cursor.fetchall()
    finally:
        connection.close()


def main():
    args = parse_arguments()
    out = Path(args.out)
    if out.exists():
        raise SystemExit(f"Refusing to overwrite existing report: {out}")

    songs = get_songs(args.limit)
    print(f"Songs to inspect: {len(songs)}", flush=True)

    rows = []
    cover_checked = {}
    counts = {}

    for (song_id, title, file_path, album_id, album_title,
         album_year, cover_path) in songs:
        path = Path(file_path)
        if not path.is_file():
            finding, tag, suggested, note = (
                "FILE_MISSING", None, None, "audio file not found")
        else:
            finding, tag, suggested, note = classify_song(
                file_path, album_title, read_album_tag(path))

        album_label = (
            f"{album_title} ({album_year})" if album_year else album_title)

        if finding:
            counts[finding] = counts.get(finding, 0) + 1
            rows.append({
                "finding": finding, "song_id": song_id,
                "song_title": title, "file_path": file_path,
                "folder": path.parent.name, "db_album_id": album_id,
                "db_album": album_label, "tag_album": tag,
                "suggested_folder": suggested, "note": note,
            })

        if album_id and not cover_path and album_id not in cover_checked \
                and path.is_file():
            with tempfile.TemporaryDirectory() as workdir:
                has_art = extract_embedded_art(path, Path(workdir) / "a.jpg")
            cover_checked[album_id] = has_art
            key = "COVER_AVAILABLE" if has_art else "COVER_NO_EMBEDDED_ART"
            counts[key] = counts.get(key, 0) + 1
            rows.append({
                "finding": key, "song_id": song_id, "song_title": title,
                "file_path": file_path, "folder": path.parent.name,
                "db_album_id": album_id, "db_album": album_label,
                "tag_album": None, "suggested_folder": None,
                "note": "embedded art can be extracted" if has_art
                        else "no embedded art in this song",
            })

    with out.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Report written: {out}")
    for key in sorted(counts):
        print(f"  {key}: {counts[key]}")
    print("Nothing was changed.")


if __name__ == "__main__":
    sys.exit(main())
