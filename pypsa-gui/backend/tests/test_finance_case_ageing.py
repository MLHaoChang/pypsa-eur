"""E5-21: the ageing of solar and wind in the investment case, worked by hand.

The sites are off the grid: one diesel at `FUEL` EUR per MWh, a flat 1 MW load,
four hours, and solar with 0, 0 to 1 per unit of output. So what ageing costs is
the solar energy that was used and is lost, times the fuel price.
"""
from __future__ import annotations

import dataclasses
from datetime import date

import pandas as pd
import pypsa
import pytest

from services.results import ageing as A
from services.finance.engine import run_case
from services.results import baseline as B
from tests.test_finance_case_adapter import _fin
from tests.test_value_flow_reconciliation import _solve

pytestmark = pytest.mark.live_solve

FUEL = 100.0
RATE = 0.02
YEARS = 10
COD = date(2030, 1, 1)
#: The loss at the point: half of what is lost in year 10.
HALF = 0.5 * (1.0 - (1.0 - RATE) ** (YEARS - 1))


@pytest.fixture(autouse=True)
def _fresh_cache():
    B.clear_cache()
    A.clear_cache()
    yield
    B.clear_cache()
    A.clear_cache()


def _site(*, solar_mw=1.0, shape=(1.0, 1.0, 0.5, 0.0), new=True):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "b")
    n.add("Load", "load", bus="b", p_set=1.0)
    n.add("Generator", "diesel", bus="b", p_nom=2.0, marginal_cost=FUEL,
          overnight_cost=0.0, discount_rate=0.07)
    n.add("Generator", "pv", bus="b", p_nom=solar_mw, p_max_pu=list(shape),
          overnight_cost=1000.0 if new else 0.0, discount_rate=0.07)
    # The connection a value-flow config must name; too dear to use, nothing is bought.
    n.add("Bus", "grid")
    n.add("Link", "import", bus0="grid", bus1="b", p_nom=0.001, marginal_cost=1e6)
    owners = [{"asset_id": a, "component": "Generator", "owner": "site"} for a in ("diesel", "pv")]
    com = {"poc_link": "import", "value_flows": {"template": "single_owner", "externals": [
        "retailer", "dso", "tso", "market", "tax_authority", "capex_supplier", "om_contractor"],
        "participants": [{"id": "site", "name": "Site", "role": "site_owner"}],
        "asset_owners": owners}}
    return n, com


def _run(n, com, *, rate=RATE):
    import routers.results as R
    from services.results.finance_case import baseline_plan, build_finance_case

    n, cfg = _solve(n, com)
    fin = _fin(annualise=True, analysis_years=YEARS, cod_by_asset={"pv": COD, "diesel": COD},
               degradation_by_asset={"pv": rate, "diesel": 0.0})
    plan = baseline_plan(n, cfg)
    base = B.solve_baseline(n, cfg, plan) if plan.needed else None
    return build_finance_case(n, cfg, fin, result_df=R._result_df, baseline=base)


def _year_cost(case, year):
    """What ageing takes off the incremental operating cash in operating `year`."""
    a, b = run_case(_without_ageing(case)), run_case(case)
    i = list(a.tl.years).index(2030 + year - 1)
    return float(a.op_incremental["net"][i] - b.op_incremental["net"][i])


def _without_ageing(case):
    def strip(templates):
        return tuple(dataclasses.replace(t, lines=tuple(
            ln for ln in t.lines if not ln.key.startswith("ageing"))) for t in templates)

    return dataclasses.replace(case, templates=strip(case.templates),
                               counterfactual=strip(case.counterfactual))


def _expected(used_mwh_per_day, year):
    """Fuel for the solar energy used and lost in operating `year`, the four
    hours annualised, at the price of that year (2 % a year from 2030):
    straight through the half-loss point."""
    loss = 1.0 - (1.0 - RATE) ** (year - 1)
    return used_mwh_per_day * loss * FUEL * (8760.0 / 4.0) * 1.02 ** (year - 1)


def test_off_grid_new_solar_costs_the_fuel_for_the_energy_lost(reset_backend):
    case = _run(*_site())
    # Used 2.5 MWh of solar in the four hours; nothing was spilled.
    assert _year_cost(case, 1) == pytest.approx(0.0, abs=1.0)
    assert _year_cost(case, YEARS) == pytest.approx(_expected(2.5, YEARS), rel=1e-4)


def test_off_grid_spare_solar_is_lost_for_free(reset_backend):
    # 2 MW of solar: hours 1 and 2 give 2 MW against 1 MW of load (spare), hour 3 0.5 MW.
    case = _run(*_site(solar_mw=2.0, shape=(1.0, 1.0, 0.25, 0.0)))
    assert _year_cost(case, YEARS) == pytest.approx(_expected(0.5, YEARS), rel=1e-4)
