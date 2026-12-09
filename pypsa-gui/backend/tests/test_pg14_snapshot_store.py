# ruff: noqa: F811  (the `site` fixture is imported on purpose; tests take it by name)
"""Provenance-graph 14, gatekeeper S5 and S8: where the solve-time copy is written and who keeps one.

S5: the copy is written staged (`atomic_io.atomic_write_with`, a fixed `solve_snapshot.nc.tmp` beside it). The
fixed name is safe because every save writes it under `PyPSAService.get_netcdf_io_lock()`, so two saves never
share the temp file. A write that dies part-way leaves the earlier copy whole.

S3 (billing preview): a stale run's preview bills with the solver config the copy's solve captured
(`solve_snapshot.take`), never the live, since-edited one.

S8: only a solve through the project's own state writer (`solve_snapshot.keeper`) keeps a copy. An adequacy
or Guided study's private sink never does: no reader serves a copy from a sink, and a held study
(`study_solve.keep`) would otherwise carry a whole extra network.
"""

import dataclasses
from pathlib import Path

import pypsa
import pytest

from services import solve_snapshot

from tests.test_pg13_edit_keeps_run import _solved_site
from tests.test_project_flow import _wait_idle, site  # noqa: F401


def test_a_save_that_dies_mid_write_keeps_the_earlier_copy(
    client, site, session_ctx, monkeypatch
):
    """Kills the mutant that writes `solve_snapshot.nc` in place instead of staged."""
    from services.pypsa_service import PyPSAService

    project = _solved_site(client, site, "pg14_staged")
    assert (
        client.post(f"/api/projects/{project}", params={"force": True}).status_code
        == 200
    )
    path = Path(session_ctx(client).storage_dir) / solve_snapshot.FILE_NAME
    before = path.read_bytes()

    real = PyPSAService.export_network_to_netcdf

    def dies_mid_write(n, p, *a, **kw):
        if Path(p).name.startswith(solve_snapshot.FILE_NAME):
            Path(p).write_bytes(b"half a netcdf")
            raise OSError("disk full")
        return real(n, p, *a, **kw)

    monkeypatch.setattr(
        PyPSAService, "export_network_to_netcdf", staticmethod(dies_mid_write)
    )
    try:
        r = client.post(f"/api/projects/{project}", params={"force": True})
        assert r.status_code != 200
    except OSError:
        pass  # the test client re-raised the server's error
    assert path.read_bytes() == before
    assert not path.with_suffix(path.suffix + ".tmp").exists()


def _network():
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    return n


def test_the_billing_preview_of_a_stale_run_bills_with_the_solve_time_config(
    reset_backend, monkeypatch
):
    """Kills the mutant whose preview reads the live solver config (or whose copy carries none of its own)."""
    import routers.results as R
    from services.results import billing
    from services.solver_service import SolverConfig

    solved = SolverConfig(commercial={"poc_link": "solved"})
    held: dict = {}
    n = _network()
    solve_snapshot.take(n, solved, solve_snapshot.keeper(lambda **kw: held.update(kw)))
    snap = held[solve_snapshot.KEY]
    R._state["solver_config"] = dataclasses.replace(
        solved, commercial={"poc_link": "edited"}
    )

    seen = {}

    def spy(network, cfg, tariff):
        seen["network"], seen["commercial"] = network, cfg.commercial
        return {"ok": True}

    monkeypatch.setattr(R, "_solver_in_flight", lambda: False)
    monkeypatch.setattr(R, "_dispatch_ready", lambda n: False)
    monkeypatch.setattr(solve_snapshot, "for_stale_run", lambda n: snap)
    monkeypatch.setattr(billing, "compute_billing_preview", spy)

    out = R.preview_billing(R.BillingPreviewIn(tariff={"id": "t"}))
    assert out == {"ok": True}
    assert seen["network"] is snap
    assert seen["commercial"] == {"poc_link": "solved"}


def test_a_study_sink_keeps_no_copy_and_drops_the_tag():
    """S8: an adequacy or Guided study's private sink holds no extra network; the project's writer does."""
    from services.solver_service import SolverConfig

    n = _network()
    n.meta[solve_snapshot.TAG_KEY] = "earlier"
    sink: dict = {}
    solve_snapshot.take(n, SolverConfig(), lambda **kw: sink.update(kw))
    assert sink.get(solve_snapshot.KEY) is None
    assert solve_snapshot.TAG_KEY not in n.meta

    kept: dict = {}
    solve_snapshot.take(
        n, SolverConfig(), solve_snapshot.keeper(lambda **kw: kept.update(kw))
    )
    assert kept[solve_snapshot.KEY] is not None
    assert (
        n.meta[solve_snapshot.TAG_KEY]
        == kept[solve_snapshot.KEY].meta[solve_snapshot.TAG_KEY]
    )


def test_the_project_writers_keep_a_copy():
    """The foreground writer is a keeper (the queued solve's `ctx_state_update` is marked where it is built)."""
    from routers.simulation import _state_update

    assert getattr(_state_update, solve_snapshot.KEEPER_ATTR, False)


@pytest.mark.live_solve
def test_a_guided_study_solve_holds_no_copy(client, install_network, monkeypatch):
    """S8 end to end: the EH study's held solve (`study_solve.keep`) carries no solve-time copy."""
    from services import study_solve
    from tests.test_eh_study_record_survives_reactivation import (
        hub_project,
        run_study,
    )

    kept = []
    real_keep = study_solve.keep

    def spy(store, network, cfg=None, state=None):
        kept.append(dict(state or {}))
        return real_keep(store, network, cfg, state)

    monkeypatch.setattr(study_solve, "keep", spy)
    hub_project(client, install_network, "pg14_study")
    run_study(client)
    assert kept, "the study kept no solve"
    for state in kept:
        assert state.get(solve_snapshot.KEY) is None


def test_begin_drops_the_tag_and_the_held_copy():
    """A solve starts: the tag goes from the network, and a project's state drops its copy (none without one)."""
    n = _network()
    n.meta[solve_snapshot.TAG_KEY] = "earlier"
    solve_snapshot.begin(n, None)
    assert solve_snapshot.TAG_KEY not in n.meta
    state = {solve_snapshot.KEY: "earlier copy"}
    solve_snapshot.begin(n, lambda **kw: state.update(kw))
    assert state[solve_snapshot.KEY] is None


def test_a_solve_still_holding_its_solver_model_keeps_a_copy():
    """PyPSA refuses to copy a network whose LP holds its solver model: the copy sets it aside and puts it back."""
    from types import SimpleNamespace

    from services.solver_service import SolverConfig

    n = _network()
    model = SimpleNamespace(solver_model=object())
    n._model = model
    n._objective = 1.0  # solved: PyPSA's `copy` then checks the model
    kept: dict = {}
    solve_snapshot.take(
        n, SolverConfig(), solve_snapshot.keeper(lambda **kw: kept.update(kw))
    )
    assert kept.get(solve_snapshot.KEY) is not None
    assert n._model is model


def test_held_drop_and_the_tag_read_a_project_without_state():
    from types import SimpleNamespace

    for ctx in (None, SimpleNamespace(solver_state=None)):
        assert solve_snapshot.held(ctx) is None
        solve_snapshot.drop(ctx)  # nothing to clear, never an error
    ctx = SimpleNamespace(solver_state={solve_snapshot.KEY: "copy"})
    assert solve_snapshot.held(ctx) == "copy"
    solve_snapshot.drop(ctx)
    assert ctx.solver_state == {solve_snapshot.KEY: None}
    for n in (None, SimpleNamespace(meta=None)):
        assert solve_snapshot._tag(n) is None
        assert solve_snapshot.backup_of(n) is None


def _stale_pair(monkeypatch, stale=True):
    """A live network and its copy, held by the active project, with matching tags and fingerprints."""
    from types import SimpleNamespace

    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    n = _network()
    n.meta[solve_snapshot.FINGERPRINT_KEY] = "inputs"
    held: dict = {}
    solve_snapshot.take(
        n, SolverConfig(), solve_snapshot.keeper(lambda **kw: held.update(kw))
    )
    ctx = SimpleNamespace(solver_state=held)
    monkeypatch.setattr(PyPSAService, "get_active_context", staticmethod(lambda: ctx))
    monkeypatch.setattr(runs, "kept_run_stale", lambda ctx=None: stale)
    return n, held[solve_snapshot.KEY]


def test_for_stale_run_serves_only_a_stale_runs_own_copy(monkeypatch):
    """Each guard of `for_stale_run` on its own: stale, same tag, same recorded solve; nothing else is served."""
    n, snap = _stale_pair(monkeypatch)
    assert solve_snapshot.for_stale_run(n) is snap
    n, snap = _stale_pair(monkeypatch, stale=False)
    assert solve_snapshot.for_stale_run(n) is None  # a fresh run reads its own network

    n, snap = _stale_pair(monkeypatch)
    for net in (n, snap):  # neither tagged: no solve to match
        net.meta.pop(solve_snapshot.TAG_KEY)
    assert solve_snapshot.for_stale_run(n) is None

    n, snap = _stale_pair(monkeypatch)
    for net in (
        n,
        snap,
    ):  # neither records its solve's inputs: not shown to be the same solve
        net.meta.pop(solve_snapshot.FINGERPRINT_KEY)
    assert solve_snapshot.for_stale_run(n) is None

    n, snap = _stale_pair(monkeypatch)
    snap.meta[solve_snapshot.TAG_KEY] = "another solve"
    assert solve_snapshot.for_stale_run(n) is None


def test_restore_reads_only_a_copy_that_is_there(tmp_path):
    state: dict = {}
    solve_snapshot.restore(tmp_path, lambda **kw: state.update(kw), lambda p: "read")
    assert state == {}  # no file: nothing read, nothing held
    (tmp_path / solve_snapshot.FILE_NAME).write_bytes(b"x")
    solve_snapshot.restore(tmp_path, lambda **kw: state.update(kw), lambda p: "read")
    assert state == {solve_snapshot.KEY: "read"}

    def unreadable(p):
        raise OSError("corrupt")

    state.clear()
    solve_snapshot.restore(tmp_path, lambda **kw: state.update(kw), unreadable)
    assert state == {}
