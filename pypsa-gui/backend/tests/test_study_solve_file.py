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
    return study_solve.write_file(
        tmp_path, record, {"network": _Net(body)}, lock=LOCK, io_lock=LOCK
    )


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
    assert study_solve.read_file(tmp_path, REC) == (
        None,
        "the saved study solve is another run's",
    )
    path, why = study_solve.read_file(tmp_path, other)
    assert why is None and path.read_bytes() == b"second"


def test_read_fails_closed_in_words(tmp_path, unedited):
    assert study_solve.read_file(tmp_path, REC) == (
        None,
        "the study's solve is not saved beside the project",
    )
    _write(tmp_path)
    # The file without its stamp, and the stamp without its file.
    stamp = (tmp_path / study_solve.STAMP_FILE).read_text()
    (tmp_path / study_solve.STAMP_FILE).unlink()
    assert (
        study_solve.read_file(tmp_path, REC)[1]
        == "the study's solve is not saved beside the project"
    )
    (tmp_path / study_solve.STAMP_FILE).write_text(stamp)
    (tmp_path / study_solve.FILE).rename(tmp_path / "moved.nc")
    assert (
        study_solve.read_file(tmp_path, REC)[1]
        == "the study's solve is not saved beside the project"
    )
    (tmp_path / "moved.nc").rename(tmp_path / study_solve.FILE)
    assert study_solve.read_file(tmp_path, REC)[1] is None
    # Another run, no run, a changed file, an unreadable stamp.
    assert (
        study_solve.read_file(tmp_path, {"started_at": 1.0})[1]
        == "the saved study solve is another run's"
    )
    assert (
        study_solve.read_file(tmp_path, None)[1]
        == "the saved study solve is another run's"
    )
    # A stamp naming no run never matches a record with no run id either.
    good = (tmp_path / study_solve.STAMP_FILE).read_text()
    (tmp_path / study_solve.STAMP_FILE).write_text(
        json.dumps({"sha256": json.loads(good)["sha256"]})
    )
    assert (
        study_solve.read_file(tmp_path, {})[1]
        == "the saved study solve is another run's"
    )
    (tmp_path / study_solve.STAMP_FILE).write_text(good)
    (tmp_path / study_solve.FILE).write_bytes(b"tampered")
    assert (
        study_solve.read_file(tmp_path, REC)[1]
        == "the saved study solve does not match its stamp"
    )
    (tmp_path / study_solve.STAMP_FILE).write_text("{not json")
    assert (
        study_solve.read_file(tmp_path, REC)[1]
        == "the study's solve stamp cannot be read"
    )


def test_a_failed_save_is_named_before_any_file_is_read(tmp_path, unedited):
    _write(tmp_path)
    rec = {**REC, "solve_file_error": "disk full"}
    assert study_solve.read_file(tmp_path, rec) == (
        None,
        "the study's solve could not be saved: disk full",
    )


# ── the campus readers (`campus_electrical_service`): which network the grid checks read ──


@pytest.fixture
def campus(tmp_path, monkeypatch, unedited):
    from types import SimpleNamespace

    from services import campus_electrical_service as ces

    monkeypatch.setattr(ces.project_registry, "project_dir", lambda project: tmp_path)
    state = {"record": None}
    monkeypatch.setattr(ces, "_active_study_record", lambda project: state["record"])
    (tmp_path / ces.NETWORK_FILE).write_bytes(b"unsolved")
    return ces, SimpleNamespace(name="P"), state


def test_campus_reads_the_project_network_unless_the_study_run_is_served(
    tmp_path, campus
):
    from fastapi import HTTPException

    ces, project, state = campus
    assert ces.solved_network(project) is None and ces.network_source(project) == "live"
    state["record"] = REC
    # Served but not saved: fails closed in words, never the unsolved network.
    with pytest.raises(HTTPException) as e:
        ces.solved_network(project)
    assert e.value.status_code == 422
    assert e.value.detail == (
        "the grid checks read the study's solve, but the study's solve is not saved "
        "beside the project; run the study again, or run the solve"
    )
    _write(tmp_path)
    assert ces.solved_network(project) == tmp_path / study_solve.FILE
    assert ces.network_source(project) == "study:1700000000.5"
    state["record"] = {"status": "done"}
    assert ces.network_source(project) == "study"


def test_a_campus_job_reads_the_run_its_request_chose(tmp_path, campus):
    from fastapi import HTTPException

    ces, project, _ = campus
    assert ces._job_network(project, None) == tmp_path / ces.NETWORK_FILE
    _write(tmp_path)
    assert (
        ces._job_network(project, "study:1700000000.5") == tmp_path / study_solve.FILE
    )
    for chosen, why in (
        ("study:1.0", "is another run's"),
        ("study:x", "is another run's"),
    ):
        with pytest.raises(HTTPException) as e:
            ces._job_network(project, chosen)
        assert e.value.status_code == 422 and why in e.value.detail
    (tmp_path / ces.NETWORK_FILE).unlink()
    with pytest.raises(HTTPException) as e:
        ces._job_network(project, None)
    assert e.value.status_code == 422 and "no saved network yet" in e.value.detail


def test_the_study_record_is_read_only_for_the_active_project_and_a_study_run(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    import routers.results as results
    from services import campus_electrical_service as ces
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(ces.project_registry, "project_dir", lambda project: tmp_path)
    ctx = SimpleNamespace(storage_dir=str(tmp_path), solver_state={"eh_study": REC})
    monkeypatch.setattr(PyPSAService, "get_active_context", staticmethod(lambda: ctx))
    run = {"value": SimpleNamespace(source="study")}
    monkeypatch.setattr(results, "_results_run", lambda: run["value"])
    project = SimpleNamespace(name="P")
    assert ces._active_study_record(project) == REC
    for source in ("live", None):
        run["value"] = None if source is None else SimpleNamespace(source=source)
        assert ces._active_study_record(project) is None
    run["value"] = SimpleNamespace(source="study")
    ctx.storage_dir = str(tmp_path / "another")
    assert ces._active_study_record(project) is None
    ctx.storage_dir = None
    assert ces._active_study_record(project) is None


def test_the_campus_network_is_the_study_solve_while_served(tmp_path, campus):
    ces, project, state = campus
    assert ces._network(project) == tmp_path / ces.NETWORK_FILE
    state["record"] = REC
    _write(tmp_path)
    assert ces._network(project) == tmp_path / study_solve.FILE
