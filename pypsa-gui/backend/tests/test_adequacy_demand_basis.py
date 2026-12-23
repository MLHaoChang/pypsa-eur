"""
Phase 12c-0 — one demand basis for every adequacy engine (the fifteenth
finding; plan 2026-09-03-fmea-phase12c-portfolio-elcc-v3.md §1 as amended
by v3.1 A1/A2).

``load_scalers`` are applied to ``loads_t.p_set`` in place inside
``_apply_modelling_assumptions`` and reverted after the LP, so the LP, the
ENS cap and the reserve-margin constraint saw scaled demand while
``snapshot_inputs``, ``fleet_and_residual`` and the route-side
``reserve_margin_facts`` — and therefore both certifying loops — read the raw
series. Measured before the fix (v3 review probe): route-side peaks 179.93 in
both periods against the wrapper's stashed 224.92 in 2035 under a 1.25
scaler; the post-solve snapshot equal to the pre-solve raw residual.

Every ★ names its bite; D1 is a regression ANCHOR (its "bite" — multiplying by
1.0 — is exact in IEEE-754 and cannot bite; recorded as such by the review).
"""
from __future__ import annotations

import base64
import hashlib
import threading
import time

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import demand as D
from services.adequacy.copt import fleet_and_residual
from services.adequacy.mc import snapshot_inputs
from services.solver_service import (
    SolverConfig,
    _apply_modelling_assumptions,
    reserve_margin_facts,
)

H = 24


def _h(a) -> str:
    return hashlib.sha256(
        np.ascontiguousarray(a, dtype=np.float64).tobytes()).hexdigest()


# The fixture's two profiles, as the exact float64 bits the D1 hashes were
# pinned against (little-endian, base64). They were generated as
#   load  = 120 + 60 * sin(linspace(0, 2*pi, 2*H))**2
#   wind  = clip(0.5 + 0.5 * cos(linspace(0, 4*pi, 2*H)), 0, 1)
# and are stored rather than computed because float64 sin/cos come from the
# platform's libm, which need not round correctly: Apple's differs from glibc
# in the last bit, and one ULP changes a SHA-256. On macOS every D1 hash failed
# for that reason alone, the engines being bit-identical. Data keeps the pinned
# constants valid everywhere.
_LOAD_PROFILE_B64 = (
    "AAAAAAAAXkBmj28cOEReQNNhb2oHDF9AJSpMgp0kYEAoElQ6pPJgQEYtP+Fz4WFA"
    "xmqTEBTgYkDpZs+vbNxjQMA3fh6PxGRA0GDma/yHZUDljtlt0RhmQPU9fWPDbGZA"
    "tbEmMNt9ZkAefj7g4UpmQNS9A8J212VAh140gM0rZUAQ7F3tGFRkQFyfKBqtX2NA"
    "1oOae+hfYkBMgRzy92ZhQEcEXCWMhmBA6035Zy+dX0CTcO4qWpheQOpM0JchEV5A"
    "6kzQlyERXkCTcO4qWpheQOpN+WcvnV9ASARcJYyGYEBMgRzy92ZhQNaDmnvoX2JA"
    "W58oGq1fY0AP7F3tGFRkQIdeNIDNK2VA1L0DwnbXZUAefj7g4UpmQLWxJjDbfWZA"
    "9T19Y8NsZkDljtlt0RhmQNBg5mv8h2VAwDd+Ho/EZEDpZs+vbNxjQMdqkxAU4GJA"
    "Ry0/4XPhYUApElQ6pPJgQCUqTIKdJGBA02FvagcMX0Bmj28cOEReQAAAAAAAAF5A"
)
_WIND_PROFILE_B64 = (
    "AAAAAAAA8D8Evc06d27vP7aVRXI0xO0/hqFUGIIf6z8gTJl+drDnP9Q+vwuJteM/"
    "N8bRtkPu3j8Exa8S6YTWPy7zpggPkM0/CuFOm8WIwD8Y9uq04oOrPwBQJDbrhIQ/"
    "AIEC6TFLUj8AAQE0VVScPwg5b+6yeLY/zMMKhQiuxj9c3TPSs4fSP+Frtg9urdo/"
    "ou+f8P2Z4T+8PmRdIsDlPwMyRAuqfek/ghXbzImO7D8+diVg+7ruP2LTdhF02+8/"
    "Y9N2EXTb7z8+diVg+7ruP4QV28yJjuw/AjJEC6p96T++PmRdIsDlP6Tvn/D9meE/"
    "5Wu2D26t2j9g3TPSs4fSP9LDCoUIrsY/FDlv7rJ4tj8AAQE0VVScPwCBAukxS1I/"
    "AFAkNuuEhD8o9uq04oOrPxDhTpvFiMA/NPOmCA+QzT8Ixa8S6YTWPyzG0bZD7t4/"
    "0D6/C4m14z8cTJl+drDnP4OhVBiCH+s/tJVFcjTE7T8Evc06d27vPwAAAAAAAPA/"
)


def _profile(b64: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype="<f8").copy()


def two_period_network(*, static_load: bool = False,
                       wind_build_year: int | None = None) -> pypsa.Network:
    """The v3 review's fixture: two 24 h periods, one series load (or one
    static load), a firm base unit, a wind farm with a profile, an
    extendable peaker with outage data."""
    n = pypsa.Network()
    sns = pd.MultiIndex.from_product(
        [[2030, 2035], pd.date_range("2030-01-01", periods=H, freq="h")],
        names=["period", "timestep"])
    n.set_snapshots(sns)
    n.investment_periods = [2030, 2035]
    n.add("Carrier", "gas")
    n.add("Carrier", "wind")
    n.add("Bus", "b", carrier="AC")
    if static_load:
        n.add("Load", "l", bus="b", p_set=150.0)
    else:
        prof = _profile(_LOAD_PROFILE_B64)
        n.add("Load", "l", bus="b", p_set=prof)
    n.add("Generator", "base", bus="b", carrier="gas", p_nom=200.0,
          marginal_cost=10.0, build_year=2000, lifetime=100,
          outage_rate_value=0.05, outage_rate_basis="FOR", mttr_hours=24.0)
    n.add("Generator", "wind", bus="b", carrier="wind", p_nom=100.0,
          marginal_cost=0.0, lifetime=100,
          build_year=2000 if wind_build_year is None else int(wind_build_year))
    wp = _profile(_WIND_PROFILE_B64)
    n.generators_t.p_max_pu["wind"] = wp
    n.add("Generator", "peaker", bus="b", carrier="gas", p_nom=0.0,
          p_nom_extendable=True, p_nom_max=500.0, capital_cost=5e6,
          marginal_cost=500.0, build_year=2000, lifetime=100,
          outage_rate_value=0.05, outage_rate_basis="FOR", mttr_hours=24.0)
    return n


def _per_period(arr, n):
    lvl = np.asarray(n.snapshots.get_level_values(0))
    return {p: np.asarray(arr, dtype=float)[lvl == p] for p in (2030, 2035)}


# ── D1: regression anchor, pinned on 52d4244 (the pre-change code) ──────

D1_MC_RESIDUAL = "2f328808042a94140c1238749e2bccc8041edf435f8444bde4d6a714130d3e06"
D1_COPT_RESIDUAL = D1_MC_RESIDUAL      # one construction, one hash
D1_STASH_DEMAND = {
    "2030": "11f8b4476be30b970982db4b29a5a2b9db2f38c2984f33581801f6b046e7f28d",
    "2035": "c6d7c3746ff863381064a997e379b987db18b3ed3da3e45bec626a07295e317a",
}


def test_D1_without_scalers_every_engine_is_bit_identical_to_before():
    """D1 (anchor). With no scaler configured the MC residual, the COPT
    residual and the margin stash demand hash to the values pinned on the
    code before Phase 12c-0. Not a bitten ★: ×1.0 is exact, so the only
    variant that could move these is a reordered sum over three or more
    loads, which this fixture does not have."""
    n = two_period_network()
    cfg = SolverConfig(multi_investment_periods=True, reserve_margin=0.15)
    inp = snapshot_inputs(n, cfg=cfg)
    _u, res, _w = fleet_and_residual(n, cfg=cfg)
    facts = reserve_margin_facts(n, cfg)
    assert _h(inp.residual) == D1_MC_RESIDUAL
    assert _h(res.to_numpy(dtype=float)) == D1_COPT_RESIDUAL
    for P, per in facts["stash"]["periods"].items():
        assert _h(per["demand_mw"].to_numpy(dtype=float)) == D1_STASH_DEMAND[P], P
    # …and the no-scaler path hands back the frame ITSELF, no copy.
    assert D.lp_demand_frame(n, cfg) is n.loads_t.p_set
    assert D.load_scale_factors(n, cfg) == []


# ── D2: a scaler moves the numbers in its period only, on all three ─────

def test_D2_a_scaler_moves_every_engine_in_its_period_only():
    """★ D2. `load_scalers = {"2035": 1.25}` on a SERIES load: the MC
    residual, the COPT residual and the margin `peak_mw` are ×1.25 in 2035
    and unchanged in 2030, on all three surfaces — the fifteenth finding
    closed.

    Bites (verified): apply the factor to every period; leave the COPT on
    the raw frame.
    """
    n = two_period_network()
    raw = SolverConfig(multi_investment_periods=True, reserve_margin=0.15)
    cfg = SolverConfig(multi_investment_periods=True, reserve_margin=0.15,
                       load_scalers={"2035": 1.25})
    inp0, inp1 = snapshot_inputs(n, cfg=raw), snapshot_inputs(n, cfg=cfg)
    _u, res0, _w = fleet_and_residual(n, cfg=raw)
    _u, res1, _w = fleet_and_residual(n, cfg=cfg)
    f0, f1 = reserve_margin_facts(n, raw), reserve_margin_facts(n, cfg)
    load = n.loads_t.p_set["l"].to_numpy(dtype=float)
    # residual = demand − must-take; the must-take leg is unchanged, so the
    # DEMAND ratio is what must read 1.25 / 1.0.
    mt = load - inp0.residual
    for label, r0, r1 in (("mc", inp0.residual, inp1.residual),
                          ("copt", res0.to_numpy(dtype=float), res1.to_numpy(dtype=float))):
        d0, d1 = _per_period(r0 + mt, n), _per_period(r1 + mt, n)
        assert np.allclose(d1[2035], 1.25 * d0[2035]), label
        assert np.array_equal(d1[2030], d0[2030]), label
    p0 = {P: v["peak_mw"] for P, v in f0["stash"]["periods"].items()}
    p1 = {P: v["peak_mw"] for P, v in f1["stash"]["periods"].items()}
    assert p1["2035"] == pytest.approx(1.25 * p0["2035"])
    assert p1["2030"] == p0["2030"]
    assert D.load_scale_factors(n, cfg) == [(2035, "l", "electrical", 1.25)]


# ── D3: the wrapper path and the route path agree ───────────────────────

def test_D3_the_in_place_path_and_the_route_path_stash_the_same_demand():
    """★ D3. Inside the solve the transforms are applied IN PLACE and the
    wrapper calls the facts with `demand_scaled_in_place=True`; from a
    route the facts scale a copy through the helper. The two must stash
    the same `demand_mw`, and the in-place path must NOT be scaled twice.

    Bite (verified): run the helper inside the wrapper too → ×1.25² in 2035
    (measured 281.15 against 224.92).
    """
    n = two_period_network()
    cfg = SolverConfig(multi_investment_periods=True, reserve_margin=0.15,
                       load_scalers={"2035": 1.25})
    raw_p_set = n.loads_t.p_set.copy(deep=True)
    route = reserve_margin_facts(n, cfg)
    restore, _captured = _apply_modelling_assumptions(n, cfg, lambda m: None)
    try:
        wrapper = reserve_margin_facts(n, cfg, demand_scaled_in_place=True)
    finally:
        restore()
    assert n.loads_t.p_set.equals(raw_p_set)          # reverted bit-identical
    for P in ("2030", "2035"):
        a = route["stash"]["periods"][P]["demand_mw"].to_numpy(dtype=float)
        b = wrapper["stash"]["periods"][P]["demand_mw"].to_numpy(dtype=float)
        assert np.array_equal(a, b), P
    assert wrapper["stash"]["periods"]["2035"]["peak_mw"] == pytest.approx(
        1.25 * float(raw_p_set["l"].loc[2035].max()))


def test_D3b_a_real_solve_stashes_the_LP_basis_once_and_the_loops_read_it():
    """★ D3b — the wrapper path, through a real solve. The wrapper passes
    `demand_scaled_in_place=True`; the stashed 2035 peak is 1.25× the raw
    peak (once, not 1.25²), `p_set` is restored bit-identical, and the
    post-solve snapshot the loops take — with the cfg — is on the same
    basis: its demand is 1.25× raw in 2035, where before this phase it
    equalled the pre-solve raw residual (the fifteenth finding, measured).

    Bite (verified): drop `demand_scaled_in_place=True` from the wrapper's
    call → the helper scales the in-place-scaled frame → 1.25² × raw.
    """
    import queue

    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    n = two_period_network()
    raw_p_set = n.loads_t.p_set.copy(deep=True)
    raw_peak = float(raw_p_set["l"].loc[2035].max())
    cfg = SolverConfig(multi_investment_periods=True, reserve_margin=0.15,
                       load_scalers={"2035": 1.25})
    PyPSAService.set_network(n)
    sink: dict = {}
    status, cond = run_simulation(
        cfg, n, PyPSAService.get_lock(), threading.Event(),
        queue.SimpleQueue(), state_update=lambda **kw: sink.update(kw))
    assert status in ("ok", "optimal"), (status, cond)
    peaks = {r["period"]: r["peak_mw"]
             for r in (sink.get("last_reserve_margin") or {}).get("by_period", [])}
    assert peaks["2035"] == pytest.approx(1.25 * raw_peak)
    assert peaks["2030"] == pytest.approx(float(raw_p_set["l"].loc[2030].max()))
    assert n.loads_t.p_set.equals(raw_p_set)
    # the loops' snapshot, taken as they now take it
    inp = snapshot_inputs(n, keep_zero_capacity=True, cfg=cfg)
    mt = raw_p_set["l"].to_numpy(dtype=float) - snapshot_inputs(n, keep_zero_capacity=True).residual
    d = _per_period(inp.residual + mt, n)
    assert np.allclose(d[2035], 1.25 * _per_period(raw_p_set["l"].to_numpy(dtype=float), n)[2035])


# ── D4: a load typed as one number grows like a profile, on every surface ───

def test_D4_a_static_load_is_scaled_on_every_surface():
    """★ D4, turned round by E1-08. It used to pin that a static `loads.p_set`
    is never scaled, because the LP did not scale it and every engine had to
    follow. That left a user's growth factor without effect on such a load,
    and nothing said so. The LP scales it now, and the shared helper still
    keeps every engine on the LP's demand: 187.5 everywhere, never 150 in one
    place.

    Bite: leave `_constant_loads` out of `load_scale_factors`.
    """
    n = two_period_network(static_load=True)
    cfg = SolverConfig(multi_investment_periods=True, reserve_margin=0.15,
                       load_scalers={"2035": 1.25})
    assert [(p, c, f) for p, c, _k, f in D.load_scale_factors(n, cfg)] == [(2035, "l", 1.25)]
    assert D.scaled_constant_loads(n, cfg) == ["l"]
    want = np.r_[np.full(H, 150.0), np.full(H, 187.5)]
    must_take = np.full(2 * H, 150.0) - snapshot_inputs(n).residual
    assert np.allclose(snapshot_inputs(n, cfg=cfg).residual + must_take, want)
    facts = reserve_margin_facts(n, cfg)
    assert {P: v["peak_mw"] for P, v in facts["stash"]["periods"].items()} \
        == {"2030": 150.0, "2035": 187.5}
    before = n.loads_t.p_set.copy()
    restore, _c = _apply_modelling_assumptions(n, cfg, lambda m: None)
    try:
        assert np.allclose(n.get_switchable_as_dense("Load", "p_set")["l"], want)
        assert float(n.loads.at["l", "p_set"]) == 150.0
    finally:
        restore()
    pd.testing.assert_frame_equal(n.loads_t.p_set, before)
    assert "l" not in n.loads_t.p_set.columns


def test_a_profile_and_a_constant_load_grow_alike_in_the_solve():
    """E1-08: two 10 MW loads, one typed, factor 1.5 in 2035: 30 MW, not 25."""
    n = two_period_network(static_load=True)
    n.loads.at["l", "p_set"] = 10.0
    n.add("Load", "profile", bus=n.loads.at["l", "bus"], p_set=10.0)
    n.loads_t.p_set["profile"] = 10.0
    cfg = SolverConfig(multi_investment_periods=True, load_scalers={"2035": 1.5})
    restore, _c = _apply_modelling_assumptions(n, cfg, lambda m: None)
    try:
        total = n.get_switchable_as_dense("Load", "p_set")[["l", "profile"]].sum(axis=1)
        assert total.loc[2030].eq(20.0).all() and total.loc[2035].eq(30.0).all()
    finally:
        restore()
    assert list(n.loads_t.p_set.columns) == ["profile"]


def test_the_readers_after_the_solve_count_the_demand_it_served(monkeypatch):
    """E1-08, solved: 10 MW typed and 10 MW by profile, factor 1.5 in 2035. The business case's
    sales, the study's LCOE energy and the comparison read 20 and 30 MW, never the 20 typed."""
    from services.adequacy.eh_report import served_energy_mwh_from_network
    from services.business_case import linked_outputs as L
    from services.results.load_frames import lp_scaled_load_frame

    n = two_period_network(static_load=True)
    n.loads.at["l", "p_set"] = 10.0
    n.add("Load", "profile", bus="b", p_set=10.0)
    n.loads_t.p_set["profile"] = 10.0
    cfg = SolverConfig(multi_investment_periods=True, load_scalers={"2035": 1.5})
    raw = served_energy_mwh_from_network(n)
    assert raw == pytest.approx(20.0 * 2 * H)
    assert lp_scaled_load_frame(n, cfg, from_state=False).loc[2035].sum(axis=1).eq(30.0).all()
    restore, _c = _apply_modelling_assumptions(n, cfg, lambda m: None)
    try:
        n.optimize(solver_name="highs", multi_investment_periods=True)
    finally:
        restore()
    assert "l" not in n.loads_t.p_set.columns
    made = n.generators_t.p.sum(axis=1)
    assert np.allclose(made, np.r_[np.full(H, 20.0), np.full(H, 30.0)])
    assert served_energy_mwh_from_network(n) == pytest.approx(float(made.sum()))
    assert served_energy_mwh_from_network(n, ens_mwh=100.0) == pytest.approx(float(made.sum()) - 100.0)
    solve = L.LinkedSolve(network=n, fresh=True)
    monkeypatch.setattr(L, "_unserved", lambda n, solve, bus: pd.DataFrame(
        0.0, index=n.snapshots, columns=["l", "profile"]))
    monkeypatch.setattr(L, "_per_period", lambda n, mw: mw.groupby(level=0).sum().to_dict())
    assert L._served(n, solve, ["l", "profile"], "b") == pytest.approx({2030: 20.0 * H, 2035: 30.0 * H})
    # A shared shortfall is split by what each load drew: 15 to 5 once only one of them grew.
    n.loads_t.p.loc[2035, "profile"] = 5.0
    split = L._split(n, ["l", "profile"], pd.Series(4.0, index=n.snapshots))
    assert split.loc[2035].iloc[0].to_dict() == pytest.approx({"l": 3.0, "profile": 1.0})


def test_the_studys_energy_leaves_out_a_product_typed_as_one_number():
    """A hub's hydrogen offtake is no electricity, so it does not lower the cost per MWh."""
    from services.adequacy.eh_report import served_energy_mwh_from_network

    n = two_period_network(static_load=True)
    before = served_energy_mwh_from_network(n)
    n.add("Carrier", "H2")
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "h2_offtake", bus="h2", p_set=25.0)
    assert served_energy_mwh_from_network(n) == before == pytest.approx(150.0 * 2 * H)
    n.add("Load", "site_services", bus="b", p_set=3.0)
    assert served_energy_mwh_from_network(n) == pytest.approx(153.0 * 2 * H)


def test_a_stored_cost_per_mwh_from_before_is_marked_only_where_the_loads_count_anew(monkeypatch):
    """A constant electric load beside a profile was left out; a hub's hydrogen offtake still is."""
    from models.energy_hub import TeaBlock
    from services.adequacy import eh_report as R

    def stored(n, **tea):
        monkeypatch.setattr(R, "_open_network", lambda: n)
        return R.mark_legacy_report({"tea": {"lcoe_eur_per_mwh": 90.0, **tea}})["tea"]

    n = two_period_network()
    assert stored(n) == {"lcoe_eur_per_mwh": 90.0}
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "h2_offtake", bus="h2", p_set=25.0)
    assert "lcoe_note" not in stored(n)
    n.add("Load", "site_services", bus="b", p_set=3.0)
    assert stored(n)["lcoe_note"] == R.LEGACY_COST_PER_MWH_NOTE
    fresh = R.compute_tea(cost_eur=900.0, served_energy_mwh=10.0).model_dump(mode="json")
    assert "lcoe_note" not in stored(n, **fresh) and stored(None) == {"lcoe_eur_per_mwh": 90.0}
    # Without any profile every constant load counted, hydrogen too.
    n.remove("Load", "l")
    assert stored(n)["lcoe_note"] == R.LEGACY_COST_PER_MWH_NOTE
    n.remove("Load", "h2_offtake")
    assert "lcoe_note" not in stored(n)
    # A report from before keeps its shape, so an exported document is not refused.
    assert not {"energy_rule", "lcoe_note"} & set(TeaBlock(lcoe_eur_per_mwh=90.0).model_dump(mode="json"))


def test_the_report_tables_say_that_the_cost_per_mwh_is_out_of_date():
    from services.reports import evidence as E

    for table in (E._t_tea, lambda tea: E._t_headline({"tea": tea})):
        for note in ("Run the study again.", None):
            rows = dict(table({"lcoe_eur_per_mwh": 90.0, "lcoe_note": note}).rows)
            (value,) = (v for v in rows.values() if v.startswith("90"))
            assert ("Run the study again." in value) is (note is not None)


def test_a_comparison_of_an_unsolved_project_with_constant_loads_alone_shows_the_growth():
    from services.results.load_frames import lp_scaled_load_frame

    n = two_period_network(static_load=True)
    cfg = SolverConfig(multi_investment_periods=True, load_scalers={"2035": 1.25})
    assert lp_scaled_load_frame(n, cfg, from_state=False)["l"].max() == 187.5
    assert lp_scaled_load_frame(n, None, from_state=False) is None


def test_a_comparison_of_an_unsolved_project_keeps_the_loads_that_do_not_grow():
    """Heat grows by half, cooling does not: 30 MW in the first year, 35 in the second."""
    from services.results.load_frames import lp_scaled_load_frame

    n = two_period_network(static_load=True)
    n.remove("Load", "l")
    n.add("Load", "heat", bus="b", p_set=10.0, carrier="heat")
    n.add("Load", "cool", bus="b", p_set=20.0, carrier="cool")
    cfg = SolverConfig(multi_investment_periods=True,
                       load_scalers_by_carrier={"heat": {"2035": 1.5}})

    def total(n, cfg):
        t = lp_scaled_load_frame(n, cfg, from_state=False).sum(axis=1)
        return t.loc[2030].max(), t.loc[2035].max()

    assert total(n, cfg) == (30.0, 35.0)
    # A constant load beside a profile was missing before, with or without growth.
    n.add("Load", "profile", bus="b")
    n.loads_t.p_set["profile"] = 1.0
    assert total(n, cfg) == (31.0, 36.0) and total(n, None) == (31.0, 31.0)
    assert list(n.loads_t.p_set.columns) == ["profile"]


def test_the_compare_page_of_an_unsolved_project_counts_every_load(client, install_network):
    from routers.simulation import _state

    n = two_period_network(static_load=True)
    n.loads.at["l", "p_set"] = 20.0
    n.add("Load", "heat", bus="b", p_set=10.0, carrier="heat")
    install_network(n)
    _state["solver_config"] = SolverConfig(multi_investment_periods=True,
                                           load_scalers_by_carrier={"heat": {"2035": 1.5}})
    assert client.post("/api/projects/Growth").status_code == 200
    body = client.get("/api/projects/Growth/compare-state").json()
    assert body["peak_demand_mw"] == 35.0
    assert body["total_energy_mwh"] == pytest.approx((30.0 + 35.0) * H)


def test_a_switched_off_load_is_no_demand_after_the_solve():
    """PyPSA records its p_set all the same; nothing serves it."""
    n = two_period_network(static_load=True)
    n.add("Load", "off", bus="b", p_set=10.0, active=False)
    n.optimize(solver_name="highs", multi_investment_periods=True)
    demand = D.solved_demand(n)
    assert demand["off"].eq(0.0).all() and demand["l"].eq(150.0).all()
    assert np.allclose(demand.sum(axis=1), n.generators_t.p.sum(axis=1))


def _hashed(monkeypatch, module, call) -> bytes:
    """Everything `call` puts into a sha256 of `module`."""
    from types import SimpleNamespace

    seen = []

    class Spy:
        def __init__(self, data=b""):
            self.h = hashlib.sha256()
            self.update(data)

        def update(self, data):
            seen.append(bytes(data))
            self.h.update(data)

        def hexdigest(self):
            return self.h.hexdigest()

    with monkeypatch.context() as m:
        m.setattr(module, "hashlib", SimpleNamespace(sha256=Spy))
        call()
    return b"".join(seen)


@pytest.mark.parametrize("static", [True, False])
def test_a_reserve_margin_report_from_before_reads_as_old(static, monkeypatch):
    from services.adequacy import portfolio

    n = two_period_network(static_load=static)
    text = _hashed(monkeypatch, portfolio, lambda: portfolio.network_fingerprint(n))
    assert (b"constant-load-growth/1" in text) is static


def test_a_constant_load_without_a_factor_or_a_value_gets_no_column():
    n = two_period_network(static_load=True)
    n.add("Load", "none", bus=n.loads.at["l", "bus"], p_set=0.0, carrier="heat")
    n.add("Load", "blank", bus=n.loads.at["l", "bus"], carrier="heat")
    n.loads.loc["blank", "p_set"] = np.nan  # an emptied cell; PyPSA fills one only on add
    n.add("Load", "heat", bus=n.loads.at["l", "bus"], p_set=5.0, carrier="heat")
    cfg = SolverConfig(multi_investment_periods=True,
                       load_scalers_by_carrier={"heat": {"2035": 2.0}})
    frame = D.lp_demand_frame(n, cfg)
    assert list(frame.columns) == ["heat"]
    assert frame["heat"].loc[2030].eq(5.0).all() and frame["heat"].loc[2035].eq(10.0).all()
    flat = SolverConfig(load_scalers={"2035": 2.0})
    assert D.scaled_constant_loads(n, flat) == [] and D.lp_demand_frame(n, flat) is n.loads_t.p_set


def test_a_solve_from_before_reads_out_of_date_only_with_a_scaled_constant_load(monkeypatch):
    """The input fingerprint carries the rule's mark for such a network alone."""
    from types import SimpleNamespace

    from services import workflow_tools as W

    def marked(n, cfg):
        ctx = SimpleNamespace(network=n, solver_state={"solver_config": cfg}, storage_dir=None,
                              user_ts={}, network_revision=0)
        text = _hashed(monkeypatch, W, lambda: W._network_input_fingerprint(ctx))
        return b"constant-load-growth/1" in text

    cfg = SolverConfig(multi_investment_periods=True, load_scalers={"2035": 1.25})
    assert marked(two_period_network(static_load=True), cfg)
    assert not marked(two_period_network(static_load=False), cfg)
    assert not marked(two_period_network(static_load=True), SolverConfig(multi_investment_periods=True))


# ── the helper IS the LP's rule ─────────────────────────────────────────

@pytest.mark.parametrize("mip", [True, False])
def test_the_helper_and_the_LP_apply_the_same_factors(mip):
    """★ The gate is the LP's: with `multi_investment_periods=False` the LP
    scales nothing on a MultiIndex network (v3 review, finding 7 — the
    router's inline copy had no such gate and scaled it anyway). Whatever the
    LP does in place, the helper does on a copy, column for column.

    Bite (verified): drop the `multi_investment_periods` test from the
    helper's gate.
    """
    n = two_period_network()
    cfg = SolverConfig(multi_investment_periods=mip, reserve_margin=0.15,
                       load_scalers={"2035": 1.25})
    helper = D.lp_demand_frame(n, cfg).copy(deep=True)
    restore, _c = _apply_modelling_assumptions(n, cfg, lambda m: None)
    try:
        in_place = n.loads_t.p_set.copy(deep=True)
    finally:
        restore()
    pd.testing.assert_frame_equal(helper, in_place)
    scaled = not np.array_equal(helper["l"].loc[2035].to_numpy(),
                                two_period_network().loads_t.p_set["l"].loc[2035].to_numpy())
    assert scaled is mip


def test_non_finite_and_unparseable_factors_are_identity_like_the_LP():
    """The LP treats `inf`, `nan` and junk as identity (`math.isfinite`); the
    router's copy used `f == f`, which let `inf` through. One rule now."""
    n = two_period_network()
    for bad in (float("inf"), float("nan"), "abc", None):
        cfg = SolverConfig(multi_investment_periods=True,
                           load_scalers={"2035": bad})
        assert D.load_scale_factors(n, cfg) == [], bad


def test_per_carrier_overrides_the_legacy_global_and_falls_back_to_it():
    n = two_period_network()
    n.loads.at["l", "carrier"] = "AC"
    cfg = SolverConfig(multi_investment_periods=True,
                       load_scalers={"2035": 1.25, "2030": 1.1},
                       load_scalers_by_carrier={"electrical": {"2035": 1.5}})
    assert D.load_scale_factors(n, cfg) == [
        (2030, "l", "electrical", 1.1), (2035, "l", "electrical", 1.5)]


# ── D5: /copt reads under the mutation lock ─────────────────────────────

def test_D5_copt_route_waits_for_the_mutation_lock():
    """★ D5 (v3 review, finding 8). A solve holds the mutation lock and
    scales the load frame in place for its duration; `/copt` used to read
    bare and could see the half-transformed network — a transient
    inconsistency before, a double scaling after this phase. It now takes
    the same lock `/mc` does.

    Bite (verified): drop the `with PyPSAService.get_lock():` around
    `fleet_and_residual` in `get_copt`.
    """
    import routers.results as R
    from services.pypsa_service import PyPSAService
    from tests.test_adequacy_copt import _network

    PyPSAService.set_network(_network())
    lock = PyPSAService.get_lock()
    done = threading.Event()
    result: dict = {}

    def call():
        result["out"] = R.get_copt()
        done.set()

    with lock:
        t = threading.Thread(target=call, daemon=True)
        t.start()
        time.sleep(0.3)
        assert not done.is_set(), "get_copt read the network while a solve held the lock"
    assert done.wait(10.0)
    assert result["out"]["engine"] == "copt"


def test_D6_a_margin_less_solve_clears_the_previous_margin_payload():
    """★ D6 (12c-0 shipped-code review, finding 3). The HTTP route resets
    `last_reserve_margin` before a solve; `run_simulation` called directly —
    the loops' path — did not, so after a margin run a margin-less coupling
    run left the previous payload on `/results/reserve_margin`: a standard
    the plan the loop built never met (observed live by the review: the
    stale stash still read the 1.25-scaled 2035 peak after a no-scaler run).
    Cleared in `run_simulation`, the one place every solve passes through.

    Bite (verified): drop the `_emit_state(last_reserve_margin=None)`.
    """
    import queue

    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    n = two_period_network()
    PyPSAService.set_network(n)
    sink: dict = {}
    upd = lambda **kw: sink.update(kw)  # noqa: E731
    with_margin = SolverConfig(multi_investment_periods=True, reserve_margin=0.15)
    status, cond = run_simulation(with_margin, n, PyPSAService.get_lock(),
                                  threading.Event(), queue.SimpleQueue(), state_update=upd)
    assert status in ("ok", "optimal"), (status, cond)
    assert sink.get("last_reserve_margin"), "the margin solve must publish a payload"
    without = SolverConfig(multi_investment_periods=True)
    status, cond = run_simulation(without, n, PyPSAService.get_lock(),
                                  threading.Event(), queue.SimpleQueue(), state_update=upd)
    assert status in ("ok", "optimal"), (status, cond)
    assert "last_reserve_margin" in sink and sink["last_reserve_margin"] is None
