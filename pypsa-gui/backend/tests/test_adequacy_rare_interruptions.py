# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Interruptions by outages too rare for the simulated years (integrated design, issue
04, part 3).
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from services.adequacy import mc_zonal
from services.adequacy import outage_frequency as of
from services.adequacy import rare_interruptions as ri
from services.adequacy.mc import BatchStopped, PocketSpec
from tests.test_adequacy_outage_frequency import (
    WEEK_W,
    _battery,
    _critical,
    _formula,
    _inputs,
    _rare,
    _unit,
)
from tests.test_adequacy_outage_frequency_areas import _behind_a_grid


def _row(inputs, **kw):
    got = of.interruptions(inputs, **{"seed": 1, "draws": 1000, **kw})
    return got, got["by_period"]["ALL"][of.ALL_LOAD]


@pytest.mark.parametrize(
    "per_year, mttr, battery, hours, draws",
    [
        (1 / 650, 48.0, 0, 168, 300),
        (1 / 650, 48.0, 4, 168, 1000),
        (1 / 65, 1178.5, 0, 168, 1000),
        (1 / 65, 1178.5, 4, 168, 1000),
        (1 / 65, 1178.5, 4, 8760, 100),
    ],
)
def test_a_rare_outage_has_a_line_a_little_above_the_formula(
    per_year, mttr, battery, hours, draws
):
    x = _inputs(
        [_rare(20.0, per_year, mttr)],
        [_battery(battery)] if battery else (),
        hours=hours,
        weight=8760.0 / hours,
    )
    got, row = _row(x, draws=draws)
    exact = _formula(per_year, mttr, battery)
    assert exact < row["upper_end_rare"] < 2.0 * exact
    assert got["rare_outages"] == [{"name": "gen", "kind": "unit", "simulated": True}]


def test_the_line_stands_on_the_upper_end_alone():
    often = _rare(20.0, 6.0, 24.0)
    x = _inputs([often, replace(_rare(20.0, 1 / 65, 100.0), name="b")], load=30.0)
    got, row = _row(x)
    assert [r["name"] for r in got["rare_outages"]] == ["b"]
    # Without the second unit's failures the same draws of the first remain.
    sure = replace(x.units[1], q=0.0)
    none, bare = _row(replace(x, units=(often, sure)))
    assert none["rare_outages"] == [] and "upper_end_rare" not in bare
    assert row["range"][1] > bare["range"][1] + 0.9 * _formula(1 / 65, 100.0)
    assert row["range"][0] == pytest.approx(bare["range"][0], rel=0.05)


def test_an_outage_that_costs_nothing_costs_no_more_than_unseen_ones_do():
    """Two units that each carry the load: the rare one's outage alone is harmless."""
    x = _inputs([_rare(20.0, 1 / 65, 100.0), _unit("b", 20.0)])
    _, row = _row(x)
    chance = 1 / 65 / 8760 * (168 + 100)
    # None of 1,000 draws with that outage has an interruption.
    assert 0.0 < row["upper_end_rare"] < 2.0 * chance * WEEK_W * 3.7 / 1000


def test_beyond_the_most_simulations_a_line_is_the_most_one_outage_gives(monkeypatch):
    x = _inputs([_rare(20.0, 1 / 65, 100.0)])
    monkeypatch.setattr(ri, "MAX_EXTRA_RUNS", 0)
    got, row = _row(x)
    assert got["rare_outages"][0]["simulated"] is False
    chance = 1 / 65 / 8760 * (167 + 100)
    assert row["upper_end_rare"] == pytest.approx(WEEK_W * chance, rel=0.01)


def test_a_stopped_simulation_leaves_the_line_as_it_is(monkeypatch):
    x = _inputs([_rare(20.0, 1 / 65, 100.0)])
    real, calls = of.Count.new_batch, []

    def second_stops(self, *a, **kw):
        calls.append(1)
        if len(calls) == 2:
            raise BatchStopped
        return real(self, *a, **kw)

    monkeypatch.setattr(of.Count, "new_batch", second_stops)
    got, row = _row(x)
    assert len(calls) == 2
    assert got["rare_outages"][0]["simulated"] is False
    chance = 1 / 65 / 8760 * (167 + 100)
    assert row["upper_end_rare"] == pytest.approx(WEEK_W * chance, rel=0.01)


def test_a_period_in_which_the_unit_is_drawn_often_has_no_line():
    """336 h against 24 h, a unit that 60 draws of the long one hold."""
    unit = _rare(20.0, 1.0, 50.0)
    x = _inputs([unit], hours=360, periods=((2030, 0, 336), (2035, 336, 360)))
    weights = np.where(np.arange(360) < 336, 8760 / 336, 8760 / 24)
    got = of.interruptions(replace(x, weights=weights), draws=500, seed=1)
    long, short = (
        got["by_period"][y][of.ALL_LOAD]["upper_end_rare"] for y in (2030, 2035)
    )
    assert long == 0.0 < short


def test_the_critical_load_has_lines_of_its_own():
    """5 MW critical and 5 MW other load; the rare unit is half of the supply."""
    x = _inputs([_rare(5.0, 1 / 65, 100.0), _unit("b", 5.0)])
    got = of.interruptions(x, draws=1000, seed=1, critical=_critical(5.0, 5.0))
    row = got["by_period"]["ALL"]
    exact = _formula(1 / 65, 100.0)
    assert exact < row[of.CUT_FIRST]["upper_end_rare"] < 2 * exact
    assert row[of.CUT_LAST]["upper_end_rare"] < exact


@pytest.mark.parametrize("where", ["grid", "common", "pocket"])
def test_every_kind_of_rare_outage_has_a_line(where):
    q, mttr = 100.0 / (100.0 + 65 * 8760.0), 100.0
    if where == "pocket":
        # The hub lives on the pocket's unit, over one feeder.
        full = np.full(168, 20.0)
        p = PocketSpec(
            "it",
            (("feeder", q, mttr),),
            np.full(168, 1.0),
            units=("own",),
            feeder_mw=(full,),
            back_mw=(full,),
        )
        hub, areas = _inputs([_unit("own", 20.0)], pockets=(p,)), ()
    else:
        cm = (mc_zonal.CommonMode("poc", q, mttr, 0),) if where == "common" else ()
        plant = _unit("plant", 20.0, q if where == "grid" else 0.0, mttr)
        hub, areas = _behind_a_grid([plant], common=cm)
    got, row = _row(hub, areas=areas)
    exact = _formula(1 / 65, mttr)
    # The Link itself is rare too, one failure in 10^12 hours.
    assert exact < row["upper_end_rare"] < 2 * exact
    kinds = {"grid": "grid unit", "common": "common mode", "pocket": "feeder"}
    assert got["rare_outages"][0]["kind"] == kinds[where]


def test_the_weight_of_the_week_counts_once():
    x = _inputs([_rare(20.0, 1 / 65, 100.0)])
    ten = _inputs([_rare(20.0, 1 / 65, 100.0)], weight=10 * WEEK_W)
    assert _row(ten)[1]["upper_end_rare"] == pytest.approx(_row(x)[1]["upper_end_rare"])
