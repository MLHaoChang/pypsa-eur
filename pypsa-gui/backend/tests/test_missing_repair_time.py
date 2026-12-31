# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-12: an outage rate without a repair time refuses the simulation by name. It ran with outages of one hour, which a
battery bridges. A repair time under one hour counts as entered in the reliability diagram."""

from __future__ import annotations

import itertools
import math
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import joint_outages, mc, rare_outages, rbd
from services.adequacy.occurrence import (
    MissingRepairTimeError,
    OutageRateError,
    missing_repair_time,
    refuse_missing_repair_time,
)

NAN, INF = float("nan"), float("inf")


def _site(carrier="own plant", **typed):
    """The finding's site: 3 x 10 MW at 5 %, 20 MW of load, a 12 MW / 48 MWh battery."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="h"))
    n.add("Bus", "site", v_nom=20.0)
    n.add("Load", "load", bus="site", p_set=20.0)
    names = ["a", "b", "c"]
    n.add("Generator", names, bus="site", carrier=carrier, p_nom=10.0)
    n.add("StorageUnit", "battery", bus="site", p_nom=12.0, max_hours=4.0)
    for column, value in {"outage_rate_value": 0.05, **typed}.items():
        n.generators[column] = value
    return n


@pytest.mark.parametrize(
    "rate, hours, missing",
    [
        (0.05, NAN, True),
        (0.05, None, True),
        (0.05, 0.0, True),
        (0.05, -3.0, True),
        (0.05, INF, True),
        (0.05, "soon", True),
        (0.05, 0.5, False),
        (0.0, NAN, False),  # never out: no outage to repair
        (NAN, NAN, False),  # refused for its rate
    ],
)
def test_when_a_repair_time_is_missing(rate, hours, missing):
    assert missing_repair_time(rate, hours) is missing


def test_the_refusal_names_the_units_and_says_what_to_do():
    refuse_missing_repair_time([])
    assert issubclass(MissingRepairTimeError, OutageRateError)
    lacks = "an outage rate but no repair time above 0 h. The simulation needs"
    for names, kind, start in (
        (["a"], "", f"“a” has {lacks}"),
        (["a", "b"], "", f"“a” and “b” have {lacks}"),
        (["a"], "import link", f"The import link “a” has {lacks}"),
        (
            (f"u{i}" for i in range(7)),
            "import link",
            "The import links “u0”, “u1”, “u2”, “u3”, “u4” and 2 more have",
        ),
    ):
        with pytest.raises(MissingRepairTimeError) as exc:
            refuse_missing_repair_time(names, kind)
        assert str(exc.value).startswith(start)
        whose = "its" if " has an outage rate" in str(exc.value) else "their"
        assert f"look too good. Enter {whose} “Mean time to repair” in hours." in str(
            exc.value
        )


@pytest.mark.parametrize("typed", [{}, {"mttr_hours": 0.0}, {"mttr_hours": INF}])
def test_the_simulation_refuses_units_without_a_repair_time_by_name(typed):
    with pytest.raises(
        MissingRepairTimeError,
        match="^“a”, “b” and “c” have an outage rate but no repair time",
    ):
        mc.snapshot_inputs(_site(**typed))


@pytest.mark.parametrize(
    "carrier, typed, hours",
    [
        ("gas", {}, 50.0),  # the library's, blank on the unit
        ("own plant", {"mttr_hours": 7.0}, 7.0),
    ],
)
def test_a_unit_with_a_repair_time_runs(carrier, typed, hours):
    units = mc.snapshot_inputs(_site(carrier, **typed)).units
    assert [u.mttr_hours for u in units] == [hours] * 3


@pytest.mark.parametrize(
    "typed",
    [
        {"outage_rate_value": 0.0},
        {"p_max_pu": 0.9, "p_max_pu_includes_outages": True},
    ],
    ids=["rate 0", "outages in the availability"],
)
def test_a_unit_that_is_never_drawn_out_needs_no_repair_time(typed):
    inputs = mc.snapshot_inputs(_site(**typed))
    assert [u.q for u in inputs.units] == [0.0] * 3


def test_the_screening_needs_no_repair_time():
    from services.adequacy.copt import fleet_and_residual

    units, _, _ = fleet_and_residual(_site())
    assert [u.q for u in units] == [0.05] * 3


def test_the_capacity_table_keeps_a_unit_without_a_repair_time_on_either_side():
    """It draws no outages: the site's fleet, and the grid's behind a link."""
    from services.solver_service import SolverConfig
    from services.adequacy.copt_endpoint import screened_scope
    from tests.test_adequacy_copt_site import _site as hub

    n = hub([(40.0, 0.05)], link=(20.0, 1.0, 0.02), supply=[(30.0, 0.1)], grid_load=5.0)
    _, whole, areas = screened_scope(n, SolverConfig())
    n.generators["mttr_hours"] = NAN
    _, inputs, zonal = screened_scope(n, SolverConfig())
    assert [(u.name, u.q) for u in inputs.units] == [(u.name, u.q) for u in whole.units]
    [area], [want] = zonal.areas, areas.areas
    assert [u.q for u in area.grid.units] == [u.q for u in want.grid.units] != []


def test_the_study_route_answers_422_with_the_names(client, install_network):
    install_network(_site())
    r = client.post("/api/results/mc", json={"draws": 100, "seed": 1})
    assert r.status_code == 422, r.text
    assert (
        "“a”, “b” and “c” have an outage rate but no repair time above 0 h"
        in r.json()["detail"]
    )


@pytest.mark.parametrize("side", ["hub", "grid"])
def test_a_hub_study_is_not_established_and_names_the_unit(side):
    from tests.test_energy_hub_common_mode import _freeze, _weak

    n = _weak()
    name = "base" if side == "hub" else "grid_supply"
    n.generators.at[name, "carrier"] = "own plant"
    n.generators.at[name, "outage_rate_value"] = 0.05
    n.generators.at[name, "mttr_hours"] = NAN
    frozen = _freeze(n)
    assert frozen.mc_inputs is None
    assert (
        f"“{name}” has an outage rate but no repair time above 0 h" in frozen.mc_error
    )


@pytest.mark.parametrize("side", ["base", "grid_supply"])
def test_a_sizing_loop_refuses_a_unit_on_either_side_of_the_connection(side):
    """The loops draw the grid's own outages too (E4-13)."""
    from services.adequacy.site_shortfall import read_loop
    from services.solver_service import SolverConfig
    from tests.test_energy_hub_common_mode import _weak

    n = _weak()
    fails = ["carrier", "outage_rate_value", "mttr_hours"]
    n.generators.loc[side, fails] = ["own plant", 0.05, NAN]
    with pytest.raises(MissingRepairTimeError, match=f"“{side}” has an outage rate"):
        read_loop(n, SolverConfig(), None)
    n.generators.at[side, "mttr_hours"] = 24.0
    frozen, _hub, _scope = read_loop(n, SolverConfig(), None)
    fleets = [frozen.mc_inputs, *(a.grid for a in frozen.zonal_inputs.areas)]
    assert side in {u.name for x in fleets if x for u in x.units}


def test_the_chain_refuses_what_reaches_it():
    with pytest.raises(MissingRepairTimeError, match="“x”"):
        mc.transition_probs(0.05, NAN, name="x")
    assert mc.transition_probs(0.0, NAN).p_fail == 0.0


def test_the_diagram_counts_a_short_repair_time_as_entered():
    """0.5 h at 0.1 %: 0.5 x 0.999 / 0.001 = 499.5 h between failures, not 999 h."""
    unit = rbd.Component("x", 0.001, 0.5, 10.0)
    lam, mu = rbd._rates(unit)
    assert (1 / lam, 1 / mu) == (pytest.approx(499.5), pytest.approx(0.5))
    assert lam / (lam + mu) == pytest.approx(0.001)  # the availability stays
    assert rbd._rates(rbd.Component("y", 0.0, 0.5, 10.0)) == (0.0, 2.0)
    assert rbd._rates(rbd.Component("y", 0.0, NAN, 10.0)) == (0.0, 1.0)
    long = rbd.Component("z", 0.05, 50.0, 10.0)
    assert math.isclose(1 / rbd._rates(long)[0], 950.0)


def test_a_unit_on_an_assumed_range_runs_and_a_typed_rate_beside_it_needs_its_hours(
    monkeypatch,
):
    """The range brings its own repair time; a typed rate does not take it."""
    from services.adequacy import assumed_ranges as A

    good, bad = A.End(1.0, 10.0), A.End(4.0, 100.0)
    monkeypatch.setattr(
        A,
        "CLASSES",
        {"mill": A.MachineClass("Mill", A.Range(good, bad), "p. 1", "p. 2")},
    )
    units = mc.snapshot_inputs(_site(outage_rate_value=NAN, outage_range="mill")).units
    assert [u.mttr_hours for u in units] == [100.0] * 3
    with pytest.raises(MissingRepairTimeError, match="“a”, “b” and “c”"):
        mc.snapshot_inputs(_site(outage_range="mill"))


@pytest.mark.parametrize("hours, ready", [(NAN, 3), (0.0, 0), (-1.0, 0), (5.0, 3)])
def test_the_readiness_check_counts_only_units_the_study_takes(hours, ready):
    from services.adequacy.eh_readiness import outage_scan

    n = _site("gas", mttr_hours=hours)
    n.storage_units["outage_rate_value"] = 0.01
    n.storage_units["mttr_hours"] = 0.0  # no study reads it
    by_class, missing, _ = outage_scan(n, [])
    assert by_class["Generator"] == ready
    assert by_class["StorageUnit"] == 1
    assert [m["name"] for m in missing] == ([] if ready else ["a", "b", "c"])


def test_a_supply_with_short_interruptions_shows_the_failures_it_was_entered_with():
    """The data centre's public supply: 0.487 h at 7.506e-6 is 0.135 interruptions a year, not 0.066."""
    from services.adequacy import fmeca, ram

    q = 7.506e-6
    tree = rbd.Series(
        "site",
        (
            rbd.Component("supply", q, 0.487, 10.0),
            rbd.Component("cable", 0.001, 24.0, 10.0),
        ),
    )
    [supply, _, _] = ram.block_ram(tree)
    per_year = 8760 * q / (1 - q) / 0.487
    assert per_year == pytest.approx(0.135, abs=5e-4)
    assert supply.mttr_h == pytest.approx(0.487)
    assert supply.mtbf_h == pytest.approx(8760 / per_year)
    assert supply.inherent == pytest.approx(1 - q)
    [row] = [
        r
        for r in fmeca.fmeca_rows(tree, critical_peak_mw=10.0, voll_eur_per_mwh=None)
        if r["name"] == "supply"
    ]
    assert row["occurrence_per_year"] == pytest.approx(per_year)


def test_a_shared_failure_counts_a_short_repair_as_entered():
    """Beta 0.1 on units of 0.5 h and 4 h, both at 1 %. Failures per hour 0.01/0.99/r; the event has their mean rate
    times beta and their mean repair time, 2.25 h."""
    from services.adequacy import common_cause as cc

    units = {
        "a": rbd.Component("a", 0.01, 0.5, 10.0),
        "b": rbd.Component("b", 0.01, 4.0, 10.0),
    }
    group = cc.CommonCauseGroup("g", "gas_supply", ("a", "b"), 0.1)
    odds = 0.01 / 0.99
    scaled, [event] = cc._split_all([group], units, lambda g: g.members)
    x = 0.1 * odds * (1 / 0.5 + 1 / 4) / 2 * 2.25
    assert event.mttr_hours == pytest.approx(2.25)
    assert event.q == pytest.approx(x / (1 + x))
    assert scaled["a"] == pytest.approx(0.9 * odds / (1 + 0.9 * odds))


def test_a_member_that_never_fails_has_no_say_in_the_shared_events_repair_time():
    """A rate of 0 needs no hours; a blank read as 1 h would halve the event's 50 h."""
    from services.adequacy import common_cause as cc

    units = {
        "never": rbd.Component("never", 0.0, NAN, 10.0),
        "b": rbd.Component("b", 0.05, 50.0, 10.0),
    }
    group = cc.CommonCauseGroup("g", "gas_supply", ("never", "b"), 0.1)
    _, [event] = cc._split_all([group], units, lambda g: g.members)
    assert event.mttr_hours == 50.0
    # beta x the members' mean rate x the repair time: 0.1 x (0 + 0.05/0.95/50) / 2 x 50.
    x = 0.1 * 0.05 / 0.95 / 2
    assert event.q == pytest.approx(x / (1 + x))
    units["b"] = rbd.Component("b", 0.0, NAN, 10.0)
    _, [event] = cc._split_all([group], units, lambda g: g.members)
    assert event.q == 0.0


@pytest.mark.parametrize(
    "q, repair, step, p_fail, p_repair, share",
    [
        # MTTF 0.5 x 0.98 / 0.02 = 24.5 h: 1 / 24.5 = 0.0408, out 0.0408 / 1.0408 of the time.
        (0.02, 0.5, 1.0, 0.040816, 1.0, 0.039216),
        # MTTF 2 x 0.4 / 0.6 = 1.33 h, more than one failure a step of 3 h: out at least the 0.6 entered.
        (0.6, 2.0, 3.0, 1.0, 0.666667, 0.6),
        # MTTF 2 h in a step of 3 h: 1 of 2 steps, above the 0.5 / 2.5 = 0.2 entered.
        (0.2, 0.5, 3.0, 1.0, 1.0, 0.5),
    ],
)
def test_a_repair_shorter_than_the_step_never_gives_less_time_out(
    q, repair, step, p_fail, p_repair, share
):
    t = mc.transition_probs(q, repair, step_h=step)
    assert (t.p_fail, t.p_repair, t.q) == pytest.approx(
        (p_fail, p_repair, share), rel=1e-4
    )
    assert t.q >= q - 1e-12


def test_a_link_that_the_study_leaves_out_needs_no_hours_for_its_common_outage():
    from services.adequacy.eh_stages import _common_mode_entry

    links = pd.DataFrame({"common_mode_rate": [0.01]}, index=["poc"])
    counted = _common_mode_entry(links, "poc", islanded=False, left_out=False)
    assert counted["_no_repair"] is True
    entry = _common_mode_entry(links, "poc", islanded=False, left_out=True)
    assert not {"_bad", "_no_repair"} & set(entry) and entry["applied"] is False
    assert "not modelled" in entry["reason"]


@pytest.mark.parametrize(
    "rate, hours, missing, short",
    [
        (0.01, None, True, False),
        (0.01, 0.0, True, False),
        (0.01, 0.5, False, True),
        (0.01, 1.0, False, False),
        (0.0, None, False, False),
        (None, None, False, False),
    ],
)
def test_an_older_study_with_a_common_outage_reads_out_of_date(
    rate, hours, missing, short
):
    from services.adequacy import study_rules

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", ["a", "b"])
    n.add("Link", "poc", bus0="a", bus1="b")
    n.links["common_mode_rate"] = NAN if rate is None else rate
    if hours is not None:
        n.links["common_mode_mttr_hours"] = hours
    assert study_rules.rate_without_repair_time({}, n) is missing
    assert study_rules.repair_shorter_than_a_step({}, n) is short


def test_a_link_still_at_0_mw_is_refused_only_where_the_study_draws_its_outages():
    """The sizing loops keep a link at 0 MW, because a later round may build it."""
    from services.adequacy import eh_stages
    from tests.test_energy_hub_import_outages import OVERLAY, _weak_capped

    def scope(rate=0.03, **kw):
        n = _weak_capped(0.0)
        n.links.loc["import_poc", ["outage_rate_value", "mttr_hours"]] = [rate, NAN]
        return eh_stages.hub_fleet_scope(n, OVERLAY, keep_zero_capacity=True, **kw)

    with pytest.raises(MissingRepairTimeError, match="import_poc"):
        scope()
    left_out = {
        "import_links": ["import_poc"],
        "removed_buses": ["grid"],
        "excluded_import_links": [{"link": "import_poc", "reason": "not counted"}],
    }
    for kw in (
        {"sample_links": False},
        {"boundary": left_out},
        {"rate": 1.5},
        {"rate": 0.0},
    ):
        [link] = scope(**kw).link_models
        assert link.model == "islanded", kw


# ── what came with the run-up, the plants and the joint outages ───────────


SHORT = {"q": 0.05, "mttr_hours": 0.25}
#: Fails every 4.75 h as entered, so an hour after an hour in service with 1 / 4.75.
DRAWN = 1.0 / (1.0 + 4.75)


def _plant(**kw):
    from services.adequacy.copt import CoptUnit

    values = {**SHORT, "shares": (0.5, 0.3, 0.2), **kw}
    return CoptUnit(name="plant", capacity_mw=10.0, basis="unavailability", **values)


@pytest.mark.parametrize("step", [None, 2.0])
def test_a_short_repair_is_out_as_often_before_the_counted_steps_as_in_them(step):
    unit = SimpleNamespace(name="u", **SHORT)
    steps, first = 12, 6
    lengths = None if step is None else np.full(steps, step)
    out = np.empty((steps, 200_000), dtype=bool)
    stream = np.random.default_rng(np.random.SeedSequence(3))
    mc._unit_chain(
        stream,
        unit,
        steps,
        out.shape[1],
        (("ALL", 0, steps),),
        out,
        lengths,
        run_up=((0, first),),
    )
    hours = step or 1.0
    share = mc.transition_probs(**SHORT, step_h=hours).q
    assert share == pytest.approx(hours / (hours + 4.75))
    assert (~out).mean(axis=1) == pytest.approx(np.full(steps, share), abs=0.005)


def test_a_rare_outage_line_counts_the_time_that_is_drawn():
    chain = SimpleNamespace(name="u", **SHORT)
    line = SimpleNamespace(levels=(), chain=chain)
    inputs = SimpleNamespace(
        periods=(("a", 0, 2), ("b", 2, 4)), step_h=np.array([1.0, 1.0, 1.0, 3.0])
    )
    assert rare_outages._out_of_time(line, inputs, 0) == pytest.approx(DRAWN)
    # The largest one where the steps differ.
    assert rare_outages._out_of_time(line, inputs, 1) == pytest.approx(3.0 / 7.75)
    inputs.step_h = None
    assert rare_outages._out_of_time(line, inputs, 1) == pytest.approx(DRAWN)


def test_links_with_short_repairs_are_out_together_for_the_time_that_is_drawn():
    links = [("a", 0.05, 0.25), ("b", 0.05, 0.25)]
    both = rare_outages._together(links)
    assert (both.q, both.mttr_hours) == (pytest.approx(DRAWN**2), 1.0)
    # With repairs of a step or more it is the entered one.
    long = rare_outages._together([("a", 0.05, 4.0), ("b", 0.02, 2.0)])
    assert long.q == pytest.approx(0.05 * 0.02)
    assert long.mttr_hours == pytest.approx(1.0 / (1.0 - 0.75 * 0.5))
    # In steps of two hours: back within a step with 1 - 0.5 x 0.
    wide = rare_outages._together([("a", 0.05, 4.0), ("b", 0.02, 2.0)], np.full(5, 2.0))
    assert (wide.q, wide.mttr_hours) == (pytest.approx(0.001), pytest.approx(2.0))


def test_outages_that_rarely_come_together_count_the_time_that_is_drawn():
    unit = SimpleNamespace(name="u", **SHORT)
    assert joint_outages._chain(unit, None).out(None) == pytest.approx(DRAWN)
    mixed = joint_outages._chain(unit, np.array([1.0, 3.0]))
    assert mixed.out(None) == pytest.approx(3.0 / 7.75)


@pytest.mark.parametrize("hours", [float("nan"), 0.0, 0.25, 1.0])
def test_a_figure_without_drawn_outages_keeps_a_plants_entered_share(hours):
    from services.adequacy import copt, plant_chain

    plant = _plant(mttr_hours=hours)
    for levels in (copt.unit_levels(plant), plant_chain.states_at(plant, 0)):
        out = sum((1.0 - part) * chance for part, chance in levels)
        assert out == pytest.approx(SHORT["q"])


def test_the_simulation_draws_a_plants_units_as_often_as_entered():
    from services.adequacy import plant_chain

    law = plant_chain.law_at(_plant(), 3, 0)
    assert law.stationary @ np.arange(4) / 3 == pytest.approx(DRAWN)
    with pytest.raises(MissingRepairTimeError):
        plant_chain.law_at(_plant(mttr_hours=float("nan")), 3, 0)


@pytest.mark.parametrize("lengths", [None, [1.0, 3.0, 1.0, 0.5, 3.0, 1.0]])
@pytest.mark.parametrize("hours", [0.25, 2.0, 40.0])
def test_an_outage_in_the_steps_that_count_has_the_chance_that_is_drawn(hours, lengths):
    """E4-38 counts an outage only where the unit reaches a load: every path of the chain, summed."""
    q, serves = 0.05, np.array([False, True, False, False, True, True])
    step = [
        mc.transition_probs(q, hours, step_h=d) for d in lengths or [1.0] * len(serves)
    ]
    never = 0.0
    for path in itertools.product([True, False], repeat=len(serves)):
        if not all(up for up, counts in zip(path, serves) if counts):
            continue
        chance = 1.0 - step[0].q if path[0] else step[0].q
        for t, was, now in zip(step, path, path[1:]):
            down = t.p_fail if was else 1.0 - t.p_repair
            chance *= 1.0 - down if now else down
        never += chance
    step_h = None if lengths is None else np.array(lengths)
    found = rare_outages.serving_chance(q, hours, serves, step_h)
    assert found == pytest.approx(1.0 - never, rel=1e-9)
    # In every step: the chance that a draw holds an outage at all.
    always = rare_outages.serving_chance(q, hours, serves | True, step_h)
    assert always == pytest.approx(
        rare_outages.touch_probability(q, hours, len(serves), step_h), rel=1e-9
    )
