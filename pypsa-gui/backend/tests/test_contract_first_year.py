# SPDX-License-Identifier: MIT
"""A contract's length counts from its own plant's first year (E5-20), by hand."""
from __future__ import annotations

import dataclasses
from datetime import date

import numpy as np
import pytest

from models.commercial import CommercialConfig
from models.finance import FinanceInputs
from services.finance.case import AssetFinance, FinanceCase, FinanceRefused, Template, TemplateLine
from services.finance.cashflow import build_operating
from services.finance.timeline import build_timeline

YEARS = 18                                                 # the case runs 2027 to 2044


def _op(*lines, plant_from=2035):
    fin = FinanceInputs(currency="EUR", financial_close=date(2026, 1, 1),
                        cod_by_asset={"a": date(2027, 1, 1)}, capex_phasing=[1.0], contingency_share=0.0,
                        analysis_years=YEARS, escalation={"opex": 0.0, "ppa": 0.0, "capex": 0.0},
                        degradation_by_asset={}, tax_losses="offset_other_income",
                        financing_fee_tax="not_deducted", wacc_nominal=0.07, cost_of_equity=0.09, inflation=0.02)
    empty = tuple(dataclasses.replace(ln, amount=0.0) for ln in lines)
    case = FinanceCase(inputs=fin, owner="o", base_year=2027, cod=date(2027, 1, 1),
                       templates=(Template(2027, empty, {}), Template(plant_from, tuple(lines), {})),
                       assets=(AssetFinance("a", "Generator", 1.0, 40.0),))
    op = build_operating(case, build_timeline(case))
    paid = [int(y) for y, v in zip(op.tl.years, op.lines[lines[0].key]) if v]
    return paid, [f for f in op.flags if f.startswith("contract_")]


def _line(tenor, start=None, key="contract:c:lease", cid="c"):
    return TemplateLine(key, "lease", 1_000_000.0, "contract", indexation=0.0, contract_id=cid,
                        tenor_years=tenor, start_year=start, money_year=2027)


@pytest.mark.parametrize("tenor, start, years, flags", [
    # The finding's table: plant from 2035.
    (5, 2035, range(2035, 2040), ["contract_starts:c:2035", "contract_ends:c:2039"]),
    (10, 2035, range(2035, 2045), ["contract_starts:c:2035"]),
    # Typed before the plant: the years in between are used up.
    (10, 2030, range(2035, 2040), ["contract_starts:c:2030", "contract_ends:c:2039"]),
    # Typed before the case, and over before the plant.
    (15, 2024, range(2035, 2039), ["contract_ends:c:2038"]),
    (5, 2027, [], ["contract_never_paid:c"]),
    (5, 2050, [], ["contract_never_paid:c"]),
    # Longer than the case.
    (20, 2035, range(2035, 2045), ["contract_starts:c:2035", "contract_cut_by_horizon:c:2044"]),
    # Counted from the case, as every contract was.
    (10, None, [2035, 2036], ["contract_ends:c:2036"]),
])
def test_a_contract_pays_from_its_first_year_for_its_length(tenor, start, years, flags):
    assert _op(_line(tenor, start)) == (list(years), flags)


def test_a_contract_of_several_lines_is_one_contract():
    fee = _line(12, 2035, key="contract:c:fee")
    assert _op(_line(5, 2035), fee)[1] == ["contract_starts:c:2035", "contract_cut_by_horizon:c:2044"]


# ── whose first year ────────────────────────────────────────────────────────


def _network(**sizes):
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b")
    for name, (year, built) in sizes.items():
        n.add("Generator", name, bus="b", p_nom_extendable=True, build_year=year)
        n.generators.loc[name, "p_nom_opt"] = built
    return n


def _first(n, dates, *assets, **terms):
    from services.results.finance_case import _contract_first_years

    lease = {"type": "lease", "id": "c", "lessor": "x", "lessee": "y", "annual_payment": 1.0,
             "tenor_years": 10, "asset_ids": list(assets), **terms}
    cfg = CommercialConfig.model_validate({"poc_link": "in", "contracts": [lease]})
    years, flags = _contract_first_years(n, cfg, dates, 2027)
    return years["c"], flags


def test_the_first_year_is_that_of_the_first_plant_really_built():
    n = _network(old=(0, 5.0), s27=(2027, 0.0), s30=(2030, 20.0), s35=(2035, 40.0))
    own = {"s35": date(2035, 1, 1), "s30": date(2030, 1, 1)}
    assert _first(n, own, "s35") == (2035, [])
    assert _first(n, own, "s27", "s35") == (2035, [])             # nothing built in 2027
    assert _first(n, own, "s30", "s35") == (2030, [])             # the earlier of two stages
    assert _first(n, {}, "s35") == (2035, [])                     # leased: not the owner's investment
    assert _first(n, own, "old", "s35") == (2027, [])             # plant that already stands
    assert _first(n, own, "s27") == (2027, [])                    # no plant at all: with the case
    # The owner's own date counts before the network's build year.
    assert _first(n, {"s35": date(2036, 1, 1)}, "s35") == (2036, [])


def test_a_typed_start_year_counts_and_says_how_many_years_it_loses():
    n = _network(s35=(2035, 40.0))
    own = {"s35": date(2035, 1, 1)}
    assert _first(n, own, "s35", start_year=2030) == (2030, ["contract_years_before_plant:c:5"])
    assert _first(n, own, "s35", start_year=2037) == (2037, [])


def _indexed(**terms):
    ppa = {"type": "ppa", "id": "c", "kind": "pay_as_produced", "price": 50.0, "tenor_years": 10,
           "seller": "x", "buyer": "y", "asset_ids": ["g"], "indexation_pct_per_year": 2.0, **terms}
    return CommercialConfig.model_validate({"poc_link": "in", "contracts": [ppa]})


def test_an_indexed_price_without_a_base_year_counts_from_the_first_year():
    from services.results.finance_case import _indexed_from_first_year

    def got(cfg):
        return _indexed_from_first_year(cfg, {"c": 2030}).contracts[0].base_year

    assert got(_indexed()) == 2030
    assert got(_indexed(base_year=2025)) == 2025
    assert got(_indexed(indexation_pct_per_year=0.0)) is None
    with pytest.raises(FinanceRefused, match="contract_base_year_missing:c"):
        got(_indexed(changes_dispatch=True))


@pytest.mark.live_solve
def test_one_modelled_year_and_a_later_start_pay_the_typed_price_and_credit_from_that_year(reset_backend):
    """50 a MWh, 2 % a year, 8 years from 2035, modelled in 2030: 50 in 2035, not 50 x 1.02^5."""
    from tests.test_contract_paid_once import MARKET, SOLD, _lines, _site

    n, cfg, export, pv, price = _site({**SOLD, "share": 0.6, "price": 50.0, "indexation_pct_per_year": 2.0,
                                       "start_year": 2035, "tenor_years": 8})
    case, _, got = _lines(n, cfg)
    energy, both = 0.6 * float(pv.sum()), float((np.minimum(0.6 * pv, export) * price).sum())
    for year in (2035, 2041, 2042):
        assert got("contract:ppa1:ppa_energy", year) == pytest.approx(50.0 * energy * 1.02 ** (year - 2035))
        # What the same energy earned on the market comes off in the contract's own years (E5-09).
        assert got(MARKET, year) == pytest.approx(-both * 1.02 ** (year - 2030))
    for year in (2030, 2034, 2043):
        assert got("contract:ppa1:ppa_energy", year) == got(MARKET, year) == 0.0
    assert "contract_starts:ppa1:2035" in _flags(case)


def _flags(case):
    from services.finance.engine import run_case

    return run_case(case).flags


@pytest.mark.live_solve
def test_a_contract_that_starts_with_the_case_keeps_its_price(reset_backend):
    from tests.test_contract_paid_once import SOLD, _lines, _site

    terms = {**SOLD, "share": 0.6, "price": 50.0, "indexation_pct_per_year": 2.0}
    n, cfg, _, pv, _ = _site(terms)
    _, _, got = _lines(n, cfg)
    assert got("contract:ppa1:ppa_energy", 2031) == pytest.approx(51.0 * 0.6 * float(pv.sum()))
