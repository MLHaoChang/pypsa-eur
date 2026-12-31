"""The island settings and the applied cuts are inputs of a solve with the island rows on
(microgrid walkthrough issue 04), so an edit of either makes that solve out of date."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pypsa
import pytest

from services.solver_service import SolverConfig
from services.workflow_tools import _network_input_fingerprint


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=0.1)
    # A size left free: with every size fixed, a solve from before FIXED-RESERVES-1 is out of date by itself.
    n.add("StorageUnit", "bess", bus="b", p_nom_extendable=True)
    return n


def _typed(**values) -> dict:
    return {key: {"value": value, "source": "assumed"} for key, value in values.items()}


def island_file(redundancy=1) -> dict:
    """A valid ``island_config.json`` for a site whose battery ``bess`` forms the grid."""
    limits = _typed(rocof_hz_per_s=1.0, f_min_hz=47.5, f_max_hz=51.5, qss_band_hz=1.0)
    settings = _typed(
        pf_rated=0.95,
        droop_pct=4.0,
        q_droop_pct=4.0,
        tau_f_s=0.1,
        i_max_pu=1.2,
        k_gfm_min=1.0,
    )
    return {
        "units": {"bess": {"kind": "bess", "control": "gfm_droop", **settings}},
        "requirements": {
            **_typed(
                bridge_s=600.0,
                sustained_h=4.0,
                rocof_window_ms=500.0,
                gfm_margin=0.0,
                genset_redundancy_n=redundancy,
                # With losses, a "planned" solve from before the ride-through row held them is out of date by itself.
                island_loss_mw=0.0,
            ),
            "scenarios": ["planned"],
            "frequency_limits": {"transition": limits, "steady_island": limits},
        },
    }


def _digest(project, exact, **config) -> str:
    ctx = SimpleNamespace(
        network=_network(),
        solver_state={"solver_config": SolverConfig(**config)},
        storage_dir=str(project),
        user_ts={},
        network_revision=0,
    )
    return _network_input_fingerprint(ctx, exact=exact)


def _write(project, redundancy=1, indent=None):
    (project / "island_config.json").write_text(
        json.dumps(island_file(redundancy), indent=indent)
    )


def _cut(project, required):
    cut = {
        "period": 2027,
        "hour": 5,
        "scenario": "unit_loss",
        "kind": "headroom_up",
        "required": required,
    }
    (project / "island_cuts.json").write_text(json.dumps({"cuts": [cut], "trials": []}))


@pytest.mark.parametrize("exact", [False, True])
def test_an_island_edit_moves_the_digest_and_its_undo_restores_it(tmp_path, exact):
    _write(tmp_path)
    before = _digest(tmp_path, exact, island_constraints=True)
    _write(tmp_path, redundancy=3)
    edited = _digest(tmp_path, exact, island_constraints=True)
    assert edited != before
    _write(tmp_path, indent=2)  # the same settings, laid out otherwise
    assert _digest(tmp_path, exact, island_constraints=True) == before
    _cut(tmp_path, 0.014)
    small = _digest(tmp_path, exact, island_constraints=True)
    _cut(tmp_path, 0.015)
    assert len({before, small, _digest(tmp_path, exact, island_constraints=True)}) == 3


def test_the_campus_frequency_is_an_input_too(tmp_path):
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR

    _write(tmp_path)
    before = _digest(tmp_path, True, island_constraints=True)
    (tmp_path / SUBDIR).mkdir()
    (tmp_path / SUBDIR / CAMPUS_FILE).write_text("campus: {f_hz: 60}\n")
    assert _digest(tmp_path, True, island_constraints=True) != before


def test_a_solve_without_the_island_rows_keeps_its_digest(tmp_path):
    before = _digest(tmp_path, True)
    _write(tmp_path)
    _cut(tmp_path, 0.014)
    assert _digest(tmp_path, True) == before


@pytest.mark.parametrize("name", ["island_config.json", "island_cuts.json"])
def test_an_unreadable_file_reads_as_a_change(tmp_path, name):
    _write(tmp_path)
    before = _digest(tmp_path, True, island_constraints=True)
    (tmp_path / name).write_text("{")
    assert _digest(tmp_path, True, island_constraints=True) != before


def _stored(project, monkeypatch, recorded, **config):
    """A run read of a project whose solve recorded `recorded`."""
    from services.provenance_graph import runs

    n = _network()
    n.meta = {runs._SOLVED: recorded, runs._SOLVED_EXACT: recorded}
    monkeypatch.setattr(
        "services.dispatch_status.dispatch_status", lambda *a, **k: "fresh"
    )
    ctx = SimpleNamespace(
        network=n,
        solver_state={"solver_config": SolverConfig(**config)},
        storage_dir=str(project),
        user_ts={},
        network_revision=0,
    )
    return ctx


@pytest.mark.parametrize("cached", [False, True])
def test_a_solve_from_before_the_record_is_not_called_changed(
    tmp_path, monkeypatch, cached
):
    """The digest an earlier version stored lacks the island part: nothing the user did moved it."""
    from services import workflow_tools
    from services.provenance_graph import runs

    _write(tmp_path)
    ctx = _stored(tmp_path, monkeypatch, None, island_constraints=True)
    old = workflow_tools._walk_digests(ctx, (False,), island=False)[False]
    ctx.network.meta[runs._SOLVED] = old
    ctx.network.meta[runs._SOLVED_EXACT] = old

    def verdict():
        read = runs.read(ctx, cached=cached)
        return runs.results_verdicts(read)["optimisation"].state, read.island_unrecorded

    assert verdict() == ("uncompared", True)
    assert workflow_tools.solve_freshness(ctx) == {
        "inputs_changed_since_solve": None,
        "results_current": False,
    }
    # Any other edit is a change, and says so.
    ctx.network.loads["p_set"] = 0.2
    ctx.network_revision = 1
    assert verdict() == ("stale", False)
    assert workflow_tools.solve_freshness(ctx)["inputs_changed_since_solve"] is True


def test_an_old_island_solve_with_a_switched_off_generator_is_not_called_changed(
    tmp_path, monkeypatch
):
    """That solve recorded PyPSA's own topology step, which could give the slack role to the generator that is off."""
    from services import workflow_tools
    from services.provenance_graph import runs
    from services.solver.inactive_parts import pypsa_topology

    _write(tmp_path)
    ctx = _stored(tmp_path, monkeypatch, None, island_constraints=True)
    ctx.network.add("Generator", "off", bus="b", p_nom=1, active=False)
    ctx.network.add("Generator", "on", bus="b", p_nom=1)
    old, today = (
        workflow_tools._walk_digests(ctx, (False,), island=False, topology=step)[False]
        for step in (pypsa_topology, None)
    )
    assert old != today
    ctx.network.meta.update({runs._SOLVED: old, runs._SOLVED_EXACT: old})
    assert runs.read(ctx).island_unrecorded is True
    ctx.network.loads["p_set"] = 0.2
    ctx.network_revision = 1
    assert runs.read(ctx).island_unrecorded is False


def test_an_old_island_solve_under_older_rules_is_out_of_date(tmp_path, monkeypatch):
    """Both reasons at once: the rules are known to differ, so "not recorded" does not soften the verdict."""
    from services import workflow_tools
    from services.dispatch_status import EDIT_KEPT_KEY
    from services.provenance_graph import runs
    from services.solver import solve_rules

    _write(tmp_path)
    ctx = _stored(tmp_path, monkeypatch, None, island_constraints=True)
    old = workflow_tools._walk_digests(ctx, (False,), island=False)[False]
    ctx.network.meta.update(
        {runs._SOLVED: old, runs._SOLVED_EXACT: old, EDIT_KEPT_KEY: True}
    )
    monkeypatch.setattr(solve_rules, "outdated_in", lambda ctx: ("a rule",))
    read = runs.read(ctx)
    assert (read.island_unrecorded, read.outdated_rules) == (True, ("a rule",))
    assert runs.results_verdicts(read)["optimisation"].state == "stale"
    assert workflow_tools.solve_freshness(ctx) == {
        "inputs_changed_since_solve": True,
        "results_current": False,
        "only_rules_changed": True,
    }
    # The page then names the rules, as an exported file does: that an input changed is not known.
    assert runs.only_rules_changed(ctx) is True
    assert runs.kept_run_stale(ctx) is True
    assert EDIT_KEPT_KEY in ctx.network.meta


def test_an_old_island_solve_does_not_keep_the_edit_marker(tmp_path, monkeypatch):
    """Nothing it recorded has changed, so the gates that read the marker do not act on it."""
    from services import workflow_tools
    from services.dispatch_status import EDIT_KEPT_KEY
    from services.provenance_graph import runs

    _write(tmp_path)
    ctx = _stored(tmp_path, monkeypatch, None, island_constraints=True)
    old = workflow_tools._walk_digests(ctx, (False,), island=False)[False]
    ctx.network.meta.update(
        {runs._SOLVED: old, runs._SOLVED_EXACT: old, EDIT_KEPT_KEY: True}
    )
    assert runs.kept_run_stale(ctx) is False
    assert EDIT_KEPT_KEY not in ctx.network.meta


def test_the_verdict_follows_an_edit_of_each_file(tmp_path, monkeypatch):
    """The cache itself is held by `test_page_and_file_see_an_edit_of_each_island_input`."""
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR
    from services.provenance_graph import runs

    _write(tmp_path)
    ctx = _stored(tmp_path, monkeypatch, None, island_constraints=True)
    ctx.network.meta[runs._SOLVED] = _digest(tmp_path, False, island_constraints=True)
    ctx.network.meta[runs._SOLVED_EXACT] = _digest(
        tmp_path, True, island_constraints=True
    )

    def state():
        return runs.results_verdicts(runs.read(ctx, cached=True))["optimisation"].state

    assert state() == "fresh"
    _cut(tmp_path, 0.014)
    assert state() == "stale"
    (tmp_path / "island_cuts.json").unlink()
    assert state() == "fresh"
    (tmp_path / SUBDIR).mkdir()
    (tmp_path / SUBDIR / CAMPUS_FILE).write_text("campus: {f_hz: 60}\n")
    assert state() == "stale"


def test_a_file_that_cannot_be_read_does_not_break_the_digest(tmp_path, monkeypatch):
    from services.solver import island

    _write(tmp_path)
    before = _digest(tmp_path, True, island_constraints=True)

    def locked(_dir, _snapshots):
        raise PermissionError("locked")

    monkeypatch.setattr(island, "load_applied_cuts", locked)
    assert _digest(tmp_path, True, island_constraints=True) != before
