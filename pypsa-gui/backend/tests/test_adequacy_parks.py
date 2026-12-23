# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Wind farms and solar parks on an assumed range (ASSUMED-RANGE-1, conditions of GK A2 of 23 December 2026)."""

import dataclasses
import math

import numpy as np
import pandas as pd
import pypsa
import pytest
from services.adequacy import assumed_ranges as R
from services.adequacy import mc
from services.adequacy import range_certificate as C
from services.adequacy.common_cause import SharedEvent as CommonCauseEvent
from services.adequacy.copt import CoptUnit, fleet_and_residual, is_typed_zero
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.rare_outages import rare_outages

H = 400


def _net(p_nom, cls="wind_farm", **more):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=H, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add(
        "Generator",
        "gas",
        bus="b",
        carrier="x",
        p_nom=8.0,
        outage_rate_value=0.05,
        mttr_hours=20.0,
    )
    n.add(
        "Generator", "park", bus="b", carrier="y", p_nom=p_nom, outage_range=cls, **more
    )
    n.add(
        "Generator",
        "late",
        bus="b",
        carrier="x",
        p_nom=3.0,
        outage_rate_value=0.1,
        mttr_hours=10.0,
    )
    return n


def _park(n):
    units, _residual, _w = fleet_and_residual(n)
    return next(u for u in units if u.name == "park")


def test_the_number_of_machines_rounds_down_and_is_at_least_one():
    size = R.CLASSES["wind_farm"].machine_mw
    assert size == 5.2
    assert [R.machines(mw, size) for mw in (0.0, 6.0, 10.3, 10.4, 51.9, 52.0)] == [
        1,
        1,
        1,
        2,
        9,
        10,
    ]
    assert R.machines(500.0, None) == R.machines(500.0, float("nan")) == 1


def test_a_small_park_keeps_its_rate_and_a_large_one_gives_up_the_share():
    out = R.CLASSES["wind_farm"].range.bad.out
    small = _park(_net(20.8))
    assert (small.machines, small.average_out, small.q) == (4, None, out)
    assert small.capacity_mw == 20.8
    large = _park(_net(52.0))
    assert (large.q, large.average_out) == (0.0, out)
    assert large.capacity_mw == pytest.approx(52.0 * (1 - 1.5 * 158 / 8760))
    assert not is_typed_zero(large)


def test_an_output_that_holds_its_outages_already_gets_neither():
    for mw in (20.8, 52.0):
        unit = _park(_net(mw, p_max_pu=0.5, p_max_pu_includes_outages=True))
        assert (unit.machines, unit.average_out, unit.q) == (1, None, 0.0)
        assert unit.capacity_mw == mw * 0.5


def test_a_typed_rate_makes_no_park():
    n = _net(52.0, outage_rate_value=0.03, mttr_hours=50.0)
    assert (_park(n).machines, _park(n).q) == (1, 0.03)


def test_the_other_units_keep_their_outages_whatever_the_number_of_machines():
    inputs = sampled_fleet(_net(20.8))
    event = (CommonCauseEvent(name="e", members=(0,), q=0.02, mttr_hours=30.0),)

    def others(k):
        units = tuple(
            dataclasses.replace(u, machines=k, capacity_mw=0.0)
            if u.name == "park"
            else u
            for u in inputs.units
        )
        return mc.sample_capacity(units, H, 60, 5, common_cause=event)

    assert np.array_equal(others(1), others(2))
    assert np.array_equal(others(1), others(9))


def test_the_machines_of_a_park_follow_the_exact_distribution():
    q, draws = 0.2, 4000
    unit = CoptUnit("p", 10.0, q, mttr_hours=5.0, machines=2)
    got = mc.sample_capacity((unit,), 24, draws, 1)
    for mw, share in ((0.0, q * q), (5.0, 2 * q * (1 - q)), (10.0, (1 - q) ** 2)):
        seen = (got[:, ::23] == mw).mean()
        assert abs(seen - share) < 4 * math.sqrt(share * (1 - share) / draws), mw


def test_a_common_cause_and_a_maintenance_window_take_every_machine():
    unit = CoptUnit("p", 12.0, 0.1, mttr_hours=5.0, machines=3)
    event = CommonCauseEvent(name="e", members=(0,), q=0.3, mttr_hours=6.0)
    window = np.zeros(H, dtype=bool)
    window[100:120] = True
    got = mc.sample_capacity(
        (unit,), H, 50, 3, common_cause=(event,), planned_out=((0, window),)
    )
    assert not got[:, 100:120].any()
    alone = mc.sample_capacity((unit,), H, 50, 3)
    assert set(np.unique(alone - got)) <= {0.0, 4.0, 8.0, 12.0}
    assert (got == 0.0).mean() > 0.25


def test_ten_machines_come_close_to_their_average_share():
    """The mean output of ten machines drawn one by one, beside the share taken off in every hour."""
    out = R.CLASSES["wind_farm"].range.bad.out
    n = _net(52.0)
    inputs = sampled_fleet(n)
    drawn = dataclasses.replace(
        inputs,
        units=tuple(
            dataclasses.replace(
                u, q=out, average_out=None, capacity_mw=52.0, machines=10
            )
            if u.name == "park"
            else u
            for u in inputs.units
        ),
    )
    mean = mc.sample_capacity(drawn.units, H, 400, 2).mean()
    assert mean == pytest.approx(
        mc.sample_capacity(inputs.units, H, 400, 2).mean(), rel=0.01
    )


def test_an_outage_of_any_machine_is_bounded_by_the_sum_over_them():
    inputs = sampled_fleet(_net(20.8))

    def at(k):
        units = tuple(
            dataclasses.replace(u, machines=k, q=1e-5, mttr_hours=50.0)
            for u in inputs.units
            if u.name == "park"
        )
        return rare_outages(dataclasses.replace(inputs, units=units), 500)[0]

    assert at(4).chance[0] == pytest.approx(4 * at(1).chance[0])
    assert at(4).hours[0] == pytest.approx(4 * at(1).hours[0])
    assert at(4).draws_needed == pytest.approx(at(1).draws_needed / 4, abs=1)
    marked = mc.with_certain_outage(
        CoptUnit("p", 8.0, 1e-6, mttr_hours=5.0, machines=4)
    )
    got = mc.sample_capacity((marked,), 50, 200, 1)
    assert (got.min(axis=1) == 6.0).all()


def test_each_case_of_a_study_keeps_the_park():
    n = _net(20.8)
    units = C.ranged_units(n)
    key = ("generators", "park")
    good = units[key][0].good
    for end in (good, units[key][0].bad):
        on_copy = _park(C.network_at(n, {key: end}))
        assert (on_copy.machines, on_copy.q) == (4, end.out)
    large = _net(52.0)
    typed = _park(C.network_at(large, {key: good}))
    inputs = C.fleet_at(sampled_fleet(large), {key: good})
    swapped = next(u for u in inputs.units if u.name == "park")
    assert typed.average_out == swapped.average_out == good.out
    assert typed.capacity_mw == pytest.approx(52.0 * (1 - good.out))
    assert swapped.capacity_mw == pytest.approx(typed.capacity_mw)


def test_the_reserve_margin_and_the_capacity_table_take_the_bad_case_off_once():
    from services.adequacy.copt import build_copt
    from services.solver.adequacy import firm_walk

    out = R.CLASSES["wind_farm"].range.bad.out
    for mw in (20.8, 52.0):
        n = _net(mw)
        row = next(m for m in firm_walk(n, {"b"}) if m["name"] == "park")
        assert (row["p_nom"], row["rate"]) == (mw, out)
        assert build_copt([_park(n)]).mean() == pytest.approx(mw * (1 - out))


def test_the_check_before_a_run_says_what_an_assumed_range_does_to_an_output_over_time():
    from services.validation_service import _check_profiled_occurrence_units

    n = _net(52.0)
    n.generators_t.p_max_pu["park"] = np.linspace(0.1, 0.9, H)
    (said,) = [
        i.message
        for i in _check_profiled_occurrence_units(n)
        if i.code == "profile_and_outage_modelled"
    ]
    assert "entered or assumed: park" in said
    assert "average share out of service taken off in every hour" in said
