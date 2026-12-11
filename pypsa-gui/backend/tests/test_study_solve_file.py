# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""The study's solve file beside the project (DC coherence 04, DC-STUDY-RUN-1), without a study run:
`run_id`, `write_file` (only while nothing was edited since the study) and `read_file` (only the run
its stamp names, only while the file matches the stamp). The end-to-end path is in
`test_dc_one_run_feeds_checks.py`."""

from __future__ import annotations

import contextlib
import json

import pytest

from services import study_solve, study_state


class _Net:
    def __init__(self, body: bytes = b"solved"):
        self.body = body

    def export_to_netcdf(self, path: str) -> None:
        with open(path, "wb") as f:
            f.write(self.body)


REC = {"started_at": 1700000000.5, "status": "done"}
LOCK = contextlib.nullcontext()


@pytest.fixture
def unedited(monkeypatch):
    seen = []

    def edited_since(record):
        seen.append(record)
        return False

    monkeypatch.setattr(study_state, "edited_since", edited_since)
    return seen


def _write(tmp_path, record=REC, body=b"solved"):
    return study_solve.write_file(tmp_path, record, {"network": _Net(body)}, lock=LOCK, io_lock=LOCK)


def test_run_id_is_the_start_stamp_and_none_without_one():
    assert study_solve.run_id({"started_at": 12.5}) == "study:12.5"
    assert study_solve.run_id({"started_at": 3}) == "study:3"
    assert study_solve.run_id({"started_at": "12"}) is None
    assert study_solve.run_id({}) is None
    assert study_solve.run_id(None) is None


def test_written_file_is_read_back_for_its_own_run(tmp_path, unedited):
    assert _write(tmp_path) == "written"
    # Read as the finished run it is about to be.
    assert unedited[-1]["status"] == "done"
    stamp = json.loads((tmp_path / study_solve.STAMP_FILE).read_text())
    assert stamp["run_id"] == "study:1700000000.5"
    path, why = study_solve.read_file(tmp_path, REC)
    assert why is None and path == tmp_path / study_solve.FILE
    assert path.read_bytes() == b"solved"


@pytest.mark.parametrize("answer", [True, None])
def test_nothing_is_written_once_edited_or_unknown(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(study_state, "edited_since", lambda record: answer)
    assert _write(tmp_path) == "edited_since_study"
    assert not (tmp_path / study_solve.FILE).exists()
    assert not (tmp_path / study_solve.STAMP_FILE).exists()


def test_no_run_id_writes_nothing(tmp_path, unedited):
    assert _write(tmp_path, record={"status": "done"}) == "no_run_id"
    assert not (tmp_path / study_solve.FILE).exists()


def test_a_rewrite_replaces_the_stamp(tmp_path, unedited):
    _write(tmp_path)
    other = {"started_at": 1700000099.0, "status": "done"}
    assert _write(tmp_path, record=other, body=b"second") == "written"
    assert study_solve.read_file(tmp_path, REC) == (None, "the saved study solve is another run's")
    path, why = study_solve.read_file(tmp_path, other)
    assert why is None and path.read_bytes() == b"second"


def test_read_fails_closed_in_words(tmp_path, unedited):
    assert study_solve.read_file(tmp_path, REC) == (None, "the study's solve is not saved beside the project")
    _write(tmp_path)
    # The file without its stamp, and the stamp without its file.
    stamp = (tmp_path / study_solve.STAMP_FILE).read_text()
    (tmp_path / study_solve.STAMP_FILE).unlink()
    assert study_solve.read_file(tmp_path, REC)[1] == "the study's solve is not saved beside the project"
    (tmp_path / study_solve.STAMP_FILE).write_text(stamp)
    (tmp_path / study_solve.FILE).rename(tmp_path / "moved.nc")
    assert study_solve.read_file(tmp_path, REC)[1] == "the study's solve is not saved beside the project"
    (tmp_path / "moved.nc").rename(tmp_path / study_solve.FILE)
    assert study_solve.read_file(tmp_path, REC)[1] is None
    # Another run, no run, a changed file, an unreadable stamp.
    assert study_solve.read_file(tmp_path, {"started_at": 1.0})[1] == "the saved study solve is another run's"
    assert study_solve.read_file(tmp_path, None)[1] == "the saved study solve is another run's"
    (tmp_path / study_solve.FILE).write_bytes(b"tampered")
    assert study_solve.read_file(tmp_path, REC)[1] == "the saved study solve does not match its stamp"
    (tmp_path / study_solve.STAMP_FILE).write_text("{not json")
    assert study_solve.read_file(tmp_path, REC)[1] == "the study's solve stamp cannot be read"


def test_a_failed_save_is_named_before_any_file_is_read(tmp_path, unedited):
    _write(tmp_path)
    rec = {**REC, "solve_file_error": "disk full"}
    assert study_solve.read_file(tmp_path, rec) == (None, "the study's solve could not be saved: disk full")
