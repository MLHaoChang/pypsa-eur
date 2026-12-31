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


def _held(record, network) -> dict:
    """The held solve as `study_solve.keep` stores it for ``record``'s run."""
    return {"run_id": study_solve.run_id(record), "network": network}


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
        tmp_path, record, _held(record, _Net(body)), lock=LOCK, io_lock=LOCK
    )


def test_run_id_is_the_start_stamp_and_none_without_one():
    assert study_solve.run_id({"started_at": 12.5}) == "study:12.5"
    assert study_solve.run_id({"started_at": 3}) == "study:3"
    assert study_solve.run_id({"started_at": "12"}) is None
    assert study_solve.run_id({}) is None
    assert study_solve.run_id(None) is None


def test_written_file_is_read_back_for_its_own_run(tmp_path, unedited):
    # The worker writes before it marks its record done: the check reads it as the finished run
    # it is about to be (`edited_since` answers None for a running record).
    running = {**REC, "status": "running"}
    assert _write(tmp_path, record=running) == "written"
    assert unedited[-1] == {**REC, "status": "done"} and running["status"] == "running"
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
    # Only the study's run: the project's own solve, a stale run's solve-time copy, or none is not.
    for source in ("live", "snapshot", None):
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


# ── GK B (92): fail closed on an unreadable entry, the write's locks and atomicity ──

UNREADABLE = "the saved study solve cannot be read"


def test_an_unreadable_entry_reads_unreadable_never_absent(
    tmp_path, unedited, monkeypatch
):
    """Blocker 1: only a missing entry is "not saved". A directory in the file's place, an entry
    that cannot be stat'ed or opened (PermissionError, any other OSError) is "cannot be read", and
    `read_file` never raises."""
    import os

    _write(tmp_path)
    nc, stamp = tmp_path / study_solve.FILE, tmp_path / study_solve.STAMP_FILE
    body, text = nc.read_bytes(), stamp.read_text()
    nc.unlink()
    nc.mkdir()
    assert study_solve.read_file(tmp_path, REC) == (None, UNREADABLE)
    nc.rmdir()
    nc.write_bytes(body)
    stamp.unlink()
    stamp.mkdir()
    assert study_solve.read_file(tmp_path, REC) == (None, UNREADABLE)
    stamp.rmdir()
    stamp.write_text(text)
    assert study_solve.read_file(tmp_path, REC) == (nc, None)
    # A project path that is a file: NotADirectoryError is an OSError, not "absent".
    assert study_solve.read_file(nc, REC) == (None, UNREADABLE)
    # A stamp that is JSON but not an object.
    stamp.write_text("[]")
    assert study_solve.read_file(tmp_path, REC) == (
        None,
        "the study's solve stamp cannot be read",
    )
    stamp.write_text(text)

    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    # Refused on open (the sha256 read) and refused on stat.
    monkeypatch.setattr(study_solve, "open", denied, raising=False)
    assert study_solve.read_file(tmp_path, REC) == (None, UNREADABLE)
    monkeypatch.delattr(study_solve, "open")
    real_stat = os.stat

    def stat(path, *args, **kwargs):
        if str(path) == str(nc):
            raise PermissionError(13, "Permission denied")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat)
    assert study_solve.read_file(tmp_path, REC) == (None, UNREADABLE)


class _Torn(_Net):
    """A netcdf export killed partway: some bytes written, then the error."""

    def export_to_netcdf(self, path: str) -> None:
        with open(path, "wb") as f:
            f.write(b"par")
        raise OSError("disk full")


@pytest.mark.parametrize("fails", ["file", "stamp"])
def test_an_interrupted_write_leaves_nothing_a_reader_accepts(
    tmp_path, unedited, monkeypatch, fails
):
    """Blocker 3 (M5-M7): run A is saved; run B's write fails writing the file, or writing the stamp
    after the file. No reader accepts either run, no torn file or stamp is at its final path (the
    file keeps A's bytes or is B's whole file), and no `.tmp` is left."""
    import pathlib

    _write(tmp_path)
    nc, stamp = tmp_path / study_solve.FILE, tmp_path / study_solve.STAMP_FILE
    old = nc.read_bytes()
    run_b = {"started_at": 1700000099.0, "status": "done"}
    if fails == "file":
        net = _Torn()
    else:
        net = _Net(b"second")
        real = pathlib.Path.write_text

        def torn(self, data, *args, **kwargs):
            if self.name.startswith(study_solve.STAMP_FILE):
                real(self, data[: len(data) // 2], *args, **kwargs)
                raise OSError("disk full")
            return real(self, data, *args, **kwargs)

        monkeypatch.setattr(pathlib.Path, "write_text", torn)
    with pytest.raises(OSError, match="disk full"):
        study_solve.write_file(
            tmp_path, run_b, _held(run_b, net), lock=LOCK, io_lock=LOCK
        )
    for record in (REC, run_b):
        assert study_solve.read_file(tmp_path, record)[0] is None, record
    assert not stamp.exists()
    assert nc.read_bytes() == (old if fails == "file" else b"second")
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".tmp"] == []


def _held_elsewhere(lock) -> bool:
    """Whether another thread cannot take ``lock`` within a bounded wait (it is held)."""
    import threading

    got = []

    def probe():
        ok = lock.acquire(timeout=0.05)
        if ok:
            lock.release()
        got.append(ok)

    t = threading.Thread(target=probe)
    t.start()
    t.join(5)
    return not got[0]


def _real_locks():
    """The locks `eh_study_runner._save_study_solve` passes: the network lock the worker holds
    (`PyPSAService.get_lock()`, an RLock) and the netcdf I/O lock (a Lock)."""
    from services.pypsa_service import PyPSAService

    return {
        "lock": PyPSAService.get_lock(),
        "io_lock": PyPSAService.get_netcdf_io_lock(),
    }


def test_the_file_is_written_holding_both_real_locks(tmp_path, unedited):
    """Blocker 3 (M3, M4): while the file is written, another thread cannot take either lock."""
    locks = _real_locks()
    seen = []

    class _Probe(_Net):
        def export_to_netcdf(self, path: str) -> None:
            seen.append({k: _held_elsewhere(v) for k, v in locks.items()})
            super().export_to_netcdf(path)

    assert (
        study_solve.write_file(tmp_path, REC, _held(REC, _Probe()), **locks)
        == "written"
    )
    assert seen == [{"lock": True, "io_lock": True}]


@pytest.mark.parametrize("which", ["lock", "io_lock"])
def test_the_write_waits_for_a_concurrent_holder(tmp_path, unedited, which):
    """Blocker 3 (M3, M4): a writer meets a lock another thread holds: it writes nothing until
    that holder lets go, then writes."""
    import threading

    locks = _real_locks()
    held, release = threading.Event(), threading.Event()

    def holder():
        with locks[which]:
            held.set()
            release.wait(10)

    h = threading.Thread(target=holder)
    h.start()
    assert held.wait(5)
    out = []
    w = threading.Thread(
        target=lambda: out.append(
            study_solve.write_file(tmp_path, REC, _held(REC, _Net()), **locks)
        )
    )
    try:
        w.start()
        w.join(0.5)
        assert w.is_alive() and out == []
        assert not (tmp_path / study_solve.FILE).exists()
        assert not (tmp_path / study_solve.STAMP_FILE).exists()
    finally:
        release.set()
        w.join(10)
        h.join(10)
    assert out == ["written"]


def test_the_study_saves_its_solve_under_those_locks(tmp_path, monkeypatch):
    """`_save_study_solve` hands `write_file` the worker's network lock and the netcdf I/O lock."""
    import threading
    from types import SimpleNamespace

    from services.adequacy import eh_study_runner
    from services.pypsa_service import PyPSAService

    seen = {}

    def write_file(project_dir, record, held, *, lock, io_lock):
        seen.update(project_dir=project_dir, lock=lock, io_lock=io_lock)
        return "written"

    monkeypatch.setattr(study_solve, "write_file", write_file)
    network_lock = threading.RLock()
    record = dict(REC)
    eh_study_runner._save_study_solve(
        record,
        SimpleNamespace(storage_dir=str(tmp_path)),
        {study_solve.KEY: _held(REC, _Net())},
        network_lock,
    )
    assert seen == {
        "project_dir": str(tmp_path),
        "lock": network_lock,
        "io_lock": PyPSAService.get_netcdf_io_lock(),
    }
    assert record["solve_file"] == "written" and record["solve_file_error"] is None


# ── GK B (92) blocker 4: the campus readers' added lines ──


def test_the_campus_refuses_an_unreadable_study_file_by_name(tmp_path, campus):
    from fastapi import HTTPException

    ces, project, state = campus
    state["record"] = REC
    _write(tmp_path)
    (tmp_path / study_solve.FILE).unlink()
    (tmp_path / study_solve.FILE).mkdir()
    for read in (ces.solved_network, ces._network):
        with pytest.raises(HTTPException) as e:
            read(project)
        assert e.value.status_code == 422
        assert e.value.detail == (
            "the grid checks read the study's solve, but the saved study solve cannot be "
            "read; run the study again, or run the solve"
        )


def _campus_run(ces, d, network_file):
    """A finished campus run in ``d`` whose manifest digested ``network_file``."""
    import hashlib

    import yaml

    text = "a: 1\n"
    (d / "run").mkdir(parents=True, exist_ok=True)
    (d / ces.CAMPUS_FILE).write_text(text)
    campus_sha = hashlib.sha256(
        yaml.safe_dump(yaml.safe_load(text), sort_keys=False).encode()
    ).hexdigest()
    (d / "run" / ces.cs.CAMPUS_MANIFEST).write_text(
        json.dumps(
            {
                "campus_sha256": campus_sha,
                "network_sha256": hashlib.sha256(network_file.read_bytes()).hexdigest(),
            }
        )
    )


def test_stale_compares_the_run_the_campus_reads_and_never_500s(
    tmp_path, campus, monkeypatch
):
    """M16: `_stale` digests the network the campus reads now (the study's solve while served). M13:
    an unreadable study file reads stale, never current and never a 500."""
    ces, project, state = campus
    for name in ("_library_pins", "_background_pins", "_contingency_pins"):
        monkeypatch.setattr(ces, name, lambda *a: [])
    d = tmp_path / "campus"
    state["record"] = REC
    _write(tmp_path)
    _campus_run(ces, d, tmp_path / study_solve.FILE)
    assert ces._stale(project, d) is False
    _campus_run(ces, d, tmp_path / ces.NETWORK_FILE)
    assert ces._stale(project, d) is True
    # The run on the project's own network is current once the study's run is no longer served.
    state["record"] = None
    assert ces._stale(project, d) is False
    state["record"] = REC
    _campus_run(ces, d, tmp_path / study_solve.FILE)

    def denied(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(study_solve, "open", denied, raising=False)
    assert ces._stale(project, d) is True
    monkeypatch.delattr(study_solve, "open")
    (tmp_path / study_solve.FILE).unlink()
    (tmp_path / study_solve.FILE).mkdir()
    assert ces._stale(project, d) is True


def test_hub_cost_prices_the_run_the_campus_reads_and_says_why_not(
    tmp_path, campus, monkeypatch, caplog
):
    """M14: the hub cost reads the study's solve while it is served. Nit 6: a refusal is logged with
    its traceback and its reason is the refusal's words, not "422: ..."."""
    import logging

    import pypsa

    ces, project, state = campus
    loaded, priced, n = [], [], pypsa.Network()
    monkeypatch.setattr(pypsa, "Network", lambda path: loaded.append(path) or n)
    monkeypatch.setattr(
        ces, "hub_cost_of", lambda n, cfg: priced.append(n) or {"total": 1.0}
    )
    monkeypatch.setattr(ces, "_solver_config", lambda p: None)
    monkeypatch.setattr(ces, "_HUB_COST_CACHE", {})
    state["record"] = REC
    _write(tmp_path)
    assert ces.hub_cost(project) == ({"total": 1.0}, None)
    assert loaded == [str(tmp_path / study_solve.FILE)]
    assert [m is n for m in priced] == [True]
    (tmp_path / study_solve.FILE).unlink()
    (tmp_path / study_solve.FILE).mkdir()
    with caplog.at_level(logging.WARNING, logger=ces.logger.name):
        assert ces.hub_cost(project) == (
            None,
            "the grid checks read the study's solve, but the saved study solve cannot be read; "
            "run the study again, or run the solve",
        )
    assert [
        r.exc_info is not None for r in caplog.records if r.name == ces.logger.name
    ] == [True]


def test_a_queued_campus_run_carries_the_study_run_it_was_asked_on(
    tmp_path, campus, monkeypatch
):
    """M15: `enqueue_run` puts the study run's id on the job when the campus reads the study's solve,
    and nothing when it reads the project's network."""
    from types import SimpleNamespace

    from services import solve_queue as sq

    ces, project, state = campus
    d = tmp_path / "campus"
    d.mkdir()
    (d / ces.CAMPUS_FILE).write_text("a: 1\n")
    monkeypatch.setattr(ces, "require_capacity_expansion", lambda p: None)
    monkeypatch.setattr(ces, "campus_dir", lambda p: d)
    monkeypatch.setattr(ces, "profiles", lambda p: {})
    monkeypatch.setattr(ces, "_settings", lambda s, prof, p: dict(s))
    # The files here are stand-ins, not networks; test_saved_solve_gates.py covers the check.
    monkeypatch.setattr(ces, "checked_solve", lambda p, nc: None)
    monkeypatch.setattr(ces.project_registry, "registry_key", lambda p: "o:P")
    monkeypatch.setattr(ces.project_registry, "ensure_project_dir", lambda p: tmp_path)
    queued = []

    class _Queue:
        def enqueue_unique(self, name, **kw):
            queued.append(json.loads(kw["solver_config_json"]))
            return SimpleNamespace(id=len(queued)), True

        def get_job(self, job_id):
            return {"id": job_id}

    monkeypatch.setattr(sq, "solve_queue", _Queue())
    ces.enqueue_run(project, {"k": 1})
    assert queued[-1] == {"k": 1}
    state["record"] = REC
    _write(tmp_path)
    ces.enqueue_run(project, {"k": 1})
    assert queued[-1] == {"k": 1, ces._STUDY_SOLVE_KEY: "study:1700000000.5"}


# ── the real results selector: each event that ends the study's run ends the file's read ──


@pytest.fixture
def served(client, install_network, tmp_projects_dir, tmp_path, monkeypatch):
    """A finished, unedited study whose solve is held and saved beside the project, read through the
    real selector (`routers.results._results_run`): the campus reads the saved file."""
    from types import SimpleNamespace

    from services import campus_electrical_service as ces
    from services import dirty_state
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig
    from tests.test_results_workbook_views import _network
    from tests.test_study_solve_fallback import _unsolved

    solved = _network()
    install_network(_unsolved(solved), name="P")
    ctx = PyPSAService.get_active_context()
    d = tmp_path / "P"
    d.mkdir()
    monkeypatch.setattr(ctx, "storage_dir", str(d))
    monkeypatch.setattr(ces.project_registry, "project_dir", lambda project: d)
    record = {**REC, "network_revision": dirty_state.revision()}
    ctx.solver_state["eh_study"] = record
    study_solve.keep(ctx.solver_state, solved, SolverConfig(), {})
    (d / ces.NETWORK_FILE).write_bytes(b"unsolved")
    held = ctx.solver_state[study_solve.KEY]
    assert study_solve.write_file(d, record, held, **_real_locks()) == "written"
    project = SimpleNamespace(name="P")
    assert ces.solved_network(project) == d / study_solve.FILE
    assert ces.network_source(project) == "study:1700000000.5"
    return SimpleNamespace(ces=ces, project=project, ctx=ctx, dir=d, record=record)


def _edit(client, ctx):
    bus = client.get("/api/network/buses").json()[0]
    r = client.put(
        f"/api/network/buses/{bus['name']}",
        json={**bus, "x": float(bus.get("x") or 0.0) + 0.001},
    )
    assert r.status_code == 200, r.text


def _solver_config_edit(client, ctx):
    from services.solver_service import SolverConfig

    voll = client.get("/api/simulation/solver_config").json().get("voll")
    r = client.put(
        "/api/simulation/solver_config",
        json={"voll": float(voll or SolverConfig().voll) + 1.0},
    )
    assert r.status_code == 200, r.text


def _dispatch_solve(client, ctx):
    from tests.test_results_workbook_views import _network

    ctx.network = (
        _network()
    )  # the project's own solve: the live network now holds dispatch


@pytest.mark.parametrize(
    "event", [_edit, _solver_config_edit, _dispatch_solve], ids=lambda f: f.__name__
)
def test_each_event_ends_the_read_of_the_held_file(client, served, event):
    """Blocker 3: an edit, a solver-config edit (it bumps the revision under `solver_state_lock`,
    not under the lock `write_file` holds) and a dispatch solve each end the study's run in the
    selector, so the grid checks read the project's network again. The file is ignored, not
    deleted: it stays, and its stamp still names its run (a restore: the end-to-end test)."""
    ces, project, d = served.ces, served.project, served.dir
    revision = served.ctx.network_revision
    event(client, served.ctx)
    if event is not _dispatch_solve:
        assert served.ctx.network_revision > revision
    assert ces.solved_network(project) is None
    assert ces.network_source(project) == "live"
    assert ces._network(project) == d / ces.NETWORK_FILE
    assert study_solve.read_file(d, served.record) == (d / study_solve.FILE, None)


def test_the_case_on_the_study_run_builds_from_that_runs_results(
    client, served, monkeypatch
):
    """L8: the investment case on the study's run builds with the study's own result snapshots
    (`ResultsRun.result_df` of the study run) and records that run's id."""
    import routers.results as R
    from services.finance import investment_case_runner as icr

    seen = {}

    def build_case(n, cfg, **kw):
        seen.update(kw)
        return lambda: None

    def start(body, **kw):
        seen["start"] = kw
        return {"status": "running"}

    monkeypatch.setattr(R, "_ic_build_case", build_case)
    monkeypatch.setattr(icr, "start_investment_case", start)
    r = client.post("/api/results/investment_case", json={})
    assert r.status_code == 200, r.text
    result_df = seen["result_df"]
    assert result_df.__func__ is R.ResultsRun.result_df
    assert result_df.__self__.source == "study"
    assert (
        result_df.__self__.network
        is served.ctx.solver_state[study_solve.KEY]["network"]
    )
    assert seen["start"]["source"] == "study:1700000000.5"


def test_a_stamp_that_cannot_be_read_is_refused_by_name(tmp_path, campus, monkeypatch):
    """GK B (92) round 2: a stamp whose read raises (PermissionError) reads unreadable, and the
    campus gives it as the named 422, never a 500 and never "not saved"."""
    import pathlib

    from fastapi import HTTPException

    ces, project, state = campus
    _write(tmp_path)
    state["record"] = REC
    real = pathlib.Path.read_text

    def read_text(self, *a, **k):
        if self.name == study_solve.STAMP_FILE:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", read_text)
    assert study_solve.read_file(tmp_path, REC) == (
        None,
        "the study's solve stamp cannot be read",
    )
    with pytest.raises(HTTPException) as e:
        ces.solved_network(project)
    assert e.value.status_code == 422
    assert e.value.detail == (
        "the grid checks read the study's solve, but the study's solve stamp cannot be read; "
        "run the study again, or run the solve"
    )


def test_an_unreadable_stamp_wins_over_a_missing_file(tmp_path):
    """GK B (92) round 2: a directory in the stamp's place with no solve file reads unreadable,
    not "not saved" (the unreadable check comes before the absent one)."""
    (tmp_path / study_solve.STAMP_FILE).mkdir()
    assert study_solve.read_file(tmp_path, REC) == (None, UNREADABLE)
    (tmp_path / study_solve.STAMP_FILE).rmdir()
    (tmp_path / study_solve.FILE).mkdir()
    assert study_solve.read_file(tmp_path, REC) == (None, UNREADABLE)
