"""Island steady state by control mode, I4 (plan 2026-10-07-campus-island-operation).

The campus opens its PCC at a chosen hour. Grid-forming units (GFM droop,
VSM) and gensets become voltage sources behind their virtual droop
reactance and share the lost import by droop; grid-following units keep
their control law. The result is a steady-state screening.

Oracles, each worked by hand:
* droop sharing: each reference takes ΔP_AC * K_i / ΣK, with
  K = P_n / (R * f0) and Δf = -ΔP_AC / ΣK;
* a reference at its P limit is held there and the rest is shared by the
  others (the per-unit gate: every unsaturated reference sits at the one Δf);
* an isochronous genset is the only slack, so Δf = 0 exactly;
* frequency-watt has no response inside its deadband and K*(|Δf| - db)
  outside it;
* droop and VSM with the same droop give the same steady state;
* Q laws land on their curves; a fixed cos phi gives Q = P * tan phi;
* Q-V droop through the virtual reactance shares Q in proportion to
  1 / k_q at P ~ 0, and converges on very short ties.
"""
import copy
import math

import numpy as np
import pandapower as pp
import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import island_flow as IF
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_island_schema import genset, gfm_bess, vsm_bess

F0 = 50.0


def spec(load=25.0, gen_island=None, bess_island=None, pv_island=None):
    """test_campus's campus: 110 kV PCC, 2 x 40 MVA to MV1, a cable to MV2;
    DC_LOAD on MV2, BESS1 (20 MW) and PV1 (15 MW) on MV1, GEN1 (10 MW) on MV2."""
    s = campus_spec()
    u = s["campus"]["units"]
    u["DC_LOAD"]["p_mw"] = t(max(load, 50.0))
    u["BESS1"]["island"] = bess_island or gfm_bess()
    u["GEN1"]["island"] = gen_island or genset()
    if pv_island:
        u["PV1"]["island"] = pv_island
    return s


def rows(load=25.0, pv=10.0, gen=5.0, bess=0.0):
    return pd.DataFrame({"unit_id": ["DC_LOAD", "BESS1", "PV1", "GEN1"],
                         "p_mw": [-load, bess, pv, gen], "status": [1, 1, 1, 1]})


def K(p_mw, droop_pct=4.0):
    return p_mw / (droop_pct / 100.0 * F0)


def unit(res, uid):
    return res.units.set_index("unit_id").loc[uid]


# ── droop sharing ───────────────────────────────────────────────────────────

def test_two_references_share_the_lost_import_by_their_droop_gains():
    camp = build_campus(spec())
    res = IF.island_flow(camp, rows(load=25.0))
    assert res.viable, res.reason
    b, g = unit(res, "BESS1"), unit(res, "GEN1")
    kb, kg = K(20.0), K(10.0)
    dp = res.delta_p_ac_mw
    assert dp == pytest.approx((b.p_mw - b.p0_mw) + (g.p_mw - g.p0_mw), abs=1e-6)
    assert b.p_mw - b.p0_mw == pytest.approx(dp * kb / (kb + kg), rel=1e-4)
    assert g.p_mw - g.p0_mw == pytest.approx(dp * kg / (kb + kg), rel=1e-4)
    assert res.df_hz == pytest.approx(-dp / (kb + kg), rel=1e-4)
    # the lost import is about 10 MW (25 - 10 PV - 5 genset) plus losses
    assert 10.0 < dp < 10.5
    assert res.label == "steady-state screening"


def test_droop_and_vsm_with_the_same_droop_give_the_same_steady_state():
    a = IF.island_flow(build_campus(spec(bess_island=gfm_bess())), rows())
    b = IF.island_flow(build_campus(spec(bess_island=vsm_bess())), rows())
    assert a.df_hz == pytest.approx(b.df_hz, abs=1e-9)
    pd.testing.assert_series_equal(a.units.set_index("unit_id")["p_mw"],
                                   b.units.set_index("unit_id")["p_mw"])


def test_a_reference_at_its_p_limit_is_held_and_the_other_takes_the_rest():
    # lost import ~20 MW: by droop the genset would reach 5 + 6.7 > 10 MW
    res = IF.island_flow(build_campus(spec()), rows(load=35.0))
    assert res.viable, res.reason
    g, b = unit(res, "GEN1"), unit(res, "BESS1")
    assert g.saturated == "p_limit" and g.p_mw == pytest.approx(10.0, abs=1e-6)
    assert b.saturated == "none"
    assert res.df_hz == pytest.approx(-(b.p_mw - b.p0_mw) / K(20.0), rel=1e-4)


def test_the_per_unit_gate_holds_on_a_saturating_case():
    res = IF.island_flow(build_campus(spec()), rows(load=35.0))
    gate = IF.check_gate(res)
    assert gate["ok"], gate


def test_when_every_grid_forming_source_is_at_its_limit_the_island_is_refused():
    res = IF.island_flow(build_campus(spec(load=60.0)), rows(load=60.0))
    assert not res.viable
    assert "every grid-forming source" in res.reason


def test_an_isochronous_genset_takes_the_whole_deficit_and_frequency_holds():
    iso = genset()
    iso["governor"] = "isochronous"
    del iso["droop_pct"]
    res = IF.island_flow(build_campus(spec(gen_island=iso)), rows(load=18.0))
    assert res.viable, res.reason
    assert res.df_hz == 0.0
    b, g = unit(res, "BESS1"), unit(res, "GEN1")
    assert b.p_mw == pytest.approx(b.p0_mw, abs=1e-6)
    assert g.p_mw - g.p0_mw == pytest.approx(res.delta_p_ac_mw, abs=1e-6)


def test_when_the_isochronous_genset_saturates_the_droop_units_take_over():
    iso = genset()
    iso["governor"] = "isochronous"
    del iso["droop_pct"]
    res = IF.island_flow(build_campus(spec(gen_island=iso)), rows(load=30.0))
    g, b = unit(res, "GEN1"), unit(res, "BESS1")
    assert g.saturated == "p_limit"
    assert res.df_hz == pytest.approx(-(b.p_mw - b.p0_mw) / K(20.0), rel=1e-4)
    assert res.df_hz < 0


def test_an_island_with_no_grid_forming_source_is_refused():
    s = spec()
    del s["campus"]["units"]["GEN1"]["island"]         # a genset without island data stays PQ
    s["campus"]["units"]["BESS1"]["island"] = {"control": "gfl_pq", "pf_rated": t(0.95)}
    res = IF.island_flow(build_campus(s), rows())
    assert not res.viable and "no reference" in res.reason


def test_a_unit_that_is_not_online_does_not_form_the_island():
    res = IF.island_flow(build_campus(spec()), rows(), online={"BESS1", "PV1", "DC_LOAD"})
    assert res.viable, res.reason
    assert unit(res, "GEN1").role == "offline"
    # the offline genset's 5 MW is lost too: about 25 - 10 PV = 15 MW plus losses
    assert 15.0 < res.delta_p_ac_mw < 15.6
    b = unit(res, "BESS1")
    assert res.df_hz == pytest.approx(-(b.p_mw - b.p0_mw) / K(20.0), rel=1e-4)


# ── grid-following laws ─────────────────────────────────────────────────────

def fw(db=0.2, k=2.0, limit=5.0):
    return {"control": "gfl_fw", "pf_rated": t(0.95), "fw_k_mw_per_hz": t(k), "fw_deadband_hz": t(db),
            "fw_delay_s": t(0.5), "fw_ramp_mw_per_s": t(1.0), "fw_p_limit_mw": t(limit)}


def test_frequency_watt_does_nothing_inside_its_deadband():
    res = IF.island_flow(build_campus(spec(pv_island=fw(db=5.0))), rows())
    pv = unit(res, "PV1")
    assert pv.p_mw == pytest.approx(pv.p0_mw, abs=1e-9)


def with_battery2(block, p_mw=0.0, **kw):
    """The campus with a second battery (15 MW) on MV1 that runs ``block``."""
    s = spec()
    u = s["campus"]["units"]
    u["BESS2"] = {**copy.deepcopy(u["BESS1"]), "p_mw": t(15.0), "s_mva": t(16.5), "island": block}
    r = pd.concat([rows(**kw), pd.DataFrame({"unit_id": ["BESS2"], "p_mw": [p_mw], "status": [1]})])
    return IF.island_flow(build_campus(s), r)


def test_frequency_watt_responds_beyond_its_deadband_at_the_common_frequency():
    res = with_battery2(fw(db=0.2, k=2.0))
    b2 = unit(res, "BESS2")
    expected = -2.0 * math.copysign(1.0, res.df_hz) * max(0.0, abs(res.df_hz) - 0.2)
    assert b2.p_mw - b2.p0_mw == pytest.approx(expected, abs=1e-4)
    assert b2.p_mw > b2.p0_mw                          # under-frequency: it raises output
    assert IF.check_gate(res)["ok"]


def test_solar_with_frequency_watt_does_not_rise_above_its_dispatch():
    res = IF.island_flow(build_campus(spec(pv_island=fw(db=0.0, k=2.0))), rows())
    assert res.df_hz < -0.1
    assert unit(res, "PV1").p_mw == pytest.approx(10.0, abs=1e-9)
    assert IF.check_gate(res)["ok"]


@pytest.mark.parametrize("pv,falls_to", [(0.0, 0.0), (0.2, 0.0), (6.0, None)])
def test_solar_with_frequency_watt_curtails_to_zero_and_not_below(pv, falls_to):
    """The genset's 5 MW are more than the 2 MW load: the frequency rises. At
    6 MW the solar still has room and sits on its law; at 0 and 0.2 MW it
    stops at 0 MW and the references take the rest."""
    res = IF.island_flow(build_campus(spec(pv_island=fw(db=0.0, k=2.0))), rows(load=2.0, pv=pv))
    assert res.viable and res.df_hz > 0.1
    p = unit(res, "PV1").p_mw
    assert p == pytest.approx(pv - 2.0 * res.df_hz if falls_to is None else falls_to, abs=1e-4)
    b, g = unit(res, "BESS1"), unit(res, "GEN1")
    assert b.p_mw + g.p_mw + p == pytest.approx(2.0, abs=0.05)       # the load, and small losses
    assert IF.check_gate(res)["ok"]


def test_a_fixed_power_factor_gives_q_equal_p_tan_phi():
    res = IF.island_flow(build_campus(spec(pv_island={"control": "gfl_pf", "pf_rated": t(0.95),
                                                       "cos_phi": t(0.9)})), rows())
    pv = unit(res, "PV1")
    assert pv.q_mvar == pytest.approx(pv.p_mw * math.tan(math.acos(0.9)), rel=1e-6)


def test_a_q_u_unit_lands_on_its_curve():
    curve = [[0.95, 0.5], [1.05, -0.5]]                 # sloped everywhere: no dead band to hide in
    res = IF.island_flow(build_campus(spec(pv_island={"control": "gfl_qu", "pf_rated": t(0.95),
                                                       "qu_points": t(curve)})), rows())
    pv = unit(res, "PV1")
    v = float(res.bus.set_index("bus").at["MV1", "vm_pu"])
    xs, ys = [p[0] for p in curve], [p[1] for p in curve]
    expected = 16.5 * float(pd.Series(ys, index=xs).reindex(sorted(set(xs) | {v})).interpolate("index").at[v])
    assert pv.q_mvar == pytest.approx(expected, abs=1e-3)
    assert abs(pv.q_mvar) > 0.05


# ── Q-V droop through the virtual reactance ────────────────────────────────

def two_gfm(tie_x_ohm_per_km, q1=4.0, q2=8.0):
    """Two equal GFM batteries on two MV buses joined by a short tie, sharing a
    mostly reactive load. P is near zero, where x_v sharing is exact."""
    b1, b2 = gfm_bess(), gfm_bess()
    b1["q_droop_pct"], b2["q_droop_pct"] = t(q1), t(q2)
    return {"campus": {
        "name": "TWO_GFM", "f_hz": 50,
        "pcc": {"bus": "PCC", "vn_kv": 20.0, "vm_pu": t(1.0), "sk_max_mva": t(300.0),
                "sk_min_mva": t(200.0), "rx_max": t(0.1), "rx_min": t(0.1)},
        "buses": {"A": {"vn_kv": 20.0}, "B": {"vn_kv": 20.0}},
        "cables": {
            "FEED": {"from_bus": "PCC", "to_bus": "A", "length_km": t(1.0), "r_ohm_per_km": t(0.1),
                     "x_ohm_per_km": t(0.1), "c_nf_per_km": t(0.0), "max_i_ka": t(2.0)},
            "TIE": {"from_bus": "A", "to_bus": "B", "length_km": t(1.0), "r_ohm_per_km": t(0.0001),
                    "x_ohm_per_km": t(tie_x_ohm_per_km), "c_nf_per_km": t(0.0), "max_i_ka": t(2.0)},
        },
        "units": {
            "LOAD": {"kind": "load", "bus": "A", "p_mw": t(1.0), "pf": t(0.1)},
            "B1": {"kind": "bess", "bus": "A", "p_mw": t(20.0), "e_mwh": t(20.0), "s_mva": t(22.0),
                   "k_sc": t(1.2), "rx_sc": t(0.1), "island": b1},
            "B2": {"kind": "bess", "bus": "B", "p_mw": t(20.0), "e_mwh": t(20.0), "s_mva": t(22.0),
                   "k_sc": t(1.2), "rx_sc": t(0.1), "island": b2},
        }}}


def two_rows():
    return pd.DataFrame({"unit_id": ["LOAD", "B1", "B2"], "p_mw": [-1.0, 0.0, 0.0], "status": [1, 1, 1]})


@pytest.mark.parametrize("tie_x", [0.4, 0.04])      # ohm: 0.001 and 0.0001 pu on a 1 MVA base
def test_q_v_droop_shares_reactive_power_through_x_v_and_converges_on_short_ties(tie_x):
    """At P ~ 0 each unit's Q goes as 1 / (its x_v + the tie between it and
    the load), on the unit base S_n = 22 MVA: x_v1 = 0.04, x_v2 = 0.08, and the
    tie is tie_x / (20 kV^2 / 22 MVA). With no tie the ratio is 1/k_q, 2.0."""
    res = IF.island_flow(build_campus(two_gfm(tie_x)), two_rows())
    assert res.viable, res.reason
    q1, q2 = unit(res, "B1").q_mvar, unit(res, "B2").q_mvar
    x_tie = tie_x / (20.0 ** 2 / 22.0)
    assert q1 / q2 == pytest.approx((0.08 + x_tie) / 0.04, rel=0.01)


# ── steep Q(U) curves on a weak bus: the loop that jumps between two values ─

#: The curve of the hydrogen hub's solar and wind farms.
HUB_CURVE = [[0.9, 0.33], [0.97, 0.0], [1.03, 0.0], [1.1, -0.33]]
#: No curve the schema takes: at 0.97 pu it drops from full to minus full.
STEP = [[0.9, 0.33], [0.97, 0.33], [0.97, -0.33], [1.1, -0.33]]

#: The default weak hub by hand: U, the solar's Q and the battery's Q from
#: ``bisect_u``'s balance, worked out once without pandapower.
HUB_U, HUB_Q_PV, HUB_Q_B = 0.96645803, 4.17446430, 18.45184592


def weak_hub(load_mw=90.0, load_mvar=22.0, pv_mva=250.0, curve=HUB_CURVE):
    """A 22 MVA grid-forming battery holds bus A alone, with ``pv_mva`` of
    solar on the Q(U) ``curve``: far more Q per volt than the battery has."""
    s = two_gfm(0.4)
    u = s["campus"]["units"]
    del u["B2"]
    u["LOAD"].update(p_mw=t(load_mw), pf=t(math.cos(math.atan(load_mvar / load_mw))))
    u["PV"] = {"kind": "pv", "bus": "A", "p_mw": t(0.9 * pv_mva), "s_mva": t(pv_mva), "k_sc": t(1.1), "rx_sc": t(0.1),
               "island": {"control": "gfl_qu", "pf_rated": t(0.95), "qu_points": t(curve)}}
    return s


def weak_rows(load_mw=90.0, pv_mw=None):
    """The solar carries all but 2 MW of the load."""
    pv_mw = load_mw - 2.0 if pv_mw is None else pv_mw
    return pd.DataFrame({"unit_id": ["LOAD", "B1", "PV"], "p_mw": [-load_mw, 0.0, pv_mw], "status": [1, 1, 1]})


def on_curve(curve, u):
    return float(np.interp(u, [p[0] for p in curve], [p[1] for p in curve]))


def bisect_u(load_mvar=22.0, pv_mva=250.0, curve=HUB_CURVE):
    """``(U, Q of the solar, Q of the battery)`` without any load flow: 1 pu
    behind x_v = 0.04 pu on 22 MVA feeds the bus, so it delivers
    Q(U) = (sqrt(U^2 - (P x)^2) - U^2) / x; the balance with the load and the
    curve is bisected on U. The battery's Q is the one behind x_v, as in
    ``IslandFlow.units``: the bus's share plus x * I^2."""
    x, sn, p = 0.04, 22.0, 2.0 / 22.0

    def surplus(u):
        return sn * (math.sqrt(u * u - (p * x) ** 2) - u * u) / x + pv_mva * on_curve(curve, u) - load_mvar

    lo, hi = 0.9, 1.1
    assert surplus(lo) > 0 > surplus(hi)
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if surplus(mid) > 0 else (lo, mid)
    q_pv = pv_mva * on_curve(curve, lo)
    q = (load_mvar - q_pv) / sn
    return lo, q_pv, sn * (q + x * (p * p + q * q) / (lo * lo))


def passes(monkeypatch):
    """The ``damped`` flag of every pass ``island_flow`` makes."""
    seen, solve = [], IF._solve

    def spy(*a, damped, **k):
        seen.append(damped)
        return solve(*a, damped=damped, **k)
    monkeypatch.setattr(IF, "_solve", spy)
    return seen


def assert_same_flow(a, b):
    assert (a.viable, a.reason, a.df_hz, a.delta_p_ac_mw, a.sync) == (b.viable, b.reason, b.df_hz, b.delta_p_ac_mw, b.sync)
    for table in ("units", "bus", "trafo", "line"):
        pd.testing.assert_frame_equal(getattr(a, table), getattr(b, table), check_exact=True)


def test_a_state_that_jumped_between_two_q_values_lands_on_the_bisected_voltage(monkeypatch):
    flows, run = [], pp.runpp
    monkeypatch.setattr(IF.pp, "runpp", lambda *a, **k: (flows.append(1), run(*a, **k))[1])
    res = IF.island_flow(build_campus(weak_hub()), weak_rows())
    assert res.viable, res.reason
    assert IF.check_gate(res)["ok"]
    u, q_pv, q_b = bisect_u()
    assert (u, q_pv, q_b) == pytest.approx((HUB_U, HUB_Q_PV, HUB_Q_B), abs=1e-5)
    assert 0.9 < u < 0.97                               # on the slope, not in the dead band
    assert float(res.bus.set_index("bus").at["A", "vm_pu"]) == pytest.approx(u, abs=1e-6)
    assert unit(res, "PV").q_mvar == pytest.approx(q_pv, abs=1e-4)
    assert unit(res, "B1").q_mvar == pytest.approx(q_b, abs=1e-3)
    assert unit(res, "B1").saturated == "none"
    assert len(flows) <= 15                             # the jump is seen at once, not after 60 rounds


def test_two_steep_farms_on_two_buses_both_land_on_their_curves():
    s = weak_hub(pv_mva=150.0)
    s["campus"]["units"]["PV2"] = {**copy.deepcopy(s["campus"]["units"]["PV"]), "bus": "B", "s_mva": t(180.0)}
    r = pd.concat([weak_rows(pv_mw=40.0), pd.DataFrame({"unit_id": ["PV2"], "p_mw": [48.0], "status": [1]})])
    res = IF.island_flow(build_campus(s), r)
    assert res.viable, res.reason
    v = res.bus.set_index("bus")["vm_pu"]
    assert abs(v["A"] - v["B"]) > 1e-4 and IF.check_gate(res)["ok"]
    for uid, bus, sn in (("PV", "A", 150.0), ("PV2", "B", 180.0)):
        assert unit(res, uid).q_mvar == pytest.approx(sn * on_curve(HUB_CURVE, float(v[bus])), abs=1e-4)


def test_a_law_with_no_operating_point_still_says_it_did_not_settle():
    """A curve that drops from +0.33 to -0.33 at 0.97 pu (the schema refuses
    it, so it is put in after the build). More Q lifts the bus over the step,
    less lets it fall below: no voltage meets the law. The damped steps close
    in on 0.97 pu, so only the full law error can tell."""
    camp = build_campus(weak_hub())
    camp.island["units"]["PV"]["values"]["qu_points"] = STEP
    first, _, early = IF._solve(camp, weak_rows(), None, IF.IslandSettings(), damped=False)
    assert "every grid-forming source" in first.reason and early    # nothing confirms that limit
    res = IF.island_flow(camp, weak_rows())
    assert not res.viable and res.reason == "the outer loops did not settle"
    assert IF.check_gate(res)["ok"]                     # no flow, so nothing is off its law


def test_a_state_without_a_load_flow_solution_still_says_so():
    """The battery delivers at most about S_n / (4 x_v) = 137 Mvar; the load
    takes 480 Mvar and the solar can give 82."""
    res = IF.island_flow(build_campus(weak_hub(load_mvar=480.0)), weak_rows())
    assert not res.viable and res.reason == "the island load flow did not converge"


def test_a_current_limit_reached_only_before_q_settled_does_not_stick():
    """With no Q from the solar yet, the battery would carry the load's whole
    30 Mvar, past its 1.2 * 22 MVA. Once the solar follows its curve it
    carries less than 1.2 * 22 * U, so it is not at its limit."""
    camp, r = build_campus(weak_hub(load_mvar=30.0)), weak_rows()
    first, _, early = IF._solve(camp, r, None, IF.IslandSettings(), damped=False)
    assert "every grid-forming source" in first.reason and early
    res = IF.island_flow(camp, r)
    u, _, q_b = bisect_u(load_mvar=30.0)
    assert math.hypot(2.0, q_b) < 1.2 * 22.0 * u
    assert unit(res, "B1").saturated == "none"
    assert unit(res, "B1").q_mvar == pytest.approx(q_b, abs=1e-3)


def test_a_current_limit_the_settled_flow_still_exceeds_stays(monkeypatch):
    seen = passes(monkeypatch)
    res = IF.island_flow(build_campus(weak_hub(load_mw=50.0, load_mvar=33.0, pv_mva=60.0)), weak_rows(load_mw=50.0))
    assert seen == [False, True]
    assert not res.viable and "every grid-forming source" in res.reason


@pytest.mark.parametrize("pv_mva", [16.5, 60.0])
def test_a_case_that_settles_undamped_is_returned_unchanged_from_one_pass(monkeypatch, pv_mva):
    """60 MVA on this curve swings around its answer on the way in, and still
    settles by itself: it is not damped."""
    camp = build_campus(weak_hub(load_mw=15.0, load_mvar=21.0, pv_mva=pv_mva))
    r = weak_rows(load_mw=15.0)
    seen = passes(monkeypatch)
    res = IF.island_flow(camp, r)
    assert seen == [False] and res.viable
    monkeypatch.undo()
    assert_same_flow(res, IF._solve(camp, r, None, IF.IslandSettings(), damped=False)[0])


@pytest.mark.parametrize("pv_mva,u_mv1,q_pv", [(80.0, 0.9945, 4.43), (100.0, 0.9951, 4.92), (150.0, 0.9961, 5.78)])
def test_a_large_solar_plant_on_a_curve_without_a_flat_part_does_not_refuse_the_island(pv_mva, u_mv1, q_pv):
    """``u_mv1`` and ``q_pv`` come from a bisection on the plant's Q at a fixed
    power factor, where no loop on the curve runs. At 80 MVA the hour used to
    "not settle"; from 100 MVA it "could not carry the hour"."""
    curve = [[0.95, 0.5], [1.05, -0.5]]
    s = spec(pv_island={"control": "gfl_qu", "pf_rated": t(0.95), "qu_points": t(curve)})
    s["campus"]["units"]["PV1"].update(p_mw=t(pv_mva / 1.1), s_mva=t(pv_mva))
    s["campus"]["units"]["DC_LOAD"]["pf"] = t(0.9)
    for c in s["campus"]["cables"].values():
        c["max_i_ka"] = t(3.0)
    res = IF.island_flow(build_campus(s), rows())
    assert res.viable, res.reason
    u = res.bus.set_index("bus").at["MV1", "vm_pu"]
    assert u == pytest.approx(u_mv1, abs=1e-4)
    assert unit(res, "PV1").q_mvar == pytest.approx(q_pv, abs=1e-2)
    assert unit(res, "PV1").q_mvar == pytest.approx(pv_mva * on_curve(curve, u), abs=1e-4)
    assert (res.units["saturated"] == "none").all()


def test_a_limit_taken_too_early_does_not_fix_the_p_and_q_the_source_holds():
    """Both passes hold B1 at its current limit. The first took it while Q
    still moved, and froze the P/Q split of that moment. On the settled flow
    the split is the one B1 has where it reaches the limit."""
    camp, r = two_batteries_case(60.0, 5.0, i_max=1.2, pv_mw=70.0)
    first, _, early = IF._solve(camp, r, None, IF.IslandSettings(), damped=False)
    free = IF.island_flow(*two_batteries_case(60.0, 5.0, i_max=50.0, pv_mw=70.0))
    res = IF.island_flow(camp, r)
    assert early and first.units["saturated"].equals(res.units["saturated"])
    b, f, wrong = unit(res, "B1"), unit(free, "B1"), unit(first, "B1")
    assert b.saturated == "current_limit"
    assert b.p_mw / b.q_mvar == pytest.approx(f.p_mw / f.q_mvar, rel=1e-4)
    assert abs(wrong.p_mw / wrong.q_mvar - f.p_mw / f.q_mvar) > 0.01
    assert first.df_hz == pytest.approx(-0.85742, abs=1e-4)
    assert res.df_hz == pytest.approx(-0.80286, abs=1e-4)
    # the damped pass takes no limit before the laws have settled
    assert IF._solve(camp, r, None, IF.IslandSettings(), damped=True)[1:] == (True, False)


def test_an_answer_on_an_early_limit_does_not_stand_when_the_second_pass_runs_out_of_rounds():
    """BESS1 is past its current limit with or without the solar's small Q,
    and each pass has 12 rounds: enough for the first, which took
    the limit while Q still moved, not for the second. Nothing confirms the
    limit, so the hour did not settle."""
    s = spec(pv_island={"control": "gfl_qu", "pf_rated": t(0.95), "qu_points": t(HUB_CURVE)})
    s["campus"]["units"]["DC_LOAD"]["pf"] = t(0.42)
    camp, few = build_campus(s), IF.IslandSettings(max_iter=12)
    first, settled, early = IF._solve(camp, rows(load=22.0), None, few, damped=False)
    assert settled and early and "overload" in first.reason
    res = IF.island_flow(camp, rows(load=22.0), settings=few)
    assert not res.viable and res.reason == "the outer loops did not settle"


def genset_hub(curve):
    """The weak hub held by a 12.5 MVA genset, which has no current limit."""
    s = weak_hub(load_mvar=15.0)
    u = s["campus"]["units"]
    del u["B1"]
    u["G"] = {**copy.deepcopy(campus_spec()["campus"]["units"]["GEN1"]), "bus": "A", "island": genset()}
    camp = build_campus(s)
    camp.island["units"]["PV"]["values"]["qu_points"] = curve
    return camp, pd.DataFrame({"unit_id": ["LOAD", "G", "PV"], "p_mw": [-90.0, 0.0, 88.0], "status": [1, 1, 1]})


def test_an_overshoot_that_leaves_the_load_flow_without_a_solution_is_solved_again():
    camp, r = genset_hub([[0.9, 1.0], [0.97, 0.0], [1.03, 0.0], [1.1, -1.0]])
    first, _, early = IF._solve(camp, r, None, IF.IslandSettings(), damped=False)
    assert first.reason == "the island load flow did not converge" and not early
    res = IF.island_flow(camp, r)
    assert res.viable, res.reason
    assert IF.check_gate(res)["ok"]


def test_a_first_answer_without_an_early_limit_keeps_its_reason():
    camp, r = genset_hub([[0.9, 0.45], [0.97, 0.45], [0.97, -0.45], [1.1, -0.45]])
    assert IF._solve(camp, r, None, IF.IslandSettings(), damped=True)[0].reason == "the outer loops did not settle"
    assert IF.island_flow(camp, r).reason == "the island load flow did not converge"


def two_batteries_case(load_mvar, q2, i_max, tie=0.04, pv_mw=88.0):
    s = two_gfm(tie, q2=q2)
    u, w = s["campus"]["units"], weak_hub(load_mvar=load_mvar, pv_mva=100.0)["campus"]["units"]
    u["LOAD"], u["PV"] = w["LOAD"], w["PV"]
    u["G"] = {**copy.deepcopy(campus_spec()["campus"]["units"]["GEN1"]), "bus": "A", "island": genset()}
    for b in ("B1", "B2"):
        u[b]["island"]["i_max_pu"] = t(i_max)
    r = pd.DataFrame({"unit_id": ["LOAD", "B1", "B2", "PV", "G"], "p_mw": [-90.0, 0.0, 0.0, pv_mw, 0.0], "status": 1})
    return build_campus(s), r


def two_batteries_and_a_genset(*args, **kw):
    return IF.island_flow(*two_batteries_case(*args, **kw))


@pytest.mark.parametrize("load_mvar,q2,over", [(88.0, 4.0, ["B1", "B2"]), (82.0, 5.0, ["B1"])])
def test_two_genuine_current_limits_are_found_together_or_one_after_the_other(load_mvar, q2, over):
    """``over``: the batteries past 1.2 * 22 MVA * U at the point where the
    laws settle with no limit in the way. With q2 = 5 % B2 stays below it
    there, and goes over only once B1 is held."""
    free = two_batteries_and_a_genset(load_mvar, q2, i_max=50.0)
    v = free.bus.set_index("bus")["vm_pu"]
    assert (free.units["saturated"] == "none").all()
    assert [b for b, bus in (("B1", "A"), ("B2", "B"))
            if math.hypot(unit(free, b).p_mw, unit(free, b).q_mvar) > 1.2 * 22.0 * v[bus]] == over
    res = two_batteries_and_a_genset(load_mvar, q2, i_max=1.2)
    assert unit(res, "B1").saturated == unit(res, "B2").saturated == "current_limit"
    assert unit(res, "G").saturated == "none"
    assert IF.check_gate(res)["ok"]


def test_a_false_limit_does_not_stick_when_both_passes_end_with_the_same_words():
    """Both passes call B1 and the genset overloaded, but only the first holds
    B1 at its limit."""
    res = two_batteries_and_a_genset(60.0, 4.0, i_max=1.2, tie=0.4)
    assert res.reason == "overload: unit B1, unit G"
    assert (res.units["saturated"] == "none").all() and IF.check_gate(res)["ok"]


def test_an_early_limit_is_still_remembered_after_a_later_one():
    """The first limit is taken while Q still moves, the last one is not. The
    first pass then finds every source at its limit, which is false: the
    genset has room."""
    camp, r = two_batteries_case(110.0, 8.0, i_max=1.2, tie=0.4, pv_mw=70.0)
    first, settled, early = IF._solve(camp, r, None, IF.IslandSettings(), damped=False)
    assert settled and early and "every grid-forming source" in first.reason
    res = IF.island_flow(camp, r)
    assert res.reason.startswith("voltage out of band")
    assert unit(res, "G").saturated == "none" and IF.check_gate(res)["ok"]


def test_a_limit_in_the_middle_of_the_jumping_does_not_break_the_check_for_it():
    """On a curve three times as steep, B2 reaches its limit in the fourth
    round, after two rounds of set-points. The held source is a new row among the set-points, so the rounds
    before it cannot be compared with those after."""
    camp, r = two_batteries_case(82.0, 5.0, i_max=1.6, tie=0.4)
    camp.island["units"]["PV"]["values"]["qu_points"] = [[u, 3.0 * q] for u, q in HUB_CURVE]
    first = IF._solve(camp, r, None, IF.IslandSettings(), damped=False)[0]
    assert first.reason == "the island load flow did not converge"
    res = IF.island_flow(camp, r)
    assert res.reason == "overload: unit B1, unit G"
    assert (res.units["saturated"] == "none").all() and IF.check_gate(res)["ok"]


@pytest.mark.parametrize("w,last,now,share", [
    (1.0, None, 5.0, 1.0),           # first round: the full step
    (1.0, 6.0, -18.0, 0.25),         # overshot: the secant between the two errors
    (0.25, 6.0, 5.0, 0.5),           # closing in from one side: a longer step, at most twice
    (0.25, 6.0, 1.5, 1.0 / 3.0),     # ... or where the secant points
    (0.8, 6.0, 5.0, 1.0),            # ... and never past the full step
    (0.25, 5.0, 6.0, 0.25),          # drifting off: no longer step
    (0.25, 5.0, 5.0, 0.25),
])
def test_the_share_of_the_q_step(w, last, now, share):
    assert IF._q_share(w, last, now) == pytest.approx(share, abs=1e-12)


# ── every source inside its range and its current limit ─────────────────────

@pytest.mark.parametrize("kind,p_n,p0,span", [("bess", 20.0, 3.0, (-20.0, 20.0)), ("genset", 10.0, 3.0, (0.0, 10.0)),
                                              ("pv", 15.0, 3.0, (0.0, 3.0)), ("wind", 15.0, 3.0, (0.0, 3.0)),
                                              ("fuel_cell", 15.0, 3.0, (0.0, 3.0))])
def test_the_range_of_p_is_one_rule_for_the_load_flow_and_the_frequency_study(kind, p_n, p0, span):
    from gridspine.static.frequency import units_from_campus
    assert IF.p_range(kind, p_n, p0) == span
    s = spec(pv_island=gfm_bess())
    if kind in ("wind", "fuel_cell"):
        s["campus"]["units"]["PV1"]["kind"] = kind
    uid, r = {"bess": ("BESS1", rows(bess=3.0)), "genset": ("GEN1", rows(gen=3.0))}.get(kind, ("PV1", rows(pv=3.0)))
    camp = build_campus(s)
    f = next(u for u in units_from_campus(camp, r) if u.name == uid)
    row = unit(IF.island_flow(camp, r), uid)
    assert (f.lo, f.hi) == (row.p_min_mw, row.p_max_mw) == span


@pytest.mark.parametrize("kind", ["pv", "wind", "fuel_cell"])
def test_a_grid_forming_source_other_than_a_battery_does_not_rise_above_its_dispatch(kind):
    """It used to go from 5 to 10.05 MW, power the hour does not have."""
    s = spec(pv_island=gfm_bess())
    s["campus"]["units"]["PV1"]["kind"] = kind
    res = IF.island_flow(build_campus(s), rows(load=25.0, pv=5.0))
    pv, b, g = unit(res, "PV1"), unit(res, "BESS1"), unit(res, "GEN1")
    assert pv.p_mw == pytest.approx(5.0, abs=1e-6) and pv.saturated == "p_limit"
    assert (b.p_mw + g.p_mw) == pytest.approx(20.0, abs=0.5)
    assert IF.check_gate(res)["ok"]


def beside_isochronous(load, i_max=1.0, gen=5.0, bess=20.0):
    iso = genset()
    iso["governor"] = "isochronous"
    del iso["droop_pct"]
    b = gfm_bess()
    b["i_max_pu"] = t(i_max)
    s = spec(gen_island=iso, bess_island=b)
    s["campus"]["units"]["DC_LOAD"]["pf"] = t(0.9)
    return IF.island_flow(build_campus(s), rows(load=load, bess=bess, gen=gen))


def test_a_battery_held_beside_an_isochronous_genset_has_a_current_limit():
    """At 32 MW it carries 21.527 MVA of 21.696, at 35 MW 21.875 of 21.660.
    Beyond the limit it is reduced, the genset takes the rest and the
    frequency holds."""
    below, above = beside_isochronous(32.0), beside_isochronous(35.0)
    b = unit(below, "BESS1")
    assert (b.role, b.saturated) == ("fixed", "none") and b.p_mw == pytest.approx(20.0, abs=1e-6)
    assert math.hypot(b.p_mw, b.q_mvar) == pytest.approx(21.527, abs=1e-3)
    free, b = beside_isochronous(35.0, i_max=1.2), unit(above, "BESS1")
    assert unit(free, "BESS1").saturated == "none"
    assert b.saturated == "current_limit" and b.p_mw < 20.0 - 1e-3
    assert math.hypot(b.p_mw, b.q_mvar) == pytest.approx(b.s_max_mva, abs=1e-4)
    assert above.df_hz == 0.0
    assert unit(above, "GEN1").p_mw > unit(free, "GEN1").p_mw + 1e-3
    assert IF.check_gate(above)["ok"]


def test_when_the_genset_cannot_take_the_rest_the_hour_fails():
    """At 39.5 MW GEN1 carries 9.93 of its 10 MW beside the full battery.
    What the battery gives up at its limit is more than that leaves."""
    free = unit(beside_isochronous(39.5, i_max=1.2), "GEN1")
    assert free.saturated == "none" and free.p_mw == pytest.approx(9.929, abs=1e-3)
    res = beside_isochronous(39.5, i_max=1.0)
    assert not res.viable and "every grid-forming source" in res.reason


@pytest.mark.parametrize("load,pf,bess,gen,pv,i_max,p_mw,s_mva", [
    (10.5, 0.7, -20.0, 5.0, 0.0, 1.0, 0.56, 6.28),       # charging: over its limit until the genset is held
    (20.6, 0.7, 20.0, 8.0, 5.0, 1.0, 15.86, 19.6),       # discharging
    (14.8, 0.5, 20.0, 8.0, 10.0, 1.1, 5.01, 15.2),
])
def test_a_battery_that_takes_over_from_an_isochronous_genset_is_judged_where_it_ends_up(
        load, pf, bess, gen, pv, i_max, p_mw, s_mva):
    """The genset passes its P limit while the battery, still at its
    dispatch, is over its current limit. Held at its limit, the genset leaves
    the balance to the battery, which moves to ``p_mw`` with room to spare."""
    iso, b = genset(), gfm_bess()
    iso["governor"] = "isochronous"
    del iso["droop_pct"]
    b["i_max_pu"] = t(i_max)
    s = spec(gen_island=iso, bess_island=b)
    s["campus"]["units"]["DC_LOAD"]["pf"] = t(pf)
    s["campus"]["units"]["PV1"].update(p_mw=t(40.0), s_mva=t(40.0))
    res = IF.island_flow(build_campus(s), rows(load=load, bess=bess, gen=gen, pv=pv))
    assert res.viable, res.reason
    assert unit(res, "GEN1").saturated == "p_limit"
    b = unit(res, "BESS1")
    assert (b.role, b.saturated) == ("reference", "none")
    assert b.p_mw == pytest.approx(p_mw, abs=0.01)
    assert math.hypot(b.p_mw, b.q_mvar) == pytest.approx(s_mva, abs=0.05)
    assert IF.check_gate(res)["ok"]


def at_the_p_limit(i_max):
    """BESS1 discharges its 20 MW and GEN1's droop takes the rest."""
    b = {**gfm_bess(), "droop_pct": t(0.5)}
    b["i_max_pu"] = t(i_max)
    s = spec(bess_island=b)
    s["campus"]["units"]["DC_LOAD"]["pf"] = t(0.9)
    return IF.island_flow(build_campus(s), rows(load=36.0, bess=18.0))


def test_a_source_held_at_its_p_limit_still_has_a_current_limit():
    free = at_the_p_limit(1.2)
    b = unit(free, "BESS1")
    s = math.hypot(b.p_mw, b.q_mvar)
    v = b.s_max_mva / (1.2 * 22.0)
    assert b.saturated == "p_limit" and b.p_mw == pytest.approx(20.0, abs=1e-6)
    edge = s / (22.0 * v)
    assert unit(at_the_p_limit(edge + 0.002), "BESS1").saturated == "p_limit"
    over = at_the_p_limit(edge - 0.002)
    b = unit(over, "BESS1")
    assert b.saturated == "current_limit"
    # the bus voltage rises with the genset's Q, which gives it room again, but never past 20 MW
    assert b.p_mw == pytest.approx(20.0, abs=1e-6)
    assert math.hypot(b.p_mw, b.q_mvar) == pytest.approx(b.s_max_mva, abs=1e-4)
    assert IF.check_gate(over)["ok"]


def charging_at_the_p_limit(i_max):
    """BESS1 charges with its 20 MW and GEN1 backs off for the rest."""
    b = {**gfm_bess(), "droop_pct": t(0.5)}
    b["i_max_pu"] = t(i_max)
    s = spec(bess_island=b)
    u = s["campus"]["units"]
    u["DC_LOAD"]["pf"] = t(0.3)
    u["PV1"].update(s_mva=t(40.0), p_mw=t(40.0))
    return IF.island_flow(build_campus(s), rows(load=6.0, bess=-18.0, gen=8.0, pv=20.0))


def test_a_charging_battery_is_held_at_its_lower_p_limit_and_at_its_current_limit():
    free = charging_at_the_p_limit(1.2)
    b = unit(free, "BESS1")
    assert b.saturated == "p_limit" and b.p_mw == pytest.approx(-20.0, abs=1e-6)
    assert unit(free, "GEN1").p_mw < 8.0 - 1.0 and free.df_hz > 0
    edge = 1.2 * math.hypot(b.p_mw, b.q_mvar) / b.s_max_mva
    over = charging_at_the_p_limit(edge - 0.002)
    b = unit(over, "BESS1")
    assert b.saturated == "current_limit" and b.p_mw == pytest.approx(-20.0, abs=1e-6)
    assert math.hypot(b.p_mw, b.q_mvar) == pytest.approx(b.s_max_mva, abs=1e-4)
    assert IF.check_gate(free)["ok"] and IF.check_gate(over)["ok"]


# ── verdicts and structure ─────────────────────────────────────────────────

def test_a_voltage_outside_the_band_is_not_viable():
    res = IF.island_flow(build_campus(spec()), rows(),
                         settings=IF.IslandSettings(v_band=(0.9999, 1.0001)))
    assert not res.viable and "voltage" in res.reason


def test_an_overloaded_cable_is_not_viable():
    s = spec()
    s["campus"]["cables"]["CB1"]["max_i_ka"] = t(0.2)
    res = IF.island_flow(build_campus(s), rows())
    assert not res.viable and "overload" in res.reason and "CB1" in res.reason


def test_non_convergence_is_returned_not_raised(monkeypatch):
    def boom(*a, **k):
        raise pp.LoadflowNotConverged("no")
    monkeypatch.setattr(IF.pp, "runpp", boom)
    res = IF.island_flow(build_campus(spec()), rows())
    assert not res.viable and "converge" in res.reason


def test_the_campus_net_is_not_changed():
    camp = build_campus(spec())
    before = copy.deepcopy(camp.net)
    IF.island_flow(camp, rows())
    for table in ("bus", "line", "trafo", "sgen", "load", "ext_grid", "gen"):
        pd.testing.assert_frame_equal(getattr(camp.net, table), getattr(before, table))


def test_the_island_net_keeps_every_campus_branch_and_adds_only_droop_reactances():
    camp = build_campus(spec())
    net = IF.island_net(camp, rows())
    assert not net.ext_grid["in_service"].any()
    pd.testing.assert_frame_equal(net.line, camp.net.line)
    pd.testing.assert_frame_equal(net.trafo, camp.net.trafo)
    assert len(net.impedance) == 2                      # BESS1 and GEN1
    assert set(net.gen["name"]) == {"BESS1", "GEN1"}


def test_the_sync_check_inputs_are_reported():
    res = IF.island_flow(build_campus(spec()), rows())
    assert res.sync["df_hz"] == res.df_hz
    assert res.sync["dv_pu"] == pytest.approx(
        float(res.bus.set_index("bus").at["PCC", "vm_pu"]) - 1.0, abs=1e-12)


def test_a_gfm_beyond_its_current_limit_becomes_a_pq_source_at_that_current():
    """A reactive load (pf 0.45) drives BESS1 (22 MVA, i_max 1.2) past
    1.2 * 22 * V_terminal (25.2 MVA at 0.953 pu), though not past 1.2 * 22 at
    1 pu (26.4): the limit is judged at the terminal voltage, and the source
    then carries exactly that current at the voltage it ends up at. (At pf 0.5
    it runs at about 104 %: an overload, below its limit.)"""
    s = spec()
    s["campus"]["units"]["DC_LOAD"]["pf"] = t(0.45)
    res = IF.island_flow(build_campus(s), rows(load=22.0))
    b = unit(res, "BESS1")
    assert b.saturated == "current_limit"
    v = float(res.bus.set_index("bus").at["MV1", "vm_pu"])
    assert math.hypot(b.p_mw, b.q_mvar) == pytest.approx(1.2 * 22.0 * v, rel=1e-3)


@pytest.mark.parametrize("curve,sign", [([[0.0, 1.0], [0.5, 1.0], [1.0, 0.9]], 1.0),
                                        ([[0.0, -0.95], [1.0, -0.95]], -1.0)])
def test_a_cos_phi_of_p_curve_sets_q_and_a_negative_cos_phi_absorbs(curve, sign):
    res = IF.island_flow(build_campus(spec(pv_island={"control": "gfl_pf", "pf_rated": t(0.95),
                                                       "cosphi_p_points": t(curve)})), rows())
    pv = unit(res, "PV1")
    xs, ys = [p[0] for p in curve], [p[1] for p in curve]
    c = float(pd.Series(ys, index=xs).reindex(sorted(set(xs) | {pv.p_mw / 15.0})).interpolate("index").at[pv.p_mw / 15.0])
    assert pv.q_mvar == pytest.approx(sign * pv.p_mw * math.tan(math.acos(abs(c))), rel=1e-6)


def test_a_ups_keeps_its_battery_dispatch_and_never_forms_the_island():
    s = spec()
    s["campus"]["units"]["UPS1"] = {"kind": "ups", "bus": "MV2", "p_mw": t(20.0), "e_mwh": t(5.0),
                                    "s_mva": t(22.0), "island": {"it_load": ["DC_LOAD"],
                                                                 "walk_in_s": t(15.0), "f_window_hz": t(2.0)}}
    r = pd.concat([rows(), pd.DataFrame({"unit_id": ["UPS1"], "p_mw": [-2.0], "status": [1]})])
    res = IF.island_flow(build_campus(s), r)
    ups = unit(res, "UPS1")
    assert ups.role == "pq" and ups.p_mw == pytest.approx(-2.0)


def test_in_an_exporting_hour_the_battery_absorbs_and_frequency_rises():
    res = IF.island_flow(build_campus(spec()), rows(load=8.0, pv=12.0, gen=2.0))
    assert res.viable, res.reason
    b, g = unit(res, "BESS1"), unit(res, "GEN1")
    assert b.p_mw < 0 and res.df_hz > 0
    assert g.p_mw < g.p0_mw                             # the genset backs off too
    assert b.saturated == "none"
    assert res.df_hz == pytest.approx(-(b.p_mw - b.p0_mw) / K(20.0), rel=1e-4)


def test_frequency_watt_is_capped_at_its_limit():
    res = with_battery2(fw(db=0.0, k=50.0, limit=1.0))
    b2 = unit(res, "BESS2")
    assert b2.p_mw - b2.p0_mw == pytest.approx(1.0, abs=1e-6)
    assert IF.check_gate(res)["ok"]


@pytest.mark.parametrize("damped", [False, True])
def test_a_given_range_holds_the_frequency_response_in_both_passes(damped):
    """An empty battery (E3-02) does not raise its power; without the range the law asks for the 1 MW cap."""
    camp = build_campus(spec(pv_island=fw(db=0.0, k=50.0, limit=1.0)))
    p0 = unit(IF.island_flow(camp, rows()), "PV1").p0_mw
    res, settled, _ = IF._solve(camp, rows(), None, IF.IslandSettings(), damped=damped, p_limits={"PV1": (0.0, p0 + 0.25)})
    assert settled and unit(res, "PV1").p_mw == pytest.approx(p0 + 0.25, abs=1e-6)


def test_the_gate_catches_a_reference_off_the_common_frequency_and_fw_off_its_law():
    res = IF.island_flow(build_campus(spec(pv_island=fw(db=0.2, k=2.0))), rows())
    assert IF.check_gate(res)["ok"]
    bad = copy.deepcopy(res)
    i = bad.units.index[bad.units["unit_id"] == "BESS1"][0]
    bad.units.at[i, "p_mw"] += 1.0
    assert not IF.check_gate(bad)["ok"]
    bad = copy.deepcopy(res)
    i = bad.units.index[bad.units["unit_id"] == "PV1"][0]
    bad.units.at[i, "p_mw"] += 0.5
    assert not IF.check_gate(bad)["ok"]


@pytest.mark.parametrize("uid,column,value,says", [
    ("PV", "q_mvar", 1e-3, "Q off its law"),
    ("PV", "p_mw", 200.0, "outside its range"),
    ("PV", "p_mw", -200.0, "outside its range"),
    ("B1", "q_mvar", 10.0, "beyond its current limit"),
    ("B1", "q_mvar", 7.4, "beyond its current limit"),      # 25.9 MVA: past 1.2 * 22 at 0.966 pu, not at 1 pu
])
def test_the_gate_catches_q_off_the_full_law_and_a_unit_beyond_its_limits(uid, column, value, says):
    res = IF.island_flow(build_campus(weak_hub()), weak_rows())
    assert IF.check_gate(res) == {"ok": True, "problems": []}
    res.units.loc[res.units["unit_id"] == uid, column] += value
    problems = IF.check_gate(res)["problems"]
    assert any(p.startswith(uid) and says in p for p in problems)
    res.units.loc[res.units["unit_id"] == "PV", "q_law_mvar"] = math.nan
    assert any("PV: Q off its law" in p for p in IF.check_gate(res)["problems"])    # no value is no pass


# ── I4b: the grid-connected control-law check ─────────────────────────────

def test_without_island_data_the_control_law_flow_is_todays_campus_flow():
    from gridspine.static.campus_flow import solve_cases
    camp = build_campus(campus_spec())
    today = solve_cases(camp, rows())["intact"]
    law = IF.control_law_flow(camp, rows())
    assert law.converged
    assert law.pcc_p_mw == pytest.approx(today.pcc_p_mw, abs=1e-6)
    assert law.pcc_q_mvar == pytest.approx(today.pcc_q_mvar, abs=1e-6)


def test_grid_connected_a_q_u_unit_follows_its_curve_and_moves_the_pcc_q():
    curve = [[0.95, 0.5], [1.05, -0.5]]
    camp = build_campus(spec(pv_island={"control": "gfl_qu", "pf_rated": t(0.95), "qu_points": t(curve)}))
    law = IF.control_law_flow(camp, rows())
    pv = law.units.set_index("unit_id").loc["PV1"]
    v = float(law.bus.set_index("bus").at["MV1", "vm_pu"])
    assert pv.q_mvar == pytest.approx(16.5 * (0.5 - (v - 0.95) * 10.0), abs=1e-3)


def test_grid_connected_a_gfm_holds_its_dispatched_p_and_its_q_follows_its_droop():
    camp = build_campus(spec())
    law = IF.control_law_flow(camp, rows(bess=3.0))
    b = law.units.set_index("unit_id").loc["BESS1"]
    assert b.p_mw == pytest.approx(3.0, abs=1e-6)
    # Q through x_v = 0.04 pu on 22 MVA from V0 = 1 pu to the terminal: to first order
    # Q = S_n * (V0 - V_t) / x_v
    v = float(law.bus.set_index("bus").at["MV1", "vm_pu"])
    assert b.q_mvar == pytest.approx(22.0 * (1.0 - v) / 0.04, rel=0.05)
    # a genset with island data still runs in power-factor control on the grid
    g = law.units.set_index("unit_id").loc["GEN1"]
    assert g.p_mw == pytest.approx(5.0) and g.q_mvar == pytest.approx(0.0, abs=1e-9)
    assert law.label == "steady-state screening"


def test_a_control_law_flow_that_runs_out_of_rounds_has_not_converged():
    curve = [[0.95, 0.5], [1.05, -0.5]]
    camp = build_campus(spec(pv_island={"control": "gfl_qu", "pf_rated": t(0.95), "qu_points": t(curve)}))
    assert IF.control_law_flow(camp, rows()).converged
    law = IF.control_law_flow(camp, rows(), settings=IF.IslandSettings(max_iter=1))
    assert not law.converged and math.isnan(law.pcc_q_mvar) and law.units.empty
