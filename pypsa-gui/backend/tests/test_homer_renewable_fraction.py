"""Minimum renewable fraction (homer-parity 01a, owner decision HOMER-GAPS-1).

HOMER's definition on the electrical side: f_ren = 1 − E_nonren / E_served,
E_served = electrical load − every slack's supply, E_nonren = non-renewable
Generators on electrical buses plus Link gensets fed from a fuel bus.
`min_renewable_fraction` (0–1, None/0 = off) adds one LP row per investment
period; `renewable_fraction(n)` is the KPI, shown whether the row is on or not.
"""

from __future__ import annotations

import queue
import signal
import threading
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest
from pydantic import ValidationError

from models.schemas import SolverConfigSchema
from services.pypsa_service import PyPSAService
import hashlib
import json

from services.reliability_goal import goal_free_config
from services.solver.renewable_fraction import (
    _AUX,
    _BUILT,
    CONVERSION_NOTE,
    _wrap_with_min_renewable_fraction,
    classify,
    infeasibility_lines,
    max_renewable_mwh,
    renewable_fraction,
    renewable_fraction_result,
    row_name,
    target_of,
)
from services.solver_service import SolverConfig, run_simulation

HOURS = 24
LOAD_MW = 10.0
# PV shape: 0 at night, 1 from 08:00 to 15:59 (8 h).
PV_PU = np.array([1.0 if 8 <= h < 16 else 0.0 for h in range(HOURS)])


def _network(*, pv_max: float = 100.0) -> pypsa.Network:
    """PV (extendable), a diesel genset, a battery: the 3-asset fixture. One
    day, so the LP periodizes the per-year capital costs by 24/8760. Storage is dear enough that the
    free optimum runs diesel all night (fraction 8/24 ≈ 0.33)."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    for c in ("solar", "diesel", "battery"):
        n.add("Carrier", c)
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=LOAD_MW)
    n.add(
        "Generator",
        "pv",
        bus="ac",
        carrier="solar",
        p_nom_extendable=True,
        p_nom_max=pv_max,
        capital_cost=60_000.0,
        p_max_pu=pd.Series(PV_PU, index=n.snapshots),
    )
    n.add(
        "Generator",
        "diesel",
        bus="ac",
        carrier="diesel",
        p_nom=LOAD_MW,
        marginal_cost=250.0,
    )
    n.add(
        "StorageUnit",
        "bess",
        bus="ac",
        carrier="battery",
        p_nom_extendable=True,
        max_hours=4.0,
        capital_cost=400_000.0,
        p_nom_max=100.0,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
        cyclic_state_of_charge=True,
    )
    return n


def _drain(q: queue.SimpleQueue) -> list[str]:
    out: list[str] = []
    while True:
        try:
            out.append(str(q.get_nowait()))
        except queue.Empty:
            return out


def _solve(n: pypsa.Network, **cfg_kw):
    PyPSAService.set_network(n)
    q: queue.SimpleQueue = queue.SimpleQueue()
    sink: dict = {}
    status, condition = run_simulation(
        SolverConfig(**cfg_kw),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        q,
        state_update=lambda **kw: sink.update(kw),
    )
    _SINK.clear()
    _SINK.update(sink)
    return status, condition, _drain(q)


_SINK: dict = {}


# ── the input ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("bad", [-0.1, 1.5, float("nan"), float("inf"), "x"])
def test_the_input_rejects_values_outside_0_to_1(bad):
    with pytest.raises(ValidationError):
        SolverConfigSchema(min_renewable_fraction=bad)


@pytest.mark.parametrize("ok", [None, 0.0, 0.6, 1.0])
def test_the_input_accepts_a_fraction_or_none(ok):
    assert SolverConfigSchema(min_renewable_fraction=ok).min_renewable_fraction == ok


def test_the_input_defaults_off():
    assert SolverConfigSchema().min_renewable_fraction is None
    assert SolverConfig().min_renewable_fraction is None


# ── the KPI, hand-computed ────────────────────────────────────────────────


def _dispatched() -> pypsa.Network:
    """The fixture with a dispatch written by hand (no solve)."""
    n = _network()
    n.generators.loc["pv", "p_nom_opt"] = 20.0
    sns = n.snapshots
    n.loads_t.p = pd.DataFrame({"site": LOAD_MW}, index=sns)
    pv = pd.Series(PV_PU * 20.0, index=sns)  # 160 MWh
    bess = pd.Series(0.0, index=sns)
    bess[PV_PU > 0] = -(20.0 - LOAD_MW)  # charges 80 MWh
    night = [h for h in range(HOURS) if PV_PU[h] == 0][:7]
    bess.iloc[night] = LOAD_MW  # discharges 70 MWh
    diesel = (LOAD_MW - pv - bess).clip(lower=0.0)  # 160 − 70 = 90 MWh
    n.generators_t.p = pd.DataFrame({"pv": pv, "diesel": diesel})
    n.storage_units_t.p = pd.DataFrame({"bess": bess})
    return n


def test_the_kpi_equals_the_hand_computed_fraction():
    n = _dispatched()
    kpi = renewable_fraction(n)
    served = LOAD_MW * HOURS  # 240 MWh
    nonren = 90.0
    assert kpi["served_mwh"] == pytest.approx(served)
    assert kpi["nonrenewable_mwh"] == pytest.approx(nonren)
    assert kpi["renewable_mwh"] == pytest.approx(served - nonren)
    assert kpi["fraction"] == pytest.approx((served - nonren) / served)  # 0.625
    assert kpi["fraction"] == pytest.approx(0.625)


def test_the_kpi_counts_a_link_genset_from_a_fuel_bus_and_not_the_battery():
    n = _dispatched()
    n.add("Bus", "fuel", carrier="diesel")
    n.add("Generator", "tank", bus="fuel", carrier="diesel", p_nom=100.0)
    n.add(
        "Link",
        "genset2",
        bus0="fuel",
        bus1="ac",
        carrier="diesel",
        efficiency=0.4,
        p_nom=25.0,
    )
    # The Link genset takes 6 MWh of diesel's job: 15 MWh fuel × 0.4.
    n.links_t.p0 = pd.DataFrame({"genset2": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[7, 0] = 15.0  # 07:00, a diesel hour
    n.generators_t.p["tank"] = 0.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("tank")] = 15.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("diesel")] -= 6.0
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(
        90.0
    )  # 84 + 6, fuel not counted twice
    assert kpi["fraction"] == pytest.approx(0.625)


def test_shed_load_is_not_served():
    n = _dispatched()
    shed = pd.Series(0.0, index=n.snapshots)
    shed.iloc[:10] = 4.0  # 40 MWh shed
    kpi = renewable_fraction(n, unserved_t=shed)
    assert kpi["served_mwh"] == pytest.approx(200.0)
    assert kpi["fraction"] == pytest.approx((200.0 - 90.0) / 200.0)


def test_the_kpi_is_unavailable_without_a_dispatch():
    kpi = renewable_fraction(_network())
    assert kpi["fraction"] is None and kpi["reason"]


# ── the LP row ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("f", [None, 0.0, float("inf"), float("nan")])
def test_off_leaves_the_lp_untouched(f):
    sentinel = object()
    assert (
        _wrap_with_min_renewable_fraction(
            _network(), sentinel, SolverConfig(min_renewable_fraction=f)
        )
        is sentinel
    )


def test_off_solve_is_identical_to_a_solve_without_the_field():
    a, b = _network(), _network()
    assert _solve(a)[0] == "ok"
    assert _solve(b, min_renewable_fraction=None)[0] == "ok"
    assert a.objective == b.objective
    pd.testing.assert_frame_equal(a.generators_t.p, b.generators_t.p)
    pd.testing.assert_frame_equal(a.storage_units_t.p, b.storage_units_t.p)


def test_the_row_forces_more_renewables_and_holds():
    free = _network()
    assert _solve(free)[0] == "ok"
    f_free = renewable_fraction(free)["fraction"]
    assert f_free < 0.8, f"fixture must start below the target, got {f_free}"
    n = _network()
    status, _, log = _solve(n, min_renewable_fraction=0.8)
    assert status == "ok", log
    assert renewable_fraction(n)["fraction"] >= 0.8 - 1e-6
    assert any(row_name(None) in line for line in log), log


def test_an_unreachable_target_is_infeasible_and_names_the_row():
    n = _network(pv_max=5.0)  # 40 MWh of PV against 240 MWh of load
    status, condition, log = _solve(n, min_renewable_fraction=0.9)
    assert status != "ok" and "infeasible" in str(condition).lower()
    hints = [line for line in log if line.startswith("[INFEASIBLE]")]
    assert any(row_name(None) in line for line in hints), "\n".join(log)


def test_one_row_per_investment_period():
    n = _network()
    n.set_investment_periods([2030, 2035])
    cfg = SolverConfig(min_renewable_fraction=0.5, multi_investment_periods=True)
    n.optimize.create_model(multi_investment_periods=True)
    fn = _wrap_with_min_renewable_fraction(n, None, cfg)
    fn(n, n.snapshots)
    names = set(n.model.constraints)
    assert {row_name(2030), row_name(2035)} <= names
    assert row_name(None) not in names


# ── R1: off is byte-identical ─────────────────────────────────────────────

# sha256 of master's (1dffd76c) `goal_free_config(SolverConfig())`, the input
# to the network fingerprint and the investment-case digest.
MASTER_DEFAULT_CONFIG_SHA = (
    "9b89ba730791f6d73b395db5f74240d82204cc3c58ba5109b8212cd5385fb281"
)


def _cfg_sha(cfg) -> str:
    return hashlib.sha256(
        json.dumps(goal_free_config(cfg), sort_keys=True, default=str).encode()
    ).hexdigest()


@pytest.mark.parametrize("f", [None, 0.0])
def test_off_keeps_master_fingerprint_input(f):
    assert _cfg_sha(SolverConfig(min_renewable_fraction=f)) == MASTER_DEFAULT_CONFIG_SHA


def test_a_target_changes_the_fingerprint_input():
    assert (
        _cfg_sha(SolverConfig(min_renewable_fraction=0.6)) != MASTER_DEFAULT_CONFIG_SHA
    )


def test_off_solve_settings_carry_no_new_key():
    assert _solve(_network())[0] == "ok"
    assert "min_renewable_fraction" not in _SINK["last_solve_settings"]
    assert _solve(_network(), min_renewable_fraction=0.5)[0] == "ok"
    assert _SINK["last_solve_settings"]["min_renewable_fraction"] == 0.5


# ── R3: grid import, however modelled; storage is not a source ───────────


def test_grid_import_generator_is_non_renewable():
    n = _network()
    n.add("Generator", "grid", bus="ac", carrier="grid", p_nom=50.0, p_min_pu=-1.0)
    assert "grid" in classify(n)["nonren_generators"]


def test_grid_import_link_from_an_electrical_grid_bus_is_counted_once():
    n = _network()
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "supply", bus="grid", carrier="grid", p_nom=50.0)
    n.add("Link", "poc", bus0="grid", bus1="ac", p_nom=50.0, efficiency=0.98)
    c = classify(n)
    assert c["source_links"] == ["poc"]
    assert "supply" not in c["nonren_generators"]


def test_a_link_fed_through_storage_is_not_a_source():
    n = _network()
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "tank", bus="h2", e_nom=100.0)
    n.add("Link", "fuelcell", bus0="h2", bus1="ac", p_nom=5.0, efficiency=0.5)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=5.0, efficiency=0.7)
    assert classify(n)["source_links"] == []


# ── R4: the row reads what the LP sees ───────────────────────────────────


def _two_period(weights=(1.0, 1.0)) -> pypsa.Network:
    n = _network()
    n.set_investment_periods([2030, 2035])
    for P, w in zip((2030, 2035), weights):
        n.snapshot_weightings.loc[P, :] = w
    # A time-series load: the solve's load scalers act on `loads_t.p_set` only.
    n.loads_t.p_set = pd.DataFrame({"site": LOAD_MW}, index=n.snapshots)
    return n


def _rhs(n, name) -> float:
    return float(np.ravel(n.model.constraints[name].rhs.values)[0])


def test_the_row_uses_the_scaled_load():
    n = _two_period()
    status, _, log = _solve(
        n,
        min_renewable_fraction=0.5,
        multi_investment_periods=True,
        investment_periods=[2030, 2035],
        load_scalers={"2035": 1.5},
    )
    rows = [l for l in log if l.startswith("[RENEWABLE]")]
    assert any(
        row_name(2030) in l and "240.0 MWh electrical load" in l for l in rows
    ), rows
    assert any(
        row_name(2035) in l and "360.0 MWh electrical load" in l for l in rows
    ), rows


def test_a_time_varying_efficiency_reaches_the_row():
    n = _network()
    n.add("Bus", "fuel", carrier="diesel")
    n.add("Generator", "tank", bus="fuel", carrier="diesel", p_nom=100.0)
    n.add(
        "Link",
        "genset2",
        bus0="fuel",
        bus1="ac",
        p_nom=25.0,
        efficiency=pd.Series(np.linspace(0.3, 0.5, HOURS), index=n.snapshots),
    )
    n.optimize.create_model()
    _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=0.5)
    )(n, n.snapshots)
    coeffs = set(
        np.round(np.ravel(n.model.constraints[row_name(None)].coeffs.values), 6)
    )
    assert {0.3, 0.5} <= coeffs


# ── R5: a slack lets the LP shed instead ─────────────────────────────────


def test_with_a_voll_slack_the_target_is_met_by_shedding():
    n = _network(pv_max=5.0)
    status, _, log = _solve(n, min_renewable_fraction=0.9, voll=10_000.0)
    assert status == "ok", log
    kpi = renewable_fraction_result(n, _SINK.get("last_lost_load"), 0.9)
    assert kpi["served_mwh"] < LOAD_MW * HOURS - 1.0, kpi
    assert kpi["fraction"] >= 0.9 - 1e-6, kpi


# ── R6: nothing served ───────────────────────────────────────────────────


def test_nothing_served_is_none_with_a_reason():
    n = _dispatched()
    n.loads_t.p.loc[:, :] = 0.0
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "served" in kpi["reason"]


def test_a_capture_from_another_solve_is_refused():
    n = _dispatched()
    other = pd.DataFrame(
        {"site": [1.0]}, index=pd.date_range("2031-01-01", periods=1, freq="h")
    )
    kpi = renewable_fraction_result(n, {"lost_load_t": other}, None)
    assert kpi["fraction"] is None and "another solve" in kpi["reason"]


# ── R10: each period on its own weightings ───────────────────────────────


def test_each_period_row_uses_only_its_own_weightings():
    n = _two_period(weights=(1.0, 2.0))
    n.optimize.create_model(multi_investment_periods=True)
    _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=0.5, multi_investment_periods=True)
    )(n, n.snapshots)
    assert _rhs(n, row_name(2030)) == pytest.approx(0.5 * 240.0)
    assert _rhs(n, row_name(2035)) == pytest.approx(0.5 * 480.0)


def test_a_period_without_load_gets_no_row():
    n = _two_period()
    n.loads_t.p_set = pd.DataFrame(
        {
            "site": [
                LOAD_MW if p == 2030 else 0.0 for p in n.snapshots.get_level_values(0)
            ]
        },
        index=n.snapshots,
    )
    n.optimize.create_model(multi_investment_periods=True)
    _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=0.5, multi_investment_periods=True)
    )(n, n.snapshots)
    assert row_name(2030) in n.model.constraints
    assert row_name(2035) not in n.model.constraints


# ── U6: the chat edit card and the panel use one label ───────────────────


def test_the_chat_edit_card_label_matches_the_panel():
    import re
    from pathlib import Path

    from harness.edit_card import _SHARES, _SOLVER_WORDS

    tsx = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "pages"
        / "solver"
        / "OffGridConstraints.tsx"
    ).read_text()
    panel = re.search(r"MIN_RENEWABLE_FRACTION_LABEL = '([^']+)'", tsx).group(1)
    label, _unit, _words = _SOLVER_WORDS["min_renewable_fraction"]
    assert "min_renewable_fraction" in _SHARES  # the card shows it in %
    assert panel == f"{label} (%)"


# ── R7: every settings path refuses an out-of-range value ────────────────


@pytest.mark.parametrize("bad", [-0.1, 1.5])
def test_the_chat_settings_tool_refuses_out_of_range(bad):
    from services import chat_tools

    with pytest.raises(ValidationError):
        chat_tools.update_solver_config({"min_renewable_fraction": bad})


@pytest.mark.parametrize("bad", [-0.1, 1.5])
def test_the_chat_edit_card_preview_refuses_out_of_range(bad):
    from harness.edit_card import _solver_preview

    with pytest.raises(Exception) as exc:
        _solver_preview({"partial": {"min_renewable_fraction": bad}})
    assert (
        "min_renewable_fraction" in str(exc.value) or "refuse" in str(exc.value).lower()
    )


@pytest.mark.parametrize("bad", [-0.1, 1.5])
def test_the_solver_config_put_refuses_out_of_range(client, bad):
    before = (
        client.get("/api/simulation/solver_config").json().get("min_renewable_fraction")
    )
    r = client.put(
        "/api/simulation/solver_config", json={"min_renewable_fraction": bad}
    )
    assert r.status_code == 422, r.text
    assert "min_renewable_fraction" in r.text
    after = (
        client.get("/api/simulation/solver_config").json().get("min_renewable_fraction")
    )
    assert after == before


def test_the_solver_config_put_stores_a_fraction(client):
    r = client.put(
        "/api/simulation/solver_config", json={"min_renewable_fraction": 0.8}
    )
    assert r.status_code == 200, r.text
    assert (
        client.get("/api/simulation/solver_config").json()["min_renewable_fraction"]
        == 0.8
    )


# ── classification edges (mutant killers) ────────────────────────────────


def test_a_bus_with_no_carrier_is_electrical():
    n = _network()
    n.buses.loc["ac", "carrier"] = ""
    c = classify(n)
    assert c["nonren_generators"] == ["diesel"] and c["loads"] == ["site"]


def test_a_genset_behind_a_line_counts_at_the_generator():
    """A bus tied by a Line is part of the served network, not a supply bus."""
    n = _network()
    n.add("Bus", "yard", carrier="AC")
    n.add("Line", "tie", bus0="yard", bus1="ac", x=0.1, s_nom=50.0)
    n.add("Generator", "genset_yard", bus="yard", carrier="diesel", p_nom=10.0)
    n.add("Link", "aux", bus0="yard", bus1="ac", p_nom=1.0)
    c = classify(n)
    assert "genset_yard" in c["nonren_generators"] and c["source_links"] == []


def test_no_infeasibility_hint_when_off():
    assert infeasibility_lines(_network(pv_max=5.0), SolverConfig()) == []


def test_the_infeasibility_hint_names_need_and_reach():
    lines = infeasibility_lines(
        _network(pv_max=5.0), SolverConfig(min_renewable_fraction=0.9)
    )
    assert len(lines) == 1 and lines[0].startswith("Minimum renewable fraction:")
    assert row_name(None) in lines[0]
    assert "216.0 MWh" in lines[0] and "at most 40.0 MWh" in lines[0], lines[0]
    assert "None" not in lines[0]


# ── horizon totals and partial dispatch (mutant killers) ─────────────────


def _dispatched_two_period() -> pypsa.Network:
    """The hand dispatch in 2030 and 2035; 2035 lasts 10 years, 2030 5."""
    one = _dispatched()
    n = _network()
    n.set_investment_periods([2030, 2035])
    n.investment_period_weightings.loc[:, "years"] = [5.0, 10.0]
    # The objective weighting differs: the KPI must read `generators`.
    n.snapshot_weightings.loc[:, "objective"] = 7.0
    sns = n.snapshots
    n.loads_t.p = pd.DataFrame({"site": LOAD_MW}, index=sns)
    gp = pd.concat([one.generators_t.p, one.generators_t.p])
    gp.index = sns
    gp.loc[2035, "diesel"] = 0.0  # 2035 runs on renewables only
    n.generators_t.p = gp
    return n


def test_horizon_totals_weight_each_period_by_its_years():
    kpi = renewable_fraction(_dispatched_two_period())
    by = {p["period"]: p for p in kpi["per_period"]}
    assert by[2030]["fraction"] == pytest.approx(0.625)
    assert by[2035]["fraction"] == pytest.approx(1.0)
    assert kpi["served_mwh"] == pytest.approx(240.0 * 5 + 240.0 * 10)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0 * 5)
    assert kpi["fraction"] == pytest.approx(1 - 450.0 / 3600.0)


def test_a_generator_added_after_the_solve_reads_as_unavailable():
    """GK B A5: a non-renewable Generator missing from the dispatch is
    unknown, never 0, the same rule as a Load."""
    n = _dispatched()
    n.add("Generator", "late", bus="ac", carrier="diesel", p_nom=5.0)
    n.generators_t.p = n.generators_t.p.drop(columns=["late"], errors="ignore")
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"], kpi


def test_a_renewable_generator_added_after_the_solve_is_not_read():
    n = _dispatched()
    n.add("Generator", "late_pv", bus="ac", carrier="solar", p_nom=5.0)
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_no_load_dispatch_is_unavailable_even_with_generator_dispatch():
    n = _dispatched()
    n.loads_t.p = pd.DataFrame(index=n.snapshots)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"]


def test_no_generator_dispatch_is_unavailable():
    n = _dispatched()
    n.generators_t.p = pd.DataFrame(index=n.snapshots)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"]


# ── fail closed (GK B addition to R2/R3) ─────────────────────────────────


def _with_fuel(n, *links):
    n.add("Bus", "fuel", carrier="diesel")
    n.add("Generator", "tank", bus="fuel", carrier="diesel", p_nom=100.0)
    for name, b0, b1, extra in links:
        n.add("Link", name, bus0=b0, bus1=b1, p_nom=25.0, efficiency=0.4, **extra)
    n.generators_t.p["tank"] = 0.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("tank")] = 15.0
    return n


def test_an_import_whose_upstream_bus_feeds_another_link_fails_closed():
    """The fuel bus feeds the genset Link into the site AND a Link into a
    second non-electrical bus that reaches the site again: not attributable."""
    n = _dispatched()
    n.add("Bus", "dayTank", carrier="diesel")
    n = _with_fuel(
        n,
        ("genset2", "fuel", "ac", {}),
        ("transfer", "fuel", "dayTank", {}),
        ("genset3", "dayTank", "ac", {}),
    )
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "tank" in kpi["reason"], kpi


def test_a_link_genset_with_an_unlisted_carrier_is_counted():
    n = _dispatched()
    n = _with_fuel(n, ("unit-7", "fuel", "ac", {"carrier": "xyz-machine"}))
    n.links_t.p0 = pd.DataFrame({"unit-7": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[7, 0] = 15.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("diesel")] -= 6.0
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0) and kpi[
        "fraction"
    ] == pytest.approx(0.625)


def test_a_multi_port_output_into_the_site_fails_closed():
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n = _with_fuel(n, ("chp", "fuel", "heat", {"bus2": "ac", "efficiency2": 0.3}))
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "tank" in kpi["reason"], kpi


def test_a_two_link_chain_into_the_site_fails_closed():
    """GK B F1'' (#1423): gas Gen → Link → mid → Link "xyz" (η 0.4) → site.
    One hop from the fuel bus never touches electricity; the walk must
    follow the chain, or the KPI reads 1.0."""
    n = _dispatched()
    n.add("Bus", "mid", carrier="gas")
    n = _with_fuel(n, ("pipe", "fuel", "mid", {}), ("xyz", "mid", "ac", {}))
    assert classify(n)["unattributed_generators"] == ["tank"]
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "tank" in kpi["reason"], kpi


def test_gas_through_smr_and_a_fuel_cell_fails_closed():
    """GK B F1'' (#1423): gas → SMR → H2 bus (with an H2 tank) → fuel cell →
    site. The H2 Store does not launder the gas into renewable electricity."""
    n = _dispatched()
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "h2tank", bus="h2", carrier="H2", e_nom=200.0)
    n = _with_fuel(
        n,
        ("SMR", "fuel", "h2", {}),
        ("fuel cell", "h2", "ac", {}),
    )
    assert classify(n)["unattributed_generators"] == ["tank"]
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "tank" in kpi["reason"], kpi


def test_fuel_that_only_reaches_heat_is_not_electricity():
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n = _with_fuel(n, ("boiler", "fuel", "heat", {}))
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_the_row_warns_about_unattributed_generators():
    n = _network()
    n.add("Bus", "heat", carrier="heat")
    n.add("Bus", "fuel", carrier="diesel")
    n.add("Generator", "tank", bus="fuel", carrier="diesel", p_nom=100.0)
    n.add(
        "Link", "chp", bus0="fuel", bus1="heat", bus2="ac", efficiency2=0.3, p_nom=5.0
    )
    n.optimize.create_model()
    q: queue.SimpleQueue = queue.SimpleQueue()
    _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=0.5), q
    )(n, n.snapshots)
    assert any("WARNING" in l and "tank" in l for l in _drain(q))


# ── R13: a fuel Store feeding a genset fails closed; a battery does not ──


def test_a_diesel_store_feeding_a_genset_fails_closed():
    n = _dispatched()
    n.add("Bus", "tankbus", carrier="diesel")
    n.add(
        "Store",
        "daytank",
        bus="tankbus",
        carrier="diesel",
        e_nom=500.0,
        e_initial=500.0,
    )
    n.add("Link", "genset_s", bus0="tankbus", bus1="ac", p_nom=25.0, efficiency=0.4)
    n.links_t.p0 = pd.DataFrame({"genset_s": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[7, 0] = 15.0
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "genset_s" in kpi["reason"], kpi


def test_a_battery_store_with_electrical_inflow_reads_as_storage():
    n = _dispatched()
    n.add("Bus", "batt", carrier="battery")
    n.add("Store", "cells", bus="batt", carrier="battery", e_nom=100.0)
    n.add("Link", "charger", bus0="ac", bus1="batt", p_nom=10.0, efficiency=0.95)
    n.add("Link", "discharger", bus0="batt", bus1="ac", p_nom=10.0, efficiency=0.95)
    n.links_t.p0 = pd.DataFrame({"charger": 0.0, "discharger": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[20, 1] = 5.0
    assert classify(n)["unattributed_links"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_the_row_warns_about_a_fuel_store_genset():
    n = _network()
    n.add("Bus", "tankbus", carrier="diesel")
    n.add(
        "Store",
        "daytank",
        bus="tankbus",
        carrier="diesel",
        e_nom=500.0,
        e_initial=500.0,
    )
    n.add("Link", "genset_s", bus0="tankbus", bus1="ac", p_nom=25.0, efficiency=0.4)
    n.optimize.create_model()
    q: queue.SimpleQueue = queue.SimpleQueue()
    _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=0.5), q
    )(n, n.snapshots)
    assert any("WARNING" in l and "genset_s" in l for l in _drain(q))


# ── mutation-gap closers (01a survivors) ─────────────────────────────────


def test_a_target_given_as_text_is_read_as_a_number():
    assert target_of(SimpleNamespace(min_renewable_fraction="0.5")) == 0.5


def test_a_bus_with_a_none_carrier_is_electrical():
    n = _network()
    n.buses["carrier"] = n.buses["carrier"].astype(object)
    n.buses.loc["ac", "carrier"] = None
    c = classify(n)
    assert c["nonren_generators"] == ["diesel"] and c["loads"] == ["site"]


def test_a_lost_production_slack_is_neither_non_renewable_nor_unattributed():
    n = _network()
    n.add("Generator", "__lost_ac", bus="ac", carrier="process", p_nom=5.0)
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "__lost_h2", bus="h2", carrier="process", p_nom=5.0)
    n.add("Link", "fuel cell", bus0="h2", bus1="ac", p_nom=5.0, efficiency=0.5)
    c = classify(n)
    assert c["nonren_generators"] == ["diesel"]
    assert c["unattributed_generators"] == []


def test_a_genset_bus_reached_only_by_a_link_from_the_site_is_not_a_supply_bus():
    n = _network()
    n.add("Bus", "genbus", carrier="AC")
    n.add("Generator", "genset_b", bus="genbus", carrier="diesel", p_nom=10.0)
    n.add("Link", "feeder", bus0="ac", bus1="genbus", p_nom=10.0)
    c = classify(n)
    assert "genset_b" in c["nonren_generators"]
    assert c["source_links"] == []


def test_a_boiler_beside_a_genset_on_the_fuel_bus_is_not_counted():
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n = _with_fuel(n, ("genset2", "fuel", "ac", {}), ("boiler", "fuel", "heat", {}))
    n.links_t.p0 = pd.DataFrame({"genset2": 0.0, "boiler": 0.0}, index=n.snapshots)
    n.links_t.p0.loc[n.snapshots[7], "genset2"] = 15.0
    n.links_t.p0.loc[n.snapshots[9], "boiler"] = 10.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("diesel")] -= 6.0
    assert classify(n)["source_links"] == ["genset2"]
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0), kpi


def test_chained_grid_supply_buses_count_the_import_once():
    n = _network()
    n.add("Bus", "gridA", carrier="AC")
    n.add("Bus", "gridB", carrier="AC")
    n.add("Generator", "supplyA", bus="gridA", carrier="grid", p_nom=50.0)
    n.add("Generator", "supplyB", bus="gridB", carrier="grid", p_nom=50.0)
    n.add("Link", "a_to_b", bus0="gridA", bus1="gridB", p_nom=50.0)
    n.add("Link", "b_to_site", bus0="gridB", bus1="ac", p_nom=50.0)
    assert classify(n)["source_links"] == ["b_to_site"]


def test_a_slack_on_a_heat_bus_does_not_change_what_is_served():
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n.add("Generator", "__voll_heatload", bus="heat", carrier="heat", p_nom=50.0)
    n.generators_t.p["__voll_heatload"] = 5.0
    kpi = renewable_fraction(n)
    assert kpi["served_mwh"] == pytest.approx(240.0)
    assert kpi["fraction"] == pytest.approx(0.625)


def test_the_reach_counts_only_renewables_on_electrical_buses():
    n = _network(pv_max=5.0)
    n.add("Generator", "__voll_site", bus="ac", carrier="load", p_nom=1000.0)
    n.add("Bus", "heat", carrier="heat")
    n.add("Generator", "solar_thermal", bus="heat", carrier="solar", p_nom=50.0)
    assert max_renewable_mwh(n) == {None: pytest.approx(40.0)}


def _grid_supply(n):
    """An electrical grid bus with a grid Generator and an import Link `poc`
    into the site; the grid runs 10 MW at 07:00 and replaces 9.8 MW of diesel."""
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "supply", bus="grid", carrier="grid", p_nom=50.0)
    n.add("Link", "poc", bus0="grid", bus1="ac", p_nom=50.0, efficiency=0.98)
    n.generators_t.p["supply"] = 0.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("supply")] = 10.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("diesel")] -= 9.8
    return n


def test_the_kpi_counts_a_dispatched_grid_import_link():
    n = _grid_supply(_dispatched())
    n.links_t.p0 = pd.DataFrame({"poc": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[7, 0] = 10.0
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0), kpi
    assert kpi["fraction"] == pytest.approx(0.625)


# ── G13 / GK B A2-A3: what a source Link delivered ──────────────────────


def test_an_import_link_without_p0_reads_its_delivery_from_p1():
    n = _grid_supply(_dispatched())
    n.links_t.p1 = pd.DataFrame({"poc": 0.0}, index=n.snapshots)
    n.links_t.p1.iloc[7, 0] = -9.8
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0), kpi


def test_a_positive_p1_delivers_nothing():
    """GK B A3: p1 > 0 is the Link running backward (taking from the
    site), not a delivery: its positive part only."""
    n = _grid_supply(_dispatched())
    n.links_t.p1 = pd.DataFrame({"poc": 0.0}, index=n.snapshots)
    n.links_t.p1.iloc[7, 0] = -9.8
    n.links_t.p1.iloc[12, 0] = 5.0
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0), kpi


def test_a_nan_in_an_import_link_p1_reads_none():
    n = _grid_supply(_dispatched())
    n.links_t.p1 = pd.DataFrame({"poc": 0.0}, index=n.snapshots)
    n.links_t.p1.iloc[7, 0] = float("nan")
    assert renewable_fraction(n)["fraction"] is None


def test_an_import_link_without_p0_or_p1_reads_unavailable():
    n = _grid_supply(_dispatched())
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None, kpi
    assert "carries neither its p0 nor its p1" in kpi["reason"], kpi


def test_a_second_consumer_on_the_supply_bus_without_p0_reads_unavailable():
    """GK B A2: the supply bus's Generator also feeds an electrolyser, so
    its output is not what the import Link delivered."""
    n = _grid_supply(_dispatched())
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "h2_offtake", bus="h2", p_set=1.0)
    n.add("Link", "electrolyser", bus0="grid", bus1="h2", p_nom=10.0)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None, kpi


@pytest.mark.parametrize("frame,col", [("gen", "diesel"), ("load", "site")])
def test_a_nan_in_the_dispatch_reads_none(frame, col):
    n = _dispatched()
    target = n.generators_t.p if frame == "gen" else n.loads_t.p
    target.iloc[3, target.columns.get_loc(col)] = float("nan")
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "NaN" in kpi["reason"], kpi


def test_a_nan_in_an_import_link_dispatch_reads_none():
    n = _grid_supply(_dispatched())
    n.links_t.p0 = pd.DataFrame({"poc": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[5, 0] = float("nan")
    assert renewable_fraction(n)["fraction"] is None


def test_a_slack_generator_added_after_the_solve_reads_as_unavailable():
    """GK B: a slack missing from the dispatch is unknown, as in A5."""
    n = _dispatched()
    n.add("Generator", "voll", bus="ac", carrier="load_shedding", p_nom=100.0)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"], kpi


def test_a_nan_in_an_injecting_generator_reads_none():
    n = _two_way_sign_export(_dispatched())
    n.generators_t.p["export"] = np.where(PV_PU > 0, 0.0, -5.0)
    assert renewable_fraction(n)["fraction"] is not None
    n.generators_t.p.iloc[3, n.generators_t.p.columns.get_loc("export")] = float("nan")
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "NaN" in kpi["reason"], kpi


def test_a_nan_in_a_slack_generator_reads_none():
    n = _dispatched()
    n.add("Generator", "voll", bus="ac", carrier="load_shedding", p_nom=100.0)
    n.generators_t.p["voll"] = 0.0
    assert "voll" in classify(n)["slack_generators"]
    assert renewable_fraction(n)["fraction"] is not None
    n.generators_t.p.iloc[3, n.generators_t.p.columns.get_loc("voll")] = float("nan")
    assert renewable_fraction(n)["fraction"] is None


def test_a_nan_in_a_conversion_link_reads_none():
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n.add("Load", "heat_load", bus="heat", p_set=1.0)
    n.add("Link", "heat_pump", bus0="ac", bus1="heat", p_nom=5.0, efficiency=3.0)
    assert classify(n)["conversion_links"] == ["heat_pump"]
    n.links_t.p0 = pd.DataFrame({"heat_pump": 0.5}, index=n.snapshots)
    assert renewable_fraction(n)["fraction"] is not None
    n.links_t.p0.iloc[3, 0] = float("nan")
    assert renewable_fraction(n)["fraction"] is None


def test_an_unsolved_network_without_generators_reads_none():
    """GK A B1: no Generators and no load dispatch is unsolved, never 1.0."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=1.0)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"], kpi


def test_a_nan_in_an_unread_column_is_ignored():
    n = _dispatched()
    n.generators_t.p.iloc[3, n.generators_t.p.columns.get_loc("pv")] = float("nan")
    assert renewable_fraction(n)["fraction"] is not None


def test_a_grid_bus_with_a_second_path_through_a_fuel_bus_fails_closed():
    n = _grid_supply(_dispatched())
    n.add("Bus", "mid", carrier="gas")
    n.add("Link", "to_mid", bus0="grid", bus1="mid", p_nom=10.0)
    n.add("Link", "mid_genset", bus0="mid", bus1="ac", p_nom=10.0)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "supply" in kpi["reason"], kpi


def test_a_counted_source_link_with_an_electrical_bus2_fails_closed():
    n = _dispatched()
    n.add("Bus", "aux", carrier="AC")
    n = _with_fuel(n, ("genset2", "fuel", "ac", {"bus2": "aux", "efficiency2": 0.1}))
    assert classify(n)["source_links"] == ["genset2"]
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "tank" in kpi["reason"], kpi


def _store_genset(n, bus_carrier, store_carrier, *, p0=15.0, out="ac"):
    n.add("Bus", "tankbus", carrier=bus_carrier)
    n.add(
        "Store",
        "daytank",
        bus="tankbus",
        carrier=store_carrier,
        e_nom=500.0,
        e_initial=500.0,
    )
    n.add("Link", "genset_s", bus0="tankbus", bus1=out, p_nom=25.0, efficiency=0.4)
    n.links_t.p0 = pd.DataFrame({"genset_s": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[7, 0] = p0
    return n


def test_a_biogas_store_on_a_gas_bus_does_not_fail_closed():
    kpi = renewable_fraction(_store_genset(_dispatched(), "gas", "biogas"))
    assert kpi["fraction"] == pytest.approx(0.625), kpi


def test_a_store_without_a_carrier_on_a_biogas_bus_does_not_fail_closed():
    kpi = renewable_fraction(_store_genset(_dispatched(), "biogas", ""))
    assert kpi["fraction"] == pytest.approx(0.625), kpi


def test_a_diesel_store_feeding_only_a_boiler_does_not_fail_closed():
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    kpi = renewable_fraction(_store_genset(n, "diesel", "diesel", out="heat"))
    assert kpi["fraction"] == pytest.approx(0.625), kpi


def test_an_idle_fuel_store_genset_does_not_fail_closed():
    kpi = renewable_fraction(_store_genset(_dispatched(), "diesel", "diesel", p0=0.0))
    assert kpi["fraction"] == pytest.approx(0.625), kpi


def test_an_idle_unattributed_generator_does_not_fail_closed():
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n = _with_fuel(n, ("chp", "fuel", "heat", {"bus2": "ac", "efficiency2": 0.3}))
    n.generators_t.p["tank"] = 0.0
    assert classify(n)["unattributed_generators"] == ["tank"]
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


# ── which dispatch is missing ────────────────────────────────────────────


def test_generators_without_dispatch_read_as_not_solved():
    n = _network()
    n.loads_t.p = pd.DataFrame({"site": LOAD_MW}, index=n.snapshots)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"], kpi


def test_a_network_without_generators_reads_its_served_load():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=LOAD_MW)
    n.loads_t.p = pd.DataFrame({"site": LOAD_MW}, index=n.snapshots)
    kpi = renewable_fraction(n)
    assert kpi["served_mwh"] == pytest.approx(240.0)
    assert kpi["fraction"] == pytest.approx(1.0), kpi


def test_no_electrical_load_is_nothing_served_not_unsolved():
    n = _dispatched()
    n.remove("Load", "site")
    n.loads_t.p = pd.DataFrame(index=n.snapshots)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "no electricity served" in kpi["reason"], kpi


def test_a_load_missing_from_the_dispatch_reads_as_not_solved():
    n = _dispatched()
    n.add("Load", "site2", bus="ac", p_set=1.0)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"], kpi


def test_a_load_added_after_a_solve_reads_as_not_solved():
    """GK B A1: solve, then add a Load: unknown, never a value."""
    n = _network()
    status, _, log = _solve(n)
    assert status == "ok", log
    assert renewable_fraction(n)["fraction"] is not None
    n.add("Load", "late", bus="ac", p_set=1.0)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"], kpi


def test_the_kpi_applies_the_generator_weightings():
    n = _dispatched()
    n.snapshot_weightings.loc[:, "generators"] = 2.0
    kpi = renewable_fraction(n)
    assert kpi["served_mwh"] == pytest.approx(480.0)
    assert kpi["nonrenewable_mwh"] == pytest.approx(180.0)
    assert kpi["fraction"] == pytest.approx(0.625)


# ── the result payload ───────────────────────────────────────────────────


def test_the_result_without_a_capture_is_the_kpi():
    kpi = renewable_fraction_result(_dispatched(), None, 0.5)
    assert kpi["fraction"] == pytest.approx(0.625) and kpi["target"] == 0.5


def test_a_capture_without_lost_load_is_the_kpi():
    kpi = renewable_fraction_result(_dispatched(), {"other": 1}, None)
    assert kpi["fraction"] == pytest.approx(0.625), kpi


def test_a_capture_that_is_not_a_frame_is_refused():
    kpi = renewable_fraction_result(_dispatched(), {"lost_load_t": [0.0] * HOURS}, None)
    assert kpi["fraction"] is None and "another solve" in kpi["reason"], kpi


# ── the LP row: gross import and inactive assets ─────────────────────────


def _row_terms(n, name) -> set[tuple[str, str]]:
    """The (variable, asset) pairs of one LP row."""
    m = n.model
    labels = np.ravel(m.constraints[name].vars.values)
    out = set()
    for lab in labels[labels >= 0]:
        var, coord = m.variables.get_label_position(int(lab))
        out.add((var, str(coord["name"])))
    return out


def _with_row(n, f=0.5):
    n.optimize.create_model()
    q: queue.SimpleQueue = queue.SimpleQueue()
    _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=f), q
    )(n, n.snapshots)
    return _drain(q)


def _bidirectional_grid(n):
    n.add(
        "Generator",
        "grid",
        bus="ac",
        carrier="grid",
        p_nom=50.0,
        p_min_pu=-1.0,
        marginal_cost=100.0,
    )
    return n


def test_a_bidirectional_grid_generator_is_counted_gross():
    n = _bidirectional_grid(_network())
    _with_row(n)
    aux = f"{_AUX}-Generator-p"
    defn = n.model.constraints[f"{aux}-def"]
    assert set(np.ravel(defn.sign.values)) == {">="}
    assert (aux, "grid") in _row_terms(n, row_name(None))
    assert ("Generator-p", "grid") not in _row_terms(n, row_name(None))


def test_a_mixed_fleet_keeps_the_grid_and_the_diesel_in_the_row():
    n = _bidirectional_grid(_network())
    _with_row(n)
    terms = _row_terms(n, row_name(None))
    assert {(f"{_AUX}-Generator-p", "grid"), ("Generator-p", "diesel")} <= terms


def test_a_fleet_whose_only_non_renewable_is_a_bidirectional_grid_builds():
    n = _bidirectional_grid(_network())
    n.remove("Generator", "diesel")
    _with_row(n)
    assert _row_terms(n, row_name(None)) == {(f"{_AUX}-Generator-p", "grid")}


def test_inactive_assets_are_left_out_of_the_row():
    n = _network()
    n.generators.loc["diesel", "active"] = False
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "supply", bus="grid", carrier="grid", p_nom=50.0)
    n.add("Link", "poc", bus0="grid", bus1="ac", p_nom=50.0, active=False)
    n.add("Generator", "__voll_site", bus="ac", carrier="load", p_nom=1e3, active=False)
    n.add("Generator", "diesel2", bus="ac", carrier="diesel", p_nom=LOAD_MW)
    _with_row(n)
    assert _row_terms(n, row_name(None)) == {("Generator-p", "diesel2")}


# ── the period in the log and the hint ───────────────────────────────────


def _no_load_in_2035(n):
    n.loads_t.p_set = pd.DataFrame(
        {
            "site": [
                LOAD_MW if p == 2030 else 0.0 for p in n.snapshots.get_level_values(0)
            ]
        },
        index=n.snapshots,
    )
    return n


def test_the_log_names_the_period_without_load():
    n = _no_load_in_2035(_two_period())
    n.optimize.create_model(multi_investment_periods=True)
    q: queue.SimpleQueue = queue.SimpleQueue()
    _wrap_with_min_renewable_fraction(
        n,
        None,
        SolverConfig(min_renewable_fraction=0.5, multi_investment_periods=True),
        q,
    )(n, n.snapshots)
    log = _drain(q)
    assert any("period 2035 has no electrical load" in l for l in log), log
    assert not any("None" in l for l in log), log


def test_the_log_names_a_single_period_without_load_all():
    n = _network()
    n.loads.loc["site", "p_set"] = 0.0
    log = _with_row(n)
    assert any("period all has no electrical load" in l for l in log), log
    assert not any("None" in l for l in log), log


def test_the_hint_names_each_period_with_its_own_need_and_reach():
    n = _two_period(weights=(1.0, 2.0))
    n.generators.loc["pv", "p_nom_max"] = 5.0
    assert max_renewable_mwh(n) == {
        2030: pytest.approx(40.0),
        2035: pytest.approx(80.0),
    }
    lines = infeasibility_lines(n, SolverConfig(min_renewable_fraction=0.9))
    assert len(lines) == 2, lines
    assert " in 2030" in lines[0] and "216.0 MWh" in lines[0], lines[0]
    assert "at most 40.0 MWh" in lines[0], lines[0]
    assert " in 2035" in lines[1] and "432.0 MWh" in lines[1], lines[1]
    assert "at most 80.0 MWh" in lines[1], lines[1]


def test_a_period_without_load_gets_no_hint():
    n = _no_load_in_2035(_two_period())
    lines = infeasibility_lines(n, SolverConfig(min_renewable_fraction=0.9))
    assert len(lines) == 1 and " in 2030" in lines[0], lines


# ── review: served = electrical load − every electrical slack ───────────


def _with_heat_load(n):
    n.add("Bus", "heat", carrier="heat")
    n.add("Load", "hotwater", bus="heat", p_set=5.0)
    return n


def test_shed_heat_in_the_capture_does_not_reduce_electricity_served():
    n = _with_heat_load(_dispatched())
    shed = pd.DataFrame({"site": 0.0, "hotwater": 5.0}, index=n.snapshots)
    shed.iloc[:10, 0] = 4.0  # 40 MWh of electricity shed, 120 MWh of heat
    kpi = renewable_fraction_result(n, {"lost_load_t": shed}, None)
    assert kpi["served_mwh"] == pytest.approx(200.0), kpi
    assert kpi["fraction"] == pytest.approx((200.0 - 90.0) / 200.0), kpi


def test_electrical_demand_response_in_the_capture_is_not_served():
    n = _with_heat_load(_dispatched())
    dsr = pd.DataFrame({"ac": 0.0, "heat": 3.0}, index=n.snapshots)
    dsr.iloc[:10, 0] = 2.0  # 20 MWh responded on the site bus
    kpi = renewable_fraction_result(n, {"dsr_t": dsr}, None)
    assert kpi["served_mwh"] == pytest.approx(220.0), kpi


def _with_cooling(n):
    n.add("Bus", "dc_mv", carrier="AC")
    n.add("Load", "cooling", bus="dc_mv", p_set=2.0)
    n.loads_t.p["cooling"] = 2.0  # 48 MWh: 288 MWh in all
    return n


def test_dc_curtailment_in_the_capture_is_not_served():
    n = _with_cooling(_dispatched())
    curt = pd.Series(0.0, index=n.snapshots)
    curt.iloc[:10] = 1.0  # 10 MWh curtailed
    cap = {"dc_curtailment": {"p_t": curt, "capture_failed": False}}
    kpi = renewable_fraction_result(n, cap, None)
    assert kpi["served_mwh"] == pytest.approx(278.0), kpi


def test_a_failed_dc_curtailment_capture_makes_the_fraction_unavailable():
    n = _with_cooling(_dispatched())
    cap = {"dc_curtailment": {"p_t": None, "capture_failed": True}}
    kpi = renewable_fraction_result(n, cap, None)
    assert kpi["fraction"] is None and "curtailment" in kpi["reason"], kpi


def test_committed_demand_response_counts_without_a_capture():
    from services.commercial.settlement_inputs import commit_dsr

    n = _dispatched()
    dsr = pd.DataFrame({"ac": 0.0}, index=n.snapshots)
    dsr.iloc[:10, 0] = 2.0
    commit_dsr(n, dsr, 20.0)
    kpi = renewable_fraction_result(n, None, None)
    assert kpi["served_mwh"] == pytest.approx(220.0), kpi


def test_a_demand_response_capture_from_another_solve_is_refused():
    n = _dispatched()
    other = pd.DataFrame(
        {"ac": [1.0]}, index=pd.date_range("2031-01-01", periods=1, freq="h")
    )
    kpi = renewable_fraction_result(n, {"dsr_t": other}, None)
    assert kpi["fraction"] is None and "another solve" in kpi["reason"], kpi


# ── review: rolling and myopic are refused at preflight ──────────────────


@pytest.mark.parametrize("strategy", ["rolling", "myopic"])
def test_rolling_and_myopic_are_preflight_errors(strategy):
    from services.validation_service import validate_for_run

    cfg = SolverConfig(min_renewable_fraction=0.5, solve_strategy=strategy)
    codes = {i.code for i in validate_for_run(_network(), cfg) if i.severity == "error"}
    assert "min_renewable_fraction_unsupported_strategy" in codes
    cfg.min_renewable_fraction = None
    codes = {i.code for i in validate_for_run(_network(), cfg) if i.severity == "error"}
    assert "min_renewable_fraction_unsupported_strategy" not in codes


# ── review: a battery behind one bidirectional Link is storage ───────────


@pytest.mark.parametrize("series", [False, True])
def test_a_battery_behind_one_bidirectional_link_reads_as_storage(series):
    n = _dispatched()
    n.add("Bus", "batt", carrier="battery")
    n.add("Store", "cells", bus="batt", carrier="battery", e_nom=100.0)
    n.add(
        "Link",
        "inverter",
        bus0="batt",
        bus1="ac",
        p_nom=10.0,
        efficiency=0.95,
        p_min_pu=0.0 if series else -1.0,
    )
    if series:
        n.links_t.p_min_pu = pd.DataFrame({"inverter": -1.0}, index=n.snapshots)
    n.links_t.p0 = pd.DataFrame({"inverter": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[20, 0] = 5.0
    n.links_t.p0.iloc[10, 0] = -5.0
    assert classify(n)["unattributed_links"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


# ── review: the target keeps its precision in the text ───────────────────


def test_the_hint_prints_the_target_without_rounding():
    lines = infeasibility_lines(
        _network(pv_max=5.0), SolverConfig(min_renewable_fraction=0.825)
    )
    assert "target of 82.5%" in lines[0], lines[0]
    lines = infeasibility_lines(
        _network(pv_max=5.0), SolverConfig(min_renewable_fraction=0.9)
    )
    assert "target of 90%" in lines[0], lines[0]


def test_the_row_log_prints_the_target_without_rounding():
    log = _with_row(_network(), f=0.82555)
    assert any("Minimum renewable fraction 82.555% (row" in l for l in log), log


# ── GK F1 (R13): a fuel Store fails closed whatever its bus's carrier ────


def _dsl_store_genset(n):
    """Bus `dsl` with no carrier (PyPSA reads it as AC) holds a diesel Store;
    a 10 MW genset Link runs from it into the site."""
    n.add("Bus", "dsl")
    n.add("Store", "dsltank", bus="dsl", carrier="diesel", e_nom=500.0, e_initial=500.0)
    n.add("Link", "genset_d", bus0="dsl", bus1="ac", p_nom=10.0, efficiency=1.0)
    return n


def test_a_diesel_store_on_a_bus_without_a_carrier_fails_closed():
    n = _dsl_store_genset(_dispatched())
    n.links_t.p0 = pd.DataFrame({"genset_d": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[7, 0] = 10.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("diesel")] -= 10.0
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "genset_d" in kpi["reason"], kpi


def test_the_row_warns_about_a_diesel_store_on_a_bus_without_a_carrier():
    log = _with_row(_dsl_store_genset(_network()))
    assert any("WARNING" in l and "genset_d" in l for l in log), log


def _site_diesel_store(n):
    n.add("Store", "sitetank", bus="ac", carrier="diesel", e_nom=500.0, e_initial=500.0)
    return n


def test_a_diesel_store_on_the_site_bus_fails_closed():
    n = _site_diesel_store(_dispatched())
    n.stores_t.p = pd.DataFrame({"sitetank": 0.0}, index=n.snapshots)
    n.stores_t.p.iloc[7, 0] = 10.0  # discharges 10 MWh into the site
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("diesel")] -= 10.0
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "sitetank" in kpi["reason"], kpi


def test_the_row_warns_about_a_diesel_store_on_the_site_bus():
    log = _with_row(_site_diesel_store(_network()))
    assert any("WARNING" in l and "sitetank" in l for l in log), log


@pytest.mark.parametrize("bus_carrier", ["battery", None])
def test_a_battery_store_on_its_own_bus_is_not_refused(bus_carrier):
    n = _dispatched()
    n.add("Bus", "batt", **({"carrier": bus_carrier} if bus_carrier else {}))
    n.add("Store", "cells", bus="batt", carrier="battery", e_nom=100.0)
    n.add("Link", "inverter", bus0="batt", bus1="ac", p_nom=10.0, p_min_pu=-1.0)
    n.links_t.p0 = pd.DataFrame({"inverter": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[20, 0] = 5.0
    c = classify(n)
    assert c["unattributed_links"] == [] and c["unattributed_stores"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_battery_store_on_the_site_bus_is_not_refused():
    n = _dispatched()
    n.add("Store", "cells", bus="ac", carrier="li-ion", e_nom=100.0)
    n.stores_t.p = pd.DataFrame({"cells": 0.0}, index=n.snapshots)
    n.stores_t.p.iloc[20, 0] = 5.0
    c = classify(n)
    assert c["unattributed_links"] == [] and c["unattributed_stores"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)
    assert not any("WARNING" in l for l in _with_row(_site_battery(_network())))


def _site_battery(n):
    n.add("Store", "cells", bus="ac", carrier="battery", e_nom=100.0)
    return n


# ── N3: a fuel StorageUnit fails closed like a fuel Store ────────────────


def test_a_diesel_storage_unit_on_the_site_bus_fails_closed():
    n = _dispatched()
    n.add("StorageUnit", "dieselsu", bus="ac", carrier="diesel", p_nom=10.0)
    n.storage_units_t.p["dieselsu"] = 0.0
    n.storage_units_t.p.iloc[7, n.storage_units_t.p.columns.get_loc("dieselsu")] = 10.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("diesel")] -= 10.0
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "dieselsu" in kpi["reason"], kpi
    log = _with_row(_network().copy())
    assert not any("WARNING" in l for l in log), log
    n2 = _network()
    n2.add("StorageUnit", "dieselsu", bus="ac", carrier="diesel", p_nom=10.0)
    assert any("WARNING" in l and "dieselsu" in l for l in _with_row(n2))


def test_a_diesel_storage_unit_feeding_a_genset_link_fails_closed():
    n = _dispatched()
    n.add("Bus", "tankbus", carrier="diesel")
    n.add("StorageUnit", "tank_su", bus="tankbus", carrier="diesel", p_nom=25.0)
    n.add("Link", "genset_s", bus0="tankbus", bus1="ac", p_nom=25.0, efficiency=0.4)
    n.links_t.p0 = pd.DataFrame({"genset_s": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[7, 0] = 15.0
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "genset_s" in kpi["reason"], kpi


@pytest.mark.parametrize("bus", ["ac", "dcbus"])
def test_a_battery_storage_unit_is_not_refused(bus):
    n = _dispatched()
    if bus != "ac":
        n.add("Bus", bus)
        n.add("Link", "pcs", bus0=bus, bus1="ac", p_nom=10.0, p_min_pu=-1.0)
    n.add("StorageUnit", "bess2", bus=bus, carrier="Li-ion", p_nom=10.0)
    c = classify(n)
    assert c["unattributed_stores"] == [] and c["unattributed_links"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


# ── GK2 B1: every left-hand term of the row carries the weighting ────────


def _row_coeffs(n, name) -> dict[tuple[str, str], set[float]]:
    m = n.model
    con = m.constraints[name]
    labels = np.ravel(con.vars.values)
    coeffs = np.ravel(con.coeffs.values)
    out: dict[tuple[str, str], set[float]] = {}
    for lab, co in zip(labels, coeffs):
        if lab < 0:
            continue
        var, coord = m.variables.get_label_position(int(lab))
        out.setdefault((var, str(coord["name"])), set()).add(round(float(co), 6))
    return out


def test_each_row_term_carries_the_generator_weighting():
    n = _network()
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "supply", bus="grid", carrier="grid", p_nom=50.0)
    n.add("Link", "poc", bus0="grid", bus1="ac", p_nom=50.0, efficiency=0.98)
    n.add("Generator", "__voll_site", bus="ac", carrier="load", p_nom=1e3)
    n.snapshot_weightings.loc[:, "generators"] = 2.0
    assert classify(n)["slack_generators"] == ["__voll_site"]
    _with_row(n, f=0.5)
    co = _row_coeffs(n, row_name(None))
    assert co[("Generator-p", "diesel")] == {2.0}
    assert co[("Link-p", "poc")] == {round(2.0 * 0.98, 6)}
    assert co[("Generator-p", "__voll_site")] == {1.0}  # 2 × (1 − 0.5)
    assert _rhs(n, row_name(None)) == pytest.approx(0.5 * 2.0 * 240.0)


# ── GK2 B2: the KPI reads the time-varying efficiency ────────────────────


def test_the_kpi_counts_a_source_link_at_its_time_varying_efficiency():
    n = _dispatched()
    n.add("Bus", "fuel", carrier="diesel")
    n.add("Generator", "tank", bus="fuel", carrier="diesel", p_nom=100.0)
    n.add(
        "Link",
        "genset2",
        bus0="fuel",
        bus1="ac",
        p_nom=25.0,
        efficiency=pd.Series(0.4, index=n.snapshots),
    )
    n.links.loc["genset2", "efficiency"] = 0.9  # static: must not be read
    n.links_t.p0 = pd.DataFrame({"genset2": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[7, 0] = 15.0  # 6 MWh at η(t) = 0.4
    n.generators_t.p["tank"] = 0.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("tank")] = 15.0
    n.generators_t.p.iloc[7, n.generators_t.p.columns.get_loc("diesel")] -= 6.0
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0), kpi


# ── GK2 B3: an inactive Load is not served ───────────────────────────────


def _with_inactive_load(n):
    n.add("Load", "mothballed", bus="ac", p_set=30.0, active=False)
    return n


def test_an_inactive_load_is_not_in_the_kpi():
    n = _with_inactive_load(_dispatched())
    n.loads_t.p["mothballed"] = 30.0
    assert classify(n)["loads"] == ["site"]
    kpi = renewable_fraction(n)
    assert kpi["served_mwh"] == pytest.approx(240.0), kpi
    assert kpi["fraction"] == pytest.approx(0.625), kpi


def test_an_inactive_load_is_not_in_the_row():
    n = _with_inactive_load(_network())
    _with_row(n, f=0.5)
    assert _rhs(n, row_name(None)) == pytest.approx(0.5 * 240.0)


# ── GK F2/F3 (R9, R4): the hint and the row read the scaled load ─────────


def test_the_infeasibility_hint_names_the_scaled_need():
    n = _two_period()
    n.generators.loc["pv", "p_nom_max"] = 12.0
    status, condition, log = _solve(
        n,
        min_renewable_fraction=0.6,
        multi_investment_periods=True,
        investment_periods=[2030, 2035],
        load_scalers={"2035": 1.5},
    )
    assert status != "ok" and "infeasible" in str(condition).lower(), log
    hints = [l for l in log if l.startswith("[INFEASIBLE]") and "renewable" in l]
    h2035 = [l for l in hints if " in 2035" in l]
    assert h2035 and "needs 216.0 MWh" in h2035[0], hints
    assert any(" in 2030" in l and "needs 144.0 MWh" in l for l in hints), hints


def test_a_solve_with_the_target_off_clears_the_previous_solves_need():
    """F2′: the stash of the need the rows were built on is another solve's
    after a solve with the target off; the hint must not read it."""
    n = _network()
    _with_row(n, f=0.5)  # first solve: the stash holds 0.5 × 24 × LOAD_MW
    assert getattr(n, _BUILT)["demand"], getattr(n, _BUILT)
    n.loads.loc["site", "p_set"] = 2 * LOAD_MW
    off = _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=None)
    )
    assert off is None  # second solve, target off: the LP is untouched
    assert getattr(n, _BUILT, None) is None
    assert infeasibility_lines(n, SolverConfig(min_renewable_fraction=None)) == []
    # Read with the old target, the hint uses the network's load, not the
    # stale need of the first solve.
    lines = infeasibility_lines(n, SolverConfig(min_renewable_fraction=0.5))
    assert lines and f"needs {0.5 * 2 * LOAD_MW * HOURS:,.1f} MWh" in lines[0], lines


def test_the_row_uses_the_load_scaled_by_carrier():
    n = _two_period()
    status, _, log = _solve(
        n,
        min_renewable_fraction=0.6,
        multi_investment_periods=True,
        investment_periods=[2030, 2035],
        load_scalers_by_carrier={"electrical": {"2035": 1.5}},
    )
    assert status == "ok", log
    rows = [l for l in log if l.startswith("[RENEWABLE]")]
    assert any(
        row_name(2030) in l and "≤ 96.0 MWh of 240.0 MWh electrical load" in l
        for l in rows
    ), rows
    assert any(
        row_name(2035) in l and "≤ 144.0 MWh of 360.0 MWh electrical load" in l
        for l in rows
    ), rows
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.6, abs=1e-6)


# ── GK F4 (R7): project load and bundle import drop an invalid target ────

_BAD_STORED = [1.5, float("nan"), float("inf"), -0.1, "x"]


def _stored(v) -> str:
    # json.dumps writes NaN / Infinity, as a foreign solver_config.json may.
    return json.dumps({"min_renewable_fraction": v})


@pytest.mark.parametrize("bad", _BAD_STORED)
def test_the_loader_drops_an_invalid_target(bad):
    from routers.projects import _solver_config_from_dict

    cfg = _solver_config_from_dict(json.loads(_stored(bad)))
    assert cfg.min_renewable_fraction is None
    assert _cfg_sha(cfg) == MASTER_DEFAULT_CONFIG_SHA


@pytest.mark.parametrize("bad", [1.5, float("nan")])
def test_loading_a_project_with_an_invalid_target_drops_and_names_it(
    client, api_project, project_storage_dir, bad
):
    name = api_project("rf-load")
    (project_storage_dir(name) / "solver_config.json").write_text(_stored(bad))
    r = client.get(f"/api/projects/{name}")
    assert r.status_code == 200, r.text[:300]
    dropped = r.json()["dropped_goal"]
    assert [d["field"] for d in dropped] == ["min_renewable_fraction"], dropped
    live = client.get("/api/simulation/solver_config").json()
    assert live["min_renewable_fraction"] is None


@pytest.mark.parametrize("bad", [1.5, float("nan")])
def test_a_bundle_with_an_invalid_target_imports_and_names_the_drop(
    client, api_project, project_storage_dir, bad
):
    import io
    import zipfile

    nc = (project_storage_dir(api_project("rf-src")) / "network.nc").read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("network.nc", nc)
        zf.writestr("solver_config.json", _stored(bad))
        zf.writestr("metadata.json", json.dumps({"name": "rf-import"}))
    r = client.post(
        "/api/projects/import_bundle",
        params={"name": "rf-import"},
        files={"file": ("g.zip", buf.getvalue(), "application/zip")},
    )
    assert r.status_code in (200, 201), r.text[:300]
    dropped = r.json()["dropped_goal"]
    assert [d["field"] for d in dropped] == ["min_renewable_fraction"], dropped
    live = client.get("/api/simulation/solver_config").json()
    assert live["min_renewable_fraction"] is None


def test_a_valid_stored_target_loads_unchanged():
    from routers.projects import _solver_config_from_dict

    assert (
        _solver_config_from_dict({"min_renewable_fraction": 0.6}).min_renewable_fraction
        == 0.6
    )
    assert (
        _solver_config_from_dict({"min_renewable_fraction": 0}).min_renewable_fraction
        == 0
    )


@pytest.mark.parametrize("off", [float("nan"), float("inf")])
def test_a_non_finite_target_is_off_in_the_fingerprint(off):
    assert (
        _cfg_sha(SolverConfig(min_renewable_fraction=off)) == MASTER_DEFAULT_CONFIG_SHA
    )


# ── RENFRAC-ALL-1 / R14: a share of all electricity used on site ─────────


def _site_with_conversion() -> pypsa.Network:
    """A 2 MW AC load, PV and a grid import on the site bus, an electrolyser
    into an H2 offtake and a heat pump into a heat load (no path back)."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "heat", carrier="heat")
    n.add("Load", "site", bus="ac", p_set=2.0)
    n.add("Load", "offtake", bus="h2", p_set=4.2)
    n.add("Load", "space", bus="heat", p_set=6.0)
    n.add("Generator", "pv", bus="ac", carrier="solar", p_nom=20.0)
    n.add("Generator", "grid", bus="ac", carrier="grid", p_nom=20.0, marginal_cost=50.0)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0, efficiency=0.7)
    n.add("Link", "heat_pump", bus0="ac", bus1="heat", p_nom=5.0, efficiency=3.0)
    return n


def _dispatch_conversion(n):
    """6 MW to the electrolyser, 2 MW to the heat pump, 2 MW of load: 10 MW
    used, half PV and half grid (f = 0.5 by hand)."""
    sns = n.snapshots
    n.loads_t.p = pd.DataFrame({"site": 2.0, "offtake": 4.2, "space": 6.0}, index=sns)
    n.generators_t.p = pd.DataFrame({"pv": 5.0, "grid": 5.0}, index=sns)
    n.links_t.p0 = pd.DataFrame({"electrolyser": 6.0, "heat_pump": 2.0}, index=sns)
    return n


def test_conversion_links_are_classified_as_use():
    c = classify(_site_with_conversion())
    assert c["conversion_links"] == ["electrolyser", "heat_pump"]
    assert c["storage_links"] == [] and c["net_clusters"] == []


def test_the_kpi_counts_what_converters_draw_as_used():
    kpi = renewable_fraction(_dispatch_conversion(_site_with_conversion()))
    assert kpi["served_mwh"] == pytest.approx(240.0), kpi  # 48 load + 192 drawn
    assert kpi["conversion_mwh"] == pytest.approx(192.0), kpi
    assert kpi["nonrenewable_mwh"] == pytest.approx(120.0), kpi
    assert kpi["fraction"] == pytest.approx(0.5), kpi
    assert kpi["note"], kpi


def test_the_row_puts_the_conversion_draw_on_the_left():
    n = _site_with_conversion()
    _with_row(n, f=0.6)
    co = _row_coeffs(n, row_name(None))
    assert co[("Link-p", "electrolyser")] == {-0.4}
    assert co[("Link-p", "heat_pump")] == {-0.4}
    assert co[("Generator-p", "grid")] == {1.0}
    assert _rhs(n, row_name(None)) == pytest.approx(0.4 * 48.0)


def test_the_draw_term_carries_the_generator_weighting():
    n = _site_with_conversion()
    n.snapshot_weightings.loc[:, "generators"] = 2.0
    _with_row(n, f=0.6)
    co = _row_coeffs(n, row_name(None))
    assert co[("Link-p", "electrolyser")] == {-0.8}
    n = _dispatch_conversion(_site_with_conversion())
    n.snapshot_weightings.loc[:, "generators"] = 2.0
    assert renewable_fraction(n)["conversion_mwh"] == pytest.approx(384.0)


def test_an_inactive_converter_is_not_counted():
    n = _site_with_conversion()
    n.links.loc["heat_pump", "active"] = False
    assert classify(n)["conversion_links"] == ["electrolyser"]
    n = _dispatch_conversion(n)
    assert renewable_fraction(n)["conversion_mwh"] == pytest.approx(144.0)
    _with_row(_site_with_conversion(), f=0.6)  # builds with both


def test_a_second_electrical_input_counts_its_draw():
    """A DAC-like Link: bus0 heat, bus1 CO2, electricity drawn on bus2."""
    n = _dispatch_conversion(_site_with_conversion())
    n.add("Bus", "co2", carrier="co2")
    n.add("Load", "co2_sink", bus="co2", p_set=0.0)
    n.add(
        "Link", "dac", bus0="heat", bus1="co2", bus2="ac", efficiency2=-0.5, p_nom=4.0
    )
    assert classify(n)["conversion_inputs"]["dac"] == [2]
    n.links_t.p0["dac"] = 0.0
    n.links_t.p0.iloc[3, n.links_t.p0.columns.get_loc("dac")] = 4.0  # 2 MWh drawn
    kpi = renewable_fraction(n)
    assert kpi["conversion_mwh"] == pytest.approx(194.0), kpi
    m = _site_with_conversion()
    m.add("Bus", "co2", carrier="co2")
    m.add(
        "Link", "dac", bus0="heat", bus1="co2", bus2="ac", efficiency2=-0.5, p_nom=4.0
    )
    _with_row(m, f=0.6)
    assert _row_coeffs(m, row_name(None))[("Link-p", "dac")] == {-0.2}  # −0.4 × 0.5


def test_a_battery_charger_is_not_use():
    n = _dispatched()
    n.add("Bus", "batt", carrier="battery")
    n.add("Store", "cells", bus="batt", carrier="battery", e_nom=100.0)
    n.add("Link", "charger", bus0="ac", bus1="batt", p_nom=10.0, efficiency=0.95)
    n.add("Link", "discharger", bus0="batt", bus1="ac", p_nom=10.0, efficiency=0.95)
    n.add("Bus", "batt2")
    n.add("Bus", "cellbus2", carrier="battery")
    n.add("Store", "cells2", bus="cellbus2", carrier="battery", e_nom=100.0)
    n.add("Link", "bidir", bus0="ac", bus1="cellbus2", p_nom=10.0, p_min_pu=-1.0)
    c = classify(n)
    assert c["conversion_links"] == [] and c["net_clusters"] == []
    assert set(c["storage_links"]) == {"charger", "bidir"}
    n.links_t.p0 = pd.DataFrame(
        {"charger": 5.0, "discharger": 0.0, "bidir": 3.0}, index=n.snapshots
    )
    assert renewable_fraction(n)["served_mwh"] == pytest.approx(240.0)


def test_an_h2_storage_loop_is_not_use():
    n = _dispatched()
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "h2tank", bus="h2", carrier="H2", e_nom=200.0)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0, efficiency=0.7)
    n.add("Link", "fuel cell", bus0="h2", bus1="ac", p_nom=5.0, efficiency=0.5)
    c = classify(n)
    assert c["conversion_links"] == [] and c["storage_links"] == ["electrolyser"]
    n.links_t.p0 = pd.DataFrame(
        {"electrolyser": 4.0, "fuel cell": 0.0}, index=n.snapshots
    )
    kpi = renewable_fraction(n)
    assert kpi["served_mwh"] == pytest.approx(240.0) and kpi[
        "fraction"
    ] == pytest.approx(0.625)


def _net_h2(n):
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "h2tank", bus="h2", carrier="H2", e_nom=200.0)
    n.add("Load", "offtake", bus="h2", p_set=1.0)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0, efficiency=0.7)
    n.add("Link", "fuel cell", bus0="h2", bus1="ac", p_nom=5.0, efficiency=0.5)
    return n


def _net_dispatch(n, el=4.0, fc=2.0):
    """Electrolyser draws ``el`` MW; the fuel cell burns ``fc`` MW of H2 and returns η·fc = fc/2 MW."""
    n.links_t.p0 = pd.DataFrame(
        {"electrolyser": el, "fuel cell": fc}, index=n.snapshots
    )
    return n


CLUSTER = [{"buses": ["h2"], "links": ["electrolyser", "fuel cell"]}]


def test_an_h2_bus_with_an_offtake_and_a_fuel_cell_counts_its_net_draw():
    """homer-parity 06: a cluster with a sink and a path back is counted by its net draw, per period."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.loads_t.p["offtake"] = 1.0
    c = classify(n)
    assert "ambiguous_links" not in c and c["net_clusters"] == CLUSTER, c
    assert c["conversion_links"] == [] and c["storage_links"] == []
    kpi = renewable_fraction(n)
    net = (
        4.0 - 0.5 * 2.0
    ) * HOURS  # 72 MWh drawn from electricity, net of what the fuel cell returns
    served = LOAD_MW * HOURS + net  # 312 MWh
    assert kpi["reason"] is None, kpi
    assert kpi["served_mwh"] == pytest.approx(served)
    assert kpi["conversion_mwh"] == pytest.approx(net)
    assert kpi["fraction"] == pytest.approx((served - 90.0) / served)
    assert renewable_fraction_result(n, None, 0.5)["fraction"] == pytest.approx(
        kpi["fraction"]
    )
    log = _with_row(_net_h2(_network()))
    assert not any("WARNING" in l and "electrolyser" in l for l in log), log


def test_a_net_cluster_is_signed_hour_by_hour_inside_a_period():
    """GK B Q1 (a): the net is signed per snapshot and summed per period, the same linear number the row uses;
    hours where the fuel cell returns more than the electrolyser draws lower the period's net."""
    n = _net_h2(_dispatched())
    el = pd.Series([4.0] * 12 + [0.0] * 12, index=n.snapshots)
    fc = pd.Series([0.0] * 12 + [2.0] * 12, index=n.snapshots)
    n.links_t.p0 = pd.DataFrame({"electrolyser": el, "fuel cell": fc})
    kpi = renewable_fraction(n)
    assert kpi["reason"] is None, kpi
    assert kpi["conversion_mwh"] == pytest.approx(4.0 * 12 - 0.5 * 2.0 * 12)


def test_a_net_cluster_that_returns_more_than_it_draws_in_a_period_is_unknown():
    """GK B N2: a closed cluster cannot return more than it drew (N1), so a solved negative period net is
    unknown, never a lower served."""
    n = _net_dispatch(_net_h2(_dispatched()), el=1.0, fc=4.0)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "negative in period all" in kpi["reason"], kpi


def test_a_nan_in_a_net_cluster_link_is_unknown():
    n = _net_dispatch(_net_h2(_dispatched()))
    n.links_t.p0.iloc[3, 1] = float("nan")
    assert renewable_fraction(n)["fraction"] is None


def test_two_electrolysers_on_one_h2_bus_are_one_cluster():
    n = _net_h2(_dispatched())
    n.add("Link", "electrolyser 2", bus0="ac", bus1="h2", p_nom=10.0, efficiency=0.7)
    c = classify(n)
    assert c["net_clusters"] == [
        {"buses": ["h2"], "links": ["electrolyser", "electrolyser 2", "fuel cell"]}
    ], c
    n.links_t.p0 = pd.DataFrame(
        {"electrolyser": 4.0, "electrolyser 2": 1.0, "fuel cell": 2.0},
        index=n.snapshots,
    )
    assert renewable_fraction(n)["conversion_mwh"] == pytest.approx((5.0 - 1.0) * HOURS)


def test_a_reversible_bridge_link_is_signed_by_its_p0():
    n = _dispatched()
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "offtake", bus="h2", p_set=1.0)
    n.add(
        "Link",
        "h2 converter",
        bus0="ac",
        bus1="h2",
        p_nom=10.0,
        p_min_pu=-1.0,
        efficiency=1.0,
    )
    c = classify(n)
    assert c["net_clusters"] == [{"buses": ["h2"], "links": ["h2 converter"]}], c
    p0 = pd.Series([3.0] * 12 + [-1.0] * 12, index=n.snapshots)
    n.links_t.p0 = pd.DataFrame({"h2 converter": p0})
    assert renewable_fraction(n)["conversion_mwh"] == pytest.approx(3.0 * 12 - 1.0 * 12)


def _uneven(n):
    """#1411 B2: uneven snapshot weightings inside one period."""
    w = pd.Series([1.0, 2.0] * (HOURS // 2), index=n.snapshots)
    for col in n.snapshot_weightings.columns:
        n.snapshot_weightings[col] = w
    return n


def test_the_row_and_the_kpi_agree_on_a_net_cluster():
    """The row binds at the target, and the KPI of that dispatch reads the target: one net draw on both sides
    (GK B N3: exactly, on uneven weightings)."""
    free = _uneven(_net_h2(_network()))
    assert _solve(free)[0] == "ok"
    f_free = renewable_fraction(free)["fraction"]
    assert f_free is not None and f_free < 0.6, f_free
    n = _uneven(_net_h2(_network()))
    status, _, log = _solve(n, min_renewable_fraction=0.6)
    assert status == "ok", log
    c = classify(n)
    assert c["net_clusters"], c
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.6, abs=1e-6)


@pytest.mark.parametrize(
    "stock",
    [
        pytest.param(
            ("Store", {"e_nom": 50.0, "e_initial": 50.0}), id="store-e_initial"
        ),
        pytest.param(
            (
                "StorageUnit",
                {"p_nom": 5.0, "max_hours": 10.0, "state_of_charge_initial": 20.0},
            ),
            id="storage-unit-soc-initial",
        ),
    ],
)
def test_a_net_cluster_that_can_start_full_fails_closed(stock):
    """GK B N1: a stock that starts with energy the cluster never drew could be returned as electricity and
    netted against the draw (fail open). The cluster is open: KPI None with a reason, the row warns."""
    comp, kw = stock
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add(comp, "h2 cavern", bus="h2", carrier="H2", **kw)
    c = classify(n)
    assert c["net_clusters"] == [] and [o["links"] for o in c["open_clusters"]] == [
        ["electrolyser", "fuel cell"]
    ], c
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "h2 cavern" in kpi["reason"], kpi
    m = _net_h2(_network())
    m.add(comp, "h2 cavern", bus="h2", carrier="H2", **kw)
    log = _with_row(m)
    assert any("WARNING" in l and "electrolyser" in l for l in log), log


@pytest.mark.parametrize(
    "comp, kw",
    [
        pytest.param(
            "Store",
            {"e_nom": 50.0, "e_initial": 50.0, "e_cyclic": True},
            id="store-cyclic",
        ),
        pytest.param(
            "StorageUnit",
            {
                "p_nom": 5.0,
                "max_hours": 10.0,
                "state_of_charge_initial": 20.0,
                "cyclic_state_of_charge": True,
            },
            id="storage-unit-cyclic",
        ),
    ],
)
def test_a_cyclic_stock_keeps_the_cluster_closed(comp, kw):
    n = _net_h2(_dispatched())
    n.add(comp, "h2 cavern", bus="h2", carrier="H2", **kw)
    c = classify(n)
    assert c["open_clusters"] == [] and c["net_clusters"] == CLUSTER, c


@pytest.mark.parametrize(
    "kw, closed",
    [
        pytest.param({"e_cyclic": True}, False, id="cyclic-over-the-horizon"),
        pytest.param({"e_cyclic_per_period": True}, True, id="cyclic-per-period"),
        pytest.param({"e_initial": 0.0}, False, id="empty-once"),
        pytest.param(
            {"e_initial": 0.0, "e_initial_per_period": True},
            True,
            id="empty-each-period",
        ),
    ],
)
def test_on_a_multi_period_network_a_stock_must_be_per_period(kw, closed):
    """GK B N1: per period on a multi-period network, since each period is netted on its own."""
    n = _net_h2(_network())
    n.set_investment_periods([2030, 2035])
    n.stores.loc["h2tank", "e_cyclic_per_period"] = False
    n.stores.loc["h2tank", "e_initial_per_period"] = False
    for k, v in kw.items():
        n.stores.loc["h2tank", k] = v
    c = classify(n)
    assert (c["net_clusters"] == CLUSTER) is closed and (
        c["open_clusters"] == []
    ) is closed, c


def test_a_nan_efficiency_in_a_net_cluster_is_unknown_and_the_row_refuses_it():
    """GK B N4: η_k(t) is read per snapshot; NaN is unknown, never 0."""
    n = _net_dispatch(_net_h2(_dispatched()))
    eta = pd.Series(0.5, index=n.snapshots)
    eta.iloc[5] = float("nan")
    n.links_t.efficiency = pd.DataFrame({"fuel cell": eta})
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "efficiency" in kpi["reason"], kpi
    m = _net_h2(_network())
    m.links_t.efficiency = pd.DataFrame({"fuel cell": eta.values}, index=m.snapshots)
    log = _with_row(m)
    assert any("WARNING" in l and "fuel cell" in l for l in log), log


def test_a_time_varying_efficiency_is_read_per_snapshot():
    n = _net_dispatch(_net_h2(_dispatched()))
    eta = pd.Series([0.5] * 12 + [0.25] * 12, index=n.snapshots)
    n.links_t.efficiency = pd.DataFrame({"fuel cell": eta})
    kpi = renewable_fraction(n)
    assert kpi["conversion_mwh"] == pytest.approx(
        4.0 * HOURS - 2.0 * (0.5 * 12 + 0.25 * 12)
    )


def test_a_multi_port_link_counts_only_its_electrical_ports():
    """GK B N4: a 3-port fuel cell with heat on bus2 returns η1 only; a second electrical port adds its η."""
    n = _net_h2(_dispatched())
    n.add("Bus", "heat", carrier="heat")
    n.add("Bus", "ac2", carrier="AC")
    n.links.loc["fuel cell", "bus2"] = "heat"
    n.links.loc["fuel cell", "efficiency2"] = 0.3
    n.add(
        "Link",
        "chp cell",
        bus0="h2",
        bus1="ac",
        bus2="ac2",
        p_nom=5.0,
        efficiency=0.4,
        efficiency2=0.1,
    )
    n.links_t.p0 = pd.DataFrame(
        {"electrolyser": 4.0, "fuel cell": 2.0, "chp cell": 1.0}, index=n.snapshots
    )
    assert classify(n)["net_clusters"] == [
        {"buses": ["h2", "heat"], "links": ["chp cell", "electrolyser", "fuel cell"]}
    ]
    kpi = renewable_fraction(n)
    assert kpi["conversion_mwh"] == pytest.approx(
        (4.0 - 0.5 * 2.0 - 0.5 * 1.0) * HOURS
    ), kpi


def test_a_source_link_into_a_net_cluster_stays_gross_and_opens_the_cluster():
    """GK B N5 / Q2 (a): a source Link is counted gross on its electrical side, never netted. If it also
    delivers into the cluster (a gas CHP with an H2 port), the fuel cell could return that gas-made H2 as
    electricity, so the cluster is open (N1's premise) and fails closed when it runs."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add("Bus", "gas", carrier="gas")
    n.add("Carrier", "gas")
    n.add("Generator", "gas well", bus="gas", carrier="gas", p_nom=50.0)
    n.add(
        "Link",
        "chp",
        bus0="gas",
        bus1="ac",
        bus2="h2",
        p_nom=10.0,
        efficiency=0.4,
        efficiency2=0.2,
    )
    c = classify(n)
    assert c["source_links"] == ["chp"], c
    assert c["net_clusters"] == [] and all(
        "chp" not in o["links"] for o in c["open_clusters"]
    ), c
    assert "chp" in c["open_clusters"][0]["why"], c
    assert renewable_fraction(n)["fraction"] is None


def test_a_source_link_beside_a_net_cluster_is_gross_and_outside_the_net():
    """GK B N5: a source Link on the site bus that does not deliver into the cluster: gross, net unchanged."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add("Bus", "gas", carrier="gas")
    n.add("Carrier", "gas")
    n.add("Generator", "gas well", bus="gas", carrier="gas", p_nom=50.0)
    n.add("Link", "gt", bus0="gas", bus1="ac", p_nom=10.0, efficiency=0.4)
    n.links_t.p0["gt"] = 5.0
    c = classify(n)
    assert c["source_links"] == ["gt"] and c["net_clusters"] == CLUSTER, c
    kpi = renewable_fraction(n)
    assert kpi["conversion_mwh"] == pytest.approx((4.0 - 1.0) * HOURS)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0 + 0.4 * 5.0 * HOURS)


def test_a_conversion_link_touching_a_cluster_is_not_netted_too():
    """GK B N6 (review): a methanation Link drawing H2 from the cluster and electricity on a negative-efficiency
    port is a conversion Link; it is never also a cluster Link, so its draw is counted once."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add("Bus", "ch4", carrier="gas")
    n.add("Load", "gas offtake", bus="ch4", p_set=1.0)
    n.add(
        "Link",
        "methanation",
        bus0="h2",
        bus1="ch4",
        bus2="ac",
        p_nom=5.0,
        efficiency=0.8,
        efficiency2=-0.5,
    )
    c = classify(n)
    assert "methanation" in c["conversion_links"], c
    assert all(
        "methanation" not in x["links"] for x in c["net_clusters"] + c["open_clusters"]
    ), c


@pytest.mark.parametrize(
    "gen",
    [
        pytest.param({"carrier": "load_shedding", "p_nom": 5.0}, id="slack"),
        pytest.param({"carrier": "solar", "p_nom": 5.0}, id="renewable"),
    ],
)
def test_a_generator_injecting_into_a_cluster_opens_it(gen):
    """GK B N1 (review): the fuel cell could return what a Generator on the H2 bus injected."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add("Generator", "h2 gen", bus="h2", **gen)
    c = classify(n)
    assert c["net_clusters"] == [] and any(
        "h2 gen" in o["why"] for o in c["open_clusters"]
    ), c
    assert renewable_fraction(n)["fraction"] is None


def test_a_storage_unit_with_inflow_opens_the_cluster():
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add(
        "StorageUnit",
        "cavern",
        bus="h2",
        carrier="H2",
        p_nom=5.0,
        max_hours=10.0,
        cyclic_state_of_charge=True,
        inflow=3.0,
    )
    c = classify(n)
    assert c["net_clusters"] == [] and "inflow" in c["open_clusters"][0]["why"], c


def test_a_bridge_link_fed_from_a_fuel_bus_opens_the_cluster():
    """GK B N1 (review): an SMR with an electrical auxiliary port is a cluster Link, and it brings gas-made H2
    in; the cluster is open."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add("Bus", "gas", carrier="gas")
    n.add("Store", "gas tank", bus="gas", carrier="gas", e_nom=100.0, e_initial=100.0)
    n.add(
        "Link",
        "smr",
        bus0="gas",
        bus1="h2",
        bus2="ac",
        p_nom=5.0,
        efficiency=0.7,
        efficiency2=-0.05,
    )
    c = classify(n)
    assert c["net_clusters"] == [] and any(
        "smr" in o["why"] for o in c["open_clusters"]
    ), c


def test_a_link_touching_two_clusters_merges_them():
    """GK B N6 (review): two H2 buses each with an electrolyser, an offtake and a fuel cell, joined by a
    two-way pipe, are one cluster, never two with the pipe read as an opening."""
    n = _dispatched()
    for b in ("h2a", "h2b"):
        n.add("Bus", b, carrier="H2")
        n.add("Load", f"offtake {b}", bus=b, p_set=1.0)
        n.add("Link", f"el {b}", bus0="ac", bus1=b, p_nom=10.0, efficiency=0.7)
        n.add("Link", f"fc {b}", bus0=b, bus1="ac", p_nom=5.0, efficiency=0.5)
    n.add(
        "Link",
        "pipe",
        bus0="h2a",
        bus1="h2b",
        p_nom=10.0,
        p_min_pu=-1.0,
        efficiency=1.0,
    )
    c = classify(n)
    assert c["open_clusters"] == [], c
    assert c["net_clusters"] == [
        {"buses": ["h2a", "h2b"], "links": ["el h2a", "el h2b", "fc h2a", "fc h2b"]}
    ], c


def test_two_h2_buses_joined_by_a_pipe_are_one_cluster_with_each_link_once():
    """GK B N6: clusters sharing a bus merge; no Link is counted twice."""
    n = _dispatched()
    for b in ("h2a", "h2b"):
        n.add("Bus", b, carrier="H2")
    n.add("Load", "offtake", bus="h2b", p_set=1.0)
    n.add("Link", "el a", bus0="ac", bus1="h2a", p_nom=10.0, efficiency=0.7)
    n.add("Link", "el b", bus0="ac", bus1="h2b", p_nom=10.0, efficiency=0.7)
    n.add("Link", "pipe", bus0="h2a", bus1="h2b", p_nom=10.0, efficiency=1.0)
    n.add("Link", "fuel cell", bus0="h2b", bus1="ac", p_nom=5.0, efficiency=0.5)
    c = classify(n)
    assert c["net_clusters"] == [
        {"buses": ["h2a", "h2b"], "links": ["el a", "el b", "fuel cell"]}
    ], c
    n.links_t.p0 = pd.DataFrame(
        {"el a": 2.0, "el b": 1.0, "pipe": 1.4, "fuel cell": 2.0}, index=n.snapshots
    )
    assert renewable_fraction(n)["conversion_mwh"] == pytest.approx((3.0 - 1.0) * HOURS)


@pytest.mark.parametrize(
    "comp,kw",
    [
        pytest.param(
            "Store",
            {"carrier": "H2", "e_nom": 50.0, "e_initial": 50.0},
            id="full-store",
        ),
        pytest.param(
            "StorageUnit",
            {
                "carrier": "H2",
                "p_nom": 5.0,
                "max_hours": 10.0,
                "cyclic_state_of_charge": True,
                "inflow": 3.0,
            },
            id="inflow-su",
        ),
        pytest.param(
            "Generator", {"carrier": "solar", "p_nom": 5.0}, id="injecting-gen"
        ),
    ],
)
def test_an_inactive_component_on_a_cluster_bus_keeps_it_closed(comp, kw):
    """GK B N1 (mutant killer): only an active Store, StorageUnit or Generator can open a cluster."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add(comp, "idle", bus="h2", active=False, **kw)
    c = classify(n)
    assert c["open_clusters"] == [] and c["net_clusters"] == CLUSTER, c


def test_a_storage_unit_with_an_inflow_series_opens_the_cluster():
    """GK B N1 (mutant killer): an inflow in time, with a zero static inflow, opens it too."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add(
        "StorageUnit",
        "cavern",
        bus="h2",
        carrier="H2",
        p_nom=5.0,
        max_hours=10.0,
        cyclic_state_of_charge=True,
        inflow=pd.Series(0.0, index=n.snapshots),
    )
    assert classify(n)["open_clusters"] == [], classify(n)
    n.storage_units_t.inflow.iloc[3, 0] = 2.0
    c = classify(n)
    assert c["net_clusters"] == [] and "inflow" in c["open_clusters"][0]["why"], c


@pytest.mark.parametrize("p_min_pu,opens", [(-1.0, True), (0.0, False)])
def test_a_reversible_link_from_a_fuel_bus_opens_the_cluster(p_min_pu, opens):
    """GK B N1 (mutant killer): a genset burning gas with an H2 co-feed delivers into the cluster from the gas
    bus only when it can run backwards."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add("Bus", "gas", carrier="gas")
    n.add(
        "Link",
        "cofired",
        bus0="gas",
        bus1="ac",
        bus2="h2",
        p_nom=5.0,
        p_min_pu=p_min_pu,
        efficiency=0.4,
        efficiency2=-0.1,
    )
    c = classify(n)
    if opens:
        assert c["net_clusters"] == [] and "cofired" in c["open_clusters"][0]["why"], c
    else:
        assert c["open_clusters"] == [] and [x["buses"] for x in c["net_clusters"]] == [
            ["h2"]
        ], c


def test_three_clusters_joined_in_a_chain_by_two_input_links_merge_into_one():
    """GK B N6 (mutant killer): a fuel cell burning H2 from two buses touches both clusters without the walk
    reaching across it; the merge repeats until A–B and B–C are one cluster."""
    n = _dispatched()
    for b in ("h2a", "h2b", "h2c"):
        n.add("Bus", b, carrier="H2")
        n.add("Load", f"offtake {b}", bus=b, p_set=1.0)
        n.add("Link", f"el {b}", bus0="ac", bus1=b, p_nom=10.0, efficiency=0.7)
    n.add(
        "Link",
        "fc ab",
        bus0="h2a",
        bus1="ac",
        bus2="h2b",
        p_nom=5.0,
        efficiency=0.5,
        efficiency2=-0.5,
    )
    n.add(
        "Link",
        "fc bc",
        bus0="h2b",
        bus1="ac",
        bus2="h2c",
        p_nom=5.0,
        efficiency=0.5,
        efficiency2=-0.5,
    )
    c = classify(n)
    assert c["open_clusters"] == [], c
    assert c["net_clusters"] == [
        {
            "buses": ["h2a", "h2b", "h2c"],
            "links": ["el h2a", "el h2b", "el h2c", "fc ab", "fc bc"],
        }
    ], c


def test_a_net_cluster_alone_carries_the_note_and_the_hint():
    """homer-parity 06 (mutant killer): a net cluster without any conversion Link still names the conversion
    draw in the KPI note and the infeasibility hint."""
    n = _net_dispatch(_net_h2(_dispatched()))
    c = classify(n)
    assert c["conversion_links"] == [] and c["net_clusters"] == CLUSTER, c
    assert renewable_fraction(n)["note"] == CONVERSION_NOTE
    lines = infeasibility_lines(
        _net_h2(_network(pv_max=5.0)), SolverConfig(min_renewable_fraction=0.9)
    )
    assert len(lines) == 1 and "of what the conversion units draw" in lines[0], lines


def test_an_unrelated_cluster_stays_apart_while_a_joined_pair_merges():
    """GK B N6 (mutant killer): only a Link touching both clusters joins them; the merge keeps going past a
    cluster that joins nothing."""
    n = _dispatched()
    n.add("Bus", "h2a", carrier="H2")
    n.add("Load", "offtake h2a", bus="h2a", p_set=1.0)
    n.add("Link", "el h2a", bus0="ac", bus1="h2a", p_nom=10.0, efficiency=0.7)
    n.add("Link", "fc h2a", bus0="h2a", bus1="ac", p_nom=5.0, efficiency=0.5)
    for b in ("h2b", "h2c"):
        n.add("Bus", b, carrier="H2")
        n.add("Load", f"offtake {b}", bus=b, p_set=1.0)
        n.add("Link", f"el {b}", bus0="ac", bus1=b, p_nom=10.0, efficiency=0.7)
    n.add(
        "Link",
        "fc bc",
        bus0="h2b",
        bus1="ac",
        bus2="h2c",
        p_nom=5.0,
        efficiency=0.5,
        efficiency2=-0.5,
    )
    c = classify(n)
    assert c["open_clusters"] == [], c
    assert c["net_clusters"] == [
        {"buses": ["h2a"], "links": ["el h2a", "fc h2a"]},
        {"buses": ["h2b", "h2c"], "links": ["el h2b", "el h2c", "fc bc"]},
    ], c


def test_a_storage_unit_with_inflow_off_the_cluster_keeps_it_closed():
    """GK B N1 (mutant killer): a hydro unit with inflow on the site bus is no opening of the H2 cluster."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add(
        "StorageUnit",
        "hydro",
        bus="ac",
        carrier="hydro",
        p_nom=5.0,
        max_hours=10.0,
        cyclic_state_of_charge=True,
        inflow=3.0,
    )
    c = classify(n)
    assert c["open_clusters"] == [] and c["net_clusters"] == CLUSTER, c


def _alternating_net(n, el, fc):
    """Electrolyser ``el`` MW in even hours, fuel cell burning ``fc`` MW of H2 (returning fc/2) in odd ones."""
    even = pd.Series([1.0, 0.0] * (HOURS // 2), index=n.snapshots)
    n.links_t.p0 = pd.DataFrame(
        {"electrolyser": el * even, "fuel cell": fc * (1.0 - even)}
    )
    return n


def test_a_period_net_is_signed_on_the_snapshot_weightings():
    """GK B N2/N3 (mutant killer): +1 MW in the 2 h snapshots and −1.5 MW in the 1 h ones nets +6 MWh, though
    the unweighted sum is negative."""
    n = _alternating_net(_net_h2(_dispatched()), el=1.0, fc=3.0)
    w = pd.Series([2.0, 1.0] * (HOURS // 2), index=n.snapshots)
    for col in n.snapshot_weightings.columns:
        n.snapshot_weightings[col] = w
    kpi = renewable_fraction(n)
    assert kpi["reason"] is None, kpi
    assert kpi["conversion_mwh"] == pytest.approx(2.0 * 12 - 1.5 * 12)


def test_a_period_net_that_cancels_to_rounding_reads_a_value():
    """GK B N2 (mutant killer): the tolerance is relative to what the cluster drew, so a net of −6e-6 MWh on
    12 MWh drawn is rounding, not a cluster returning more than it drew."""
    n = _alternating_net(_net_h2(_dispatched()), el=1.0, fc=2.0 * (1.0 + 5e-7))
    kpi = renewable_fraction(n)
    assert kpi["reason"] is None, kpi


def test_conversion_links_alone_carry_the_hint():
    """R14 (mutant killer): a site with conversion Links and no net cluster names the conversion draw in the
    infeasibility hint."""
    n = _site_with_conversion()
    c = classify(n)
    assert c["conversion_links"] and c["net_clusters"] == [], c
    lines = infeasibility_lines(n, SolverConfig(min_renewable_fraction=0.9))
    assert lines and all("of what the conversion units draw" in l for l in lines), lines


@pytest.mark.parametrize(
    "comp,kw",
    [
        pytest.param(
            "Generator",
            {"carrier": "H2", "p_nom": 5.0, "sign": -1.0, "p_min_pu": -1.0},
            id="two-way-withdrawer",
        ),
        pytest.param("Load", {"p_set": -1.0}, id="negative-load"),
        pytest.param(
            "Store",
            {"carrier": "H2", "e_nom": 50.0, "e_min_pu": -1.0},
            id="store-below-zero",
        ),
    ],
)
def test_an_injector_on_a_cluster_bus_opens_it(comp, kw):
    """GK B F1: each of these can put carrier energy into the cluster it never drew from electricity, so the
    cluster fails closed rather than being netted."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add(comp, "injector", bus="h2", **kw)
    c = classify(n)
    assert c["net_clusters"] == [] and any(
        "injector" in o["why"] for o in c["open_clusters"]
    ), c
    assert renewable_fraction(n)["fraction"] is None


def test_a_one_way_withdrawer_and_a_positive_load_keep_the_cluster_closed():
    """GK B F1 (the other side): a sign −1 Generator that never runs negative and an ordinary Load only take."""
    n = _net_dispatch(_net_h2(_dispatched()))
    n.add("Generator", "sink", bus="h2", carrier="H2", p_nom=5.0, sign=-1.0)
    n.add("Load", "second offtake", bus="h2", p_set=0.5)
    c = classify(n)
    assert c["open_clusters"] == [] and c["net_clusters"] == CLUSTER, c


def test_a_refused_nan_efficiency_cluster_has_no_term_in_the_row():
    """GK B F2: the row leaves an unknown (NaN η) cluster's Links out, not only warns about them."""
    m = _net_h2(_network())
    eta = pd.Series(0.5, index=m.snapshots)
    eta.iloc[5] = float("nan")
    m.links_t.efficiency = pd.DataFrame({"fuel cell": eta})
    _with_row(m)
    co = _row_coeffs(m, row_name(None))
    assert not any(
        var == "Link-p" and name in ("electrolyser", "fuel cell") for var, name in co
    ), co


def test_a_reversible_bridge_running_backwards_in_an_open_cluster_reads_none():
    """GK B F3: an open cluster's Link counts as dispatched when p0 is negative too."""
    n = _dispatched()
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "offtake", bus="h2", p_set=1.0)
    n.add("Store", "full tank", bus="h2", carrier="H2", e_nom=100.0, e_initial=100.0)
    n.add(
        "Link",
        "h2 converter",
        bus0="ac",
        bus1="h2",
        p_nom=10.0,
        p_min_pu=-1.0,
        efficiency=1.0,
    )
    c = classify(n)
    assert c["net_clusters"] == [] and c["open_clusters"], c
    n.links_t.p0 = pd.DataFrame({"h2 converter": -1.0}, index=n.snapshots)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "cannot be attributed" in kpi["reason"], kpi


def _h2_with_negative_offtake(n, *, fuel_cell: bool, **offtake):
    """An electrolyser into an H2 bus whose offtake is a Generator that
    withdraws (``offtake`` sets sign or p_min_pu/p_max_pu), with or without a
    fuel cell back to electricity."""
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "offtake", bus="h2", carrier="H2", p_nom=5.0, **offtake)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0, efficiency=0.7)
    if fuel_cell:
        n.add("Link", "fuel cell", bus0="h2", bus1="ac", p_nom=5.0, efficiency=0.5)
    return n


_WITHDRAWS = [
    pytest.param({"sign": -1.0}, id="sign"),
    pytest.param({"p_min_pu": -1.0, "p_max_pu": 0.0}, id="p_min_pu"),
]


@pytest.mark.parametrize("offtake", _WITHDRAWS)
def test_a_negative_generator_offtake_with_a_fuel_cell_counts_its_net_draw(offtake):
    """R16: a Generator that withdraws is a sink, like an active Load; homer-parity 06 counts the net draw."""
    n = _h2_with_negative_offtake(_dispatched(), fuel_cell=True, **offtake)
    c = classify(n)
    assert c["net_clusters"] == CLUSTER, c
    assert c["conversion_links"] == [] and c["storage_links"] == []
    kpi = renewable_fraction(_net_dispatch(n))
    assert kpi["reason"] is None and kpi["conversion_mwh"] == pytest.approx(
        3.0 * HOURS
    ), kpi


def test_a_negative_generator_offtake_given_in_time_is_a_sink():
    n = _h2_with_negative_offtake(_network(), fuel_cell=True)
    n.generators_t.p_min_pu["offtake"] = -1.0
    n.generators_t.p_max_pu["offtake"] = 0.0
    assert classify(n)["net_clusters"] == CLUSTER


@pytest.mark.parametrize("offtake", _WITHDRAWS)
def test_a_negative_generator_offtake_without_a_fuel_cell_is_use(offtake):
    n = _h2_with_negative_offtake(_dispatched(), fuel_cell=False, **offtake)
    c = classify(n)
    assert c["conversion_links"] == ["electrolyser"], c
    assert c["net_clusters"] == [] and c["storage_links"] == []


@pytest.mark.parametrize(
    "gen",
    [
        pytest.param(
            {"name": "__voll_h2", "carrier": "load_shedding", "p_nom": 1e3},
            id="slack",
        ),
        pytest.param(
            {"name": "__voll_h2", "carrier": "load_shedding", "sign": -1.0},
            id="slack-withdrawing",
        ),
        pytest.param(
            {"name": "h2_import", "carrier": "H2", "p_nom": 5.0}, id="positive"
        ),
    ],
)
def test_a_slack_or_positive_generator_on_the_h2_bus_is_not_a_sink(gen):
    n = _dispatched()
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0, efficiency=0.7)
    n.add("Link", "fuel cell", bus0="h2", bus1="ac", p_nom=5.0, efficiency=0.5)
    gen = dict(gen)
    n.add("Generator", gen.pop("name"), bus="h2", **gen)
    c = classify(n)
    # Storage; or, with a positive non-renewable H2 Generator, the H2 bus is
    # a supply bus and the electrolyser exports into it. Never ambiguous.
    assert c["net_clusters"] == [], c


@pytest.mark.parametrize(
    "offtake, p",
    [
        pytest.param({"sign": -1.0}, 2.0, id="sign"),
        pytest.param({"p_min_pu": -1.0, "p_max_pu": 0.0}, -2.0, id="p_min_pu"),
    ],
)
def test_a_dispatched_negative_offtake_with_a_fuel_cell_is_a_net_cluster_not_unattributed(
    offtake, p
):
    """M12: the offtake withdraws (its dispatch column is set), so it is a
    sink, never a non-renewable source leaking through the fuel cell; homer-parity 06 counts the net draw."""
    n = _h2_with_negative_offtake(_dispatched(), fuel_cell=True, **offtake)
    n.generators_t.p["offtake"] = p
    n.links_t.p0 = pd.DataFrame(
        {"electrolyser": 4.0, "fuel cell": 0.0}, index=n.snapshots
    )
    assert classify(n)["unattributed_generators"] == []
    kpi = renewable_fraction(n)
    assert kpi["reason"] is None, kpi
    assert kpi["conversion_mwh"] == pytest.approx(4.0 * HOURS), kpi


def test_a_two_way_generator_on_the_h2_bus_is_not_a_sink():
    """M10: p_min_pu < 0 with p_max_pu > 0 supplies as well as withdraws, so
    it is not a sink (R16 needs p_max_pu ≤ 0 throughout): a non-renewable one
    makes the H2 bus a supply bus, the fuel cell its source Link and the
    electrolyser an export, never ambiguous."""
    n = _h2_with_negative_offtake(
        _network(), fuel_cell=True, p_min_pu=-1.0, p_max_pu=1.0
    )
    c = classify(n)
    assert c["net_clusters"] == [] and c["conversion_links"] == [], c
    assert c["source_links"] == ["fuel cell"], c


def test_a_withdrawing_lost_production_slack_on_the_h2_bus_is_not_a_sink():
    """M9: a ``__lost_`` Generator is a slack, never a sink, even when it
    withdraws: the electrolyser beside a fuel cell stays storage."""
    n = _h2_with_negative_offtake(_network(), fuel_cell=False)
    n.remove("Generator", "offtake")
    n.add("Generator", "__lost_h2", bus="h2", carrier="process", sign=-1.0, p_nom=5)
    n.add("Link", "fuel cell", bus0="h2", bus1="ac", p_nom=5.0, efficiency=0.5)
    c = classify(n)
    assert c["net_clusters"] == [], c
    assert c["storage_links"] == ["electrolyser"], c


# ── D1: a Generator withdrawing on an electrical bus is not supply ───────


def _ac_export(n, **withdraw):
    n.add("Generator", "export", bus="ac", carrier="grid", p_nom=10.0, **withdraw)
    return n


@pytest.mark.parametrize("withdraw", _WITHDRAWS)
def test_a_withdrawing_generator_on_the_site_bus_is_not_non_renewable_supply(
    withdraw,
):
    n = _ac_export(_dispatched(), **withdraw)
    assert "export" not in classify(n)["nonren_generators"]
    # All-renewable supply: PV carries the load and the export; no diesel.
    day = PV_PU > 0
    n.generators_t.p["diesel"] = 0.0
    n.generators_t.p["export"] = np.where(day, 10.0, 0.0) * (
        1.0 if "sign" in withdraw else -1.0
    )
    kpi = renewable_fraction(n)
    assert kpi["served_mwh"] == pytest.approx(240.0), kpi
    assert kpi["nonrenewable_mwh"] == pytest.approx(0.0), kpi
    assert kpi["fraction"] == pytest.approx(1.0), kpi


@pytest.mark.parametrize("withdraw", _WITHDRAWS)
def test_a_withdrawing_generator_on_the_site_bus_is_not_in_the_row(withdraw):
    n = _ac_export(_network(), **withdraw)
    _with_row(n)
    terms = _row_terms(n, row_name(None))
    assert terms == {("Generator-p", "diesel")}, terms


def test_a_two_way_grid_generator_counts_only_its_import_in_the_kpi():
    """GK B N1: a grid Generator that imports at night and exports by day
    counts only its import as non-renewable; the export is not served."""
    n = _bidirectional_grid(_dispatched())
    day = PV_PU > 0
    n.storage_units_t.p["bess"] = 0.0
    n.generators_t.p["diesel"] = 0.0
    n.generators_t.p["pv"] = np.where(day, 2 * LOAD_MW, 0.0)
    # Import the load at night (16 h, 160 MWh); export the PV surplus by day.
    n.generators_t.p["grid"] = np.where(day, -LOAD_MW, LOAD_MW)
    kpi = renewable_fraction(n)
    assert kpi["served_mwh"] == pytest.approx(240.0), kpi
    assert kpi["nonrenewable_mwh"] == pytest.approx(160.0), kpi
    assert kpi["fraction"] == pytest.approx(80.0 / 240.0), kpi


def _diesel_through_export(diesel_mw: float, export_mw: float):
    n = _ac_export(_dispatched(), sign=-1.0)
    n.storage_units_t.p["bess"] = 0.0
    n.generators_t.p["pv"] = 0.0
    n.generators_t.p["diesel"] = diesel_mw
    n.generators_t.p["export"] = export_mw
    return n


def test_diesel_exported_beyond_the_site_use_reads_none_not_negative():
    """GK B N2: non-renewable output counts as used on site; when it exceeds
    what was used, the KPI is None with a reason, never a negative number."""
    n = _diesel_through_export(LOAD_MW + 20.0, 20.0)
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(720.0), kpi
    assert kpi["served_mwh"] == pytest.approx(240.0), kpi
    assert kpi["fraction"] is None, kpi
    assert "exceeds the electricity used on site" in kpi["reason"], kpi
    assert kpi["per_period"][0]["fraction"] is None, kpi


@pytest.mark.parametrize("diesel_mw", [LOAD_MW, LOAD_MW - 0.1, 0.0])
def test_the_fraction_stays_within_0_and_1_up_to_the_bound(diesel_mw):
    n = _diesel_through_export(diesel_mw, 0.0)
    n.generators_t.p["pv"] = LOAD_MW - diesel_mw
    kpi = renewable_fraction(n)
    assert kpi["reason"] is None, kpi
    assert 0.0 <= kpi["fraction"] <= 1.0, kpi
    assert kpi["fraction"] == pytest.approx(1.0 - diesel_mw / LOAD_MW), kpi
    assert kpi["per_period"][0]["fraction"] == pytest.approx(kpi["fraction"])


def _two_way_sign_export(n):
    return _ac_export(n, sign=-1.0, p_min_pu=-1.0, p_max_pu=1.0)


def test_a_sign_negative_generator_that_can_inject_is_counted_gross():
    """GK B N3, GK A R1: sign < 0 with p_min_pu < 0 injects sign·p > 0 at
    p < 0; that injection counts gross as non-renewable supply."""
    n = _two_way_sign_export(_dispatched())
    c = classify(n)
    assert c["injecting_generators"] == ["export"], c
    assert "export" not in c["nonren_generators"] + c["unattributed_generators"]
    n.generators_t.p["export"] = np.where(PV_PU > 0, 0.0, -5.0)  # 16 h at night
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0 + 80.0), kpi
    assert kpi["fraction"] == pytest.approx((240.0 - 170.0) / 240.0), kpi


def test_a_sign_negative_two_way_generator_that_only_withdraws_reads_a_value():
    n = _two_way_sign_export(_dispatched())
    n.generators_t.p["export"] = np.where(PV_PU > 0, 5.0, 0.0)  # withdraws only
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_sign_negative_injecting_generator_missing_from_the_dispatch_is_none():
    n = _two_way_sign_export(_dispatched())
    assert renewable_fraction(n)["fraction"] is None


def test_the_row_counts_a_sign_negative_injection_gross():
    n = _two_way_sign_export(_network())
    log = _with_row(n)
    aux = f"{_AUX}-inject-Generator-p"
    assert (aux, "export") in _row_terms(n, row_name(None))
    assert ("Generator-p", "export") not in _row_terms(n, row_name(None))
    assert set(np.ravel(n.model.constraints[f"{aux}-def"].sign.values)) == {">="}
    assert not any("WARNING" in line and "export" in line for line in log), log


@pytest.mark.parametrize("series", [False, True], ids=["static", "time-series"])
def test_a_binding_row_holds_against_a_cheap_sign_negative_injection(series):
    """GK A R1: at w = 2, a cheap sign < 0 grid injection would carry the
    load; the row must count it and hold the target (drop the term and the
    fraction falls below it)."""
    n = _network()
    n.snapshot_weightings.loc[:, "generators"] = 2.0
    kw = {} if series else {"p_min_pu": -1.0}
    n.add(
        "Generator",
        "export",
        bus="ac",
        carrier="grid",
        p_nom=50.0,
        sign=-1.0,
        p_max_pu=0.0,
        marginal_cost=-1.0,  # cost = −1·p: 1 €/MWh injected at p < 0
        **kw,
    )
    if series:
        n.generators_t.p_min_pu["export"] = -1.0
    status, _, log = _solve(n, min_renewable_fraction=0.8)
    assert status == "ok", log
    assert float((-n.generators_t.p["export"]).clip(lower=0).sum()) > 1.0
    # GK A G2: the row binds, so the fraction sits on the target.
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.8, abs=1e-6)


def test_a_sign_minus_two_injection_counts_twice_its_p():
    """GK A G4: at sign = −2 and p = −5 the bus receives sign·p = 10 MW."""
    n = _ac_export(_dispatched(), sign=-2.0, p_min_pu=-1.0, p_max_pu=1.0)
    n.generators_t.p["export"] = np.where(PV_PU > 0, 0.0, -5.0)  # 16 h at night
    kpi = renewable_fraction(n)
    assert kpi["nonrenewable_mwh"] == pytest.approx(90.0 + 160.0), kpi


def test_the_row_weighs_a_sign_minus_two_injection_by_two():
    n = _ac_export(_network(), sign=-2.0, p_min_pu=-1.0, p_max_pu=1.0)
    _with_row(n)
    aux = f"{_AUX}-inject-Generator-p"
    m = n.model
    con = m.constraints[row_name(None)]
    labels = np.ravel(con.vars.values)
    coeffs = np.ravel(con.coeffs.values)
    inj = {int(lab) for lab in np.ravel(m.variables[aux].labels.values) if lab >= 0}
    diesel = {
        int(lab)
        for lab in np.ravel(m.variables["Generator-p"].sel(name="diesel").labels.values)
    }
    c_inj = {float(c) for lab, c in zip(labels, coeffs) if int(lab) in inj}
    c_diesel = {float(c) for lab, c in zip(labels, coeffs) if int(lab) in diesel}
    assert c_inj and c_diesel, (c_inj, c_diesel)
    assert {round(c, 9) for c in c_inj} == {round(2.0 * c, 9) for c in c_diesel}


def test_a_sign_negative_generator_that_cannot_inject_is_not_unattributed():
    n = _ac_export(_dispatched(), sign=-1.0)
    assert "export" not in classify(n)["unattributed_generators"]


def test_a_full_target_still_lets_renewables_export():
    """D1: at f = 1 the row is diesel ≤ 0; the export is not in it, so PV
    still sells its surplus and the fraction is 1."""
    n = _ac_export(_network(), sign=-1.0, marginal_cost=-50.0)
    status, _, log = _solve(n, min_renewable_fraction=1.0)
    assert status == "ok", log
    assert float(n.generators_t.p["export"].sum()) > 1.0
    assert float(n.generators_t.p["diesel"].sum()) == pytest.approx(0.0, abs=1e-6)
    assert renewable_fraction(n)["fraction"] == pytest.approx(1.0)


def test_a_reversible_converter_is_storage_or_a_net_cluster_never_use():
    """R14g: a Link that can run negative is its own path back, so a counted
    conversion Link always has p0 ≥ 0 and no gross auxiliary is needed."""
    n = _network()
    n.add("Bus", "heat", carrier="heat")
    n.add("Link", "hp", bus0="ac", bus1="heat", p_nom=5.0, p_min_pu=-1.0)
    assert classify(n)["storage_links"] == ["hp"]
    n.add("Load", "space", bus="heat", p_set=1.0)
    c = classify(n)
    assert (
        c["net_clusters"] == [{"buses": ["heat"], "links": ["hp"]}]
        and c["conversion_links"] == []
    )


def test_an_export_link_is_not_use():
    n = _network()
    n.add("Bus", "grid", carrier="AC")
    n.add("Link", "export_ac", bus0="ac", bus1="grid", p_nom=10.0)
    n.add("Bus", "market", carrier="grid")
    n.add("Generator", "market_supply", bus="market", carrier="grid", p_nom=50.0)
    n.add("Link", "import", bus0="market", bus1="ac", p_nom=10.0)
    n.add("Link", "export_mkt", bus0="ac", bus1="market", p_nom=10.0)
    n.add("Bus", "sold", carrier="export")
    n.add("Link", "export_sold", bus0="ac", bus1="sold", p_nom=10.0)
    c = classify(n)
    assert c["conversion_links"] == [] and c["net_clusters"] == []


def test_a_renewable_electrolyser_lets_more_diesel_serve_the_load():
    """R14d: the draw relaxes the row, so with an electrolyser (fed by PV,
    serving an H2 offtake) the LP may run more diesel for the AC load."""

    def diesel_mwh(with_electrolyser: bool) -> float:
        n = _network()
        if with_electrolyser:
            n.add("Bus", "h2", carrier="H2")
            n.add(
                "Load",
                "offtake",
                bus="h2",
                p_set=pd.Series(PV_PU * 7.0, index=n.snapshots),
            )
            n.add(
                "Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0, efficiency=0.7
            )
        status, _, log = _solve(n, min_renewable_fraction=0.8)
        assert status == "ok", log
        return float(n.generators_t.p["diesel"].sum())

    assert diesel_mwh(True) > diesel_mwh(False) + 1.0


def test_dumping_renewables_into_an_unused_converter_buys_allowance():
    """R14j, documented and not guarded: PV run into an electrolyser whose H2
    only fills an unbounded Store raises the fraction at the same diesel."""
    n = _dispatched()
    before = renewable_fraction(n)["fraction"]
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "dump", bus="h2", carrier="H2", e_nom_extendable=True)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0)
    assert classify(n)["conversion_links"] == ["electrolyser"]
    n.links_t.p0 = pd.DataFrame({"electrolyser": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[10, 0] = 8.0  # 8 MWh more PV, dumped
    n.generators_t.p.iloc[10, n.generators_t.p.columns.get_loc("pv")] += 8.0
    kpi = renewable_fraction(n)
    assert kpi["fraction"] > before and kpi["note"], kpi


# ── gatekeeper: the row guard, effN(t), reversible links, the note ───────


def test_a_period_with_no_load_but_a_converter_gets_a_row():
    """A1: what a converter draws is served, so a period with no electrical
    Load but an active conversion Link still gets its row."""
    n = _site_with_conversion()
    n.loads.loc["site", "p_set"] = 0.0
    _with_row(n, f=0.6)
    assert row_name(None) in n.model.constraints
    assert _rhs(n, row_name(None)) == pytest.approx(0.0)
    co = _row_coeffs(n, row_name(None))
    assert co[("Link-p", "electrolyser")] == {-0.4}
    assert co[("Generator-p", "grid")] == {1.0}


def test_a_period_with_neither_load_nor_converter_gets_no_row():
    n = _site_with_conversion()
    n.loads["p_set"] = 0.0  # the H2 and heat loads too: nothing feeds them
    n.links.loc[["electrolyser", "heat_pump"], "active"] = False
    log = _with_row(n, f=0.6)
    assert row_name(None) not in n.model.constraints
    assert any("period all has no electrical load" in l for l in log), log


def _dac_in_time(n):
    """A DAC-like Link drawing electricity on bus2 at −0.5 MW per MW of p0
    until 11:00 and −0.25 from 12:00 (static efficiency2 −0.5)."""
    n.add("Bus", "co2", carrier="co2")
    n.add(
        "Link", "dac", bus0="heat", bus1="co2", bus2="ac", efficiency2=-0.5, p_nom=4.0
    )
    n.links_t.efficiency2 = pd.DataFrame(
        {"dac": [-0.5 if h < 12 else -0.25 for h in range(HOURS)]}, index=n.snapshots
    )
    return n


def test_a_second_electrical_input_given_in_time_reaches_the_row():
    """A2: the row reads efficiencyN(t), snapshot by snapshot."""
    n = _dac_in_time(_site_with_conversion())
    _with_row(n, f=0.6)
    m = n.model
    con = m.constraints[row_name(None)]
    by_hour: dict[int, float] = {}
    for lab, co in zip(np.ravel(con.vars.values), np.ravel(con.coeffs.values)):
        if lab < 0:
            continue
        var, coord = m.variables.get_label_position(int(lab))
        if var == "Link-p" and str(coord["name"]) == "dac":
            by_hour[pd.Timestamp(coord["snapshot"]).hour] = round(float(co), 6)
    assert len(by_hour) == HOURS, by_hour
    assert {by_hour[h] for h in range(12)} == {-0.2}  # −0.4 × 0.5
    assert {by_hour[h] for h in range(12, HOURS)} == {-0.1}  # −0.4 × 0.25


def test_a_second_electrical_input_given_in_time_reaches_the_kpi():
    n = _dac_in_time(_dispatch_conversion(_site_with_conversion()))
    n.add("Load", "co2_sink", bus="co2", p_set=0.0)
    n.links_t.p0["dac"] = 0.0
    col = n.links_t.p0.columns.get_loc("dac")
    n.links_t.p0.iloc[3, col] = 4.0  # 2 MWh drawn at −0.5
    n.links_t.p0.iloc[15, col] = 4.0  # 1 MWh drawn at −0.25
    kpi = renewable_fraction(n)
    assert kpi["conversion_mwh"] == pytest.approx(195.0), kpi


def _reversible_electrolyser(n):
    """A3: a storage-classified electrolyser that can run backwards (a
    reversible cell) between the site and an H2 bus; it runs as a fuel cell
    at 20:00."""
    n.add("Bus", "h2", carrier="H2")
    n.add(
        "Link",
        "electrolyser",
        bus0="ac",
        bus1="h2",
        p_nom=10.0,
        efficiency=0.7,
        p_min_pu=-1.0,
    )
    n.links_t.p0 = pd.DataFrame({"electrolyser": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[20, 0] = -5.0
    return n


def _assert_fails_closed(n, name):
    assert classify(n)["storage_links"] == ["electrolyser"]
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None, kpi
    assert name in kpi["reason"] and "does not count" in kpi["reason"], kpi


@pytest.mark.parametrize("carrier", ["gas", "grey H2"])
def test_a_grey_h2_generator_behind_a_reversible_electrolyser_fails_closed(carrier):
    n = _reversible_electrolyser(_dispatched())
    n.add("Generator", "grey", bus="h2", carrier=carrier, p_nom=10.0)
    n.generators_t.p["grey"] = 0.0
    n.generators_t.p.iloc[20, n.generators_t.p.columns.get_loc("grey")] = 7.0
    assert classify(n)["unattributed_generators"] == ["grey"]
    _assert_fails_closed(n, "grey")
    m = _reversible_electrolyser(_network())
    m.add("Generator", "grey", bus="h2", carrier=carrier, p_nom=10.0)
    log = _with_row(m)
    assert any("WARNING" in l and "grey" in l for l in log), log


def test_gas_through_an_smr_behind_a_reversible_electrolyser_fails_closed():
    n = _reversible_electrolyser(_dispatched())
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "gas_supply", bus="gas", carrier="gas", p_nom=20.0)
    n.add("Link", "smr", bus0="gas", bus1="h2", p_nom=10.0, efficiency=0.75)
    n.generators_t.p["gas_supply"] = 0.0
    n.generators_t.p.iloc[20, n.generators_t.p.columns.get_loc("gas_supply")] = 9.0
    assert classify(n)["unattributed_generators"] == ["gas_supply"]
    _assert_fails_closed(n, "gas_supply")


def test_a_grey_h2_store_behind_a_reversible_electrolyser_fails_closed():
    n = _reversible_electrolyser(_dispatched())
    n.add("Store", "grey_tank", bus="h2", carrier="grey H2", e_nom=100.0)
    n.stores_t.p = pd.DataFrame({"grey_tank": 0.0}, index=n.snapshots)
    n.stores_t.p.iloc[20, 0] = 7.0
    assert classify(n)["unattributed_stores"] == ["grey_tank"]
    _assert_fails_closed(n, "grey_tank")
    m = _reversible_electrolyser(_network())
    m.add("Store", "grey_tank", bus="h2", carrier="grey H2", e_nom=100.0)
    log = _with_row(m)
    assert any("WARNING" in l and "grey_tank" in l for l in log), log


def test_a_grey_h2_generator_behind_a_time_varying_reversible_link_fails_closed():
    """A3: a Link whose static p_min_pu is 0 but whose series dips below 0
    at one snapshot can still run backward, so grey H2 behind it leaks."""
    n = _reversible_electrolyser(_dispatched())
    n.links.loc["electrolyser", "p_min_pu"] = 0.0
    n.links_t.p_min_pu = pd.DataFrame({"electrolyser": 0.0}, index=n.snapshots)
    n.links_t.p_min_pu.iloc[20, 0] = -1.0
    n.add("Generator", "grey", bus="h2", carrier="gas", p_nom=10.0)
    n.generators_t.p["grey"] = 0.0
    n.generators_t.p.iloc[20, n.generators_t.p.columns.get_loc("grey")] = 7.0
    assert renewable_fraction(n)["fraction"] is None


class _Timeout(Exception):
    pass


def _alarm(_signum, _frame):
    raise _Timeout("the leak walk did not terminate")


def test_a_link_cycle_behind_a_grey_source_terminates_and_fails_closed():
    """A Link cycle (g → h2b → g) beside the leaking path (g → mid, then
    backward through a reversible Link into the site) must not loop the
    walk forever; it ends and fails closed."""
    n = _dispatched()
    n.add("Bus", "g", carrier="gas")
    n.add("Bus", "mid", carrier="H2")
    n.add("Bus", "h2b", carrier="H2")
    n.add("Link", "cell", bus0="ac", bus1="mid", p_nom=10.0, p_min_pu=-1.0)
    n.add("Link", "g_mid", bus0="g", bus1="mid", p_nom=10.0)
    n.add("Link", "g_h2b", bus0="g", bus1="h2b", p_nom=10.0)
    n.add("Link", "h2b_g", bus0="h2b", bus1="g", p_nom=10.0)
    n.add("Generator", "grey", bus="g", carrier="gas", p_nom=10.0)
    n.generators_t.p["grey"] = 0.0
    n.generators_t.p.iloc[20, n.generators_t.p.columns.get_loc("grey")] = 7.0
    previous = signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(30)
    try:
        kpi = renewable_fraction(n)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    assert kpi["fraction"] is None, kpi


def test_a_battery_fed_only_by_electricity_is_not_refused():
    n = _dispatched()
    n.add("Bus", "batt", carrier="battery")
    n.add("Store", "cells", bus="batt", carrier="battery", e_nom=100.0)
    n.add("Link", "bidir", bus0="ac", bus1="batt", p_nom=10.0, p_min_pu=-1.0)
    n.stores_t.p = pd.DataFrame({"cells": 0.0}, index=n.snapshots)
    n.stores_t.p.iloc[20, 0] = 5.0
    n.links_t.p0 = pd.DataFrame({"bidir": 0.0}, index=n.snapshots)
    n.links_t.p0.iloc[20, 0] = -5.0
    c = classify(n)
    assert c["storage_links"] == ["bidir"]
    assert c["unattributed_generators"] == [] and c["unattributed_stores"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_reversible_h2_loop_without_a_non_renewable_source_is_not_refused():
    n = _reversible_electrolyser(_dispatched())
    n.add("Generator", "h2_pv", bus="h2", carrier="solar", p_nom=5.0)
    n.generators_t.p["h2_pv"] = 0.0
    c = classify(n)
    assert c["unattributed_generators"] == [] and c["unattributed_stores"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_the_conversion_note_names_both_loopholes():
    """A4: the payload discloses both accepted loopholes in plain words."""
    assert CONVERSION_NOTE == (
        "Electricity drawn by conversion units (electrolysers, heat pumps, …) "
        "counts as used on site, whatever its source and whether or not their "
        "output is used. So grid or diesel electricity drawn into a converter "
        "counts as served electricity, and renewable electricity run into a "
        "converter whose output nothing uses raises the renewable fraction."
    )
    kpi = renewable_fraction(_dispatch_conversion(_site_with_conversion()))
    assert kpi["note"] == CONVERSION_NOTE


def _templates():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
    import eh_templates as T

    return T


# What each GUI site template's classification must list (R14 per template).
TEMPLATE_CONVERSION = {
    "eh_h2_hub": {"ambiguous": {"electrolyser"}},
    "eh_h2_hub_staged": {"ambiguous": {"electrolyser"}},
}


@pytest.mark.parametrize(
    "tid",
    sorted(
        [
            "eh_datacenter",
            "eh_datacenter_staged",
            "eh_h2_hub",
            "eh_h2_hub_staged",
            "eh_microgrid",
            "eh_microgrid_staged",
            "eh_ammonia_staged",
            "eh_ipp_hybrid",
        ]
    ),
)
def test_each_site_template_classifies_its_conversion_links(tid):
    T = _templates()
    n = T.BUILDERS[tid]()
    c = classify(n)
    conv, amb = (
        set(c["conversion_links"]),
        {l for cl in c["net_clusters"] for l in cl["links"]},
    )
    if tid in ("eh_h2_hub", "eh_h2_hub_staged"):
        # Electrolyser into an H2 bus with both an offtake and a fuel cell: a net cluster (homer-parity 06).
        assert {l for l in n.links.index if l.startswith("electrolyser")} <= amb, c
        assert conv == set(), c
    elif tid == "eh_ammonia_staged":
        # No fuel cell: the electrolysers feed H2 into Haber-Bosch, which
        # also draws electricity; both are use.
        expected = {l for l in n.links.index if l.startswith("electrolyser")}
        assert expected and expected | {"haber_bosch"} <= conv, c
        assert amb == set(), c
    else:
        assert conv == set() and amb == set(), c


def test_the_concentrator_process_links_are_use():
    import sys
    from pathlib import Path

    T = _templates()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
    import eh_concentrator as C

    n = C.build_eh_concentrator_staged(T, years=C.YEARS[:1], time_base="week")
    c = classify(n)
    flag = n.links["eh_process"].astype(object).fillna(False)
    process = {l for l in n.links.index if flag[l] is True or flag[l] == 1}
    assert process and process <= set(c["conversion_links"]), c
    assert c["net_clusters"] == []


# ── R12: mutant survivors ────────────────────────────────────────────────


def test_a_conversion_draw_is_weighted_by_each_periods_years():
    """Pins `y * drawn`: the horizon conversion total applies period years."""
    n = _site_with_conversion()
    n.set_investment_periods([2030, 2035])
    n.investment_period_weightings.loc[:, "years"] = [5.0, 10.0]
    kpi = renewable_fraction(_dispatch_conversion(n))
    # 192 MWh drawn per period (8 MW × 24 h): 192 × 5 + 192 × 10.
    assert kpi["conversion_mwh"] == pytest.approx(2880.0), kpi
    assert kpi["served_mwh"] == pytest.approx(3600.0), kpi  # 240 × 15


def test_a_period_with_nothing_served_reads_none_and_the_horizon_a_value():
    """Pins `served > 0` in the per-period fraction: 0 served, 0 non-renewable
    is None for that period, not a division by zero."""
    n = _dispatched_two_period()
    n.loads_t.p.loc[2035, :] = 0.0
    n.generators_t.p.loc[2035, :] = 0.0
    kpi = renewable_fraction(n)
    by = {p["period"]: p for p in kpi["per_period"]}
    assert by[2035]["served_mwh"] == 0.0 and by[2035]["fraction"] is None, by
    # 2030 only: (240 − 90) / 240.
    assert kpi["fraction"] == pytest.approx(0.625), kpi


def test_an_idle_or_charging_fuel_store_behind_a_reversible_link_is_not_refused():
    """Pins `> 0` on the Store and StorageUnit dispatch of an unattributed
    stock: only a discharge fails closed."""
    n = _reversible_electrolyser(_dispatched())
    n.add("Store", "grey_tank", bus="h2", carrier="grey H2", e_nom=100.0)
    n.stores_t.p = pd.DataFrame({"grey_tank": 0.0}, index=n.snapshots)
    n.stores_t.p.iloc[3, 0] = -2.0  # charges at 03:00, never discharges
    assert classify(n)["unattributed_stores"] == ["grey_tank"]
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_an_idle_net_cluster_draws_nothing():
    """An idle net cluster adds nothing to served (homer-parity 06; was R15's `> 0` pin)."""
    n = _net_h2(_dispatched())
    n.links_t.p0 = pd.DataFrame(
        {"electrolyser": 0.0, "fuel cell": 0.0}, index=n.snapshots
    )
    assert classify(n)["net_clusters"] == CLUSTER
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_dispatch_of_exactly_the_counted_generators_reads_a_value():
    """Pins `<=` (subset, not proper subset): a dispatch whose columns are
    exactly the counted Generators is complete."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=LOAD_MW)
    n.add("Generator", "diesel", bus="ac", carrier="diesel", p_nom=LOAD_MW)
    n.loads_t.p = pd.DataFrame({"site": LOAD_MW}, index=n.snapshots)
    n.generators_t.p = pd.DataFrame({"diesel": LOAD_MW}, index=n.snapshots)
    kpi = renewable_fraction(n)
    assert kpi["reason"] is None and kpi["fraction"] == 0.0, kpi  # all diesel


def test_renewables_without_a_dispatch_read_as_not_solved():
    """Pins `gp.empty`: Generators with no dispatch at all are unsolved even
    when none of them is counted (a PV-only site), never a fraction of 1."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "site", bus="ac", p_set=LOAD_MW)
    n.add("Generator", "pv", bus="ac", carrier="solar", p_nom=20.0)
    n.loads_t.p = pd.DataFrame({"site": LOAD_MW}, index=n.snapshots)
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "not been solved" in kpi["reason"], kpi


def _commit_curtailment(n):
    from services.solver import dc_curtailment as dcc

    curt = pd.Series(0.0, index=n.snapshots)
    curt.iloc[:10] = 1.0  # 10 MWh curtailed
    dcc.commit(
        n,
        {
            dcc.META_KEY: {
                "p_t": curt,
                "capture_failed": False,
                "total_mwh": 10.0,
                "price_eur_per_mwh": 0.0,
                "share": 0.5,
                "max_duration_h": None,
            }
        },
    )
    return n


def test_committed_dc_curtailment_counts_without_a_capture():
    """Pins the committed-record branch (`n.meta`, `series is None`)."""
    n = _commit_curtailment(_with_cooling(_dispatched()))
    kpi = renewable_fraction_result(n, None, None)
    assert kpi["reason"] is None, kpi
    assert kpi["served_mwh"] == pytest.approx(278.0), kpi  # 288 − 10


def test_a_capture_with_an_empty_dc_curtailment_record_is_unavailable():
    """Pins `cap[META_KEY] or {}`: a None record reads as a failed capture."""
    kpi = renewable_fraction_result(
        _with_cooling(_dispatched()), {"dc_curtailment": None}, None
    )
    assert kpi["fraction"] is None and "curtailment" in kpi["reason"], kpi


def test_only_an_electrical_injection_by_a_non_renewable_counts():
    """Pins `g in nonren and gbus[g] in elec` for the injecting Generators: a
    renewable two-way export and a fuel one off the site are not counted."""
    n = _dispatched()
    n.add("Bus", "h2", carrier="H2")
    two_way = {"sign": -1.0, "p_min_pu": -1.0, "p_nom": 5.0}
    n.add("Generator", "pv_export", bus="ac", carrier="solar", **two_way)
    n.add("Generator", "h2_swap", bus="h2", carrier="H2", **two_way)
    assert classify(n)["injecting_generators"] == []


def test_a_store_whose_carrier_names_a_battery_is_storage():
    """Pins `'battery' in c`: "home battery" is not in the storage set but
    names one, so it is never a fuel stock on the site bus."""
    n = _dispatched()
    n.add("Store", "homebatt", bus="ac", carrier="home battery", e_nom=50.0)
    n.stores_t.p = pd.DataFrame({"homebatt": 0.0}, index=n.snapshots)
    n.stores_t.p.iloc[20, 0] = 5.0
    assert classify(n)["unattributed_stores"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_store_without_a_carrier_on_the_site_bus_is_not_a_fuel():
    """Pins `bus not in elec` for a Store without its own carrier."""
    n = _dispatched()
    n.add("Store", "plain", bus="ac", e_nom=50.0)
    n.stores_t.p = pd.DataFrame({"plain": 0.0}, index=n.snapshots)
    n.stores_t.p.iloc[20, 0] = 5.0
    assert classify(n)["unattributed_stores"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_store_with_a_none_carrier_reads_its_bus_carrier():
    """Pins `carriers.get(s) or ''`: a None carrier is no carrier, so the
    biogas bus decides (renewable), not the text "None"."""
    n = _store_genset(_dispatched(), "biogas", "")
    n.stores.loc["daytank", "carrier"] = None
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_running_fuel_cell_off_an_electrolysed_h2_store_is_not_refused():
    """Pins `bus0 in elec` (the H2 bus is fed from electricity) and
    `bus0 in fuel` (only a Link out of a fuel bus is unattributed)."""
    n = _dispatched()
    n.add("Bus", "h2", carrier="H2")
    n.add("Store", "h2tank", bus="h2", carrier="H2", e_nom=200.0)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0, efficiency=0.7)
    n.add("Link", "fuel cell", bus0="h2", bus1="ac", p_nom=5.0, efficiency=0.5)
    n.links_t.p0 = pd.DataFrame(
        {"electrolyser": 0.0, "fuel cell": 0.0}, index=n.snapshots
    )
    n.links_t.p0.iloc[20, 1] = 4.0
    assert classify(n)["unattributed_links"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_reversible_transfer_pump_between_fuel_tanks_does_not_hide_the_fuel():
    """Pins `any(b in elec …) and p_min_pu < 0`: only a reversible Link with
    an electrical output feeds its bus0 from electricity."""
    n = _store_genset(_dispatched(), "diesel", "diesel")
    n.add("Bus", "reserve", carrier="diesel")
    n.add("Link", "pump", bus0="tankbus", bus1="reserve", p_nom=5.0, p_min_pu=-1.0)
    assert classify(n)["unattributed_links"] == ["genset_s"]
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "genset_s" in kpi["reason"], kpi


def test_a_generator_held_at_zero_is_supply_not_a_withdrawal():
    """Pins `p_min_pu < 0` (strict) in R16: p_max_pu = p_min_pu = 0 is a
    stand-by unit, still non-renewable supply."""
    n = _dispatched()
    n.add("Generator", "standby", bus="ac", carrier="diesel", p_nom=5.0, p_max_pu=0.0)
    assert "standby" in classify(n)["nonren_generators"]


def test_an_electrolyser_into_an_h2_grid_is_export_not_use():
    """Pins `'grid' in c` in `_is_export_bus`."""
    n = _network()
    n.add("Bus", "h2net", carrier="H2 grid")
    n.add("Link", "electrolyser", bus0="ac", bus1="h2net", p_nom=10.0)
    c = classify(n)
    assert c["conversion_links"] == [] and c["storage_links"] == [], c


def test_an_unrelated_reversible_link_is_no_path_back():
    """Pins `cur in m_outs and m in reversible`: a battery's bidirectional
    Link elsewhere does not turn the electrolyser into storage."""
    n = _site_with_conversion()
    n.add("Bus", "batt", carrier="battery")
    n.add("Link", "bidir", bus0="ac", bus1="batt", p_nom=5.0, p_min_pu=-1.0)
    assert classify(n)["conversion_links"] == ["electrolyser", "heat_pump"]


def test_a_path_back_is_not_undone_by_a_later_counted_source_link():
    """Pins `back or m not in src_links`: electrolyser → H2 → fuel cell is a
    path back; a methanation → gas supply bus → genset (a counted source
    Link) found later does not clear it."""
    n = _network()
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "gas_supply", bus="gas", carrier="gas", p_nom=20.0)
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0)
    n.add("Link", "fuel cell", bus0="h2", bus1="ac", p_nom=5.0)
    n.add("Link", "methanation", bus0="h2", bus1="gas", p_nom=5.0)
    n.add("Link", "gas_genset", bus0="gas", bus1="ac", p_nom=5.0)
    c = classify(n)
    assert c["source_links"] == ["gas_genset"], c
    assert c["storage_links"] == ["electrolyser"] and c["conversion_links"] == [], c


def test_a_two_hop_path_back_makes_storage():
    """Pins `b not in seen`: the walk follows H2 → mid → fuel cell → site."""
    n = _network()
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "mid", carrier="H2")
    n.add("Link", "electrolyser", bus0="ac", bus1="h2", p_nom=10.0)
    n.add("Link", "pipe", bus0="h2", bus1="mid", p_nom=10.0)
    n.add("Link", "fuel cell", bus0="mid", bus1="ac", p_nom=5.0)
    c = classify(n)
    assert c["storage_links"] == ["electrolyser"] and c["conversion_links"] == [], c


def test_a_link_carrier_that_names_a_bus_is_not_a_port():
    """Pins `c.startswith('bus')` in `_link_outputs`: only bus columns are
    ports, even when another attribute's text names the site bus."""
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n = _with_fuel(n, ("boiler", "fuel", "heat", {"carrier": "ac"}))
    assert classify(n)["unattributed_generators"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.625)


def test_a_forward_only_converter_is_no_backward_path_for_grey_h2():
    """Pins `p_min_pu < 0` (strict) in `_leaks`: an electrolyser at
    p_min_pu = 0 cannot run as a fuel cell, so grey H2 beside it only meets
    the H2 offtake."""
    n = _dispatch_conversion(_site_with_conversion())
    n.add("Generator", "grey", bus="h2", carrier="grey H2", p_nom=5.0)
    n.generators_t.p["grey"] = 1.0
    assert classify(n)["unattributed_generators"] == []
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.5)


def test_a_diesel_store_on_the_site_is_listed_once_beside_a_bidirectional_battery():
    """Pins `bus not in elec and _leaks(…)` in `_fuel_stocks_run_backward`: a
    stock on the site bus is F1's, never also A3's."""
    n = _site_diesel_store(_dispatched())
    n.add("Bus", "batt", carrier="battery")
    n.add("Link", "bidir", bus0="ac", bus1="batt", p_nom=10.0, p_min_pu=-1.0)
    stores = classify(n)["unattributed_stores"]
    assert len(stores) == len(set(stores)) == 1, stores


def test_a_diesel_store_feeding_only_a_boiler_is_not_listed():
    """Pins `_leaks(…, backward_only=True)`: a fuel stock off the site with
    no path to electricity is not an unattributed stock."""
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n = _store_genset(n, "diesel", "diesel", out="heat")
    assert classify(n)["unattributed_stores"] == []


def test_a_port_without_its_efficiency_column_is_an_output():
    """Pins `attr in links.columns`: pypsa adds bus3 without an efficiency3
    column; the port is an output, so diesel through it fails closed."""
    n = _dispatched()
    n.add("Bus", "heat", carrier="heat")
    n = _with_fuel(n, ("chp", "fuel", "heat", {"bus3": "ac"}))
    # An earlier test in the process can register efficiency3; drop it here
    # so the precondition holds in any test order.
    n.links.drop(columns="efficiency3", errors="ignore", inplace=True)
    assert "efficiency3" not in n.links.columns
    kpi = renewable_fraction(n)
    assert kpi["fraction"] is None and "tank" in kpi["reason"], kpi


def _dac_port2(n, *, efficiency2, series=None):
    """A Link heat → co2 with bus2 on the site, as a second input or not."""
    n.add("Bus", "co2", carrier="co2")
    n.add(
        "Link",
        "dac",
        bus0="heat",
        bus1="co2",
        bus2="ac",
        efficiency2=efficiency2,
        p_nom=4.0,
    )
    if series is not None:
        n.links_t.efficiency2 = pd.DataFrame({"dac": series}, index=n.snapshots)
    return n


def test_a_zero_static_efficiency_is_not_an_input():
    """Pins `efficiency2 < 0` (strict): a port at 0 draws nothing."""
    n = _dac_port2(_site_with_conversion(), efficiency2=0.0)
    assert "dac" not in classify(n)["conversion_links"]


@pytest.mark.parametrize(
    "series, is_input",
    [
        pytest.param(-0.5, True, id="negative-in-time"),
        pytest.param(0.0, False, id="zero-in-time"),
    ],
)
def test_a_port_is_an_input_only_where_its_efficiency_in_time_is_negative(
    series, is_input
):
    """Pins the time-varying test `(series < 0).any()` with a static 1."""
    n = _dac_port2(_site_with_conversion(), efficiency2=1.0, series=series)
    c = classify(n)
    assert ("dac" in c["conversion_links"]) is is_input, c
    if is_input:
        assert c["conversion_inputs"]["dac"] == [2]


def test_the_infeasible_card_carries_the_named_hint():
    """homer-parity 05: the diagnosis hands its named-constraint hints to the
    failure card, with the need/reach figures and the setting that edits the row."""
    import queue

    from services.failure_taxonomy import classify_failure
    from services.solver.diagnostics import _diagnose_infeasibility

    _diagnose_infeasibility(
        _network(pv_max=5.0),
        SolverConfig(min_renewable_fraction=0.9),
        queue.SimpleQueue(),
    )
    card = classify_failure("warning", "infeasible")
    assert card["category"] == "infeasible"
    (hint,) = card["constraint_hints"]
    assert hint["constraint"] == "Minimum renewable fraction"
    assert hint["setting"] == "offgrid"
    assert "216.0 MWh" in hint["text"] and "at most 40.0 MWh" in hint["text"]
    # Plain words only: no engine row name, no advice sentence (the log keeps both).
    assert "row " not in hint["text"] and "p_nom_max" not in hint["text"]
    assert hint["text"].endswith("at most 40.0 MWh.")
    # Taken once: the next card carries none, and a non-infeasible card never does.
    assert "constraint_hints" not in classify_failure("warning", "infeasible")
    assert "constraint_hints" not in classify_failure("warning", "unbounded")


def _diagnosed_hints() -> None:
    import queue

    from services.solver.diagnostics import _diagnose_infeasibility

    _diagnose_infeasibility(
        _network(pv_max=5.0),
        SolverConfig(min_renewable_fraction=0.9),
        queue.SimpleQueue(),
    )


def test_an_infeasible_or_unbounded_card_carries_the_hint():
    """The diagnosis runs for any condition naming "infeasible", so that card too."""
    from services.failure_taxonomy import classify_failure

    _diagnosed_hints()
    card = classify_failure("warning", "infeasible_or_unbounded")
    assert card["category"] == "infeasible_or_unbounded"
    assert [h["constraint"] for h in card["constraint_hints"]] == [
        "Minimum renewable fraction"
    ]


def test_hints_never_outlive_the_solve_that_made_them():
    """Taken on every classification: a success or another category clears them,
    so a later undiagnosed infeasible card on the pooled thread shows none."""
    from services.failure_taxonomy import classify_failure

    for status, condition in (
        ("ok", "optimal"),
        ("aborted", "user_aborted"),
        ("w", "unbounded"),
    ):
        _diagnosed_hints()
        classify_failure(status, condition)
        assert "constraint_hints" not in classify_failure("warning", "infeasible")


def test_other_categories_never_carry_the_hint():
    from services.failure_taxonomy import classify_failure

    _diagnosed_hints()
    card = classify_failure("warning", "unbounded")
    assert card["category"] == "unbounded" and "constraint_hints" not in card


def test_hints_collect_on_a_fresh_thread_and_are_taken_once():
    import threading

    from services.solver.diagnostics import add_constraint_hint, take_constraint_hints

    out = {}

    def run():
        out["empty"] = take_constraint_hints()
        add_constraint_hint("A", "first", "offgrid")
        add_constraint_hint("B", "second", "other")
        out["two"] = take_constraint_hints()
        out["again"] = take_constraint_hints()

    t = threading.Thread(target=run)
    t.start()
    t.join()
    assert out["empty"] == [] and out["again"] == []
    assert [h["constraint"] for h in out["two"]] == ["A", "B"]


@pytest.mark.parametrize(
    "site, joined, supply",
    [("power", False, True), ("33 kV", True, True), ("33 kV", False, False)],
)
def test_buses_are_read_as_the_rest_of_the_app_reads_them(site, joined, supply):
    """Issue 34. A load counts on a bus whose name the app doesn't know; a plant there only where a line joins it to a
    bus it knows."""
    from services.solver.renewable_fraction import classify, reads_other_buses

    n = pypsa.Network()
    n.add("Bus", "far", carrier="AC")
    n.add("Bus", "site", carrier=site)
    n.add("Load", "load", bus="site", p_set=1.0)
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=1.0)
    if joined:
        n.add("Line", "tie", bus0="far", bus1="site", s_nom=1.0, x=0.1)
    got = classify(n)
    assert got["loads"] == ["load"] and reads_other_buses(n)
    assert got["renewable_generators"] == (["pv"] if supply else [])
    n.buses["carrier"] = "AC"
    assert not reads_other_buses(n)


@pytest.mark.parametrize("carrier", ["AC", "33 kV"])
@pytest.mark.parametrize("fuel_link", ["", "gas", "11 kV"])
def test_gas_counts_against_the_share_whatever_its_bus_is_called(carrier, fuel_link):
    """A bus whose carrier the app doesn't know makes no target easier."""
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", "hub", carrier=carrier)
    n.add("Load", "load", bus="hub", p_set=50.0)
    if fuel_link:
        n.add(
            "Bus", "fuel", carrier=fuel_link
        )  # a plant on its own bus, without a load
        n.add("Generator", "gas", bus="fuel", carrier="gas", p_nom=99, marginal_cost=9)
        n.add("Link", "genset", bus0="fuel", bus1="hub", p_nom=99, efficiency=0.5)
        n.links["p_nom"] = 199.0
        n.generators["p_nom"] = 199.0
    else:
        n.add("Generator", "gas", bus="hub", carrier="gas", p_nom=99, marginal_cost=9)
    n.add("Generator", "pv", bus="hub", carrier="solar", p_nom=99, marginal_cost=999)
    n.optimize(solver_name="highs")
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.0)
    fn = _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=0.5), queue.SimpleQueue()
    )
    assert n.optimize(solver_name="highs", extra_functionality=fn)[0] == "ok"
    assert n.generators_t.p["pv"].sum() == pytest.approx(75.0)
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.5)


def test_what_a_converter_draws_makes_no_target_easier_beside_a_bus_of_unknown_carrier():
    from services.solver.renewable_fraction import classify

    n = pypsa.Network()
    n.add("Bus", ["main", "hub", "h2"], carrier=["AC", "33 kV", "H2"])
    n.add("Load", "load", bus="hub", p_set=1.0)
    n.add("Load", "offtake", bus="h2", p_set=1.0)
    n.add("Link", "step_down", bus0="main", bus1="hub", p_nom=9.0)
    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=9.0)
    assert classify(n)["conversion_links"] == []  # the load counts already
    n.buses.loc["hub", "carrier"] = "AC"
    assert classify(n)["conversion_links"] == ["electrolyser"]


def test_a_stored_plan_with_gas_on_a_bus_of_unknown_carrier_reads_out_of_date():
    from services.solver.renewable_fraction import reads_other_buses

    n = pypsa.Network()
    n.add("Bus", ["hub", "plant"], carrier=["AC", "33 kV"])
    n.add("Load", "load", bus="hub", p_set=50.0)
    n.add("Generator", "gas", bus="plant", carrier="gas", p_nom=99.0)
    n.add("Link", "feeder", bus0="plant", bus1="hub", p_nom=99.0)
    assert not reads_other_buses(n)  # its link counted before, and does now
    n.add("Bus", "far", carrier="33 kV")
    n.add("Line", "tie", bus0="plant", bus1="far", s_nom=9.0, x=0.1)
    assert reads_other_buses(n)  # now the plant itself counts


def test_a_stored_plan_with_a_gas_link_to_a_bus_joined_only_by_a_line_reads_out_of_date():
    from services.solver.renewable_fraction import classify, reads_other_buses

    n = pypsa.Network()
    n.add("Bus", ["hub", "plant", "fuel"], carrier=["AC", "33 kV", "gas"])
    n.add("Load", "load", bus="hub", p_set=50.0)
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=99.0)
    n.add("Link", "genset", bus0="fuel", bus1="plant", p_nom=99.0, efficiency=0.5)
    n.add("Line", "tie", bus0="plant", bus1="hub", s_nom=99.0, x=0.1)
    assert classify(n)["source_links"] == ["genset"]
    assert reads_other_buses(n)


def test_a_line_makes_no_bus_electric_that_says_it_is_not():
    from services.solver.renewable_fraction import _served_buses

    n = pypsa.Network()
    n.add("Bus", ["hub", "pipe", "hall"], carrier=["AC", "gas", "33 kV"])
    for bus in ("pipe", "hall"):
        n.add("Line", f"to {bus}", bus0="hub", bus1=bus, s_nom=9.0, x=0.1)
    assert _served_buses(n) == {"hub", "hall"}


def test_a_heat_cluster_joined_to_a_served_bus_of_unknown_carrier_stays_open():
    from services.solver.renewable_fraction import classify

    n = pypsa.Network()
    n.add("Bus", ["hub", "hall", "warm"], carrier=["AC", "33 kV", "heat"])
    n.add("Load", ["load", "machines", "heating"], bus=["hub", "hall", "warm"])
    n.add("Link", "pump", bus0="hub", bus1="warm", p_nom=9.0, efficiency=3.0)
    n.add("Link", "engine", bus0="warm", bus1="hall", p_nom=9.0, efficiency=0.1)
    (cluster,) = classify(n)["open_clusters"]
    assert cluster["why"] == (
        "a link joins it to a bus whose carrier the app doesn't know"
    )
    assert classify(n)["net_clusters"] == []
    n.buses.loc["hall", "carrier"] = "AC"
    assert len(classify(n)["net_clusters"]) == 1


def test_gas_on_a_bus_of_unknown_carrier_joined_by_a_line_to_the_load_counts():
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", ["plant", "hub"], carrier="33 kV")
    n.add("Line", "tie", bus0="plant", bus1="hub", s_nom=99.0, x=0.1)
    n.add("Load", "load", bus="hub", p_set=50.0)
    n.add("Generator", "gas", bus="plant", carrier="gas", p_nom=99.0, marginal_cost=9)
    n.optimize(solver_name="highs")
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.0)


@pytest.mark.parametrize("carrier", ["gas", "NG", "propane", "peat"])
def test_a_fuel_that_only_heats_does_not_count_against_the_share(carrier):
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", ["hub", "warm", "fuel"], carrier=["AC", "heat", carrier])
    n.add("Load", ["load", "heating"], bus=["hub", "warm"], p_set=50.0)
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=999, marginal_cost=9)
    n.add("Generator", "gas", bus="hub", carrier="gas", p_nom=99, marginal_cost=9)
    n.add("Generator", "pv", bus="hub", carrier="solar", p_nom=99, marginal_cost=99)
    n.add("Link", "boiler", bus0="fuel", bus1="warm", p_nom=99, efficiency=0.9)
    fn = _wrap_with_min_renewable_fraction(
        n, None, SolverConfig(min_renewable_fraction=0.5), queue.SimpleQueue()
    )
    assert n.optimize(solver_name="highs", extra_functionality=fn)[0] == "ok"
    assert n.generators_t.p["pv"].sum() == pytest.approx(75.0)
    assert renewable_fraction(n)["fraction"] == pytest.approx(0.5)


@pytest.mark.parametrize("carrier", ["gas", "NG"])
@pytest.mark.parametrize("way", ["second output", "backward", "chain"])
def test_fuel_that_reaches_the_site_another_way_reads_as_on_a_gas_bus(carrier, way):
    from services.solver.renewable_fraction import classify

    n = pypsa.Network()
    n.add(
        "Bus", ["hub", "warm", "fuel", "pipe"], carrier=["AC", "heat", carrier, carrier]
    )
    n.add("Load", ["load", "heating"], bus=["hub", "warm"], p_set=50.0)
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=999)
    if way == "second output":
        n.add(
            "Link",
            "chp",
            bus0="fuel",
            bus1="warm",
            bus2="hub",
            p_nom=99,
            efficiency2=0.4,
        )
    elif way == "backward":
        n.add("Link", "swap", bus0="hub", bus1="fuel", p_nom=99, p_min_pu=-1)
    else:
        n.add(
            "Link",
            ["duct", "genset"],
            bus0=["fuel", "pipe"],
            bus1=["pipe", "hub"],
            p_nom=99,
        )
    got = classify(n)
    assert got["unattributed_generators"] == ["supply"]
    assert got["nonren_generators"] == [] == got["source_links"]
