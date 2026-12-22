# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Adequacy-loops 05: a Link built in steps counts, in each investment period,
only the steps in service in it — in the Monte Carlo (a split battery, the grid
import, a conversion Link) and in the business case. The numbers are worked out
by hand on `vintaged_link_fixtures`: a 60 MW load on one never-failing 50 MW
unit, six hours per period, so 10 MW is short in every hour.

The records of before the fix come from master (`fixtures/vintaged_links_master.json`)."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import ast
import contextlib
import copy
import dataclasses
import json
import pathlib
import threading
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from services import dirty_state, run_evidence, study_state
from services.adequacy import activity as A
from services.adequacy import mc as M
from services.adequacy import portfolio as P
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.private_study import RULE_STAMPS
from tests.test_compare_eh_study import baseline, eh_base, studied  # noqa: F401
from services.project_context import WriteEpoch
from tests.vintaged_link_fixtures import (
    HOURS,
    PERIODS,
    STEPS,
    battery_site,
    build_in_steps,
    conversion_site,
    import_site,
    solved_import_site,
)

BACKEND = pathlib.Path(__file__).resolve().parents[1]
MASTER = json.loads((BACKEND / "tests/fixtures/vintaged_links_master.json").read_text())


def _caps(n, comp="links", name="grid_import"):
    ctx = A.ActivityContext(n, comp, A.period_blocks(n.snapshots))
    return ctx.capacity_by_period(name, getattr(n, comp).loc[name])


def _by_period(inputs):
    """{period: (LOLE hours, EUE MWh)}; nothing in the fleet fails."""
    got = M.mc_adequacy(inputs, draws=20, seed=0, max_draws=20)
    return {
        int(p): (v["lole_hours"], pytest.approx(v["eue_mwh"]))
        for p, v in got["by_period"].items()
    }


# ── the rule ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("cls", ["Generator", "Link"])
def test_the_step_rule_on_links_is_pypsas_mask_on_live_rows(cls):
    """As E1: the breakdown's capacity equals PyPSA's own mask summed over live
    rows with the same build years and lifetimes."""
    n = import_site(steps=None)
    steps = ((2030, 10.0, 10.0), (2030, 5.0, 11.0), (2040, 20.0, 30.0))
    kw = (
        {"bus": "hub"}
        if cls == "Generator"
        else {"bus0": "grid", "bus1": "hub", "efficiency": 0.9}
    )
    for i, (year, mw, life) in enumerate(steps):
        n.add(cls, f"step{i}", p_nom=mw, build_year=year, lifetime=life, **kw)
    n.add(cls, "parent", p_nom=0.0, build_year=2030, lifetime=100, **kw)
    build_in_steps(n, cls, "parent", steps)
    comp = {"Generator": "generators", "Link": "links"}[cls]
    want = [
        sum(
            mw
            for i, (_y, mw, _l) in enumerate(steps)
            if getattr(n.components, comp).get_active_assets(p)[f"step{i}"]
        )
        for p in PERIODS
    ]
    assert _caps(n, comp, "parent") == want == [15.0, 25.0]


def test_a_retired_parents_later_steps_stay_in_service():
    """The parent row left service in 2035; its 2040 step did not."""
    n = import_site(initial=5.0)
    n.links.loc["grid_import", ["build_year", "lifetime"]] = [2010, 25.0]
    assert _caps(n) == [15.0, 30.0]


def test_a_step_that_retires_inside_the_horizon_leaves_its_period():
    n = import_site(steps=((2030, 10.0, 10.0), (2040, 20.0, 30.0)))
    assert _caps(n) == [10.0, 20.0]


def test_steps_from_the_myopic_strategy_count_from_their_own_period():
    """A myopic freeze entry carries no lifetime: the parent's applies."""
    n = import_site(source="myopic_freeze")
    for step in n.meta["vintage_results"]["Link"]["grid_import"]["periods"]:
        del step["lifetime"]
    assert _caps(n) == [10.0, 30.0]


def test_steps_that_do_not_add_up_to_the_solved_size_are_not_used():
    n = import_site()
    n.links.at["grid_import", "p_nom_opt"] = 31.0
    assert _caps(n) == [31.0, 31.0]


def test_a_flat_network_counts_the_solved_size():
    assert _caps(import_site(multi=False)) == [30.0]


# ── the Monte Carlo ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("split", [False, True], ids=["storage_unit", "split"])
def test_a_battery_built_in_steps(split):
    """2030: 10 MW and 20 MWh, 16 MWh delivered (0.8): hour 1 is covered, hour
    2 is 4 MW short, hours 3-6 are 10 MW short: 5 h, 44 MWh. 2040: 30 MW and
    60 MWh, 48 MWh delivered: hours 1-4 are covered, 2 and 10 MW short: 2 h,
    12 MWh."""
    inputs = M.snapshot_inputs(battery_site(split=split))
    [bess] = inputs.storage
    assert (bess.p_nom_mw, bess.e_nom_mwh) == (pytest.approx(30.0), pytest.approx(60.0))
    np.testing.assert_allclose(
        bess.capacity_series, [10.0] * HOURS + [30.0] * HOURS, rtol=1e-12
    )
    assert _by_period(inputs) == {2030: (5.0, 44.0), 2040: (2.0, 12.0)}


@pytest.mark.parametrize("split", [False, True], ids=["storage_unit", "split"])
def test_a_battery_on_a_flat_network_keeps_its_size(split):
    """12 h in one block: 48 MWh covers hours 1-4 and 8 MW of hour 5."""
    inputs = M.snapshot_inputs(battery_site(split=split, multi=False))
    [bess] = inputs.storage
    assert bess.capacity_series is None and bess.p_nom_mw == pytest.approx(30.0)
    got = M.mc_adequacy(inputs, draws=20, seed=0, max_draws=20)
    assert (got["lole_hours"], got["eue_mwh"]) == (8.0, pytest.approx(72.0))


@pytest.mark.parametrize(
    "build, unit, mw, want",
    [
        # 10 and 30 MW sent, 0.9 delivered: 1 MW short in 2030, none in 2040.
        (
            import_site,
            "link:grid_import",
            (9.0, 27.0),
            {2030: (6.0, 6.0), 2040: (0.0, 0.0)},
        ),
        # Half of 10 and 30 MW of gas: 5 MW short in 2030, none in 2040.
        (
            conversion_site,
            "link:fuel_cell",
            (5.0, 15.0),
            {2030: (6.0, 30.0), 2040: (0.0, 0.0)},
        ),
    ],
    ids=["import", "conversion"],
)
def test_a_supply_link_built_in_steps(build, unit, mw, want):
    inputs = sampled_fleet(build())
    [u] = [u for u in inputs.units if u.name == unit]
    assert u.capacity_mw == pytest.approx(mw[1])
    assert _by_period(inputs) == want


@pytest.mark.parametrize("build", [import_site, conversion_site])
def test_a_supply_link_on_a_flat_network_keeps_its_size(build):
    got = M.mc_adequacy(
        sampled_fleet(build(multi=False)), draws=20, seed=0, max_draws=20
    )
    assert (got["lole_hours"], got["eue_mwh"]) == (0.0, 0.0)


def test_the_lower_of_the_steps_and_the_energization_schedule_applies():
    """Sent: min(10, 20) in 2030 and min(30, 8) in 2040; 0.9 is delivered."""
    from services.adequacy import energization

    n = import_site()
    schedule = pd.Series([20.0] * HOURS + [8.0] * HOURS, index=n.snapshots)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            energization, "energization_mw", lambda _n, _link: schedule.to_numpy()
        )
        got = _by_period(sampled_fleet(n))
    # 9 MW delivered: 1 MW short; 7.2 MW delivered: 2.8 MW short.
    assert got == {2030: (6.0, 6.0), 2040: (6.0, 16.8)}


def test_the_activity_note_names_a_split_battery_below_its_size():
    n = battery_site(split=True)
    got = A.activity_summary(n, A.period_blocks(n.snapshots))["by_period"]
    assert got["2030"] == {"inactive": [], "partial": ["bess"]}
    assert got["2040"] == {"inactive": [], "partial": []}


# ── the business case ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "multi, want", [(True, {2030: 10.0, 2040: 30.0}), (False, {None: 30.0})]
)
def test_the_business_case_reads_each_periods_link_capacity(multi, want):
    from services.business_case import linked_outputs as L

    n = import_site(multi=multi)
    assert L._read_capacity(n, None, "Link.grid_import", "MW_year", {}) == want


# ── whether the rule moves a network's figures ──────────────────────────────


def test_link_steps_move_only_where_a_period_reads_another_capacity():
    assert A.link_steps_move(import_site())
    assert A.link_steps_move(battery_site(split=True))
    assert not A.link_steps_move(import_site(steps=None))
    assert not A.link_steps_move(import_site(multi=False))
    assert not A.link_steps_move(battery_site(split=False))
    # Both steps in service from the first period to the last.
    assert not A.link_steps_move(
        import_site(steps=((2030, 10.0, 30.0), (2030, 20.0, 30.0)))
    )
    # Not yet built in 2030, by the row's own build year as by its one step.
    n = import_site(steps=((2040, 30.0, 30.0),))
    n.links.at["grid_import", "build_year"] = 2040
    assert _caps(n) == [0.0, 30.0] and not A.link_steps_move(n)
    # Named Links only.
    assert A.link_steps_move(import_site(), ["grid_import"])
    assert not A.link_steps_move(import_site(), ["another"])
    # A step list of a Link that is gone.
    n = import_site()
    n.remove("Link", "grid_import")
    assert not A.link_steps_move(n)


def test_the_portfolio_fingerprint_moves_only_with_link_steps(monkeypatch):
    sites = {
        "steps": import_site(),
        "generator_steps": build_in_steps(
            import_site(steps=None), "Generator", "diesel"
        ),
        "storage_unit": battery_site(split=False),
        "no_steps": import_site(steps=None),
        "flat": import_site(multi=False),
    }
    now = {k: P.network_fingerprint(n) for k, n in sites.items()}
    # master's hash: the same walk without the marker.
    monkeypatch.setattr(A, "link_steps_move", lambda n, names=None: False)
    master = {k: P.network_fingerprint(n) for k, n in sites.items()}
    assert {k for k in sites if now[k] != master[k]} == {"steps"}
    monkeypatch.undo()
    # Only a network the rule moves carries the rule's name.
    monkeypatch.setattr(A, "CAPACITY_RULE", "another")
    renamed = {k: P.network_fingerprint(n) for k, n in sites.items()}
    assert {k for k in sites if now[k] != renamed[k]} == {"steps"}


# ── records of before the fix ───────────────────────────────────────────────


def _ctx(n, revision=0):
    return SimpleNamespace(
        network=n, storage_dir=None, network_revision=revision, write_epoch=WriteEpoch()
    )


#: A network with Link steps whose frames cannot be read.
BROKEN = SimpleNamespace(meta={"vintage_results": {"Link": {"grid_import": {}}}})


def _edited(record, n, **kw):
    return study_state.edited_since(
        record, revision=record["network_revision"], ctx=_ctx(n), **kw
    )


@pytest.fixture(params=["mc", "eh_study", "campaign_entry"])
def old(request, monkeypatch):
    """A record master wrote, its sidecars unchanged since."""
    monkeypatch.setattr(study_state, "_eh_sidecars_changed", lambda record: False)
    return copy.deepcopy(MASTER[request.param])


def test_an_old_record_reads_edited_only_where_the_rule_moves_it(old):
    assert _edited(old, import_site()) is True
    assert _edited(old, import_site(steps=None)) is False
    assert _edited(old, battery_site(split=False)) is False


def test_an_old_record_without_a_readable_network_cannot_tell(old):
    revision = old["network_revision"]
    assert study_state.edited_since(old, revision=revision, ctx=_ctx(None)) is None
    assert study_state.edited_since(old, revision=revision, ctx=_ctx(BROKEN)) is None
    # The named network comes before the context's.
    assert _edited(old, None, network=import_site()) is True


def test_a_caller_that_names_a_revision_names_the_project_too():
    """Without a context or a network the record is read as the active
    project's: another project's reader must say whose it is."""
    named = 0
    for folder in ("services", "routers", "harness"):
        for path in sorted((BACKEND / folder).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = getattr(func, "attr", None) or getattr(func, "id", None)
                given = {k.arg for k in node.keywords}
                if name == "edited_since" and "revision" in given:
                    named += 1
                    assert given & {"ctx", "network"}, f"{path.name}:{node.lineno}"
    assert named == 6


def test_an_old_record_without_a_project_named_reads_the_active_one(old, monkeypatch):
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    revision = old["network_revision"]
    monkeypatch.setattr(ctx, "network", import_site())
    assert study_state.edited_since(old, revision=revision) is True
    monkeypatch.setattr(ctx, "network", import_site(steps=None))
    assert study_state.edited_since(old, revision=revision) is False


def test_an_old_records_edit_still_reads_first(old):
    assert (
        study_state.edited_since(
            old, revision=old["network_revision"] + 1, ctx=_ctx(None)
        )
        is True
    )


def test_a_stamped_record_reads_as_its_basis_says(old):
    assert _edited({**old, **RULE_STAMPS}, import_site()) is False
    assert _edited({**old, **RULE_STAMPS}, None) is False  # needs no network
    assert _edited({**old, A.CAPACITY_RULE_KEY: "another"}, import_site()) is True


@pytest.mark.parametrize("study", ["investment_case", "decision_study"])
def test_a_study_that_reads_no_per_period_link_capacity_is_not_marked(study):
    entry = {**MASTER["campaign_entry"], "study": study}
    assert _edited(entry, import_site()) is False


def test_compare_reads_a_saved_study_of_before_the_fix_by_its_own_network(
    client, studied
):
    """`studied` stores a record without a stamp, as master did. Each project's
    card reads that project's saved network, not the open one."""
    from tests.test_compare_eh_study import _child, _study

    assert _study(client, "Tool Baseline")["state"] == "current"
    _child(client)
    studied.ctx.network = import_site()
    _save_same_revision(client, studied)
    assert _study(client, "Tool Baseline")["state"] == "out_of_date"
    assert _study(client, "Tool What If")["state"] == "current"
    studied.ctx.solver_state["eh_study"].update(RULE_STAMPS)
    _save_same_revision(client, studied)
    assert _study(client, "Tool Baseline")["state"] == "current"
    # The saved solver settings decide too: a myopic study builds in steps.
    del studied.ctx.solver_state["eh_study"][A.CAPACITY_RULE_KEY]
    studied.ctx.network = _sized_import_site()
    _save_same_revision(client, studied)
    assert _study(client, "Tool Baseline")["state"] == "current"
    studied.ctx.solver_state["solver_config"] = _myopic(studied.ctx)
    _save_same_revision(client, studied)
    assert _study(client, "Tool Baseline")["state"] == "out_of_date"


def _sized_import_site():
    n = import_site(steps=None)
    n.links["p_nom_extendable"] = True
    return n


def _myopic(ctx):
    return dataclasses.replace(
        ctx.solver_state["solver_config"],
        solve_strategy="myopic",
        multi_investment_periods=True,
    )


def _save_same_revision(client, studied):
    record = studied.ctx.solver_state["eh_study"]
    record["network_revision"] = int(studied.ctx.network_revision or 0)
    response = client.post("/api/projects/Tool Baseline")
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("steps, state", [(STEPS, "stale"), (None, "fresh")])
def test_the_figure_trace_reads_an_old_study_by_the_projects_network(
    install_network, steps, state
):
    """`why does this figure read so`: the edge from the study to the network
    it ran on."""
    from services.provenance_graph import eh_study as S
    from services.provenance_graph.explain import explain_study_figure
    from services.pypsa_service import PyPSAService
    from tests import test_provenance_graph_eh_study as T

    install_network(import_site(steps=steps))
    ctx = PyPSAService.get_active_context()
    T._goal(ctx)
    record = ctx.solver_state["eh_study"] = T._record(ctx)
    assert A.CAPACITY_RULE_KEY not in record
    out = explain_study_figure("expected_shortfall")
    assert T._step(out, S.RUN)["state"] == state
    record.update(RULE_STAMPS)
    out = explain_study_figure("expected_shortfall")
    assert T._step(out, S.RUN)["state"] == "fresh"


def test_the_figure_trace_reads_the_projects_solver_settings(install_network):
    from services.provenance_graph import eh_study as S
    from services.provenance_graph.explain import explain_study_figure
    from services.pypsa_service import PyPSAService
    from tests import test_provenance_graph_eh_study as T

    install_network(_sized_import_site())
    ctx = PyPSAService.get_active_context()
    T._goal(ctx)
    ctx.solver_state["eh_study"] = T._record(ctx)
    out = explain_study_figure("expected_shortfall")
    assert T._step(out, S.RUN)["state"] == "fresh"
    ctx.solver_state["solver_config"] = _myopic(ctx)
    out = explain_study_figure("expected_shortfall")
    assert T._step(out, S.RUN)["state"] == "uncompared"


def _bounded(n, *, link="grid_import"):
    """``n`` with a size limit per period on ``link``, not solved since."""
    n.meta["vintage_bounds"] = {"Link": {link: {"2030": {"p_nom_max": 10.0}}}}
    return n


def test_an_old_study_that_may_have_built_steps_on_its_copy_cannot_tell(old):
    """The study solves a copy: the project's own network, not solved since the
    bounds were set, holds no steps."""
    assert _edited(old, _bounded(import_site(steps=None))) is None
    assert _edited(old, _bounded(import_site(steps=None), link="gone")) is False
    assert _edited(old, _bounded(import_site(steps=None, multi=False))) is False
    assert _edited(old, _bounded(import_site())) is True
    stamped = {**old, **RULE_STAMPS}
    assert _edited(stamped, _bounded(import_site(steps=None))) is False


@pytest.mark.parametrize(
    "strategy, multi, sized, want",
    [
        ("myopic", True, True, None),
        ("myopic", True, False, False),
        ("myopic", False, True, False),
        ("full", True, True, False),
    ],
)
def test_a_myopic_study_builds_any_sized_link_in_steps(
    old, strategy, multi, sized, want
):
    cfg = SimpleNamespace(solve_strategy=strategy, multi_investment_periods=multi)
    n = import_site(steps=None)
    n.links.loc["grid_import", "p_nom_extendable"] = sized
    ctx = _ctx(n)
    ctx.solver_state = {"solver_config": cfg}
    revision = old["network_revision"]
    assert study_state.edited_since(old, revision=revision, ctx=ctx) is want
    assert (
        study_state.edited_since(old, revision=revision, network=n, solver_config=cfg)
        is want
    )


def test_a_context_without_a_write_counter_is_read(old):
    ctx = _ctx(import_site())
    del ctx.write_epoch
    revision = old["network_revision"]
    assert study_state.edited_since(old, revision=revision, ctx=ctx) is True


def test_a_network_being_written_cannot_tell_and_is_not_waited_for(old):
    ctx = _ctx(import_site(steps=None))
    writer = threading.Thread(target=ctx.write_epoch.begin)
    writer.start()
    writer.join()
    begun = time.monotonic()
    read = study_state.edited_since(old, revision=old["network_revision"], ctx=ctx)
    assert read is None
    assert time.monotonic() - begun < 1.0
    stamped = {**old, **RULE_STAMPS}
    assert _edited(stamped, None) is False
    revision = old["network_revision"]
    assert study_state.edited_since(stamped, revision=revision, ctx=ctx) is False


@pytest.mark.parametrize("steps", [STEPS, None])
def test_the_harness_applies_a_loop_of_today_and_keeps_its_stamp_to_itself(
    monkeypatch, steps
):
    """The step's copy of the loop record carries the stamp to `engine_applied`
    (without it no engine loop would ever be applied) and drops it before the
    step keeps the copy."""
    from harness import continuation, runner
    from services import assistant_tasks

    ctx = _ctx(import_site(steps=steps), revision=5)
    ctx.solver_state_lock = threading.Lock()
    ctx.mutation_lock = threading.Lock()
    record = {
        "status": "met",
        "restore": "base",
        "started_at": 1.0,
        "network_revision": 5,
        **RULE_STAMPS,
    }
    ctx.solver_state = {"margin_loop": record}
    job = {"study": "margin_loop", "started_at": 1.0, "job_id": "j", "revision": 5}
    step = {
        "id": "s",
        "attempt_id": "a",
        "status": "waiting",
        "tool": "run_margin_loop",
        "job": job,
    }
    task = {"steps": [step], "run": {"runner": {"lease_owner": "me"}}}
    monkeypatch.setattr(runner, "_file_lock", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(runner, "_read", lambda path: task)
    kept = []
    monkeypatch.setattr(
        assistant_tasks, "settle_engine", lambda _p, _t, rec, state: kept.append(rec)
    )

    def settle():
        continuation.settle_engine("t", ("t", "s", "a"), instance="me", ctx=ctx)
        return kept.pop()

    got = settle()
    assert got["applied"] is True and A.CAPACITY_RULE_KEY not in got
    # One that ran before the fix, on a network it matters to, is not applied.
    del record[A.CAPACITY_RULE_KEY]
    assert settle()["applied"] is (steps is None)


def test_a_runs_own_energy_hub_study_of_today_reads_current():
    from harness import run_eh

    ctx = _ctx(import_site())
    ctx.solver_state_lock = threading.Lock()
    record = {"status": "done", "started_at": 1.0, "network_revision": 0}
    ctx.solver_state = {"eh_study": {**record, **RULE_STAMPS}}
    assert _edited(run_eh._record(ctx), ctx.network) is False
    ctx.solver_state = {"eh_study": record}
    assert _edited(run_eh._record(ctx), ctx.network) is True


# ── new records carry the stamp ─────────────────────────────────────────────

#: Every module that opens a record `edited_since` reads, and how many.
RECORD_WRITERS = {
    "campaign.py": 1,
    "coupling_loop_runner.py": 1,
    "eh_study_runner.py": 1,
    "fmea_sweep_runner.py": 1,
    "front_runner.py": 1,
    "frontier_loop_runner.py": 1,
    "margin_loop_runner.py": 1,
    "mc_loop_runner.py": 1,
}


def test_every_runner_that_opens_a_study_record_stamps_it():
    """A study record is the dict literal holding the edit counter with a
    ``started_at`` or, in the campaign log, the ``solves_charged``."""
    found: dict[str, int] = {}
    for path in sorted((BACKEND / "services/adequacy").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Dict):
                continue
            keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
            if "network_revision" not in keys or not keys & {
                "started_at",
                "solves_charged",
            }:
                continue
            found[path.name] = found.get(path.name, 0) + 1
            spreads = [
                v.id
                for k, v in zip(node.keys, node.values)
                if k is None and isinstance(v, ast.Name)
            ]
            assert "RULE_STAMPS" in spreads, f"{path.name}:{node.lineno} has no stamp"
    assert found == RECORD_WRITERS


def test_a_new_monte_carlo_record_is_stamped_and_reads_current(
    client, install_network, session_state
):
    install_network(battery_site(split=True))
    body = _run_mc(client)
    assert {
        p: (v["lole_hours"], pytest.approx(v["eue_mwh"]))
        for p, v in body["result"]["metrics"]["by_period"].items()
    } == {"2030": (5.0, 44.0), "2040": (2.0, 12.0)}
    record = session_state(client)["mc"]
    assert RULE_STAMPS.items() <= record.items()
    assert body["edited_since_study"] is False
    # Master's record of the same run: 30 MW in 2030 too, so 2 h and 12 MWh.
    old = {**record, "result": MASTER["mc"]["result"]}
    assert old["result"]["metrics"]["by_period"]["2030"]["eue_mwh"] == 12.0
    del old[A.CAPACITY_RULE_KEY]
    session_state(client)["mc"] = old
    assert client.get("/api/results/mc").json()["edited_since_study"] is True


def _run_mc(client):
    r = client.post("/api/results/mc", json={"draws": 50, "seed": 0})
    assert r.status_code == 200, r.text
    deadline = time.time() + 60
    while time.time() < deadline:
        body = client.get("/api/results/mc").json()
        if body["status"] != "running":
            assert body["status"] == "done", body
            return body
        time.sleep(0.05)
    raise AssertionError("the MC study did not finish")


def test_a_campaign_entry_is_stamped_and_not_shown(monkeypatch):
    from services.adequacy import campaign as C
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(PyPSAService.get_active_context(), "network", import_site())
    C.start("x", 10)
    C.record("mc", 0, network_revision=dirty_state.revision())
    [new] = C.status()["entries"]
    assert new["edited_since_study"] is False and A.CAPACITY_RULE_KEY not in new
    # Master's entry beside it.
    entry = {**MASTER["campaign_entry"], "network_revision": new["network_revision"]}
    C._get(C._context()).entries.append(entry)
    assert C.status()["entries"][1]["edited_since_study"] is True
    C.reset()


# ── the stored business-case report ─────────────────────────────────────────


def _business_case(client, install_network, monkeypatch, steps):
    """Master's run: one capacity payment on the import Link's capacity."""
    from tests import test_business_case_routes as B
    from tests import test_investment_case_routes as I

    I._fake_build(monkeypatch)
    install_network(solved_import_site(steps))
    assert I._put_fin(client, I._s2_inputs()).status_code == 200
    assert client.post(B.IC_URL, json={}).status_code == 200
    assert I._poll(client)["status"] == "done"
    monkeypatch.setattr("harness.calculations.solve_matches_inputs", lambda ctx: True)
    line = B._line(
        name="gen",
        category="capacity_payment",
        unit="MW_year",
        quantity=None,
        derating=1.0,
        escalation="contract",
        indexation=0.0,
        quantity_source="linked:capacity.Link.grid_import@1",
    )
    assert B._put(client, B._bc(line)).status_code == 200
    assert client.post(B.BC_URL).status_code == 200
    body = B._bc_poll(client)
    assert body["status"] == "done", body
    return body


def test_a_business_case_pays_only_the_link_capacity_in_service(
    client, install_network, monkeypatch, session_state
):
    body = _business_case(client, install_network, monkeypatch, STEPS)
    old = copy.deepcopy(MASTER["business_case_report"])
    new, was = body["report"]["pnl"], old["pnl"]
    assert new["years"] == was["years"]
    lost = {
        y: b - a
        for y, a, b in zip(new["years"], new["rows"]["revenue"], was["rows"]["revenue"])
        if abs(b - a) > 1e-6
    }
    # 20 MW too many were paid at 50 per MW and year before the 2040 step.
    assert lost == {y: pytest.approx(1000.0) for y in range(2031, 2040)}
    assert body["staleness"]["stale"] is False
    assert A.CAPACITY_RULE_KEY not in body["report"]

    # Master's stored report, on the same inputs and the same investment case.
    stored = session_state(client)["business_case_report"]
    for key in ("inputs_digest", "ic_assumptions_hash"):
        assert stored[key] == old[key], key
    session_state(client)["business_case_report"] = old
    assert client.get("/api/results/business_case").json()["staleness"] == {
        "present": True,
        "stale": True,
        "changed": [],
        "reason": "link_capacity_rule_changed",
    }


def test_an_old_business_case_report_that_the_rule_does_not_move_stays_current():
    from services.business_case import runner as R

    old = MASTER["business_case_report"]
    raw = {
        "inputs": {"lines": [{"quantity_source": "linked:capacity.Link.grid_import@1"}]}
    }
    other = {
        "inputs": {
            "lines": [
                {"quantity_source": "linked:capacity.Link.other@1"},
                {"quantity_source": None},
            ]
        }
    }
    assert R.capacity_rule_moved(old, raw, _ctx(import_site())) is True
    assert R.capacity_rule_moved(old, raw, _ctx(import_site(steps=None))) is False
    assert R.capacity_rule_moved(old, other, _ctx(import_site())) is False
    assert R.capacity_rule_moved(old, None, _ctx(import_site())) is False
    # No Link priced: nothing to read on a network.
    typed = {"inputs": {"lines": [{"quantity_source": None}]}}
    assert R.capacity_rule_moved(old, typed, _ctx(None)) is False
    assert (
        R.capacity_rule_moved({**old, **RULE_STAMPS}, raw, _ctx(import_site())) is False
    )
    assert R.capacity_rule_moved(old, raw, _ctx(None)) is None
    assert R.capacity_rule_moved(None, raw, _ctx(import_site())) is False
    untyped = {"inputs": {"lines": [{"quantity_source": None}, {}]}}
    assert R.capacity_rule_moved(old, untyped, _ctx(import_site())) is False
    assert R.capacity_rule_moved(old, raw, _ctx(BROKEN)) is None


@pytest.mark.parametrize("moved, stale", [(False, False), (True, True), (None, None)])
def test_the_report_staleness_carries_the_rule(moved, stale):
    from services.business_case import runner as R

    old = MASTER["business_case_report"]
    got = R.staleness(
        {**old, "inputs_digest": R.config_digest({})},
        inputs_raw={},
        ic_current=(old["ic_assumptions_hash"], None),
        rule_moved=moved,
    )
    assert got["stale"] is stale and got["changed"] == []
    assert got["reason"] == (None if moved is False else "link_capacity_rule_changed")
    # Changed inputs are named first, whatever the rule says.
    got = R.staleness(
        old,
        inputs_raw={"other": 1},
        ic_current=(old["ic_assumptions_hash"], None),
        rule_moved=moved,
    )
    assert got["stale"] is True and got["reason"] == "inputs_changed"


def test_the_workbook_says_why_an_old_report_is_out_of_date():
    from services.results_workbook.business_case import business_case_text

    state = {"stale": True, "changed": [], "reason": "link_capacity_rule_changed"}
    want = (
        "Out of date: an app update corrected how capacity built in steps is counted. "
        "The figures describe an earlier run and are not shown. "
        "Run the business case again."
    )
    assert business_case_text({"x": 1}, state) == want
    assert business_case_text({"x": 1}, {**state, "stale": None}) == want
    edited = business_case_text({"x": 1}, {**state, "changed": ["investment_case"]})
    assert edited.startswith("Out of date: changed since the run (investment_case).")


# ── without Link steps nothing moves ────────────────────────────────────────

_TIMES = ("started_at", "finished_at", "created_at")


def _untimed(d):
    return {k: v for k, v in d.items() if k not in _TIMES}


def test_a_network_without_link_steps_keeps_masters_payloads(
    client, install_network, monkeypatch
):
    from services.adequacy import campaign as C

    install_network(battery_site(split=True, steps=None))
    got = _untimed(_run_mc(client))
    # The counter counts this test's own installs.
    assert got == {**MASTER["mc_plain"], "network_revision": got["network_revision"]}

    C.start("x", 10)
    C.record("mc", 0, network_revision=dirty_state.revision())
    wire = _untimed(C.status())
    del wire["entries"][0]["at"]
    want = copy.deepcopy(MASTER["campaign_wire"])
    want["entries"][0]["network_revision"] = wire["entries"][0]["network_revision"]
    assert wire == want
    C.reset()


def test_a_business_case_without_link_steps_keeps_masters_report(
    client, install_network, monkeypatch
):
    body = _business_case(client, install_network, monkeypatch, None)
    assert _untimed(body["report"]) == MASTER["business_case_plain"]


def test_the_stamp_never_reaches_a_route():
    record = {"status": "done", **RULE_STAMPS}
    assert run_evidence.wire_record(record) == {"status": "done"}
