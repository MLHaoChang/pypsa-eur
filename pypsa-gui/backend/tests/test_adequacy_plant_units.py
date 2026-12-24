# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A generator row that stands for several units (E4-56), in the outage table and in the simulation."""

import dataclasses

import numpy as np
import pandas as pd
import pytest

from services.adequacy import copt, mc
from services.adequacy.copt import CoptUnit

HOURS = pd.RangeIndex(8760)
ONES = pd.Series(1.0, index=HOURS)


def _plant(parts=4, mw=40.0, *, joint="", name="plant", **kw):
    shares = (1.0 / parts,) * parts if parts > 1 else ()
    return CoptUnit(
        name=name,
        capacity_mw=mw,
        q=0.1,
        mttr_hours=50.0,
        shares=shares,
        joint=joint,
        **kw,
    )


def _screen(units, load):
    residual = pd.Series(float(load), index=HOURS) if np.isscalar(load) else load
    return copt.screening_analysis(units, residual, weights=ONES, voll=1.0)


@pytest.mark.parametrize("load, hours", [(40.0, 3012.564), (30.0, 458.148)])
def test_the_table_counts_each_unit(load, hours):
    assert _screen([_plant()], load)["metrics"]["lole_hours"] == pytest.approx(
        hours, abs=1e-6
    )
    single = [_plant(1, 10.0, name=f"g{i}") for i in range(4)]
    apart, one = (_screen(units, load)["metrics"] for units in (single, [_plant()]))
    for key in ("lole_hours", "eue_mwh"):
        assert apart[key] == pytest.approx(one[key], rel=1e-9)


def test_one_unit_is_as_before():
    assert _screen([_plant(1)], 40.0)["metrics"]["lole_hours"] == pytest.approx(876.0)


def test_a_plant_with_an_hourly_availability_equals_its_units_apart():
    rng = np.random.default_rng(3)
    profile = rng.uniform(0.3, 1.0, 8760)
    load = pd.Series(rng.uniform(5.0, 45.0, 8760), index=HOURS)
    apart = [_plant(1, 10.0, name=f"g{i}", profile=profile) for i in range(4)]
    one = _screen([_plant(profile=profile)], load)
    many = _screen(apart, load)
    assert one["metrics"]["eue_mwh"] == pytest.approx(
        many["metrics"]["eue_mwh"], rel=1e-9
    )
    assert one["metrics"]["lole_hours"] == pytest.approx(
        many["metrics"]["lole_hours"], rel=1e-9
    )


def test_the_failure_mode_counts_every_units_failures():
    (one,) = _screen([_plant()], 40.0)["rows"]
    occ = one["failure_mode"]["occurrence_per_year"]
    assert occ == pytest.approx(4 * 8760 * 0.1 / 50.0)
    assert one["delta_eue_mwh"] == pytest.approx(0.1 * 40.0 * 8760)


# ── the simulation ───────────────────────────────────────────────────────


def _drawn(units, draws=400, hours=8760, **kw):
    return mc.sample_capacity(units, hours, draws, 7, **kw)


@pytest.mark.parametrize("joint", ["", "mean", "high"])
@pytest.mark.parametrize("load", [40.0, 30.0])
def test_the_simulation_agrees_with_the_table(joint, load):
    plant = _plant(joint=joint)
    short = (_drawn([plant]) < load - 1e-9).sum(axis=1)
    error = short.std(ddof=1) / np.sqrt(len(short))
    want = _screen([plant], load)["metrics"]["lole_hours"]
    assert abs(short.mean() - want) < 3.5 * error
    assert error < 0.03 * want


def test_an_odd_sized_unit_in_the_simulation():
    plant = dataclasses.replace(
        _plant(mw=36.67), shares=tuple(x / 36.67 for x in (10.0, 10.0, 10.0, 6.67))
    )
    levels = np.unique(np.round(_drawn([plant], 50), 6))
    want = {round(k * 10.0 + odd, 6) for k in range(4) for odd in (0.0, 6.67)}
    assert set(levels) <= want and len(levels) >= 7


def test_units_start_the_year_as_often_down_as_later():
    up = _drawn([_plant(joint="high")], 40_000, 2) / 10.0
    law = copt.unit_levels(_plant(joint="high"))
    for part, chance in law:
        seen = np.mean(np.isclose(up[:, 0], 4 * part))
        assert abs(seen - chance) < 4 * np.sqrt(chance * (1 - chance) / 40_000)


def test_a_plant_leaves_the_draws_of_the_others_alone():
    other = _plant(1, 5.0, name="other")
    with_one = _drawn([_plant(1), other], 20, exclude={0})
    with_four = _drawn([_plant(joint="high"), other], 20, exclude={0})
    assert np.array_equal(with_one, with_four)


def test_steps_of_several_hours_keep_the_time_out_of_service():
    plant = _plant(joint="high")
    up = _drawn([plant], 2000, 200, step_h=np.full(200, 24.0))
    assert up.mean() == pytest.approx(36.0, abs=0.15)


def test_a_plant_built_over_the_years_has_whole_units():
    """Two of the four units stand in the first period: 2 x 10 MW, not 4 x 5 MW."""
    index = pd.MultiIndex.from_product(
        [[2030, 2035], range(4380)], names=["period", "timestep"]
    )
    built = np.repeat([20.0, 40.0], 4380)
    plant = _plant(joint="high", capacity_series=built, builds_up=True)
    load = pd.Series(np.repeat([15.0, 35.0], 4380), index=index)
    got = copt.screening_analysis(
        [plant], load, weights=pd.Series(1.0, index=index), voll=1.0
    )
    two, four = (
        copt.unit_levels(
            dataclasses.replace(plant, shares=(1 / m,) * m, capacity_mw=10.0 * m)
        )
        for m in (2, 4)
    )
    want = {2030: 4380 * (1 - two[-1][1]), 2035: 4380 * (1 - four[-1][1])}
    hours = {p: x["lole_hours"] for p, x in got["metrics"]["by_period"].items()}
    assert hours == pytest.approx(want, rel=1e-9)
    up = _drawn([plant], 600, periods=(("2030", 0, 4380), ("2035", 4380, 8760)))
    assert set(np.unique(np.round(up[:, :4380], 9))) == {0.0, 10.0, 20.0}
    short = (up < load.to_numpy() - 1e-9).reshape(600, 2, 4380).sum(axis=2)
    for k, p in enumerate((2030, 2035)):
        assert abs(short[:, k].mean() - want[p]) < 3.5 * short[:, k].std(
            ddof=1
        ) / np.sqrt(600)


def test_a_row_of_twelve_units_takes_the_largest_surveyed_group():
    """The survey ends at eight: what takes all of the eight takes the whole row of twelve."""
    from services.adequacy.joint_unit_failures import joint_shares

    twelve, eight = joint_shares(12, "run"), joint_shares(8, "run")
    assert twelve.group == 8
    assert set(twelve.by_size) == {1, 2, 3, 4, 5, 6, 7, 12}
    assert dict(twelve.of_one())[12] == pytest.approx(dict(eight.of_one())[8])
    assert sum(k * x for k, x in twelve.by_size.items()) == pytest.approx(12)
    plant = _plant(12, 120.0, joint="mean")
    out = [_screen([plant], load)["metrics"] for load in (120.0, 1.0)]
    # Each unit is out 10 % of the time, whatever fails together.
    short = [out[0]["eue_mwh"] / 8760, out[1]["lole_hours"]]
    assert short[0] == pytest.approx(12.0, rel=1e-6)
    # All twelve at once: 1e-12 of the year were they independent.
    assert out[1]["lole_hours"] > 1e6 * 8760 * 1e-12
    drawn = (_drawn([plant]) < 90.0 - 1e-9).sum(axis=1)
    error = drawn.std(ddof=1) / np.sqrt(len(drawn))
    want = _screen([plant], 90.0)["metrics"]["lole_hours"]
    assert abs(drawn.mean() - want) < 3.5 * error


def test_two_rows_of_two_fail_independently_and_one_row_of_four_does_not():
    """One spare unit. The two rows' hours are those of two separate laws; the one row's joint failures cost more."""
    from services.adequacy import plant_chain

    rows = [_plant(2, 20.0, joint="high", name=x) for x in ("a", "b")]
    one = _plant(4, 40.0, joint="high")
    two = _screen(rows, 30.0)["metrics"]["lole_hours"]
    down = plant_chain.unit_law(rows[0]).stationary  # of one row: 0, 1 or 2 out
    both = np.convolve(down, down)
    assert two == pytest.approx(8760 * both[2:].sum(), rel=1e-9)
    assert _screen([one], 30.0)["metrics"]["lole_hours"] > two
    short = (_drawn(rows) < 30.0 - 1e-9).sum(axis=1)
    assert abs(short.mean() - two) < 3.5 * short.std(ddof=1) / np.sqrt(len(short))


def test_many_plants_with_an_hourly_availability_stay_within_the_states_allowed():
    """Eight plants of four units would need 5^8 passes: the largest are mixed exactly, the rest is named."""
    profile = np.linspace(0.5, 1.0, 8760)
    fleet = [_plant(mw=40.0 + i, name=f"p{i}", profile=profile) for i in range(8)]
    split = copt.split_fleet(fleet)
    assert [u.name for u in split.mixed] == ["p7", "p6", "p5", "p4", "p3", "p2"]
    assert [u.name for u in split.netted] == ["p1", "p0"]
    note = copt.fidelity_note(split)
    assert "beyond the exact cap of 16,384 outage states (p1, p0)" in note
    singles = [dataclasses.replace(u, shares=()) for u in (*fleet, fleet[0])]
    split = copt.split_fleet(singles)
    assert (len(split.mixed), len(split.netted)) == (8, 1)


def test_the_units_that_stand_at_each_step():
    from services.adequacy import plant_chain

    built = np.array([0.0, 5.0, 10.0, 20.0, 40.0])
    plant = _plant(capacity_series=built, builds_up=True)
    assert [plant_chain.units_built(plant, h) for h in range(5)] == [0, 1, 1, 2, 4]
    # Without whole units added over time, a changed capacity is a changed rating.
    rated = dataclasses.replace(plant, builds_up=False)
    assert plant_chain.units_built(rated, 1) == 4
    assert plant_chain.units_built(_plant(builds_up=True), 0) == 4
    parts = copt.block_fleet([plant, _plant(2, name="b", capacity_series=built)], 3, 4)
    assert [len(u.shares) for u in parts] == [2, 2]
    assert copt.block_fleet([plant], 0, 1) == []
    assert copt.block_fleet([rated], 3, 4)[0].shares == (0.25,) * 4


@pytest.mark.parametrize("mw, load", [(2.0, 1.5), (10.0, 7.5), (1.2, 0.9)])
def test_units_of_a_fraction_of_a_megawatt_are_not_smeared(mw, load):
    """Four units, one spare: the same hours as 4 x 10 MW against 30 MW."""
    analysis = _screen([_plant(mw=mw)], load)
    assert analysis["metrics"]["lole_hours"] == pytest.approx(458.148, abs=1e-3)
    assert analysis["dist"].delta_mw < 1.0


def test_the_tables_step_is_finer_only_where_the_units_need_it():
    assert copt.table_step([_plant(1, 36.67)]) == 1.0
    assert copt.table_step([_plant()]) == 1.0
    assert copt.table_step([_plant(mw=2.0)]) == 0.5
    assert copt.table_step([_plant(3, 10.0)]) == 0.01  # 3.33… fits none
    huge = _plant(3, 1_000_000.0)
    assert copt.table_step([huge]) == 1.0


def test_a_plant_built_over_the_years_has_whole_units_behind_a_grid_link_too():
    from services.adequacy.mc_zonal import _grid_surfaces

    built = np.repeat([20.0, 40.0], 100)
    plant = _plant(capacity_series=built, builds_up=True)
    need = np.full(200, 20.0)
    periods = ((1, 0, 100), (2, 100, 200))
    chance = _grid_surfaces([plant], [need], periods)[0][0]
    two = _screen([_plant(2, 20.0)], 20.0)["metrics"]["lole_hours"] / 8760
    assert chance[0] == pytest.approx(two)
    assert chance[150] < 0.01


def test_a_battery_beside_a_grid_connection_does_not_stand_in_for_one_unit():
    """The battery rule (revision 7) reads a plant's units: one of four out is a failure, all four up is none."""
    hours = 2000
    grid = np.full(hours, 10.0)
    battery = mc.StorageSpec(name="battery", p_nom_mw=10.0, e_nom_mwh=1e6, eff_store=1.0, eff_dispatch=1.0)  # fmt: skip
    plain = mc.MCInputs(
        units=(_plant(),),
        residual=np.full(hours, 50.0) - grid,
        weights=np.ones(hours),
        periods=(("ALL", 0, hours),),
        nyears=1.0,
    )
    held = dataclasses.replace(plain, storage=(battery,), import_firm=(("grid", grid),))

    def short(inputs, **kw):
        return mc.simulate(inputs, draws=100, seed=3, **kw)[0]

    assert np.array_equal(short(held), short(plain))
    assert short(held, battery_help=True).mean() < 0.5 * short(plain).mean()
