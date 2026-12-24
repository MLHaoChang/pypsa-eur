"""An owned plant without a build year has its fixed cost in every period it runs in (E1-47).

The solve ran it from the first period on, while the investment case had it in no period and charged nothing.
"""

from __future__ import annotations

import copy
from datetime import date

import pytest

from services.results.finance_case import network_rules
from tests.test_finance_case_adapter import OWNED, _case, _fin
from tests.test_value_flow_reconciliation import _commercial, _network, _solve


def _site(build_year, *, multi=True):
    n = _network(multi=multi)
    n.generators.loc["pv", ["build_year", "lifetime"]] = [build_year, 25.0]
    n.storage_units.loc["bess", ["build_year", "lifetime"]] = [2030, 25.0]
    return n


@pytest.mark.live_solve
@pytest.mark.parametrize("build_year", [0, 2030])
def test_the_case_has_the_fixed_cost_in_both_periods(reset_backend, build_year):
    n, cfg = _solve(
        _site(build_year),
        _commercial(copy.deepcopy(OWNED), contracts=[]),
        multi=True,
    )
    assert n.generators.at["pv", "p_nom_opt"] == pytest.approx(60.0)
    start = date(2030, 1, 1)
    case = _case(
        n,
        cfg,
        _fin(
            annualise=True,
            cod_by_asset={"pv": start, "bess": start},
            financial_close=date(2029, 1, 1),
        ),
    )
    fixed = [
        sum(x.amount for x in t.lines if x.key == "asset:fom:Generator:pv")
        for t in case.templates
    ]
    assert fixed == pytest.approx([-300_000.0, -300_000.0])


def test_a_saved_case_reads_out_of_date_where_the_plant_was_in_no_period():
    assert network_rules(_site(0)) == {"years_in_service": 1}
    assert network_rules(_site(2030)) == {}
    assert network_rules(_site(0, multi=False)) == {}
