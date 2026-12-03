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
    books it (`Operating.stage_items`); stage 1 is not escalated."""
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
    assert pv[0].amount == pytest.approx(1000.0 * 1.1 * crf(40.0), rel=1e-12)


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
