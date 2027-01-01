# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The campus draft and the finance case agree on what stands before the plan."""

import pandas as pd
import pypsa
import pytest
from services.results.baseline import plan_baseline

from gridspine.producers.campus import _existing_mw

CASES = {
    "typed_free": dict(p_nom=8.0, overnight_cost=0.0),
    "untyped_no_cost": dict(p_nom=8.0),
    "untyped_with_annual_cost": dict(p_nom=8.0, capital_cost=5e4),
    "typed_with_cost": dict(p_nom=8.0, overnight_cost=4e5),
    "typed_free_with_annual_cost": dict(
        p_nom=8.0, overnight_cost=0.0, capital_cost=5e4
    ),
    "may_grow": dict(p_nom=3.0, p_nom_extendable=True, p_nom_opt=9.0),
    "may_grow_later": dict(
        p_nom=3.0, p_nom_extendable=True, p_nom_opt=9.0, build_year=2035
    ),
    "may_grow_from_the_start": dict(
        p_nom=3.0, p_nom_extendable=True, p_nom_opt=9.0, build_year=2027
    ),
}
EXPECTED = dict(zip(CASES, (8.0, 8.0, 0.0, 0.0, 8.0, 3.0, None, 3.0)))


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize("comp", ["Generator", "StorageUnit", "Link"])
def test_the_draft_and_the_finance_case_agree_on_what_stands(comp, staged):
    n = pypsa.Network()
    if staged:
        hours = pd.date_range("2027-01-01", periods=2, freq="h")
        n.set_snapshots(pd.MultiIndex.from_product([[2027, 2035], hours]))
        n.investment_periods = [2027, 2035]
    else:
        n.set_snapshots(pd.date_range("2027-01-01", periods=2, freq="h"))
    n.add("Bus", ["a", "b"])
    ends = dict(bus0="a", bus1="b") if comp == "Link" else dict(bus="a")
    for name, kw in CASES.items():
        n.add(comp, name, **ends, **kw)
    plan = plan_baseline(n, [(comp, name) for name in CASES])
    finance = {name: 0.0 for name in CASES}
    finance.update({name: 8.0 for _, name in plan.kept})
    finance.update({name: mw for _, name, mw in plan.fixed})
    table = {
        "Generator": "generators",
        "StorageUnit": "storage_units",
        "Link": "links",
    }[comp]
    draft = {name: _existing_mw(n, table, name) for name in CASES}
    assert draft == finance
    assert draft == {**EXPECTED, "may_grow_later": 0.0 if staged else 3.0}
