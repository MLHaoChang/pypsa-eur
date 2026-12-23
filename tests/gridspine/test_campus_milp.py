"""The electrical asset choice as a MILP, solved in a loop of successive
linearisations with an adaptive convergence rate (plan C11).

The oracles do not run the code under test:
* sensitivities are checked against a central finite difference of an AC
  load flow on a network written directly in pandapower here;
* the joint optimum is a brute force over every combination of the tiny
  library, each built and solved directly in pandapower here;
* the polygon is checked against the circle numerically;
* the returned compliance is checked against a direct pandapower solve of
  the returned campus file with the returned dispatch.
"""
import dataclasses
import math

import pandapower as pp
import pytest

from gridspine.static.campus_flow import SizingCriteria
from gridspine.static.campus_invest import ParallelRules, open_candidates, select_assets
from gridspine.static.campus_reactive import ReactiveRequirement
from tests.gridspine.test_campus_invest import (
    PROFILE, WIDE, H7, comp, dark_hours, hourly, library, lowpf_spec, single_spec, tr,
)


# --------------------------------------------------------------------------
# the open candidate sets: C8's generators without C8's adequacy filters
# --------------------------------------------------------------------------

def test_open_candidates_are_c8s_generators_without_the_adequacy_filter(tmp_path):
    lib = library(tmp_path, transformers=[tr("T40", 40.0, 0.8e6), tr("T63", 63.0, 1.2e6)],
                  capacitor_banks=[comp("capacitor_banks", "CAP3", 3.0, 120e3)])
    table, sel = dark_hours((2030, 25.0))
    out = select_assets(lowpf_spec(existing=False), table, sel, lib, ReactiveRequirement(15.0, "c", "code"), PROFILE)
    st = out["state"]
    by = {n.key: n for n in st.needs}
    lib_by_id = st.lib_by_id
    trafo = by["transformer TR1+TR2"]
    opened = open_candidates(trafo, lib, lib_by_id, SizingCriteria(), 50)
    # a redundant pair stays redundant: n = 2 or 3, every size, cheapest first
    assert sorted(c.items for c in opened) == sorted(
        (("transformer", i, n),) for i in ("T40", "T63") for n in (2, 3))
    assert {c.items for c in trafo.candidates} <= {c.items for c in opened}
    reactive = open_candidates(by["reactive"], lib, lib_by_id, SizingCriteria(), 50)
    assert reactive[0].label == "none" and reactive[0].items == ()
    assert sorted(c.label for c in reactive[1:]) == ["1 x CAP3", "2 x CAP3", "3 x CAP3"]
    # C8's own reactive need had a gap, so "none" was not among its candidates
    assert "none" not in {c.label for c in by["reactive"].candidates}


# --------------------------------------------------------------------------
# sensitivities: the load-flow Jacobian against a finite-difference re-solve
# --------------------------------------------------------------------------

def _quantities(net):
    """Every monitored quantity of a solved net, read from pandapower's own
    result tables."""
    out = {("pcc_q",): float(net.res_ext_grid["q_mvar"].sum())}
    for i, name in zip(net.bus.index, net.bus["name"]):
        out[("vm", name)] = float(net.res_bus.at[i, "vm_pu"])
    for i, name in zip(net.trafo.index, net.trafo["name"]):
        if net.trafo.at[i, "in_service"]:
            out[("trafo_s", name)] = math.hypot(net.res_trafo.at[i, "p_hv_mw"], net.res_trafo.at[i, "q_hv_mvar"])
            out[("trafo_load", name)] = net.res_trafo.at[i, "loading_percent"] / 100 * net.trafo.at[i, "sn_mva"]
    for i, name in zip(net.line.index, net.line["name"]):
        out[("line_i", name)] = float(net.res_line.at[i, "i_ka"])
    return out


def _fd(net, bus, h=0.02):
    """Central difference of every quantity for +-h Mvar injected at ``bus``."""
    import copy
    vals = []
    for dq in (h, -h):
        n = copy.deepcopy(net)
        pp.create_sgen(n, int(n.bus.index[n.bus["name"] == bus][0]), p_mw=0.0, q_mvar=dq)
        pp.runpp(n)
        vals.append(_quantities(n))
    return {k: (vals[0][k] - vals[1][k]) / (2 * h) for k in vals[0]}


def weak_net(out=None):
    """The test campus on a weak grid (Sk 150 MVA) with a 15 km cable, two
    parallel cable runs and a capacitor step in: a strongly loaded,
    strongly non-linear point."""
    from tests.gridspine.test_campus import direct_net
    net = direct_net()
    net.ext_grid.at[0, "s_sc_max_mva"] = 150.0
    net.line.at[0, "length_km"] = 15.0
    net.line.at[0, "parallel"] = 2
    net.load.at[0, "p_mw"], net.load.at[0, "q_mvar"] = 45.0, 20.0
    net.sgen.loc[net.sgen["name"] == "BESS1", ["p_mw", "q_mvar"]] = (5.0, 3.0)
    pp.create_shunt(net, 1, q_mvar=-2.0, p_mw=0.0, step=1, max_step=2, name="CAP_1")
    if out is not None:
        net.trafo.at[out, "in_service"] = False
    pp.runpp(net)
    return net


@pytest.mark.parametrize("out", [None, 1])
def test_jacobian_sensitivities_match_a_finite_difference_ac_re_solve(out):
    from gridspine.static.campus_milp import sensitivities
    net = weak_net(out)
    got = sensitivities(net, ["MV1", "MV2", "PCC"])
    checked = 0
    for bus in ("MV1", "MV2", "PCC"):
        want = _fd(net, bus)
        for key, d in want.items():
            assert got[key][bus] == pytest.approx(d, rel=1e-4, abs=1e-7), (bus, key)
            checked += 1
    assert checked == 3 * (1 + 3 + (2 if out is None else 1) * 2 + 1)
    # the signs a planner expects: Q injected at MV2 lifts its voltage, and
    # reduces what the grid supplies by more than itself (the losses fall)
    assert got[("vm", "MV2")]["MV2"] > 0
    assert got[("pcc_q",)]["MV2"] < -1.0
    assert got[("pcc_q",)]["PCC"] == -1.0 and got[("vm", "MV1")]["PCC"] == 0.0


# --------------------------------------------------------------------------
# the inverter capability polygon is inscribed in its circle
# --------------------------------------------------------------------------

def test_the_capability_polygon_is_inscribed_in_the_circle_and_touches_it_at_its_vertices():
    from gridspine.static.campus_milp import POLYGON_SIDES, polygon, q_range
    import numpy as np
    normals, apothem = polygon()
    assert POLYGON_SIDES == 8 and normals.shape == (8, 2)
    s = 22.0
    # every point of the polygon is inside the circle: sample its boundary
    # by walking each side between its two vertices (intersections, solved here)
    for i in range(8):
        a1, a2 = normals[i], normals[(i + 1) % 8]
        vertex = np.linalg.solve(np.array([a1, a2]), np.array([apothem * s, apothem * s]))
        assert np.hypot(*vertex) == pytest.approx(s, rel=1e-12)           # the vertices lie on the circle
    rng = np.random.default_rng(0)
    pts = rng.uniform(-s, s, size=(20000, 2))
    inside = (pts @ normals.T <= apothem * s + 1e-12).all(axis=1)
    assert inside.mean() == pytest.approx(2 * math.sqrt(2) / 4, abs=0.01)     # the octagon's area, 2 sqrt(2) S^2
    assert (np.hypot(pts[inside, 0], pts[inside, 1]) <= s + 1e-9).all()
    # it is not trivially small: it contains the circle of radius S cos(pi/8)
    near = np.hypot(pts[:, 0], pts[:, 1]) <= s * math.cos(math.pi / 8) - 1e-9
    assert inside[near].all()
    # the Q range at a fixed P: inside the circle's, equal at P = 0 and at a vertex
    for p in np.linspace(-s, s, 41):
        lo, hi = q_range(p, s)
        circle = math.sqrt(max(s * s - p * p, 0.0))
        assert -circle - 1e-9 <= lo <= 0.0 <= hi <= circle + 1e-9
        assert lo == pytest.approx(-hi)
    assert q_range(0.0, s) == pytest.approx((-s, s))
    p45 = s * math.cos(math.pi / 4)
    assert q_range(p45, s)[1] == pytest.approx(s * math.sin(math.pi / 4))
    # and at its worst it gives up 1 - cos(pi/8) of S (midway between vertices)
    p = s * math.cos(math.pi / 8) * math.cos(3 * math.pi / 8)
    assert math.hypot(p, q_range(p, s)[1]) == pytest.approx(s * math.cos(math.pi / 8))


# --------------------------------------------------------------------------
# the joint optimum: a slightly larger transformer removes the compensation
# --------------------------------------------------------------------------

RATE = 0.05
TA = ("T_A", 40.0, 14.0, 1.00e6)            # cheap, 14 % impedance: more reactive loss
TB = ("T_B", 50.0, 10.0, 1.10e6)            # a little dearer, 10 %: less
CAP = ("CAP4", 4.0, 2, 0.30e6)              # 4 Mvar in two 2 Mvar steps, 25 years
DARK25 = {"DC_LOAD": -25.0, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0}


def assert_judged_rows_pass(comp):
    """Every judged row passes; the Q-band and power-factor rows are unknown, as PROFILE sets neither limit."""
    new = comp[comp["check"].isin(["pcc_q_band", "pcc_power_factor"])]
    assert len(new) == 2 and set(new["status_with_measures"]) == {"unknown"}
    assert set(comp.drop(new.index)["status_with_measures"]) <= {"pass", "not_rated"}


def crf(r, n):
    return r / (1 - (1 + r) ** -n)


def annual(capex, life, opex):
    return capex * (crf(RATE, life) + opex)


def joint_net(n, s, vk, banks=0, steps=0, out=None):
    """The single-transformer test campus in pandapower: n units of (s, vk)
    at 110/20 kV, ``banks`` 4 Mvar banks with ``steps`` 2 Mvar steps in, every
    inverter off, the load at 25 MW and pf 0.85."""
    from tests.gridspine.test_campus import direct_net
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    for i in range(n):
        pp.create_transformer_from_parameters(net, 0, 1, sn_mva=s, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                              vk_percent=vk, pfe_kw=25.0, i0_percent=0.05, name=f"T{i}")
    if out is not None:
        net.trafo.at[out, "in_service"] = False
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"] = 25.0
    net.load.at[0, "q_mvar"] = 25.0 * math.tan(math.acos(0.85))
    net.sgen["in_service"] = False
    if banks:
        pp.create_shunt(net, 1, q_mvar=-2.0, p_mw=0.0, step=steps, max_step=2 * banks)
    pp.runpp(net)
    return net


def joint_feasible(n, s, vk, banks, q_limit, margin=0.2):
    """The independent AC check of n units with ``banks`` banks: some step
    count passes the PCC band (intact), and every case passes the sizing
    rule with the margin, the loading and the 0.90-1.10 pu bands."""
    for steps in range(2 * banks + 1):
        cases = [joint_net(n, s, vk, banks, steps)] + \
            ([joint_net(n, s, vk, banks, steps, out=k) for k in range(n)] if n >= 2 else [])
        if abs(float(cases[0].res_ext_grid["q_mvar"].sum())) > q_limit + 0.011:
            continue
        ok = True
        for c in cases:
            on = c.trafo["in_service"].to_numpy()
            s_unit = ((c.res_trafo["p_hv_mw"] ** 2 + c.res_trafo["q_hv_mvar"] ** 2) ** 0.5).to_numpy()[on]
            ok &= bool((s_unit * (1 + margin) <= s + 1e-9).all())
            ok &= bool((c.res_trafo["loading_percent"].to_numpy()[on] <= 100.0).all())
            ok &= bool(((c.res_bus["vm_pu"] >= 0.9) & (c.res_bus["vm_pu"] <= 1.1)).all())
        if ok:
            return True
    return False


def joint_case(tmp_path):
    lib = library(tmp_path, transformers=[tr(i, s, capex, vk=vk) for i, s, vk, capex in (TA, TB)],
                  capacitor_banks=[comp("capacitor_banks", CAP[0], CAP[1], CAP[3], steps=CAP[2])])
    spec = single_spec()
    spec["campus"]["units"]["DC_LOAD"]["pf"] = {"value": 0.85, "source": "assumed"}
    # the PCC band midway between what T_A and T_B draw (solved here)
    q_a = float(joint_net(1, TA[1], TA[2]).res_ext_grid["q_mvar"].sum())
    q_b = float(joint_net(1, TB[1], TB[2]).res_ext_grid["q_mvar"].sum())
    assert q_b + 0.5 < q_a
    req = ReactiveRequirement((q_a + q_b) / 2, "test band", "code")
    table, sel = dark_hours((2030, 25.0))
    return spec, table, sel, lib, req


def _held_joint(tmp_path, change):
    """The joint case after ``change(spec, lib)``: its result, and the transformer and reactive choice."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    change(spec, lib)
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE)
    return out, out["comparison"].set_index("need").loc[["transformer TR1", "reactive"], "milp_choice"].tolist()


def test_a_need_without_a_library_candidate_is_held_and_the_rest_is_optimised(tmp_path):
    """E8-27: the cable is overloaded and the library has no cable. The joint
    choice for the others is the one of the test below, T_B without a bank, and
    the design is not complete."""
    def thin(spec, _lib):
        spec["campus"]["cables"]["CB1"]["max_i_ka"]["value"] = 0.5

    out, chosen = _held_joint(tmp_path, thin)
    assert chosen == ["1 x T_B", "none"] and out["fallback"] is None
    s = out["summary"]
    assert [u["need"] for u in s["unmet"]] == ["cable CB1"] and "no library cable" in s["unmet"][0]["reason"]
    assert s["complete"] is False and out["unresolved"] == s["unmet"]
    assert s["milp_cost"] < s["c8_cost"]                          # both leave the cable open, so they compare
    inv = out["investment"].set_index("need")
    assert inv.at["cable CB1", "status"] == "unresolved" and inv.at["cable CB1", "annualised_eur_per_a"] == 0.0
    assert out["compliance"].set_index("check").at["cable_loading", "status_with_measures"] == "fail"


def test_a_choice_that_loads_an_open_need_more_does_not_beat_the_least_cost_one(tmp_path, monkeypatch):
    """The case above: the cheaper choice loads the cable to 180 %, the least-cost one to 185 %. Here it is 190 %."""
    from gridspine.static import campus_milp
    own = campus_milp.open_misses

    def more(*a):
        misses = own(*a)
        assert list(misses) == [("cable CB1", "cable_loading")]
        return {k: v + 0.1 for k, v in misses.items()}

    monkeypatch.setattr(campus_milp, "open_misses", more)
    out, chosen = _held_joint(tmp_path, lambda spec, _lib: spec["campus"]["cables"]["CB1"]["max_i_ka"].update(value=0.5))
    assert chosen == ["1 x T_A", "1 x CAP4"] and "comes closer to what cable CB1 needs" in out["fallback"]


def _one_transformer(spec, lib):
    """The cable open as above and one transformer to buy: the joint choice can only be the least-cost one."""
    spec["campus"]["cables"]["CB1"]["max_i_ka"]["value"] = 0.5
    lib["transformers"] = lib["transformers"][:1]


@pytest.mark.parametrize("change, compared", [({}, True), ({"holds": False}, False),
                                              ({"unmet": frozenset({"cable CB9"})}, False)],
                         ids=["the same need open", "least cost fails", "another need open"])
def test_costs_are_compared_only_when_the_least_cost_choice_holds_with_the_same_needs_open(
        tmp_path, monkeypatch, change, compared):
    """`feasible` is false in all three, for the cable; it does not decide."""
    from gridspine.static import campus_milp
    pick = campus_milp.select_assets

    def picked(*a, **kw):
        out = pick(*a, **kw)
        assert out["state"].feasible is False
        for k, v in change.items():
            setattr(out["state"], k, v)
        return out

    monkeypatch.setattr(campus_milp, "select_assets", picked)
    out, chosen = _held_joint(tmp_path, _one_transformer)
    assert chosen[0] == "1 x T_A"
    assert (out["fallback"] is not None and "cheaper than the least-cost" in out["fallback"]) is compared


def test_only_a_held_needs_own_check_at_its_own_asset_is_excused():
    from types import SimpleNamespace

    from gridspine.static.campus_milp import _Problem
    prob = object.__new__(_Problem)
    prob.needs = [SimpleNamespace(key="switchgear B", kind="switchgear", target={"bus": "B"}),
                  SimpleNamespace(key="cable C", kind="cable", target={"cable": "C"}),
                  SimpleNamespace(key="cable D", kind="cable", target={"cable": "D"})]
    prob.held = {"switchgear B", "cable C"}

    def excused(check, elem):
        return prob._of_held((check, (2030, 1), "intact", elem, 1))

    assert excused("ik", "B") and excused("ip", "B") and excused("cl", "C")
    assert not any(excused(c, e) for c, e in (("ik", "X"), ("ip", "X"), ("cl", "D"), ("cl", "B"), ("ik", "C"), ("v", "B")))


def test_a_need_open_without_a_failing_check_of_its_own_does_not_hold(tmp_path, monkeypatch):
    """A reactive need that could not be sized: nothing fails, but nothing says that it is met."""
    from gridspine.static import campus_invest
    spec, table, sel, lib, req = joint_case(tmp_path)
    settle = campus_invest.now_met

    def unsized(needs, fails, study):
        return [dataclasses.replace(n, unresolved="not sized") if n.kind == "reactive" else n
                for n in settle(needs, fails, study)]

    assert campus_invest.select_assets(spec, table, sel, lib, req, PROFILE)["state"].holds is True
    monkeypatch.setattr(campus_invest, "now_met", unsized)
    state = campus_invest.select_assets(spec, table, sel, lib, req, PROFILE)["state"]
    assert (state.holds, state.unmet) == (False, frozenset())


def test_an_open_need_is_worse_when_its_own_check_is_missed_by_more():
    from gridspine.static.campus_invest import left_worse
    cable, band = ("cable C", "cable_loading"), ("reactive", "pcc_reactive")
    pick = {cable: 1.8, band: 3.0}
    assert left_worse({cable: 1.8005, band: 2.0}, pick) is None
    assert left_worse({cable: 1.81}, pick) == "cable C"
    assert left_worse({cable: 1.1}, {band: 3.0}) == "cable C"           # met by the least-cost choice


@pytest.mark.parametrize("ik, ip, worse", [(1.0, 1.0, None), (1.01, 1.0, "switchgear B"), (1.0, 1.01, "switchgear B")])
def test_an_open_switchgear_need_counts_by_its_fault_current_and_its_peak(monkeypatch, ik, ip, worse):
    """A planned board has no rating, so no check of it fails; the current decides."""
    from types import SimpleNamespace

    import pandas as pd

    from gridspine.static import campus_invest as ci
    monkeypatch.setattr(ci, "_misses", lambda *a: {})
    needs = [ci.Need("switchgear B", "switchgear", {"bus": "B"}, [], 2030, unresolved="too weak")]

    def misses(ik, ip):
        study = SimpleNamespace(short_circuit=pd.DataFrame(
            {"bus": ["B", "B", "X"], "ikss_max_ka": [8.0, 9.0 * ik, 90.0], "ip_max_ka": [20.0, 22.0 * ip, 200.0]}))
        return ci.open_misses(study, None, [], needs, None, {})

    assert ci.left_worse(misses(ik, ip), misses(1.0, 1.0)) == worse


def test_a_grid_voltage_outside_its_band_beside_an_open_reactive_need_does_not_hold(tmp_path):
    """No bank in the library, so the PCC band stays open; the grid's 1.15 pu is no part of that need."""
    from gridspine.static.campus_invest import select_assets
    spec, table, sel, lib, req = joint_case(tmp_path)
    lib["capacitor_banks"] = []
    holds = {}
    for vm in (1.0, 1.15):
        spec["campus"]["pcc"]["vm_pu"] = {"value": vm, "source": "assumed"}
        out = select_assets(spec, table, sel, lib, ReactiveRequirement(1.0, "test band", "code"), PROFILE)
        checks = out["compliance"].set_index("check")["status_with_measures"]
        assert "reactive" in out["state"].unmet and checks["pcc_reactive"] == "fail"
        assert (checks["pcc_voltage"], checks["campus_voltage"]) == ("pass" if vm == 1.0 else "fail", "pass")
        holds[vm] = out["state"].holds
    assert holds == {1.0: True, 1.15: False}


def _weak_switchgear(_spec, lib):
    lib["switchgear"] = [sg("SG20", 20.0, 2.0, 50e3), sg("SG110", 110.0, 2.0, 50e3)]


def test_a_choice_that_raises_the_fault_level_at_open_switchgear_does_not_win(tmp_path):
    """T_B saves the bank but its lower impedance raises the fault current at
    both boards, for which the library has nothing strong enough."""
    out, chosen = _held_joint(tmp_path, _weak_switchgear)
    assert chosen == ["1 x T_A", "1 x CAP4"] and "comes closer to what switchgear" in out["fallback"]


def test_a_need_that_nothing_in_the_library_cures_is_held_after_a_search_without_a_result(tmp_path):
    """The library has switchgear, all of it too weak. One transformer to buy, so the fault level is the
    same, and the bank that the least-cost choice buys is saved."""
    def weak(_spec, lib):
        _weak_switchgear(_spec, lib)
        lib["transformers"] = lib["transformers"][1:]

    out, chosen = _held_joint(tmp_path, weak)
    assert chosen == ["1 x T_B", "none"] and out["fallback"] is None
    assert {u["need"].split()[0] for u in out["unresolved"]} == {"switchgear"} and not out["summary"]["complete"]


@pytest.mark.parametrize("both, chosen, wins", [(True, ["1 x T_A", "1 x CAP4"], False), (False, ["1 x T_B", "none"], True)])
def test_an_existing_board_that_is_too_weak_is_held_too(tmp_path, both, chosen, wins):
    """Boards on site rated 5 kA, so the check itself fails; the library has nothing strong enough. With both
    transformers to choose from T_B raises the fault current and does not win; with T_B alone the bank is saved."""
    def weak(spec, lib):
        _weak_switchgear(spec, lib)
        if not both:
            lib["transformers"] = lib["transformers"][1:]
        for bus in ("MV1", "MV2"):
            spec["campus"]["buses"][bus]["ik_rated_ka"] = {"value": 5.0, "source": "assumed"}

    out, got = _held_joint(tmp_path, weak)
    assert got == chosen and (out["fallback"] is None) is wins
    assert {u["need"].split()[0] for u in out["unresolved"]} == {"switchgear"} and not out["summary"]["complete"]


def test_an_open_need_whose_own_check_passes_at_the_end_is_met():
    from types import SimpleNamespace

    import pandas as pd
    from gridspine.static.campus_invest import Need, now_met

    def need(key, **target):
        return Need(key, key.split()[0], target, [], 2030, unresolved="nothing in the library")

    needs = [need("cable C"), need("cable D"), need("switchgear RATED", bus="RATED"), need("switchgear NEW", bus="NEW"),
             need("transformer A", members=["A"], existing={"A": {}}), need("transformer B", members=["B"], existing={})]
    study = SimpleNamespace(converged=True, short_circuit=pd.DataFrame(
        {"bus": ["RATED", "NEW"], "rated_ka": [25.0, None]}))
    fails = [("cable D", "cable_loading", "", 0), ("cable C", "switchgear", "", 0)]
    after = now_met(needs, fails, study)
    assert [n.key for n in after if n.unresolved] == ["cable D", "switchgear NEW", "transformer B"]
    assert [(n.key, n.choice.label) for n in after if not n.unresolved] == [("transformer A", "keep (existing)")]
    study.converged = False                                       # an hour without a solution proves nothing
    assert now_met(needs, fails, study) == needs


def test_an_unmet_need_excuses_its_own_check_at_its_own_asset_only():
    from gridspine.static.campus_invest import Candidate, Need, own_unmet
    held = Need("transformer A", "transformer", {}, [], 2030, unresolved="nothing in the library")
    other = Need("transformer B", "transformer", {}, [Candidate("1 x T", (("transformer", "T", 1),), 1.0)], 2030)
    tried = Need("cable C", "cable", {}, [Candidate("1 x K", (("cable", "K", 1),), 1.0)], 2030, unresolved="none left")
    reactive = Need("reactive", "reactive", {}, [Candidate("none", (), 0.0)], 2030, unresolved="a campus voltage")
    fails = [("transformer A", "transformer_loading", "", 0), ("transformer B", "transformer_loading", "", 0),
             ("cable C", "cable_loading", "", 0), ("reactive", "campus_voltage", "", 0), (None, "load_flow", "", 0)]
    own = own_unmet([held, other, tried, reactive], fails)
    assert own == {("transformer A", "transformer_loading"): "nothing in the library"}
    assert len([f for f in fails if f[:2] not in own]) == 4          # and all of these reject the design
    band = own_unmet([reactive], [("reactive", "pcc_reactive", "", 1)])
    assert list(band) == [("reactive", "pcc_reactive")]


def test_the_milp_finds_the_joint_optimum_that_c8s_greedy_choice_misses(tmp_path):
    """T_A is the cheapest transformer that carries the load, so C8 takes it;
    its reactive loss puts the PCC outside the band, so C8 adds a bank. T_B
    costs a little more but draws less, and needs no bank at all. The
    brute force here, over every transformer count and bank count of the
    MILP's candidate set, finds T_B alone; so must the MILP."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    combos = []
    for tid, s, vk, capex in (TA, TB):
        for n in (1, 2, 3):
            for banks in (0, 1, 2, 3):
                cost = n * annual(capex, 40, 0.01) + banks * annual(CAP[3], 25, 0.02)
                combos.append((cost, tid, n, banks, s, vk))
    best = None
    for cost, tid, n, banks, s, vk in sorted(combos):
        if joint_feasible(n, s, vk, banks, req.q_limit_mvar):
            best = (cost, tid, n, banks)
            break
    assert best[1:] == ("T_B", 1, 0)
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE)
    cmp_ = out["comparison"].set_index("need")
    # C8: the cheapest transformer, then a bank
    assert cmp_.at["transformer TR1", "c8_choice"] == "1 x T_A"
    assert cmp_.at["reactive", "c8_choice"] == "1 x CAP4"
    c8_cost = annual(TA[3], 40, 0.01) + annual(CAP[3], 25, 0.02)
    assert out["summary"]["c8_cost"] == pytest.approx(c8_cost)
    # the MILP: the joint optimum, the brute-force minimum
    assert cmp_.at["transformer TR1", "milp_choice"] == "1 x T_B"
    assert cmp_.at["reactive", "milp_choice"] == "none"
    assert out["summary"]["milp_cost"] == pytest.approx(best[0]) and best[0] < c8_cost
    assert out["fallback"] is None and out["summary"]["fallback"] is False
    inv = out["investment"].set_index("need")
    assert inv.at["transformer TR1", "library_id"] == "T_B" and inv.at["reactive", "status"] == "not_needed"
    assert out["cost"]["annualised_eur_per_a"].sum() == pytest.approx(best[0])
    assert_judged_rows_pass(out["compliance"])
    h = out["milp_history"]
    assert h.iloc[0]["note"].startswith("the least-cost choice") and h.iloc[0]["cost"] == pytest.approx(c8_cost)
    assert bool(h["feasible"].iloc[-1]) and h["cost"].iloc[-1] == pytest.approx(best[0])
    # one discrete change (the transformer) and one switched step out: the
    # linear model predicted the AC flows to within a scale unit. Not the
    # margin, judged on C8's dispatch: there T_B's and the bank's effects
    # are added, and C8 would switch the bank off with T_B anyway.
    e = out["lin_errors"]
    first = e[e["iteration"] == 1]
    assert len(first) and first.loc[~first["constraint"].str.startswith("ts"), "error"].abs().max() < 1.0


def test_renewals_are_written_but_the_milp_ranks_first_purchases_only(tmp_path):
    """Plan C14 on the joint case over a 50-year span (H = 2080): C8's T_A
    (40 years) is bought again in 2070 and its bank (25 years) in 2055, the
    MILP's T_B in 2070. The ranking is unchanged: C8's cost and the
    comparison are the first purchases' annual cost, by hand as above."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE, period_years={2030: 50})
    c8_cost = annual(TA[3], 40, 0.01) + annual(CAP[3], 25, 0.02)
    assert out["summary"]["c8_cost"] == pytest.approx(c8_cost)
    cmp_ = out["comparison"].set_index("need")
    assert cmp_.at["transformer TR1", "c8_annualised_eur_per_a"] == pytest.approx(annual(TA[3], 40, 0.01))
    assert cmp_.at["reactive", "c8_annualised_eur_per_a"] == pytest.approx(annual(CAP[3], 25, 0.02))
    assert out["summary"]["milp_cost"] == pytest.approx(annual(TB[3], 40, 0.01))
    inv = out["investment"]
    rows_ = inv[inv["need"] == "transformer TR1"]
    assert list(rows_["build_year"]) == [2030, 2070] and list(rows_["action"]) == ["buy", "renew"]
    assert list(rows_["library_id"]) == ["T_B", "T_B"]
    cost = out["cost"].set_index("period")
    assert cost.at[2030, "capex_eur"] == pytest.approx(2 * TB[3])
    assert cost.at[2030, "capex_replacement_eur"] == pytest.approx(TB[3])
    assert cost.at[2030, "annualised_eur_per_a"] == pytest.approx(annual(TB[3], 40, 0.01))
    assert out["scope"]["horizon"]["horizon_end"] == 2080


# --------------------------------------------------------------------------
# the adaptive rate
# --------------------------------------------------------------------------

def test_the_back_off_and_trust_region_rules_are_the_documented_numbers():
    from gridspine.static.campus_milp import update_beta, update_delta
    # beta: x1.5 while violated, capped at 8; x0.7 with ample slack, floored at 0.25; else kept
    assert update_beta(1.0, True, False) == pytest.approx(1.5)
    assert update_beta(1.0, True, True) == pytest.approx(1.5)              # a violation wins
    assert update_beta(6.0, True, False) == pytest.approx(8.0)
    assert update_beta(1.0, False, True) == pytest.approx(0.7)
    assert update_beta(0.3, False, True) == pytest.approx(0.25)
    assert update_beta(1.3, False, False) == pytest.approx(1.3)
    # delta: rho > 0.75 doubles (capped) and accepts; rho < 0.25 halves and rejects; between keeps and accepts
    assert update_delta(0.76, 10.0, 100.0) == (pytest.approx(20.0), True)
    assert update_delta(0.75, 10.0, 100.0) == (pytest.approx(10.0), True)
    assert update_delta(0.9, 60.0, 100.0) == (pytest.approx(100.0), True)
    assert update_delta(0.25, 10.0, 100.0) == (pytest.approx(10.0), True)
    assert update_delta(0.24, 10.0, 100.0) == (pytest.approx(5.0), False)
    assert update_delta(-50.0, 10.0, 100.0) == (pytest.approx(5.0), False)
    # rho = actual / predicted improvement of the merit
    from gridspine.static.campus_milp import gain_ratio
    assert gain_ratio(100.0, 80.0, 60.0) == pytest.approx(0.5)
    assert gain_ratio(100.0, 40.0, 80.0) == pytest.approx(3.0)
    assert gain_ratio(100.0, 120.0, 60.0) == pytest.approx(-0.5)
    assert gain_ratio(100.0, 100.0, 100.0) == 1.0 and gain_ratio(100.0, 101.0, 100.0) == 0.0


def transformer_case(tmp_path, load=38.0):
    """One transformer, the load at pf 0.85 and the battery idle but
    connected. C8 sizes from the as-described campus, with no reactive
    support from the battery: 63 MVA. A 50 MVA unit carries the hour with
    the margin only if the battery supplies about 15 Mvar locally (solved
    here): S = sqrt(P^2 + Q^2) falls ever more slowly as Q falls, so a
    linearisation at C8's point always asks for too little."""
    lib = library(tmp_path, transformers=[tr("T50", 50.0, 1.0e6), tr("T63", 63.0, 1.3e6)])
    spec = single_spec()
    spec["campus"]["units"]["DC_LOAD"]["pf"] = {"value": 0.85, "source": "assumed"}
    table, sel = hourly((2030, 1, {"DC_LOAD": -load, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0}, {"PV1": 0, "GEN1": 0}))
    return spec, table, sel, lib


def t50_net(load, q_bess):
    from tests.gridspine.test_campus import direct_net
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    pp.create_transformer_from_parameters(net, 0, 1, sn_mva=50.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                          vk_percent=12.0, pfe_kw=25.0, i0_percent=0.05)
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"], net.load.at[0, "q_mvar"] = load, load * math.tan(math.acos(0.85))
    net.sgen["in_service"] = False
    net.sgen.loc[net.sgen["name"] == "BESS1", ["in_service", "p_mw", "q_mvar"]] = (True, 0.0, q_bess)
    pp.runpp(net)
    return net


def s_t50(net):
    return math.hypot(net.res_trafo.at[0, "p_hv_mw"], net.res_trafo.at[0, "q_hv_mvar"])


def test_the_margin_is_judged_on_c8s_dispatch_not_on_the_milps_extra_q(tmp_path):
    """Owner, 2026-10-06: the sizing margin may not be met with dispatched
    inverter Q. A 50 MVA unit would carry the hour with the margin only with
    about 15 Mvar from the battery (solved here); C8's dispatch gives none,
    the PCC being inside its (wide) band. So the MILP keeps C8's 63 MVA."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib = transformer_case(tmp_path)
    assert s_t50(t50_net(38.0, 0.0)) * 1.2 > 50.0 > s_t50(t50_net(38.0, 15.0)) * 1.2       # the oracle
    c8 = select_assets(spec, table, sel, lib, WIDE, PROFILE)
    assert c8["investment"].set_index("need").at["transformer TR1", "library_id"] == "T63"
    assert abs(float(c8["dispatch"].loc[c8["dispatch"]["element"] == "inverters", "q_mvar"].iloc[0])) < 1e-9
    out = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, c8=c8)
    assert out["investment"].set_index("need").at["transformer TR1", "library_id"] == "T63"
    assert out["fallback"] is not None and out["summary"]["fallback"] is True
    h = out["milp_history"]
    assert not h["choice"].str.contains("T50").any()             # never even proposed: no Q lever on the margin
    assert out["summary"]["iterations"] == 1


def outage_case(tmp_path):
    """Two units, N-1 off, 38 MW at pf 0.85, the battery idle but connected.
    Two 40 MVA units hold the margin on their intact share with C8's
    dispatch (none: the band is wide). With one out, the survivor carries
    the whole hour, over 100 %, unless the battery supplies Q: the owner's
    rule lets the extra Q serve the 100 % loading, not the margin. C8 tries
    the pair, finds the survivor overloaded and moves to one 63 MVA unit."""
    lib = library(tmp_path, transformers=[tr("TS", 40.0, 0.6e6), tr("T63", 63.0, 1.3e6)])
    table, sel = hourly((2030, 1, {"DC_LOAD": -38.0, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0}, {"PV1": 0, "GEN1": 0}))
    return lowpf_spec(existing=False), table, sel, lib, SizingCriteria(n_minus_1=False)


def pair_net(q_bess, out=None):
    """The pair of 40 MVA units, 38 MW at pf 0.85, the battery at ``q_bess``."""
    from tests.gridspine.test_campus import direct_net
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    for _ in range(2):
        pp.create_transformer_from_parameters(net, 0, 1, sn_mva=40.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                              vk_percent=12.0, pfe_kw=25.0, i0_percent=0.05)
    if out is not None:
        net.trafo.at[out, "in_service"] = False
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"], net.load.at[0, "q_mvar"] = 38.0, 38.0 * math.tan(math.acos(0.85))
    net.sgen["in_service"] = False
    net.sgen.loc[net.sgen["name"] == "BESS1", ["in_service", "p_mw", "q_mvar"]] = (True, 0.0, q_bess)
    pp.runpp(net)
    return net


def test_adaptive_and_fixed_rates_on_an_outage_relieved_by_inverter_q(tmp_path):
    """Both rates reach the pair (cheaper than C8's 63 MVA unit). Adaptation
    grows beta on the survivor's loading, violated in AC at the first
    trial; the fixed rate keeps beta at 1 and Delta where it started.
    Measured, not tuned: 4 iterations each. With the margin judged on C8's
    dispatch, no case was found where adaptation saves an iteration."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, crit = outage_case(tmp_path)
    # the oracle: the margin holds on the intact share without Q; the survivor needs Q
    s = lambda net: ((net.res_trafo["p_hv_mw"] ** 2 + net.res_trafo["q_hv_mvar"] ** 2) ** 0.5)[net.trafo["in_service"]]
    assert s(pair_net(0.0)).max() * 1.2 < 40.0
    assert pair_net(0.0, out=0).res_trafo.at[1, "loading_percent"] > 100.0
    assert pair_net(22.0, out=0).res_trafo.at[1, "loading_percent"] < 100.0
    c8 = select_assets(spec, table, sel, lib, WIDE, PROFILE, crit)
    assert c8["investment"].set_index("need").at["transformer TR1+TR2", "library_id"] == "T63"
    fast = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit, c8=c8)
    slow = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit, adaptive=False, c8=c8)
    pair = 2 * 0.6e6 * (crf(RATE, 40) + 0.01)
    for out in (fast, slow):
        assert out["fallback"] is None and out["summary"]["milp_cost"] == pytest.approx(pair)
        got = out["investment"].set_index("need").loc["transformer TR1+TR2"]
        assert (got["library_id"], got["units"]) == ("TS", 2)
    assert (fast["summary"]["iterations"], slow["summary"]["iterations"]) == (4, 4)      # reported, measured
    hf, hs = fast["milp_history"], slow["milp_history"]
    first = hf.iloc[1]
    assert not first["feasible"] and not first["accepted"] and first["rho"] < 0.25
    assert first["beta_max"] == pytest.approx(1.5) and "tl+ PCC/MV1 N-1:PCC/MV1 2030/1" in first["beta_up"]
    assert set(hs["beta_max"]) == {1.0} and hs["delta"].nunique() == 1 and (hs["beta_up"] == "").all()


def test_a_rejected_step_halves_delta_and_keeps_the_previous_point(tmp_path):
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, crit = outage_case(tmp_path)
    h = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit)["milp_history"]
    rejected = h[(h["iteration"] > 0) & (h["rho"] < 0.25) & ~h["accepted"]]
    assert len(rejected) >= 1
    for i in rejected.index:
        assert h.at[i + 1, "delta"] == pytest.approx(h.at[i, "delta"] / 2)
        assert h.at[i, "point_cost"] == pytest.approx(h.at[i - 1, "point_cost"])      # the previous point kept
        assert h.at[i, "cost"] != pytest.approx(h.at[i, "point_cost"])               # not the trial's
    good = h[(h["iteration"] > 0) & (h["rho"] > 0.75) & h["accepted"]]
    assert len(good)
    for i in good.index:
        assert h.at[i + 1, "delta"] == pytest.approx(min(2 * h.at[i, "delta"], 4 * 22.0))
        assert h.at[i, "point_cost"] == pytest.approx(h.at[i, "cost"])


def test_the_returned_compliance_is_an_ac_re_solve_not_the_linear_prediction(tmp_path):
    """The winning point was predicted with a linearisation error (history),
    yet every value reported is the AC one: solved here, in pandapower,
    with the returned battery dispatch on the returned pair, intact and
    with each unit out."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, crit = outage_case(tmp_path)
    out = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit)
    h = out["milp_history"]
    win = h[h["feasible"] & (h["cost"] == out["summary"]["milp_cost"])].iloc[0]
    assert win["worst_lin_error"] > 0.1                             # the linear model was off there
    d = out["dispatch"]
    q_bess = float(d.loc[d["element"] == "inverters", "q_mvar"].iloc[0])
    assert 5.0 < q_bess <= 22.0
    cases = [pair_net(q_bess), pair_net(q_bess, out=0), pair_net(q_bess, out=1)]
    comp_ = out["compliance"].set_index("check")
    peak = max(float(c.res_trafo.loc[c.trafo["in_service"], "loading_percent"].max()) for c in cases)
    assert comp_.at["transformer_loading", "value_with_measures"] == pytest.approx(peak, abs=1e-6)
    assert 99.0 < peak <= 100.0                                       # the survivor at its limit, in AC
    assert comp_.at["campus_voltage", "value_with_measures"] == pytest.approx(
        min(float(c.res_bus["vm_pu"].iloc[1:].min()) for c in cases), abs=1e-6)
    assert out["pcc"].set_index("case").at["intact", "q_mvar"] == pytest.approx(
        float(cases[0].res_ext_grid["q_mvar"].sum()), abs=1e-6)
    assert_judged_rows_pass(out["compliance"])
    # the margin was judged on C8's dispatch (none: the band is wide), not on the battery's Q
    ref = pair_net(0.0)
    sizing = out["sizing"].set_index("group").loc["TR1+TR2"]
    total = float(((ref.res_trafo["p_hv_mw"] ** 2 + ref.res_trafo["q_hv_mvar"] ** 2) ** 0.5).sum())
    assert sizing["max_s_intact_mva"] == pytest.approx(total, rel=1e-6)
    assert float(((cases[0].res_trafo["p_hv_mw"] ** 2 + cases[0].res_trafo["q_hv_mvar"] ** 2) ** 0.5).sum()) < total - 3


# --------------------------------------------------------------------------
# the fallback, switchgear per bay and the PCC's switchgear scope
# --------------------------------------------------------------------------

def test_when_the_milp_cannot_beat_c8_c8s_choice_is_returned_and_flagged(tmp_path):
    """Without T_B, the bank is the only way into the band (T_A alone draws
    too much, solved in the joint case), so C8's choice is already the
    cheapest feasible one."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    lib["transformers"] = [e for e in lib["transformers"] if e["id"] == "T_A"]
    c8 = select_assets(spec, table, sel, lib, req, PROFILE)
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE, c8=c8)
    assert out["fallback"].startswith("no AC-feasible point is cheaper than the least-cost choice (")
    assert "C8" not in out["fallback"]                                   # plain words, not the plan's names
    assert out["summary"]["fallback"] is True
    pd_testing = pytest.importorskip("pandas").testing
    pd_testing.assert_frame_equal(out["investment"], c8["investment"])
    pd_testing.assert_frame_equal(out["compliance"], c8["compliance"])
    assert out["spec"] == c8["spec"]
    cmp_ = out["comparison"]
    assert list(cmp_["c8_choice"]) == list(cmp_["milp_choice"]) == ["1 x T_A", "1 x CAP4"]
    assert "state" not in out


def sg(i, kv, ik, capex):
    t = lambda v: {"value": v, "source": "assumed"}
    return {"id": i, "vn_kv": t(kv), "ik_rated_ka": t(ik), "ip_rated_ka": t(2.5 * ik), "capex_eur": t(capex),
            "opex_frac": t(0.01), "lifetime_a": t(40)}


@pytest.mark.parametrize("pcc_switchgear", [True, False])
def test_switchgear_is_costed_per_bay_of_the_joint_choice_and_the_pcc_is_a_study_setting(tmp_path, pcc_switchgear):
    """The joint case with switchgear. MV1's bays follow the choice: T_A +
    a bank is the transformer, the cable, the battery, the PV and the bank
    (5); T_B alone is 4. MV2 has the cable, the load and the genset (3)
    either way. The PCC has the transformer and the grid (2), and no
    switchgear at all when the grid operator owns it."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    lib["switchgear"] = [sg("SG20", 20.0, 31.5, 20e3), sg("SG110", 110.0, 31.5, 150e3)]
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE, pcc_switchgear=pcc_switchgear)
    a20, a110 = annual(20e3, 40, 0.01), annual(150e3, 40, 0.01)
    pcc = 2 * a110 if pcc_switchgear else 0.0
    c8_cost = annual(TA[3], 40, 0.01) + annual(CAP[3], 25, 0.02) + (5 + 3) * a20 + pcc
    assert out["summary"]["c8_cost"] == pytest.approx(c8_cost)
    assert out["summary"]["milp_cost"] == pytest.approx(annual(TB[3], 40, 0.01) + (4 + 3) * a20 + pcc)
    inv = out["investment"].set_index("need")
    assert (inv.at["switchgear MV1", "units"], inv.at["switchgear MV2", "units"]) == (4, 3)
    assert ("switchgear PCC" in inv.index) is pcc_switchgear
    assert ("switchgear PCC" in set(out["comparison"]["need"])) is pcc_switchgear
    assert {k: v for k, v in out["scope"].items() if k != "horizon"} == {
        "pcc_switchgear": "campus" if pcc_switchgear else "grid_operator", "parallel": ParallelRules().scope(),
        "pcc_tap_control": "campus"}
    assert out["scope"]["horizon"]["period_years"] == {2030: 1}                 # plan C14: one period, one year


def test_bays_a_choice_adds_are_priced_in_the_milp(tmp_path):
    """Every inverter off and 50 MW at pf 0.85 behind a 100 MVA, 18 % unit: MV2
    sits below 0.90 pu, and about 6 Mvar at MV1 lifts it (solved here). C8
    tries one small bank, which its dispatch (for the PCC band, wide here)
    leaves off, so C8 buys none and is unresolved. The MILP may take two small
    banks (cheaper as banks) or one big one (cheaper with MV1's dear
    switchgear, one bay fewer)."""
    from gridspine.static.campus_milp import select_assets_milp

    def v_min(q):
        net = t50_net(50.0, 0.0)
        net.trafo.at[0, "sn_mva"], net.trafo.at[0, "vk_percent"] = 100.0, 18.0
        net.sgen["in_service"] = False
        pp.create_shunt(net, 1, q_mvar=-q, p_mw=0.0)
        pp.runpp(net)
        return float(net.res_bus["vm_pu"].min())

    assert v_min(0.0) < v_min(4.0) < 0.9 < v_min(8.0)                         # the oracle
    lib = library(tmp_path, transformers=[tr("T100", 100.0, 1.5e6, vk=18.0)],
                  capacitor_banks=[comp("capacitor_banks", "CAP_S", 4.0, 70e3), comp("capacitor_banks", "CAP_B", 8.0, 160e3)],
                  switchgear=[sg("SG20", 20.0, 31.5, 200e3)])
    spec = single_spec()
    spec["campus"]["units"]["DC_LOAD"]["pf"] = {"value": 0.85, "source": "assumed"}
    table, sel = dark_hours((2030, 50.0))
    c8 = select_assets(spec, table, sel, lib, WIDE, PROFILE)
    assert list(c8["history"]["to"]) == ["1 x CAP_S", "none"] and c8["unresolved"]
    out = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, c8=c8)
    bank = lambda capex: capex * (crf(RATE, 25) + 0.02)
    bay = 200e3 * (crf(RATE, 40) + 0.01)
    assert 2 * bank(70e3) < bank(160e3) < 2 * bank(70e3) + bay
    cmp_ = out["comparison"].set_index("need")
    assert cmp_.at["reactive", "milp_choice"] == "1 x CAP_B"
    assert out["investment"].set_index("need").at["switchgear MV1", "units"] == 5    # T100, cable, battery, PV, bank
    want = 1.5e6 * (crf(RATE, 40) + 0.01) + bank(160e3) + (5 + 3) * bay
    assert out["summary"]["milp_cost"] == pytest.approx(want)
    assert_judged_rows_pass(out["compliance"])
    # priced right, the MILP never proposes the two small banks: no rejected
    # step, and the loop converges instead of shrinking Delta to its floor
    h = out["milp_history"]
    assert out["summary"]["stop"] == "converged" and not h["choice"].str.contains("2 x CAP_S").any()


def test_a_rated_pcc_left_to_the_grid_operator_constrains_nothing(tmp_path):
    """The PCC rated far below its fault level (Ik'' about 15.7 kA against
    5 kA): with the switchgear the grid operator's, C8 ignores it and so
    does the MILP, which still finds the joint optimum."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    spec["campus"]["pcc"]["ik_rated_ka"] = {"value": 5.0, "source": "datasheet"}
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE, pcc_switchgear=False)
    assert out["fallback"] is None
    h = out["milp_history"]
    assert (h["slack"] == 0).all() and (h.loc[h["feasible"], "worst_violation"] == 0).all()
    assert out["comparison"].set_index("need").at["transformer TR1", "milp_choice"] == "1 x T_B"
    assert {k: v for k, v in out["scope"].items() if k != "horizon"} == {
        "pcc_switchgear": "grid_operator", "parallel": ParallelRules().scope(), "pcc_tap_control": "campus"}


def test_the_battery_is_held_to_the_polygon_not_the_circle(tmp_path):
    """The outage case at 45 MW, the battery discharging at P = S cos^2(pi/8),
    midway between two vertices, where the octagon allows 7.8 Mvar and the
    circle 11.5; the grid holds the PCC at 1.05 pu. The pair is rated so
    that the survivor stays within 100 % only with Q beyond the octagon,
    and passes every check with the circle's Q (solved here). The MILP must
    not buy the pair."""
    from gridspine.static.campus_milp import q_range, select_assets_milp
    p_bess = 22.0 * math.cos(math.pi / 8) ** 2
    q_poly, q_circle = q_range(p_bess, 22.0)[1], math.sqrt(22.0 ** 2 - p_bess ** 2)
    assert q_circle - q_poly > 3.0

    def at(q, rating, out=None):
        net = pair_net(q, out)
        net.trafo["sn_mva"] = rating
        net.ext_grid.at[0, "vm_pu"] = 1.05
        net.load.at[0, "p_mw"], net.load.at[0, "q_mvar"] = 45.0, 45.0 * math.tan(math.acos(0.85))
        net.sgen.loc[net.sgen["name"] == "BESS1", "p_mw"] = p_bess
        pp.runpp(net)
        return net

    rating = next(r for r in (35.0, 36.0, 37.0, 38.0, 39.0)
                  if at(q_poly, r, 0).res_trafo.at[1, "loading_percent"] > 101.0
                  > 99.0 > at(q_circle, r, 0).res_trafo.at[1, "loading_percent"])
    for case in (at(q_circle, rating), at(q_circle, rating, 0), at(q_circle, rating, 1)):          # the oracle
        on = case.trafo["in_service"]
        assert case.res_bus["vm_pu"].between(0.9, 1.1).all() and (case.res_trafo.loc[on, "loading_percent"] < 100).all()
    lib = library(tmp_path, transformers=[tr("TS", rating, 0.6e6), tr("T63", 63.0, 1.3e6)])
    table, sel = hourly((2030, 1, {"DC_LOAD": -45.0, "BESS1": p_bess, "PV1": 0.0, "GEN1": 0.0}, {"PV1": 0, "GEN1": 0}))
    spec = lowpf_spec(existing=False)
    spec["campus"]["pcc"]["vm_pu"] = {"value": 1.05, "source": "assumed"}
    crit = SizingCriteria(n_minus_1=False)
    c8 = select_assets(spec, table, sel, lib, WIDE, PROFILE, crit)
    assert c8["investment"].set_index("need").at["transformer TR1+TR2", "library_id"] == "T63"
    out = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit, c8=c8)
    assert out["investment"].set_index("need").at["transformer TR1+TR2", "library_id"] == "T63"
    h = out["milp_history"]
    assert not h.loc[h["choice"].str.contains("TS"), "feasible"].any()
    q = out["dispatch"].loc[out["dispatch"]["element"] == "inverters", "q_mvar"].abs()
    assert (q <= q_poly + 1e-6).all()


# --------------------------------------------------------------------------
# progress and cancel (plan C12): the panel runs the loop as a background job
# --------------------------------------------------------------------------

def test_progress_is_reported_once_per_iteration_in_order(tmp_path):
    """One call per row of the history, the warm start (0) included, with
    the iteration, the cap and the best AC-feasible cost so far."""
    from gridspine.static.campus_milp import MAX_ITER, select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    calls = []
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE,
                             progress=lambda i, n, s: calls.append((i, n, dict(s))))
    h = out["milp_history"]
    assert [c[0] for c in calls] == list(h["iteration"]) == [0, 1, 2]
    assert {c[1] for c in calls} == {MAX_ITER}
    c8_cost = out["summary"]["c8_cost"]
    assert all(c[2]["c8_cost"] == pytest.approx(c8_cost) for c in calls)
    # the warm start is C8's (feasible) point; iteration 1 finds T_B alone
    assert calls[0][2]["best_cost"] == pytest.approx(c8_cost)
    assert calls[1][2]["best_cost"] == pytest.approx(out["summary"]["milp_cost"])
    assert out["summary"]["milp_cost"] < c8_cost
    assert [c[2]["cost"] for c in calls] == pytest.approx(list(h["cost"]))
    assert out["summary"]["stop"] == "converged"


def test_a_stop_after_the_first_iteration_keeps_the_best_ac_feasible_point(tmp_path):
    """Cancelled after iteration 1, the loop returns the best AC-feasible
    point it has seen (T_B alone, already cheaper than C8), AC re-checked,
    with ``stop == "cancelled"``; no further MILP is solved."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    seen = []
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE, progress=lambda i, n, s: seen.append(i),
                             should_stop=lambda: bool(seen) and seen[-1] >= 1)
    assert out["summary"]["stop"] == "cancelled" and seen == [0, 1]
    assert list(out["milp_history"]["iteration"]) == [0, 1] and out["summary"]["iterations"] == 1
    assert out["fallback"] is None
    inv = out["investment"].set_index("need")
    assert inv.at["transformer TR1", "library_id"] == "T_B" and inv.at["reactive", "status"] == "not_needed"
    assert_judged_rows_pass(out["compliance"])
    assert out["summary"]["milp_cost"] < out["summary"]["c8_cost"]


def test_a_stop_before_any_iteration_returns_c8s_result_flagged(tmp_path):
    """Cancelled at once, even the warm start's finite differences are
    skipped: C8's result comes back, flagged, with ``stop == "cancelled"``."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, req = joint_case(tmp_path)
    full = select_assets_milp(spec, table, sel, lib, req, PROFILE)
    assert full["milp_history"].iloc[0]["fd_solves"] > 0
    out = select_assets_milp(spec, table, sel, lib, req, PROFILE, should_stop=lambda: True)
    assert out["summary"]["stop"] == "cancelled" and out["summary"]["fallback"] is True
    assert out["fallback"] is not None and "cancelled" in out["fallback"]
    h = out["milp_history"]
    assert list(h["iteration"]) == [0] and h.iloc[0]["fd_solves"] == 0      # stopped between the FD solves
    assert out["comparison"].set_index("need").at["transformer TR1", "milp_choice"] == "1 x T_A"
    assert out["investment"].set_index("need").at["transformer TR1", "library_id"] == "T_A"
    assert_judged_rows_pass(out["compliance"])


def test_progress_reports_the_best_ac_feasible_cost_so_far_not_the_trials(tmp_path):
    """On the outage case the first trial (the pair) is cheaper than C8's
    point but fails the AC check: the cost reported as best stays the
    cheapest AC-feasible point seen so far (None while there is none), not
    the trial's."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, crit = outage_case(tmp_path)
    calls = []
    out = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit,
                             progress=lambda i, n, s: calls.append((i, dict(s))))
    h = out["milp_history"]
    first = h.iloc[1]
    assert not first["feasible"] and first["cost"] < h.iloc[0]["cost"]          # a cheaper, infeasible trial
    best = math.inf
    for (i, s), feasible, cost in zip(calls, h["feasible"], h["cost"]):
        if feasible:
            best = min(best, cost)
        assert s["best_cost"] == (None if best == math.inf else pytest.approx(best)), i
    assert calls[1][1]["best_cost"] != pytest.approx(first["cost"])
    assert calls[-1][1]["best_cost"] == pytest.approx(out["summary"]["milp_cost"])


# --------------------------------------------------------------------------
# plan C13: the MILP sees the units it may add next to an existing group
# --------------------------------------------------------------------------

def test_open_candidates_add_the_compatible_additions_without_the_adequacy_filter(tmp_path):
    from tests.gridspine.test_campus_invest import SMALL, rewound_spec
    lib = library(tmp_path, transformers=[tr(i, s, c, vk=vk) for i, (s, vk, c) in SMALL.items()])
    table, sel = dark_hours((2030, 33.0))
    out = select_assets(rewound_spec(), table, sel, lib, WIDE, PROFILE)
    st = out["state"]
    need = next(n for n in st.needs if n.key == "transformer TR1+TR2")
    opened = open_candidates(need, lib, st.lib_by_id, SizingCriteria(), 50)
    adds = {(c.items[0][1], c.items[0][2]) for c in opened if c.keep}
    # every entry within 10 % of the pair's 12 %, 1..3 units: T10 x 1 included, which C8's estimate refuses
    assert adds == {(i, k) for i in ("T10", "T20", "T20B", "T40", "T63") for k in (1, 2, 3)}
    assert ("T10", 1) not in {(c.items[0][1], c.items[0][2]) for c in need.candidates if c.keep}
    assert {(c.items[0][1], c.items[0][2]) for c in opened if not c.keep and not c.existing} == {
        (i, n) for i in SMALL for n in (2, 3)}
    assert all(c.keep == ("TR1", "TR2") for c in opened if c.keep)


T_A = ("T_A", 40.0, 13.0, 0.90e6)           # cheap, 13 %: a little more reactive loss
T_B = ("T_B", 40.0, 11.0, 0.95e6)           # a little dearer, 11 %: less; both within 10 % of the pair's 12 %


def mixed_joint(units, load, banks=0, steps=0, out=None):
    """The rewound campus (pair 110/20 kV) with ``units`` in parallel and
    ``banks`` 4 Mvar banks with ``steps`` 2 Mvar steps in, written directly."""
    from tests.gridspine.test_campus import direct_net
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    for i, (s, vk) in enumerate(units):
        pp.create_transformer_from_parameters(net, 0, 1, sn_mva=s, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                              vk_percent=vk, pfe_kw=25.0, i0_percent=0.05, name=f"T{i}")
    if out is not None:
        net.trafo.at[out, "in_service"] = False
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"] = load
    net.load.at[0, "q_mvar"] = load * math.tan(math.acos(0.85))
    net.sgen["in_service"] = False
    if banks:
        pp.create_shunt(net, 1, q_mvar=-2.0, p_mw=0.0, step=steps, max_step=2 * banks)
    pp.runpp(net)
    return net


def mixed_feasible(units, load, banks, q_limit, margin=0.2):
    for steps in range(2 * banks + 1):
        cases = [mixed_joint(units, load, banks, steps)] + [mixed_joint(units, load, banks, steps, out=k)
                                                             for k in range(len(units))]
        if abs(float(cases[0].res_ext_grid["q_mvar"].sum())) > q_limit + 0.011:
            continue
        ok = True
        for c in cases:
            on = c.trafo["in_service"].to_numpy()
            s_unit = ((c.res_trafo["p_hv_mw"] ** 2 + c.res_trafo["q_hv_mvar"] ** 2) ** 0.5).to_numpy()[on]
            ok &= bool((s_unit * (1 + margin) <= c.trafo["sn_mva"].to_numpy()[on] + 1e-9).all())
            ok &= bool((c.res_trafo["loading_percent"].to_numpy()[on] <= 100.0).all())
            ok &= bool(((c.res_bus["vm_pu"] >= 0.9) & (c.res_bus["vm_pu"] <= 1.1)).all())
        if ok:
            return True
    return False


def test_the_milp_finds_the_addition_that_c8s_greedy_choice_misses(tmp_path):
    """The joint optimum of the 24-combination test, on an existing pair at
    33 MW: adding T_A is the cheapest addition that carries the load, so C8
    takes it, and its reactive loss puts the PCC outside the band, so C8
    adds a bank. Adding T_B costs a little more and needs none. The brute
    force here, over every replacement and addition and every bank count,
    each solved directly, finds T_B added alone; so must the MILP."""
    from gridspine.static.campus_milp import select_assets_milp
    from tests.gridspine.test_campus_invest import rewound_spec
    pair = [(40.0, 12.0)] * 2
    q_a = float(mixed_joint(pair + [T_A[1:3]], 33.0).res_ext_grid["q_mvar"].sum())
    q_b = float(mixed_joint(pair + [T_B[1:3]], 33.0).res_ext_grid["q_mvar"].sum())
    assert q_b + 0.08 < q_a
    req = ReactiveRequirement((q_a + q_b) / 2, "test band", "code")
    lib = library(tmp_path, transformers=[tr(i, s, capex, vk=vk) for i, s, vk, capex in (T_A, T_B)],
                  capacitor_banks=[comp("capacitor_banks", CAP[0], CAP[1], CAP[3], steps=CAP[2])])
    table, sel = dark_hours((2030, 33.0))
    combos = []
    for tid, s, vk, capex in (T_A, T_B):
        for kind, n in [("replace", 2), ("replace", 3), ("add", 1), ("add", 2), ("add", 3)]:
            units = [(s, vk)] * n if kind == "replace" else pair + [(s, vk)] * n
            for banks in (0, 1, 2, 3):
                cost = n * annual(capex, 40, 0.01) + banks * annual(CAP[3], 25, 0.02)
                combos.append((cost, kind, tid, n, banks, units))
    best = next(c for c in sorted(combos, key=lambda c: c[0]) if mixed_feasible(c[5], 33.0, c[4], req.q_limit_mvar))
    assert best[1:5] == ("add", "T_B", 1, 0)
    out = select_assets_milp(rewound_spec(), table, sel, lib, req, PROFILE)
    cmp_ = out["comparison"].set_index("need")
    assert cmp_.at["transformer TR1+TR2", "c8_choice"] == "keep TR1, TR2 + 1 x T_A"
    assert cmp_.at["reactive", "c8_choice"] == "1 x CAP4"
    assert cmp_.at["transformer TR1+TR2", "milp_choice"] == "keep TR1, TR2 + 1 x T_B"
    assert cmp_.at["reactive", "milp_choice"] == "none"
    assert out["fallback"] is None and out["summary"]["milp_cost"] == pytest.approx(best[0])
    inv = out["investment"]
    rows = inv[inv["need"] == "transformer TR1+TR2"].set_index("action")
    assert rows.at["keep", "units"] == 2 and rows.at["add", "library_id"] == "T_B"
    assert sorted(out["spec"]["campus"]["transformers"]) == ["TR1", "TR1_2", "TR2"]
    assert_judged_rows_pass(out["compliance"])


def test_the_loading_and_margin_scales_are_one_percent_of_the_groups_smallest_unit(tmp_path):
    """A mixed group (two 40 MVA units and an added 20 MVA): the scale of a
    group's ``tl`` and ``ts`` rows is 1 % of its smallest rating, whatever
    order the units come in (the first seen here is a 40 MVA unit)."""
    import dataclasses as dc
    from gridspine.static.campus_milp import _Problem, _warm_start
    from tests.gridspine.test_campus_invest import rewound_spec
    lib = library(tmp_path, transformers=[tr("T20", 20.0, 0.55e6)])
    table, sel = dark_hours((2030, 33.0))
    c8 = select_assets(rewound_spec(), table, sel, lib, WIDE, PROFILE)
    st = c8["state"]
    assert list(build_campus_names(c8["spec"])) == ["TR1", "TR2", "TR1_2"]
    prob = _Problem(rewound_spec(), table, lib, WIDE, SizingCriteria(), st)
    prob.should_stop = None
    items = [((n.choice.items, n.choice.existing, n.choice.keep) if n.choice is not None and n.pos >= 0 else None)
             for n in prob.needs]
    prob.build_options(items, math.inf)
    prob.q_ref = 1.0
    ev = prob.evaluate(_warm_start(prob, st))
    scales = {k[0]: v[1] for k, v in prob.limit.items() if k[0] in ("tl", "ts") and k[3] == "PCC/MV1"}
    assert scales == {"tl": pytest.approx(0.2), "ts": pytest.approx(0.2)}
    assert ev.converged and dc.is_dataclass(ev)


def build_campus_names(spec):
    from gridspine.ingest.campus import build_campus
    return build_campus(spec).net.trafo["name"].astype(str)


def test_the_warm_start_is_c8s_addition_not_the_replacement_with_the_same_units(tmp_path):
    """One existing 40 MVA unit, N-1 off, 30 MW at pf 0.85: it is short of
    the margin, so C8 keeps it and adds a T40 beside it. "1 x T40" alone (a
    replacement) has the same items and cost and is in the MILP's open set:
    the warm start must still be C8's addition."""
    from gridspine.static.campus_milp import select_assets_milp
    from tests.gridspine.test_campus_invest import rewound_spec
    spec = rewound_spec(existing=("TR1",))
    del spec["campus"]["transformers"]["TR2"]
    lib = library(tmp_path, transformers=[tr("T40", 40.0, 0.95e6), tr("T63", 63.0, 1.4e6)])
    table, sel = dark_hours((2030, 30.0))
    crit = SizingCriteria(n_minus_1=False)
    out = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit)
    h = out["milp_history"]
    assert h.iloc[0]["choice"].startswith("transformer TR1: keep TR1 + 1 x T40")
    assert bool(h.iloc[0]["feasible"])
    assert out["comparison"].set_index("need").at["transformer TR1", "c8_choice"] == "keep TR1 + 1 x T40"


def test_the_joint_choices_with_measures_values_carry_their_own_hour_and_case(tmp_path):
    """The joint choice's re-check reports each value where it was read: the
    transformer loading at the one hour (2030, 1), in an outage, since the
    survivor carries the whole hour (solved here: either unit out gives the
    peak, the intact pair less), never the intact case."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, crit = outage_case(tmp_path)
    out = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit)
    assert out["fallback"] is None
    q_bess = float(out["dispatch"].loc[out["dispatch"]["element"] == "inverters", "q_mvar"].iloc[0])
    load = {case: float(n.res_trafo.loc[n.trafo["in_service"], "loading_percent"].max())
            for case, n in (("intact", pair_net(q_bess)), ("N-1:TR1", pair_net(q_bess, out=0)),
                            ("N-1:TR2", pair_net(q_bess, out=1)))}
    peak = max(load.values())
    assert load["intact"] < peak - 1.0
    r = out["compliance"].set_index("check").loc["transformer_loading"]
    assert (r["worst_period_with_measures"], r["worst_hour_with_measures"]) == (2030, 1)
    assert load[r["worst_case_with_measures"]] == pytest.approx(peak, abs=1e-6)


def test_the_warm_start_is_named_in_plain_words(tmp_path):
    """The history's first row is the least-cost choice re-solved, said
    without the plan's step names."""
    from gridspine.static.campus_milp import select_assets_milp
    spec, table, sel, lib, crit = outage_case(tmp_path)
    h = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE, crit)["milp_history"]
    assert h.iloc[0]["iteration"] == 0 and h.iloc[0]["note"] == "the least-cost choice, re-solved as the warm start"
