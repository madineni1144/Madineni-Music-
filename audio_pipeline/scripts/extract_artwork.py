"""Extract embedded cover art for newly imported albums.

For each album touched by an import job whose cover_path is empty, read the
cover embedded in the song file, save a full cover and a small thumbnail under
the covers directory, and set albums.cover_path.

Safety rules:
  * Only albums with an empty cover_path are changed; existing covers and
    existing files are never overwritten.
  * No network or external artwork lookup.
  * A song with no usable embedded art is skipped, never a pipeline failure.
"""

import argparse
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

from audio_pipeline.scripts.db import get_connection, get_import_job

COVERS_DIR = Path(
    os.getenv("MUSICAPP_COVERS_DIR", "/opt/musicapp/covers")
)
COVERS_URL_PREFIX = "/covers"
ALBUM_SUBDIR = "albums"
FULL_MAX_PX = 1000
THUMB_MAX_PX = 300


def parse_arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job-id", type=int, required=True)
    return parser.parse_args()


def cover_names(album_id):
    return f"{int(album_id)}.jpg", f"{int(album_id)}_thumb.jpg"


def cover_url(album_id):
    full, _ = cover_names(album_id)
    return f"{COVERS_URL_PREFIX}/{ALBUM_SUBDIR}/{full}"


def extract_embedded_art(song_path, output_path):
    """Write the first embedded picture to output_path. Return True if found."""
    result = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-i", str(song_path),
            "-an", "-map", "0:v:0", "-frames:v", "1",
            "-f", "image2", "-c:v", "mjpeg",
            str(output_path),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    return (
        result.returncode == 0
        and Path(output_path).is_file()
        and Path(output_path).stat().st_size > 0
    )


def write_cover_files(raw_path, full_path, thumb_path):
    """Create resized full cover and thumbnail JPEGs atomically."""
    from PIL import Image

    with Image.open(raw_path) as image:
        image.load()
        image = image.convert("RGB")

        for target, limit in (
            (Path(full_path), FULL_MAX_PX),
            (Path(thumb_path), THUMB_MAX_PX),
        ):
            resized = image.copy()
            resized.thumbnail((limit, limit))
            temporary = target.with_name(
                f".{target.name}.{uuid.uuid4().hex}.part"
            )
            try:
                resized.save(temporary, "JPEG", quality=88, optimize=True)
                # Exclusive create: never replace an existing file.
                os.link(temporary, target)
            except FileExistsError:
                pass
            finally:
                temporary.unlink(missing_ok=True)


def get_albums(job_id):
    """One row per album in this job: (album_id, song file_path)."""
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT DISTINCT ON (a.id) a.id, s.file_path
                FROM import_items i
                JOIN songs s  ON s.id = i.song_id
                JOIN albums a ON a.id = s.album_id
                WHERE i.job_id = %s
                  AND i.status IN ('validated', 'warning')
                  AND (a.cover_path IS NULL OR a.cover_path = '')
                ORDER BY a.id, s.id
                """,
                (job_id,),
            )
            return cursor.fetchall()
    finally:
        connection.close()


def set_cover(album_id, url):
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE albums SET cover_path = %s
                WHERE id = %s
                  AND (cover_path IS NULL OR cover_path = '')
                """,
                (url, album_id),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def process_album(album_id, song_path):
    folder = COVERS_DIR / ALBUM_SUBDIR
    full_name, thumb_name = cover_names(album_id)
    full_path = folder / full_name
    thumb_path = folder / thumb_name

    if not Path(song_path).is_file():
        return "skipped: song file missing"

    folder.mkdir(parents=True, exist_ok=True)

    if not (full_path.is_file() and thumb_path.is_file()):
        with tempfile.TemporaryDirectory() as workdir:
            raw = Path(workdir) / "embedded.jpg"
            if not extract_embedded_art(song_path, raw):
                return "skipped: no embedded art"
            try:
                write_cover_files(raw, full_path, thumb_path)
            except Exception as error:
                return f"skipped: unreadable art ({error})"

    set_cover(album_id, cover_url(album_id))
    return "cover set"


def main():
    args = parse_arguments()

    if get_import_job(args.job_id) is None:
        raise RuntimeError(f"Import job {args.job_id} not found")

    albums = get_albums(args.job_id)
    print(f"Artwork job: {args.job_id}", flush=True)
    print(f"Albums without cover: {len(albums)}", flush=True)

    done = 0
    skipped = 0

    for album_id, song_path in albums:
        result = process_album(album_id, song_path)
        print(f"[album {album_id}] {result}", flush=True)
        if result == "cover set":
            done += 1
        else:
            skipped += 1

    print(
        f"Artwork complete: set={done}, skipped={skipped}",
        flush=True,
    )


if __name__ == "__main__":
    main()
