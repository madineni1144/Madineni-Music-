"""Trash counts in the Excel summary, email text and DAG plumbing."""

import re

import pytest

openpyxl = pytest.importorskip("openpyxl")

from audio_pipeline.scripts import generate_report  # noqa: E402


def summary_pairs(drive_counts):
    workbook = openpyxl.Workbook()
    generate_report.create_summary_sheet(
        workbook, [], "2026-12-09T00:00:00", job=None, drive_counts=drive_counts)
    sheet = workbook["Summary"]
    return {k: v for k, v in sheet.iter_rows(max_col=2, values_only=True) if k}


def test_summary_shows_trash_counts_when_provided():
    pairs = summary_pairs({"duplicates_trashed": 3, "archive_trashed": 12})
    assert pairs["Duplicates Moved to Drive Trash"] == 3
    assert pairs["Previous Archive Files Trashed"] == 12


def test_zero_is_shown_as_zero():
    pairs = summary_pairs({"duplicates_trashed": 0, "archive_trashed": 0})
    assert pairs["Duplicates Moved to Drive Trash"] == 0


def test_rows_absent_when_not_provided():
    for drive_counts in (None, {"duplicates_trashed": None, "archive_trashed": None}):
        pairs = summary_pairs(drive_counts)
        assert "Duplicates Moved to Drive Trash" not in pairs
        assert pairs["Duplicates"] == 0          # existing rows unchanged


def load_dag_helper():
    source = open("airflow/dags/music_trending_import.py").read()
    start = source.index("def count_from_output")
    end = source.index("PIPELINE_STAGES = [")
    namespace = {"re": re}
    exec(source[start:end], namespace)
    return namespace["count_from_output"]


def test_count_from_output_parses_summary_lines():
    count = load_dag_helper()
    assert count("x\nduplicates      4\nerrors          0\n", "duplicates") == 4
    assert count("trashed     0\nkept       2", "trashed") == 0
    assert count("no counts here", "trashed") is None
    assert count(None, "trashed") is None


def test_dag_passes_counts_to_report_and_returns_them():
    source = open("airflow/dags/music_trending_import.py").read()
    assert '"--duplicates-trashed"' in source and '"--archive-trashed"' in source
    assert 'return count_from_output(output, "trashed")' in source
    assert 'return count_from_output(output, "duplicates")' in source


def test_email_lists_trash_counts_with_fallback():
    source = open("audio_pipeline/scripts/send_email_summary.py").read()
    assert "Duplicates in Drive Trash" in source
    assert '"Previous Archive Files Trashed", "n/a"' in source
