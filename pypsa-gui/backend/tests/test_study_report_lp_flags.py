"""
assistant-assurance 27: the decision report's LP-path "not available" flags.

`build_decision_report` (`services/study/report.py`) states two economics facts
priced at the LP's bus duals: `lcos_incl_charging` (the battery's asset
economics row) and `market_revenue_at_duals` (the case's). On an LP, a figure
that is missing is null with its reason, and a figure that is there is shown.
On a MIP, both are withheld with the solve's price limit.
"""

from __future__ import annotations

import pytest

from harness.solve_validity import DUALS_NOT_MARGINAL
from models.study import MarketRevenueAtDuals
from tests.test_u2_wp8b_gate_conditions import _stored_case


def _case(market: MarketRevenueAtDuals | None):
    case = _stored_case()
    return case.model_copy(
        update={"engine": "finance_engine", "market_revenue_at_duals": market}
    )


def _economics(case, detail: dict):
    from services.study import report as R
    from tests.test_study_decision_report import (
        LIB,
        Q,
        _att,
        _findings,
        _ledger,
        _rob,
        _study,
    )

    oid = case.option_id
    atts = [
        _att(o, 3e5 if o == oid else 1e5) for o in ("bess_1h", "bess_2h", "bess_4h")
    ]
    report = R.build_decision_report(
        R.ReportInputs(
            study=_study(),
            question=Q.BESS_AT_SITE,
            findings=_findings(atts, _rob(oid, (4e5, 2e5))),
            cases={oid: case},
            ledger=_ledger(),
            tariff=LIB.tariffs["de_industrial_illustrative"],
            details={oid: detail},
        )
    )
    econ = report.sections["economics"]
    assert econ.status == "ok", econ.note
    return econ.facts


def _battery_row(lcos):
    from services.study import packs

    return {"storage_units": [{"name": packs.BATTERY_NAME, "lcos_eur_per_mwh": lcos}]}


_MARKET = MarketRevenueAtDuals(annual_value=1234.5, by_asset={"battery": 1234.5})


@pytest.mark.parametrize("econ", [None, {"storage_units": []}, {"generators": []}])
def test_an_lp_without_a_battery_asset_economics_row_has_no_lcos_with_the_reason(econ):
    detail = {} if econ is None else {"asset_economics": econ}
    fact = _economics(_case(_MARKET), detail)["lcos_incl_charging"]
    assert fact.value is None
    assert fact.unavailable == "asset_economics_row_missing"


def test_an_lp_with_its_battery_row_shows_the_lcos_unflagged():
    fact = _economics(_case(_MARKET), {"asset_economics": _battery_row(87.5)})[
        "lcos_incl_charging"
    ]
    assert fact.value == 87.5 and fact.unavailable is None


def test_an_lp_whose_market_revenue_was_not_computed_is_null_with_the_reason():
    fact = _economics(_case(None), {"asset_economics": _battery_row(87.5)})[
        "market_revenue_at_duals"
    ]
    assert fact.value is None
    assert fact.unavailable == "not_computed"


def test_an_lp_with_its_market_revenue_shows_it_unflagged():
    fact = _economics(_case(_MARKET), {"asset_economics": _battery_row(87.5)})[
        "market_revenue_at_duals"
    ]
    assert fact.value == 1234.5 and fact.unavailable is None


def test_an_lp_with_a_zero_market_revenue_shows_the_judged_zero():
    zero = MarketRevenueAtDuals(annual_value=0.0, by_asset={"battery": 0.0})
    fact = _economics(_case(zero), {})["market_revenue_at_duals"]
    assert fact.value == 0.0 and fact.unavailable is None


def test_a_mip_withholds_both_with_the_price_limit_even_when_the_figures_exist():
    facts = _economics(
        _case(_MARKET),
        {"asset_economics": _battery_row(87.5), "price_limit": DUALS_NOT_MARGINAL},
    )
    for key in ("lcos_incl_charging", "market_revenue_at_duals"):
        assert facts[key].value is None
        assert facts[key].unavailable == DUALS_NOT_MARGINAL
