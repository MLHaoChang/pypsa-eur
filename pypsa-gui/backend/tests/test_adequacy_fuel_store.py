# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The site's shared fuel store as one event of the adequacy simulation
(``common_cause.with_fuel_store``). Expected values are worked by hand: the
store fails 0.05 times a year for 24 h, 1.2 h a year."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import common_cause as cc
from services.adequacy import copt, elcc, mc, mc_zonal

Q_STORE = 1.2 / 8761.2  # rate x repair time over a year plus itself


def _unit(name, q=0.0, mw=10.0, **kw):
    return copt.CoptUnit(name, mw, q, mttr_hours=24.0, **kw)


def _fleet(*units, load=10.0, hours=8760):
    return mc.MCInputs(
        units=units,
        residual=np.full(hours, load),
        weights=np.ones(hours),
        periods=(("ALL", 0, hours),),
    )


def _diesel(inputs):
    return dict.fromkeys((u.name for u in inputs.units), "diesel")


def _raised(inputs, times):
    """``(inputs, factor)``: the store ``times`` as often out of order, and what to divide the difference by."""
    *entered, store = inputs.common_cause
    q = 1.2 * times / (8760 + 1.2 * times)
    events = (*entered, replace(store, q=q))
    return replace(inputs, common_cause=events), q / store.q


def _lole(inputs, draws=400):
    return float(mc.simulate(inputs, draws=draws, seed=4)[0].mean())


def test_diesels_alone_lose_the_hours_the_store_is_out():
    """3 x 10 MW that never fail, 10 MW of load: only the store can stop them, 1.2 h a year."""
    fleet = _fleet(_unit("A"), _unit("B"), _unit("C"))
    got, notes = cc.with_fuel_store(fleet, _diesel(fleet))
    (event,) = got.common_cause
    assert event.members == (0, 1, 2) and event.mttr_hours == 24.0
    assert event.q == pytest.approx(Q_STORE, rel=1e-12)
    assert _lole(fleet) == 0.0
    often, factor = _raised(got, 100)
    assert _lole(often) / factor == pytest.approx(1.2, rel=0.06)
    assert notes == (
        "One fuel store on site is counted for A, B, C: while it is out, all of them are. "
        "On-site fuel storage and transfer: 0.05 failures a year, 24 h each (assumed).",
    )


@pytest.mark.parametrize("carrier", ["gas", "CCGT", "biogas", "solar", "Hydro"])
def test_a_site_without_fuel_on_site_is_left_as_it_is(carrier):
    fleet = _fleet(_unit("A", 0.02), _unit("B", 0.02))
    got, notes = cc.with_fuel_store(fleet, dict.fromkeys("AB", carrier))
    assert got is fleet and notes == ()


def test_a_fleet_without_units_is_left_as_it_is():
    fleet = _fleet()
    assert cc.with_fuel_store(fleet, {}) == (fleet, ())


def test_a_single_diesel_hangs_on_the_store_too():
    fleet = _fleet(_unit("A"))
    got, _ = cc.with_fuel_store(fleet, {"A": " Diesel "})
    assert got.common_cause[0].members == (0,)
    often, factor = _raised(got, 100)
    assert _lole(often) / factor == pytest.approx(1.2, rel=0.06)


def test_other_units_run_on_while_the_store_is_out():
    fleet = _fleet(_unit("sun"), _unit("A"), _unit("line"), _unit("B"), load=20.0)
    carriers = {"sun": "solar", "A": "diesel", "line": "gas", "B": "oil"}
    got, notes = cc.with_fuel_store(fleet, carriers)
    assert got.common_cause[0].members == (1, 3)
    often, _ = _raised(got, 100)
    assert _lole(often) == 0.0  # sun and line carry the 20 MW
    assert _lole(replace(often, residual=np.full(8760, 20.1))) > 0.0
    assert notes[1] == (
        "The units run on different fuels (diesel, oil). One store is assumed for all of them."
    )


def _entered(inputs, *members):
    group = cc.CommonCauseGroup("gas", "gas_supply", members, 0.5)
    return cc.mc_inputs(inputs, [group])


def test_a_unit_in_a_group_and_on_the_store_is_down_while_either_is():
    """Up only while the unit, the entered event and the store all are: (1 - qu)(1 - qa)(1 - qs)."""
    fleet = _fleet(_unit("A", 0.2), _unit("B", 0.2), _unit("C", 0.2))
    grouped = _entered(fleet, "A", "B")
    got, notes = cc.with_fuel_store(grouped, {"A": "gas", "B": "diesel", "C": "diesel"})
    often, _ = _raised(got, 1000)
    qa, qs = (e.q for e in often.common_cause)
    qu = got.units[1].q
    states = mc.sample_unit_states(
        often.units, 8760, 200, 3, common_cause=often.common_cause
    )
    up = states.mean(axis=(1, 2))
    assert up[0] == pytest.approx((1 - qu) * (1 - qa), abs=0.004)
    assert up[1] == pytest.approx((1 - qu) * (1 - qa) * (1 - qs), abs=0.004)
    assert up[2] == pytest.approx(0.8 * (1 - qs), abs=0.004)
    summed = mc.sample_capacity(
        often.units, 8760, 200, 3, common_cause=often.common_cause
    )
    assert np.array_equal(summed, 10.0 * states.sum(axis=0))
    assert notes[1] == (
        "B: the entered group “gas” and the fuel store are both counted. If they are the "
        "same cause, the shortfall is counted too high."
    )


def test_the_store_changes_no_other_draw():
    """Each unit and the entered event draw what they drew: a path differs only where the store is out."""
    fleet = _entered(
        _fleet(_unit("A", 0.2), _unit("B", 0.2), _unit("C", 0.2)), "A", "B"
    )
    got, _ = cc.with_fuel_store(fleet, dict(zip("ABC", ("diesel", "diesel", "gas"))))
    often, _ = _raised(got, 1000)
    assert got.common_cause[0] == fleet.common_cause[0]
    before, after = (
        mc.sample_unit_states(x.units, 8760, 20, 3, common_cause=x.common_cause)
        for x in (fleet, often)
    )
    assert np.array_equal(before[2], after[2])
    assert not (after & ~before).any()
    lost = before & ~after
    assert lost[0].any() and lost[1].any()
    # one event for both: where the store takes A out, B is out as well
    assert not (lost[0] & after[1]).any() and not (lost[1] & after[0]).any()


def test_the_units_keep_their_own_failures():
    fleet = _fleet(_unit("A", 0.05), _unit("B", 0.03))
    got, _ = cc.with_fuel_store(fleet, _diesel(fleet))
    assert got.units is fleet.units


def test_the_order_is_entered_groups_first_then_the_store_once():
    fleet = _fleet(_unit("A", 0.05), _unit("B", 0.05))
    got, _ = cc.with_fuel_store(fleet, _diesel(fleet))
    with pytest.raises(
        cc.CommonCauseError, match="already carry the site's fuel store"
    ):
        cc.with_fuel_store(got, _diesel(fleet))
    with pytest.raises(cc.CommonCauseError, match="already carry common-cause events"):
        _entered(got, "A", "B")
    both, _ = cc.with_fuel_store(_entered(fleet, "A", "B"), _diesel(fleet))
    assert [e.kind for e in both.common_cause] == ["gas_supply", cc.FUEL_STORE]


def test_an_entered_group_with_the_stores_name_is_not_the_store():
    name = "On-site fuel storage and transfer"
    fleet = _fleet(_unit("A", 0.05), _unit("B", 0.05))
    group = cc.CommonCauseGroup(name, "shared_switchgear", ("A", "B"), 0.1)
    got, notes = cc.with_fuel_store(cc.mc_inputs(fleet, [group]), _diesel(fleet))
    assert [e.name for e in got.common_cause] == [name, name] and len(notes) == 1


@pytest.mark.parametrize(
    "blank", [{}, {"B": None, "C": float("nan")}, {"B": "", "C": " "}]
)
def test_a_unit_without_a_carrier_is_named(blank):
    fleet = _fleet(_unit("A"), _unit("B"), _unit("C"))
    with pytest.raises(cc.CommonCauseError, match="No carrier given for B, C:") as err:
        cc.with_fuel_store(fleet, {"A": "diesel", **blank})
    assert err.value.kind == "cc_unit_without_carrier"


def test_a_carrier_the_library_does_not_know_is_named():
    fleet = _fleet(_unit("A"), _unit("B"), _unit("C"))
    said = (
        "B: whether a unit with the carrier “Biomass” needs fuel stored on site is not "
        "known, so it is taken as not on the store."
    )
    carriers = {"A": "diesel", "B": " Biomass", "C": "solar"}
    got, notes = cc.with_fuel_store(fleet, carriers)
    assert got.common_cause[0].members == (0,) and notes[1:] == (said,)
    # also where no unit is on the store
    assert cc.with_fuel_store(fleet, {**carriers, "A": "gas"}) == (fleet, (said,))


def test_a_unit_with_its_outages_in_its_profile_goes_down_with_the_store():
    fleet = _fleet(_unit("A", profile=np.full(8760, 0.9), outages_in_availability=True))
    got, _ = cc.with_fuel_store(fleet, _diesel(fleet))
    often, _ = _raised(got, 1000)
    assert set(
        np.unique(
            mc.sample_capacity(
                often.units, 8760, 20, 3, common_cause=often.common_cause
            )
        )
    ) == {0.0, 9.0}


def test_the_two_area_engine_draws_a_store_as_the_one_area_engine():
    hub, _ = cc.with_fuel_store(_fleet(_unit("A")), {"A": "diesel"})
    two = mc_zonal.simulate_zonal_blocks(
        mc_zonal.ZonalInputs(hub=hub, areas=()), draws=40, seed=0
    )
    one = mc._simulate_blocks(hub, draws=40, seed=0)
    assert two.keys() == one.keys()
    for label in one:
        assert np.array_equal(two[label], one[label])


def test_a_firm_credit_baseline_with_the_store_is_another_baseline():
    fleet = _entered(_fleet(_unit("A", 0.05), _unit("B", 0.05)), "A", "B")
    got, _ = cc.with_fuel_store(fleet, _diesel(fleet))
    fewer, _ = cc.with_fuel_store(fleet, {"A": "gas", "B": "diesel"})
    keys = {
        elcc.baseline_key(x, draws=10, seed=0, cov_target=0.1, max_draws=10, batch=10)
        for x in (fleet, got, fewer)
    }
    assert len(keys) == 3
