"""
assistant-assurance 27: an LP case's market revenue that was not established is
never read as 0 in its operating years (GK B4 ruling 4).

`engine_adapter.option_case` writes each operating year's excluded
`market_revenue_at_duals` column. When the case's market revenue is not
established, the column is None with a reason: the run's price limit first, then
`_market`'s own reason (ADR-0001 makes one required; `not_computed` is the engine's
last guard). The column is excluded from the cash flow, so the cash flow, NPV and
IRR do not move. Year 0 is the build year's 0.0.
"""

from __future__ import annotations

import pytest

from harness.solve_validity import DUALS_NOT_MARGINAL
from models.study import MarketRevenueAtDuals

_MIP_RECORD = {
    "generators": [],
    "storage_units": [],
    "stores": [],
    "links": [],
    "price_limit": DUALS_NOT_MARGINAL,
}


def _view(monkeypatch, market: MarketRevenueAtDuals, **kw):
    from services.study import engine_adapter
    from tests.test_engine_adapter_case_golden import OPTIONS, _bundle

    monkeypatch.setattr(engine_adapter, "_market", lambda *a, **k: market)
    return _bundle(OPTIONS[0], **kw).view


def _operating(view):
    y0, *rest = view.years
    assert y0.market_revenue_at_duals == 0.0
    assert "market_revenue_at_duals" not in y0.unavailable
    assert rest
    return rest


@pytest.mark.parametrize(
    ("market", "kw", "reason"),
    [
        # rung 1: the run's price limit outranks the market's own reason
        (
            MarketRevenueAtDuals(
                annual_value=None,
                by_asset={},
                unavailable={"annual_value": "asset_economics_unavailable"},
            ),
            {"asset_economics": _MIP_RECORD},
            DUALS_NOT_MARGINAL,
        ),
        # rung 2: on an LP, the market's own reason
        (
            MarketRevenueAtDuals(
                annual_value=None,
                by_asset={},
                unavailable={"annual_value": "asset_economics_unavailable"},
            ),
            {},
            "asset_economics_unavailable",
        ),
    ],
    ids=["price_limit_wins", "market_reason"],
)
def test_a_market_revenue_not_established_is_none_with_its_reason_each_operating_year(
    monkeypatch, market, kw, reason
):
    for y in _operating(_view(monkeypatch, market, **kw)):
        assert y.market_revenue_at_duals is None
        assert y.unavailable["market_revenue_at_duals"] == reason


def test_a_market_revenue_null_without_its_reason_is_refused():
    """The engine's last rung (`not_computed`) is never reached: ADR-0001 refuses a
    null market revenue with no reason, so every None the column reads has one."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="ADR-0001"):
        MarketRevenueAtDuals(annual_value=None, by_asset={})


@pytest.mark.parametrize("value", [1234.5, 0.0])
def test_an_established_market_revenue_is_each_operating_years_value_unflagged(
    monkeypatch, value
):
    """A judged 0.0 stays 0.0, and an established value carries no flag."""
    market = MarketRevenueAtDuals(annual_value=value, by_asset={"battery": value})
    for y in _operating(_view(monkeypatch, market)):
        assert y.market_revenue_at_duals == value
        assert "market_revenue_at_duals" not in y.unavailable


def test_the_cash_flow_npv_and_irr_do_not_move_with_the_excluded_column(monkeypatch):
    """GK B (AA 27) 3: nothing sums the column, so a None does not move the case."""
    missing = _view(
        monkeypatch,
        MarketRevenueAtDuals(
            annual_value=None,
            by_asset={},
            unavailable={"annual_value": "asset_economics_unavailable"},
        ),
    )
    known = _view(
        monkeypatch, MarketRevenueAtDuals(annual_value=1e6, by_asset={"battery": 1e6})
    )
    assert missing.kpis.npv == known.kpis.npv and missing.kpis.irr == known.kpis.irr
    for a, b in zip(missing.years, known.years, strict=True):
        assert (a.net_cash_flow, a.discounted_cash_flow, a.cumulative_discounted) == (
            b.net_cash_flow,
            b.discounted_cash_flow,
            b.cumulative_discounted,
        )


@pytest.mark.parametrize(
    "reason", ["asset_economics_unavailable", "not_computed", DUALS_NOT_MARGINAL]
)
def test_the_workbook_names_each_years_reason_in_words(reason):
    """GK B (AA 27) 1: the cash-flow sheet's "Not available" lines give the words."""
    import openpyxl

    from services.study import report as R
    from services.study import workbook_view as WV
    from tests.test_u2_wp9_gate_conditions import _stored_case_on_the_engine

    case, series = _stored_case_on_the_engine(vom=0.0, grant=0.0)
    years = [
        y
        if y.year == 0
        else y.model_copy(
            update={
                "market_revenue_at_duals": None,
                "unavailable": {**y.unavailable, "market_revenue_at_duals": reason},
            }
        )
        for y in case.years
    ]
    case = case.model_copy(update={"years": years})
    wb = openpyxl.Workbook()
    WV.engine_cash_flows(wb.active, case, series, title="CF")
    text = [
        c.value
        for row in wb.active.iter_rows()
        for c in row
        if isinstance(c.value, str)
    ]
    words, source = R.help_for(reason)
    assert source == "study"
    assert f"market_revenue_at_duals: {reason} ({words})" in text
