# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Coherence 07 (S19): the sized-design line checks each period's peak against that period's own limit,
never the overall peak against the largest limit or the first or last period's limit alone."""

import pandas as pd
import pypsa

from services.adequacy import eh_report as R
from services.reports import evidence as E

GRID_ROW = "Grid connection (import limit, not counted)"
PERIODS = [2027, 2035]


def _staged(limit_pu: dict[int, float], peak: dict[int, float]):
    """A 20 MW import link whose p_max_pu differs per period (limit = 20 x pu) and an import that peaks
    at ``peak[period]`` in it."""
    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([PERIODS, [0, 1]]))
    n.investment_periods = PERIODS
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", "site", carrier="AC")
    n.buses["eh_poc"] = [True, False]
    n.add("Generator", "grid_supply", bus="grid", carrier="grid", p_nom=500.0)
    n.add("Load", "it", bus="site", p_set=5.0)
    n.add("Link", "grid_import", bus0="grid", bus1="site", p_nom=20.0, p_max_pu=1.0)
    n.links["eh_role"] = ["grid_import"]
    n.links_t.p_max_pu = pd.DataFrame(
        {"grid_import": [limit_pu[p] for p in n.snapshots.get_level_values(0)]},
        index=n.snapshots,
    )
    n._objective = 1.0
    n.links_t.p0 = pd.DataFrame(
        {
            "grid_import": [
                peak[p] if i % 2 else 1.5
                for i, p in enumerate(n.snapshots.get_level_values(0))
            ]
        },
        index=n.snapshots,
    )
    return R.sizing_summary_from_network(n, {"archetype": "weak_flexible"})


def test_a_lower_period_over_its_own_limit_is_caught_though_the_overall_peak_is_under_the_largest_limit():
    # limits 15.5 / 18.0; peaks 17.9 / 12.3: the overall peak 17.9 is under 18.0, 2027 is over 15.5
    p = _staged({2027: 0.775, 2035: 0.9}, {2027: 17.9, 2035: 12.3})
    assert p["grid_connection_by_period"] == {"2027": 15.5, "2035": 18.0}
    assert p["connection_check"] == "exceeds"
    assert [b["period"] for b in p["grid_connection_breaches"]] == ["2027"]
    cell = dict(E._t_sizing(p).rows)[GRID_ROW]
    assert cell.startswith(
        "2027: peak import 17.9 MW of 15.5 MW · 2035: peak import 12.3 MW of 18.0 MW"
    )
    assert "exceeds the limit" in cell and "within each period's limit" not in cell


def test_the_last_period_over_its_own_limit_is_caught_though_the_first_is_within_its_own():
    # limits 15.5 / 18.0; peaks 12.1 / 18.7: the first period passes, the second fails
    p = _staged({2027: 0.775, 2035: 0.9}, {2027: 12.1, 2035: 18.7})
    assert p["connection_check"] == "exceeds"
    assert [b["period"] for b in p["grid_connection_breaches"]] == ["2035"]
    assert (
        "exceeds the limit" in dict(E._t_sizing(p).rows)[GRID_ROW].split("2035", 1)[1]
    )


def test_every_period_within_its_own_limit_reads_within_each_periods_limit():
    p = _staged({2027: 0.775, 2035: 0.9}, {2027: 15.3, 2035: 17.7})
    assert p["connection_check"] == "within"
    assert dict(E._t_sizing(p).rows)[GRID_ROW] == (
        "2027: peak import 15.3 MW of 15.5 MW · 2035: peak import 17.7 MW of 18.0 MW"
        " · within each period's limit"
    )
