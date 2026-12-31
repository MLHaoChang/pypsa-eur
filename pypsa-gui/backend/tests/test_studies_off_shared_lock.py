"""
template-e2e 59 (2): the margin, coupling, frontier and FMEA-sweep studies run
on a private copy of the network under a lock of their own
(`private_study.enter_private_study`), so edits, autosaves and deletes of the
project no longer wait for them, and the live network is never solved by them
(except the one `restore="final"` apply of the margin and coupling loops).
Their records carry the study basis, so a sidecar edit reads them stale.
"""

from __future__ import annotations

import time

import pytest

# ── K2: the loop results are master's ────────────────────────────────────────
#
# The literals below were recorded by running each runner on master's code
# (before this change), on the existing fixtures named in each test.


def _r(x):
    return None if x is None else round(float(x), 4)


def _poll_url(client, url, timeout=600.0) -> dict:
    deadline = time.time() + timeout
    body = None
    while time.time() < deadline:
        r = client.get(url)
        assert r.status_code == 200, r.text
        body = r.json()
        if body.get("status") != "running":
            return body
        time.sleep(0.05)
    raise AssertionError(f"{url} never finished: {body!r}")


def _loop_summary(body, lever_key):
    return {
        "status": body["status"],
        "star": _r(body.get(lever_key)),
        "rows": [
            (
                _r(it.get("lever_value", it.get("eps_permyriad"))),
                it["solve_status"],
                _r(it["cost_eur"]),
                _r(it["ens_mwh"]),
                _r((it.get("mc") or {}).get("lole_hours")),
            )
            # The margin loop's start is a solve of its own (E8-08).
            for it in [
                *([body["start"]] if body.get("start") else []),
                *body["iterations"],
            ]
        ],
    }


def _margin_setup(client, install_network):
    from tests.test_adequacy_margin_loop import _setup

    _setup(client, install_network)


def _margin_start(client, **extra):
    from tests.test_adequacy_margin_loop import DRAWS, LOOP_URL, SEED

    body = {"target_lole_h": 4.0, "draws": DRAWS, "seed": SEED, "max_solves": 2}
    body.update(extra)
    r = client.post(LOOP_URL, json=body)
    assert r.status_code == 200, r.text


def _coupling_setup(client, install_network):
    """A network whose target needs a cap: 50 meets 2 h and no cap misses it."""
    from tests.test_adequacy_coupling_endpoint import _setup
    from tests.test_adequacy_search_loops import _network

    _setup(client, install_network, network=_network())


def _coupling_start(client, **extra):
    from tests.test_adequacy_coupling_endpoint import LOOP_URL

    body = {
        "target_lole_h": 2.0,
        "draws": 2000,
        "seed": 5,
        "max_solves": 2,
        "eps0": 50.0,
    }
    body.update(extra)
    r = client.post(LOOP_URL, json=body)
    assert r.status_code == 200, r.text


def _frontier_setup(client, install_network):
    from tests.test_adequacy_frontier import VOLL, _network

    install_network(_network())
    r = client.put(
        "/api/simulation/solver_config", json={"solver_name": "highs", "voll": VOLL}
    )
    assert r.status_code == 200, r.text


def _frontier_start(client, **_extra):
    r = client.post("/api/results/frontier", json={"targets_permyriad": [200.0, 50.0]})
    assert r.status_code == 200, r.text


def _fmea_setup(client, install_network):
    from tests.test_adequacy_sweep import VOLL, _network

    install_network(_network())
    r = client.put(
        "/api/simulation/solver_config", json={"solver_name": "highs", "voll": VOLL}
    )
    assert r.status_code == 200, r.text


def _fmea_start(client, **_extra):
    r = client.post("/api/results/fmea_sweep", json={"scenarios": []})
    assert r.status_code == 200, r.text


# name: (setup, start, url, solver-state key)
RUNNERS = {
    "margin": (_margin_setup, _margin_start, "/api/results/margin_loop", "margin_loop"),
    "coupling": (
        _coupling_setup,
        _coupling_start,
        "/api/results/coupling_loop",
        "coupling_loop",
    ),
    "frontier": (_frontier_setup, _frontier_start, "/api/results/frontier", "frontier"),
    "fmea": (_fmea_setup, _fmea_start, "/api/results/fmea_sweep", "fmea_sweep"),
}


def _run(client, install_network, which, **extra):
    setup, start, url, _key = RUNNERS[which]
    setup(client, install_network)
    start(client, **extra)
    return _poll_url(client, url)


def _frontier_summary(body):
    return {
        "status": body["status"],
        "knee": body.get("knee"),
        "points": [
            (
                _r(p.get("target_permyriad")),
                p.get("status"),
                _r((p.get("point") or {}).get("total_system_cost_eur")),
                _r((p.get("point") or {}).get("achieved_ens_mwh")),
            )
            for p in body["points"]
        ],
    }


def _fmea_summary(body):
    return {
        "status": body["status"],
        "rows": [
            (
                (r.get("failure_mode") or {}).get("name"),
                r.get("status"),
                _r(r.get("delta_eue_mwh")),
                _r(r.get("full_outage_eue_mwh")),
                _r((r.get("failure_mode") or {}).get("criticality_eur_per_year")),
            )
            for r in body["rows"]
        ],
    }


# The start is solved at 0.0001 exactly; master solved its float round trip.
# The hours are master's with E4-27's 500 draws (16 draws gave 0.4375).
K2_MARGIN = {
    "status": "met",
    "star": 0.0001,
    "rows": [(0.0001, "ok", 42409.3374, 0.0, 0.686)],
}
K2_COUPLING = {
    "status": "met",
    # Master solved a cap of 50. The loop now solves the plan without a cap
    # first, which is the same plan, and proposes none (E8-06, A6).
    "star": None,
    "rows": [
        (10000.0, "ok", 42407.3059, 0.0, 0.686),
    ],
}
K2_FRONTIER = {
    "status": "done",
    "knee": 0,
    "points": [(200.0, "ok", 15321200.0, 24.0), (50.0, "ok", 15925700.0, 6.0)],
}
K2_FMEA = {"status": "done", "rows": [("tie", "ok", 8760.0, 438000.0, 26280000.0)]}


def _k2(name, got, want):
    assert got == want, (name, got)


@pytest.mark.live_solve
def test_k2_margin_loop_result_is_masters(client, install_network):
    _k2(
        "MARGIN",
        _loop_summary(_run(client, install_network, "margin"), "lever_star"),
        K2_MARGIN,
    )


@pytest.mark.live_solve
def test_k2_coupling_loop_result_is_masters(client, install_network):
    from tests.test_adequacy_coupling_endpoint import DRAWS, LOOP_URL, SEED, _setup

    _setup(client, install_network)
    _coupling_start(client, target_lole_h=4.0, draws=DRAWS, seed=SEED)
    _k2("COUPLING", _loop_summary(_poll_url(client, LOOP_URL), "eps_star"), K2_COUPLING)


@pytest.mark.live_solve
def test_k2_frontier_points_are_masters(client, install_network):
    _k2(
        "FRONTIER",
        _frontier_summary(_run(client, install_network, "frontier")),
        K2_FRONTIER,
    )


@pytest.mark.live_solve
def test_k2_fmea_rows_are_masters(client, install_network):
    _k2("FMEA", _fmea_summary(_run(client, install_network, "fmea")), K2_FMEA)


# ── the private copy (K7, G3, G4, P5) ───────────────────────────────────────

import filecmp  # noqa: E402
import os  # noqa: E402
import pickle  # noqa: E402
import shutil  # noqa: E402
import threading  # noqa: E402

from services.adequacy import front_runner  # noqa: E402
from services.adequacy import sweep as SW  # noqa: E402
from services.adequacy.private_study import (  # noqa: E402
    FINAL_WITHHELD,
    FRESHNESS_KEY,
    RESTORE_NOT_NEEDED,
)
from services.pypsa_service import PyPSAService  # noqa: E402
from services.study_state import edited_since  # noqa: E402

CUTS = "island_cuts.json"
CAMPUS = "campus_electrical/campus_input.yaml"


@pytest.fixture
def saved(client, session_ctx, tmp_path):
    """Make the session's project a saved one: a storage dir with a solve
    sidecar (the island cuts file), so the study snapshots something."""
    made: list = []

    def _make():
        ctx = session_ctx(client)
        d = tmp_path / "project"
        d.mkdir(exist_ok=True)
        (d / CUTS).write_text("[]")
        ctx.storage_dir = str(d)
        made.append(ctx)
        return ctx, d

    yield _make
    for ctx in made:
        ctx.storage_dir = None


def _snapshots(monkeypatch) -> list:
    made: list = []
    real = front_runner._snapshot_sidecars

    def _spy(project_dir):
        out = real(project_dir)
        made.append(out[0])
        return out

    monkeypatch.setattr(front_runner, "_snapshot_sidecars", _spy)
    return made


class _Gate:
    """`_solve_once` whose FIRST call holds the lock it was given (as
    `run_simulation` does) and blocks on an event; every call then solves."""

    def __init__(self, monkeypatch):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls: list = []
        real = SW._solve_once

        def _stub(cfg, n, lock, q, sink):
            self.calls.append((n, lock, PyPSAService.solve_target_context()))
            if len(self.calls) == 1:
                with lock:
                    self.entered.set()
                    assert self.release.wait(120)
            return real(cfg, n, lock, q, sink)

        monkeypatch.setattr(SW, "_solve_once", _stub)


def _frames(n) -> dict:
    out = {}
    for name in (
        "buses",
        "generators",
        "links",
        "loads",
        "lines",
        "stores",
        "storage_units",
        "carriers",
        "sub_networks",
    ):
        out[name] = pickle.dumps(getattr(n, name))
        pnl = getattr(n, f"{name}_t", None)
        if pnl is not None:
            out[f"{name}_t"] = pickle.dumps({k: v for k, v in pnl.items()})
    return out


def _stale(record, ctx):
    """`edited_since` against the session project's own counter (this test
    thread's active context is another one)."""
    from services import dirty_state

    return edited_since(record, revision=dirty_state.revision(ctx))


def _sidecars_same(d, ref) -> bool:
    names = sorted(p.name for p in ref.rglob("*") if p.is_file())
    match, mismatch, errors = filecmp.cmpfiles(d, ref, names, shallow=False)
    return not mismatch and not errors and sorted(match) == names


@pytest.mark.live_solve
@pytest.mark.parametrize("which", list(RUNNERS))
def test_k7_the_study_frees_the_shared_lock_and_leaves_the_live_network(
    which, client, install_network, saved, session_state, monkeypatch
):
    setup, start, url, key = RUNNERS[which]
    setup(client, install_network)
    ctx, d = saved()
    ref = d.parent / "ref"
    shutil.copytree(d, ref)
    live = ctx.network
    before = _frames(live)
    made = _snapshots(monkeypatch)
    gate = _Gate(monkeypatch)
    start(client)
    assert gate.entered.wait(60)
    try:
        # K7 (a): the study solves under its own lock — the project's is free.
        assert ctx.mutation_lock.acquire(timeout=5)
        ctx.mutation_lock.release()
        n_seen, lock_seen, target = gate.calls[0]
        assert n_seen is not live and lock_seen is not ctx.mutation_lock
        assert target is not ctx and target.network is n_seen
    finally:
        gate.release.set()
    body = _poll_url(client, url)
    assert body["status"] in ("met", "done"), body
    assert body["base_restored"] is True, body
    assert body["base_restore_status"] == RESTORE_NOT_NEEDED, body
    # The live network's frames are byte-equal to before.
    assert _frames(live) == before
    # G3: every live sidecar is byte-identical; G4: the snapshot is gone.
    assert _sidecars_same(d, ref)
    assert made and all(m and not os.path.exists(m) for m in made)
    # P5: the record carries the study basis; an island-sidecar edit reads
    # it stale, a campus redraft that keeps f_hz does not.
    record = session_state(client)[key]
    assert record[FRESHNESS_KEY] == "study_basis"
    assert record["sidecar_digests"] == front_runner.study_basis(d)
    assert _stale(record, ctx) is False
    (d / "campus_electrical").mkdir()
    (d / CAMPUS).write_text("campus:\n  name: A\n  f_hz: 50\n")
    assert _stale(record, ctx) is False
    (d / CUTS).write_text('[{"edited": true}]')
    assert _stale(record, ctx) is True
    if which == "fmea":
        # The risk table reads the sweep out of date too (UX: "Out of date").
        r = client.get("/api/results/fmea_modes")
        assert r.status_code == 200, r.text
        assert r.json()["edited_since_sweep"] is True


@pytest.mark.live_solve
@pytest.mark.parametrize("which", list(RUNNERS))
def test_g4_the_snapshot_is_gone_after_an_abort(
    which, client, install_network, saved, monkeypatch
):
    setup, start, url, _key = RUNNERS[which]
    setup(client, install_network)
    saved()
    made = _snapshots(monkeypatch)
    gate = _Gate(monkeypatch)
    # A target the first iterate misses, so a loop has a next iterate to stop.
    start(client, target_lole_h=0.1)
    assert gate.entered.wait(60)
    try:
        r = client.post(f"{url}/abort")
        assert r.status_code == 200, r.text
    finally:
        gate.release.set()
    body = _poll_url(client, url)
    assert body["status"] == "aborted", body
    assert body["base_restored"] is True
    assert made and all(m and not os.path.exists(m) for m in made)


@pytest.mark.parametrize("which", list(RUNNERS))
def test_g4_the_snapshot_is_gone_after_a_raise_before_the_first_solve(
    which, client, install_network, saved, monkeypatch
):
    setup, start, url, _key = RUNNERS[which]
    setup(client, install_network)
    saved()
    made = _snapshots(monkeypatch)
    gate = _Gate(monkeypatch)
    gate.release.set()

    def _boom(*_a, **_kw):
        raise RuntimeError("before the first solve")

    monkeypatch.setattr(SW, "preserve_bus_topology", _boom)
    start(client)
    body = _poll_url(client, url)
    assert body["status"] == "failed", body
    assert "before the first solve" in (body.get("error") or "")
    assert gate.calls == []
    assert made and all(m and not os.path.exists(m) for m in made)


# ── K1 / K9: restore="final" applies only to an unedited project ────────────

_FINAL = {
    "margin": ("lever_star", "reserve_margin"),
    "coupling": ("eps_star", "ens_cap_permyriad"),
}


def _live_solves(monkeypatch, live_ctx) -> list:
    """Every `run_simulation` on the live network: (lock owned by the
    caller, the solve's target context)."""
    from services import solver_service

    real = solver_service.run_simulation
    seen: list = []

    def _spy(cfg, network, lock, *a, **kw):
        if network is live_ctx.network:
            seen.append(
                (
                    live_ctx.mutation_lock._is_owned(),
                    PyPSAService.solve_target_context(),
                    cfg,
                )
            )
        return real(cfg, network, lock, *a, **kw)

    monkeypatch.setattr(solver_service, "run_simulation", _spy)
    return seen


def _cfg(client) -> dict:
    r = client.get("/api/simulation/solver_config")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.live_solve
@pytest.mark.parametrize("which", list(_FINAL))
@pytest.mark.parametrize("when", ["during_the_solve", "after_the_loop"])
def test_k1_an_edit_during_the_run_withholds_the_final_apply(
    which, when, client, install_network, session_ctx, monkeypatch
):
    from services import dirty_state
    from services.adequacy import coupling as C

    setup, start, url, key = RUNNERS[which]
    star_key, field = _FINAL[which]
    setup(client, install_network)
    ctx = session_ctx(client)
    cfg_before = _cfg(client)
    seen = _live_solves(monkeypatch, ctx)
    if when == "after_the_loop":
        real_loop = C.run_coupling_loop

        def _then_edit(*a, **kw):
            out = real_loop(*a, **kw)
            dirty_state.bump_revision(ctx)  # lands before the final hold
            return out

        monkeypatch.setattr(C, "run_coupling_loop", _then_edit)
        start(client, restore="final")
        record = ctx.solver_state[key]
    else:
        gate = _Gate(monkeypatch)
        start(client, restore="final")
        assert gate.entered.wait(60)
        record = ctx.solver_state[key]
        try:
            dirty_state.bump_revision(ctx)
        finally:
            gate.release.set()
    record["thread"].join(300)
    assert record["status"] == "met", record.get("error")
    assert record[star_key] is not None
    assert record["base_restore_status"] == FINAL_WITHHELD
    assert record["base_restored"] is True
    assert (
        "but not applied: your project was edited during the run."
        in (record["verdict"])
    )
    assert "edited during the run" in record["verdict"]
    assert "APPLIED" not in record["verdict"]
    assert seen == [], "the live network was re-solved"
    assert _cfg(client)[field] == cfg_before[field]


@pytest.mark.live_solve
@pytest.mark.parametrize("which", list(_FINAL))
def test_k1_with_no_edit_final_writes_and_re_solves_live_once_under_the_lock(
    which, client, install_network, session_ctx, monkeypatch
):
    setup, start, url, key = RUNNERS[which]
    star_key, field = _FINAL[which]
    setup(client, install_network)
    ctx = session_ctx(client)
    seen = _live_solves(monkeypatch, ctx)
    start(client, restore="final")
    body = _poll_url(client, url)
    assert body["status"] == "met", body
    assert body["base_restored"] is True, body
    assert body["base_restore_status"] not in (FINAL_WITHHELD, RESTORE_NOT_NEEDED)
    assert "APPLIED" in body["verdict"]
    assert _cfg(client)[field] == pytest.approx(body[star_key])
    # ONE live re-solve, under the shared lock, finding its own project.
    assert len(seen) == 1, seen
    owned, target, cfg = seen[0]
    assert owned is True
    assert target is ctx
    assert getattr(cfg, field) == pytest.approx(body[star_key])


# ── K3: a project switch during a blocked solve moves no write ──────────────


@pytest.mark.live_solve
def test_k3_a_project_switch_during_a_blocked_solve_moves_no_write(monkeypatch):
    import contextvars

    import pypsa

    from routers.results import _publish_study, _state
    from routers.simulation import _state_update
    from services.adequacy.margin_loop_runner import (
        MarginLoopRequest,
        start_margin_loop,
    )
    from services.project_context import ProjectContext
    from services.solver_service import SolverConfig
    from tests.test_adequacy_margin_loop import DRAWS, SEED, VOLL, _network

    ctx_a = ProjectContext(network=_network())
    ctx_a.solver_state["solver_config"] = SolverConfig(solver_name="highs", voll=VOLL)
    ctx_b = ProjectContext(network=pypsa.Network())
    ctx_b.solver_state["solver_config"] = SolverConfig(solver_name="highs", voll=VOLL)
    seen = _live_solves(monkeypatch, ctx_a)
    gate = _Gate(monkeypatch)
    body = MarginLoopRequest(
        target_lole_h=4.0, draws=DRAWS, seed=SEED, max_solves=2, restore="final"
    )

    def _go():
        # A chat turn's binding cell: shared by reference with the worker.
        PyPSAService._turn_cell.set([ctx_a])
        start_margin_loop(
            body,
            solver_state=_state,
            state_update=_state_update,
            publish_study=_publish_study,
        )
        return PyPSAService._turn_cell.get()

    cell = contextvars.copy_context().run(_go)
    record = ctx_a.solver_state["margin_loop"]
    assert gate.entered.wait(60)
    try:
        cell[0] = ctx_b  # the turn switches project mid-study
    finally:
        gate.release.set()
    record["thread"].join(300)
    assert record["status"] == "met", record.get("error")
    assert ctx_a.solver_state["margin_loop"] is record
    assert ctx_b.solver_state.get("margin_loop") is None
    # The final apply went to the project the study started on.
    assert ctx_a.solver_state["solver_config"].reserve_margin == pytest.approx(
        record["lever_star"]
    )
    assert ctx_b.solver_state["solver_config"].reserve_margin is None
    assert len(seen) == 1 and seen[0][1] is ctx_a


@pytest.mark.live_solve
@pytest.mark.parametrize("which", list(RUNNERS))
def test_k3_a_replaced_record_is_never_written(
    which, client, install_network, session_ctx, monkeypatch
):
    """K3: the worker writes its record only while it is the slot's current
    one. Once the slot is replaced mid-run, the new record stays exactly what
    was put there, the old one stops changing, and (for a `restore="final"`
    loop) nothing is written to the project or re-solved."""
    setup, start, _url, key = RUNNERS[which]
    setup(client, install_network)
    ctx = session_ctx(client)
    cfg_before = _cfg(client)
    seen = _live_solves(monkeypatch, ctx)
    gate = _Gate(monkeypatch)
    start(client, restore="final")
    assert gate.entered.wait(60)
    old = ctx.solver_state[key]
    new = {"status": "done", "replacement": True, "rows": [1, 2]}

    def _frozen(rec):
        return pickle.dumps(
            {k: v for k, v in rec.items() if k not in ("thread", "stop_event")}
        )

    try:
        with ctx.solver_state_lock:
            ctx.solver_state[key] = new
            old_bytes, new_bytes = _frozen(old), pickle.dumps(new)
    finally:
        gate.release.set()
    old["thread"].join(300)
    assert not old["thread"].is_alive()
    assert ctx.solver_state[key] is new
    assert pickle.dumps(new) == new_bytes
    assert _frozen(old) == old_bytes
    assert old["status"] == "running"
    if which in _FINAL:
        field = _FINAL[which][1]
        assert seen == [], "the live network was re-solved"
        assert _cfg(client)[field] == cfg_before[field]


# ── P5 / K4 / K5: freshness ─────────────────────────────────────────────────


def _marked(d, basis, **kw):
    return {
        "study": "margin_loop",
        "status": "done",
        "network_revision": 3,
        "project_dir": str(d) if d is not None else None,
        "sidecar_digests": basis,
        FRESHNESS_KEY: "study_basis",
        **kw,
    }


def test_p5_a_marked_record_reads_stale_after_a_sidecar_edit(tmp_path):
    d = tmp_path
    (d / CUTS).write_text("[]")
    rec = _marked(d, front_runner.study_basis(d))
    assert edited_since(rec, revision=3) is False
    assert edited_since(rec, revision=4) is True
    (d / CUTS).write_text("[1]")
    assert edited_since(rec, revision=3) is True


def test_k5_a_marked_record_with_no_readable_basis_reads_unknown(tmp_path):
    d = tmp_path
    (d / CUTS).write_text("[]")
    assert edited_since(_marked(d, None), revision=3) is None
    unreadable = _marked(
        d, {**front_runner.study_basis(d), CAMPUS: front_runner.STUDY_BASIS_UNREADABLE}
    )
    assert edited_since(unreadable, revision=3) is None
    no_dir = _marked(d, None)
    del no_dir["project_dir"]
    assert edited_since(no_dir, revision=3) is None
    # An unsaved project (no dir) reads False, as `sidecars_changed` does.
    assert edited_since(_marked(None, None), revision=3) is False


def test_k5_an_unmarked_record_stays_revision_only(tmp_path):
    d = tmp_path
    (d / CUTS).write_text("[]")
    rec = _marked(d, front_runner.study_basis(d))
    del rec[FRESHNESS_KEY]
    (d / CUTS).write_text("[1]")
    assert edited_since(rec, revision=3) is False
    assert edited_since(rec, revision=4) is True


def test_k4_a_front_record_never_goes_through_study_basis_changed(
    tmp_path, monkeypatch
):
    d = tmp_path
    (d / CUTS).write_text("[]")

    def _never(*_a, **_kw):
        raise AssertionError("a front record went through study_basis_changed")

    monkeypatch.setattr(front_runner, "study_basis_changed", _never)
    front = {
        "status": "done",
        "network_revision": 3,
        "project_dir": str(d),
        "result": {"sidecar_digests": front_runner._digests(d)},
    }
    assert edited_since(front, revision=3) is False
    (d / CUTS).write_text("[1]")
    assert edited_since(front, revision=3) is False
    monkeypatch.setattr("services.dirty_state.revision", lambda *_a: 3)
    assert front_runner.front_edited_since(front) is True


@pytest.mark.live_solve
def test_p5_a_finished_mc_record_reads_stale_after_an_island_sidecar_edit(
    client, install_network, saved, session_state, monkeypatch
):
    from tests.test_adequacy_mc_endpoint import _network

    install_network(_network())
    ctx, d = saved()
    made = _snapshots(monkeypatch)
    r = client.post("/api/results/mc", json={"draws": 50})
    assert r.status_code == 200, r.text
    body = _poll_url(client, "/api/results/mc")
    assert body["status"] == "done", body
    record = session_state(client)["mc"]
    assert record[FRESHNESS_KEY] == "study_basis"
    assert record["sidecar_digests"] == front_runner.study_basis(d)
    assert made and all(m and not os.path.exists(m) for m in made)
    assert _stale(record, ctx) is False
    (d / "campus_electrical").mkdir()
    (d / CAMPUS).write_text("campus:\n  name: A\n  f_hz: 50\n")
    assert _stale(record, ctx) is False
    (d / CUTS).write_text('[{"edited": true}]')
    assert _stale(record, ctx) is True


def test_mc_basis_io_error_reads_no_basis_not_a_refused_start(tmp_path, monkeypatch):
    # Review nit: the MC's snapshot runs inside the shared hold; an I/O error
    # there leaves the record without a basis (unknown, K5), never a 500.
    from services.adequacy import front_runner
    from services.adequacy import mc_loop_runner

    def boom(_):
        raise OSError("disk")

    monkeypatch.setattr(front_runner, "_snapshot_sidecars", boom)
    assert mc_loop_runner._sidecar_basis(str(tmp_path)) is None
    monkeypatch.undo()
    monkeypatch.setattr(front_runner, "study_basis", boom)
    assert mc_loop_runner._sidecar_basis(str(tmp_path)) is None


def test_study_in_flight_sentence_no_longer_claims_a_live_resolve():
    from services.study_state import study_in_flight_detail

    class _Alive:
        def is_alive(self):
            return True

    state = {"margin_loop": {"status": "running", "thread": _Alive()}}
    d = study_in_flight_detail(state, "save the project")
    assert d and d["study"] == "margin_loop"
    assert "in-memory network" not in d["message"]
    assert "Wait for it to finish, or abort it" in d["message"]


# ── K11: the edit gate stays wired (it reads an empty set today) ─────────────


class _Running:
    """A running margin_loop record (a live thread) in a given state dict."""

    def __init__(self, state):
        self.state = state
        self.stop = threading.Event()
        self.t = threading.Thread(target=self.stop.wait, args=(30,), daemon=True)

    def __enter__(self):
        self.t.start()
        self.state["margin_loop"] = {
            "status": "running",
            "thread": self.t,
            "stop_event": self.stop,
        }
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.t.join(5)
        self.state["margin_loop"] = None


def _a_live_study(monkeypatch):
    """Classify margin_loop as live in every module that reads the set:
    `project_context` (read by attribute in main.py and harness/loop.py) and
    `study_state` (imported by name)."""
    from services import project_context, study_state

    live = frozenset({"margin_loop"})
    monkeypatch.setattr(project_context, "LIVE_NETWORK_STUDIES", live)
    monkeypatch.setattr(study_state, "LIVE_NETWORK_STUDIES", live)


def _edit_net():
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "B1", v_nom=380.0, carrier="AC")
    return n


def test_k11_the_rest_middleware_gate_refuses_an_edit_during_a_live_study(
    client, install_network, session_state, monkeypatch
):
    _a_live_study(monkeypatch)
    install_network(_edit_net())
    with _Running(session_state(client)):
        r = client.put("/api/network/buses/B1", json={"name": "B1", "v_nom": 220.0})
    assert r.status_code == 409, r.text
    # The middleware's envelope (`code`), not a handler's chokepoint.
    assert r.json().get("code") == "study_in_flight", r.json()
    assert r.json()["detail"]["study"] == "margin_loop"


def test_k11_the_chat_chokepoint_refuses_an_edit_during_a_live_study(
    install_network, monkeypatch
):
    from fastapi import HTTPException

    from services import chat_tools

    _a_live_study(monkeypatch)
    n = install_network(_edit_net(), name=None)
    with _Running(PyPSAService.get_solver_state()):
        with pytest.raises(HTTPException) as exc:
            chat_tools.DISPATCHERS["update_component"](
                "Bus", "B1", attrs={"v_nom": 220.0}
            )
    assert exc.value.status_code == 409
    assert exc.value.detail["error_kind"] == "study_in_flight"
    assert exc.value.detail["study"] == "margin_loop"
    assert n.buses.at["B1", "v_nom"] == 380.0


def test_k11_the_turn_undo_snapshot_is_skipped_during_a_live_study(
    install_network, monkeypatch
):
    from harness import loop
    from harness.session import ChatSession
    from services import network_undo

    pushed: list = []
    monkeypatch.setattr(
        network_undo, "push_undo_snapshot", lambda: pushed.append(1) or "tok"
    )
    install_network(_edit_net(), name=None)
    session = ChatSession()
    # Control: with no live study the snapshot is taken.
    loop._snapshot_for_turn_undo(session, "update_component")
    assert pushed == [1]
    _a_live_study(monkeypatch)
    session = ChatSession()
    with _Running(PyPSAService.get_solver_state()):
        loop._snapshot_for_turn_undo(session, "update_component")
    assert pushed == [1], "a snapshot was taken during a live-network study"


def test_k11_the_classification_table_is_exact():
    from services.project_context import (
        LIVE_NETWORK_STUDIES,
        STUDY_KEYS,
        STUDY_NETWORK_MODE,
    )

    assert set(STUDY_NETWORK_MODE) == set(STUDY_KEYS)
    assert set(STUDY_NETWORK_MODE.values()) <= {"private", "live"}
    assert LIVE_NETWORK_STUDIES == {
        k for k, m in STUDY_NETWORK_MODE.items() if m == "live"
    }
    assert LIVE_NETWORK_STUDIES == frozenset()


# ── closing_solve_ran and its call sites (GK B addendum) ────────────────────


@pytest.mark.parametrize(
    "word,ran",
    [
        (None, False),
        ("not_needed (private copy)", False),
        ("withheld (network edited during the run)", False),
        ("optimal", True),
        ("infeasible", True),
        ("raised: boom", True),
    ],
)
def test_closing_solve_ran_literal_table(word, ran):
    from services.adequacy.private_study import closing_solve_ran

    assert closing_solve_ran(word) is ran


def test_the_fmea_modes_sweep_freshness_reads_edited_since():
    from services import dirty_state
    from services.adequacy import copt_endpoint

    now = dirty_state.revision()
    done = {"status": "done", "network_revision": now}
    assert copt_endpoint._edited_since_sweep(done) is False
    assert (
        copt_endpoint._edited_since_sweep({**done, "network_revision": now - 1}) is True
    )
    assert copt_endpoint._edited_since_sweep({**done, "status": "running"}) is None
    assert copt_endpoint._edited_since_sweep(None) is None


# ── GK A (53): the final apply on a stale basis, a preflight edit, a raise ──


@pytest.mark.live_solve
@pytest.mark.parametrize("which", list(_FINAL))
@pytest.mark.parametrize("basis", ["stale", "unknown"])
def test_k1_a_sidecar_save_during_the_run_withholds_the_final_apply(
    which, basis, client, install_network, saved, monkeypatch
):
    setup, start, _url, key = RUNNERS[which]
    star_key, field = _FINAL[which]
    setup(client, install_network)
    ctx, d = saved()
    cfg_before = _cfg(client)
    seen = _live_solves(monkeypatch, ctx)
    gate = _Gate(monkeypatch)
    start(client, restore="final")
    assert gate.entered.wait(60)
    record = ctx.solver_state[key]
    try:
        if basis == "stale":
            (d / CUTS).write_text('[{"edited": true}]')  # an island save
        else:
            (d / "campus_electrical").mkdir()
            (d / CAMPUS).write_text("campus: [not, a, mapping")  # unreadable
    finally:
        gate.release.set()
    record["thread"].join(300)
    assert record["status"] == "met", record.get("error")
    assert record["base_restore_status"] == FINAL_WITHHELD
    assert (
        "but not applied: your project was edited during the run."
        in (record["verdict"])
    )
    assert seen == [], "the live network was re-solved"
    assert _cfg(client)[field] == cfg_before[field]
    assert _stale(record, ctx) is (True if basis == "stale" else None)


@pytest.mark.live_solve
@pytest.mark.parametrize("which", list(_FINAL))
def test_k1_an_edit_between_the_preflight_and_the_copy_withholds_the_final_apply(
    which, client, install_network, session_ctx, monkeypatch
):
    from services import dirty_state
    from services.adequacy import private_study

    setup, start, url, key = RUNNERS[which]
    field = _FINAL[which][1]
    setup(client, install_network)
    ctx = session_ctx(client)
    cfg_before = _cfg(client)
    seen = _live_solves(monkeypatch, ctx)
    real = private_study.enter_private_study

    def _edit_then_copy(*a, **kw):
        dirty_state.bump_revision(ctx)  # lands after the preflight read
        return real(*a, **kw)

    monkeypatch.setattr(private_study, "enter_private_study", _edit_then_copy)
    start(client, restore="final")
    body = _poll_url(client, url)
    assert body["status"] == "met", body
    assert body["base_restore_status"] == FINAL_WITHHELD
    assert seen == []
    assert _cfg(client)[field] == cfg_before[field]
    assert _stale(ctx.solver_state[key], ctx) is True


@pytest.mark.live_solve
@pytest.mark.parametrize("which", ["frontier", "fmea"])
def test_k1_an_edit_between_the_preflight_and_the_copy_reads_the_sweep_stale(
    which, client, install_network, session_ctx, monkeypatch
):
    """GK A (53) @15a43dfb ask 2: the sweep's config was read at preflight, so
    the record carries the preflight's revision, not the copy's hold's. An
    edit between the two leaves the record stale."""
    from services import dirty_state
    from services.adequacy import private_study

    setup, start, url, key = RUNNERS[which]
    setup(client, install_network)
    ctx = session_ctx(client)
    real = private_study.enter_private_study

    def _edit_then_copy(*a, **kw):
        dirty_state.bump_revision(ctx)  # lands after the preflight read
        return real(*a, **kw)

    monkeypatch.setattr(private_study, "enter_private_study", _edit_then_copy)
    start(client)
    body = _poll_url(client, url)
    assert body["status"] not in ("failed", "running"), body
    assert _stale(ctx.solver_state[key], ctx) is True


@pytest.mark.live_solve
@pytest.mark.parametrize("which", list(_FINAL))
def test_k1_a_final_re_solve_that_raises_is_reported(
    which, client, install_network, session_ctx, monkeypatch
):
    from services import solver_service

    setup, start, url, _key = RUNNERS[which]
    star_key, field = _FINAL[which]
    setup(client, install_network)
    ctx = session_ctx(client)
    real = solver_service.run_simulation

    def _raise_on_live(cfg, network, lock, *a, **kw):
        if network is ctx.network:
            raise RuntimeError("boom")
        return real(cfg, network, lock, *a, **kw)

    monkeypatch.setattr(solver_service, "run_simulation", _raise_on_live)
    start(client, restore="final")
    body = _poll_url(client, url)
    assert body["status"] == "met", body
    assert body["base_restored"] is False
    assert body["base_restore_status"] == "raised: boom"
    # UX (47): the exception stays in the log and the restore word only.
    assert "the final re-solve failed, so your network" in body["verdict"]
    assert "raised:" not in body["verdict"] and "boom" not in body["verdict"]
    assert "does not hold that plan yet. Re-solve to hold it." in body["verdict"]
    assert "APPLIED" not in body["verdict"]
    # The setting was written before the solve (the user asked to hold it).
    assert _cfg(client)[field] == pytest.approx(body[star_key])


def test_k5_a_marked_eh_record_keeps_the_eh_report_rule(tmp_path):
    """The EH study's own rule stands with the marker: its study record (with
    a "report") reads the basis; a record of it without one reads by its
    revision alone."""
    d = tmp_path
    (d / CUTS).write_text("[]")
    eh = _marked(d, front_runner.study_basis(d), study="eh_study", report=None)
    assert edited_since(eh, revision=3) is False
    bare = {k: v for k, v in eh.items() if k != "report"}
    (d / CUTS).write_text("[1]")
    assert edited_since(eh, revision=3) is True
    assert edited_since(bare, revision=3) is False
    assert edited_since(bare, revision=4) is True


# ── hand-mutant survivors (frontier partial points, FMEA class C) ───────────


@pytest.mark.parametrize(
    "partial,points",
    [
        (
            {"points": [{"target_permyriad": 200.0, "status": "ok"}]},
            [{"target_permyriad": 200.0, "status": "ok"}],
        ),
        ({}, []),
    ],
)
def test_a_failing_frontier_keeps_its_partial_points(
    client, install_network, monkeypatch, partial, points
):
    from services.adequacy import frontier

    def _fails(*_a, **_kw):
        exc = RuntimeError("mid-sweep")
        exc.frontier_result = partial
        raise exc

    monkeypatch.setattr(frontier, "run_frontier_sweep", _fails)
    _frontier_setup(client, install_network)
    _frontier_start(client)
    body = _poll_url(client, "/api/results/frontier")
    assert body["status"] == "failed", body
    assert body["points"] == points
    assert body["error"] == "mid-sweep"


@pytest.mark.parametrize("case", ["b_then_c", "no_scenarios", "abort_between"])
def test_the_fmea_worker_runs_class_c_after_b_only_when_it_should(
    client, install_network, monkeypatch, case
):
    from services.adequacy import stress
    from services.adequacy import sweep as sweep_mod

    calls: list = []

    def _class_b(n, lock, cfg, *, stop_event=None, restore_base=True, **_kw):
        calls.append("B")
        if case == "abort_between":
            stop_event.set()
        return [{"id": "b1"}], {}

    def _class_c(n, lock, cfg, scenarios, *, stop_event=None, restore_base=True, **_kw):
        calls.append(("C", [s["id"] for s in scenarios]))
        return [{"id": "c1"}], {}

    monkeypatch.setattr(sweep_mod, "run_class_b_sweep", _class_b)
    monkeypatch.setattr(stress, "run_class_c_sweep", _class_c)
    _fmea_setup(client, install_network)
    scenarios = [] if case == "no_scenarios" else [{"id": "cold_snap"}]
    r = client.post("/api/results/fmea_sweep", json={"scenarios": scenarios})
    assert r.status_code == 200, r.text
    body = _poll_url(client, "/api/results/fmea_sweep")
    if case == "b_then_c":
        assert calls == ["B", ("C", ["cold_snap"])]
        assert body["status"] == "done"
        assert [r["id"] for r in body["rows"]] == ["b1", "c1"]
    else:
        assert calls == ["B"]
        assert [r["id"] for r in body["rows"]] == ["b1"]
        assert body["status"] == ("aborted" if case == "abort_between" else "done")
