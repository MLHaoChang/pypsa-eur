"""Odd stored values are refused in words: a project's rates, and the record of a power contract."""

import json

import numpy as np
import pandas as pd
import pypsa
import pytest

from routers.projects import _stored_rates_problem
from services.commercial import lp_bindings as L
from services.commercial.cost_rows import commercial_cost_terms


def _net(record) -> pypsa.Network:
    """One generator sells 1 MW at 10 EUR/MWh in two hours of each period, under a stored contract ``record``."""
    n = pypsa.Network()
    n.set_investment_periods([2030, 2035])
    hours = pd.date_range("2030", periods=2, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], hours]))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b")
    n.generators_t.p = pd.DataFrame({"g": 1.0}, index=n.snapshots)
    n.generators_t[L.PPA_PRICE_ATTR] = pd.DataFrame({"g": 10.0}, index=n.snapshots)
    n.meta[L.META_PPA] = record
    return n


@pytest.mark.parametrize(
    "data",
    [
        {"discount_rate": 0.07, "inflation_rate": 10**400},
        {"discount_rate": 10**400},
        {"discount_rate": 0.07, "annuity_rate_basis": "\ud800" * 5},
        {"discount_rate": 0.07, "annuity_rate_basis": "x" * 100_000},
        {"discount_rate": 0.07, "annuity_rate_basis": ["real"]},
        {"discount_rate": "\ud800" * 100_000},
        {"discount_rate": 0.07, "inflation_rate": "y" * 100_000},
    ],
    ids=["inflation", "rate", "sign", "long", "list", "long rate", "long inflation"],
)
def test_a_refusal_of_stored_rates_is_short_and_can_be_sent(data):
    text = _stored_rates_problem(data)
    assert text and len(text) <= 301
    text.encode("utf-8")
    json.dumps(text)


@pytest.mark.parametrize(
    "record",
    [
        {"inflation": 10**400},
        {"inflation": -(10**400)},
        {"inflation": True},
        {"inflation": "x"},
        "x",
        [1],
        7,
    ],
    ids=["large", "negative", "bool", "text", "a text", "a list", "a number"],
)
def test_a_contract_record_that_cannot_be_read_gives_no_prices(record):
    n = _net(record)
    prices = pd.DataFrame({"g": 1.0}, index=n.snapshots)
    assert L.ppa_lp_prices(n, prices) is None


def _not_established(terms: dict) -> bool:
    return (
        terms["block"]["ppa_settlement"] is None
        and "ppa_settlement_not_established" in terms["flags"]
        and not [i for i in terms["items"] if i[0] == "ppa_settlement"]
    )


@pytest.mark.parametrize("record", ["x", [1], 7])
def test_a_contract_record_of_another_kind_is_not_established(record):
    assert _not_established(commercial_cost_terms(_net(record), None))


@pytest.mark.parametrize(
    "bad", ["0.02", [0.02], -1, -2.0, float("inf"), float("nan"), True, {}]
)
def test_an_unusable_inflation_of_a_contract_is_not_established(bad):
    record = {"generators": ["g"], "inflation": bad}
    assert _not_established(commercial_cost_terms(_net(record), None))


@pytest.mark.parametrize("extreme", [1e308, -0.9999999999999999])
def test_an_extreme_inflation_is_a_number_or_not_established(extreme):
    terms = commercial_cost_terms(
        _net({"generators": ["g"], "inflation": extreme}), None
    )
    paid = terms["block"]["ppa_settlement"]
    assert _not_established(terms) if paid is None else np.isfinite(paid)


@pytest.mark.parametrize(
    "inflation, paid", [(None, 40.0), (0.0, 40.0), (0.02, 20 + 20 / 1.02**5)]
)
def test_a_usable_inflation_counts_as_before(inflation, paid):
    terms = commercial_cost_terms(
        _net({"generators": ["g"], "inflation": inflation}), None
    )
    assert terms["block"]["ppa_settlement"] == pytest.approx(paid)
