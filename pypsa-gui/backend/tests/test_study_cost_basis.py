"""The study's cost and energies on a staged, discounted plan (.scratch/study-cost-lcoe).

The LP charges each period its present value × years; the solve stamps those
weights and restores the network's own. Every literal here is worked by hand:
two periods of one 8,760 h snapshot, 3 and 5 years, weights 3.0 and 4.0.
"""

from __future__ import annotations

import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.energy_hub import AvailabilityTarget, DtcConfig

from services.adequacy import eh_report as R
from services.adequacy import front as F
from services.adequacy import solve_basis as SB
from services.adequacy.eh_review import review_report
from services.adequacy.frontier import knee_index
from services.adequacy.report import cost_before_shortfall
from services.reports import evidence as E
from services.solver.assumptions import (
    SOLVE_DISCOUNT_META,
    SOLVE_MULTI_META,
    SOLVE_STRATEGY_META,
)
from services.solver_service import SolverConfig


def _staged() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(
        pd.MultiIndex.from_product(
            [[2027, 2030], pd.date_range("2027-01-01", periods=1, freq="h")],
            names=["period", "timestep"],
        )
    )
    n.investment_periods = [2027, 2030]
    n.investment_period_weightings["years"] = [3.0, 5.0]
    # As after a solve: the network's own weights are back.
    n.investment_period_weightings["objective"] = [3.0, 5.0]
    n.snapshot_weightings.loc[:, :] = 8760.0
    n.meta[SOLVE_DISCOUNT_META] = {
        "ref_year": 2027,
        "real_rate": 0.07,
        "factors": {"2027": 3.0, "2030": 4.0},
    }
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "el", bus="b", carrier="AC", p_set=10.0)
    return n


def _capture(n) -> dict:
    # 1 MW shed all year in each period at 5,000 EUR/MWh.
    shed = pd.DataFrame({"el": 1.0}, index=n.snapshots)
    return {
        "lost_load_t": shed,
        "voll_eur_per_mwh": 5000.0,
        "lost_load_total_mwh": 70_080.0,  # 8,760 × (3 + 5)
        "lost_load_cost_eur": 350_400_000.0,
    }  # undiscounted


def test_shed_cost_comes_off_at_the_weights_the_solve_charged():
    """h2 09: the LP charged 8,760 × (3 + 4) × 5,000 = 306.6 m EUR of shed."""
    n = _staged()
    n._objective = 316_600_000.0
    assert cost_before_shortfall(n, _capture(n)) == pytest.approx(10_000_000.0)


def test_product_slack_energy_counts_every_year_of_each_period():
    """h2 11: 2 MW bought all year is 8,760 × 2 × (3 + 5) MWh."""
    n = _staged()
    n.add("Generator", "buy", bus="b", p_nom=5.0)
    n.generators_t.p = pd.DataFrame({"buy": 2.0}, index=n.snapshots)
    n._objective = 1.0
    assert R._weighted_energy(n, "buy") == pytest.approx(140_160.0)


def test_front_annual_cost_divides_by_the_years_the_objective_counted():
    assert F._objective_years(_staged()) == pytest.approx(7.0)


# ── the hand case: present value ÷ present value ─────────────────────────


def _with_series(n):
    """`el` (10 MW, fixed) and `it` (4 MW, then 6 MW)."""
    n.add(
        "Load",
        "it",
        bus="b",
        carrier="AC",
        p_set=pd.Series([4.0, 6.0], index=n.snapshots),
    )
    return n


def test_cost_per_mwh_is_present_value_over_present_value_on_the_hand_case():
    """Served 13 MW then 15 MW (1 MW shed): 8,760 × (3 × 13 + 4 × 15) = 867,240 MWh. Cost
    43.362 m EUR → 50 EUR/MWh.
    Bite: leave out the fixed load, the shed, or weigh on the years (8,760 × 114)."""
    n = _with_series(_staged())
    n._objective = 306_600_000.0 + 43_362_000.0
    served, why = SB.served_electricity_mwh(n, _capture(n))
    assert why is None and served == pytest.approx(867_240.0)
    cost, why = SB.study_cost(n, _capture(n))
    assert why is None
    assert R.compute_tea(
        cost_eur=cost, served_energy_mwh=served
    ).lcoe_eur_per_mwh == pytest.approx(50.0)


def test_shed_electricity_counts_electrical_loads_only():
    n = _staged()
    n.add("Bus", "h", carrier="H2")
    n.add("Load", "h2", bus="h", carrier="H2", p_set=2.0)
    shed = pd.DataFrame({"el": 1.0, "h2": 5.0}, index=n.snapshots)
    assert SB.shed_electricity_mwh(n, {"lost_load_t": shed}) == pytest.approx(61_320.0)


def test_a_single_period_counts_every_weight_once():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.snapshot_weightings.loc[:, :] = 4380.0
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "el", bus="b", carrier="AC", p_set=10.0)
    n._objective = 1_000_000.0
    assert SB.period_weights(n) == {}
    assert SB.served_electricity_mwh(n, {}) == (pytest.approx(87_600.0), None)
    assert SB.study_cost(n, {"lost_load_cost_eur": 400_000.0}) == (
        pytest.approx(600_000.0),
        None,
    )
    assert SB.objective_years(n) == pytest.approx(1.0)


# ── a site that also delivers a product (owner decision STUDY-LCOE-2) ────


@pytest.mark.parametrize("carrier", ["H2", "NH3", "concentrate"])
def test_a_product_site_has_no_cost_per_mwh_and_says_why(carrier):
    n = _staged()
    n.add("Bus", "p", carrier=carrier)
    n.add("Load", "offtake", bus="p", carrier=carrier, p_set=2.0)
    assert SB.served_electricity_mwh(n, {}) == (None, SB.PRODUCT)
    tea = R.compute_tea(cost_eur=1.0e6, served_energy_mwh=None, reason=SB.PRODUCT)
    assert tea.lcoe_eur_per_mwh is None and tea.lcoe_status == "skipped"
    assert tea.lcoe_note == (
        "Left out: the site delivers another product besides electricity, "
        "and the study's cost covers both"
    )


@pytest.mark.parametrize(
    ("carriers", "code"),
    [
        (("heat",), SB.HEAT),
        (("", "district heat"), SB.HEAT),
        (("heat", "H2"), SB.PRODUCT),
    ],
)
def test_a_site_that_supplies_heat_says_so(carriers, code):
    """Owner decision STUDY-LCOE-3. A Load without a carrier takes its bus's."""
    n = _staged()
    for i, c in enumerate(carriers):
        n.add("Bus", f"p{i}", carrier=c or "heat")
        n.add("Load", f"l{i}", bus=f"p{i}", carrier=c, p_set=2.0)
    assert SB.served_electricity_mwh(n, {}) == (None, code)
    tea = R.compute_tea(cost_eur=1.0e6, served_energy_mwh=None, reason=SB.HEAT)
    assert tea.lcoe_status == "skipped"
    assert tea.lcoe_note == (
        "Left out: the site also supplies heat, and the study's cost covers both"
    )


def test_a_product_load_that_asks_for_nothing_leaves_the_cost_per_mwh():
    n = _staged()
    n.add("Bus", "p", carrier="H2")
    n.add("Load", "offtake", bus="p", carrier="H2", p_set=0.0)
    assert SB.served_electricity_mwh(n, {}) == (pytest.approx(613_200.0), None)


def test_the_product_reason_comes_before_an_unknown_discount():
    """Running the study again would not give a product site the figure."""
    n = _staged()
    del n.meta[SOLVE_DISCOUNT_META]
    n.add("Bus", "p", carrier="H2")
    n.add("Load", "offtake", bus="p", carrier="H2", p_set=2.0)
    assert SB.served_electricity_mwh(n, {}) == (None, SB.PRODUCT)


# ── reasons ──────────────────────────────────────────────────────────────


def test_a_staged_solve_without_its_stamp_establishes_neither_figure():
    n = _staged()
    n._objective = 1.0e9
    del n.meta[SOLVE_DISCOUNT_META]
    assert SB.study_cost(n, _capture(n)) == (None, SB.WEIGHTS_UNKNOWN)
    # Nothing shed: the objective is the cost, but the energy's weights are still unknown.
    assert SB.study_cost(n, {}) == (1.0e9, None)
    assert SB.served_electricity_mwh(n, {}) == (None, SB.WEIGHTS_UNKNOWN)
    assert SB.shed_electricity_mwh(n, _capture(n)) is None
    assert F._objective_years(n) is None


def test_a_stamp_of_no_discount_reads_the_networks_own_weights():
    n = _staged()
    n.meta[SOLVE_DISCOUNT_META] = None
    n.meta[SOLVE_MULTI_META] = True
    assert SB.period_weights(n) == {2027: 3.0, 2030: 5.0}
    # Solved before that was stamped: whether the weights counted is not known.
    del n.meta[SOLVE_MULTI_META]
    assert SB.period_weights(n) is None


def test_a_solve_without_multi_investment_counts_each_period_once():
    """PyPSA ignores the period weights then: 9 MW × 2 × 8,760 h served, 1 MW shed."""
    n = _staged()
    n.meta[SOLVE_DISCOUNT_META] = None
    n.meta[SOLVE_MULTI_META] = False
    n._objective = 95_484_000.0  # 7,884,000 of plant and 87,600,000 of shed
    assert SB.study_cost(n, _capture(n)) == (pytest.approx(7_884_000.0), None)
    assert SB.served_electricity_mwh(n, _capture(n)) == (pytest.approx(157_680.0), None)


def test_a_stamp_without_one_of_the_periods_is_unknown():
    n = _staged()
    n.meta[SOLVE_DISCOUNT_META]["factors"].pop("2030")
    assert SB.period_weights(n) is None


@pytest.mark.parametrize(
    ("strategy", "code"), [("myopic", SB.MYOPIC), ("rolling", SB.ROLLING)]
)
def test_a_solve_in_parts_has_no_study_cost(strategy, code):
    n = _staged()
    n._objective = 1.0e9
    n.meta[SOLVE_STRATEGY_META] = strategy
    assert SB.study_cost(n, {}) == (None, code)


def test_every_reason_reads_in_words():
    for code in (
        SB.OBJECTIVE_NOT_FINITE,
        SB.WEIGHTS_UNKNOWN,
        SB.MYOPIC,
        SB.ROLLING,
        SB.NO_ENERGY,
        SB.PRODUCT,
    ):
        assert SB.reason_text(code) != code
    assert SB.reason_text(None) is None and SB.reason_text("new_code") == "new_code"


# ── one test per consumer (GK A L2): the loops, the frontier sweep and the
#    workbook sheet are beside their own suites ───────────────────────────


MYOPIC_WORDS = "solved one period at a time"


def _no_cost_solve(monkeypatch):
    import services.solver_service as solver

    def fake(cfg, n, lock, stop_event, log_queue, state_update=None, **kw):
        state_update(
            adequacy_report={
                "target": {"system": {"cap_mwh": 10.0, "achieved_ens_mwh": 1.0}},
                "cost": {
                    "total_system_cost_eur": None,
                    "total_system_cost_reason": SB.MYOPIC,
                },
            }
        )
        return "ok", "optimal"

    monkeypatch.setattr(solver, "run_simulation", fake)


def _args() -> dict:
    return {
        "lock": threading.RLock(),
        "stop_event": threading.Event(),
        "log_queue": queue.SimpleQueue(),
    }


CFG = SolverConfig(voll=1000.0, ens_cap_permyriad=1000.0)


def test_a_lever_option_says_why_it_has_no_cost(monkeypatch):
    from services.adequacy.levers import compare_lever_scenarios
    from tests.test_energy_hub_levers import _off_grid_network

    _no_cost_solve(monkeypatch)
    table = compare_lever_scenarios(
        _off_grid_network(),
        CFG,
        **_args(),
        kind="storage_duration",
        values=(4.0,),
        availability=AvailabilityTarget(ens_cap_permyriad=1000.0),
    )
    (opt,) = table["options"]
    assert opt["cost_at_target_eur"] is None and MYOPIC_WORDS in opt["cost_reason"]


def test_a_redundancy_option_says_why_it_has_no_cost(monkeypatch):
    from services.adequacy.redundancy import compare_redundancy_scenarios
    from tests.test_energy_hub_redundancy import _network

    _no_cost_solve(monkeypatch)
    table = compare_redundancy_scenarios(
        _network(),
        CFG,
        **_args(),
        scenarios=("base",),
        availability=AvailabilityTarget(ens_cap_permyriad=1000.0),
    )
    (opt,) = table["options"]
    assert opt["cost_at_target_eur"] is None and MYOPIC_WORDS in opt["cost_reason"]


def test_a_planning_contingency_says_why_it_has_no_cost(monkeypatch):
    from services.adequacy.dtc import run_dtc_planning
    from tests.test_energy_hub_dtc_planning import _planning_network

    _no_cost_solve(monkeypatch)
    table = run_dtc_planning(
        _planning_network(),
        CFG,
        **_args(),
        dtc=DtcConfig(
            critical_bus_ids=["crit"],
            critical_load_ids=["critical"],
            islanding_contingencies=["import_poc"],
        ),
    )
    (row,) = table["contingencies"]
    assert row["cost_at_target_eur"] is None and MYOPIC_WORDS in row["cost_reason"]


def _no_cost_sections() -> dict:
    note = f"Study cost not established: {SB.reason_text(SB.MYOPIC)}"
    return {
        "cost": {
            "status": "not_established",
            "note": note,
            "payload": {"total_system_cost_eur": None, "reason": SB.MYOPIC},
        },
        "tea": {
            "status": "not_established",
            "note": "Cost per MWh served not established",
            "payload": {},
        },
    }


def test_the_review_says_once_why_there_is_no_cost():
    out = review_report(
        {
            "completeness": {"cost": "not_established", "tea": "not_established"},
            "sections": _no_cost_sections(),
        }
    )
    about = [f for f in out["findings"] if "cost" in f["id"] or "tea" in f["id"]]
    assert [f["id"] for f in about] == ["cost_not_established"]
    assert MYOPIC_WORDS in about[0]["title"]
    assert "full horizon" in about[0]["recommendation"]


def test_the_review_keeps_the_solves_own_failure_for_a_study_that_did_not_solve():
    """No payload: the cost is missing because the solve failed, not for its basis."""
    sections = {
        "cost": {
            "status": "not_established",
            "note": "ens_solve failed",
            "payload": None,
        }
    }
    out = review_report(
        {"completeness": {"cost": "not_established"}, "sections": sections}
    )
    ids = [f["id"] for f in out["findings"]]
    assert "not_established_cost" in ids and "cost_not_established" not in ids


def test_the_report_chapter_says_why_a_figure_is_missing():
    from tests.test_report_evidence import _populated

    report = _populated()
    report["cost_at_target_eur"] = None
    report["completeness"].update(cost="not_established", levers="ok")
    report["sections"]["cost"] = _no_cost_sections()["cost"]
    report["tea"].update(
        lcoe_eur_per_mwh=None,
        lcoe_status="not_established",
        lcoe_note=f"Not established: {SB.reason_text(SB.MYOPIC)}",
    )
    report["sections"]["frontier"]["payload"]["points"][2].update(
        status="cost_not_established", cost_reason=SB.reason_text(SB.MYOPIC)
    )
    report["sections"]["levers"] = {
        "status": "ok",
        "note": None,
        "payload": {
            "options": [
                {"cost_at_target_eur": None, "cost_reason": SB.reason_text(SB.MYOPIC)}
            ]
            * 2
        },
    }
    tables = E.collect_evidence(
        eh_report=report, study_report=None, worksheet=None
    ).tables
    head = dict(tables["headline"].rows)
    assert MYOPIC_WORDS in head["Cost at target"]
    assert MYOPIC_WORDS in head["Cost per MWh served (study)"]
    assert MYOPIC_WORDS in dict(tables["tea"].rows)["Cost per MWh served (study)"]
    assert MYOPIC_WORDS in tables["frontier"].rows[2][2]
    assert dict(tables["levers"].rows)["Cost not established"] == SB.reason_text(
        SB.MYOPIC
    )


# ── the snapshot column of each term, and Loads switched off ─────────────


def test_cost_reads_the_objective_column_and_energy_the_generators_column():
    """The objective column is half the generators column: 4,380 h against 8,760 h.
    Shed cost 4,380 × (3 + 4) × 1 MW × 5,000 = 153.3 m EUR; shed 8,760 × 7 = 61,320 MWh;
    served 8,760 × 7 × 9 MW = 551,880 MWh."""
    n = _staged()
    n.snapshot_weightings["objective"] = 4380.0
    n._objective = 153_300_000.0 + 5_518_800.0
    assert SB.study_cost(n, _capture(n)) == (pytest.approx(5_518_800.0), None)
    assert SB.shed_electricity_mwh(n, _capture(n)) == pytest.approx(61_320.0)
    assert SB.served_electricity_mwh(n, _capture(n)) == (
        pytest.approx(551_880.0),
        None,
    )
    assert SB.objective_years(n) == pytest.approx(3.5)


def test_a_switched_off_load_is_no_demand_but_its_shed_still_counts():
    """PyPSA writes the 3 MW of a Load that is off into ``loads_t.p``, and leaves it out
    of the balance. Its slack (2 MW) covers `el`'s shortfall: 8 of 10 MW are served,
    8,760 × 7 × 8 = 490,560 MWh."""
    n = _staged()
    n.add("Load", "off", bus="b", carrier="AC", p_set=3.0, active=False)
    n.add("Generator", "g", bus="b", p_nom=8.0)
    n.add("Generator", "slack", bus="b", p_nom=100.0, marginal_cost=5000.0)
    n.optimize(solver_name="highs", multi_investment_periods=True)
    assert n.loads_t.p["off"].tolist() == [3.0, 3.0]
    shed = pd.DataFrame(
        {"el": 0.0, "off": n.generators_t.p["slack"]}, index=n.snapshots
    )
    assert shed["off"].tolist() == pytest.approx([2.0, 2.0])
    served, why = SB.served_electricity_mwh(n, {"lost_load_t": shed})
    assert why is None and served == pytest.approx(490_560.0)


def test_a_solved_site_with_a_switched_off_load_costs_49_12_per_mwh():
    """The second pass's site: 3 and 5 years at 7 % real, F = 3 and 5 × 1.07⁻³ = 4.081489. Demand
    5, 8 and 13 MW for 2,920 h each, 9 MW built, a 3 MW Load off. Served 7.081489 × 2,920 × (5 +
    8 + 9) = 454,915 MWh. A year costs 40 × 64,240 + 9 × 65,096.53 EUR: 49.12 EUR per MWh.
    Bite: count the 3 MW (34.86 EUR/MWh), or drop the shed of the Load that is off."""
    from services.solver_service import run_simulation

    n = pypsa.Network()
    hours = pd.date_range("2027-01-01", periods=3, freq="h")
    n.set_snapshots(
        pd.MultiIndex.from_product([[2027, 2030], hours], names=["period", "timestep"])
    )
    n.investment_periods = [2027, 2030]
    n.investment_period_weightings["years"] = [3.0, 5.0]
    n.snapshot_weightings.loc[:, :] = 2920.0
    n.add("Bus", "b", carrier="AC")
    demand = pd.Series([5.0, 8.0, 13.0] * 2, index=n.snapshots)
    n.add("Load", "el", bus="b", carrier="AC", p_set=demand)
    n.add("Load", "off", bus="b", carrier="AC", p_set=3.0, active=False)
    n.add(
        "Generator",
        "g",
        bus="b",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=9.0,
        capital_cost=65_096.53,
        marginal_cost=40.0,
        build_year=2027,
        lifetime=30,
    )
    cfg = SolverConfig(
        solver_name="highs",
        voll=5000.0,
        multi_investment_periods=True,
        auto_discount_periods=True,
        discount_rate=0.07,
        inflation_rate=0.0,
    )
    sink: dict = {}
    args = (cfg, n, threading.RLock(), threading.Event(), queue.SimpleQueue())
    assert run_simulation(*args, state_update=lambda **k: sink.update(k))[0] == "ok"
    served, _ = SB.served_electricity_mwh(n, sink["last_lost_load"])
    cost, _ = SB.study_cost(n, sink["last_lost_load"])
    assert served == pytest.approx(454_915.0, abs=1.0)
    assert R.compute_tea(
        cost_eur=cost, served_energy_mwh=served
    ).lcoe_eur_per_mwh == pytest.approx(49.12, abs=0.001)


def test_a_switched_off_product_load_leaves_the_cost_per_mwh():
    n = _staged()
    n.add("Bus", "h", carrier="H2")
    n.add("Load", "h2", bus="h", carrier="H2", p_set=2.0, active=False)
    assert SB.product_loads(n) == [] and SB.unmet_products(n, {}) == []
    assert SB.served_electricity_mwh(n, {}) == (pytest.approx(613_200.0), None)


def test_a_switched_off_loads_shed_counts_toward_the_product_it_covered():
    """1 MW shed by a Load that is off on the hydrogen bus, of the 20 MW asked there. An
    electrical Load's shed on that bus is not hydrogen."""
    n = _hub(0.0)
    n.add("Load", "off", bus="p", carrier="H2", p_set=5.0, active=False)
    n.add("Load", "aux", bus="p", carrier="AC", p_set=5.0)
    shed = pd.DataFrame({"off": 1.0, "aux": 1.0}, index=n.snapshots)
    (u,) = SB.unmet_products(n, {"lost_load_t": shed})
    assert u["loads"] == ["offtake"]
    assert u["demand"] == pytest.approx(1_401_600.0) and u["share"] == pytest.approx(
        0.05
    )


# ── unmet product (GK A L7) ──────────────────────────────────────────────


def _hub(short_mw: float) -> pypsa.Network:
    n = _staged()
    n.add("Bus", "p", carrier="H2")
    n.add("Load", "offtake", bus="p", carrier="H2", p_set=20.0)
    n.add("Generator", "lost", bus="p", p_nom=20.0)
    n.generators["process_role"] = "shortfall"
    n.generators_t.p = pd.DataFrame({"lost": short_mw}, index=n.snapshots)
    return n


def _review(unmet) -> list[dict]:
    out = review_report(
        {
            "completeness": {},
            "sections": {
                "multi_energy": {"status": "ok", "payload": {"unmet_products": unmet}}
            },
        }
    )
    return [f for f in out["findings"] if f["id"].startswith("unmet_product")]


def test_unmet_product_is_a_finding_with_its_quantity_and_share():
    """2 MW from the shortfall generator and 1 MW shed of 20 MW: 8,760 × 8 years × 3 MW."""
    n = _hub(2.0)
    shed = pd.DataFrame({"offtake": 1.0}, index=n.snapshots)
    (u,) = SB.unmet_products(n, {"lost_load_t": shed})
    assert (u["product"], u["name"], u["unit"]) == ("H2", "Hydrogen", "MWh")
    assert u["unmet"] == pytest.approx(210_240.0) and u["share"] == pytest.approx(0.15)
    (f,) = _review([u])
    assert f["severity"] == "high"
    assert f["title"] == (
        "Hydrogen delivery not met: 210,240 MWh short over the horizon (15.0 % of demand)"
    )
    assert "undiscounted" in f["recommendation"]
    assert f["evidence"]["product"] == "Hydrogen" and "name" not in f["evidence"]


@pytest.mark.parametrize(
    ("share", "severity"),
    [
        (0.0101, "high"),
        (0.01, "high"),
        (0.0099, "medium"),
        (0.0011, "medium"),
        (0.001, "medium"),
        (0.0009, "low"),
        (0.000002, "low"),
    ],
)
def test_how_grave_an_unmet_product_reads(share, severity):
    (f,) = _review(
        [
            {
                "product": "H2",
                "bus": "p",
                "loads": ["offtake"],
                "unmet": share * 1e6,
                "demand": 1e6,
                "share": share,
                "unit": "MWh",
            }
        ]
    )
    assert f["severity"] == severity


def test_two_buses_short_of_one_product_are_two_findings_that_name_the_place():
    """1 MWh/h missing on one hydrogen bus, 2 on the other."""
    n = _hub(1.0)
    n.add("Bus", "q", carrier="H2")
    n.add("Load", "second", bus="q", carrier="H2", p_set=20.0)
    n.add("Generator", "lost2", bus="q", p_nom=20.0, process_role="shortfall")
    n.generators_t.p["lost2"] = 2.0
    unmet = SB.unmet_products(n, {})
    assert [u["name"] for u in unmet] == ["Hydrogen at p", "Hydrogen at q"]
    found = _review(unmet)
    assert [f["id"] for f in found] == ["unmet_product_H2_p", "unmet_product_H2_q"]
    assert found[0]["title"].startswith("Hydrogen at p delivery not met: 70,080 MWh")
    assert found[1]["title"].startswith("Hydrogen at q delivery not met: 140,160 MWh")


def test_the_unmet_share_is_of_the_demand_the_solve_saw():
    """The 20 MW load grew to 40 in the solve; the network's own p_set is back at 20."""
    n = _hub(4.0)
    n._status = "ok"
    n._objective = 1.0
    n.loads_t.p = pd.DataFrame({"el": 10.0, "offtake": 40.0}, index=n.snapshots)
    assert n.is_solved
    (u,) = SB.unmet_products(n, {})
    assert u["share"] == pytest.approx(0.1)


def test_the_solves_own_slack_counts_as_unmet_and_is_never_read_as_zero():
    """A bus with a lost-production value gets its slack during the solve only: read from
    the capture (GK A (24), #1429). 3 MW short of 20 MW."""
    from services import process_products as PP

    n = _staged()
    n.add("Bus", "p", carrier="NH3", unit="MWh")
    n.buses["lost_production_value"] = [
        900.0 if b == "p" else float("nan") for b in n.buses.index
    ]
    n.add("Load", "offtake", bus="p", carrier="NH3", p_set=20.0)
    capture = {
        "lost_production": {
            "p_t": pd.DataFrame({"p": 3.0}, index=n.snapshots),
            "value": {"p": 900.0},
            "key": {"p": PP.capture_key(n, "p", 900.0)},
        }
    }
    (u,) = SB.unmet_products(n, capture)
    assert u["unmet"] == pytest.approx(210_240.0) and u["share"] == pytest.approx(0.15)
    capture["lost_production"]["key"] = {}
    for unreadable in ({}, capture):
        (u,) = SB.unmet_products(n, unreadable)
        assert u["unmet"] is None and u["share"] is None
        (f,) = _review([u])
        assert (f["severity"], f["title"]) == ("medium", "Ammonia delivery not known")


def test_an_unmet_product_reads_in_words():
    """The network's own name first, then the catalogue's, then the carrier as written."""
    n = _hub(2.0)
    n.add("Carrier", ["H2", "slag"], nice_name=["Green hydrogen", ""])
    assert SB.unmet_products(n, {})[0]["name"] == "Green hydrogen"
    assert SB._product_name(n, "NH3") == "Ammonia"
    assert SB._product_name(n, "slag") == "slag"


def test_a_product_delivered_in_full_is_no_finding():
    assert SB.unmet_products(_hub(0.0), {}) == []
    assert _review([]) == []


# ── the frontier's knee and the words ────────────────────────────────────


def test_the_knee_weighs_shed_on_the_costs_own_basis():
    """The step costs 3.0 m EUR. It avoids 1,000 MWh over the years but 500 on the cost's
    weights: at 5,000 EUR/MWh that is worth 2.5 m, so the first point is the knee."""

    def pt(cost, ens, basis):
        return {
            "status": "ok",
            "point": {
                "total_system_cost_eur": cost,
                "achieved_ens_mwh": ens,
                "ens_on_cost_basis_mwh": basis,
            },
        }

    assert knee_index([pt(1.0e6, 1000.0, 500.0), pt(4.0e6, 0.0, 0.0)], 5000.0) == 0
    assert knee_index([pt(1.0e6, 1000.0, None), pt(4.0e6, 0.0, None)], 5000.0) is None


def test_the_words_name_each_energys_basis():
    from services import figure_words as FW

    basis = FW.basis("study_cost_per_mwh")
    assert "present value" in basis and "product" in basis
    ((_label, cell),) = E._slack_rows(
        {
            "horizon": "2027–2035",
            "product_slacks": [
                {
                    "name": "b",
                    "process_role": "buy_in",
                    "carrier": "NH3",
                    "p_nom": 5.0,
                    "energy": 100.0,
                    "unit": "MW",
                    "energy_unit": "MWh",
                }
            ],
        }
    )
    assert cell.endswith("100.0 MWh over the horizon (2027–2035), undiscounted")


# ── the option tables and reports saved before ───────────────────────────


def test_levers_and_redundancy_say_why_their_options_have_no_cost():
    from services.adequacy import levers as L
    from services.adequacy import redundancy as RD

    row = {
        "status": "ok",
        "meets_target": True,
        "cost_at_target_eur": None,
        "cost_reason": SB.reason_text(SB.MYOPIC),
    }
    status, note = L.levers_section_status({"options": [row, dict(row)]})
    assert status == "not_established" and MYOPIC_WORDS in note
    # One option has a cost: the reason is not the whole table's.
    _, note = L.levers_section_status(
        {"options": [row, {**row, "cost_at_target_eur": 1.0}]}
    )
    assert "did not differentiate" in note
    bare = {**row, "cost_reason": None}
    _, note = L.levers_section_status({"options": [bare, dict(bare)]})
    assert "did not differentiate" in note
    with pytest.raises(RD.RedundancyScenarioError, match=MYOPIC_WORDS):
        RD.select_redundancy_option({"options": [row]})
    with pytest.raises(RD.RedundancyScenarioError, match="no feasible"):
        RD.select_redundancy_option({"options": [{**row, "meets_target": False}]})


def test_a_missing_cost_is_one_finding_and_hides_no_other_section():
    def findings(note):
        return {
            f["id"]: f
            for f in review_report(
                {
                    "completeness": {
                        "cost": "not_established",
                        "tea": "not_established",
                        "levers": "not_established",
                    },
                    "sections": {
                        "cost": {
                            "status": "not_established",
                            "note": note,
                            "payload": {"reason": SB.MYOPIC},
                        },
                        "tea": {
                            "status": "not_established",
                            "note": "x",
                            "payload": {},
                        },
                        "levers": {
                            "status": "not_established",
                            "note": "x",
                            "payload": {},
                        },
                    },
                }
            )["findings"]
        }

    got = findings(None)
    assert got["cost_not_established"]["title"] == "Study cost not established"
    others = [i for i in got if "levers" in i]
    assert others and not [i for i in got if "tea" in i]
    assert findings("Why.")["cost_not_established"]["title"] == "Why"


def test_a_tenth_of_a_percent_is_shown_as_such():
    (f,) = _review(
        [
            {
                "product": "H2",
                "bus": "p",
                "loads": ["offtake"],
                "unmet": 1e3,
                "demand": 1e6,
                "share": 0.001,
                "unit": "MWh",
            }
        ]
    )
    assert "(0.1 % of demand)" in f["title"]


# ── the front ────────────────────────────────────────────────────────────


def test_a_front_point_without_a_cost_says_why(monkeypatch):
    from services.adequacy import sweep as SW

    n = _staged()

    def solved(cost):
        def fake(cfg, work, lock, log_queue, sink):
            work._objective = 70.0
            sink["_condition"] = "optimal"
            sink["adequacy_report"] = {"cost": cost}

        monkeypatch.setattr(SW, "_solve_once", fake)
        monkeypatch.setattr(F, "_cfg_for", lambda cfg, lever, level: cfg)
        rec, _work = F._solve_point(n, None, None, None, "ens_cap", 10.0, None)
        return rec["point"]

    got = solved({"total_system_cost_eur": None, "total_system_cost_reason": SB.MYOPIC})
    assert got["total_eur_per_yr"] is None and MYOPIC_WORDS in got["cost_reason"]
    got = solved({"total_system_cost_eur": 70.0, "total_system_cost_reason": SB.MYOPIC})
    assert got["total_eur_per_yr"] == pytest.approx(10.0) and got["cost_reason"] is None
    assert solved(None)["cost_reason"] is None


def test_without_the_stamp_the_front_has_no_yearly_cost_and_no_co2_price():
    n = _staged()
    gc = pd.DataFrame({"investment_period": [2030.0]}, index=["cap"])
    # 5 years counted, charged at 4.
    assert F._period_shadow_factor(n, gc, "cap") == pytest.approx(1.25)
    del n.meta[SOLVE_DISCOUNT_META]
    n._objective = 70.0
    assert np.isnan(F._period_shadow_factor(n, gc, "cap"))
    assert F._annual_costs(n, {"cost": {"total_system_cost_eur": 70.0}}) == (None,) * 3


# ── saved and reloaded (PyPSA drops all-zero series) ─────────────────────


def _reloaded(n, tmp_path) -> pypsa.Network:
    n.export_to_netcdf(tmp_path / "n.nc")
    return pypsa.Network(tmp_path / "n.nc")


def test_a_saved_network_gives_the_same_figures(tmp_path):
    n = _staged()
    n._objective = 316_600_000.0
    n.loads_t.p = pd.DataFrame({"el": 10.0}, index=n.snapshots)
    back = _reloaded(n, tmp_path)
    for net in (n, back):
        assert SB.period_weights(net) == {2027: 3.0, 2030: 4.0}
        assert SB.study_cost(net, _capture(net))[0] == pytest.approx(10_000_000.0)
        assert SB.served_electricity_mwh(net, _capture(net))[0] == pytest.approx(
            551_880.0
        )


@pytest.mark.parametrize(
    ("multi", "weights"), [(True, [3.0, 5.0]), (False, [1.0, 1.0])]
)
def test_a_saved_network_keeps_whether_its_periods_were_weighted(
    multi, weights, tmp_path
):
    n = _staged()
    n.meta[SOLVE_DISCOUNT_META], n.meta[SOLVE_MULTI_META] = None, multi
    assert list(SB.period_weights(_reloaded(n, tmp_path)).values()) == weights


def test_a_saved_product_delivered_in_full_is_still_no_finding(tmp_path):
    """The shortfall generator ran at zero, so its series is not in the file."""
    back = _reloaded(_solved_hub(0.0), tmp_path)
    assert "lost" not in back.generators_t.p.columns
    assert SB.unmet_products(back, {}) == []
    short = _reloaded(_solved_hub(2.0), tmp_path)
    (u,) = SB.unmet_products(short, {})
    assert u["share"] == pytest.approx(0.1)


def _solved_hub(short_mw: float) -> pypsa.Network:
    n = _hub(short_mw)
    n._objective = 1.0
    n.loads_t.p = pd.DataFrame({"el": 10.0, "offtake": 20.0}, index=n.snapshots)
    return n


def test_a_missing_slack_capture_stays_unknown_after_a_reload(tmp_path):
    n = _staged()
    n.add("Bus", "p", carrier="NH3")
    n.buses["lost_production_value"] = [0.0, 900.0]
    n.add("Load", "offtake", bus="p", carrier="NH3", p_set=20.0)
    n._objective = 1.0
    (u,) = SB.unmet_products(_reloaded(n, tmp_path), None)
    assert u["unmet"] is None


def test_a_cost_per_mwh_missing_for_no_known_reason_still_says_something():
    tea = R.compute_tea(cost_eur=None, served_energy_mwh=1.0)
    assert tea.lcoe_status == "not_established"
    assert "recorded no cost or no served electricity" in tea.lcoe_note


@pytest.mark.parametrize("objective", [float("nan"), float("inf")])
def test_an_objective_that_is_no_number_is_no_cost(objective):
    n = _staged()
    n._objective = objective
    assert SB.study_cost(n, None) == (None, SB.OBJECTIVE_NOT_FINITE)


def test_a_solve_that_recorded_no_shed_costs_its_objective():
    n = _staged()
    n._objective = 100.0
    assert SB.study_cost(n, None) == (100.0, None)
    assert SB.study_cost(n, {"lost_load_cost_eur": None}) == (100.0, None)
    # A shed cost whose energy was not kept cannot be taken off.
    lost = {**_capture(n), "lost_load_t": pd.DataFrame()}
    assert SB.study_cost(n, lost) == (None, SB.WEIGHTS_UNKNOWN)
    unpriced = {**_capture(n), "voll_eur_per_mwh": None}
    assert SB.study_cost(n, unpriced) == (None, SB.WEIGHTS_UNKNOWN)


def test_a_site_that_asks_for_no_electricity_has_no_cost_per_mwh():
    n = _staged()
    n.loads.loc["el", "p_set"] = 0.0
    assert SB.served_electricity_mwh(n, None) == (None, SB.NO_ENERGY)


def test_an_unsolved_network_reads_its_own_demand_not_a_left_over_dispatch():
    n = _staged()
    n.loads_t.p = pd.DataFrame({"el": 99.0}, index=n.snapshots)
    assert SB._demand(n, ["el"])["el"].tolist() == [10.0, 10.0]


def test_a_heat_load_without_a_carrier_takes_its_bus_carrier():
    n = _staged()
    n.add("Bus", "h", carrier="heat")
    n.add("Load", "warm", bus="h", p_set=1.0)
    n.loads["carrier"] = n.loads["carrier"].astype(object)
    n.loads.loc["warm", "carrier"] = np.nan
    assert SB._is_heat(n, "warm") and not SB._is_heat(n, "el")


def test_the_report_words_a_cost_per_mwh_only_where_it_is_missing():
    note = "Left out: a product"
    assert "49.1" in E._study_cost_per_mwh(
        {"lcoe_eur_per_mwh": 49.12, "lcoe_note": note}
    )
    assert E._study_cost_per_mwh({"lcoe_eur_per_mwh": None, "lcoe_note": note}) == note
    assert E._study_cost_per_mwh({"lcoe_eur_per_mwh": None}) == E.F.NOT_ESTABLISHED


def test_the_headline_cost_has_its_basis_or_its_reason():
    def cost(value, note):
        rows = E._t_headline({"cost_at_target_eur": value}, note).rows
        return next(v for k, v in rows if "cost" in k.lower() and "MWh" not in k)

    assert cost(None, "why") == "why"
    assert cost(None, None) == E.F.NOT_ESTABLISHED
    for note in ("why", None):
        assert cost(1000.0, note).endswith("excludes load-shedding cost)")


def test_a_product_source_that_ran_empty_has_no_row_unless_it_says_why():
    slack = {"process_role": "buy_in", "carrier": "NH3", "p_nom": 1.0}
    rows = [
        {**slack, "energy": None},
        {**slack, "energy": 0.0},
        {**slack, "energy": 0.0, "energy_note": "why"},
        {**slack, "energy": 5.0},
    ]
    cells = [r[1] for r in E._slack_rows({"product_slacks": rows})]
    assert len(cells) == 2 and cells[0].endswith("why") and "undiscounted" in cells[1]


def test_a_table_lists_each_reason_once_and_reads_past_plain_items():
    options = [{"cost_reason": "why"}, {"cost_reason": "why"}, {"cost_reason": None}]
    rows = E._t_generic("levers", {"options": options, "names": ["a", "b"]}).rows
    assert [r for r in rows if r[0] == "Cost not established"] == [
        ["Cost not established", "why"]
    ]


def test_a_product_source_with_no_dispatch_yet_is_not_known_never_zero():
    n = _hub(2.0)
    n.generators_t.p = pd.DataFrame(index=n.snapshots)
    (u,) = SB.unmet_products(n, {})
    assert u["unmet"] is None and u["share"] is None


def test_solver_dust_is_judged_against_the_demand():
    # 0.7 MWh short of 1.4 million is dust, though far from zero.
    assert SB.unmet_products(_hub(1e-5), {}) == []


def test_a_finding_without_a_name_uses_the_product():
    (u,) = SB.unmet_products(_hub(2.0), {})
    (f,) = _review([{**u, "name": None}])
    assert f["title"].startswith("H2 delivery not met")
