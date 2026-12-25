"""DC chain 17: RAM results handed to planning and dispatch (`ram_exchange`,
`coupling.with_ram_floor`, `frontier.ram_planning_cfg`, the record's firm
floor key). Generic fixtures only."""

from __future__ import annotations

import ast
import dataclasses
import math
import pathlib
import queue
import threading

import pandas as pd
import pypsa
import pytest

from services.adequacy import ram_exchange as X
from services.adequacy.coupling import ram_floor_margins, with_ram_floor
from services.adequacy.frontier import prm_peaks, ram_planning_cfg
from services.adequacy.rbd import Component, KofN, RBDModel, Series
from services.study_chain import availability as AV
from services.study_chain import record as R

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def _unit(name, cap, q, mttr=10.0):
    return Component(name, q, mttr, cap, "library")


def _model(units, peak):
    return RBDModel(
        root=Series("System", (KofN("Supply", tuple(units), threshold_mw=peak),)),
        assumptions={"critical_peak_mw": peak},
    )


# Three units, hand-computed Poisson-binomial:
#   P(0 out) = 0.9 * 0.95 * 0.98                      = 0.8379
#   P(1 out) = 0.0931 + 0.0441 + 0.0171               = 0.1543
#   P(2 out) = 0.0049 + 0.0019 + 0.0009               = 0.0077
#   P(3 out) = 0.1 * 0.05 * 0.02                      = 0.0001
# so P(>0) = 0.1621, P(>1) = 0.0078, P(>2) = 0.0001.
THREE = [_unit("u50", 50.0, 0.10), _unit("u30", 30.0, 0.05), _unit("u20", 20.0, 0.02)]
NAMES = [u.name for u in THREE]


def test_the_outage_count_is_the_exact_poisson_binomial():
    pmf = X.outage_count_pmf(u.q for u in THREE)
    assert pmf == pytest.approx([0.8379, 0.1543, 0.0077, 0.0001], abs=1e-12)


@pytest.mark.parametrize(
    "target, k, cover",
    [
        (0.8, 0, 0.0),
        (0.9, 1, 50.0),
        (0.99, 1, 50.0),
        (0.995, 2, 80.0),
        (0.999, 2, 80.0),
    ],
)
def test_k_is_the_smallest_count_the_target_allows(target, k, cover):
    f = X.firm_floor(_model(THREE, 40.0), NAMES, target)
    assert (f["k"], f["cover_mw"], f["floor_mw"]) == (k, cover, 40.0 + cover)
    assert f["refused"] is None


def test_raising_the_target_never_lowers_the_floor():
    covers = [
        math.inf
        if (c := X.firm_floor(_model(THREE, 40.0), NAMES, a)["cover_mw"]) is None
        else c
        for a in (0.5, 0.9, 0.99, 0.995, 0.999, 0.9999, 0.99999)
    ]
    assert covers == sorted(covers)


def test_a_target_needing_every_unit_out_is_refused_by_name():
    f = X.firm_floor(_model(THREE, 40.0), NAMES, 0.99999)
    assert f["k"] == 3 and f["cover_mw"] is None
    assert f["refused"].startswith(X.FLEET_ALL_OUT)


def test_a_unit_without_outage_data_counts_as_out():
    missing = Component("blind", 1.0, float("nan"), 50.0, "missing")
    units = [missing, _unit("ok", 30.0, 0.0)]
    f = X.firm_floor(_model(units, 20.0), ["blind", "ok"], 0.9)
    assert f["k"] == 1 and f["cover_mw"] == 50.0
    all_blind = [missing, Component("blind2", 1.0, float("nan"), 30.0, "missing")]
    f = X.firm_floor(_model(all_blind, 20.0), ["blind", "blind2"], 0.9)
    assert f["cover_mw"] is None
    assert "no outage data for blind, blind2" in f["refused"]


def test_block_derates_follow_the_series_path_and_skip_the_feeders():
    feeder = _unit("feeder", 60.0, 0.01)
    g1, t1 = _unit("g1", 40.0, 0.10), _unit("t1", 40.0, 0.02)
    g2 = _unit("g2", 40.0, 0.05)
    g3, g4, t2 = (
        _unit("g3", 20.0, 0.10),
        _unit("g4", 20.0, 0.10),
        _unit("t2", 40.0, 0.05),
    )
    blind = Component("g5", 1.0, float("nan"), 10.0, "missing")
    pool = KofN("pool", (g3, g4), k=1, capacity_mw=20.0)
    supply = KofN(
        "Supply",
        (Series("g1 via t1", (g1, t1)), g2, Series("pool via t2", (pool, t2)), blind),
        threshold_mw=30.0,
    )
    model = RBDModel(
        Series("System", (feeder, supply)), assumptions={"critical_peak_mw": 30.0}
    )
    d = X.block_derates(model, ["g1", "g2", "g3", "g4", "g5"])
    # g1: 0.9 x 0.98; g3: 0.9 x A(t2) = 0.9 x 0.95; never the feeder's 0.99.
    assert d == pytest.approx(
        {"g1": 0.882, "g2": 0.95, "g3": 0.855, "g4": 0.855, "g5": 0.0}
    )


def test_the_check_is_the_agreed_metric():
    model = _model(THREE, 40.0)
    c = X.availability_check(model, 0.999)
    ref = AV.system_metric(model, target=0.999)
    assert c["availability"] == ref["availability"]
    assert c["metric"] == AV.METRIC_KEY and c["lever"] == R.FIRM_FLOOR


def test_no_second_availability_definition():
    src = (BACKEND / "services/adequacy/ram_exchange.py").read_text()
    tree = ast.parse(src)
    defined = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    conversions = {
        "lole_hours",
        "availability_from_lole",
        "eue_mwh",
        "availability_from_eue",
        "downtime_minutes",
        "percent",
    }
    assert not defined & conversions
    assert "8760" not in src and "HOURS_PER_YEAR" not in src


def test_every_row_cites_its_ram_run_and_fits_the_record():
    ex = X.constraints_out(_model(THREE, 40.0), NAMES, 0.99, "ram.json#r7")
    assert {r["key"] for r in ex["rows"]} == {R.FIRM_FLOOR, R.DERATE}
    for row in ex["rows"]:
        assert row["run"] == "ram.json#r7"
        assert row["source"] == "RAM run ram.json#r7"
        assert R._constraint(row) == row


def test_an_exchange_with_an_empty_run_id_is_refused():
    with pytest.raises(X.RamExchangeError, match="needs the id of its run"):
        X.constraints_out(_model(THREE, 40.0), NAMES, 0.99, "")


def test_a_refused_floor_ships_no_floor_row():
    ex = X.constraints_out(_model(THREE, 40.0), NAMES, 0.99999, "r")
    assert X.floor_row(ex["rows"]) is None and ex["floor"]["refused"]


def test_the_record_refuses_a_floor_moving_the_wrong_way():
    row = {"key": R.FIRM_FLOOR, "direction": "upper", "value": 1.0, "source": "s"}
    with pytest.raises(R.StageRecordError, match="direction"):
        R._constraint(row)


def test_a_row_without_a_run_keeps_its_stored_form():
    row = {
        "key": R.DERATE,
        "direction": "derate",
        "target": "g",
        "value": 0.9,
        "source": "s",
    }
    assert R._constraint(row) == row


# ── planning reads the floor ──────────────────────────────────────────────


@dataclasses.dataclass
class _Cfg:
    reserve_margin: float | None = None


def _floor(cover):
    return [
        {
            "key": R.FIRM_FLOOR,
            "direction": "floor",
            "value": cover,
            "source": "RAM run r",
            "run": "r",
        }
    ]


def test_the_margin_holds_the_floor_in_every_period():
    peaks = {2030: 100.0, 2035: 60.0}
    m = ram_floor_margins(30.0, peaks)
    assert m == pytest.approx({"2030": 0.3, "2035": 0.5})
    for P, peak in peaks.items():
        assert (1 + m[str(P)]) * peak == pytest.approx(peak + 30.0)
    # The critical-peak conversion (cover / 100) under-provides in 2035.
    assert (1 + 30.0 / 100.0) * 60.0 < 60.0 + 30.0


def test_a_zero_peak_is_refused():
    with pytest.raises(ValueError, match="no positive peak"):
        ram_floor_margins(10.0, {"ALL": 0.0})


def test_the_margin_is_never_loosened():
    cfg = _Cfg(reserve_margin=0.9)
    out, applied = with_ram_floor(cfg, _floor(30.0), {"ALL": 100.0})
    assert out is cfg and applied["kept_existing"]
    assert applied["reserve_margin"] == 0.9 and applied["derived_margin"] == 0.3
    out, applied = with_ram_floor(
        _Cfg(reserve_margin=0.1), _floor(30.0), {"ALL": 100.0}
    )
    assert out.reserve_margin == pytest.approx(0.3) and not applied["kept_existing"]


def test_no_floor_row_leaves_the_config_untouched():
    cfg = _Cfg()
    assert with_ram_floor(cfg, [], {"ALL": 1.0}) == (cfg, None)
    assert ram_planning_cfg(None, None, cfg, ()) == (cfg, None)


# Gas units take the library rate (occurrence defaults: q = 0.05).
GAS_Q = 0.05
FLEET = {"a": 100.0, "b": 60.0, "c": 40.0}
LOAD_MW = 150.0


def _planning_network():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=LOAD_MW)
    for g, cap in FLEET.items():
        n.add("Generator", g, bus="b", carrier="gas", p_nom=cap, marginal_cost=10.0)
    n.add(
        "Generator",
        "peaker",
        bus="b",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=1000.0,
        capital_cost=5e4,
        marginal_cost=100.0,
    )
    return n


def _solved_peaker(target, critical_peak=LOAD_MW):
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig, run_simulation

    units = [_unit(g, cap, GAS_Q) for g, cap in FLEET.items()]
    ex = X.constraints_out(_model(units, critical_peak), list(FLEET), target, "r")
    n = _planning_network()
    cfg, applied = ram_planning_cfg(n, threading.Lock(), SolverConfig(), ex["rows"])
    PyPSAService.set_network(n)
    status, condition = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert status in ("ok", "optimal"), condition
    firm = (1 - GAS_Q) * (sum(FLEET.values()) + float(n.generators.p_nom_opt["peaker"]))
    return float(n.generators.p_nom_opt["peaker"]), firm, ex["floor"], applied


def test_raising_the_target_raises_the_floor_and_the_solved_capacity():
    # 3 units at q = 0.05: P(>1 out) = 0.00725, P(>2 out) = 0.000125.
    low, _, f_low, _ = _solved_peaker(0.99)
    high, _, f_high, _ = _solved_peaker(0.999)
    assert (f_low["k"], f_low["cover_mw"]) == (1, 100.0)
    assert (f_high["k"], f_high["cover_mw"]) == (2, 160.0)
    # Derated firm >= peak + cover: the peaker the LP must build.
    assert low == pytest.approx((LOAD_MW + 100.0 - 0.95 * 200.0) / 0.95, rel=1e-6)
    assert high == pytest.approx((LOAD_MW + 160.0 - 0.95 * 200.0) / 0.95, rel=1e-6)
    assert high > low


def test_a_period_peak_below_the_critical_peak_still_meets_the_floor():
    # The diagram's critical peak (200 MW) is above the LP's own peak (150 MW).
    _, firm, f, applied = _solved_peaker(0.99, critical_peak=200.0)
    assert applied["derived_margin"] == pytest.approx(100.0 / LOAD_MW)
    assert firm >= LOAD_MW + f["cover_mw"] - 1e-6


def test_the_lp_peak_is_the_reserve_margins_own():
    from services.solver_service import SolverConfig

    assert prm_peaks(_planning_network(), SolverConfig()) == {"ALL": LOAD_MW}


# ── dispatch reads a derate ───────────────────────────────────────────────


def _dispatch_network(series=False):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=80.0)
    n.add("Generator", "cheap", bus="b", p_nom=100.0, marginal_cost=1.0)
    n.add("Generator", "dear", bus="b", p_nom=100.0, marginal_cost=10.0)
    if series:
        n.generators_t.p_max_pu["cheap"] = [1.0, 0.8]
    return n


def _derate(g, d):
    return [
        {
            "key": R.DERATE,
            "direction": "derate",
            "target": g,
            "value": d,
            "source": "RAM run r",
            "run": "r",
        }
    ]


@pytest.mark.parametrize("series", [False, True])
def test_a_derate_reaches_dispatch_p_max_pu(series):
    n = _dispatch_network(series)
    changed = X.apply_derates(n, _derate("cheap", 0.5))
    assert changed[0]["where"] == ("series" if series else "static")
    n.optimize(solver_name="highs")
    cap = [50.0, 40.0] if series else [50.0, 50.0]
    assert list(n.generators_t.p["cheap"]) == pytest.approx(cap)


def test_a_derate_never_compounds():
    n = _dispatch_network()
    X.apply_derates(n, _derate("cheap", 0.5))
    with pytest.raises(X.RamExchangeError, match="compound"):
        X.apply_derates(n, _derate("cheap", 0.5))
    with pytest.raises(X.RamExchangeError, match="compound"):
        X.apply_derates(n.copy(), _derate("cheap", 0.5))
    assert n.generators.at["cheap", "p_max_pu"] == 0.5


def test_an_unknown_derate_target_is_refused():
    n = _dispatch_network()
    with pytest.raises(X.RamExchangeError, match="nope"):
        X.apply_derates(n, _derate("nope", 0.5))
    assert X.META_KEY not in n.meta


def test_the_frontier_sweep_holds_the_floor_and_says_from_which_run():
    from services.adequacy.frontier import run_frontier_sweep
    from services.solver_service import SolverConfig

    units = [_unit(g, cap, GAS_Q) for g, cap in FLEET.items()]
    ex = X.constraints_out(_model(units, LOAD_MW), list(FLEET), 0.99, "ram#9")
    n = _planning_network()
    res = run_frontier_sweep(
        n,
        threading.Lock(),
        SolverConfig(voll=1e4),
        [50.0],
        restore_base=False,
        ram_rows=ex["rows"],
    )
    assert res["ram_floor"]["run"] == "ram#9"
    assert res["ram_floor"]["reserve_margin"] == pytest.approx(100.0 / LOAD_MW)
    assert res["points"][0]["status"] == "ok"
    peaker = float(n.generators.p_nom_opt["peaker"])
    assert peaker == pytest.approx((LOAD_MW + 100.0 - 0.95 * 200.0) / 0.95, rel=1e-6)
    plain = run_frontier_sweep(
        _planning_network(),
        threading.Lock(),
        SolverConfig(voll=1e4),
        [50.0],
        restore_base=False,
    )
    assert plain["ram_floor"] is None


def test_a_unit_counts_no_more_than_the_block_above_it():
    grid = _unit("grid", 500.0, 0.0)
    link = _unit("link", 40.0, 0.01)
    gens = [_unit(f"g{i}", 10.0, 0.03) for i in range(4)]
    supply = KofN(
        "Supply",
        (Series("Grid interface", (grid, link), capacity_mw=40.0), *gens),
        threshold_mw=38.0,
    )
    model = RBDModel(
        Series("System", (supply,)), assumptions={"critical_peak_mw": 38.0}
    )
    units = X.generator_units(model, ["grid", "g0", "g1", "g2", "g3"])
    assert [(u.name, u.capacity_mw) for u in units][:2] == [
        ("grid", 40.0),
        ("g0", 10.0),
    ]
    # The grid counts out with its link (q_eff = 1 - 1.0 x 0.99 = 0.01), the
    # gensets at q = 0.03: P(>1 out) = 0.0062816, P(>2 out) = 0.0001564.
    f = X.firm_floor(model, ["grid", "g0", "g1", "g2", "g3"], 0.999)
    assert f["units"][0] == {
        "name": "grid",
        "capacity_mw": 40.0,
        "q": pytest.approx(0.01),
    }
    assert f["p_exceed"] == pytest.approx(0.0001564, abs=1e-7)
    assert (f["k"], f["cover_mw"]) == (2, 50.0)


def test_an_unusable_q_counts_as_out_even_on_an_unvalidated_diagram():
    # firm_floor reads q itself: a NaN or out-of-range q is never "always up".
    units = [Component("nan_q", float("nan"), 1.0, 50.0), _unit("ok", 30.0, 0.0)]
    f = X.firm_floor(_model(units, 20.0), ["nan_q", "ok"], 0.9)
    assert f["units"][0]["q"] == 1.0
    assert (f["k"], f["cover_mw"]) == (1, 50.0)


def test_a_unit_is_out_when_its_step_up_is():
    # g behind a step-up t: q_eff = 1 - 0.9 x 0.5 = 0.55, so one unit out is
    # likelier than the 0.1 of g alone and the 0.9 target needs k = 1.
    g, t, h = _unit("g", 30.0, 0.1), _unit("t", 30.0, 0.5), _unit("h", 20.0, 0.0)
    supply = KofN(
        "Supply", (Series("g via t", (g, t), capacity_mw=30.0), h), threshold_mw=10.0
    )
    model = RBDModel(
        Series("System", (supply,)), assumptions={"critical_peak_mw": 10.0}
    )
    f = X.firm_floor(model, ["g", "h"], 0.9)
    assert f["units"][0]["q"] == pytest.approx(0.55)
    assert (f["k"], f["cover_mw"]) == (1, 30.0)


def test_a_refused_derate_call_changes_nothing():
    n = _dispatch_network()
    rows = _derate("cheap", 0.5) + _derate("dear", 1.5)
    with pytest.raises(X.RamExchangeError, match="dear"):
        X.apply_derates(n, rows)
    assert n.generators.at["cheap", "p_max_pu"] == 1.0
    assert X.META_KEY not in n.meta
    X.apply_derates(n, _derate("cheap", 0.5))
    assert n.generators.at["cheap", "p_max_pu"] == 0.5


def test_a_duplicate_derate_is_refused_before_anything_changes():
    n = _dispatch_network()
    with pytest.raises(X.RamExchangeError, match="more than one derate for cheap"):
        X.apply_derates(n, _derate("cheap", 0.5) + _derate("cheap", 0.5))
    assert n.generators.at["cheap", "p_max_pu"] == 1.0


def test_no_derate_rows_change_and_stamp_nothing():
    n = _dispatch_network()
    assert X.apply_derates(n, _floor(10.0)) == []
    assert X.META_KEY not in n.meta


def test_a_non_numeric_derate_is_refused_before_anything_changes():
    n = _dispatch_network()
    rows = _derate("cheap", 0.5) + [dict(_derate("dear", 0.5)[0], value="half")]
    with pytest.raises(X.RamExchangeError, match="derate for dear"):
        X.apply_derates(n, rows)
    assert n.generators.at["cheap", "p_max_pu"] == 1.0
    assert X.META_KEY not in n.meta
