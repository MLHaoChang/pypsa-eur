# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The units on offer and the shortfall of a set of them, from one common set of draws (integrated design P0)."""

import json
import math
from pathlib import Path

import numpy as np
import pytest

import project_templates.eh_templates as T
from services.adequacy import mc
from services.integrated_design import contracts as C
from services.integrated_design import reliability as R
from services.integrated_design.candidates import offer, round_size, upfront_per_mw
from services.integrated_design.search import Stopped, offers, search
from services.solver_service import SolverConfig

DC = "eh_datacenter"
TR2 = "site_transformer (2)"
HOURS = 168


def island(template):
    f = Path(T.__file__).parent / template / "island_config.json"
    return json.loads(f.read_text()) if f.is_file() else None


@pytest.fixture(scope="module")
def dc():
    return offer(T.BUILDERS[DC](), SolverConfig(), island(DC))


@pytest.fixture(scope="module")
def dc_fleet(dc):
    return R.fleet_of(dc.network, SolverConfig(), dc.members)


def small(pockets=(), units=None, load=10.0, stores=()):
    """One bus, a week, each hour standing for 52 of a year."""
    units = units or [mc_unit("g1", 10.0, 0.1), mc_unit("g2", 10.0, 0.1)]
    return mc.MCInputs(
        units=tuple(units),
        residual=np.full(HOURS, load),
        weights=np.full(HOURS, 8760 / HOURS),
        periods=(("ALL", 0, HOURS),),
        storage=tuple(stores),
        nyears=1.0,
    )


def mc_unit(name, mw, q, mttr=12.0):
    from services.adequacy.copt import CoptUnit

    return CoptUnit(name=name, capacity_mw=mw, q=q, mttr_hours=mttr)


def pocket(*feeders, load=4.0, stores=()):
    return mc.PocketSpec("crit", tuple(feeders), np.full(HOURS, load), stores=stores)


def test_the_offer_reads_generator_battery_and_second_transformer(dc):
    by = {c.id: c for c in dc.candidates}
    assert set(by) == {"genset_new", "bess_new", TR2}
    assert (by["genset_new"].unit_size, by["genset_new"].max_units) == (10.0, 4)
    assert (by["bess_new"].unit_size, by["bess_new"].max_units) == (5.0, 6)
    assert by[TR2].kind == "transformer" and by[TR2].max_units == 1
    assert by[TR2].outage_rate == pytest.approx(0.0062 * 336 / 8760)
    assert by[TR2].sources["capex_eur"].kind == C.ASSUMED
    assert "stops at 40 MVA" in by[TR2].sources["capex_eur"].text
    assert by[TR2].capex_eur == pytest.approx(1_360_800 * 2)
    for c in dc.candidates:
        assert {"unit_size", "capex_eur", "annual_cost_eur", "outage_rate"} <= set(
            c.sources
        )


def test_a_battery_costs_the_sum_of_its_power_and_energy_part(dc):
    n = T.BUILDERS[DC]()
    row = n.storage_units.loc["bess_new"]
    want = row.inv_power_overnight + row.max_hours * row.inv_energy_overnight
    bess = next(c for c in dc.candidates if c.id == "bess_new")
    assert bess.capex_eur == pytest.approx(5 * want)
    assert upfront_per_mw({"inv_power_overnight": math.nan}, 7.0) == 7.0


def test_what_is_not_offered_is_named(dc):
    assert [x.id for x in dc.left_out] == ["not_offered:bess_smoothing_new"]


def test_the_network_offered_from_is_not_changed_and_holds_every_unit(dc):
    n = T.BUILDERS[DC]()
    before = (n.generators.copy(), n.storage_units.copy(), n.links.copy())
    big = offer(n, SolverConfig(), island(DC)).network
    for old, new in zip(before, (n.generators, n.storage_units, n.links)):
        assert old.equals(new)
    assert set(dc.members["genset_new"]) <= set(big.generators.index)
    assert "genset_new" not in big.generators.index
    assert not big.generators.p_nom_extendable.any()
    assert "bess_smoothing_new" not in big.storage_units.index


def test_no_second_transformer_when_one_of_two_cannot_carry_the_load():
    n = T.BUILDERS[DC]()
    n.links.loc["site_transformer", "p_nom"] = 20.0
    got = offer(n, SolverConfig(), island(DC))
    assert TR2 not in {c.id for c in got.candidates}
    assert any("carries 20 MW" in x.text for x in got.left_out)


@pytest.mark.parametrize(
    "mw,size", [(7.0, 5.0), (0.83, 1.0), (14.9, 20.0), (1.3, 1.0), (80.0, 100.0)]
)
def test_an_assumed_unit_size_is_a_round_number(mw, size):
    assert round_size(mw) == pytest.approx(size)


def test_without_a_feeder_the_figures_are_the_plain_simulation():
    inp = small()
    fleet = R.Fleet(inp, (), {})
    got = fleet(C.UnitSet(), 1)
    lole, eue = mc.simulate(
        inp, draws=fleet.draws, seed=np.random.SeedSequence(0, spawn_key=(0,))
    )
    assert got.mean == pytest.approx(lole.mean())
    assert got.eens[0] == pytest.approx(eue.mean())
    assert got.low < got.mean < got.high


def test_a_unit_left_out_does_not_change_the_draws_of_the_others():
    three = [mc_unit(f"g{k}", 10.0, 0.1) for k in range(3)]
    fleet = R.Fleet(small(units=three), (), {"g": ("g1", "g2")})
    one = fleet(C.UnitSet(), 1).mean
    alone = R.Fleet(small(units=three[:1]), (), {})(C.UnitSet(), 1).mean
    assert one == pytest.approx(alone)
    assert fleet(C.UnitSet({"g": 1}), 1).mean < one


def test_the_known_part_of_a_feeder_is_exact_and_adds_no_noise():
    """A unit that never fails, behind a feeder out 1 % of the time: 87.6 h/yr, with no sampling error."""
    inp = small(units=[mc_unit("g1", 10.0, 0.0)])
    got = R.Fleet(inp, (pocket(("f", 0.01, 72.0)),), {})(C.UnitSet(), 1)
    assert got.mean == pytest.approx(87.6)
    assert got.eens[0] == pytest.approx(87.6 * 4.0)
    assert got.low == pytest.approx(87.6)
    assert [c.types for c in got.causes] == [("feeder",)]


def test_a_second_feeder_leaves_the_product_even_when_no_draw_holds_it():
    pair = pocket(("f", 0.01, 72.0), ("f2", 1e-5, 72.0))
    fleet = R.Fleet(small(units=[mc_unit("g1", 10.0, 0.0)]), (pair,), {"f2": ("f2",)})
    assert fleet(C.UnitSet(), 1).mean == pytest.approx(87.6)
    both = fleet(C.UnitSet({"f2": 1}), 1)
    assert both.mean == pytest.approx(8760 * 1e-7)
    assert both.high > both.mean


def test_the_causes_add_up_to_the_shortfall():
    got = R.Fleet(small(), (pocket(("f", 0.05, 24.0)),), {})(C.UnitSet(), 2)
    parts = {c.types: c.value for c in got.causes}
    assert set(parts) == {("feeder",), ("supply",), ("feeder", "supply")}
    assert math.fsum(parts.values()) == pytest.approx(got.mean, rel=0.01)


def test_a_battery_behind_the_feeder_lowers_the_shortfall():
    store = mc.StorageSpec("b", 4.0, 40.0, 1.0, 1.0)
    inp = small(units=[mc_unit("g1", 10.0, 0.0)], stores=(store,))
    spec = pocket(("f", 0.05, 24.0), stores=("b",))
    fleet = R.Fleet(inp, (spec,), {"b": ("b",)})
    without, with_ = fleet(C.UnitSet(), 1), fleet(C.UnitSet({"b": 1}), 1)
    assert without.mean == pytest.approx(438.0)
    assert with_.mean < 0.9 * without.mean


def test_no_shortfall_in_any_draw_is_never_a_range_of_zero():
    fleet = R.Fleet(small(units=[mc_unit("g1", 10.0, 0.0)]), (), {})
    got = fleet(C.UnitSet(), 1)
    assert (got.mean, got.low) == (0.0, 0.0)
    assert got.high == pytest.approx(3 * (8760 / HOURS) / fleet.draws)


def test_more_batches_keep_the_first_ones_and_narrow_the_range():
    fleet = R.Fleet(small(), (), {})
    one, four = fleet(C.UnitSet(), 1), fleet(C.UnitSet(), 4)
    assert four.batch_means[0] == one.mean == four.mean_of(1)
    assert four.mean == pytest.approx(four.mean_of(4))
    assert four.draws == 4 * one.draws
    assert four.high - four.low < 0.7 * (one.high - one.low)
    assert fleet(C.UnitSet(), 1) == one


def test_a_stopped_run_gives_no_figure():
    fleet = R.Fleet(small(), (), {}, stop=lambda: True)
    with pytest.raises(Stopped):
        fleet(C.UnitSet(), 1)


def test_a_project_with_several_periods_is_refused_with_the_reason():
    n = T.BUILDERS["eh_microgrid_staged"]()
    with pytest.raises(R.NotSupported, match="several investment periods"):
        R.fleet_of(n, SolverConfig(), {})


def test_the_transformer_dominates_the_data_centre_and_a_second_one_removes_it(
    dc_fleet,
):
    today, two = dc_fleet(C.UnitSet(), 1), dc_fleet(C.UnitSet({TR2: 1}), 1)
    assert {c.types: c.value for c in today.causes}[("feeder",)] > 40
    assert today.mean - two.mean == pytest.approx(43.8, abs=0.3)
    assert not any("does not sample" in x for x in dc_fleet.notes)


@pytest.mark.parametrize("limit", [20.0, 3.0])
def test_the_search_equals_brute_force_on_the_data_centre(dc, dc_fleet, limit):
    """All sets of up to two generators, one battery and the transformer, on the same draws."""
    top = {"genset_new": 2, "bess_new": 1, TR2: 1}
    sets = [
        o
        for o in offers(dc.candidates)
        if all(k <= top[c] for c, k in o.units.counts.items())
    ]
    best = next(o for o in sets if dc_fleet(o.units, 1).mean <= limit)
    got = search(sets, dc_fleet, limit, 1)
    assert got.chosen == best
    assert len(got.tried) < len(sets)
