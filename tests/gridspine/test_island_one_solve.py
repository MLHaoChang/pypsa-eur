"""
The island's minimum fault current and its phase relays, solved with every source at once (E2-13).

The currents of several sources do not simply add: gensets on one bus share the voltage drop of the cable to the
fault, and part of a converter's current flows back into the gensets. By hand, sources on bus A and the fault at the
end of a cable Zc, with Zg the gensets in parallel, c the voltage factor (1.0) and I the converters' current:

    Ik = (c Un / sqrt 3 + |Zg| I) / |Zc + Zg|

and after decay, with d = mu or lambda / x of each genset's own current from the solve with gensets alone, d goes in
front of c Un / sqrt 3.
"""

import copy
import dataclasses
import math

import pandapower.shortcircuit as sc
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import island_sc as ISC
from gridspine.static import island_sc_seq as SEQ
from tests.gridspine.fixed_cable_temperature import cables_at_80_degc  # noqa: F401
from tests.gridspine.test_campus import t
from tests.gridspine.test_island_relays import feeder, relay
from tests.gridspine.test_island_sc import a_genset_island
from tests.gridspine.test_island_schema import genset, gfm_bess

SQ3 = math.sqrt(3.0)
UN = 20.0
S_G = 12.5
IRG = S_G / (SQ3 * UN)
SEES, BLIND = "sees the fault", "protection blind in island"


def battery(mva, k=1.1):
    island = gfm_bess()
    island["k_gfm_min"] = t(k)
    return {
        "kind": "bess",
        "p_mw": t(0.9 * mva),
        "e_mwh": t(mva),
        "s_mva": t(mva),
        "k_sc": t(1.1),
        "rx_sc": t(0.1),
        "island": island,
    }


def diesel(**island):
    return {
        "kind": "genset",
        "p_mw": t(10.0),
        "s_mva": t(S_G),
        "xd_pp": t(0.15),
        "rx_sc": t(0.07),
        "island": {**genset(), **island},
    }


def cable(a, b, km):
    return {
        "from_bus": a,
        "to_bus": b,
        "length_km": t(km),
        "r_ohm_per_km": t(0.2),
        "x_ohm_per_km": t(0.12),
        "c_nf_per_km": t(0.0),
        "max_i_ka": t(1.0),
    }


def one_bus(km, gensets, mva, pickup, timing="instantaneous", island=None, **extra):
    """``gensets`` diesels and one grid-forming battery on bus A, a cable to C, a relay on it."""
    units = {f"G{k}": {**diesel(**(island or {})), "bus": "A"} for k in range(gensets)}
    if mva:
        units["BA"] = {**battery(mva), "bus": "A"}
    if timing == "instantaneous":
        extra.setdefault("t_min_s", t(0.1))
    return build_campus(
        {
            "campus": {
                "name": "ONE_BUS",
                "f_hz": 50,
                "pcc": {
                    "bus": "A",
                    "vn_kv": UN,
                    "vm_pu": t(1.0),
                    "sk_max_mva": t(300.0),
                    "sk_min_mva": t(200.0),
                    "rx_max": t(0.1),
                    "rx_min": t(0.1),
                },
                "buses": {"C": {"vn_kv": UN}},
                "cables": {"F": cable("A", "C", km)},
                "units": units,
                "relays": [relay("R", "F", "C", pickup, timing, **extra)],
            }
        }
    )


def by_hand(km, gensets, mva, decay=None):
    """The fault current at C in kA (module docstring); ``decay`` of x."""
    f_t = 1.0 + 0.004 * (80.0 - 20.0)
    zc = complex(0.2 * f_t, 0.12) * km
    kg = 1.1 / (1.0 + 0.15 * 0.6)
    zg = kg * complex(0.07 * 0.15, 0.15) * UN**2 / S_G / gensets
    alone = UN / SQ3 / abs(zc + zg)
    d = decay(alone / gensets / IRG) if decay else 1.0
    return d * alone + abs(zg) * 1.1 * mva / (SQ3 * UN) / abs(zc + zg)


def the_relay(camp, **kw):
    return ISC.relay_check(camp, **kw).set_index("relay").loc["R"]


def at_bus(camp, bus, col="ikss_min_ka", **kw):
    return ISC.island_fault_levels(camp, **kw).set_index("bus").at[bus, col]


# ── the finding's table ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "km,gensets,mva,literal",
    [(5.0, 4, 0.0, 5.146), (5.0, 2, 40.0, 4.388), (10.0, 2, 40.0, 3.260)],
)
def test_the_minimum_at_the_bus_and_the_relays_initial_current_are_the_current_of_every_source_together(
    km, gensets, mva, literal
):
    assert by_hand(km, gensets, mva) == pytest.approx(literal, abs=6e-4)
    camp = one_bus(km, gensets, mva, 0.1)
    assert at_bus(camp, "C") == pytest.approx(by_hand(km, gensets, mva), rel=1e-9)
    r = the_relay(camp)
    assert r.initial_ka == pytest.approx(by_hand(km, gensets, mva), rel=1e-9)


@pytest.mark.parametrize("km,pickup,literal", [(5.0, 2.5, 3.609), (10.0, 2.0, 2.874)])
def test_the_relay_that_was_said_to_see_the_fault_is_blind(km, pickup, literal):
    r = the_relay(one_bus(km, 2, 40.0, pickup))
    hand = by_hand(km, 2, 40.0, lambda x: ISC.mu(x, 0.1))
    assert hand == pytest.approx(literal, abs=6e-4)
    assert r.relay_ka == pytest.approx(hand, rel=1e-9)
    assert r.fault_total_ka == pytest.approx(
        hand, rel=1e-9
    ) and r.bypass_ka == pytest.approx(0.0, abs=1e-9)
    assert r.verdict == BLIND and "the island drives only" in r.detail
    assert "relay's" not in r.detail  # one voltage: nothing to say about it


# ── decay ───────────────────────────────────────────────────────────────────


def test_a_time_delayed_relay_takes_lambda_of_each_gensets_own_current():
    r = the_relay(
        one_bus(
            5.0,
            2,
            40.0,
            0.1,
            "time_delayed",
            island={"excitation": "none", "xd_sat": t(2.0)},
        )
    )
    assert r.relay_ka == pytest.approx(
        by_hand(5.0, 2, 40.0, lambda x: 0.5 / x), rel=1e-9
    )


def test_a_sustained_current_above_the_initial_one_does_not_raise_it():
    r = the_relay(
        one_bus(60.0, 2, 40.0, 0.01, "time_delayed", island={"excitation": "avr_pmg"})
    )
    assert r.relay_ka == pytest.approx(r.initial_ka, rel=1e-9)


def test_decay_takes_the_gensets_current_at_its_own_terminals():
    """Two gensets, one 10 km further away: each decays by its own current, not by its part at the fault."""
    spec = feeder(
        [relay("R", "F2", "C", 0.1, "instantaneous", t_min_s=t(0.1))], b_unit=None
    )["campus"]
    spec["cables"]["F1"] = cable("A", "B", 10.0)
    spec["units"] = {"G0": {**diesel(), "bus": "A"}, "G1": {**diesel(), "bus": "B"}}
    camp = build_campus({"campus": spec})
    f_t, zg = 1.24, 1.1 / 1.09 * complex(0.0105, 0.15) * UN**2 / S_G
    z1, z2 = complex(0.2 * f_t, 0.12) * 10.0, complex(0.1 * f_t, 0.1)
    zp = 1.0 / (1.0 / (zg + z1) + 1.0 / zg)
    ik = UN / SQ3 / (zp + z2)
    far, near = ik * zp / (zg + z1), ik * zp / zg
    d = [ISC.mu(abs(i) / IRG, 0.1) for i in (far, near)]
    assert d[0] > d[1]
    # both decayed currents end in the fault, as the network without its machines carries them
    assert the_relay(camp).relay_ka == pytest.approx(
        abs(d[0] * far + d[1] * near), rel=1e-9
    )


def with_a_transformer(vn_hv=20.0, caps=None):
    """Gensets and a battery on the 20 kV bus A, a 20/6.3 kV transformer to M, a cable on to N."""
    spec = {
        "name": "TRAFO",
        "f_hz": 50,
        "pcc": {
            "bus": "A",
            "vn_kv": 20.0,
            "vm_pu": t(1.0),
            "sk_max_mva": t(300.0),
            "sk_min_mva": t(200.0),
            "rx_max": t(0.1),
            "rx_min": t(0.1),
        },
        "buses": {"M": {"vn_kv": 6.3}, "N": {"vn_kv": 6.3}},
        "transformers": {
            "T": {
                "hv_bus": "A",
                "lv_bus": "M",
                "sn_mva": t(10.0),
                "vn_hv_kv": t(vn_hv),
                "vn_lv_kv": t(6.3),
                "vk_percent": t(8.0),
                "vkr_percent": t(0.6),
                "pfe_kw": t(0.0),
                "i0_percent": t(0.0),
            }
        },
        "cables": {"F": cable("M", "N", 0.5)},
        "units": {
            "G0": {**diesel(), "bus": "A"},
            "G1": {**diesel(), "bus": "A"},
            "BA": {**battery(20.0), "bus": "A"},
            "BM": {**battery(4.0), "bus": "M"},
        },
        "relays": [
            relay("R", "T", "N", 0.1, "instantaneous", t_min_s=t(0.1), side="hv"),
            relay("RF", "F", "N", 0.1),
        ],
    }
    if caps:
        spec["buses"]["N2"] = {"vn_kv": 6.3}
        spec["series_capacitors"] = caps
        spec["relays"][0]["fault_bus"] = spec["relays"][1]["fault_bus"] = "N2"
    return spec


@pytest.mark.parametrize("vn_hv", [20.0, 21.0])
def test_without_decay_the_relay_solve_is_the_one_solve(monkeypatch, vn_hv):
    monkeypatch.setattr(ISC, "mu", lambda x, t_min: 1.0)
    camp = build_campus({"campus": with_a_transformer(vn_hv)})
    r = the_relay(camp)
    assert r.fault_total_ka == pytest.approx(at_bus(camp, "N"), rel=1e-9)
    assert r.relay_ka == pytest.approx(r.initial_ka, rel=1e-12)


def test_the_one_solve_holds_beside_a_bypassed_series_capacitor(monkeypatch):
    monkeypatch.setattr(ISC, "mu", lambda x, t_min: 1.0)
    camp = build_campus(
        {
            "campus": with_a_transformer(
                caps={
                    "SC": {
                        "from_bus": "N",
                        "to_bus": "N2",
                        "xc_ohm": t(0.05),
                        "protection": "bypassed",
                    }
                }
            )
        }
    )
    r = the_relay(camp)
    assert r.fault_total_ka == pytest.approx(at_bus(camp, "N2"), rel=1e-9)
    assert at_bus(camp, "N2") == pytest.approx(at_bus(camp, "N"), rel=1e-9)


# ── against pandapower: gensets alone ───────────────────────────────────────


@pytest.mark.parametrize("unit_trafo", [False, True])
def test_gensets_alone_keep_pandapowers_minimum(unit_trafo):
    camp = build_campus(a_genset_island(with_unit_trafo=unit_trafo))
    net = ISC.machine_net(camp, {"G"}, island=True, case="min")
    sc.calc_sc(net, case="min")
    levels = ISC.island_fault_levels(camp).set_index("bus")["ikss_min_ka"]
    for i, name in net.bus["name"].items():
        assert levels[name] == pytest.approx(
            float(net.res_bus_sc.at[i, "ikss_ka"]), rel=1e-6
        )


def test_a_relay_on_a_transformer_is_judged_at_its_hv_side():
    spec = with_a_transformer()
    del spec["units"]["BM"], spec["units"]["BA"]
    camp = build_campus({"campus": spec})
    r = the_relay(camp)
    assert r.initial_ka == pytest.approx(at_bus(camp, "N") * 6.3 / 20.0, rel=1e-9)
    assert r.bypass_ka == pytest.approx(
        0.0, abs=1e-9
    )  # all of it passes the relay, seen at 20 kV


def test_the_whole_current_named_beside_a_blind_transformer_relay_is_at_the_relays_voltage():
    spec = with_a_transformer()
    camp = build_campus({"campus": spec})
    seen = the_relay(camp)
    whole = seen.fault_total_ka * 6.3 / 20.0
    assert seen.relay_ka < whole < seen.fault_total_ka
    # between the two: blinded by infeed; above both, though below the current at 6.3 kV: too little current
    spec["relays"][0]["i_pickup_ka"] = t(
        (seen.relay_ka + whole) / 2.0 / 1.5, "datasheet"
    )
    r = the_relay(build_campus({"campus": copy.deepcopy(spec)}))
    assert (
        r.verdict == BLIND
        and "infeed that bypasses" in r.detail
        and f"of {whole:.3f} kA (at the relay's 20 kV)" in r.detail
    )
    spec["relays"][0]["i_pickup_ka"] = t(
        (whole + seen.fault_total_ka) / 2.0 / 1.5, "datasheet"
    )
    r = the_relay(build_campus({"campus": spec}))
    assert (
        r.verdict == BLIND
        and f"drives only {whole:.3f} kA into the fault (at the relay's 20 kV)"
        in r.detail
    )


@pytest.mark.parametrize("hv_kv,lv_kv", [(20.0, 6.3), (22.0, 6.3), (20.0, 6.0)])
@pytest.mark.parametrize("branch", ["T", "UP"])
def test_an_off_nominal_transformer_makes_no_bypass_of_its_own(hv_kv, lv_kv, branch):
    """
    Everything passes the relay, on the transformer or on the cable before it; the whole current is moved to the
    relay's voltage with the transformer's own ratio.
    """
    spec = with_a_transformer(hv_kv)
    del spec["units"]["BM"], spec["relays"][1]
    spec["buses"]["A0"] = {"vn_kv": 20.0}
    spec["cables"]["UP"] = cable("A0", "A", 1.0)
    for u in spec["units"].values():
        u["bus"] = "A0"
    spec["transformers"]["T"]["vn_lv_kv"] = t(lv_kv)
    spec["relays"][0]["branch"] = branch
    if branch == "UP":
        del spec["relays"][0]["side"]  # a cable has none
    seen = the_relay(build_campus({"campus": copy.deepcopy(spec)}))
    assert seen.bypass_ka == pytest.approx(0.0, abs=1e-9)
    assert seen.relay_ka == pytest.approx(seen.fault_total_ka * lv_kv / hv_kv, rel=1e-9)
    spec["relays"][0]["i_pickup_ka"] = t(1.05 * seen.relay_ka / 1.5, "datasheet")
    blind = the_relay(build_campus({"campus": spec}))
    assert (
        blind.verdict == BLIND and f"drives only {seen.relay_ka:.3f} kA" in blind.detail
    )


# ── converters, the sensitivity and the largest source out ──────────────────


def test_converters_alone_all_reach_the_fault():
    camp = build_campus(feeder([relay("R", "F2", "C", 0.1)]))
    assert the_relay(camp).relay_ka == pytest.approx(2.0 * 22.0 / (SQ3 * UN), rel=1e-9)


def test_two_current_limits_and_the_largest_source_out_each_get_their_own_solve():
    r = the_relay(one_bus(5.0, 2, 40.0, 0.1), sensitivity=[1.2, 2.0])
    mu = lambda x: ISC.mu(x, 0.1)  # noqa: E731
    alone = by_hand(5.0, 2, 0.0, mu)
    backflow = (by_hand(5.0, 2, 40.0, mu) - alone) / 1.1
    assert r["relay_ka_at_1.2"] == pytest.approx(alone + 1.2 * backflow, rel=1e-9)
    assert r["relay_ka_at_2"] == pytest.approx(alone + 2.0 * backflow, rel=1e-9)
    assert r.largest_out == "BA" and r.relay_n1_ka == pytest.approx(alone, rel=1e-9)


def test_a_fault_net_is_never_reused_for_another_case():
    camp, cache = one_bus(5.0, 2, 40.0, 0.1), {}
    src = ISC._sources(camp, None)
    a = SEQ._net_at(camp, src, True, "min", "drop", "C", cache)
    assert SEQ._net_at(camp, src, True, "min", "drop", "A", cache) is a
    fewer = {u: s for u, s in src.items() if u != "G1"}
    half = {**src, "G1": src["G1"] / 2.0}
    others = [
        SEQ._net_at(camp, src, True, "min", "drop", "C", cache, gfm_override=1.5),
        SEQ._net_at(camp, src, True, "min", "keep", "C", cache),
        SEQ._net_at(camp, src, True, "max", "drop", "C", cache),
        SEQ._net_at(camp, src, False, "min", "drop", "C", cache),
        SEQ._net_at(camp, fewer, True, "min", "drop", "C", cache),
        SEQ._net_at(camp, half, True, "min", "drop", "C", cache),
    ]
    assert len({id(x) for x in (a, *others)}) == 7


# ── the direction of the current ────────────────────────────────────────────


def test_a_backflow_through_the_relay_is_not_seeing_the_fault():
    """
    A small genset at A, a very large battery at B, the fault 10 km on: the battery lifts B so far that current
    flows from B through F1 into the genset, away from the fault.
    """
    spec = feeder([relay("R", "F1", "C", 0.01)], b_unit=None)["campus"]
    spec["cables"]["F2"] = cable("B", "C", 10.0)
    spec["units"] = {
        "G0": {**diesel(), "bus": "A"},
        "BB": {**battery(400.0), "bus": "B"},
    }
    r = the_relay(build_campus({"campus": spec}))
    assert r.relay_ka < -0.015  # beyond the pickup, the other way
    assert r.verdict == BLIND and "away from the fault" in r.detail
    assert r.bypass_ka > r.fault_total_ka


def test_a_relay_on_a_branch_without_a_source_behind_it_sees_nothing():
    camp = build_campus(feeder([relay("R", "F2", "A", 0.01)]))
    r = the_relay(camp)
    assert r.relay_ka == pytest.approx(0.0, abs=1e-12) and r.verdict == BLIND
    assert (
        r.bypass_ka == pytest.approx(r.fault_total_ka, rel=1e-9)
        and "away" not in r.detail
    )


def test_a_relay_in_a_part_the_fault_does_not_reach_sees_nothing():
    camp = build_campus(feeder([relay("R", "F2", "A", 0.01)]))
    net = copy.deepcopy(camp.net)
    net.line.loc[net.line["name"] == "F1", "in_service"] = (
        False  # B and C, with the battery at B, on their own
    )
    r = the_relay(dataclasses.replace(camp, net=net))
    own = 22.0 / (SQ3 * UN)
    assert r.relay_ka == 0.0 and r.verdict == BLIND
    assert r.fault_total_ka == pytest.approx(
        own, rel=1e-9
    ) and r.bypass_ka == pytest.approx(own, rel=1e-9)


def test_in_a_loop_the_direction_is_named_as_not_judged():
    spec = feeder([relay("R", "F1", "C", 0.1)], b_unit=None)["campus"]
    spec["cables"]["F3"] = cable("A", "C", 1.0)
    looped = the_relay(build_campus({"campus": spec}))
    assert looped.verdict == SEES and "direction not judged" in looped.detail
    radial = the_relay(build_campus(feeder([relay("R", "F1", "C", 0.1)], b_unit=None)))
    assert radial.verdict == SEES and "direction" not in radial.detail


# ── what cannot be calculated ───────────────────────────────────────────────


def test_a_genset_without_island_data_makes_the_time_delayed_relay_not_calculated():
    camp = one_bus(5.0, 2, 40.0, 0.1, "time_delayed")
    island = copy.deepcopy(camp.island)
    del island["units"]["G1"]
    r = the_relay(dataclasses.replace(camp, island=island))
    assert r.verdict == ISC.NOT_CALCULATED and "G1" in r.detail
    assert math.isnan(r.relay_ka) and math.isnan(r.fault_total_ka) and r.initial_ka > 0


def test_the_reason_names_only_the_gensets_without_island_data():
    camp = one_bus(5.0, 2, 40.0, 0.1, "time_delayed")
    island = copy.deepcopy(camp.island)
    del island["units"]["G1"], island["units"]["BA"]
    detail = the_relay(dataclasses.replace(camp, island=island)).detail
    assert detail.startswith("no island data for G1, ")


def test_a_minimum_the_solver_cannot_give_is_not_calculated_with_its_reason(
    monkeypatch,
):
    camp = one_bus(5.0, 2, 40.0, 0.1)
    real = SEQ.solve_fault

    def no_answer(sn, bus, fault):
        res = real(sn, bus, fault)
        return (
            dataclasses.replace(res, ik_ka=math.nan, determinable=False, note="no path")
            if bus == "C"
            else res
        )

    monkeypatch.setattr(SEQ, "solve_fault", no_answer)
    levels = ISC.island_fault_levels(camp).set_index("bus")
    assert (
        math.isnan(levels.at["C", "ikss_min_ka"])
        and levels.at["C", "method_min"] == "not calculated: no path"
    )
    assert levels.at["A", "method_min"] == ISC.METHOD_MIN


def test_a_minimum_that_only_fails_with_one_source_out_keeps_its_own_figure(
    monkeypatch,
):
    camp = one_bus(5.0, 2, 40.0, 0.1)
    real = SEQ.solve_fault

    def no_answer_without_the_battery(sn, bus, fault):
        res = real(sn, bus, fault)
        return (
            res
            if sn.conv
            else dataclasses.replace(
                res, ik_ka=math.nan, determinable=False, note="no path"
            )
        )

    monkeypatch.setattr(SEQ, "solve_fault", no_answer_without_the_battery)
    row = ISC.island_fault_levels(camp).set_index("bus").loc["C"]
    assert row.ikss_min_ka == pytest.approx(
        by_hand(5.0, 2, 40.0), rel=1e-9
    ) and math.isnan(row.ikss_min_n1_ka)
    assert row.method_min == f"{ISC.METHOD_MIN}; with one out not calculated: no path"


# ── a genset with only some of its units running ────────────────────────────


def test_the_rating_in_the_units_table_sets_rated_current_and_reactance():
    """An hour with half a genset's units running hands over the campus with that rating (x''d per unit of it)."""
    whole = one_bus(5.0, 1, 0.0, 0.1)
    units = whole.units.copy()
    units.loc["G0", ["p_mw", "s_mva"]] /= 2.0
    r = the_relay(dataclasses.replace(whole, units=units))
    zg = 1.1 / 1.09 * complex(0.0105, 0.15) * UN**2 / (S_G / 2.0)
    ik = UN / SQ3 / abs(zg + complex(0.2 * 1.24, 0.12) * 5.0)
    assert r.initial_ka == pytest.approx(ik, rel=1e-9)
    assert r.relay_ka == pytest.approx(ISC.mu(ik / (IRG / 2.0), 0.1) * ik, rel=1e-9)


# ── what the figures must not depend on ─────────────────────────────────────


def test_the_power_base_of_the_network_changes_nothing():
    camp = one_bus(5.0, 2, 40.0, 0.1)
    net = copy.deepcopy(camp.net)
    net.sn_mva = 100.0 * float(net.sn_mva)
    other = the_relay(dataclasses.replace(camp, net=net))
    for col in ("relay_ka", "initial_ka", "fault_total_ka", "relay_n1_ka"):
        assert other[col] == pytest.approx(the_relay(camp)[col], rel=1e-9)


def test_a_part_without_a_current_names_the_whole_fault_current_beside_it():
    camp = build_campus(feeder([relay("R", "F2", "A", 0.01)]))
    net = copy.deepcopy(camp.net)
    net.line.loc[net.line["name"] == "F1", "in_service"] = False
    detail = the_relay(dataclasses.replace(camp, net=net)).detail
    assert f"sees 0.000 of {22.0 / (SQ3 * UN):.3f} kA" in detail


@pytest.mark.parametrize("cut_off", [False, True])
def test_a_relay_that_is_not_calculated_says_only_that(cut_off):
    """In a loop, or in a part the fault does not reach: no figure, and nothing about a direction."""
    spec = feeder([relay("R", "F2", "A", 0.01)], b_unit=None, genset_at_a=True)[
        "campus"
    ]
    spec["cables"]["F3"] = cable("A", "C", 1.0)
    camp = build_campus({"campus": spec})
    net, island = copy.deepcopy(camp.net), copy.deepcopy(camp.island)
    if cut_off:
        net.line.loc[net.line["name"].isin(["F1", "F3"]), "in_service"] = False
    del island["units"]["G"]
    r = the_relay(dataclasses.replace(camp, net=net, island=island))
    assert r.verdict == ISC.NOT_CALCULATED and math.isnan(r.relay_ka)
    assert "G" in r.detail and "direction" not in r.detail
