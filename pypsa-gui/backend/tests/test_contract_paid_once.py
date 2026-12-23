# SPDX-License-Identifier: MIT
"""Energy sold under a physical contract earns the contract's price, not the export price as well
(E5-09), each amount by hand from the solved hours."""

from __future__ import annotations

import numpy as np
import pytest

from services.finance.case import FinanceRefused
from tests.test_finance_case_adapter import COD, SOLD_BY_DEV, _case, _edge7, _fin
from tests.test_value_flow_reconciliation import (
    DEMAND,
    FEED_IN,
    FIXED,
    PPA,
    REF,
    TOU,
    _commercial,
    _solve,
)

YEAR = 8760.0 / 168.0
SOLD = {**PPA, "seller": "developer", "changes_dispatch": False, "tenor_years": 15}


def _site(
    *contracts, load=True, items=(TOU, DEMAND, FIXED), vf=SOLD_BY_DEV, price=None
):
    """(network, config, export MWh, PV MWh, export price) of the solved week, per year of the case."""
    n = _edge7()
    if not load:
        n.remove("Load", list(n.loads.index))
        n.remove("StorageUnit", "bess")
        vf = {
            **vf,
            "asset_owners": [o for o in vf["asset_owners"] if o["asset_id"] != "bess"],
        }
    if price is not None:
        n.links_t["ic_export_price"]["export"] = price
    com = _commercial(vf, contracts=[dict(c) for c in contracts])
    com["import_tariff"]["items"] = list(items)
    n, cfg = _solve(n, com)
    n.generators.loc["pv", "overnight_cost"] = (
        700_000.0  # for the case alone: the solve stays as it was
    )
    w = n.snapshot_weightings.objective.to_numpy(float) * YEAR
    return (
        n,
        cfg,
        np.clip(n.links_t.p0["export"].to_numpy(float), 0.0, None) * w,
        n.generators_t.p["pv"].to_numpy(float) * w,
        n.links_t["ic_export_price"]["export"].to_numpy(float),
    )


def _lines(n, cfg, owner="developer", **fin):
    from services.finance.cashflow import build_operating
    from services.finance.timeline import build_timeline

    fin = {
        "annualise": True,
        "cod_by_asset": {"pv": COD, "bess": COD},
        "degradation_by_asset": {"pv": 0.0},
        **fin,
    }
    if "bess" not in n.storage_units.index:
        fin["cod_by_asset"] = {"pv": COD}
    case = _case(n, cfg, _fin(**fin), owner=owner)
    op = build_operating(case, build_timeline(case))
    return case, op, lambda key, year: op.lines[key][op.tl.index(year)]


MARKET = "contract:ppa1:ppa_energy:market"


@pytest.mark.live_solve
def test_the_market_revenue_of_the_contract_energy_comes_off_while_the_contract_runs(
    reset_backend,
):
    n, cfg, export, pv, price = _site({**SOLD, "share": 0.6, "tenor_years": 10})
    both = np.minimum(0.6 * pv, export)
    assert 0 < both.sum() < 0.6 * pv.sum()  # the site uses part of it
    case, op, got = _lines(n, cfg)
    for k in (0, 5, 9):
        assert got(MARKET, 2030 + k) == pytest.approx(
            -float((both * price).sum()) * 1.02**k
        )
    assert got(MARKET, 2040) == 0.0 and got("contract:ppa1:ppa_energy", 2040) == 0.0
    # The export revenue itself is whole again from then on.
    assert got("export_price:export_price:pv", 2040) > 0
    # It is market revenue that is not earned, no cost of the plant.
    from services.finance.revenue_streams import revenue_by_stream

    rows = {r["id"]: r["values"] for r in revenue_by_stream(op)["rows"]}
    i = op.tl.index(2030)
    assert rows["ppa"][i] == pytest.approx(20.0 * 0.6 * float(pv.sum()))
    own_export = sum(v[i] for k, v in op.lines.items() if k.startswith("export_price"))
    assert rows["merchant"][i] == pytest.approx(
        own_export - float((both * price).sum())
    )


@pytest.mark.live_solve
def test_a_physical_contract_and_the_same_one_settled_against_the_market_give_one_cash(
    reset_backend,
):
    """All output leaves the site: the contract's price alone, written two ways."""
    sold = {
        **SOLD,
        "buyer": "Offtaker",
        "share": 0.7,
        "price": 45.0,
        "indexation_pct_per_year": 1.0,
        "base_year": 2030,
        "tenor_years": 8,
    }
    cash = []
    for terms in (
        {},
        {
            "settlement": "financial",
            "reference_price": REF,
            "suspend_on_negative_price": False,
        },
    ):
        n, cfg, export, pv, _ = _site({**sold, **terms}, load=False)
        assert export.sum() == pytest.approx(pv.sum(), rel=1e-6)
        if terms:
            from services.commercial import settlement_inputs as SI

            ref = n.links_t["ic_export_price"]["export"]
            SI.write_reference_series(
                n,
                {SI.contract_column("ppa1"): (ref.to_numpy(), REF)},
                frame=SI.REF_PRICE_ATTR,
            )
        _, op, _ = _lines(n, cfg, degradation_by_asset={"pv": 0.005})
        cash.append(op.revenue - op.costs)
    assert cash[0] == pytest.approx(cash[1], rel=1e-6)
    assert cash[0][2] != cash[0][3]


@pytest.mark.live_solve
def test_two_contracts_share_the_export_and_the_longer_one_takes_it_all(reset_backend):
    a = {**SOLD, "share": 0.6, "tenor_years": 5}
    b = {**SOLD, "id": "ppa2", "share": 0.4}
    n, cfg, export, pv, price = _site(a, b)
    both = np.minimum(pv, export)
    _, _, got = _lines(n, cfg)
    second = "contract:ppa2:ppa_energy:market"
    assert got(MARKET, 2030) == pytest.approx(-0.6 * float((both * price).sum()))
    assert got(second, 2030) == pytest.approx(-0.4 * float((both * price).sum()))
    alone = np.minimum(0.4 * pv, export)
    assert alone.sum() > 0.4 * both.sum() * 1.01
    assert got(MARKET, 2035) == 0.0
    assert got(second, 2035) == pytest.approx(-float((alone * price).sum()) * 1.02**5)


@pytest.mark.live_solve
def test_the_energy_that_left_goes_to_the_buyer_outside_the_site_first(reset_backend):
    """The rest is used on site, so the site's own contract covers it."""
    n, cfg, export, pv, price = _site(
        {**SOLD, "share": 0.2, "buyer": "Offtaker"},
        {**SOLD, "id": "ppa2", "share": 0.8},
    )
    n.links_t.p0["export"] = np.maximum(
        n.links_t.p0["export"], 0.2 * n.generators_t.p["pv"]
    )
    export = np.maximum(export, 0.2 * pv)
    first = 0.2 * pv
    then = np.minimum(0.8 * pv, export - first)
    assert 0 < then.sum() < 0.8 * pv.sum()
    # Shared by their MWh, the buyer outside would have missed a part and the case been refused.
    assert (first - 0.2 * np.minimum(pv, export)).sum() > 1.0
    _, _, got = _lines(n, cfg)
    assert got(MARKET, 2030) == pytest.approx(-float((first * price).sum()))
    assert got("contract:ppa2:ppa_energy:market", 2030) == pytest.approx(
        -float((then * price).sum())
    )


@pytest.mark.live_solve
def test_the_site_that_buys_the_energy_earns_what_the_seller_gives_up(reset_backend):
    n, cfg, export, pv, price = _site({**SOLD, "share": 0.6, "tenor_years": 10})
    earned = float((np.minimum(0.6 * pv, export) * price).sum())
    seller, site = (_lines(n, cfg, owner=who)[2] for who in ("developer", "site"))
    for k in (0, 9):
        assert site(MARKET, 2030 + k) == pytest.approx(earned * 1.02**k)
        # Contract and market part: what one pays, the other gets.
        for key in (MARKET, "contract:ppa1:ppa_energy"):
            assert (
                site(key, 2030 + k) == pytest.approx(-seller(key, 2030 + k))
                and site(key, 2030 + k) != 0.0
            )
    assert site(MARKET, 2040) == 0.0
    # The comparison site that keeps the contract keeps what its energy earns too.
    case = _lines(n, cfg, owner="site")[0]
    kept = {
        ln.key: ln.amount
        for t in case.counterfactual
        for ln in t.lines
        if ln.contract_id == "ppa1"
    }
    assert kept == {
        ln.key: ln.amount
        for t in case.templates
        for ln in t.lines
        if ln.contract_id == "ppa1"
    }
    assert set(kept) == {MARKET, "contract:ppa1:ppa_energy"}
    # The site does not own the plant: its ageing is not in this case, and the case says so. The
    # seller reads why its market sales are lower.
    sellers = _lines(n, cfg)[0]
    assert "bought_energy_not_aged:ppa1" in case.flags
    assert not any(f.startswith("bought_energy_not_aged") for f in sellers.flags)
    assert "market_sales_less_contract:ppa1" in sellers.flags
    assert not any(f.startswith("market_sales_less_contract") for f in case.flags)


@pytest.mark.live_solve
def test_the_volume_cap_and_a_tariff_that_pays_for_export(reset_backend):
    n, cfg, export, pv, price = _site(
        {**SOLD, "volume_cap_mwh_per_year": 20_000.0},
        items=(TOU, DEMAND, FIXED, FEED_IN),
    )
    week = np.cumsum(pv / YEAR)
    settled = (
        np.clip(20_000.0 * 168.0 / 8760.0 - (week - pv / YEAR), 0.0, pv / YEAR) * YEAR
    )
    assert settled.sum() == pytest.approx(20_000.0) and settled.sum() < pv.sum()
    _, _, got = _lines(n, cfg)
    # 0.01 per kWh on top of the price series: 10 per MWh.
    assert got(MARKET, 2030) == pytest.approx(
        -float((np.minimum(settled, export) * (price + 10.0)).sum())
    )


@pytest.mark.live_solve
def test_a_negative_export_price_keeps_its_sign(reset_backend):
    n, cfg, export, pv, price = _site({**SOLD, "buyer": "Offtaker"}, load=False)
    n.links_t["ic_energy_price"]["export"] = 5.0  # the site pays 5 per MWh exported
    _, _, got = _lines(n, cfg)
    assert got(MARKET, 2030) == pytest.approx(5.0 * float(np.minimum(pv, export).sum()))


@pytest.mark.live_solve
def test_nothing_comes_off_when_another_party_receives_the_export_revenue(
    reset_backend,
):
    vf = {**SOLD_BY_DEV, "export_revenue_to": "site_party"}
    n, cfg, *_ = _site(SOLD, vf=vf)
    assert MARKET not in _lines(n, cfg)[1].lines


@pytest.mark.live_solve
def test_a_buyer_outside_the_site_whose_energy_did_not_leave_is_refused(reset_backend):
    n, cfg, export, pv, _ = _site({**SOLD, "buyer": "Offtaker"})
    gap = float((pv - np.minimum(pv, export)).sum())
    assert gap > 1.0
    with pytest.raises(
        FinanceRefused,
        match=f"ppa_not_matched:ppa1.*Contract “ppa1” sells {gap:,.0f} MWh a year",
    ):
        _lines(n, cfg)


@pytest.mark.live_solve
def test_the_refusal_names_five_contracts_at_most(reset_backend):
    n, cfg, *_ = _site(
        *(
            {**SOLD, "id": f"ppa{i}", "share": 0.1, "buyer": "Offtaker"}
            for i in range(7)
        ),
        load=False,
    )
    n.links_t.p0["export"] = 0.0
    with pytest.raises(FinanceRefused) as refused:
        _lines(n, cfg)
    text = str(refused.value)
    assert [i for i in range(7) if f"“ppa{i}”" in text] == [0, 1, 2, 3, 4]
    assert "and 2 more contracts sell energy that did not leave the site" in text


@pytest.mark.live_solve
def test_without_a_growth_rate_the_market_part_is_not_established(reset_backend):
    n, cfg, *_ = _site(SOLD)
    _, op, _ = _lines(
        n, cfg, escalation={"opex": 0.02, "ppa": 0.02, "capex": 0.02, "tariff": 0.02}
    )
    assert op.lines[MARKET] is None and op.revenue is None


@pytest.mark.live_solve
def test_the_price_solver_leaves_the_market_part_alone(reset_backend):
    """At the price it finds, the case with that price typed in earns the target."""
    from services.finance.engine import run_case
    from tests.test_finance_two_leg import LAYER

    want = {"contract_id": "ppa1", "target_irr": 0.08, "target_year": 15}
    n, cfg, *_ = _site({**SOLD, "buyer": "Offtaker", "price": 60.0}, load=False)
    got = run_case(_lines(n, cfg, solve_ppa=want)[0], layers=LAYER).metrics
    assert got["solve_ppa_status"] == "ok"
    n, cfg, *_ = _site(
        {**SOLD, "buyer": "Offtaker", "price": got["solved_ppa_price"]}, load=False
    )
    cash = run_case(_lines(n, cfg)[0], layers=LAYER).cash["equity_post_tax"]
    years = np.arange(len(cash))
    assert float((cash * 1.08**-years).sum()) == pytest.approx(0.0, abs=1.0)
