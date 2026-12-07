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
