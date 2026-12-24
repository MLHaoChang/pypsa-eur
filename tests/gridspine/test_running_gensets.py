"""
Which gensets run at an hour (owner, 2026-12-22, GRID-DIESEL-RUNNING-1): one
marked as always running, or one that delivers power in the hour. A genset
under linearised unit commitment keeps its share's 0.5 threshold.

Oracles: ``frequency.cold_gensets`` on ``test_island_flow``'s campus, whose
GEN1 is rated 10 MW, so the 0.1 % tolerance is 0.01 MW.
"""

import math

import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import frequency as F
from gridspine.static import island_hours as IH
from tests.gridspine.test_island_flow import rows, spec


def unit_rows(online):
    return pd.DataFrame({"unit_id": ["GEN1"], "online": [online]})


@pytest.mark.parametrize(
    "online, p_mw, runs",
    [
        (0.0, 5.0, True),  # not marked as always running, but it delivers
        (0.0, 0.0, False),  # idle
        (0.0, 0.0101, True),  # either side of 0.1 % of 10 MW
        (0.0, 0.0099, False),
        (1.0, 0.0, True),  # marked as always running
        (0.3, 3.0, False),  # a commitment share: its threshold, not its dispatch
        (0.49, 4.0, False),
        (0.5, 0.0, True),
        (math.nan, 5.0, True),  # no state in the table: the dispatch
        (math.nan, 0.0099, False),
    ],
)
def test_a_genset_runs_when_marked_or_delivering(online, p_mw, runs):
    camp = build_campus(spec())
    assert F.cold_gensets(camp, rows(gen=p_mw), unit_rows(online)) == (
        set() if runs else {"GEN1"}
    )


def test_without_the_unit_table_the_dispatch_decides():
    camp = build_campus(spec())
    assert F.cold_gensets(camp, rows(gen=0.0101)) == set()
    assert F.cold_gensets(camp, rows(gen=0.0099)) == {"GEN1"}


def test_a_genset_not_built_in_the_period_never_runs_on_its_dispatch():
    camp = build_campus(spec())
    r = rows(gen=5.0)
    r.loc[r["unit_id"] == "GEN1", "status"] = 0
    assert F.cold_gensets(camp, r, unit_rows(0.0)) == {"GEN1"}


def test_the_islanding_short_circuit_case_keeps_a_delivering_genset():
    camp = build_campus(spec())
    assert "GEN1" in IH.island_cases(camp, rows(gen=1.62), unit_rows(0.0))["islanding"]
    assert (
        "GEN1" not in IH.island_cases(camp, rows(gen=0.0), unit_rows(0.0))["islanding"]
    )


@pytest.mark.parametrize("p_mw, runs", [(0.0026, True), (0.0024, False)])
def test_a_genset_of_several_units_runs_from_a_share_of_one_unit(p_mw, runs):
    """0.1 % of one 2.5 MW unit, not of the 10 MW genset."""
    s = spec()
    s["campus"]["units"]["GEN1"]["island"]["unit_mw"] = {
        "value": 2.5,
        "source": "assumed",
    }
    got = F.cold_gensets(build_campus(s), rows(gen=p_mw), unit_rows(0.0))
    assert got == (set() if runs else {"GEN1"})


def test_an_output_rounded_above_the_running_units_leaves_no_room_up_and_none_below_zero():
    """2.0005 units' output on 2 units: held at 0 MW up, never forced down."""
    g = F.Unit(
        "G",
        "genset",
        5.00125,
        5.0,
        r=0.04,
        h=1.5,
        step_mw=2.5,
        ramp_mw_per_s=1.0,
        unit_mw=2.5,
    )
    assert F._genset_bounds(g, 1.0)[1] == 0.0
    big = F.Unit(
        "H", "genset", 1.0, 5.0, s_n=6.0, r=0.04, h=1.5, step_mw=2.5, ramp_mw_per_s=1.0
    )
    tr = F.simulate([F.dataclasses.replace(g, s_n=6.0), big], F.step(1.0), t_end=2.0)
    assert abs(tr.dp["G"]).max() == 0.0
