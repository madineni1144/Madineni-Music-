"""Move the previous runs' ARCHIVE files to the Drive trash, before a new run.

DRY RUN BY DEFAULT: nothing in Drive changes unless --authorize-drive-moves
is given (the DAG passes it only when MUSICAPP_ARCHIVE_TRASH_AUTHORIZED=1).

Safety rules:
  * Files go to the Drive TRASH, never permanent deletion; Drive keeps them
    for 30 days, so they can be restored.
  * Only files directly in the ARCHIVE folder are considered; sub-folders are
    never touched, and nothing outside ARCHIVE is touched.
  * A file is trashed only if the database proves a copy is on the server:
    a published, playback-validated song, or a verified duplicate of one.
    Anything else is kept and listed. --include-unverified overrides this.
  * The database is opened read-only.
"""

import argparse
import os

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from audio_pipeline.scripts.archive_drive import (
    ARCHIVE_FOLDER_ID,
    SCOPES,
    TOKEN_FILE,
    trash_file,
)
from audio_pipeline.scripts.db import get_connection
from audio_pipeline.scripts.drive_policy import archive_trash_plan


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize-drive-moves", action="store_true",
                        help="Actually trash files. Default is a dry run.")
    parser.add_argument("--include-unverified", action="store_true",
                        help="Also trash files with no verified server copy.")
    return parser.parse_args()


def list_archive_files(drive):
    files, token = [], None
    while True:
        response = drive.files().list(
            q=f"'{ARCHIVE_FOLDER_ID}' in parents and trashed = false",
            fields="nextPageToken, files(id,name,mimeType)",
            pageSize=200,
            pageToken=token,
        ).execute()
        files.extend(response.get("files", []))
        token = response.get("nextPageToken")
        if not token:
            return files


def get_verified_ids(drive_ids):
    if not drive_ids:
        return set()
    connection = get_connection()
    try:
        connection.set_session(readonly=True)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT DISTINCT drive_file_id FROM import_items
                WHERE drive_file_id = ANY(%s)
                  AND (
                        (song_id IS NOT NULL AND playback_validated IS TRUE)
                     OR status = 'duplicate'
                  )
                """,
                (list(drive_ids),),
            )
            return {row[0] for row in cursor.fetchall()}
    finally:
        connection.close()


def trash_old_archive(drive, files, verified_ids, authorized, include_unverified):
    to_trash, kept = archive_trash_plan(files, verified_ids, include_unverified)
    counts = {"trashed": 0, "dry_run": 0, "kept": len(kept), "errors": 0}

    for item, reason in kept:
        print(f"KEEP {item['name']}: {reason}")

    for item in to_trash:
        if not authorized:
            counts["dry_run"] += 1
            print(f"DRY RUN: would trash {item['name']}")
            continue
        try:
            result = trash_file(drive, item["id"])
            if not result.get("trashed"):
                raise RuntimeError("Drive trash not confirmed")
            counts["trashed"] += 1
            print(f"TRASHED {item['name']}")
        except Exception as error:
            counts["errors"] += 1
            print(f"ERROR (file left in place) {item['name']}: {error}")

    return counts


def main():
    args = parse_arguments()
    mode = "AUTHORIZED" if args.authorize_drive_moves else "DRY RUN"
    print("=" * 72)
    print(f"TRASH PREVIOUS ARCHIVE ({mode})")
    print("=" * 72)

    credentials = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    drive = build("drive", "v3", credentials=credentials)

    files = list_archive_files(drive)
    print(f"Files in ARCHIVE: {len(files)}")

    verified = get_verified_ids({f["id"] for f in files})
    counts = trash_old_archive(
        drive, files, verified,
        args.authorize_drive_moves, args.include_unverified,
    )

    for key, value in counts.items():
        print(f"{key:10} {value}")

    if counts["errors"]:
        raise RuntimeError(
            f"{counts['errors']} file(s) could not be trashed and were left in place."
        )


if __name__ == "__main__":
    main()
