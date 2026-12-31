"""On-load tap changers set per critical hour and case (plan C15).

Where a campus voltage is out of its band, the study moves the on-load taps
of the campus transformers, parallel units together, top-down from the PCC,
to bring it back; among equal excursions it ends nearest neutral. The Q
dispatch comes first and is re-settled after a tap move. An hour that
passes keeps its file taps and today's numbers.

The oracles do not run the code under test:
* the tap sign by hand, V_lv = V_hv / (1 + t s);
* a brute force over every tap position, each solved on a pandapower net
  written directly in this file, with the voltage bands restated by hand
  (0.90-1.10 pu below 110 kV in the EU profile);
* the order of the dispatch rounds by hand, on stand-in steps;
* the taps written by the study, put on a directly written net, give the
  voltages the study reports.
"""
import itertools
import math

import pandapower as pp
import pandas as pd
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static.campus_flow import SizingCriteria, apply_setpoints, solve_cases
from gridspine.static.campus_invest import select_assets
from gridspine.static.campus_milp import select_assets_milp
from gridspine.static.campus_reactive import ReactiveRequirement
from gridspine.static.campus_taps import TAP_ROUNDS, Taps, tap_rounds
from gridspine.schema.contracts import ContractError
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import campus_spec, direct_net, t
from tests.gridspine.test_campus_flow import rows
from tests.gridspine.test_campus_invest import H7, comp, hourly, library, row, solve_direct, tr

PROFILE = load_grid_code("eu_rfg_dcc_ce")
WIDE = ReactiveRequirement(100.0, "test band", "assumed")
#: The EU profile's band below 110 kV, restated by hand.
LO, HI = 0.90, 1.10
OFF = {"BESS1": 0, "PV1": 0, "GEN1": 0}


def oltc(pos=0, changer="on_load", lo=-9, hi=9, side="hv", step=1.5, neutral=0):
    return {"changer": changer, "side": side, "neutral": neutral, "min": lo, "max": hi,
            "step_percent": t(step, "datasheet"), "pos": pos}


def lib_oltc(**kw):
    block = oltc(**kw)
    del block["pos"]
    return block


def dark(load_mw):
    """One dark hour (every inverter off), the load drawing ``load_mw``."""
    return rows(hour={"DC_LOAD": -load_mw, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0}, status=OFF)


# --------------------------------------------------------------------------
# one group: the test campus's pair, wound 110/20 kV, with on-load taps
# --------------------------------------------------------------------------

def pair_spec(pos=0, pf=0.85, **tap):
    spec = campus_spec()
    c = spec["campus"]
    c["units"]["DC_LOAD"]["pf"] = t(pf)
    c["cables"]["CB1"]["max_i_ka"] = t(3.0)
    for name in ("TR1", "TR2"):
        c["transformers"][name]["vn_lv_kv"] = t(20.0)
        if pos is not None:
            c["transformers"][name]["tap"] = oltc(pos=pos, **tap)
    return spec


def pair_direct(load_mw, pf, pos, out=None):
    """The pair campus at one dark hour, written directly, both units at
    tap ``pos`` (HV side, 1.5 % a step), unit ``out`` (0 or 1) out of service."""
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    for name in ("TR1", "TR2"):
        pp.create_transformer_from_parameters(
            net, 0, 1, sn_mva=40.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4, vk_percent=12.0, pfe_kw=25.0,
            i0_percent=0.05, name=name, tap_side="hv", tap_neutral=0, tap_min=-9, tap_max=9, tap_step_percent=1.5,
            tap_pos=pos, tap_changer_type="Ratio")
    if out is not None:
        net.trafo.at[out, "in_service"] = False
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"] = load_mw
    net.load.at[0, "q_mvar"] = load_mw * math.tan(math.acos(pf))
    net.sgen["in_service"] = False
    try:
        pp.runpp(net)
    except pp.LoadflowNotConverged:
        return None                                    # a failed position
    return net


def worst_by_hand(net, buses=("MV1", "MV2")):
    if net is None:
        return math.inf
    vm = dict(zip(net.bus["name"], net.res_bus["vm_pu"]))
    return max(max(vm[b] - HI, LO - vm[b], 0.0) for b in buses)


def brute_one(load_mw, pf, out=None):
    """``(excursion, position)``: every position solved, the smallest
    excursion, then the fewest steps from neutral."""
    return min(((worst_by_hand(pair_direct(load_mw, pf, p, out)), abs(p), p) for p in range(-9, 10)),
               key=lambda x: (round(x[0], 12), x[1]))


def test_a_tap_set_point_has_the_sign_worked_by_hand():
    """One unit, no load, no magnetising branch, taps on the HV side: at t =
    +2 and s = 1.5 % the LV voltage is 1/1.03 pu."""
    spec = pair_spec()
    c = spec["campus"]
    del c["transformers"]["TR2"]
    c["transformers"]["TR1"].update(pfe_kw=t(0.0), i0_percent=t(0.0))
    net = build_campus(spec).net
    for tbl in ("load", "sgen", "line"):
        net[tbl]["in_service"] = False
    apply_setpoints(net, {"trafo_tap": {"TR1": 2}})
    pp.runpp(net)
    assert float(net.res_bus.at[1, "vm_pu"]) == pytest.approx(1 / 1.03, abs=1e-9)
    with pytest.raises(ContractError, match="TRX"):
        apply_setpoints(net, {"trafo_tap": {"TRX": 1}})


@pytest.mark.parametrize("load_mw, pos", [(60.0, 0), (66.0, 0), (45.0, 4), (20.0, -8), (60.0, 5), (80.0, 0)])
def test_one_group_lands_on_the_brute_force_minimum_in_every_case(load_mw, pos):
    """The pair moves together. Intact and with either unit out, the
    search's position and excursion are the brute-force minimum over the 19
    positions (smallest excursion, then nearest neutral), and the solved
    voltages are the direct net's at that position. The file positions 4,
    -8 and 5 start the walk away from neutral: it still ends nearest
    neutral among the in-band positions."""
    camp = build_campus(pair_spec(pos=pos))
    log = {}
    cases = solve_cases(camp, dark(load_mw), retap=Taps(camp, PROFILE).hook(True, log))
    for case, out in (("intact", None), ("N-1:TR1", 0), ("N-1:TR2", 1)):
        exc, _, best = brute_one(load_mw, 0.85, out)
        got = log[case]
        on = [n for i, n in enumerate(("TR1", "TR2")) if i != out]
        assert set(got) == set(on) and set(got.values()) == {best}, (case, got, best)
        want = pair_direct(load_mw, 0.85, best, out)
        vm = cases[case].bus.set_index("bus")["vm_pu"]
        for b in ("MV1", "MV2"):
            assert vm[b] == pytest.approx(float(want.res_bus.at[int(want.bus.index[want.bus["name"] == b][0]),
                                                                  "vm_pu"]), abs=1e-9)
        assert worst_by_hand(want) == pytest.approx(exc, abs=1e-12)


def test_an_hour_in_band_keeps_its_file_taps_and_solves_as_without_taps():
    camp = build_campus(pair_spec(pos=2))
    log = {}
    with_taps = solve_cases(camp, dark(20.0), retap=Taps(camp, PROFILE).hook(True, log))
    for out in (None, 0, 1):
        assert worst_by_hand(pair_direct(20.0, 0.85, 2, out)) == 0.0             # in band at the file's taps
    assert log == {"intact": {"TR1": 2, "TR2": 2}, "N-1:TR1": {"TR2": 2}, "N-1:TR2": {"TR1": 2}}
    plain = solve_cases(camp, dark(20.0))
    for case in plain:
        pd.testing.assert_frame_equal(with_taps[case].bus, plain[case].bus)
        pd.testing.assert_frame_equal(with_taps[case].trafo, plain[case].trafo)


def test_an_off_circuit_tap_never_moves_and_a_group_with_one_untapped_unit_has_no_on_load_data():
    spec = pair_spec(pos=1, changer="off_circuit")
    camp = build_campus(spec)
    taps = Taps(camp, PROFILE)
    assert not taps.active and [g.oltc for g in taps.groups] == [False]
    log = {}
    solve_cases(camp, dark(66.0), retap=taps.hook(True, log))
    assert log["intact"] == {"TR1": 1, "TR2": 1}
    assert worst_by_hand(pair_direct(66.0, 0.85, 1)) > 0                        # it would have to move
    spec = pair_spec()
    del spec["campus"]["transformers"]["TR2"]["tap"]
    assert not Taps(build_campus(spec), PROFILE).active


def test_the_pcc_transformer_stays_at_its_file_tap_when_the_grid_operator_moves_it():
    camp = build_campus(pair_spec(pos=0))
    taps = Taps(camp, PROFILE, "grid_operator")
    assert not taps.active and taps.groups[0].pcc and taps.groups[0].oltc
    log = {}
    solve_cases(camp, dark(66.0), retap=taps.hook(True, log))
    assert log["intact"] == {"TR1": 0, "TR2": 0}
    with pytest.raises(ContractError, match="pcc_tap_control"):
        Taps(camp, PROFILE, "operator")


def test_a_failing_n_minus_1_case_moves_its_taps_while_the_intact_case_keeps_the_file_taps():
    """Intact, 40 MW is in band at neutral; with a unit out, MV2 falls below
    0.90 pu (both solved here). The intact case keeps its taps, the N-1 case
    gets the tap changer's answer, from the intact taps (plan C15, the
    owner's question 11)."""
    assert worst_by_hand(pair_direct(48.0, 0.85, 0)) == 0.0
    assert worst_by_hand(pair_direct(48.0, 0.85, 0, out=0)) > 0.0
    camp = build_campus(pair_spec(pos=0))
    log = {}
    solve_cases(camp, dark(48.0), retap=Taps(camp, PROFILE).hook(False, log))
    assert log["intact"] == {"TR1": 0, "TR2": 0}
    assert log["N-1:TR1"] == {"TR2": brute_one(48.0, 0.85, out=0)[2]} != {"TR2": 0}


# --------------------------------------------------------------------------
# two groups in series: 110/20 kV at the PCC, 20/10 kV below
# --------------------------------------------------------------------------

def two_spec(pos1=0, pos3=0, lv3_kv=10.0):
    spec = campus_spec()
    c = spec["campus"]
    del c["transformers"]["TR2"]
    c["transformers"]["TR1"].update(sn_mva=t(80.0), vn_lv_kv=t(20.0), tap=oltc(pos=pos1))
    c["buses"]["LV1"] = {"vn_kv": 10.0}
    c["transformers"]["TR3"] = {
        "hv_bus": "MV2", "lv_bus": "LV1", "sn_mva": t(40.0), "vn_hv_kv": t(20.0), "vn_lv_kv": t(lv3_kv),
        "vk_percent": t(10.0), "vkr_percent": t(0.4), "pfe_kw": t(10.0), "i0_percent": t(0.05), "tap": oltc(pos=pos3)}
    c["cables"]["CB1"]["max_i_ka"] = t(3.0)
    c["units"]["DC_LOAD"].update(pf=t(0.85))
    c["units"]["LV_LOAD"] = {"kind": "load", "bus": "LV1", "p_mw": t(40.0), "pf": t(0.85)}
    return spec


def two_direct(mv_mw, lv_mw, t1, t3, lv3_kv=10.0):
    """The worst excursion of the two-group campus, solved directly."""
    net = two_net(mv_mw, lv_mw, t1, t3, lv3_kv)
    return math.inf if net is None else worst_by_hand(net, ("MV1", "MV2", "LV1"))


def two_net(mv_mw, lv_mw, t1, t3, lv3_kv=10.0):
    net = pp.create_empty_network(sn_mva=1.0, f_hz=50)
    pcc = pp.create_bus(net, 110.0, name="PCC")
    mv1, mv2 = pp.create_bus(net, 20.0, name="MV1"), pp.create_bus(net, 20.0, name="MV2")
    lv1 = pp.create_bus(net, 10.0, name="LV1")
    pp.create_ext_grid(net, pcc, vm_pu=1.0, s_sc_max_mva=3000.0, s_sc_min_mva=2000.0, rx_max=0.1, rx_min=0.12)
    tap = dict(tap_side="hv", tap_neutral=0, tap_min=-9, tap_max=9, tap_step_percent=1.5, tap_changer_type="Ratio")
    pp.create_transformer_from_parameters(net, pcc, mv1, sn_mva=80.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                          vk_percent=12.0, pfe_kw=25.0, i0_percent=0.05, tap_pos=t1, **tap)
    pp.create_line_from_parameters(net, mv1, mv2, length_km=2.0, r_ohm_per_km=0.0754, x_ohm_per_km=0.11,
                                   c_nf_per_km=330.0, max_i_ka=3.0)
    pp.create_transformer_from_parameters(net, mv2, lv1, sn_mva=40.0, vn_hv_kv=20.0, vn_lv_kv=lv3_kv, vkr_percent=0.4,
                                          vk_percent=10.0, pfe_kw=10.0, i0_percent=0.05, tap_pos=t3, **tap)
    q = math.tan(math.acos(0.85))
    pp.create_load(net, mv2, p_mw=mv_mw, q_mvar=mv_mw * q)
    pp.create_load(net, lv1, p_mw=lv_mw, q_mvar=lv_mw * q)
    try:
        pp.runpp(net)
    except pp.LoadflowNotConverged:
        return None
    return net


def two_rows(mv_mw, lv_mw):
    return rows(hour={"DC_LOAD": -mv_mw, "LV_LOAD": -lv_mw, "BESS1": 0.0, "PV1": 0.0, "GEN1": 0.0}, status=OFF)


def test_two_groups_are_visited_top_down_each_holding_its_own_zone():
    taps = Taps(build_campus(two_spec()), PROFILE)
    assert [g.name for g in taps.searched] == ["TR1", "TR3"]
    top, low = taps.searched
    assert (top.fed, top.zone) == ({"MV1", "MV2", "LV1"}, {"MV1", "MV2"})
    assert (low.fed, low.zone) == ({"LV1"}, {"LV1"})
    assert top.pcc and not low.pcc


@pytest.mark.parametrize("mv_mw, lv_mw, pos1, pos3", [
    (30.0, 20.0, 0, 0), (50.0, 30.0, 0, 0), (10.0, 35.0, 0, 0), (60.0, 10.0, 0, -9), (0.0, 0.0, -9, -9),
    (70.0, 35.0, 0, 0), (20.0, 5.0, 4, -6),
    (5.0, 40.0, 0, -9),       # MV in band, LV1 low with TR3 at its range end: only TR1 can help
])
def test_two_groups_find_an_in_band_setting_exactly_when_the_brute_force_does(mv_mw, lv_mw, pos1, pos3):
    """All 19 x 19 positions solved directly: where any is in band, the
    search ends in band; where none is, it reports the failure."""
    feasible = any(two_direct(mv_mw, lv_mw, a, b) == 0.0 for a, b in itertools.product(range(-9, 10), repeat=2))
    camp = build_campus(two_spec(pos1, pos3))
    log = {}
    cases = solve_cases(camp, two_rows(mv_mw, lv_mw), retap=Taps(camp, PROFILE).hook(True, log))
    got = log["intact"]
    exc = two_direct(mv_mw, lv_mw, got["TR1"], got["TR3"])                    # the search's taps, re-solved here
    vm = cases["intact"].bus.set_index("bus")["vm_pu"]
    assert max(max(vm[b] - HI, LO - vm[b], 0.0) for b in ("MV1", "MV2", "LV1")) == pytest.approx(exc, abs=1e-9)
    assert (exc == 0.0) == feasible, (got, exc, feasible)


@pytest.mark.parametrize("mv_mw, lv_mw", [(50.0, 5.0), (55.0, 3.0)])
def test_an_upstream_group_holds_its_own_zone_first(mv_mw, lv_mw):
    """TR3 wound 20/11 kV and at -9: MV2 is low and LV1 high at once (solved
    here). Raising MV2 through TR1 raises LV1 further, so a walk on the
    worst excursion of every bus TR1 feeds would not move it, and TR3 alone
    cannot lift MV2. Walking on its own zone first, TR1 lifts MV2 and TR3
    then brings LV1 down: in band, as the brute force over 19 x 19
    positions says is possible (plan C15 as built)."""
    net = two_net(mv_mw, lv_mw, 0, -9, 11.0)
    vm = dict(zip(net.bus["name"], net.res_bus["vm_pu"]))
    assert vm["MV2"] < LO and vm["LV1"] > HI
    assert any(two_direct(mv_mw, lv_mw, a, b, 11.0) == 0.0 for a in range(-9, 10) for b in range(-9, 10))
    camp = build_campus(two_spec(0, -9, lv3_kv=11.0))
    log = {}
    solve_cases(camp, two_rows(mv_mw, lv_mw), retap=Taps(camp, PROFILE).hook(True, log))
    got = log["intact"]
    assert two_direct(mv_mw, lv_mw, got["TR1"], got["TR3"], 11.0) == 0.0


def test_an_upstream_group_helps_a_downstream_one_at_its_range_end():
    """No load on MV2, 40 MW on LV1, TR3 limited to -2..+2 and at -2: MV1
    and MV2 are in band at neutral and LV1 is not, and TR3 cannot lift it
    further (both solved here). TR1's own zone is in band, but it feeds LV1,
    so it walks as far as its zone allows, and LV1 comes back in band, as
    the brute force over both ranges says it can."""
    net = two_net(0.0, 40.0, 0, -2)
    at_file = dict(zip(net.bus["name"], net.res_bus["vm_pu"]))
    assert at_file["LV1"] < LO and all(LO <= at_file[b] <= HI for b in ("MV1", "MV2"))
    assert any(two_direct(0.0, 40.0, a, b) == 0.0 for a in range(-9, 10) for b in range(-2, 3))
    spec = two_spec(0, -2)
    spec["campus"]["transformers"]["TR3"]["tap"] = oltc(pos=-2, lo=-2, hi=2)
    camp = build_campus(spec)
    log = {}
    solve_cases(camp, two_rows(0.0, 40.0), retap=Taps(camp, PROFILE).hook(True, log))
    got = log["intact"]
    assert got["TR1"] < 0 and two_direct(0.0, 40.0, got["TR1"], got["TR3"]) == 0.0


def test_a_lower_group_whose_buses_are_in_band_keeps_its_file_tap():
    """50 MW on MV2 is out of band at neutral; TR1 brings it back. LV1, under
    TR3 at -6, is then in band (both by brute force here), so TR3 keeps -6
    and TR1 takes the in-band position nearest neutral."""
    in_band = [a for a in range(-9, 10) if two_direct(50.0, 30.0, a, -6) == 0.0]
    assert in_band and two_direct(50.0, 30.0, 0, -6) > 0.0
    camp = build_campus(two_spec(0, -6))
    log = {}
    solve_cases(camp, two_rows(50.0, 30.0), retap=Taps(camp, PROFILE).hook(True, log))
    assert log["intact"] == {"TR1": min(in_band, key=abs), "TR3": -6}


def test_a_groups_range_is_what_every_unit_reaches_from_its_own_neutral():
    """TR1 at neutral 0 over -9..9, TR2 at neutral 1 over -6..12: offsets
    -7..9 by hand. A unit with no on-load data leaves the group fixed."""
    spec = pair_spec(pos=0)
    spec["campus"]["transformers"]["TR2"]["tap"] = oltc(pos=1, neutral=1, lo=-6, hi=12)
    (g,) = Taps(build_campus(spec), PROFILE).groups
    assert (g.lo, g.hi, g.neutral, g.oltc, g.controlled) == (-7, 9, (0, 1), True, True)


def test_the_pcc_bus_has_no_band_in_the_tap_search():
    """The PCC voltage is the grid's set-point: the search judges every
    other bus, each against the EU band for its voltage."""
    camp = build_campus(two_spec())
    assert Taps(camp, PROFILE).bands == {"MV1": (LO, HI), "MV2": (LO, HI), "LV1": (LO, HI)}


def test_each_n_minus_1_case_starts_from_the_intact_taps():
    """Unequal units (10 % and 16 %) at 40 MW: in band at neutral intact,
    and each outage needs its own position (brute force here). Each case is
    searched from the intact taps, not from the case before it."""
    spec = pair_spec(pos=0)
    spec["campus"]["transformers"]["TR2"]["vk_percent"] = t(16.0)
    spec["campus"]["transformers"]["TR1"]["vk_percent"] = t(10.0)

    def direct(pos, out=None):
        net = pair_direct(40.0, 0.85, pos, out)
        if net is None:
            return math.inf
        for i, vk in ((0, 10.0), (1, 16.0)):
            net.trafo.at[i, "vk_percent"] = vk
        pp.runpp(net)
        return worst_by_hand(net)

    best = {out: min(range(-9, 10), key=lambda p: (round(direct(p, out), 12), abs(p))) for out in (None, 0, 1)}
    assert best[None] == 0 and best[0] != best[1]
    camp = build_campus(spec)
    log = {}
    solve_cases(camp, dark(40.0), retap=Taps(camp, PROFILE).hook(True, log))
    assert log == {"intact": {"TR1": 0, "TR2": 0}, "N-1:TR1": {"TR2": best[0]}, "N-1:TR2": {"TR1": best[1]}}


# --------------------------------------------------------------------------
# the rounds of Q and taps, on stand-in steps (the order by hand)
# --------------------------------------------------------------------------

class _R:
    def __init__(self, name):
        self.name, self.converged = name, True


def _steps(excursions, moves):
    """Stand-ins: ``dispatch(taps)`` names its round, ``solve`` returns the
    next excursion, ``search`` the next taps; every call is logged."""
    calls, exc, mv = [], iter(excursions), iter(moves)

    def dispatch(taps):
        calls.append(("dispatch", dict(taps)))
        return _R(f"Q{len([c for c in calls if c[0] == 'dispatch'])}")

    def solve(r, taps):
        calls.append(("solve", r.name, dict(taps)))
        return "net", next(exc)

    def search(net):
        calls.append(("search",))
        return next(mv)

    return calls, dispatch, solve, search


def test_the_rounds_dispatch_q_first_search_with_it_held_then_resettle_until_the_taps_stay():
    calls, dispatch, solve, search = _steps([0.02, 0.004, 0.004], [{"T": -2}, {"T": -3}, {"T": -3}])
    r, taps, hunted = tap_rounds(dispatch, solve, search, {"T": 0})
    assert calls == [("dispatch", {"T": 0}), ("solve", "Q1", {"T": 0}), ("search",),
                     ("dispatch", {"T": -2}), ("solve", "Q2", {"T": -2}), ("search",),
                     ("dispatch", {"T": -3}), ("solve", "Q3", {"T": -3}), ("search",)]
    assert (r.name, taps, hunted) == ("Q3", {"T": -3}, False)


def test_an_hour_in_band_after_the_dispatch_is_never_searched():
    calls, dispatch, solve, search = _steps([0.0], [])
    r, taps, hunted = tap_rounds(dispatch, solve, search, {"T": 1})
    assert calls == [("dispatch", {"T": 1}), ("solve", "Q1", {"T": 1})]
    assert (r.name, taps, hunted) == ("Q1", {"T": 1}, False)


def test_taps_still_moving_at_the_cap_keep_the_round_with_the_smallest_excursion_and_are_flagged():
    exc = [0.03, 0.01, 0.02, 0.01, 0.05]
    moves = [{"T": 1}, {"T": 0}, {"T": 1}, {"T": 0}, {"T": 1}]
    calls, dispatch, solve, search = _steps(exc, moves)
    r, taps, hunted = tap_rounds(dispatch, solve, search, {"T": 0})
    assert TAP_ROUNDS == 3
    assert [c[0] for c in calls].count("dispatch") == TAP_ROUNDS + 1           # one per tap change, plus the first
    assert [c[0] for c in calls].count("search") == TAP_ROUNDS + 1
    assert (r.name, taps, hunted) == ("Q2", {"T": 1}, True)                    # 0.01 first, not the last 0.01


# --------------------------------------------------------------------------
# the investment re-check: taps act inside it
# --------------------------------------------------------------------------

def single_spec(pf=0.98):
    spec = pair_spec(pos=None, pf=pf)
    del spec["campus"]["transformers"]["TR2"]
    return spec


def t60(**tap):
    return tr("T60", 60.0, 1.0e6, vk=30.0, tap=lib_oltc(**tap) if tap is not None else None)


def test_a_voltage_compensation_cannot_lift_is_fixed_by_the_taps_when_the_unit_has_an_oltc(tmp_path):
    """The case of test_campus_invest's unresolved voltage (MV2 below 0.90 pu
    on a 30 % unit, solved here), with the unit given an on-load tap
    changer: the taps bring MV2 back, the STATCOM is not bought, and the
    reported voltages are the directly written net's at the reported taps."""
    assert solve_direct(H7, [(60.0, 30.0)]).res_bus["vm_pu"].min() < 0.9
    lib = library(tmp_path, transformers=[t60()],
                  statcoms=[comp("statcoms", "ST10", 10.0, 400e3), comp("statcoms", "ST20", 20.0, 700e3)])
    table, sel = hourly((2030, 7, H7, {}))
    out = select_assets(single_spec(), table, sel, lib, WIDE, PROFILE)
    assert out["unresolved"] == [] and out["history"].empty
    assert row(out, "reactive")["kind"] == "none"
    comp_ = out["compliance"].set_index("check")
    assert comp_.at["campus_voltage", "status_with_measures"] == "pass"
    detail = comp_.at["campus_voltage", "detail_with_measures"]
    assert "after the on-load tap changers act" in detail and "TR1 -" in detail
    taps = out["taps"]
    assert list(taps.columns) == ["period", "hour", "case", "transformer", "group", "tap_pos", "ratio_pct", "moved_by"]
    (_, r), = taps.iterrows()
    assert (r["case"], r["transformer"], r["group"]) == ("intact", "TR1", "TR1")
    assert r["moved_by"] == r["tap_pos"] < 0
    assert r["ratio_pct"] == pytest.approx(100.0 * (1 + r["tap_pos"] * 0.015))
    # the re-solve: the written tap on a direct net with the hour's P (Q 0: the band holds without it)
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    pp.create_transformer_from_parameters(net, 0, 1, sn_mva=60.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                          vk_percent=30.0, pfe_kw=25.0, i0_percent=0.05, tap_side="hv", tap_neutral=0,
                                          tap_min=-9, tap_max=9, tap_step_percent=1.5, tap_pos=int(r["tap_pos"]),
                                          tap_changer_type="Ratio")
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"] = 45.0
    net.load.at[0, "q_mvar"] = 45.0 * math.tan(math.acos(0.98))
    for name in ("BESS1", "PV1", "GEN1"):
        net.sgen.loc[net.sgen["name"] == name, "p_mw"] = H7[name]
    assert set(out["dispatch"]["q_mvar"]) == {0.0}
    pp.runpp(net)
    bus = out["state"].study.bus
    for b in ("MV1", "MV2"):
        want = float(net.res_bus.loc[net.bus["name"] == b, "vm_pu"].iloc[0])
        assert float(bus.loc[bus["bus"] == b, "vm_pu"].iloc[0]) == pytest.approx(want, abs=1e-9)
    assert worst_by_hand(net) == 0.0
    assert out["scope"]["pcc_tap_control"] == "campus"


def test_a_tap_range_too_short_is_reported_exhausted(tmp_path):
    """A changer that can only lower the LV voltage (0..+2) cannot lift MV2:
    the walk does not move, and the failure names the range end."""
    lib = library(tmp_path, transformers=[t60(lo=0, hi=2)], statcoms=[comp("statcoms", "ST10", 10.0, 400e3)])
    table, sel = hourly((2030, 7, H7, {}))
    out = select_assets(single_spec(), table, sel, lib, WIDE, PROFILE)
    got = row(out, "reactive")
    assert got["status"] == "unresolved"
    assert "range exhausted: TR1 at +0 (min)" in got["reason"] and "MV2 0.8" in got["reason"]
    assert set(out["taps"]["tap_pos"]) == {0}


def test_the_grid_operators_pcc_taps_never_move_and_the_reason_says_whose_they_are(tmp_path):
    lib = library(tmp_path, transformers=[t60()], statcoms=[comp("statcoms", "ST10", 10.0, 400e3)])
    table, sel = hourly((2030, 7, H7, {}))
    out = select_assets(single_spec(), table, sel, lib, WIDE, PROFILE, pcc_tap_control="grid_operator")
    assert set(out["taps"]["moved_by"]) == {0}
    got = row(out, "reactive")
    assert got["status"] == "unresolved" and "TR1's taps are the grid operator's (pcc_tap_control)" in got["reason"]
    assert out["scope"]["pcc_tap_control"] == "grid_operator"
    with pytest.raises(ContractError, match="pcc_tap_control"):
        select_assets(single_spec(), table, sel, lib, WIDE, PROFILE, pcc_tap_control="nobody")


def test_a_pcc_voltage_out_of_band_is_the_grid_set_point_and_never_moves_a_tap(tmp_path):
    """The grid's set-point at 1.13 pu is above the 110 kV band (1.118). The
    existing 80 MVA unit, at tap +5, keeps the 20 kV buses in band (solved
    here), so no tap moves, and the PCC failure is reported as the
    operator's voltage."""
    spec = single_spec()
    spec["campus"]["pcc"]["vm_pu"] = t(1.13)
    spec["campus"]["transformers"]["TR1"].update(sn_mva=t(80.0), existing=True, tap=oltc(pos=5))
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    pp.create_transformer_from_parameters(net, 0, 1, sn_mva=80.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                          vk_percent=12.0, pfe_kw=25.0, i0_percent=0.05, tap_side="hv", tap_neutral=0,
                                          tap_min=-9, tap_max=9, tap_step_percent=1.5, tap_pos=5,
                                          tap_changer_type="Ratio")
    net.ext_grid.at[0, "vm_pu"] = 1.13
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"] = 45.0
    net.load.at[0, "q_mvar"] = 45.0 * math.tan(math.acos(0.98))
    for name in ("BESS1", "PV1", "GEN1"):
        net.sgen.loc[net.sgen["name"] == name, "p_mw"] = H7[name]
    pp.runpp(net)
    assert worst_by_hand(net) == 0.0 and float(net.res_bus.at[0, "vm_pu"]) > 1.118
    lib = library(tmp_path, transformers=[tr("T60", 60.0, 1.0e6, tap=lib_oltc())],
                  statcoms=[comp("statcoms", "ST10", 10.0, 400e3)])
    table, sel = hourly((2030, 7, H7, {}))
    out = select_assets(spec, table, sel, lib, WIDE, PROFILE)
    assert row(out, "transformer TR1")["status"] == "kept"
    assert len(out["taps"]) and set(out["taps"]["tap_pos"]) == {5} and set(out["taps"]["moved_by"]) == {0}
    got = row(out, "reactive")
    assert got["status"] == "unresolved" and got["reason"].startswith("pcc_voltage")
    assert not out["state"].feasible and not out["state"].else_feasible
    assert "the grid set-point is outside the band: the operator's voltage, not a campus measure" in got["reason"]


SET_POINT = "the grid set-point is outside the band: the operator's voltage, not a campus measure"


def test_a_pcc_voltage_failure_is_reported_at_once_and_buys_nothing(tmp_path):
    """Owner, 2026-10-13: a PCC voltage failure skips the reactive
    escalation. The campus of the test above (the grid's set-point at
    1.13 pu, every campus voltage in band, solved there): the reactive need
    stays at its first candidate, no compensation, and is reported
    unresolved with the set-point reason in the first re-check. Before
    the decision it was escalated to the STATCOM first, then reported,
    with the STATCOM priced."""
    spec = single_spec()
    spec["campus"]["pcc"]["vm_pu"] = t(1.13)
    spec["campus"]["transformers"]["TR1"].update(sn_mva=t(80.0), existing=True, tap=oltc(pos=5))
    lib = library(tmp_path, transformers=[tr("T60", 60.0, 1.0e6, tap=lib_oltc())],
                  statcoms=[comp("statcoms", "ST10", 10.0, 400e3)])
    table, sel = hourly((2030, 7, H7, {}))
    out = select_assets(spec, table, sel, lib, WIDE, PROFILE)
    h = out["history"]
    assert len(h) == 1                                                        # no escalation round
    assert (h.at[0, "iteration"], h.at[0, "need"], h.at[0, "check"]) == (1, "reactive", "pcc_voltage")
    assert h.at[0, "from"] == h.at[0, "to"] == "none"
    got = row(out, "reactive")
    assert got["status"] == "unresolved" and got["reason"].startswith("pcc_voltage")
    assert SET_POINT in got["reason"]
    assert pd.isna(got["library_id"]) and pd.isna(got["capex_eur"])         # nothing bought for it, so no cost
    assert not out["spec"]["campus"].get("statcoms") and not out["spec"]["campus"].get("capacitor_banks")
    assert float(out["cost"]["capex_eur"].sum()) == 0.0
    assert [u["need"] for u in out["unresolved"]] == ["reactive"]
    assert out["compliance"].set_index("check").at["pcc_voltage", "status_with_measures"] == "fail"


def test_a_pcc_voltage_failure_leaves_the_other_failures_to_escalate_as_before(tmp_path):
    """The grid's set-point at 1.125 pu (above 1.118) with a campus voltage
    that also fails once compensation is dispatched. The PCC is reported at
    once; the campus voltage still takes its one reactive escalation and is
    then reported with the taps' reason, as it is with the set-point in
    band (1.115 pu, the oracle run here): the same escalations of the
    campus voltage, the same purchase."""
    lib = library(tmp_path, transformers=[tr("T60", 60.0, 1.0e6)],
                  statcoms=[comp("statcoms", "ST4", 4.0, 200e3), comp("statcoms", "ST10", 10.0, 400e3)])
    table, sel = hourly((2030, 7, H7, {}))

    def run(vm):
        spec = single_spec(pf=0.95)
        spec["campus"]["pcc"]["vm_pu"] = t(vm)
        spec["campus"]["transformers"]["TR1"].update(sn_mva=t(80.0), existing=True)
        return select_assets(spec, table, sel, lib, ReactiveRequirement(3.0, "t", "assumed"), PROFILE)

    in_band, out = run(1.115), run(1.125)
    steps = ["iteration", "need", "from", "to", "check"]
    campus = in_band["history"][steps]
    assert list(campus["check"]) == ["campus_voltage", "campus_voltage"]   # the oracle escalates once
    assert list(campus["to"]) == ["1 x ST4", "1 x ST4"]
    h = out["history"][steps]
    assert h[h["check"] == "pcc_voltage"].values.tolist() == [[1, "reactive", "none", "none", "pcc_voltage"]]
    assert h[h["check"] != "pcc_voltage"].reset_index(drop=True).equals(campus)
    assert row(out, "reactive")["library_id"] == row(in_band, "reactive")["library_id"] == "ST4"
    reason = row(out, "reactive")["reason"]
    assert reason.startswith("pcc_voltage") and SET_POINT in reason
    assert "campus_voltage" in reason and "TR1 has no on-load tap data" in reason


def test_a_need_reported_for_the_pcc_still_gets_the_iteration_cap_reason(tmp_path):
    """The campus of the test above, stopped after one re-check: the PCC is
    reported in it, and the campus voltage, which would have escalated,
    adds the cap's reason to the same reactive need."""
    lib = library(tmp_path, transformers=[tr("T60", 60.0, 1.0e6)],
                  statcoms=[comp("statcoms", "ST4", 4.0, 200e3), comp("statcoms", "ST10", 10.0, 400e3)])
    table, sel = hourly((2030, 7, H7, {}))
    spec = single_spec(pf=0.95)
    spec["campus"]["pcc"]["vm_pu"] = t(1.125)
    spec["campus"]["transformers"]["TR1"].update(sn_mva=t(80.0), existing=True)
    out = select_assets(spec, table, sel, lib, ReactiveRequirement(3.0, "t", "assumed"), PROFILE, max_iter=1)
    assert list(out["history"]["check"]) == ["pcc_voltage"]
    reason = row(out, "reactive")["reason"]
    assert reason.startswith("pcc_voltage") and SET_POINT in reason
    assert reason.endswith("stopped at the iteration cap (1)") and "| campus_voltage" in reason
    assert pd.isna(row(out, "reactive")["library_id"])


def test_the_voltage_excursion_judged_for_an_escalation_leaves_the_pcc_out():
    """The excursion a reactive escalation must reduce is the campus
    voltages' only: the PCC's is the grid's set-point, constant here, and
    would hide a campus improvement smaller than it."""
    from gridspine.static.campus_invest import _excursion
    frame = pd.DataFrame({"check": ["pcc_voltage", "campus_voltage", "campus_voltage", "pcc_reactive"],
                          "status_as_is": ["fail", "fail", "pass", "fail"],
                          "value": [1.13, 0.895, 0.80, 50.0], "limit": [1.118, 0.90, 0.90, 3.0]})
    assert _excursion(frame) == pytest.approx(0.005)
    assert _excursion(frame.iloc[[0, 3]]) == 0.0


def test_the_milp_buys_nothing_for_a_pcc_voltage_failure(tmp_path):
    """The MILP has no escalation: the PCC voltage does not move with the
    campus's Q (the grid's set-point), so no point buys compensation for it.
    No point is feasible either, so the MILP returns C8's result, which
    now buys nothing for it."""
    spec = single_spec()
    spec["campus"]["pcc"]["vm_pu"] = t(1.13)
    spec["campus"]["transformers"]["TR1"].update(sn_mva=t(80.0), existing=True, tap=oltc(pos=5))
    lib = library(tmp_path, transformers=[tr("T60", 60.0, 1.0e6, tap=lib_oltc())],
                  statcoms=[comp("statcoms", "ST10", 10.0, 400e3)])
    table, sel = hourly((2030, 7, H7, {}))
    out = select_assets_milp(spec, table, sel, lib, WIDE, PROFILE)
    assert out["fallback"] == "no AC-feasible point was found"
    assert all("reactive: none" in c for c in out["milp_history"]["choice"])
    assert pd.isna(row(out, "reactive")["library_id"]) and float(out["cost"]["capex_eur"].sum()) == 0.0
    assert SET_POINT in row(out, "reactive")["reason"]


def test_the_q_dispatch_is_resettled_at_the_taps_it_ends_with(tmp_path):
    """An existing 80 MVA unit at tap +6 holds the 20 kV buses low; the
    battery holds the PCC on its 3 Mvar band edge. The taps move, the
    transformer's reactive losses with them, and Q is dispatched again: on
    a net written directly with the reported tap and the battery's reported
    Q, the PCC sits on the band edge (within the dispatch tolerance), and
    every 20 kV bus is in band."""
    spec = single_spec()
    spec["campus"]["transformers"]["TR1"].update(sn_mva=t(80.0), existing=True, tap=oltc(pos=6))
    hour = {"DC_LOAD": -40.0, "BESS1": -12.0, "PV1": 0.0, "GEN1": 0.0}
    lib = library(tmp_path, transformers=[t60()])
    table, sel = hourly((2030, 3, hour, {}))
    out = select_assets(spec, table, sel, lib, ReactiveRequirement(3.0, "t", "assumed"), PROFILE)
    assert out["unresolved"] == [] and row(out, "transformer TR1")["status"] == "kept"
    (tap,) = out["taps"]["tap_pos"]
    assert tap != 6
    q = float(out["dispatch"].set_index("element").at["inverters", "q_mvar"])
    assert q > 0
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    pp.create_transformer_from_parameters(net, 0, 1, sn_mva=80.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                          vk_percent=12.0, pfe_kw=25.0, i0_percent=0.05, tap_side="hv", tap_neutral=0,
                                          tap_min=-9, tap_max=9, tap_step_percent=1.5, tap_pos=int(tap),
                                          tap_changer_type="Ratio")
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"] = 40.0
    net.load.at[0, "q_mvar"] = 40.0 * math.tan(math.acos(0.98))
    for name, p_mw in hour.items():
        if name != "DC_LOAD":
            net.sgen.loc[net.sgen["name"] == name, "p_mw"] = p_mw
    net.sgen.loc[net.sgen["name"] == "BESS1", "q_mvar"] = q
    pp.runpp(net)
    assert float(net.res_ext_grid["q_mvar"].sum()) == pytest.approx(3.0, abs=0.011)
    assert worst_by_hand(net) == 0.0


def test_an_investment_whose_hours_pass_is_exactly_todays_with_tap_data_or_without(tmp_path):
    """Every hour in band at neutral: the bought units' on-load taps change
    nothing, not the flows, the dispatch, the investment or the report."""
    hours = ((2030, 7, H7, {}), (2030, 19, {"DC_LOAD": -30.0, "BESS1": 5.0, "PV1": 0.0, "GEN1": 0.0}, {}))
    table, sel = hourly(*hours)
    got = {}
    for name, tap in (("plain", None), ("oltc", lib_oltc())):
        lib = library(tmp_path, transformers=[tr("T63", 63.0, 1.2e6, tap=tap)],
                      statcoms=[comp("statcoms", "ST10", 10.0, 400e3)])
        got[name] = select_assets(pair_spec(pos=None, pf=0.98), table, sel, lib, WIDE, PROFILE)
    a, b = got["plain"], got["oltc"]
    for k in ("investment", "cost", "compliance", "dispatch", "history", "pcc", "short_circuit"):
        pd.testing.assert_frame_equal(a[k], b[k], obj=k)
    for x, y in ((a["state"].study.bus, b["state"].study.bus), (a["state"].study.trafo, b["state"].study.trafo)):
        pd.testing.assert_frame_equal(x, y)
    assert a["taps"].empty
    assert len(b["taps"]) == 2 * (2 + 1 + 1) and set(b["taps"]["moved_by"]) == {0}   # the units in service
    for r in b["state"].study.reactive.values():                                  # no tap set-point either
        assert r.taps == {} and "trafo_tap" not in r.setpoints
    assert b["spec"]["campus"]["transformers"]["TR1"]["tap"]["pos"] == 0


# --------------------------------------------------------------------------
# the MILP sets taps by the same rule inside every AC evaluation
# --------------------------------------------------------------------------

def test_the_milp_and_c8_both_take_the_tap_where_a_tap_or_a_statcom_would_fix_the_voltage(tmp_path):
    """The 30 % unit with an OLTC, and a STATCOM in the library. By brute
    force over the reactive options (none, ST10, ST20), each with the tap
    rule's own oracle (every position solved directly): 'none' is in band
    and costs nothing, so it is the minimum; C8 and the MILP agree."""
    def in_band_somewhere(q):
        for p in range(-9, 10):
            net = direct_net()
            net.trafo.drop(net.trafo.index, inplace=True)
            pp.create_transformer_from_parameters(
                net, 0, 1, sn_mva=60.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4, vk_percent=30.0,
                pfe_kw=25.0, i0_percent=0.05, tap_side="hv", tap_neutral=0, tap_min=-9, tap_max=9,
                tap_step_percent=1.5, tap_pos=p, tap_changer_type="Ratio")
            net.line.at[0, "max_i_ka"] = 3.0
            net.load.at[0, "p_mw"] = 45.0
            net.load.at[0, "q_mvar"] = 45.0 * math.tan(math.acos(0.98))
            for name in ("BESS1", "PV1", "GEN1"):
                net.sgen.loc[net.sgen["name"] == name, "p_mw"] = H7[name]
            if q:
                pp.create_sgen(net, 1, p_mw=0.0, q_mvar=q)
            pp.runpp(net)
            if worst_by_hand(net) == 0.0:
                return True
        return False

    costs = {"none": 0.0, "ST10": 400e3, "ST20": 700e3}
    feasible = [k for k, q in (("none", 0.0), ("ST10", 0.0), ("ST20", 0.0)) if in_band_somewhere(q)]
    assert min(feasible, key=costs.get) == "none"
    lib = library(tmp_path, transformers=[t60()],
                  statcoms=[comp("statcoms", "ST10", 10.0, 400e3), comp("statcoms", "ST20", 20.0, 700e3)])
    table, sel = hourly((2030, 7, H7, {}))
    c8 = select_assets(single_spec(), table, sel, lib, WIDE, PROFILE)
    out = select_assets_milp(single_spec(), table, sel, lib, WIDE, PROFILE, c8=c8)
    for res in (c8, out):
        assert row(res, "reactive")["kind"] == "none" and res["unresolved"] == []
        assert (res["taps"]["moved_by"] < 0).all()
    assert out["scope"]["pcc_tap_control"] == "campus"
    # the MILP's own AC evaluation sets the taps: its warm start (C8's choice) is AC-feasible there
    assert bool(out["milp_history"]["feasible"].iloc[0])


def test_the_milps_reference_dispatch_sets_the_taps_as_c8_does(tmp_path):
    """The margin is judged on C8's dispatch, re-run by the MILP for every
    point (``reference``): with the taps set, MV2 there is the directly
    written net's at C8's reported tap."""
    from gridspine.static.campus_milp import _Problem
    lib = library(tmp_path, transformers=[t60()])
    table, sel = hourly((2030, 7, H7, {}))
    c8 = select_assets(single_spec(), table, sel, lib, WIDE, PROFILE)
    (tap,) = c8["taps"]["tap_pos"]
    assert tap < 0
    prob = _Problem(single_spec(), table, lib, WIDE, SizingCriteria(), c8["state"], "campus")
    flows, ok = prob.reference(build_campus(c8["spec"]))
    assert ok
    net = direct_net()
    net.trafo.drop(net.trafo.index, inplace=True)
    pp.create_transformer_from_parameters(net, 0, 1, sn_mva=60.0, vn_hv_kv=110.0, vn_lv_kv=20.0, vkr_percent=0.4,
                                          vk_percent=30.0, pfe_kw=25.0, i0_percent=0.05, tap_side="hv", tap_neutral=0,
                                          tap_min=-9, tap_max=9, tap_step_percent=1.5, tap_pos=int(tap),
                                          tap_changer_type="Ratio")
    net.line.at[0, "max_i_ka"] = 3.0
    net.load.at[0, "p_mw"] = 45.0
    net.load.at[0, "q_mvar"] = 45.0 * math.tan(math.acos(0.98))
    for name in ("BESS1", "PV1", "GEN1"):
        net.sgen.loc[net.sgen["name"] == name, "p_mw"] = H7[name]
    pp.runpp(net)
    vm = flows[(2030, 7)]["intact"].bus.set_index("bus")["vm_pu"]
    assert vm["MV2"] == pytest.approx(float(net.res_bus.at[2, "vm_pu"]), abs=1e-9)
    assert prob.tap_control == "campus"


def test_the_milp_leaves_the_grid_operators_pcc_taps_alone(tmp_path):
    """With pcc_tap_control grid_operator the MILP, C8 inside it and every
    AC evaluation keep the PCC unit at its file tap. C8 cannot lift MV2; the
    MILP finds a point of its own (inverter Q may serve the voltages), and
    its taps, read from its own evaluation, have not moved."""
    lib = library(tmp_path, transformers=[t60()],
                  statcoms=[comp("statcoms", "ST10", 10.0, 400e3)])
    table, sel = hourly((2030, 7, H7, {}))
    out = select_assets_milp(single_spec(), table, sel, lib, WIDE, PROFILE, pcc_tap_control="grid_operator",
                             max_iter=2)
    assert out["scope"]["pcc_tap_control"] == "grid_operator"
    assert out["fallback"] is None and len(out["taps"]) and set(out["taps"]["moved_by"]) == {0}


# --------------------------------------------------------------------------
# the tap note when the worst case is the outage of a group's first unit
# --------------------------------------------------------------------------

def _first_unit_out():
    """The pair, TR2 at its own neutral 1 (-6..12): the group's offsets are
    -7..9, its position read on TR1's scale (neutral 0). The worst campus
    reading is in the outage of TR1, the group's first unit, where only TR2
    has a position: 1 - 3 = -2, offset -3 from its neutral, so the group
    stands at -3 (worked by hand). Intact both units sit at the file's taps."""
    from gridspine.static.campus_taps import tap_table
    spec = pair_spec(pos=0)
    spec["campus"]["transformers"]["TR2"]["tap"] = oltc(pos=1, neutral=1, lo=-6, hi=12)
    tapper = Taps(build_campus(spec), PROFILE)
    taps = tap_table([
        {"period": 2030, "hour": 7, "case": "intact", "transformer": "TR1", "group": "TR1+TR2", "tap_pos": 0,
         "ratio_pct": 100.0, "moved_by": 0},
        {"period": 2030, "hour": 7, "case": "intact", "transformer": "TR2", "group": "TR1+TR2", "tap_pos": 1,
         "ratio_pct": 100.0, "moved_by": 0},
        {"period": 2030, "hour": 7, "case": "N-1:TR1", "transformer": "TR2", "group": "TR1+TR2", "tap_pos": -2,
         "ratio_pct": 95.5, "moved_by": -3}])
    return tapper, taps


def test_the_tap_note_gives_the_groups_position_when_its_first_unit_is_the_one_out():
    from gridspine.static.campus_taps import compliance_note
    tapper, taps = _first_unit_out()
    assert [g.name for g in tapper.searched] == ["TR1+TR2"]
    bus = pd.DataFrame([{"period": 2030, "hour": 7, "case": "intact", "bus": "MV2", "vm_pu": 0.97},
                        {"period": 2030, "hour": 7, "case": "N-1:TR1", "bus": "MV2", "vm_pu": 0.905}])
    assert "taps at (2030, 7) (N-1:TR1): TR1+TR2 -3" in compliance_note(tapper, bus, taps)
    # with the first unit in service the note reads it, as before
    bus.loc[0, "vm_pu"] = 0.901
    assert "taps at (2030, 7) (intact): TR1+TR2 +0" in compliance_note(tapper, bus, taps)


def test_the_reason_gives_the_groups_position_when_its_first_unit_is_the_one_out():
    """Out of band in the outage of TR1: the reason reads the group at -3
    (TR2's position on TR1's scale), not TR1's file position."""
    tapper, taps = _first_unit_out()
    bus = pd.DataFrame([{"period": 2030, "hour": 7, "case": "N-1:TR1", "bus": "MV2", "vm_pu": 0.885}])
    why = tapper.diagnose(bus, taps)
    assert "TR1+TR2 at -3: a further step does not reduce the excursion" in why
    assert "MV2 0.885 pu at (2030, 7) (N-1:TR1)" in why


def test_with_its_first_unit_in_service_the_group_reads_that_unit_even_when_another_sits_elsewhere():
    """A unit the file puts at another offset (TR2 at +4, offset +3) does not
    speak for the group while the first unit is in service: the note reads TR1."""
    from gridspine.static.campus_taps import compliance_note
    tapper, taps = _first_unit_out()
    taps.loc[(taps["case"] == "intact") & (taps["transformer"] == "TR2"), "tap_pos"] = 4
    bus = pd.DataFrame([{"period": 2030, "hour": 7, "case": "intact", "bus": "MV2", "vm_pu": 0.901}])
    assert "taps at (2030, 7) (intact): TR1+TR2 +0" in compliance_note(tapper, bus, taps)
