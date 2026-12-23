"""
DC chain 44: one lifecycle-cost definition (`services.study_chain.lifecycle_cost`).

The worked example below is computed by hand (5 %, base year 2030, end-of-year
discounting with the base year undiscounted, so a 2031 amount is divided by
1.05):

    capex        1 000 000 over 2 years: CRF = 0.05 / (1 − 1.05^−2)
                 = 0.537 804 878 a year; PV = 537 804.88 + 512 195.12
                 = 1 050 000.00 (the CRF over its own life gives back the
                 overnight cost × 1.05 when the first payment is undiscounted)
    fixed_opex   20 000 in 2030 and 2031: 20 000 + 19 047.62 = 39 047.62
    variable     10 000 a year for a 2-year period from 2030:
                 10 000 + 9 523.81 = 19 523.81
    fuel         100 000 in 2031: 95 238.10
    replacement  50 000 in 2031: 47 619.05
    unserved     1 000 in 2030: 1 000.00
    total        1 252 428.57
    energy       10 000 MWh in 2030 and 2031: PV 19 523.81 MWh
    levelised    1 252 428.57 / 19 523.81 = 64.15 per MWh
"""

from __future__ import annotations

import math
import pathlib
import random
import re
from datetime import date

import pandas as pd
import pypsa
import pytest

from services.study_chain import lifecycle_cost as lc
from services.study_chain.lifecycle_cost import (
    CostItem,
    Investment,
    LifecycleCost,
    lifecycle_cost,
)

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def _worked() -> LifecycleCost:
    items = [
        CostItem("genset", 2030, lc.FIXED_OPEX, 20_000.0),
        CostItem("genset", 2031, lc.FIXED_OPEX, 20_000.0),
        CostItem("genset", 2030, lc.VARIABLE_OPEX, 10_000.0, years=2),
        CostItem("genset", 2031, lc.FUEL, 100_000.0),
        CostItem("bess", 2031, lc.REPLACEMENT, 50_000.0),
        CostItem("site", 2030, lc.UNSERVED_ENERGY, 1_000.0),
    ]
    invs = [Investment("bess", 2030, 1_000_000.0, 2.0)]
    return lifecycle_cost(
        items,
        invs,
        discount_rate=0.05,
        base_year=2030,
        currency_year=2025,
        horizon_years=2,
        energy_mwh={2030: 10_000.0, 2031: 10_000.0},
    )


def _cents(x: float) -> float:
    return round(x, 2)


def test_the_worked_example_matches_the_hand_computation_to_the_cent():
    r = _worked()
    assert {t: _cents(v) for t, v in r.by_term.items()} == {
        lc.CAPEX: 1_050_000.00,
        lc.FIXED_OPEX: 39_047.62,
        lc.VARIABLE_OPEX: 19_523.81,
        lc.FUEL: 95_238.10,
        lc.REPLACEMENT: 47_619.05,
        lc.UNSERVED_ENERGY: 1_000.00,
    }
    assert _cents(r.total) == 1_252_428.57
    assert _cents(r.energy_mwh_pv) == 19_523.81
    assert _cents(r.levelised_per_mwh) == 64.15
    capex = [
        (row.year, _cents(row.present_value)) for row in r.rows if row.term == lc.CAPEX
    ]
    assert capex == [(2030, 537_804.88), (2031, 512_195.12)]


def test_the_guided_split_is_four_lines_that_add_up_to_the_total():
    r = _worked()
    g = r.guided()
    assert [x["key"] for x in g] == ["capital", "operation", "fuel", "unserved_energy"]
    assert {x["key"]: _cents(x["value"]) for x in g} == {
        "capital": 1_097_619.05,
        "operation": 58_571.43,
        "fuel": 95_238.10,
        "unserved_energy": 1_000.00,
    }
    assert math.fsum(x["value"] for x in g) == pytest.approx(r.total, abs=1e-6)
    # Every term sits in exactly one line.
    covered = [t for _k, _l, terms in lc.GUIDED_LINES for t in terms]
    assert sorted(covered) == sorted(lc.TERMS)


def test_the_rate_and_the_currency_year_are_inputs_shown_in_the_output():
    d = _worked().to_dict()
    assert (d["discount_rate"], d["base_year"], d["currency_year"]) == (
        0.05,
        2030,
        2025,
    )
    assert set(d["by_term"]) == set(lc.TERMS)
    assert d["by_technology"]["bess"][lc.CAPEX] == pytest.approx(1_050_000.0)
    # Expert: every term by technology and year.
    assert {(x["technology"], x["year"], x["term"]) for x in d["rows"]} >= {
        ("genset", 2031, lc.FUEL),
        ("bess", 2031, lc.REPLACEMENT),
        ("bess", 2030, lc.CAPEX),
    }


def test_at_a_rate_of_zero_the_total_is_the_plain_sum():
    r = lifecycle_cost(
        [
            CostItem("a", 2040, lc.FUEL, 3.0, years=5),
            CostItem("b", 2030, lc.FIXED_OPEX, 7.0),
        ],
        [Investment("c", 2030, 100.0, 4.0)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=None,
    )
    assert r.total == pytest.approx(15.0 + 7.0 + 100.0)


def test_the_horizon_counts_only_the_years_an_investment_serves_inside_it():
    full = lifecycle_cost(
        investments=[Investment("x", 2030, 1_000.0, 10.0)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=2030,
    )
    cut = lifecycle_cost(
        investments=[Investment("x", 2030, 1_000.0, 10.0)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=2030,
        horizon_years=4,
    )
    assert full.total == pytest.approx(1_000.0)
    assert cut.total == pytest.approx(400.0)
    frac = lifecycle_cost(
        investments=[Investment("x", 2030, 1_000.0, 2.5)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=2030,
    )
    assert frac.total == pytest.approx(1_000.0)
    assert [r.years for r in frac.rows] == [1.0, 1.0, 0.5]


def test_a_multi_year_item_discounts_each_of_its_years():
    one = lifecycle_cost(
        [CostItem("a", 2032, lc.FUEL, 10.0, years=3)],
        discount_rate=0.1,
        base_year=2030,
        currency_year=2030,
    )
    each = lifecycle_cost(
        [CostItem("a", y, lc.FUEL, 10.0) for y in (2032, 2033, 2034)],
        discount_rate=0.1,
        base_year=2030,
        currency_year=2030,
    )
    assert one.total == pytest.approx(each.total, rel=1e-12)


@pytest.mark.parametrize(
    "bad",
    [
        dict(discount_rate=-1.0),
        dict(discount_rate=float("nan")),
        dict(discount_rate=None),
        dict(horizon_years=0),
    ],
)
def test_bad_inputs_are_refused(bad):
    kw = dict(discount_rate=0.05, base_year=2030, currency_year=2030) | bad
    with pytest.raises(ValueError):
        lifecycle_cost([], **kw)


def test_a_bad_item_is_refused():
    with pytest.raises(ValueError, match="unknown lifecycle-cost term"):
        CostItem("a", 2030, "tax", 1.0)
    with pytest.raises(ValueError):
        CostItem("a", 2030, lc.FUEL, float("inf"))
    with pytest.raises(ValueError):
        CostItem("a", 2030, lc.FUEL, 1.0, years=0)
    with pytest.raises(ValueError):
        Investment("a", 2030, 1.0, 0.0)


def test_the_total_is_the_sum_of_its_terms_on_random_inputs():
    rng = random.Random(44)
    for _ in range(50):
        items = [
            CostItem(
                rng.choice("abc"),
                rng.randint(2030, 2050),
                rng.choice(lc.TERMS),
                rng.uniform(-1e6, 1e7),
                years=rng.choice([1, 1, 5, 2.5]),
            )
            for _ in range(rng.randint(0, 30))
        ]
        invs = [
            Investment(
                rng.choice("abc"),
                rng.randint(2028, 2040),
                rng.uniform(0, 1e8),
                rng.uniform(0.5, 40),
            )
            for _ in range(rng.randint(0, 4))
        ]
        r = lifecycle_cost(
            items,
            invs,
            discount_rate=rng.uniform(0, 0.15),
            base_year=2030,
            currency_year=2025,
            horizon_years=rng.choice([None, 10, 25]),
        )
        assert r.total == math.fsum(r.by_term.values())
        for t in lc.TERMS:
            assert r.by_term[t] == math.fsum(
                x.present_value for x in r.rows if x.term == t
            )
        assert math.fsum(x["value"] for x in r.guided()) == pytest.approx(
            r.total, rel=1e-12, abs=1e-6
        )


def test_a_rate_on_the_other_basis_than_the_cash_is_refused():
    item = [CostItem("a", 2031, lc.FUEL, 100.0)]
    kw = dict(discount_rate=0.05, base_year=2030, currency_year=2030)
    with pytest.raises(
        lc.LifecycleCostRefused, match="nominal discount rate on real cash"
    ):
        lifecycle_cost(item, cash_basis="real", rate_basis="nominal", **kw)
    with pytest.raises(lc.LifecycleCostRefused):
        lifecycle_cost(item, cash_basis="nominal", rate_basis="real", **kw)
    with pytest.raises(ValueError):
        lifecycle_cost(item, cash_basis="constant", rate_basis="constant", **kw)
    ok = lifecycle_cost(
        item, cash_basis="nominal", rate_basis="nominal", **kw
    ).to_dict()
    assert ok["rate_basis"] == "nominal"
    assert "5.0000%" in ok["presentation"] and "nominal" in ok["presentation"]


def test_an_unavailable_term_reads_none_with_its_reason_never_zero():
    r = lifecycle_cost(
        [CostItem("a", 2030, lc.VARIABLE_OPEX, 10.0)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=None,
        unavailable={lc.FUEL: "in operation"},
    )
    d = r.to_dict()
    assert d["by_term"][lc.FUEL] is None
    fuel = next(x for x in d["guided"] if x["key"] == "fuel")
    assert fuel["value"] is None and fuel["reason"] == "in operation"
    with pytest.raises(ValueError, match="both unavailable and carry rows"):
        lifecycle_cost(
            [CostItem("a", 2030, lc.FUEL, 1.0)],
            discount_rate=0.0,
            base_year=2030,
            currency_year=None,
            unavailable={lc.FUEL: "x"},
        )


def test_an_investment_shorter_than_the_horizon_has_one_capital_row_a_year():
    """L4: the purchase's annuity ends with its life; the re-buy's starts the
    year after; no year carries both."""
    r = lifecycle_cost(
        investments=[
            Investment("x", 2030, 100.0, 4.0),
            Investment("x", 2034, 100.0, 4.0, term=lc.REPLACEMENT),
            Investment("x", 2038, 100.0, 4.0, term=lc.REPLACEMENT),
        ],
        discount_rate=0.0,
        base_year=2030,
        currency_year=2030,
        horizon_years=10,
    )
    years = [row.year for row in r.rows]
    assert years == list(range(2030, 2040))
    assert r.by_term[lc.CAPEX] == pytest.approx(100.0)
    assert r.by_term[lc.REPLACEMENT] == pytest.approx(
        150.0
    )  # the second re-buy: 2 of 4 years


# ── the network caller (planning and dispatch reach it via cost_totals) ─────


def _network(
    slack_carrier: str,
    *,
    slack_name: str = "__voll_L",
    gas_carrier: str = "gas",
    weights=None,
    fom_cost: float = 0.0,
) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    if weights is not None:
        n.snapshot_weightings.loc[:, :] = pd.DataFrame(
            {c: weights for c in n.snapshot_weightings.columns}, index=n.snapshots
        )
    n.add("Bus", "B")
    n.add("Carrier", sorted({gas_carrier, slack_carrier}))
    n.add("Load", "L", bus="B", p_set=100.0)
    n.add(
        "Generator",
        "g",
        bus="B",
        carrier=gas_carrier,
        p_nom_extendable=True,
        capital_cost=120.0,
        fom_cost=fom_cost,
        marginal_cost=10.0,
        p_nom_max=80.0,
    )
    n.add(
        "Generator",
        slack_name,
        bus="B",
        carrier=slack_carrier,
        p_nom=1_000.0,
        marginal_cost=5_000.0,
    )
    n.optimize(solver_name="highs", include_objective_constant=False)
    return n


def test_the_network_total_is_cost_totals_and_the_sum_of_its_terms():
    from services.adequacy.slack import INVOLUNTARY_SLACK_CARRIER
    from services.cost_totals import horizon_system_cost
    from services.solver_service import SolverConfig

    n = _network(INVOLUNTARY_SLACK_CARRIER)
    cfg = SolverConfig()
    r = lc.from_network(n, cfg)
    assert r is not None
    assert r.total == pytest.approx(horizon_system_cost(n, cfg), rel=1e-12)
    assert r.total == math.fsum(r.by_term.values())
    # 20 MW short for 4 h at 5 000 a MWh.
    assert r.by_term[lc.UNSERVED_ENERGY] == pytest.approx(20.0 * 4 * 5_000.0)
    assert r.by_term[lc.VARIABLE_OPEX] == pytest.approx(80.0 * 4 * 10.0)
    # The annual capital cost, scaled to the 4 modelled hours of the year
    # (`periodized_cost_view`, as `/results/cost_breakdown` prices it).
    assert r.by_term[lc.CAPEX] == pytest.approx(80.0 * 120.0 * 4 / 8760)
    d = r.to_dict()
    assert d["by_term"][lc.FUEL] is None
    fuel = next(x for x in d["guided"] if x["key"] == "fuel")
    assert fuel["value"] is None and "included in operation" in fuel["reason"]
    assert (d["discount_rate"], d["rate_basis"], d["base_year"]) == (0.0, "real", 2030)
    assert d["scope"] == "whole system" and "income and profit tax" in d["excludes"]
    assert d["presentation"] == "undiscounted sum over the plan"
    assert "VOLL" in d["unserved_energy_basis"]


def test_a_slack_is_found_by_its_name_whatever_its_carrier():
    """L2: a VOLL slack carried as something other than load_shedding is
    still unserved energy (`involuntary_slack_mask`: carrier OR name)."""
    from services.solver_service import SolverConfig

    r = lc.from_network(_network("backup_slack"), SolverConfig())
    assert r.by_term[lc.UNSERVED_ENERGY] == pytest.approx(20.0 * 4 * 5_000.0)
    # Demand response is a resource, not unserved energy.
    r = lc.from_network(
        _network("demand_response", slack_name="__dsr_L"), SolverConfig()
    )
    assert r.by_term[lc.UNSERVED_ENERGY] == 0.0
    assert r.by_term[lc.VARIABLE_OPEX] == pytest.approx(80.0 * 40 + 20.0 * 4 * 5_000.0)


def test_a_slack_sharing_a_carrier_with_a_real_generator_is_not_separated():
    """L6: never a guessed split; the unserved term reads not available."""
    from services.solver_service import SolverConfig

    r = lc.from_network(_network("gas"), SolverConfig())
    assert r.term_value(lc.UNSERVED_ENERGY) is None
    assert "unserved_energy_not_separated:gas" in r.unavailable[lc.UNSERVED_ENERGY]
    assert r.by_term[lc.VARIABLE_OPEX] == pytest.approx(80.0 * 40 + 20.0 * 4 * 5_000.0)


def test_uneven_weightings_and_an_objective_scale_keep_the_parity():
    """L3: the rate-0 path is `horizon_system_cost` (what run_simulation
    reports) under uneven snapshot weightings and a user objective scale."""
    from services.adequacy.slack import INVOLUNTARY_SLACK_CARRIER
    from services.cost_totals import horizon_system_cost
    from services.solver_service import SolverConfig

    n = _network(INVOLUNTARY_SLACK_CARRIER, weights=[1.0, 3.0, 0.5, 2.0])
    for cfg in (SolverConfig(), SolverConfig(user_objective_scale=1e-3)):
        r = lc.from_network(n, cfg)
        assert r.total == pytest.approx(horizon_system_cost(n, cfg), rel=1e-12)
        assert r.by_term[lc.UNSERVED_ENERGY] == pytest.approx(20.0 * 6.5 * 5_000.0)


def test_cost_totals_keeps_its_summation_order():
    """L1: `horizon_system_cost` folds each cell's parts, then × years, then
    into the running total (master's order, bit for bit); the lifecycle total
    is the exact sum of the same cells."""
    import services.cost_totals as ct

    cells = [
        ct.CostCell("a", 2030, 1.0, ((lc.CAPEX, 1e16), (lc.FIXED_OPEX, 1.0))),
        ct.CostCell("b", 2030, 1.0, ((lc.VARIABLE_OPEX, 1.0),)),
        ct.CostCell("c", 2030, 1.0, ((lc.FIXED_OPEX, 1.0),)),
    ]
    orig = ct.horizon_cost_cells
    ct.horizon_cost_cells = lambda n, cfg: cells
    try:
        # Master: ((0 + 1e16) + 1) × 1 → 1e16, then + 1, + 1: each 1 is lost.
        assert ct.horizon_system_cost(None, None) == 1e16
        exact = lifecycle_cost(
            [
                CostItem(c.technology, c.year, t, v, c.years)
                for c in cells
                for t, v in c.parts
            ],
            discount_rate=0.0,
            base_year=2030,
            currency_year=None,
        )
        # Exact per term (1e16, 2, 1), then exact over the terms: 1e16 + 3,
        # rounded half to even.
        assert exact.total == 1.0000000000000004e16
    finally:
        ct.horizon_cost_cells = orig


def test_an_unsolved_network_has_no_lifecycle_cost():
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "B")
    assert lc.from_network(n, SolverConfig()) is None


# ── the finance caller (the report) ──────────────────────────────────────────


def _finance_result(*, lines=None, parts=None, life=30.0, more_assets=(), **fin_over):
    from models.finance import FinanceInputs
    from services.finance.case import AssetFinance, FinanceCase, Template, TemplateLine
    from services.finance.engine import run_case
    from services.finance.tax import DepreciationClass, TaxLayer, sl_half_year

    kw = dict(
        currency="EUR",
        financial_close=date(2030, 1, 1),
        cod_by_asset={"pv": date(2031, 1, 1)},
        capex_phasing=[1.0],
        contingency_share=0.1,
        analysis_years=10,
        escalation={"opex": 0.0, "tariff": 0.0, "export": 0.0, "capex": 0.0},
        degradation_by_asset={"pv": 0.0},
        tax_losses="offset_other_income",
        financing_fee_tax="not_deducted",
        wacc_nominal=0.07,
        cost_of_equity=0.09,
        inflation=0.02,
    )
    kw.update(fin_over)
    fin = FinanceInputs(**kw)
    lines = lines or (
        TemplateLine("pv_fom", "fom", -2_000.0, "opex", source="asset"),
        TemplateLine("bill", "energy_import", -5_000.0, "tariff"),
        TemplateLine("export", "energy_export", 9_000.0, "export"),
    )
    cost = sum(p.overnight_cost for p in parts) if parts else 100_000.0
    asset = AssetFinance(
        "pv", "Generator", cost, life, carrier="solar", parts=parts or ()
    )
    case = FinanceCase(
        inputs=fin,
        owner="o",
        base_year=2031,
        cod=date(2031, 1, 1),
        templates=(Template(first_year=2031, lines=lines, energy_mwh={"pv": 4_000.0}),),
        assets=(asset, *more_assets),
    )
    layer = (
        TaxLayer(
            name="corp",
            rate=0.25,
            depreciation=(DepreciationClass("all", 1.0, sl_half_year(10)),),
        ),
    )
    return run_case(case, layers=layer)


ANN = sum(1.07**-k for k in range(1, 11))  # COD 2031 to 2040 seen from 2030


def test_the_finance_lifecycle_cost_matches_a_hand_computation():
    r = lc.from_finance_result(_finance_result())
    # 2030 is the first cash year (undiscounted); COD 2031, ten operating years.
    assert (r.discount_rate, r.rate_basis, r.base_year, r.currency_year) == (
        0.07,
        "nominal",
        2030,
        2031,
    )
    assert r.by_term[lc.FIXED_OPEX] == pytest.approx(2_000.0 * ANN, rel=1e-12)
    assert r.by_term[lc.VARIABLE_OPEX] == pytest.approx(5_000.0 * ANN, rel=1e-12)
    crf = 0.07 / (1 - 1.07**-30)
    assert r.by_term[lc.CAPEX] == pytest.approx(110_000.0 * crf * ANN, rel=1e-12)
    assert r.total == math.fsum(r.by_term.values())
    assert r.levelised_per_mwh == pytest.approx(r.total / (4_000.0 * ANN), rel=1e-12)
    # Revenue is not a cost.
    assert all(row.technology != "export" for row in r.rows)
    assert (
        r.scope.startswith("owner investment") and "debt service and fees" in r.excludes
    )


def test_a_real_case_is_discounted_at_the_rate_the_engine_uses():
    """A real-basis case states its real rate in ``wacc_nominal`` (guided
    compile C4: ``inflation`` None) and the engine discounts its constant-money
    cash at it: the block does the same, never deflating a second time."""
    zero = {"opex": 0.0, "tariff": 0.0, "export": 0.0, "capex": 0.0}
    for inflation in (None, 0.02):
        r = lc.from_finance_result(
            _finance_result(price_basis="real", inflation=inflation, escalation=zero)
        )
        assert (r.rate_basis, r.discount_rate) == ("real", 0.07)


def test_the_degradation_pair_is_not_a_cost():
    """F1: the C5 bill-effect pair is avoided-bill value (`engine._asset_costs`
    skips it); only its negative leg would survive the cost clip."""
    from services.finance.case import DEGRADATION_SOURCE, TemplateLine

    base = (
        TemplateLine("pv_fom", "fom", -2_000.0, "opex", source="asset"),
        TemplateLine("bill", "energy_import", -5_000.0, "tariff"),
    )
    pair = (
        TemplateLine(
            "bill_degradation_base:pv",
            "energy_import",
            -700.0,
            "tariff",
            source=DEGRADATION_SOURCE,
        ),
        TemplateLine(
            "bill_degradation_effect:pv",
            "energy_import",
            700.0,
            "tariff",
            source=DEGRADATION_SOURCE,
        ),
    )
    without = lc.from_finance_result(_finance_result(lines=base))
    with_pair = lc.from_finance_result(_finance_result(lines=base + pair))
    assert not any(x.technology.startswith("bill_degradation") for x in with_pair.rows)
    assert with_pair.total == without.total


def test_the_parts_of_a_split_line_are_added_up_before_a_cost_is_read():
    """E5-23: a battery that lowers the export revenue has a negative part of that line, which is less
    revenue and no cost. The comparison side adds its parts up as well."""
    import dataclasses

    from services.finance.case import Template, TemplateLine

    fom = TemplateLine("pv_fom", "fom", -2_000.0, "opex", source="asset")
    bill = TemplateLine("bill", "energy_import", -5_000.0, "tariff")
    export = TemplateLine("export", "energy_export", 9_000.0, "export")

    def parts(line, rest, part):
        return (
            dataclasses.replace(line, amount=rest),
            dataclasses.replace(
                line, key=f"{line.key}:battery:bess", amount=part, part_of=line.key
            ),
        )

    def total(lines, today=()):
        res = _finance_result(lines=lines)
        sides = (Template(first_year=2031, lines=today),) if today else ()
        return lc.from_finance_result(
            dataclasses.replace(
                res, case=dataclasses.replace(res.case, counterfactual=sides)
            )
        )

    whole = total((fom, bill, export))
    split = total((fom, bill, *parts(export, 10_000.0, -1_000.0)))
    assert split.total == pytest.approx(whole.total)
    assert not any("battery" in row.technology for row in split.rows)
    today = dataclasses.replace(bill, amount=-3_000.0)
    compared = total((fom, bill, export), (today,))
    assert compared.total == pytest.approx(whole.total - 3_000.0 * ANN)
    assert total(
        (fom, bill, export), parts(bill, -4_000.0, 1_000.0)
    ).total == pytest.approx(compared.total)


def test_a_losing_sale_is_revenue_and_the_same_contract_bought_is_a_cost():
    """E5-01: `engine._asset_costs` skips the settlement of a sale; so does this."""
    import dataclasses

    from services.finance.case import CONTRACT_CLASS, TemplateLine

    base = (TemplateLine("pv_fom", "fom", -2_000.0, "opex", source="asset"),)
    ppa = TemplateLine(
        "contract:c1:ppa_energy",
        "ppa_settlement",
        -500.0,
        CONTRACT_CLASS,
        indexation=0.0,
        sale=True,
    )
    without = lc.from_finance_result(_finance_result(lines=base))
    sold = lc.from_finance_result(_finance_result(lines=(*base, ppa)))
    bought = lc.from_finance_result(
        _finance_result(lines=(*base, dataclasses.replace(ppa, sale=False)))
    )
    assert sold.total == without.total
    assert bought.total > without.total


def test_capex_not_established_in_the_cash_is_refused_by_name():
    """F3: no 0 % contingency stands in for a missing one."""
    res = _finance_result(contingency_share=None)
    assert "contingency_share_missing" in res.op.reasons["capex"]
    with pytest.raises(
        lc.LifecycleCostRefused, match="capex_not_established: .*contingency"
    ):
        lc.from_finance_result(res)


def test_a_later_stage_is_annualised_at_its_escalated_capex():
    """F4: a stage's capex is escalated to the year it is paid, as the cash
    books it (`Operating.stage_items`); stage 1 to its own payment year (E5-24)."""
    from services.finance.engine import run_case
    from tests.test_finance_staged import LAYER, _case

    case = _case(
        fin_over={
            "escalation": {"opex": 0.0, "tariff": 0.0, "export": 0.0, "capex": 0.03}
        }
    )
    res = run_case(case, layers=LAYER)
    [(name, cod, year, paid)] = res.op.stage_items
    assert name == "bess"
    assert paid == pytest.approx(
        500.0 * 1.1 * 1.03 ** (year - case.base_year), rel=1e-12
    )
    r = lc.from_finance_result(res)

    def crf(life):
        return 0.07 / (1 - 1.07**-life)

    bess = [x for x in r.rows if x.technology == "bess" and x.term == lc.CAPEX]
    assert bess[0].year == cod
    assert bess[0].amount == pytest.approx(paid * crf(40.0), rel=1e-12)
    pv = [x for x in r.rows if x.technology == "pv" and x.term == lc.CAPEX]
    assert pv[0].amount == pytest.approx(1000.0 * 1.1 / 1.03 * crf(40.0), rel=1e-12)


def test_a_part_shorter_than_the_horizon_is_annualised_once_then_rebought():
    """L4 on the finance path: a 4-year part over a 10-year case is bought at
    COD, re-bought (paid in its last service year, `replacements` S5) and
    annualised from the year after, so each year has one capital row."""
    from services.finance.case import AssetPart

    res = _finance_result(
        parts=(AssetPart("inverter", 40_000.0, 4.0),),
        life=4.0,
        replacement_rule="part_lifetimes",
    )
    assert [x.year for x, _v in res.op.replacement_items] == [2034, 2038]
    r = lc.from_finance_result(res)
    capital = [row for row in r.rows if row.term in (lc.CAPEX, lc.REPLACEMENT)]
    assert [row.year for row in capital] == list(range(2031, 2041))
    per_year = 44_000.0 * 0.07 / (1 - 1.07**-4)
    assert {round(row.amount, 6) for row in capital[:4]} == {round(per_year, 6)}
    assert [row.term for row in capital] == [lc.CAPEX] * 4 + [lc.REPLACEMENT] * 6


@pytest.mark.parametrize(
    "make,reason",
    [
        (lambda: _finance_result(wacc_nominal=None), "wacc_nominal_missing"),
        (
            lambda: _finance_result(
                lines=(TemplateLineFactory("x", "product_revenue", -1.0),)
            ),
            "stream_has_no_term: product_revenue",
        ),
        (
            lambda: _finance_result(
                lines=(TemplateLineFactory("x", "pv_fom", None, "fom"),)
            ),
            "line_not_established",
        ),
    ],
)
def test_unknowns_refuse_with_their_name(make, reason):
    with pytest.raises(lc.LifecycleCostRefused, match=reason):
        lc.from_finance_result(make())


def TemplateLineFactory(key, stream, amount, *_):  # noqa: N802 — reads as the class it builds
    from services.finance.case import TemplateLine

    if stream == "pv_fom":
        return TemplateLine(key, "fom", amount, "opex")
    return TemplateLine(key, stream, amount, "opex")


def test_the_finance_report_carries_the_lifecycle_cost():
    from services.finance.report import assemble_finance_sections

    res = _finance_result()
    p = assemble_finance_sections(res, res.case).sections["project"].payload
    block = p["lifecycle_cost"]
    assert block["total"] == pytest.approx(lc.from_finance_result(res).total, rel=1e-12)
    assert block["total"] == pytest.approx(sum(block["by_term"].values()), rel=1e-12)
    assert len(block["guided"]) == 4
    # Not established: the reason, never a zero.
    res = _finance_result(wacc_nominal=None)
    p = assemble_finance_sections(res, res.case).sections["project"].payload
    assert p["lifecycle_cost"] == {"not_established": "wacc_nominal_missing"}


def test_the_stream_map_is_pinned():
    """L6: the map is exact; every ledger stream with a cost side has a term,
    and the revenue-only streams have none (a cost on one is refused)."""
    from services.finance.cashflow import STREAM_CLASS

    assert lc.STREAM_TERM == {
        "fom": "fixed_opex",
        "other": "fixed_opex",
        "lease": "fixed_opex",
        "eaas_fee": "fixed_opex",
        "dr_availability": "fixed_opex",
        "network_capacity": "fixed_opex",
        "demand_charge": "fixed_opex",
        "retail_fixed": "fixed_opex",
        "tax": "fixed_opex",
        "vom": "variable_opex",
        "energy_import": "variable_opex",
        "network_energy": "variable_opex",
        "energy_wholesale": "variable_opex",
        "certificates": "variable_opex",
        "energy_export": "variable_opex",
        "ancillary": "variable_opex",
        "ppa_settlement": "variable_opex",
        "cfd_settlement": "variable_opex",
        "dr_activation": "variable_opex",
        "fuel": "fuel",
        "bc_feedstock": "fuel",
        "lost_production": "unserved_energy",
        "bc_staff": "fixed_opex",
        "bc_maintenance": "fixed_opex",
        "bc_insurance": "fixed_opex",
        "bc_property_tax": "fixed_opex",
        "bc_consumables": "fixed_opex",
        "bc_network": "fixed_opex",
        "bc_land": "fixed_opex",
        "bc_sga": "fixed_opex",
        "bc_other": "fixed_opex",
    }
    revenue_only = {
        "product_revenue",
        "byproduct_revenue",
        "service_revenue",
        "lease_revenue",
        "capacity_revenue",
        "tariff_revenue",
        "power_passthrough",
        "premium_revenue",
        "other_revenue",
        "capex",
    }
    assert set(STREAM_CLASS) - revenue_only == set(lc.STREAM_TERM)


# ── the callers (grep test) ──────────────────────────────────────────────────


def _src(rel: str) -> str:
    return (BACKEND / rel).read_text(encoding="utf-8")


def test_the_callers_go_through_the_one_definition():
    """Planning (solver_service) and dispatch (the status bar) total the cost
    through `cost_totals.horizon_system_cost`, whose cells are the ones
    `lifecycle_cost.from_network` prices; the finance report carries its
    block. Scenarios and the report chapters of the study chain (DC chain 31,
    34) and every later `services/study_chain` module that totals cost
    import it too."""
    assert "horizon_cost_cells(n, cfg)" in _src("services/cost_totals.py")
    assert "horizon_cost_cells" in _src("services/study_chain/lifecycle_cost.py")
    assert "from_finance_result" in _src("services/finance/report.py")
    assert "horizon_system_cost" in _src("services/solver_service.py")
    assert "horizon_system_cost" in _src("routers/simulation.py")
    costing = re.compile(r"\b(npv|annuity|horizon_system_cost|discount_factor)\s*\(")
    for path in sorted((BACKEND / "services" / "study_chain").rglob("*.py")):
        if path.name == "lifecycle_cost.py":
            continue
        text = path.read_text(encoding="utf-8")
        if costing.search(text):
            assert "lifecycle_cost" in text, (
                f"{path.relative_to(BACKEND)} totals cost without "
                "services.study_chain.lifecycle_cost"
            )


def test_an_infinite_life_needs_a_horizon():
    inv = [Investment("x", 2030, 100.0, math.inf)]
    with pytest.raises(ValueError, match="infinite life needs a horizon"):
        lifecycle_cost(
            investments=inv, discount_rate=0.05, base_year=2030, currency_year=2030
        )
    r = lifecycle_cost(
        investments=inv,
        discount_rate=0.05,
        base_year=2030,
        currency_year=2030,
        horizon_years=3,
    )
    # A perpetuity: r × the overnight cost a year.
    assert [round(x.amount, 9) for x in r.rows] == [5.0, 5.0, 5.0]


def test_an_unknown_unavailable_term_is_refused():
    with pytest.raises(ValueError, match="unknown unavailable term"):
        lifecycle_cost(
            [],
            discount_rate=0.0,
            base_year=2030,
            currency_year=None,
            unavailable={"tax": "x"},
        )


def test_a_fractional_part_life_with_a_rebuy_is_refused():
    """S5 rounds the re-buy year; the annuity pays a fractional last year:
    the two would overlap, so it is refused rather than counted twice."""
    from services.finance.case import AssetPart

    res = _finance_result(
        parts=(AssetPart("inverter", 40_000.0, 4.4),),
        life=4.4,
        replacement_rule="part_lifetimes",
    )
    assert res.op.replacement_items
    with pytest.raises(
        lc.LifecycleCostRefused, match="fractional_part_life_with_rebuy"
    ):
        lc.from_finance_result(res)


def test_the_network_path_takes_a_study_rate_and_keeps_replacement_in_capital():
    from services.adequacy.slack import INVOLUNTARY_SLACK_CARRIER
    from services.solver_service import SolverConfig

    n = _network(INVOLUNTARY_SLACK_CARRIER)
    r0 = lc.from_network(n, SolverConfig(), currency_year=2025)
    r5 = lc.from_network(n, SolverConfig(), discount_rate=0.05, currency_year=2025)
    # One flat year at the base year: undiscounted either way.
    assert r5.total == pytest.approx(r0.total, rel=1e-12)
    assert (r5.discount_rate, r5.rate_basis, r5.currency_year) == (0.05, "real", 2025)
    assert r0.term_value(lc.REPLACEMENT) is None
    assert "included in capital" in r0.unavailable[lc.REPLACEMENT]
    capital = next(x for x in r0.guided() if x["key"] == "capital")
    assert capital["value"] == pytest.approx(r0.by_term[lc.CAPEX])


def test_a_bad_investment_or_one_sided_basis_is_refused():
    with pytest.raises(ValueError, match="capex or replacement"):
        Investment("a", 2030, 1.0, 1.0, term=lc.FUEL)
    with pytest.raises(ValueError, match="not finite"):
        Investment("a", 2030, float("inf"), 1.0)
    for cash, rate in (("real", "constant"), ("constant", "real")):
        with pytest.raises(ValueError, match="cash and rate bases"):
            lifecycle_cost(
                [],
                discount_rate=0.0,
                base_year=2030,
                currency_year=None,
                cash_basis=cash,
                rate_basis=rate,
            )


def test_campus_extra_assets_are_refused_by_name():
    import dataclasses
    from types import SimpleNamespace

    res = _finance_result()
    case = dataclasses.replace(
        res.case, extra_assets=(SimpleNamespace(name="chiller"),)
    )
    with pytest.raises(
        lc.LifecycleCostRefused, match="campus_assets_not_supported: chiller"
    ):
        lc.from_finance_result(SimpleNamespace(case=case, op=res.op, tl=res.tl))


def test_the_fold_is_per_cell_not_per_part():
    """M3: cells [1e16, 1] then [1, 1]: master folds each cell (1e16 + 1 is
    1e16; 1 + 1 is 2) and adds: 1e16 + 2."""
    import services.cost_totals as ct

    cells = [
        ct.CostCell("a", 2030, 1.0, ((lc.CAPEX, 1e16), (lc.FIXED_OPEX, 1.0))),
        ct.CostCell("b", 2030, 1.0, ((lc.CAPEX, 1.0), (lc.VARIABLE_OPEX, 1.0))),
    ]
    orig = ct.horizon_cost_cells
    ct.horizon_cost_cells = lambda n, cfg: cells
    try:
        assert ct.horizon_system_cost(None, None) == 1.0000000000000002e16
    finally:
        ct.horizon_cost_cells = orig


def test_fixed_om_is_its_own_term():
    """M16/M23: a network with fixed O&M books it as fixed_opex, inside the
    horizon total."""
    from services.adequacy.slack import INVOLUNTARY_SLACK_CARRIER
    from services.cost_totals import horizon_system_cost
    from services.solver_service import SolverConfig

    n = _network(INVOLUNTARY_SLACK_CARRIER, fom_cost=30.0)
    r = lc.from_network(n, SolverConfig())
    assert r.by_term[lc.FIXED_OPEX] == pytest.approx(80.0 * 30.0 * 4 / 8760)
    assert r.by_term[lc.CAPEX] == pytest.approx(80.0 * 120.0 * 4 / 8760)
    assert r.total == pytest.approx(horizon_system_cost(n, SolverConfig()), rel=1e-12)


def test_commercial_cells_carry_capex_and_variable_opex(monkeypatch):
    """M24: each commercial term's capital part is capex and its operating
    part variable OPEX, for its period's years."""
    import services.commercial.cost_rows as cr
    import services.cost_totals as ct
    from services.adequacy.slack import INVOLUNTARY_SLACK_CARRIER
    from services.solver_service import SolverConfig

    n = _network(INVOLUNTARY_SLACK_CARRIER)
    base = ct.horizon_cost_cells(n, SolverConfig())
    monkeypatch.setattr(
        cr,
        "commercial_cost_terms",
        lambda n, c, **k: {"items": [("demand", None, 5.0, 7.0)]},
    )
    cells = ct.horizon_cost_cells(n, SolverConfig())
    [extra] = cells[len(base) :]
    assert extra.technology == "commercial:demand"
    assert (
        extra.parts == ((lc.CAPEX, 5.0), (lc.VARIABLE_OPEX, 7.0)) and extra.years == 1.0
    )


def test_a_user_objective_scale_leaves_the_reported_total_alone():
    """L3: solved through `run_simulation` at a user objective scale ≠ 1, the
    total `horizon_system_cost` reports (and the lifecycle total) equals the
    `/results/cost_breakdown` total."""
    import queue
    import threading

    import routers.simulation as sim_router
    from routers.results import get_cost_breakdown
    from services.cost_totals import horizon_system_cost
    from services.solver_service import SolverConfig, run_simulation
    from tests.conftest import install_network_into_backend
    from tests.test_cost_totals_contract import _flat_network

    n = install_network_into_backend(_flat_network())
    cfg = SolverConfig(user_objective_scale=1e-3)
    status, _cond = run_simulation(
        cfg,
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: None,
    )
    assert status in ("ok", "optimal")
    sim_router._state["solver_config"] = cfg
    endpoint = float(get_cost_breakdown()["total"])
    assert horizon_system_cost(n, cfg) == pytest.approx(endpoint, rel=1e-9)
    assert lc.from_network(n, cfg).total == pytest.approx(endpoint, rel=1e-9)
    # Not the scaled objective: the scale is undone before the cost is read.
    assert endpoint > 1_000.0


# ── refusals and edges on a hand-built finance result ────────────────────────


def _hand(res, *, assets=None, fin=None, **op_over):
    """The finance result with its case's assets or inputs, or its operating
    cash's fields, replaced (as a caller could hand them over)."""
    import dataclasses
    from types import SimpleNamespace

    case = res.case
    if assets is not None:
        case = dataclasses.replace(case, assets=assets)
    if fin is not None:
        case = dataclasses.replace(case, inputs=case.inputs.model_copy(update=fin))
    op = dataclasses.replace(res.op, **op_over)
    return SimpleNamespace(case=case, op=op, tl=res.tl)


def test_a_hand_built_case_without_contingency_is_refused():
    res = _finance_result()
    with pytest.raises(lc.LifecycleCostRefused, match="^contingency_share_missing$"):
        lc.from_finance_result(_hand(res, fin={"contingency_share": None}))


def test_mixed_bases_are_accepted_at_a_rate_of_zero():
    r = lifecycle_cost(
        [CostItem("a", 2031, lc.FUEL, 100.0)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=2030,
        cash_basis="nominal",
        rate_basis="real",
    )
    assert r.total == 100.0


def test_a_line_not_established_is_refused_by_its_key():
    res = _finance_result()
    lines = {**res.op.lines, "bill": None}
    with pytest.raises(lc.LifecycleCostRefused, match="^line_not_established: bill$"):
        lc.from_finance_result(_hand(res, lines=lines))


def test_a_line_with_no_cost_on_an_unknown_stream_is_skipped():
    import numpy as np

    from services.finance.case import TemplateLine

    res = _finance_result()
    n = len(res.tl.years)
    lines = {**res.op.lines, "rev": np.full(n, 5.0), "nil": np.zeros(n)}
    meta = {
        **res.op.line_meta,
        "rev": TemplateLine("rev", "product_revenue", 5.0, "export"),
    }
    r = lc.from_finance_result(_hand(res, lines=lines, line_meta=meta))
    assert r.total == lc.from_finance_result(res).total
    assert {row.technology for row in r.rows} == {"bill", "pv", "pv_fom"}


def test_a_costed_line_without_meta_is_refused_naming_its_key():
    res = _finance_result()
    meta = {k: v for k, v in res.op.line_meta.items() if k != "bill"}
    with pytest.raises(
        lc.LifecycleCostRefused, match=r"^stream_has_no_term: bill \(line bill\)$"
    ):
        lc.from_finance_result(_hand(res, line_meta=meta))


def test_a_part_without_cost_or_life_is_refused_by_name():
    from services.finance.case import AssetFinance

    res = _finance_result()
    no_cost = (AssetFinance("pv", "Generator", None, 30.0),)
    with pytest.raises(
        lc.LifecycleCostRefused, match="^overnight_cost_missing: pv/investment$"
    ):
        lc.from_finance_result(_hand(res, assets=no_cost))
    no_life = (AssetFinance("pv", "Generator", 100_000.0, None),)
    with pytest.raises(
        lc.LifecycleCostRefused, match="^part_lifetime_missing: pv/investment$"
    ):
        lc.from_finance_result(_hand(res, assets=no_life))


def test_a_zero_replacement_with_no_life_is_skipped():
    from services.finance.replacements import Replacement

    res = _finance_result()
    x = Replacement(2033, "pv", None, 0.0, "fixed")
    r = lc.from_finance_result(_hand(res, replacement_items=((x, 0.0),)))
    assert r.total == lc.from_finance_result(res).total
    assert r.by_term[lc.REPLACEMENT] == 0.0


@pytest.mark.parametrize(
    "life,part,source",
    [
        (30.0, "investment", "fixed"),  # a stated renewal: no part life
        (30.0, None, "part_lifetimes"),  # no part named
        (30.0, "ghost", "part_lifetimes"),  # a part the asset does not have
        (math.inf, "investment", "part_lifetimes"),  # never replaced
    ],
)
def test_a_replacement_without_a_finite_part_life_is_refused(life, part, source):
    from services.finance.replacements import Replacement

    res = _finance_result(life=life)
    x = Replacement(2033, "pv", part, 1_000.0, source)
    with pytest.raises(
        lc.LifecycleCostRefused,
        match=rf"^replacement_life_unknown: pv/{part} \({source}, 2033\)$",
    ):
        lc.from_finance_result(_hand(res, replacement_items=((x, 1_000.0),)))


@pytest.mark.parametrize(
    "energy", [{}, {"pv": None}, {"pv": "established", "other": None}]
)
def test_energy_not_established_gives_no_levelised_cost(energy):
    res = _finance_result()
    energy = {k: res.op.energy_mwh["pv"] if v else v for k, v in energy.items()}
    r = lc.from_finance_result(_hand(res, energy_mwh=energy))
    assert (r.energy_mwh_pv, r.levelised_per_mwh) == (None, None)
    assert r.total == lc.from_finance_result(res).total


@pytest.mark.parametrize("mwh", [0.0, -5.0])
def test_no_levelised_cost_on_zero_or_negative_energy(mwh):
    r = lifecycle_cost(
        [CostItem("a", 2030, lc.FUEL, 10.0)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=2030,
        energy_mwh={2030: mwh},
    )
    assert r.energy_mwh_pv == mwh
    assert r.levelised_per_mwh is None


def test_an_infinite_rate_or_item_length_is_refused():
    with pytest.raises(ValueError, match="discount_rate must be a finite number"):
        lifecycle_cost([], discount_rate=math.inf, base_year=2030, currency_year=2030)
    with pytest.raises(ValueError, match="years must be > 0, not inf"):
        CostItem("a", 2030, lc.FUEL, 1.0, years=math.inf)


def test_a_guided_line_names_the_terms_it_leaves_out():
    r = lifecycle_cost(
        [CostItem("a", 2030, lc.CAPEX, 10.0), CostItem("a", 2030, lc.FUEL, 3.0)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=None,
        unavailable={lc.REPLACEMENT: "in capital"},
    )
    g = {x["key"]: x for x in r.guided()}
    assert g["capital"] == {
        "key": "capital",
        "label": "Capital (annualised CAPEX and replacements)",
        "value": 10.0,
        "excludes": {lc.REPLACEMENT: "in capital"},
    }
    assert "excludes" not in g["operation"] and "excludes" not in g["fuel"]


def test_a_zero_year_cell_is_dropped_from_the_network_cost(monkeypatch):
    import services.cost_totals as ct
    from services.solver_service import SolverConfig

    cells = [
        ct.CostCell("a", 2030, 0.0, ((lc.CAPEX, 7.0),)),
        ct.CostCell("b", 2030, 2.0, ((lc.CAPEX, 3.0), (lc.FIXED_OPEX, 0.0))),
    ]
    monkeypatch.setattr(ct, "horizon_cost_cells", lambda n, cfg: cells)
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=1, freq="h"))
    r = lc.from_network(n, SolverConfig())
    assert [(x.technology, x.term, x.amount, x.years) for x in r.rows] == [
        ("b", lc.CAPEX, 6.0, 2.0)
    ]
    assert r.total == 6.0


def test_only_the_staged_asset_is_escalated():
    """Several assets: the stage's factor applies to its own asset only, and
    a zero-cost asset named by a stage divides by nothing."""
    from services.finance.case import AssetFinance

    res = _finance_result()
    assets = (
        res.case.assets[0],
        AssetFinance("bess", "StorageUnit", 50_000.0, 30.0),
        AssetFinance("spare", "Generator", 0.0, 30.0),
    )
    stages = (("pv", 2031, 2031, 100_000.0 * 1.1 * 1.5), ("spare", 2031, 2031, 0.0))
    r = lc.from_finance_result(_hand(res, assets=assets, stage_items=stages))
    crf = 0.07 / (1 - 1.07**-30)
    first = {x.technology: x.amount for x in r.rows if x.term == lc.CAPEX}
    assert first["pv"] == pytest.approx(165_000.0 * crf, rel=1e-12)
    assert first["bess"] == pytest.approx(55_000.0 * crf, rel=1e-12)
    assert "spare" not in first


def test_rows_carry_the_undiscounted_amount_over_their_years():
    r = lifecycle_cost(
        [CostItem("a", 2030, lc.FUEL, 10.0, years=3)],
        [Investment("x", 2030, 1_000.0, 2.5)],
        discount_rate=0.0,
        base_year=2030,
        currency_year=2030,
    )
    assert [(x.technology, x.year, x.amount, x.years) for x in r.rows] == [
        ("a", 2030, 30.0, 3),
        ("x", 2030, 400.0, 1.0),
        ("x", 2031, 400.0, 1.0),
        ("x", 2032, 200.0, 0.5),
    ]


# ── cost_totals edges ────────────────────────────────────────────────────────


def test_an_unsolved_network_has_no_horizon_cost():
    from services.cost_totals import horizon_system_cost
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "B")
    assert horizon_system_cost(n, SolverConfig()) is None


def test_a_multi_year_cell_is_paid_in_each_of_its_years(monkeypatch):
    import services.cost_totals as ct

    cells = [ct.CostCell("a", 2030, 3.0, ((lc.CAPEX, 2.0), (lc.FIXED_OPEX, 1.0)))]
    monkeypatch.setattr(ct, "horizon_cost_cells", lambda n, cfg: cells)
    assert ct.horizon_system_cost(None, None) == 9.0


def test_a_multi_period_network_starts_at_its_first_period():
    import services.cost_totals as ct
    from services.solver_service import SolverConfig
    from tests.test_cost_totals_contract import PERIODS, _multi_period_network

    n = _multi_period_network()
    n.optimize(solver_name="highs", multi_investment_periods=True)
    cfg = SolverConfig(multi_investment_periods=True, investment_periods=PERIODS)
    assert ct._base_year(n) == 2030
    cells = ct.horizon_cost_cells(n, cfg)
    assert {(c.year, c.years) for c in cells} == {
        (2030, 5.0),
        (2035, 5.0),
        (2040, 3.0),
    }
    assert lc.from_network(n, cfg).base_year == 2030


def test_unserved_carriers_need_generators_with_a_carrier():
    from types import SimpleNamespace

    from services.cost_totals import _unserved_carriers

    none = (frozenset(), frozenset())
    assert _unserved_carriers(SimpleNamespace()) == none
    assert _unserved_carriers(SimpleNamespace(generators=pd.DataFrame())) == none
    no_carrier = pd.DataFrame({"p_nom": [1.0]}, index=["load_shedding_L"])
    assert _unserved_carriers(SimpleNamespace(generators=no_carrier)) == none
    assert _unserved_carriers(pypsa.Network()) == none


def test_only_a_generator_on_a_slack_carrier_is_unserved_energy():
    from services.adequacy.slack import INVOLUNTARY_SLACK_CARRIER as SLACK
    from services.cost_totals import horizon_cost_cells
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "B")
    n.add("Carrier", SLACK)
    n.add("Load", "L", bus="B", p_set=20.0)
    n.add(
        "Generator",
        "__voll_L",
        bus="B",
        carrier=SLACK,
        p_nom=1_000.0,
        marginal_cost=5_000.0,
    )
    n.add(
        "StorageUnit",
        "s",
        bus="B",
        carrier=SLACK,
        p_nom=10.0,
        max_hours=4.0,
        state_of_charge_initial=40.0,
        cyclic_state_of_charge=False,
        marginal_cost=1.0,
    )
    n.optimize(solver_name="highs", include_objective_constant=False)
    ops = {
        (c.technology, t): v
        for c in horizon_cost_cells(n, SolverConfig())
        for t, v in c.parts
        if t in (lc.VARIABLE_OPEX, lc.UNSERVED_ENERGY) and v
    }
    assert ops == pytest.approx(
        {
            (f"StorageUnit:{SLACK}", lc.VARIABLE_OPEX): 40.0,
            (f"Generator:{SLACK}", lc.UNSERVED_ENERGY): 40.0 * 5_000.0,
        }
    )


def _with_counterfactual(res, *cf_lines, **op_over):
    """The finance result with a counterfactual of these template lines."""
    import dataclasses

    from services.finance.case import Template

    out = _hand(res, **op_over)
    cf = (Template(first_year=2031, lines=cf_lines, energy_mwh={}),)
    out.case = dataclasses.replace(res.case, counterfactual=cf)
    return out


def _booked(r, key):
    return {x.year: x.amount for x in r.rows if x.technology == key}


def test_a_shared_line_books_only_the_cost_the_investment_adds():
    """LIFECYCLE-RATE-1: the engine's cash for a line the counterfactual also
    books is its difference (inc_net), so the block books the extra cost the
    investment causes and excludes, not nets, a year it saves. Per year:
    booked extra − unbooked saving == actual cost − counterfactual cost."""
    import numpy as np

    from services.finance.case import TemplateLine

    res = _finance_result()
    years = [int(y) for y in res.tl.years]
    actual = np.zeros(len(years))
    cf_year = -5_000.0
    # Operating years alternate a saving (3,000 < 5,000) and an extra (8,000).
    op_years = [i for i, y in enumerate(years) if y >= 2031]
    for j, i in enumerate(op_years):
        actual[i] = -3_000.0 if j % 2 == 0 else -8_000.0
    got = lc.from_finance_result(
        _with_counterfactual(
            res,
            TemplateLine("bill", "energy_import", cf_year, "tariff"),
            lines={**res.op.lines, "bill": actual},
        )
    )
    booked = _booked(got, "bill")
    assert booked == {years[i]: 3_000.0 for j, i in enumerate(op_years) if j % 2}
    for i in op_years:
        a, c = -actual[i], -cf_year
        saving = max(c - a, 0.0)
        assert booked.get(years[i], 0.0) - saving == a - c


def test_a_counterfactual_revenue_on_a_shared_line_is_no_cost():
    """SURVIVOR-ON-THE-FIX-1: the counterfactual's cost part is clipped like
    the actual's. Its line is +5,000 (revenue), the actual's −3,000: the
    investment adds 3,000 of cost, not 8,000."""
    import numpy as np

    from services.finance.case import TemplateLine

    res = _finance_result()
    years = [int(y) for y in res.tl.years]
    actual = np.array([-3_000.0 if y >= 2031 else 0.0 for y in years])
    got = lc.from_finance_result(
        _with_counterfactual(
            res,
            TemplateLine("bill", "energy_import", 5_000.0, "tariff"),
            lines={**res.op.lines, "bill": actual},
        )
    )
    assert _booked(got, "bill") == {y: 3_000.0 for y in years if y >= 2031}


def test_a_new_asset_line_the_counterfactual_shares_at_zero_is_booked_in_full():
    """The new asset's FOM, shared with a counterfactual that books it at 0
    (the asset absent there), stays a cost of the investment."""
    from services.finance.case import TemplateLine

    res = _finance_result()
    alone = lc.from_finance_result(res)
    shared = lc.from_finance_result(
        _with_counterfactual(
            res, TemplateLine("pv_fom", "fom", 0.0, "opex", source="asset")
        )
    )
    assert _booked(shared, "pv_fom") == _booked(alone, "pv_fom") != {}


def test_a_key_on_one_side_only():
    """A key only the counterfactual books is never booked; a key only the
    actual books is booked in full, as without a counterfactual."""
    from services.finance.case import TemplateLine

    res = _finance_result()
    alone = lc.from_finance_result(res)
    got = lc.from_finance_result(
        _with_counterfactual(
            res, TemplateLine("grid_fee", "energy_import", -9_000.0, "tariff")
        )
    )
    assert "grid_fee" not in {x.technology for x in got.rows}
    assert got.total == alone.total


def test_a_counterfactual_not_established_is_refused(monkeypatch):
    """The counterfactual cash is built by the engine's `build_operating`; a
    reason or a missing line there refuses: never read as 0."""
    import dataclasses

    import services.finance.cashflow as cashflow
    from services.finance.case import TemplateLine

    res = _finance_result()
    hand = _with_counterfactual(
        res, TemplateLine("bill", "energy_import", -5_000.0, "tariff")
    )
    real = cashflow.build_operating
    calls = []

    def build(case, tl):
        calls.append(case)
        return real(case, tl)

    monkeypatch.setattr(cashflow, "build_operating", build)
    lc.from_finance_result(hand)
    assert calls and calls[0].templates == hand.case.counterfactual
    assert calls[0].counterfactual == ()

    def not_established(case, tl):
        op = real(case, tl)
        return dataclasses.replace(
            op, reasons={**op.reasons, "operating": ["tariff_missing"]}
        )

    monkeypatch.setattr(cashflow, "build_operating", not_established)
    with pytest.raises(
        lc.LifecycleCostRefused,
        match="^counterfactual_not_established: tariff_missing$",
    ):
        lc.from_finance_result(hand)

    def line_missing(case, tl):
        op = real(case, tl)
        return dataclasses.replace(op, lines={**op.lines, "bill": None})

    monkeypatch.setattr(cashflow, "build_operating", line_missing)
    with pytest.raises(
        lc.LifecycleCostRefused,
        match="^counterfactual_line_not_established: bill$",
    ):
        lc.from_finance_result(hand)


def test_the_degradation_pair_is_skipped_on_the_counterfactual_side():
    from services.finance.case import DEGRADATION_SOURCE, TemplateLine

    res = _finance_result()
    alone = lc.from_finance_result(res)
    got = lc.from_finance_result(
        _with_counterfactual(
            res,
            TemplateLine("pv_fom", "fom", -2_000.0, "opex", source=DEGRADATION_SOURCE),
        )
    )
    assert _booked(got, "pv_fom") == _booked(alone, "pv_fom") != {}


def test_operating_not_established_in_the_cash_is_refused_by_name():
    """The operating cash is not established (e.g. a degradation rate missing
    on the energy line only, its lines still set): never priced around."""
    res = _finance_result()
    reasons = {**res.op.reasons, "operating": ["degradation_missing:pv"]}
    with pytest.raises(
        lc.LifecycleCostRefused,
        match="^operating_not_established: degradation_missing:pv$",
    ):
        lc.from_finance_result(_hand(res, reasons=reasons))


def test_multi_period_fixed_om_is_in_the_cost_and_the_total():
    """M16/M23 class: on a multi-period network, fixed O&M is a `fixed_opex`
    part of each period's cell and in the horizon total, years-weighted."""
    import services.cost_totals as ct
    from services.economics import statistics_fom_lookup
    from services.solver.periodized_costs import periodized_cost_view
    from services.solver_service import SolverConfig
    from tests.test_cost_totals_contract import PERIODS, _multi_period_network

    n = _multi_period_network()
    n.generators.loc[["g", "pv"], "fom_cost"] = [15.0, 25.0]
    n.optimize(solver_name="highs", multi_investment_periods=True)
    cfg = SolverConfig(multi_investment_periods=True, investment_periods=PERIODS)
    with periodized_cost_view(n, cfg) as view:
        fom = statistics_fom_lookup(view)
    cells = ct.horizon_cost_cells(n, cfg)
    got = {}
    for c in cells:
        v = sum(x for t, x in c.parts if t == lc.FIXED_OPEX)
        if v:
            got[(c.technology, c.year)] = v
    want = {(f"{comp}:{car}", p): v for (comp, car, p), v in fom.items() if v}
    assert want and got == pytest.approx(want, rel=1e-12)
    years = {c.year: c.years for c in cells}
    rest = math.fsum(
        x * c.years for c in cells for t, x in c.parts if t != lc.FIXED_OPEX
    )
    fom_total = math.fsum(v * years[p] for (_t, p), v in want.items())
    assert fom_total > 0
    total = ct.horizon_system_cost(n, cfg)
    assert total - rest == pytest.approx(fom_total, rel=1e-9)


@pytest.mark.live_solve
@pytest.mark.parametrize(
    ("basis", "total", "capital", "operation", "first"),
    [
        ("real", 75_100_030.561143, 63_656_933.63, 11_443_096.93, 60_024_312.85),
        # REAL-RATE-1 moved it by the rate alone: on the old basis the old figures stand.
        ("nominal", 68_799_859.43450959, 57_083_216.96, 11_716_642.48, 54_477_573.17),
    ],
)
def test_eh_h2_hub_lifecycle_cost_is_pinned(
    monkeypatch, basis, total, capital, operation, first
):
    """The restated figure on the shipped eh_h2_hub (GK B condition 4): the
    degradation pair skipped, and the lines its counterfactual shares (the
    bill, the new assets' FOM) booked only where they add cost."""
    from tests.test_template_finance_defaults import T, _case

    shipped = T.solver_config
    monkeypatch.setattr(
        T, "solver_config", lambda t: {**shipped(t), "annuity_rate_basis": basis}
    )
    _case_, res = _case("eh_h2_hub")
    got = lc.from_finance_result(res)
    lines = {x["key"]: x["value"] for x in got.guided()}
    # E5-24: the first investment is paid a year before the case's year, so in money a 1.02nd less.
    # `first` is that investment net of the value left after 15 years at 7 %, by hand from the sizes.
    earlier = first * (1 - 1 / 1.02)
    assert got.total == pytest.approx(total - earlier, abs=0.02)
    assert lines["capital"] == pytest.approx(capital - earlier, abs=0.02)
    assert lines["operation"] == pytest.approx(operation, abs=0.01)
    assert lines["fuel"] == lines["unserved_energy"] == 0.0
