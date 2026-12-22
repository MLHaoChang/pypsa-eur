"""Reactive power at the PCC and the compensation it needs (C4b).

The requirement keeps the PCC reactive exchange within +-q_limit Mvar, where
q_limit = q_frac * P_ref:
* q_frac is the profile's DCC Art. 15(1)(a) range (0.48 Q/Pmax), or
  tan(acos(pf)) for a power factor the study sets;
* P_ref is the connection capacity.

In an hour outside the band, the campus must supply the difference:
* the inverters first, up to sqrt(S^2 - P^2) each, shared in proportion
  to their headroom;
* the remainder as compensation at the main MV busbar (+ capacitive,
  - inductive).

Load flows are iterated until the PCC sits on the band edge, because
transformer and cable reactive losses move with the flow. The oracle
re-applies the reported Q dispatch to the same network written directly
in pandapower and reads the PCC Q.
"""
import math

import pandas as pd
import pandapower as pp
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static.campus_reactive import (
    ReactiveRequirement,
    compensation_bus,
    reactive_need,
    requirement_from,
    size_compensation,
)
from gridspine.static.campus_flow import SizingCriteria
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import campus_spec, direct_net
from tests.gridspine.test_campus_flow import HOUR, rows


def lowpf_campus(pf=0.85):
    spec = campus_spec()
    spec["campus"]["units"]["DC_LOAD"]["pf"]["value"] = pf
    return build_campus(spec)


def oracle_q(result, hour=HOUR, pf=0.85):
    """PCC Q of the hand-built network with the reported Q dispatch applied."""
    net = direct_net()
    li = net.load.index[net.load["name"] == "DC_LOAD"][0]
    net.load.at[li, "p_mw"] = -hour["DC_LOAD"]
    net.load.at[li, "q_mvar"] = -hour["DC_LOAD"] * math.tan(math.acos(pf))
    for name in ("BESS1", "PV1", "GEN1"):
        i = net.sgen.index[net.sgen["name"] == name][0]
        net.sgen.at[i, "p_mw"] = hour[name]
        net.sgen.at[i, "q_mvar"] = result.unit_q.get(name, 0.0)
    if result.q_comp_mvar:
        mv1 = net.bus.index[net.bus["name"] == "MV1"][0]
        pp.create_sgen(net, mv1, p_mw=0.0, q_mvar=result.q_comp_mvar)
    pp.runpp(net)
    return float(net.res_ext_grid["q_mvar"].iloc[0])


def test_the_requirement_comes_from_the_profile_or_a_study_power_factor():
    profile = load_grid_code("eu_rfg_dcc_ce")
    req = requirement_from(profile, p_ref_mw=50.0)
    assert req.q_limit_mvar == pytest.approx(0.48 * 50.0)
    assert req.clause.startswith("DCC Art. 15(1)(a)") and req.source == "code"
    req = requirement_from(profile, p_ref_mw=50.0, pf=0.95)
    assert req.q_limit_mvar == pytest.approx(50.0 * math.tan(math.acos(0.95)))
    assert req.source == "user" and "0.95" in req.clause
    with pytest.raises(ContractError, match="power factor"):
        requirement_from(profile, p_ref_mw=50.0, pf=1.2)


# SOURCE-FLAG-1: ±48 Mvar at 100 MW is DCC Art. 15(1)(a)'s 48 %; tan(acos 0.95) = 0.32868 by hand.
def test_an_entered_power_factor_names_its_document_or_that_it_has_none():
    profile = load_grid_code("eu_rfg_dcc_ce")
    bare = requirement_from(profile, 100.0, pf=0.95)
    assert bare.q_limit_mvar == pytest.approx(32.868, abs=1e-3)
    assert (bare.source, bare.document) == ("user", None)
    assert "entered by hand, no document named" in bare.clause
    named = requirement_from(profile, 100.0, pf=0.95, document=" Connection agreement 12, clause 4 ")
    assert named.document == "Connection agreement 12, clause 4"
    assert named.document in named.clause and "no document" not in named.clause
    assert requirement_from(profile, 100.0, pf=0.95, document="  ").document is None


def test_an_entered_mvar_stays_when_the_capacity_changes_and_a_power_factor_moves():
    profile = load_grid_code("eu_rfg_dcc_ce")
    assert [requirement_from(profile, p, q_mvar=20.0).q_limit_mvar for p in (100.0, 200.0)] == [20.0, 20.0]
    at_100, at_200 = (requirement_from(profile, p, pf=0.95).q_limit_mvar for p in (100.0, 200.0))
    assert at_200 == pytest.approx(2 * at_100)


@pytest.mark.parametrize("entered", [{"pf": 0.85}, {"q_mvar": 60.0}])
def test_an_entered_value_cannot_widen_the_codes_own_range(entered):
    req = requirement_from(load_grid_code("eu_rfg_dcc_ce"), 100.0, document="Agreement", **entered)
    assert req.q_limit_mvar == pytest.approx(48.0) and req.source == "code"
    assert req.document is None
    assert req.clause.startswith("DCC Art. 15(1)(a)") and "wider" in req.clause


def test_an_entered_value_replaces_a_range_the_profile_only_assumes():
    profile = load_grid_code("us_ieee2800_nerc")
    assert profile["q_range_demand"]["source"] == "assumed"
    req = requirement_from(profile, 100.0, q_mvar=60.0)
    assert (req.q_limit_mvar, req.source) == (60.0, "user")


def _range(source):
    return {"q_range_demand": {"value": 0.4, "clause": "TSO 3.2", "source": source}}


@pytest.mark.parametrize("source", ["code", "extracted", "a word nobody knows"])
def test_only_an_assumed_range_can_be_widened(source):
    req = requirement_from(_range(source), 100.0, q_mvar=60.0)
    assert (req.q_limit_mvar, req.source) == (pytest.approx(40.0), source)
    assert "This range governs" in req.clause
    inside = requirement_from(_range(source), 100.0, q_mvar=30.0)
    assert (inside.q_limit_mvar, inside.source) == (30.0, "user")
    assert "governs" not in inside.clause


def test_an_unconfirmed_range_that_governs_says_that_nobody_confirmed_it():
    words = "Nobody has confirmed this range against the uploaded code yet"
    assert words in requirement_from(_range("extracted"), 100.0, q_mvar=60.0).clause
    assert words not in requirement_from(_range("code"), 100.0, q_mvar=60.0).clause


def test_power_factor_one_means_no_exchange():
    req = requirement_from(load_grid_code("eu_rfg_dcc_ce"), 100.0, pf=1.0)
    assert req.q_limit_mvar == 0.0 and "no reactive exchange" in req.clause


@pytest.mark.parametrize("bad, word", [
    ({"pf": 0.0}, "power factor"), ({"pf": math.nan}, "power factor"), ({"pf": True}, "power factor"),
    ({"pf": "0.95"}, "power factor"),
    ({"q_mvar": 0.0}, "reactive power"), ({"q_mvar": -5.0}, "reactive power"),
    ({"q_mvar": math.inf}, "reactive power"), ({"q_mvar": True}, "reactive power"),
    ({"pf": 0.95, "q_mvar": 20.0}, "both"),
])
def test_a_bad_entered_value_is_refused_by_its_name(bad, word):
    with pytest.raises(ContractError, match=word):
        requirement_from(load_grid_code("eu_rfg_dcc_ce"), 100.0, **bad)


def test_an_hour_inside_the_band_needs_nothing():
    camp = build_campus(campus_spec())
    res = reactive_need(camp, rows(), ReactiveRequirement(q_limit_mvar=30.0, clause="c", source="code"))
    assert res.converged and res.compliant_without
    assert res.q_inverters_mvar == 0.0 and res.q_comp_mvar == 0.0


def test_an_hour_just_outside_the_band_is_corrected():
    camp = lowpf_campus()
    q0 = reactive_need(camp, rows(), ReactiveRequirement(1e6, "c", "code")).q0_mvar
    res = reactive_need(camp, rows(), ReactiveRequirement(0.8 * q0, "c", "code"))
    assert not res.compliant_without
    assert res.q_final_mvar == pytest.approx(0.8 * q0, abs=0.01)


def test_inverters_with_headroom_cover_the_need_and_the_pcc_lands_on_the_band_edge():
    camp = lowpf_campus()
    req = ReactiveRequirement(q_limit_mvar=15.0, clause="c", source="code")
    res = reactive_need(camp, rows(), req)
    assert res.q0_mvar > 15.0 and not res.compliant_without
    assert res.q_comp_mvar == 0.0 and res.q_inverters_mvar > 0.0
    assert res.q_final_mvar == pytest.approx(15.0, abs=0.01)
    assert oracle_q(res) == pytest.approx(res.q_final_mvar, abs=1e-6)
    # each inverter stays inside its circle
    for uid, q in res.unit_q.items():
        u = camp.units.loc[uid]
        p = HOUR[uid]
        assert abs(q) <= math.sqrt(u["s_mva"] ** 2 - p ** 2) + 1e-9


def test_when_the_inverters_run_out_the_rest_is_capacitive_compensation():
    camp = lowpf_campus(pf=0.7)                                  # ~46 Mvar of load Q
    req = ReactiveRequirement(q_limit_mvar=2.0, clause="c", source="code")
    res = reactive_need(camp, rows(), req)
    # GEN1 is at 0 MW in this hour: not running, so it offers no Q
    head = sum(math.sqrt(camp.units.at[u, "s_mva"] ** 2 - HOUR[u] ** 2) for u in ("BESS1", "PV1"))
    assert res.q_inverters_mvar == pytest.approx(head)          # every inverter at its limit
    assert res.q_comp_mvar > 0.0                                 # capacitive
    assert res.q_final_mvar == pytest.approx(2.0, abs=0.01)
    assert oracle_q(res, pf=0.7) == pytest.approx(res.q_final_mvar, abs=1e-6)


def test_an_off_unit_offers_no_reactive_power():
    camp = lowpf_campus(pf=0.8)
    req = ReactiveRequirement(q_limit_mvar=5.0, clause="c", source="code")
    res = reactive_need(camp, rows(status={"PV1": 0}, hour=dict(HOUR, PV1=0.0)), req)
    assert "PV1" not in res.unit_q or res.unit_q["PV1"] == 0.0


def test_a_campus_pushing_reactive_power_out_needs_inductive_compensation():
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["c_nf_per_km"]["value"] = 4000.0      # ~10 Mvar of cable charging
    spec["campus"]["cables"]["CB1"]["length_km"]["value"] = 20.0
    for uid in ("BESS1", "PV1", "GEN1"):
        spec["campus"]["units"][uid]["s_mva"]["value"] = spec["campus"]["units"][uid]["p_mw"]["value"]
    camp = build_campus(spec)
    hour = dict(HOUR, DC_LOAD=-2.0, BESS1=20.0, PV1=15.0, GEN1=10.0)   # all at full P: no headroom
    req = ReactiveRequirement(q_limit_mvar=1.0, clause="c", source="code")
    res = reactive_need(camp, rows(hour=hour), req)
    assert res.q0_mvar < -1.0
    assert res.q_comp_mvar < 0.0                                 # inductive
    assert res.q_final_mvar == pytest.approx(-1.0, abs=0.01)


def test_the_compensation_sits_on_the_low_voltage_side_of_the_pcc_transformers():
    assert compensation_bus(build_campus(campus_spec())) == "MV1"


def test_compensation_is_sized_to_the_worst_hour_in_each_direction_with_margin():
    from gridspine.static.campus_reactive import ReactiveResult
    r = lambda comp, inv: ReactiveResult(True, 0.0, 0.0, inv, comp, {}, False)
    results = {(2030, 1): r(4.0, 2.0), (2030, 5): r(-3.0, 1.0), (2040, 2): r(6.5, 0.0)}
    s = size_compensation(results, SizingCriteria(margin=0.2)).set_index("direction")
    assert s.at["capacitive", "required_mvar"] == pytest.approx(6.5)
    assert s.at["capacitive", "recommended_mvar"] == pytest.approx(math.ceil(6.5 * 1.2))
    assert (s.at["capacitive", "worst_period"], s.at["capacitive", "worst_hour"]) == (2040, 2)
    assert s.at["inductive", "required_mvar"] == pytest.approx(3.0)
    assert s.at["inductive", "recommended_mvar"] == pytest.approx(math.ceil(3.0 * 1.2))


def test_an_idle_genset_or_a_dark_pv_offers_nothing_but_an_idle_battery_does():
    camp = lowpf_campus(pf=0.8)
    req = ReactiveRequirement(q_limit_mvar=5.0, clause="c", source="code")
    hour = dict(HOUR, PV1=0.0, GEN1=0.0, BESS1=0.0)
    res = reactive_need(camp, rows(hour=hour), req)
    assert set(res.unit_q) == {"BESS1"}
    assert abs(res.q_inverters_mvar) <= 22.0 + 1e-9               # the battery's S alone


# --------------------------------------------------------------------------
# installed compensation is dispatched after the inverters (C8)
# --------------------------------------------------------------------------

DARK = {"BESS1": 0, "PV1": 0, "GEN1": 0}          # every inverter off: no headroom at all
DARK_HOUR = dict(HOUR, BESS1=0.0, PV1=0.0, GEN1=0.0)


def comp_campus(*entries, pf=0.85):
    spec = campus_spec()
    spec["campus"]["units"]["DC_LOAD"]["pf"]["value"] = pf
    spec["campus"]["compensation"] = list(entries)
    return build_campus(spec)


def dark_net(pf=0.85):
    """The hand-built campus at the dark hour: the load alone, every unit off."""
    net = direct_net()
    li = net.load.index[net.load["name"] == "DC_LOAD"][0]
    net.load.at[li, "p_mw"] = 45.0
    net.load.at[li, "q_mvar"] = 45.0 * math.tan(math.acos(pf))
    net.sgen["in_service"] = False
    return net


def test_a_capacitor_bank_switches_the_fewest_steps_that_bring_the_pcc_into_the_band():
    lim, n_steps, per_step = 15.0, 6, 4.0
    camp = comp_campus({"name": "CAP1", "bus": "MV1", "kind": "capacitor_bank",
                        "q_mvar": {"value": n_steps * per_step, "source": "assumed"}, "steps": n_steps})
    res = reactive_need(camp, rows(hour=DARK_HOUR, status=DARK), ReactiveRequirement(lim, "c", "code"),
                        residual=False)
    # brute force over the step counts on the hand-built network
    ref = dark_net()
    sh = pp.create_shunt(ref, ref.bus.index[ref.bus["name"] == "MV1"][0], q_mvar=-per_step, step=0, max_step=n_steps)
    q_at = {}
    for k in range(n_steps + 1):
        ref.shunt.at[sh, "step"] = k
        pp.runpp(ref)
        q_at[k] = float(ref.res_ext_grid["q_mvar"].iloc[0])
    fewest = min(k for k, q in q_at.items() if abs(q) <= lim)
    assert 1 < fewest < n_steps                                  # the case is not trivial
    assert res.q0_mvar == pytest.approx(q_at[0], abs=1e-6) and not res.compliant_without
    assert res.dispatch["CAP1"]["steps"] == fewest
    assert res.q_final_mvar == pytest.approx(q_at[fewest], abs=1e-6)
    assert res.q_comp_mvar == 0.0 and res.q_inverters_mvar == 0.0
    assert res.dispatch["CAP1"]["q_mvar"] > 0                       # capacitive, reported + like q_comp
    assert res.setpoints == {"sgen_q": {}, "shunt_step": {"CAP1": fewest}}


def test_a_bank_too_small_is_switched_fully_and_the_rest_stays_a_gap():
    lim = 5.0
    camp = comp_campus({"name": "CAP1", "bus": "MV1", "kind": "capacitor_bank",
                        "q_mvar": {"value": 6.0, "source": "assumed"}, "steps": 2})
    hour, req = rows(hour=DARK_HOUR, status=DARK), ReactiveRequirement(lim, "c", "code")
    real = reactive_need(camp, hour, req, residual=False)
    ref = dark_net()
    pp.create_shunt(ref, ref.bus.index[ref.bus["name"] == "MV1"][0], q_mvar=-3.0, step=2, max_step=2)
    pp.runpp(ref)
    assert real.dispatch["CAP1"]["steps"] == 2
    assert real.q_final_mvar == pytest.approx(float(ref.res_ext_grid["q_mvar"].iloc[0]), abs=1e-6)
    assert real.q_final_mvar > lim + 1.0 and real.q_comp_mvar == 0.0
    # with the residual on (part one's sizing), the rest is reported as a gap and the PCC lands on the edge
    need = reactive_need(camp, hour, req)
    assert need.dispatch["CAP1"]["steps"] == 2 and need.q_comp_mvar > 0.0
    assert need.q_final_mvar == pytest.approx(lim, abs=0.01)


def _q_on_edge(net, bus, lim):
    """The Q an sgen at ``bus`` must inject to put the PCC on ``+lim``,
    by bisection on the hand-built network."""
    g = pp.create_sgen(net, net.bus.index[net.bus["name"] == bus][0], p_mw=0.0, q_mvar=0.0)
    lo, hi = 0.0, 60.0
    for _ in range(60):
        mid = (lo + hi) / 2
        net.sgen.at[g, "q_mvar"] = mid
        pp.runpp(net)
        lo, hi = (mid, hi) if float(net.res_ext_grid["q_mvar"].iloc[0]) > lim else (lo, mid)
    return (lo + hi) / 2


def test_a_statcom_supplies_the_gap_continuously():
    lim = 12.0
    camp = comp_campus({"name": "ST1", "bus": "MV1", "kind": "statcom", "q_mvar": {"value": 30.0, "source": "assumed"}})
    res = reactive_need(camp, rows(hour=DARK_HOUR, status=DARK), ReactiveRequirement(lim, "c", "code"), residual=False)
    gap = _q_on_edge(dark_net(), "MV1", lim)
    assert res.dispatch["ST1"]["q_mvar"] == pytest.approx(gap, abs=0.02)
    assert res.q_final_mvar == pytest.approx(lim, abs=0.01)
    assert res.setpoints["sgen_q"]["ST1"] == pytest.approx(gap, abs=0.02)


def test_the_inverters_go_first_and_the_statcom_covers_the_rest():
    camp = comp_campus({"name": "ST1", "bus": "MV1", "kind": "statcom", "q_mvar": {"value": 40.0, "source": "assumed"}},
                       pf=0.7)
    res = reactive_need(camp, rows(), ReactiveRequirement(2.0, "c", "code"), residual=False)
    head = sum(math.sqrt(camp.units.at[u, "s_mva"] ** 2 - HOUR[u] ** 2) for u in ("BESS1", "PV1"))
    assert res.q_inverters_mvar == pytest.approx(head)                # every inverter at its limit first
    assert res.dispatch["ST1"]["q_mvar"] > 0.0
    assert res.q_final_mvar == pytest.approx(2.0, abs=0.01)
    # a gap the inverters can cover leaves the STATCOM idle
    res = reactive_need(camp, rows(), ReactiveRequirement(30.0, "c", "code"), residual=False)
    assert res.dispatch["ST1"]["q_mvar"] == 0.0


def test_a_shunt_reactor_absorbs_when_the_campus_pushes_reactive_power_out():
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["c_nf_per_km"]["value"] = 4000.0
    spec["campus"]["cables"]["CB1"]["length_km"]["value"] = 20.0
    for uid in ("BESS1", "PV1", "GEN1"):
        spec["campus"]["units"][uid]["s_mva"]["value"] = spec["campus"]["units"][uid]["p_mw"]["value"]
    spec["campus"]["compensation"] = [
        {"name": "CAP1", "bus": "MV1", "kind": "capacitor_bank", "q_mvar": {"value": 10.0, "source": "assumed"}, "steps": 2},
        {"name": "SR1", "bus": "MV1", "kind": "shunt_reactor", "q_mvar": {"value": 8.0, "source": "assumed"}}]
    camp = build_campus(spec)
    hour = dict(HOUR, DC_LOAD=-2.0, BESS1=20.0, PV1=15.0, GEN1=10.0)
    res = reactive_need(camp, rows(hour=hour), ReactiveRequirement(1.0, "c", "code"), residual=False)
    assert res.q0_mvar < -1.0
    assert res.dispatch["SR1"]["steps"] == 1 and res.dispatch["SR1"]["q_mvar"] < 0     # inductive
    assert res.dispatch["CAP1"]["steps"] == 0                                         # the wrong direction stays off
    assert abs(res.q_final_mvar) <= 1.0 + 0.01


def test_without_compensation_nothing_is_dispatched_and_the_setpoints_are_the_inverters():
    camp = lowpf_campus()
    res = reactive_need(camp, rows(), ReactiveRequirement(15.0, "c", "code"))
    assert res.dispatch == {} and res.q_installed_mvar == 0.0
    assert res.setpoints == {"sgen_q": res.unit_q, "shunt_step": {}}


@pytest.mark.parametrize("q_reactor, steps", [(15.0, 0), (10.0, 1)])
def test_a_step_that_overshoots_is_kept_only_if_it_leaves_the_pcc_closer_to_the_band(q_reactor, steps):
    """At this hour the PCC exports 8.4 Mvar against a 1 Mvar band. A 15 Mvar
    reactor would leave it about 7.4 Mvar outside on the other side, no
    closer, so it stays off; a 10 Mvar one leaves it 1.9 Mvar outside."""
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["c_nf_per_km"]["value"] = 4000.0
    spec["campus"]["cables"]["CB1"]["length_km"]["value"] = 20.0
    for uid in ("BESS1", "PV1", "GEN1"):
        spec["campus"]["units"][uid]["s_mva"]["value"] = spec["campus"]["units"][uid]["p_mw"]["value"]
    spec["campus"]["compensation"] = [
        {"name": "SR1", "bus": "MV1", "kind": "shunt_reactor", "q_mvar": {"value": q_reactor, "source": "assumed"}}]
    hour = dict(HOUR, DC_LOAD=-2.0, BESS1=20.0, PV1=15.0, GEN1=10.0)
    res = reactive_need(build_campus(spec), rows(hour=hour), ReactiveRequirement(1.0, "c", "code"), residual=False)
    assert res.dispatch["SR1"]["steps"] == steps
    assert abs(res.q_final_mvar) > 1.0 + 0.01                 # neither lands in the band


@pytest.mark.parametrize("q_bank, on_edge", [(22.0, True), (30.0, False)])
def test_after_the_steps_the_inverters_back_off_onto_the_band_edge_but_never_past_zero(q_bank, on_edge):
    """The PCC draws 38.3 Mvar against a 10 Mvar band; the charging battery
    has 9.2 Mvar of headroom, then one bank step is needed. A 22 Mvar step
    overshoots by less than the battery gave, so the battery backs off and
    the PCC sits on the edge. A 30 Mvar step overshoots by more: the battery
    backs off to zero, not into absorbing, and the PCC stays inside."""
    camp = comp_campus({"name": "CAP1", "bus": "MV1", "kind": "capacitor_bank",
                        "q_mvar": {"value": q_bank, "source": "assumed"}, "steps": 1})
    hour = dict(DARK_HOUR, BESS1=-20.0)
    res = reactive_need(camp, rows(hour=hour, status={"PV1": 0, "GEN1": 0}), ReactiveRequirement(10.0, "c", "code"),
                        residual=False)
    head = math.sqrt(22.0 ** 2 - 20.0 ** 2)
    assert res.q0_mvar == pytest.approx(38.31, abs=0.01)
    assert res.dispatch["CAP1"]["steps"] == 1
    if on_edge:
        assert res.q_final_mvar == pytest.approx(10.0, abs=0.01)
        assert 0.0 < res.unit_q["BESS1"] < head
    else:
        assert res.unit_q["BESS1"] == pytest.approx(0.0, abs=1e-9)
        assert -10.0 <= res.q_final_mvar < 10.0 - 0.5


def test_a_statcom_too_small_runs_at_its_rating_and_the_rest_stays_a_gap():
    lim = 12.0
    camp = comp_campus({"name": "ST1", "bus": "MV1", "kind": "statcom", "q_mvar": {"value": 5.0, "source": "assumed"}})
    hour, req = rows(hour=DARK_HOUR, status=DARK), ReactiveRequirement(lim, "c", "code")
    real = reactive_need(camp, hour, req, residual=False)
    assert real.dispatch["ST1"]["q_mvar"] == pytest.approx(5.0)
    assert real.q_final_mvar > lim + 1.0 and real.q_comp_mvar == 0.0
    need = reactive_need(camp, hour, req)
    assert need.dispatch["ST1"]["q_mvar"] == pytest.approx(5.0) and need.q_comp_mvar > 0.0
    assert need.q_final_mvar == pytest.approx(lim, abs=0.01)


# ── AS-05: PCS oversize and the STATCOM's steady / dynamic slices ───────────


def test_the_pcs_s_is_rated_p_plus_the_oversize_and_the_exact_circle_reads_it():
    from gridspine.static.campus_reactive import _circle_q, pcs_s_mva
    s = pcs_s_mva(119.9, 7.8535)
    assert s == pytest.approx(127.7535)
    assert _circle_q(s, 119.9) == pytest.approx(44.1, abs=0.05)     # exact circle >= the LP's 26.05 Mvar
    assert pcs_s_mva(50.0, None) == pytest.approx(50.0)
    assert pcs_s_mva(50.0, float("nan")) == pytest.approx(50.0)
    with pytest.raises(ValueError):
        pcs_s_mva(50.0, -1.0)


@pytest.mark.parametrize("total, steady, split", [(10.0, 6.0, (6.0, 4.0)), (10.0, 12.0, (10.0, 0.0)),
                                                   (3.4, 0.0, (0.0, 3.4)), (0.0, 5.0, (0.0, 0.0))])
def test_the_statcom_serves_steady_q_first_and_leaves_the_rest_dynamic(total, steady, split):
    from gridspine.static.campus_reactive import statcom_split
    q_ss, q_dyn = statcom_split(total, steady)
    assert (q_ss, q_dyn) == pytest.approx(split)
    assert q_ss + q_dyn == pytest.approx(total)                     # one Mvar is never counted twice


def test_size_compensation_default_output_is_unchanged():
    from gridspine.static.campus_reactive import ReactiveResult
    r = ReactiveResult(True, 0.0, 0.0, 0.0, 4.0, {}, False)
    s = size_compensation({(2030, 1): r}, SizingCriteria(margin=0.2))
    assert list(s["direction"]) == ["capacitive", "inductive"]
    assert list(s.columns) == ["direction", "required_mvar", "recommended_mvar", "worst_period", "worst_hour",
                               "margin"]


def test_size_compensation_reports_the_dynamic_slice_as_its_own_row():
    from gridspine.static.campus_reactive import ReactiveResult
    r = ReactiveResult(True, 0.0, 0.0, 0.0, 4.0, {}, False)
    s = size_compensation({(2030, 1): r}, SizingCriteria(margin=0.2), q_dyn_mvar=3.355).set_index("direction")
    assert list(s.index) == ["capacitive", "inductive", "dynamic"]
    assert s.at["capacitive", "required_mvar"] == pytest.approx(4.0)  # steady, not 4.0 + 3.355
    assert s.at["dynamic", "required_mvar"] == pytest.approx(3.355)
    assert s.at["dynamic", "recommended_mvar"] == pytest.approx(math.ceil(3.355 * 1.2))
    with pytest.raises(ValueError):
        size_compensation({}, q_dyn_mvar=-1.0)
