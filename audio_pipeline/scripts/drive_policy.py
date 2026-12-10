"""Pure decision logic for Google Drive routing.

Safety invariants (enforced here and covered by tests):
- A file is moved to FAILED only for verified INVALID_MEDIA that was
  never published. Infrastructure problems never route to FAILED.
- A published song (song_id set) is never moved to FAILED.
- Moves are idempotent and finish a half-completed move.
- A verified duplicate is moved to the Drive TRASH (recoverable for 30 days),
  not archived. Only files that are still in INCOMING are trashed.
- Before a run starts, files in ARCHIVE are trashed only when the database
  proves a copy exists on the server (published and playback-validated song,
  or a verified duplicate of one). Anything else is kept and reported.
"""

from audio_pipeline.scripts.errors import ErrorCategory

KEEP = "KEEP"
ARCHIVE = "ARCHIVE"
TRASH_DUPLICATE = "TRASH_DUPLICATE"
FAILED = "FAILED"


def route_for_item(item):
    """Return the routing action for an import item dict.

    item keys: status, playback_validated, song_id, error_category.
    """
    status = item["status"]
    category = item.get("error_category")

    if status in ("validated", "warning"):
        if item.get("playback_validated") is True:
            return ARCHIVE
        return KEEP

    if status == "duplicate":
        return TRASH_DUPLICATE

    if (
        status == "failed"
        and category == ErrorCategory.INVALID_MEDIA.value
        and item.get("song_id") is None
    ):
        return FAILED

    # retry_pending, manual_review, pending, failed without verified
    # INVALID_MEDIA, or anything unknown: leave the file where it is.
    return KEEP


MOVE = "MOVE"
FINISH_REMOVE = "FINISH_REMOVE"
ALREADY_DONE = "ALREADY_DONE"
SKIP = "SKIP"


def plan_move(parents, incoming_id, destination_id, trashed=False):
    """Decide the next Drive step from the file's current parents.

    Handles a partially applied earlier move (file has both parents).
    """
    if trashed:
        return SKIP

    parents = set(parents or [])

    if destination_id in parents and incoming_id in parents:
        return FINISH_REMOVE

    if destination_id in parents:
        return ALREADY_DONE

    if incoming_id in parents:
        return MOVE

    # Somewhere else entirely; do not touch.
    return SKIP


TRASH = "TRASH"


def plan_trash(parents, incoming_id, trashed=False):
    """Next step for a verified duplicate: TRASH, ALREADY_DONE or SKIP."""
    if trashed:
        return ALREADY_DONE

    if incoming_id in set(parents or []):
        return TRASH

    # Not in INCOMING any more: do not touch it.
    return SKIP


def archive_trash_plan(files, verified_ids, include_unverified=False):
    """Split ARCHIVE folder files into (to_trash, kept).

    files: dicts with id, name, mimeType. Sub-folders are never trashed.
    verified_ids: Drive ids the database proves are safely on the server.
    """
    to_trash, kept = [], []

    for item in files:
        if item.get("mimeType") == "application/vnd.google-apps.folder":
            kept.append((item, "folder"))
        elif item["id"] in verified_ids or include_unverified:
            to_trash.append(item)
        else:
            kept.append((item, "no verified copy on the server"))

    return to_trash, kept
