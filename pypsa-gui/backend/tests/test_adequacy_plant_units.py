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


def _plant(parts=4, mw=40.0, *, joint="", name="plant", q=0.1, **kw):
    shares = (1.0 / parts,) * parts if parts > 1 else ()
    return CoptUnit(
        name=name,
        capacity_mw=mw,
        q=q,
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


def _eight_plants():
    """Eight plants of four 10 MW units at 0.9 and 1.0 in turn (GK A2's case), over a day."""
    profile = np.where(np.arange(24) % 2, 0.9, 1.0)
    return [
        _plant(name=f"p{i}", q=0.08, joint="mean", profile=profile) for i in range(8)
    ]


def test_many_plants_with_an_hourly_availability_are_added_up_and_none_is_averaged():
    """Eight plants would need 5^8 states. Their units give 9 or 10 MW, so whole megawatts hold the exact answer."""
    fleet = _eight_plants()
    hours = short = 0.0
    for unit_mw in (9, 10):
        plant = np.zeros(4 * unit_mw + 1)
        for up, chance in copt.unit_levels(fleet[0]):
            plant[round(4 * up) * unit_mw] += chance
        exact = np.ones(1)
        for _ in fleet:
            exact = np.convolve(exact, plant)
        hours += 4380 * exact[:200].sum()
        short += 4380 * (exact[:200] * (200 - np.arange(200))).sum()
    out = copt.screening_analysis(
        fleet, pd.Series(np.full(24, 200.0)), weights=pd.Series(np.full(24, 365.0)), voll=0.0
    )  # fmt: skip
    assert out["metrics"]["lole_hours"] == pytest.approx(hours, rel=1e-6)
    assert out["metrics"]["eue_mwh"] == pytest.approx(short, rel=1e-6)
    # At their expected output the last plants hid most of it: 0.07 h where 0.89 h is right.
    assert hours == pytest.approx(0.8875, abs=1e-4)
    assert out["fidelity_note"].endswith(
        "the COPT adds them up hour by hour, in fine steps of their output."
    )


def test_the_hourly_sum_agrees_with_going_through_every_state(monkeypatch):
    """Totals and every row of the ranking, beside a table and with availabilities that fit no step."""
    rng = np.random.default_rng(5)
    fleet = [
        _plant(p, mw, name=f"p{i}", joint=j, profile=rng.uniform(0.2, 1.0, 300))
        for i, (p, mw, j) in enumerate(
            [(4, 37.3, "mean"), (3, 21.9, ""), (1, 25.0, ""), (2, 18.4, "high")]
        )
    ]
    table = [_plant(1, 30.0, name="t0"), _plant(1, 20.0, name="t1")]
    load = pd.Series(rng.uniform(20.0, 95.0, 300))
    weights = pd.Series(rng.uniform(0.0, 3.0, 300))

    def run():
        out = copt.screening_analysis(table + fleet, load, weights=weights, voll=0.0)
        return out["metrics"], {r["name"]: r["delta_eue_mwh"] for r in out["rows"]}

    exact, ranked = run()
    monkeypatch.setattr(copt, "MAX_STATES", 1)
    assert copt.too_many_states(fleet)
    summed, rows = run()
    for key in ("lole_hours", "eue_mwh"):
        assert summed[key] == pytest.approx(exact[key], rel=2e-3)
    assert summed != exact
    assert rows.keys() == ranked.keys()
    for name, mwh in ranked.items():
        assert rows[name] == pytest.approx(mwh, rel=2e-3), name


def test_the_hourly_sum_holds_a_table_far_larger_than_the_plants(monkeypatch):
    """Twenty 100 MW units in steps of 10 MW beside one plant of 40 MW; and no load asks for nothing."""
    rng = np.random.default_rng(2)
    dist = copt.build_copt(
        [_plant(1, 100.0, name=f"t{i}") for i in range(20)], delta_mw=10.0
    )
    plant = [_plant(4, 40.0, profile=rng.uniform(0.2, 1.0, 200))]
    load = rng.uniform(1500.0, 1950.0, 200)

    def run():
        always_up = copt.mixture_hourly(dist, load, plant, fixed_up=frozenset({0}))
        return [*copt.mixture_surfaces(dist, [load], plant)[0], *always_up]

    exact = [x.sum() for x in run()]
    monkeypatch.setattr(copt, "MAX_STATES", 1)
    assert [x.sum() for x in run()] == pytest.approx(exact, rel=5e-3)
    assert exact[0] > exact[2]
    assert copt.mixture_surfaces(dist, [], plant) == []


def test_the_grid_side_reads_every_threshold_off_one_sum(monkeypatch):
    from services.adequacy import mc_zonal

    fleet, loads = _eight_plants(), [np.full(24, x) for x in (200.0, 230.0)]
    made = []
    real = copt._HourlySum
    monkeypatch.setattr(copt, "_HourlySum", lambda *a: made.append(1) or real(*a))
    surfaces = mc_zonal._grid_surfaces(fleet, loads, (("ALL", 0, 24),))
    assert made == [1]
    for load, (chance, short) in zip(loads, surfaces):
        alone = copt.mixture_hourly(copt.build_copt([]), load, fleet)
        assert chance == pytest.approx(alone[0], rel=1e-9)
        assert short == pytest.approx(alone[1], rel=1e-9)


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
    assert copt.table_step([_plant(1, 36.67)]) == 0.01  # E4-44: one unit's size counts too
    assert copt.table_step([_plant()]) == 1.0
    assert copt.table_step([_plant(mw=2.0)]) == 0.5
    assert copt.table_step([_plant(3, 10.0)]) == 0.001  # 3.33… fits none: the finest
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
