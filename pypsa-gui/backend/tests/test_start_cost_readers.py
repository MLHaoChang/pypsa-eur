"""E5-06: every reader of PyPSA's statistics prices a start-up or shut-down as the solve did.

``n.statistics.opex`` adds ``starts × cost`` without a weight; the solve weights it
(``process_uc.add_start_cost_weighting``). The readers go through a view whose starts carry the weight.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.solver import process_uc as U
from services.solver.periodized_costs import periodized_cost_view, statistics_view
from services.solver_service import SolverConfig
from tests.test_start_cost_weighting import _net, _solve

START = dict(load=[0.0, 10.0], cost_attr="start_up_cost", cost=100.0, before=0)
STOP = dict(load=[10.0, 0.0], cost_attr="shut_down_cost", cost=100.0, before=1)


def _opex(n) -> float:
    return float(n.statistics.opex(groupby=False, round=0).to_numpy().sum())


@pytest.mark.parametrize(("case", "raw"), [(START, 130.0), (STOP, 110.0)])
def test_the_statistics_of_the_view_add_up_to_the_objective(case, raw):
    n = _net(**case)
    objective = _solve(n)
    assert _opex(n) == pytest.approx(raw)  # PyPSA's own: the start once, not 3 times
    assert _opex(statistics_view(n)) == pytest.approx(objective) != raw
    with periodized_cost_view(n, SolverConfig()) as view:
        assert _opex(view) == pytest.approx(objective)
        with periodized_cost_view(view, SolverConfig()) as again:
            assert _opex(again) == pytest.approx(objective)  # weighted once, not twice


def test_the_solved_network_keeps_its_own_starts():
    n = _net(**START)
    _solve(n)
    statistics_view(n)
    assert n.generators_t.start_up["g"].tolist() == [0.0, 1.0]
    assert n.generators_t.start_up.attrs == {}


def test_a_period_keeps_its_own_weight_for_the_reader():
    """The snapshot weight only: the reader multiplies a period by its years, as for every other cost."""
    n = _net(**START, multi=True)
    _solve(n)
    got = statistics_view(n).statistics.opex(groupby=False, round=0)
    assert float(got[2040].sum()) == pytest.approx(3 * 100.0 + 3 * 10.0)


def test_a_link_is_weighted_and_a_process_unit_is_not():
    n = _net(**START, process=True)
    n.add(
        "Link",
        "conv",
        bus0="fuel",
        bus1="b",
        p_nom=10.0,
        committable=True,
        start_up_cost=7.0,
    )
    starts = pd.DataFrame({"unit": [0.0, 1.0], "conv": [0.0, 1.0]}, index=n.snapshots)
    n.links_t.start_up = starts
    U.weight_starts(n)
    assert n.links_t.start_up["conv"].tolist() == [0.0, 3.0]
    assert n.links_t.start_up["unit"].tolist() == [0.0, 1.0]


def test_an_unweighted_or_unsolved_network_is_left_alone():
    n = _net(**START)
    U.weight_starts(n)  # not solved: no start-ups yet
    assert n.generators_t.start_up.empty
    n.snapshot_weightings.loc[:, "objective"] = 1.0
    _solve(n)
    frame = n.generators_t.start_up
    U.weight_starts(n)
    assert n.generators_t.start_up is frame


def _day():
    """One genset day standing for a year: two starts by hand, 100 EUR each."""
    import queue
    import threading

    import pypsa

    from services.solver_service import run_simulation

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.snapshot_weightings.loc[:] = 365.0
    n.add("Carrier", ["AC", "diesel"])
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=[2.0] * 6 + [0.0] * 6 + [5.0] * 8 + [0.0] * 4)
    n.add(
        "Generator",
        "g",
        bus="b",
        carrier="diesel",
        p_nom=6.0,
        marginal_cost=50.0,
        committable=True,
        p_min_pu=0.2,
        start_up_cost=100.0,
        up_time_before=0,
    )
    cfg = SolverConfig()
    status, why = run_simulation(
        cfg, n, threading.Lock(), threading.Event(), queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )  # fmt: skip
    assert status in ("ok", "optimal"), why
    return n, cfg


ENERGY = (2 * 6 + 5 * 8) * 50.0 * 365.0
STARTS = 2 * 100.0 * 365.0


def test_every_reader_counts_a_start_for_each_day_it_stands_for():
    from services.cost_totals import horizon_system_cost
    from services.results.cost_breakdown import compute_cost_breakdown
    from services.results.statistics import compute_statistics
    from services.solver.firm_power import cost_split
    from services.solver.operational import stitched_opex
    from services.study_chain.lifecycle_cost import from_network

    n, cfg = _day()
    want = ENERGY + STARTS
    assert n.generators_t.start_up["g"].sum() == pytest.approx(2.0)
    assert n.objective == pytest.approx(want)
    assert compute_cost_breakdown(n, cfg)["opex"] == pytest.approx(want)
    assert horizon_system_cost(n, cfg) == pytest.approx(want)
    assert from_network(n, cfg).total == pytest.approx(want)
    assert stitched_opex(n) == pytest.approx(want)
    split = cost_split(n, cfg)
    assert split["residual"]["unexplained"] == pytest.approx(0.0, abs=1e-6)
    assert [r["opex_eur"] for r in split["rows"]] == pytest.approx([want])
    row = next(iter(compute_statistics(n, cfg)), None)
    assert want in [pytest.approx(v) for v in row.values() if isinstance(v, float)]


def test_the_investment_case_reads_the_weighted_starts(monkeypatch):
    from services.commercial import participants as P
    from services.results import value_flows as V

    n, cfg = _day()
    monkeypatch.setattr(P, "asset_side", lambda *a: ("site", []))
    monkeypatch.setattr(V, "is_fuel_supply", lambda *a: False)
    (cost,) = V._asset_costs(n, cfg, None, None)
    assert cost.opex == {"_": pytest.approx(ENERGY + STARTS)}


# ── a figure stored before the weight reads out of date ───────────────────────


#: The rule and its version in the case key, for a network it reaches.
COUNTED = {"running_costs": 1}


def test_only_a_network_with_weighted_starts_or_running_costs_changes_the_case_key():
    from services.finance.investment_case_runner import assumptions_digest
    from services.results.finance_case import network_rules

    n = _net(**START)
    assert network_rules(n) == COUNTED
    n.generators.at["g", "start_up_cost"] = 0.0
    assert network_rules(n) == {}
    for col in ("fuel_price", "om_cost_per_run_hour", "stand_by_cost"):
        m = n.copy()
        m.generators.loc["g", col] = 5.0
        assert network_rules(m) == COUNTED, col
    n.generators_t.stand_by_cost = pd.DataFrame({"g": [1.0, 2.0]}, index=n.snapshots)
    assert network_rules(n) == COUNTED
    n.generators.drop("g", inplace=True)
    assert network_rules(n) == {}
    assert network_rules(None) == {
        "switched_off_beside": 0,
        "running_costs": 0,
    }

    base = dict(finance=None, commercial=None, dispatch="d", packs={})
    assert assumptions_digest(**base) == assumptions_digest(**base, network_rules={})
    new, parts = assumptions_digest(**base, network_rules=COUNTED)
    assert (
        new != assumptions_digest(**base)[0]
        and parts["case_rules"]["running_costs"] == 1
    )


def test_a_link_with_a_stand_by_cost_changes_the_case_key():
    """The opex step moves it too: an electrolyser's stored opex bar must read as out of date."""
    from services.results.finance_case import network_rules

    n = _net(**START)
    n.generators.at["g", "start_up_cost"] = 0.0
    n.add("Bus", "h2")
    n.add("Link", "ely", bus0="b", bus1="h2", p_nom=10.0, committable=True)
    assert network_rules(n) == {}
    hourly = n.copy()
    n.links.at["ely", "stand_by_cost"] = 50.0
    assert network_rules(n) == COUNTED
    hourly.links_t.stand_by_cost = pd.DataFrame({"ely": [0.0, 5.0]}, hourly.snapshots)
    assert network_rules(hourly) == COUNTED


def test_the_case_key_of_the_open_project_carries_the_recipe():
    import threading

    from routers.results import _ic_assumptions

    n = _net(**START)
    parts = _ic_assumptions(
        SolverConfig(), n, lock=threading.RLock(), result_df=lambda *a: None
    )[1]
    assert parts["case_rules"]["running_costs"] == 1
    n.generators.at["g", "start_up_cost"] = 0.0
    parts = _ic_assumptions(
        SolverConfig(), n, lock=threading.RLock(), result_df=lambda *a: None
    )[1]
    assert "running_costs" not in parts.get("case_rules", {})


def test_the_key_holds_the_rules_of_the_settings_and_of_the_network():
    """A German write-off per purchase (E5-07) and a sales contract (E5-01) beside a counted start (E5-06)."""
    from services.finance.investment_case_runner import assumptions_digest

    base = {
        "finance": {
            "tax_pack_id": "eu_de",
            "depreciation_class_by_asset": {"g": "db_wind"},
            "escalation": {"capex": 0.0},  # keeps E5-24's rule out
        },
        "commercial": {"contracts": [{"type": "ppa"}]},
        "dispatch": "d0",
        "packs": {},
    }
    parts = assumptions_digest(**base, network_rules=COUNTED)[1]
    assert parts["case_rules"] == {"lcoe": 2, "write_off": 1, "running_costs": 1}


def test_an_operational_gap_stored_before_the_weight_is_stale():
    from services.solver import operational_gap as G
    from tests.test_operational_gap import _fresh_record

    n, cfg = _fresh_record()
    read = lambda: G.read(n, cfg, live_fingerprint="fp")["flag"]  # noqa: E731
    assert "start_costs" not in n.meta[G.GAP_KEY]["key"]
    n.snapshot_weightings.loc[:, "objective"] = 2.0
    n.meta[G.GAP_KEY]["key"]["weightings"] = G.weightings_digest(n)
    assert read() == G.FRESH
    g = n.generators.index[0]
    n.generators.loc[g, ["committable", "start_up_cost"]] = [True, 10.0]
    assert read() == G.STALE
    rec = G.record(
        n, horizon=4, overlap=0, total=1, windows=[], ref=None, failed=None
    )  # fmt: skip
    assert rec["key"]["start_costs"] == U.STARTS_WEIGHTED
    n.meta[G.GAP_KEY]["key"]["start_costs"] = U.STARTS_WEIGHTED
    assert read() == G.FRESH


def test_a_planning_cost_stored_before_the_weight_is_not_ranked():
    from services.study import option_ranking as OR
    from tests.test_scenario_bundle import _fork as fork

    old, new, plain = fork("1", 100.0), fork("2", 100.0), fork("3", 100.0)
    for f in (old, new):
        f["state"]["network"] = {"compared": True, "note": None, "start_costs": True}
    new["result"]["start_costs"] = U.STARTS_WEIGHTED
    got = OR.bundle_figures([old, new, plain])
    assert [f["cost"] for f in got] == [None, 100.0, 100.0]
    assert got[0]["reason"] == OR.START_COSTS_REASON


def test_the_chain_state_says_the_network_has_weighted_starts(tmp_path):
    from services import study_chain
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.build_context()
    ctx.network = _net(**START)
    probe = study_chain.context_probe(ctx)
    assert probe.fingerprint and probe.start_costs
    net = study_chain.chain_state(tmp_path, probe)["network"]
    assert net == {"compared": True, "note": None, "start_costs": True}
    ctx.network.generators.at["g", "start_up_cost"] = 0.0
    probe = study_chain.context_probe(ctx)
    assert "start_costs" not in study_chain.chain_state(tmp_path, probe)["network"]
    assert np.isfinite(ctx.network.generators.at["g", "p_nom"])
