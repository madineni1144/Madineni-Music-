"""Apply the backfill: move misplaced songs and set missing album covers.

DRY RUN BY DEFAULT. Nothing is changed unless --apply is given. Input is the
CSV from backfill_report.py, which should be reviewed first.

Safety rules:
  * Songs are moved only when the album tag says another folder. Files are
    never overwritten and never deleted; a clash is skipped and reported.
  * Each song is one transaction. The file is hard-linked to the new place
    first, the database is updated, and only then is the old name removed.
    If the database update fails, the new link is removed and nothing changed.
  * songs.file_path must still equal the value in the report, or the song is
    skipped (the library changed since the report).
  * Every applied move is written to a manifest (JSON lines) so --rollback
    can put everything back. Old, now-empty folders are left in place.
  * Covers only fill albums whose cover_path is empty, via extract_artwork.
  * --limit caps how many songs are touched in one run.

Examples (on the server):
  python3 -m audio_pipeline.scripts.backfill_apply --report r.csv --manifest m.jsonl
  python3 -m audio_pipeline.scripts.backfill_apply --report r.csv --manifest m.jsonl --apply --limit 20
  python3 -m audio_pipeline.scripts.backfill_apply --rollback m.jsonl --apply
"""

import argparse
import csv
import json
import os
import sys
from pathlib import Path

from audio_pipeline.scripts.db import get_connection
from audio_pipeline.scripts.extract_artwork import process_album
from audio_pipeline.scripts.register_songs import get_or_create_album
from audio_pipeline.scripts.store_audio import MUSIC_ROOT, safe_name


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--report", help="CSV from backfill_report.py")
    parser.add_argument("--manifest", help="JSONL file to create (moves).")
    parser.add_argument("--rollback", help="Manifest to undo.")
    parser.add_argument("--apply", action="store_true",
                        help="Actually change things. Default is a dry run.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-covers", action="store_true")
    parser.add_argument("--no-moves", action="store_true")
    return parser.parse_args()


def plan_move(row, music_root):
    """Return (plan dict or None, skip reason or None) for a MISPLACED row."""
    src = Path(row["file_path"])
    album = safe_name(row.get("suggested_folder"))
    if not album:
        return None, "no suggested folder"
    root = Path(music_root).resolve()
    try:
        src_resolved = src.resolve()
    except OSError:
        return None, "cannot resolve source"
    if not src_resolved.is_relative_to(root):
        return None, "source outside music library"
    if src.suffix.lower() != ".mp3":
        return None, "not an mp3"
    if not src.is_file():
        return None, "source file missing"
    dest = root / album / src.name
    if dest == src_resolved:
        return None, "already in place"
    if dest.exists():
        return None, "destination already exists (never overwritten)"
    return {
        "song_id": int(row["song_id"]),
        "old_path": str(src),
        "new_path": str(dest),
        "album": row["suggested_folder"],
    }, None


def log(manifest, entry):
    manifest.write(json.dumps(entry) + "\n")
    manifest.flush()
    os.fsync(manifest.fileno())


def apply_move(connection, plan, manifest):
    src, dest = Path(plan["old_path"]), Path(plan["new_path"])
    cursor = connection.cursor()
    linked = False
    try:
        cursor.execute(
            "SELECT file_path, album_id FROM songs WHERE id = %s FOR UPDATE",
            (plan["song_id"],),
        )
        row = cursor.fetchone()
        if not row or row[0] != plan["old_path"]:
            connection.rollback()
            return "skipped: song changed since report"
        old_album_id = row[1]

        album_id = get_or_create_album(cursor, plan["album"])
        dest.parent.mkdir(parents=True, exist_ok=True)

        os.link(src, dest)          # fails if dest exists: never overwrites
        linked = True

        cursor.execute(
            "UPDATE songs SET file_path = %s, album_id = %s WHERE id = %s",
            (plan["new_path"], album_id, plan["song_id"]),
        )
        cursor.execute(
            "UPDATE import_items SET local_file_path = %s "
            "WHERE song_id = %s AND local_file_path = %s",
            (plan["new_path"], plan["song_id"], plan["old_path"]),
        )
        log(manifest, {**plan, "old_album_id": old_album_id,
                       "new_album_id": album_id, "state": "applying"})
        connection.commit()
        src.unlink()                # old name removed only after commit
        log(manifest, {**plan, "state": "done"})
        return "moved"
    except Exception as error:
        connection.rollback()
        if linked and src.exists():
            dest.unlink(missing_ok=True)
        return f"failed: {error}"


def rollback_moves(connection, manifest_path, do_apply):
    entries = {}
    for line in Path(manifest_path).read_text().splitlines():
        entry = json.loads(line)
        entries.setdefault(entry["song_id"], {}).update(entry)
    done = [e for e in entries.values() if e.get("state") == "done"]
    results = []
    for entry in reversed(done):
        old, new = Path(entry["old_path"]), Path(entry["new_path"])
        if not new.is_file() or old.exists():
            results.append((entry["song_id"], "skipped: files not in expected state"))
            continue
        if not do_apply:
            results.append((entry["song_id"], "would restore"))
            continue
        cursor = connection.cursor()
        try:
            os.link(new, old)
            cursor.execute(
                "UPDATE songs SET file_path = %s, album_id = %s "
                "WHERE id = %s AND file_path = %s",
                (entry["old_path"], entry["old_album_id"],
                 entry["song_id"], entry["new_path"]),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("song row not in expected state")
            cursor.execute(
                "UPDATE import_items SET local_file_path = %s "
                "WHERE song_id = %s AND local_file_path = %s",
                (entry["old_path"], entry["song_id"], entry["new_path"]),
            )
            connection.commit()
            new.unlink()
            results.append((entry["song_id"], "restored"))
        except Exception as error:
            connection.rollback()
            if old.exists() and new.exists():
                old.unlink(missing_ok=True)
            results.append((entry["song_id"], f"failed: {error}"))
    return results


def main():
    args = parse_arguments()

    if args.rollback:
        connection = get_connection()
        try:
            for song_id, result in rollback_moves(connection, args.rollback, args.apply):
                print(f"[song {song_id}] {result}")
        finally:
            connection.close()
        if not args.apply:
            print("Dry run: nothing changed. Add --apply to restore.")
        return 0

    if not args.report:
        raise SystemExit("--report is required (or use --rollback).")

    with open(args.report, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    print(f"Mode: {'APPLY' if args.apply else 'DRY RUN (nothing will change)'}")

    moves, covers = [], []
    skipped = 0
    if not args.no_moves:
        for row in rows:
            if row["finding"] != "MISPLACED":
                continue
            plan, reason = plan_move(row, MUSIC_ROOT)
            if plan is None:
                skipped += 1
                print(f"[song {row['song_id']}] SKIP: {reason}")
            else:
                moves.append(plan)
    if not args.no_covers:
        covers = [r for r in rows if r["finding"] == "COVER_AVAILABLE"]

    if args.limit:
        moves = moves[: args.limit]
        covers = covers[: args.limit]

    for plan in moves:
        print(f"[song {plan['song_id']}] MOVE {plan['old_path']} -> {plan['new_path']}")
    for row in covers:
        print(f"[album {row['db_album_id']}] COVER from {row['file_path']}")
    print(f"Planned: moves={len(moves)}, covers={len(covers)}, skipped={skipped}")

    if not args.apply:
        print("Dry run complete. Review, then re-run with --apply (and --limit).")
        return 0

    if moves and not args.manifest:
        raise SystemExit("--manifest is required with --apply.")

    moved = failed = 0
    if moves:
        connection = get_connection()
        try:
            with open(args.manifest, "x", encoding="utf-8") as manifest:
                for plan in moves:
                    result = apply_move(connection, plan, manifest)
                    print(f"[song {plan['song_id']}] {result}")
                    moved += result == "moved"
                    failed += result.startswith("failed")
        finally:
            connection.close()

    set_covers = 0
    for row in covers:
        result = process_album(int(row["db_album_id"]), row["file_path"])
        print(f"[album {row['db_album_id']}] {result}")
        set_covers += result == "cover set"

    print(f"Applied: moved={moved}, failed={failed}, covers set={set_covers}")
    print("Empty old folders were left in place. Undo moves with --rollback.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
