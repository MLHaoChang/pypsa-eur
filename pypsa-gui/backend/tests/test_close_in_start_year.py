# SPDX-License-Identifier: MIT
"""
The investment comes one year before the first year of operation (engine check E5-12).

The case works in whole years, each payment at its year's end. A close in the year operation starts
put the investment and the first year of income on one point, so neither was discounted: a year for
free. By hand: 1000 paid at the end of 2030, 200 a year from the end of 2031 for ten years, at 7 %.
"""

from __future__ import annotations

import dataclasses
from datetime import date

import pytest

from models.finance import DebtTranche
from services.finance.case import AssetFinance, FinanceRefused
from services.finance.engine import run_case
from services.finance.investment_case_runner import assumptions_digest, case_rules
from services.finance.timeline import build_timeline
from tests.test_first_investment_money import LAYER, _case

BEFORE, FIRST, JUNE = date(2030, 12, 31), date(2031, 1, 1), date(2031, 6, 30)
LOAN = {
    "kind": "term_loan",
    "amount": 500.0,
    "rate": 0.05,
    "tenor_years": 5,
    "upfront_fee": 0.0,
    "commitment_fee": 0.0,
    "dsra_months": 0,
    "grace_years": 0,
    "sculpting": "annuity",
}


def _closing(close, cod=FIRST, **over):
    case = _case(close=2030, financial_close=close, cod_by_asset={"pv": cod}, **over)
    return run_case(dataclasses.replace(case, cod=cod), layers=LAYER)


def _figures(r):
    return {k: v for k, v in r.metrics.items() if isinstance(v, float)}


def test_the_npv_by_hand():
    m = _closing(FIRST, escalation={"capex": 0.0}).metrics
    assert m["project_pre_tax_npv"] == pytest.approx(
        -1000.0 + sum(200.0 / 1.07**k for k in range(1, 11))
    )


@pytest.mark.parametrize(
    "over", [{}, {"debt": [DebtTranche(**LOAN)]}, {"tax_losses": "carryforward"}]
)
def test_one_day_does_not_move_a_figure(over):
    before = _closing(BEFORE, **over)
    assert len(_figures(before)) > 5
    for close, cod in ((FIRST, FIRST), (date(2031, 3, 1), JUNE)):
        after = _closing(close, cod, **over)
        assert _figures(after) == pytest.approx(_figures(before))
        assert list(after.tl.years) == list(before.tl.years) and after.tl.y0 == 2030
        assert list(after.op.capex) == pytest.approx(list(before.op.capex))


def test_the_price_moves_with_the_payment_and_stays_without_a_growth_rate():
    """1000 in 2031 money, paid at the end of 2030."""
    assert _closing(FIRST).op.capex[0] == pytest.approx(1000.0 / 1.02)
    kept = _closing(FIRST, escalation={})
    assert kept.op.capex[0] == 1000.0 and kept.op.reasons["capex"] == []
    # A close typed in the year before needs the rate: the user stated that year (E5-24).
    assert _closing(BEFORE, escalation={}).op.reasons["capex"] == [
        "escalation_missing:capex"
    ]


def test_a_loan_is_drawn_a_year_before_its_first_payment():
    r = _closing(FIRST, debt=[DebtTranche(**LOAN)])
    assert (
        r.debt.draws[0] == pytest.approx(500.0)
        and r.debt.service[0] == 0.0 < r.debt.service[1]
    )


def test_the_case_says_where_the_investment_is_and_that_a_late_start_counts_a_full_year():
    def notes(r):
        return [
            f
            for f in r.flags
            if f.startswith(("close_in_start_year", "cod_mid_year", "investment_"))
        ]

    assert notes(_closing(BEFORE)) == []
    assert notes(_closing(FIRST)) == [
        "close_in_start_year:2030",
        "investment_in_money_of:2030",
    ]
    assert notes(_closing(FIRST, escalation={})) == [
        "close_in_start_year:2030",
        "investment_money_not_moved:2031",
    ]
    assert notes(_closing(BEFORE, JUNE)) == ["cod_mid_year_counts_full:2031-06-30"]


def test_two_spending_years_still_need_two_construction_years():
    with pytest.raises(FinanceRefused, match="1 construction year"):
        _closing(FIRST, capex_phasing=[0.5, 0.5])


def _staged(lead, close=BEFORE):
    assets = tuple(
        AssetFinance(a, "Generator", 1000.0, 40.0, carrier="solar")
        for a in ("pv", "pv2")
    )
    dates = {"pv": FIRST, "pv2": date(2035, 1, 1)}
    case = _case(
        close=2030,
        financial_close=close,
        assets=assets,
        cod_by_asset=dates,
        degradation_by_asset={"pv": 0.0, "pv2": 0.0},
        stage_capex_lead_years=lead,
    )
    return dataclasses.replace(case, asset_cod=dates)


def test_a_later_stage_stays_where_its_lead_time_puts_it():
    paid = [
        run_case(_staged(lead), layers=LAYER).op.stage_items[0][2] for lead in (0, 1, 2)
    ]
    assert paid == [2035, 2034, 2033]


def test_a_later_stage_may_not_be_paid_before_the_first_point():
    assert build_timeline(_staged(5)).y0 == 2030
    with pytest.raises(
        FinanceRefused, match="staged_capex_before_close|before financial close"
    ):
        build_timeline(_staged(6))


def test_only_a_moved_case_reads_out_of_date():
    assert "investment_year" not in case_rules(None, None)
    base = {"finance": None, "commercial": None, "dispatch": "d", "packs": {}}
    assert (
        assumptions_digest(**base, network_rules={"investment_year": 1})[0]
        != assumptions_digest(**base)[0]
    )


@pytest.mark.parametrize(
    "close,lead,years,typed,moved",
    [
        (2030, 1, (2031, 2031), None, False),
        (2031, 1, (2031, 2031), None, True),
        (
            2031,
            1,
            (2031, 2031),
            2032,
            False,
        ),  # a typed start counts before the network's
        (
            2030,
            0,
            (2031, 2031),
            None,
            False,
        ),  # no later stage: the lead time is not read
        (2030, 0, (2031, 2035), None, False),
        (2030, 1, (2031, 2035), None, False),
    ],
)
def test_which_stored_cases_moved_is_read_from_the_network(
    close, lead, years, typed, moved
):
    import pypsa

    from models.finance import FinanceInputs
    from services.results.finance_case import investment_year_moved, network_rules

    n = pypsa.Network()
    n.add("Bus", "b")
    for name, year in zip("ab", years):
        n.add("Generator", name, bus="b", build_year=year)
    fin = FinanceInputs(
        financial_close=date(close, 1, 1),
        stage_capex_lead_years=lead,
        cod_by_asset={} if typed is None else {a: date(typed, 1, 1) for a in "ab"},
    )
    owners = [{"asset_id": a, "component": "Generator", "owner": "o"} for a in "ab"]
    assert (
        investment_year_moved(n, {"value_flows": {"asset_owners": owners}}, fin)
        is moved
    )
    rules = network_rules(
        n, {"value_flows": {"asset_owners": owners}}, fin.model_dump(mode="json")
    )
    assert rules == ({"investment_year": 1} if moved else {})
    assert (
        investment_year_moved(n, None, fin) is False
        and investment_year_moved(n, {}, None) is False
    )


@pytest.mark.parametrize("typed", [None, 2031])
def test_a_case_moved_is_seen_beside_older_plant_of_another_owner_and_reads_out_of_date(
    typed,
):
    """The site's battery stood in 2024; the developer closes in the year its panels start."""
    import threading
    from types import SimpleNamespace

    import pypsa

    import routers.results as R

    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("StorageUnit", "bess", bus="b", build_year=2024)
    n.add("Generator", "pv", bus="b", build_year=2031)
    owners = [
        {"asset_id": "bess", "component": "StorageUnit", "owner": "site"},
        {"asset_id": "pv", "component": "Generator", "owner": "developer"},
    ]
    cods = {} if typed is None else {"pv": f"{typed}-01-01"}

    def rules(close):
        cfg = SimpleNamespace(
            commercial={"value_flows": {"asset_owners": owners}},
            finance={"financial_close": f"{close}-01-01", "cod_by_asset": cods},
        )
        key, parts = R._ic_assumptions(cfg, n, lock=threading.RLock())
        return key, parts.get("case_rules") or {}

    assert "investment_year" in rules(2031)[1]
    assert "investment_year" not in rules(2030)[1]
