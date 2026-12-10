"""Trash policy tests: synthetic data, fake Drive, no network."""

import pytest

from audio_pipeline.scripts import archive_drive, drive_policy, trash_archive

FOLDER = "application/vnd.google-apps.folder"


def test_verified_duplicate_routes_to_trash_not_archive():
    action = drive_policy.route_for_item({"status": "duplicate"})
    assert action == drive_policy.TRASH_DUPLICATE
    assert archive_drive.determine_destination({"status": "duplicate"}) == (
        None, drive_policy.KEEP)


def test_plan_trash_only_from_incoming():
    inc = "INC"
    assert drive_policy.plan_trash(["INC"], inc) == drive_policy.TRASH
    assert drive_policy.plan_trash(["INC"], inc, trashed=True) == drive_policy.ALREADY_DONE
    assert drive_policy.plan_trash(["OTHER"], inc) == drive_policy.SKIP
    assert drive_policy.plan_trash([], inc) == drive_policy.SKIP


def test_archive_plan_trashes_only_verified_and_never_folders():
    files = [
        {"id": "a", "name": "a.mp3", "mimeType": "audio/mpeg"},
        {"id": "b", "name": "b.mp3", "mimeType": "audio/mpeg"},
        {"id": "f", "name": "sub", "mimeType": FOLDER},
    ]
    trash, kept = drive_policy.archive_trash_plan(files, {"a", "f"})
    assert [f["id"] for f in trash] == ["a"]
    assert {f["id"] for f, _ in kept} == {"b", "f"}

    trash, kept = drive_policy.archive_trash_plan(files, set(), include_unverified=True)
    assert [f["id"] for f in trash] == ["a", "b"]          # folder still kept
    assert [f["id"] for f, _ in kept] == ["f"]


class FakeDrive:
    def __init__(self, parents, trashed=False, confirm=True):
        self.file = {"id": "x", "name": "x.mp3", "parents": parents, "trashed": trashed}
        self.updates, self.confirm = [], confirm

    def files(self):
        return self

    def get(self, **kw):
        return self._run(lambda: self.file)

    def update(self, **kw):
        self.updates.append(kw)
        return self._run(lambda: {"id": "x", "trashed": self.confirm})

    @staticmethod
    def _run(fn):
        class R:
            def execute(self_inner):
                return fn()
        return R()


def counts():
    return {"duplicates": 0, "skipped": 0, "already": 0, "dry_run": 0, "errors": 0}


ITEM = {"drive_file_id": "x"}


def test_duplicate_dry_run_changes_nothing():
    drive, c = FakeDrive([archive_drive.INCOMING_FOLDER_ID]), counts()
    archive_drive.trash_duplicate(drive, ITEM, False, c)
    assert drive.updates == [] and c["dry_run"] == 1


def test_duplicate_authorized_trashes_with_trashed_flag_only():
    drive, c = FakeDrive([archive_drive.INCOMING_FOLDER_ID]), counts()
    archive_drive.trash_duplicate(drive, ITEM, True, c)
    assert drive.updates[0]["body"] == {"trashed": True}
    assert "removeParents" not in drive.updates[0] and c["duplicates"] == 1


def test_duplicate_not_in_incoming_is_left_alone():
    drive, c = FakeDrive(["SOMEWHERE"]), counts()
    archive_drive.trash_duplicate(drive, ITEM, True, c)
    assert drive.updates == [] and c["skipped"] == 1


def test_unconfirmed_trash_raises():
    drive = FakeDrive([archive_drive.INCOMING_FOLDER_ID], confirm=False)
    with pytest.raises(RuntimeError):
        archive_drive.trash_duplicate(drive, ITEM, True, counts())


def test_pre_run_trash_dry_run_and_authorized():
    files = [{"id": "a", "name": "a.mp3", "mimeType": "audio/mpeg"},
             {"id": "b", "name": "b.mp3", "mimeType": "audio/mpeg"}]
    drive = FakeDrive([])
    c = trash_archive.trash_old_archive(drive, files, {"a"}, False, False)
    assert drive.updates == [] and c["dry_run"] == 1 and c["kept"] == 1
    c = trash_archive.trash_old_archive(drive, files, {"a"}, True, False)
    assert c["trashed"] == 1 and c["kept"] == 1
    assert drive.updates[0]["fileId"] == "a"


def test_no_permanent_delete_anywhere():
    import inspect
    for module in (trash_archive, archive_drive, drive_policy):
        source = inspect.getsource(module)
        assert ".delete(" not in source and "emptyTrash" not in source


def test_dag_trashes_archive_before_download():
    source = open("airflow/dags/music_trending_import.py").read()
    assert "trash_archive_task >> download_task" in source
    assert 'MUSICAPP_ARCHIVE_TRASH_AUTHORIZED") == "1"' in source
