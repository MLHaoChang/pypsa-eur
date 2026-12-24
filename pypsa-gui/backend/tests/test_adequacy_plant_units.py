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
