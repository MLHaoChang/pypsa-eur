"""
Switches in the load flow, the transformer groups, the taps and the voltage check.

* a closed coupler against the same campus with one bus in place of two, and
  an open one against the campus without it;
* a bus without supply: found from the topology, never a pass.
"""

import math
from types import SimpleNamespace

import pandapower as pp
import pandas as pd
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import campus_flow as F
from gridspine.static.campus_compliance import (
    NO_RESULT,
    READS,
    Supply,
    Unsolved,
    _reactive_row,
    _switch_row,
    _voltage,
    campus_compliance,
    unsolved_cases,
)
from gridspine.static.campus_reactive import (
    ReactiveRequirement,
    compensation_bus,
    reactive_need,
    size_compensation,
)
from gridspine.static.campus_taps import Taps, excursion, voltage_bands
from gridspine.static.switches import (
    DEAD,
    IN_A_LOOP,
    NO_BALANCE,
    SWITCH_COLUMNS,
    at_connection_point,
    dead_buses,
    joined,
    never_supplied,
    switch_flow,
    unjudged,
    with_position,
)
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_taps import oltc
from tests.gridspine.test_switches_campus import (
    _campus,
    coupler,
    transfer_campus,
    two_bars,
)

PROFILE = load_grid_code("eu_rfg_dcc_ce")


def one_bar(spec):
    """``spec`` with MV1 in place of MV3 and without its switches."""
    c = spec["campus"]
    del c["buses"]["MV3"], c["switches"]
    for tr in c["transformers"].values():
        for end in ("hv_bus", "lv_bus"):
            tr[end] = tr[end].replace("MV3", "MV1")
    for u in c["units"].values():
        u["bus"] = u["bus"].replace("MV3", "MV1")
    return spec


def names(net, buses):
    return sorted(str(net.bus.at[b, "name"]) for b in buses)


# --------------------------------------------------------------------------
# buses that count as one, and buses without supply


def test_the_buses_a_closed_switch_joins_are_one_group():
    for position, groups in (("open", 5), ("closed", 4)):
        net = _campus(two_bars(normal_position=position)).net
        node = joined(net)
        index = dict(zip(net.bus["name"], net.bus.index))
        assert set(node) == set(net.bus.index)
        # PCC, MV1, MV2, MV3: one fewer when the coupler joins two of them
        assert len(set(node.values())) == groups - 1
        assert (node[index["MV1"]] == node[index["MV3"]]) == (position == "closed")


def test_a_bus_without_supply_is_found_from_the_topology():
    campus = _campus(transfer_campus("open"))
    net = campus.net
    assert names(net, dead_buses(net)) == ["MV4"]
    net.trafo.loc[net.trafo["name"] == "TR2", "in_service"] = False
    assert names(net, dead_buses(net)) == ["MV3", "MV4"]
    fed = with_position(campus, {"BC-20": "closed", "TS-123456789": "MV3"})
    assert dead_buses(fed.net) == set()


# --------------------------------------------------------------------------
# groups


def test_transformers_on_both_sides_of_a_closed_coupler_are_one_group():
    assert F.trafo_groups(_campus(two_bars())) == {"TR1": ["TR1"], "TR2": ["TR2"]}
    campus = _campus(two_bars(normal_position="closed"))
    assert F.trafo_groups(campus) == {"TR1+TR2": ["TR1", "TR2"]}


def test_a_transformer_behind_a_closed_switch_at_the_connection_point_is_at_it():
    for position, held in (("open", {"TR1"}), ("closed", {"TR1", "TR2"})):
        spec = two_bars()
        c = spec["campus"]
        c["buses"]["HV2"] = {"vn_kv": 110.0}
        c["transformers"]["TR2"]["hv_bus"] = "HV2"
        c["switches"]["HV"] = coupler(
            from_bus="PCC", to_bus="HV2", normal_position=position
        )
        c["pcc"].update(tie_normally_open=True, p_connection_mw=t(40.0))
        campus = _campus(spec)
        assert F.held_transformers(campus) == held
        assert ("HV2" in voltage_bands(campus, PROFILE)) == (position == "open")
        at_pcc = {g.name for g in Taps(campus, PROFILE).groups if g.pcc}
        assert at_pcc == held
        if position == "closed":  # both stand at the connection point
            assert {g.depth for g in Taps(campus, PROFILE).groups} == {0}


def test_compensation_never_goes_to_a_bus_without_supply():
    campus = _campus(two_bars())
    assert compensation_bus(campus) == "MV1"
    campus.net.trafo.loc[campus.net.trafo["name"] == "TR1", "in_service"] = False
    assert compensation_bus(campus) == "MV3"
    campus.net.trafo["in_service"] = False
    assert compensation_bus(campus) == "PCC"


def test_compensation_goes_to_a_transformer_at_the_connection_point():
    spec = mill()
    c = spec["campus"]
    c["buses"]["LOW"] = {"vn_kv": 0.4}
    low = {**c["transformers"]["TA"], "hv_bus": "A", "lv_bus": "LOW"}
    low.update(vn_hv_kv=t(10.0), vn_lv_kv=t(0.4), sn_mva=t(1.0))
    c["transformers"] = {"T-LOW": low, **c["transformers"]}
    assert compensation_bus(_campus(spec)) == "A"


# --------------------------------------------------------------------------
# taps


def tapped(spec):
    for tr in spec["campus"]["transformers"].values():
        tr["tap"] = oltc()
    return spec


def seen(tapper):
    return [(g.name, g.depth, g.pcc, g.fed, g.zone) for g in tapper.groups]


def test_a_closed_coupler_gives_the_tap_groups_of_one_bus():
    spec = two_bars(normal_position="closed")
    # a transformer below each side, at the same depth once the bars are one
    for name, bus in (("LT1", "MV1"), ("LT3", "MV3")):
        low = spec["campus"]["transformers"][name] = dict(
            spec["campus"]["transformers"]["TR1"]
        )
        spec["campus"]["buses"][f"{name}-LV"] = {"vn_kv": 10.0}
        low.update(hv_bus=bus, lv_bus=f"{name}-LV", vn_hv_kv=t(20.0), vn_lv_kv=t(10.0))
    closed = seen(Taps(_campus(tapped(spec)), PROFILE))
    one = seen(Taps(_campus(tapped(one_bar(spec))), PROFILE))
    drop = [(n, d, p, f - {"MV3"}, z - {"MV3"}) for n, d, p, f, z in closed]
    assert drop == one
    assert "MV3" in closed[0][3]


def test_a_bus_joined_to_the_connection_point_is_fed_by_no_group():
    spec = mill()
    c = spec["campus"]
    c["buses"].update(HV2={"vn_kv": 33.0}, LOW={"vn_kv": 0.4})
    c["transformers"]["TB"]["hv_bus"] = "HV2"
    c["switches"]["HV"] = coupler(
        from_bus="PCC", to_bus="HV2", normal_position="closed"
    )
    for name, bus in (("LA", "A"), ("LB", "B")):  # A reaches HV2 through LOW, B and TB
        low = c["transformers"][name] = {**c["transformers"]["TA"], "hv_bus": bus}
        low.update(lv_bus="LOW", vn_hv_kv=t(10.0), vn_lv_kv=t(0.4), sn_mva=t(1.0))
    tapper = Taps(_campus(tapped(spec)), PROFILE)
    assert all(g.fed <= set(tapper.bands) for g in tapper.groups)
    assert math.isfinite(tapper.out_of_band(_campus(spec).net))


def test_an_open_coupler_leaves_each_side_to_its_own_taps():
    groups = {g.name: g for g in Taps(_campus(tapped(two_bars())), PROFILE).groups}
    assert groups["TR1"].fed == {"MV1", "MV2"} and groups["TR2"].fed == {"MV3"}


def test_a_voltage_that_is_no_number_is_the_worst_excursion_wherever_it_stands():
    bands = {"A": (0.9, 1.1), "B": (0.9, 1.1)}
    nan = math.nan
    for vm in ({"A": nan, "B": 1.0}, {"A": 1.0, "B": nan}, {"A": nan, "B": 0.5}):
        assert excursion(vm, bands) == math.inf
    # a bus without supply is not judged here, and hides nothing
    assert excursion({"A": None, "B": 0.5}, bands) == pytest.approx(0.4)
    assert excursion({"A": 0.8, "B": None}, bands) == pytest.approx(0.1)


@pytest.mark.parametrize("order", [("MV1", "MV2"), ("MV2", "MV1")])
def test_the_worst_reading_of_the_taps_is_the_one_that_is_no_number(order):
    vm = {"MV1": math.nan, "MV2": 0.5}
    bus = pd.DataFrame(
        [
            {"period": 2030, "hour": 0, "case": "intact", "bus": b, "vm_pu": vm[b]}
            for b in order
        ]
    )
    worst = Taps(_campus(tapped(two_bars())), PROFILE).worst(bus)
    assert worst[0] == math.inf and worst[3] == "MV1"


def test_the_tap_search_leaves_out_a_bus_without_supply():
    spec = tapped(transfer_campus("open"))
    del spec["campus"]["units"]["DC_4"]
    campus = _campus(spec)
    tapper = Taps(campus, PROFILE)
    vm = tapper._vm(campus.net)
    assert vm["MV4"] is None and all(v > 0 for b, v in vm.items() if b != "MV4")
    assert math.isfinite(tapper.out_of_band(campus.net))


# --------------------------------------------------------------------------
# the load flow, sizing and the checks


def mill(position="A", transformers=("TA", "TB"), **ratings):
    """
    A paper mill at 33 kV without a battery: TA feeds board A, TB board B, a
    transfer switch puts the pump board on A or B, and a coupler joins A and B.
    """

    def unit(vk):
        return {
            "sn_mva": t(20.0),
            "vn_hv_kv": t(33.0),
            "vn_lv_kv": t(10.0),
            "vk_percent": t(vk),
            "vkr_percent": t(0.5),
            "pfe_kw": t(12.0),
            "i0_percent": t(0.05),
        }

    trafos = {
        "TA": {"hv_bus": "PCC", "lv_bus": "A", **unit(8.0)},
        "TB": {"hv_bus": "PCC", "lv_bus": "B", **unit(12.0)},
    }
    rated = {k: t(v) for k, v in ratings.items()}
    return {
        "campus": {
            "name": "MILL",
            "f_hz": 50,
            "pcc": {
                "bus": "PCC",
                "vn_kv": 33.0,
                "vm_pu": t(1.0),
                "sk_max_mva": t(900.0),
                "sk_min_mva": t(600.0),
                "rx_max": t(0.1),
                "rx_min": t(0.12),
            },
            "buses": {b: {"vn_kv": 10.0} for b in ("A", "B", "PUMP_BOARD")},
            "transformers": {k: trafos[k] for k in transformers},
            "units": {
                "PRESS": {"kind": "load", "bus": "A", "p_mw": t(6.0), "pf": t(0.95)},
                "DRYER": {"kind": "load", "bus": "B", "p_mw": t(4.0), "pf": t(1.0)},
                "PUMPS": {
                    "kind": "load",
                    "bus": "PUMP_BOARD",
                    "p_mw": t(3.0),
                    "pf": t(0.8),
                },
            },
            "switches": {
                "TS-PUMPS": {
                    "kind": "transfer_switch",
                    "load_bus": "PUMP_BOARD",
                    "source_buses": ["A", "B"],
                    "normal_position": position,
                    **rated,
                },
                "BC": coupler(from_bus="A", to_bus="B", **rated),
            },
        }
    }


def hour(campus, **mw):
    """The hourly rows: every load at its rated power, or what ``mw`` says."""
    u = campus.units
    sign = u["kind"].map(lambda k: -1.0 if k == "load" else 0.0)
    p = {n: sign[n] * u.at[n, "p_mw"] for n in u.index} | {n: -v for n, v in mw.items()}
    return pd.DataFrame({"unit_id": list(p), "p_mw": list(p.values()), "status": 1})


REQ = ReactiveRequirement(5.0, "test clause", "assumed", 20.0)


def report(campus, *hours, sc_ok=True, supply=True):
    """The tables of a study over ``hours`` and the compliance rows, as the campus study joins them."""
    flows, reactive, cases = {}, {}, []
    tables = {"bus": [], "trafo": [], "pcc": [], "q": []}
    for h, rows in enumerate(hours):
        key = (2030, h)
        flows[key] = F.solve_cases(campus, rows)
        r = reactive[key] = reactive_need(campus, rows, REQ)
        at = {"period": 2030, "hour": h}
        for case, f in flows[key].items():
            cases.append((2030, h, case, f))
            for name in ("bus", "trafo"):
                tables[name] += [
                    {**at, "case": case, **x}
                    for x in getattr(f, name).to_dict("records")
                ]
            tables["pcc"].append(
                {**at, "case": case, "converged": f.converged, "p_mw": f.pcc_p_mw}
            )
        q = ("converged", "q0_mvar", "q_final_mvar", "q_inverters_mvar")
        tables["q"].append(
            {
                **at,
                **{k: getattr(r, k) for k in q},
                "compliant_without": r.compliant_without,
            }
        )
    net = campus.net
    sizing = F.size_transformers(flows, campus)
    sc = pd.DataFrame(
        [
            {
                "bus": "A",
                "rated_ka": 25.0,
                "ikss_max_ka": 10.0,
                "adequate": sc_ok,
                "detail": "",
                "period": 2030,
            }
        ]
    )
    frame = campus_compliance(
        bus=pd.DataFrame(tables["bus"]),
        trafo=pd.DataFrame(tables["trafo"]),
        reactive=pd.DataFrame(tables["q"]),
        sizing=sizing,
        compensation=size_compensation(reactive),
        short_circuit=sc,
        requirement={
            "q_limit_mvar": 5.0,
            "clause": "c",
            "source": "assumed",
            "p_ref_mw": 20.0,
        },
        profile=PROFILE,
        pcc_bus="PCC",
        bus_kv=dict(zip(net.bus["name"], net.bus["vn_kv"])),
        pcc=pd.DataFrame(tables["pcc"]),
        supply=Supply(cases, at_connection_point(campus)) if supply else None,
    )
    assert set(frame["check"]) <= set(READS)  # which unsolved cases each row reads
    return flows, reactive, sizing, frame.set_index("check")


@pytest.mark.parametrize("position, board", [("A", "A"), ("B", "B")])
def test_a_transfer_switch_puts_its_load_on_the_source_it_stands_on(position, board):
    campus = _campus(mill(position))
    f = F.solve_cases(campus, hour(campus))["intact"]
    # the same mill with the pumps connected to that board, without any switch
    plain = mill()
    c = plain["campus"]
    del c["switches"], c["buses"]["PUMP_BOARD"]
    c["units"]["PUMPS"]["bus"] = board
    one = _campus(plain)
    want = F.solve_cases(one, hour(one))["intact"]
    assert f.converged and f.no_supply == "" and f.not_supplied == ()
    assert f.pcc_p_mw == pytest.approx(want.pcc_p_mw, abs=1e-6)
    assert list(f.trafo["s_mva"]) == pytest.approx(list(want.trafo["s_mva"]), abs=1e-6)
    vm = dict(zip(f.bus["bus"], f.bus["vm_pu"]))
    assert vm["PUMP_BOARD"] == vm[board]


def test_an_open_transfer_switch_leaves_a_loaded_board_without_supply():
    campus = _campus(mill("open"))
    rows = hour(campus)
    f = F.solve_cases(campus, rows)["intact"]
    assert not f.converged and math.isnan(f.pcc_p_mw) and f.bus.empty and f.trafo.empty
    assert f.no_supply == (
        "No supply: “PUMPS” at bus “PUMP_BOARD” has no way to the grid connection "
        "through closed switches. Open: “TS-PUMPS”."
    )
    r = reactive_need(campus, rows, REQ)
    assert (r.converged, r.no_supply) == (False, f.no_supply)


def test_the_words_for_one_for_two_and_for_many():
    assert never_supplied("bus", ["A", "B", "C"]) == (
        "Not judged: buses “A”, “B” and “C” have no supply in any hour."
    )
    assert never_supplied("transformer", list("ABCDE")).startswith(
        "Not judged: transformers “A”, “B”, “C”, “D” and “E” have"
    )
    assert "“A”, “B”, “C”, “D”, “E” and 2 more have" in never_supplied(
        "bus", list("ABCDEFG")
    )
    # two units on two buses behind one open switch
    spec = mill("open")
    c = spec["campus"]
    c["buses"]["FANS_BOARD"] = {"vn_kv": 10.0}
    c["switches"]["TIE"] = coupler(
        from_bus="PUMP_BOARD", to_bus="FANS_BOARD", normal_position="closed"
    )
    c["units"]["FANS"] = {**c["units"]["PUMPS"], "bus": "FANS_BOARD"}
    campus = _campus(spec)
    assert F.solve_cases(campus, hour(campus))["intact"].no_supply == (
        "No supply: “FANS” and “PUMPS” at buses “FANS_BOARD” and “PUMP_BOARD” have no "
        "way to the grid connection through closed switches. Open: “TS-PUMPS”."
    )


def test_the_power_of_a_load_without_supply_is_judged_hour_by_hour():
    campus = _campus(mill("open"))
    for mw, cut in ((0.0, False), (1e-6, False), (2e-6, True)):
        f = F.solve_cases(campus, hour(campus, PUMPS=mw))["intact"]
        assert (bool(f.no_supply), f.converged) == (cut, not cut), mw
        assert f.not_supplied == (() if cut else ("PUMP_BOARD",))
    assert "PUMP_BOARD" not in set(f.bus["bus"])
    # a unit that is off has no power either
    rows = hour(campus)
    rows.loc[rows["unit_id"] == "PUMPS", "status"] = 0
    assert F.solve_cases(campus, rows)["intact"].converged


def test_a_unit_that_feeds_in_on_a_dead_bus_has_no_supply_either():
    spec = mill("open")
    spec["campus"]["units"]["ROOF"] = {
        "kind": "pv",
        "bus": "PUMP_BOARD",
        "p_mw": t(1.0),
        "s_mva": t(1.1),
        "k_sc": t(1.1),
        "rx_sc": t(0.1),
    }
    campus = _campus(spec)
    f = F.solve_cases(campus, hour(campus, PUMPS=0.0, ROOF=-0.5))["intact"]
    assert f.no_supply.startswith("No supply: “ROOF” at bus “PUMP_BOARD” has")


def test_a_cut_hour_counts_and_fails_the_campus_voltage_and_nothing_else_passes():
    spec = mill("open", i_rated_ka=2.0)
    spec["campus"]["switches"]["BC"]["normal_position"] = "closed"
    campus = _campus(spec)  # in the idle hour every switch is judged
    idle = hour(campus, PUMPS=0.0)
    flows, reactive, sizing, rows = report(campus, idle, hour(campus))
    assert rows.at["campus_voltage", "status_as_is"] == "fail"
    assert rows.at["campus_voltage", "status_with_measures"] == "fail"
    assert rows.at["campus_voltage", "worst_hour"] == 1
    # the fault levels do not read the hours
    assert set(rows["status_as_is"].drop(["campus_voltage", "switchgear"])) == {
        "unknown"
    }
    assert "pass" not in set(rows["status_with_measures"].drop("switchgear"))
    assert rows.at["campus_voltage", "detail"].startswith(
        "Fails: “PUMP_BOARD” has units in operation"
    )
    for detail in rows["detail"].drop(["campus_voltage", "switchgear"]):
        assert detail.startswith(
            "No result in 1 of the 2 studied hours. First one: period 2030, hour 1, intact. "
            "No supply: “PUMPS” at bus “PUMP_BOARD” has"
        )
        assert "converge" not in detail and "no solution" not in detail
    assert not sizing["adequate"].any() and set(sizing["unconverged_hours"]) == {0}
    assert (sizing["recommended_unit_mva"] >= sizing["unit_rating_mva"]).all()
    assert (
        sizing["not_judged"]
        .str.startswith("No result in 1 of the 2 studied hours. First one: ")
        .all()
    )
    assert (
        size_compensation(reactive)["not_judged"]
        .str.contains("“PUMPS” at bus “PUMP_BOARD”")
        .all()
    )
    # the same campus without the cut hour passes
    fed = _campus(mill("A", i_rated_ka=2.0))
    _, reactive, sizing, rows = report(fed, hour(fed))
    ok = ["pcc_reactive", "pcc_voltage", "campus_voltage", "transformer_loading"]
    assert set(rows.loc[[*ok, "switchgear"], "status_as_is"]) == {"pass"}
    assert sizing["adequate"].all() and set(sizing["not_judged"]) == {""}
    assert "not_judged" not in size_compensation(reactive)


def test_a_study_whose_every_hour_is_cut_says_so_in_every_row():
    campus = _campus(mill("open"))
    _, _, _, rows = report(campus, hour(campus), hour(campus))
    assert rows.at["campus_voltage", "status_as_is"] == "fail"
    assert set(rows["status_as_is"].drop(["campus_voltage", "switchgear"])) == {
        "unknown"
    }
    assert "transformer_loading" in rows.index
    assert rows.at["switch_loading", "detail"].endswith(
        "Not judged: no studied hour has a load flow result."
    )
    assert not rows["detail"].str.contains("no bus of this kind").any()
    assert not rows["detail"].str.contains("no transformer between").any()


def test_an_hour_that_did_not_converge_is_not_called_without_supply():
    campus = _campus(mill("A"))
    sizing = F.size_transformers({(2030, 0): {"intact": F._not_converged()}}, campus)
    assert set(sizing["not_judged"]) == {""} and set(sizing["unconverged_hours"]) == {1}


def test_a_cut_hour_does_not_hide_the_size_an_overloaded_transformer_needs():
    spec = mill("open")
    spec["campus"]["transformers"]["TA"]["sn_mva"] = t(6.0)
    campus = _campus(spec)
    row = report(campus, hour(campus, PUMPS=0.0), hour(campus))[3].loc[
        "transformer_loading"
    ]
    assert row["status_as_is"] == "fail"
    assert "TA: 1 x 10 MVA recommended" in row["detail"]


def test_a_campus_with_switches_is_not_judged_without_its_supply():
    campus = _campus(mill("open"))
    tables = [hour(campus, PUMPS=0.0), hour(campus)]
    with pytest.raises(ContractError, match="has switches, so it needs supply"):
        report(campus, *tables, supply=False)


def test_a_cut_hour_does_not_hide_that_no_standard_size_is_large_enough():
    campus = _campus(mill("open"))
    big = F.HourFlow(
        True,
        *(math.nan,) * 3,
        pd.DataFrame({"trafo": ["TA"], "s_mva": [5000.0], "loading_pct": [900.0]}),
        pd.DataFrame(),
    )
    cut = F._not_converged(no_supply="No supply: “PUMPS”")
    for flows in ([big], [big, cut]):
        sizing = F.size_transformers(
            {(2030, h): {"intact": f} for h, f in enumerate(flows)}, campus
        ).set_index("group")
        assert math.isnan(sizing.at["TA", "recommended_unit_mva"])
        assert not sizing.at["TA", "adequate"]


def test_a_bus_a_closed_switch_joins_to_the_connection_point_is_judged_there_only():
    for position, there in (("open", set()), ("closed", {"HV2"})):
        spec = mill()
        c = spec["campus"]
        c["buses"]["HV2"] = {"vn_kv": c["pcc"]["vn_kv"]}
        c["transformers"]["TB"]["hv_bus"] = "HV2"
        c["switches"]["HV"] = coupler(
            from_bus="PCC", to_bus="HV2", normal_position=position
        )
        campus = _campus(spec)
        assert at_connection_point(campus) == there
        assert ("HV2" in voltage_bands(campus, PROFILE)) == (not there)
    c["pcc"]["vm_pu"] = t(1.2)
    _, _, _, rows = report(_campus(spec), hour(campus))
    assert rows.at["pcc_voltage", "status_as_is"] == "fail"
    assert "HV2" not in rows.at["campus_voltage", "detail"]


def test_an_hour_without_supply_is_not_named_as_one_without_solution():
    campus = _campus(mill("open"))
    cut, lost = hour(campus), hour(campus, PUMPS=0.0, PRESS=5000.0)
    flows, _, sizing, rows = report(campus, cut, lost, hour(campus, PUMPS=0.0))
    intact = [flows[2030, h]["intact"] for h in (0, 1)]
    assert [bool(f.no_supply) for f in intact] == [True, False]
    assert not any(f.converged for f in intact)
    assert set(sizing["unconverged_hours"]) == {1}
    for check in ("campus_voltage", "transformer_loading", "pcc_voltage"):
        detail = rows.at[check, "detail"]
        assert (
            "No result in 1 of the 3 studied hours. First one: period 2030, hour 0"
            in detail
        )
        assert "period 2030 hour 1 intact" in detail and "hour 0 intact" not in detail
        assert detail.index("No result in") < detail.index("No load-flow solution")
    report(campus, cut, lost)  # a cut hour says what to change, so it stands
    # without a cut hour a study without any solution is refused, as before
    with pytest.raises(ContractError, match="no selected hour has a load-flow"):
        report(campus, lost)


def test_a_failed_check_stays_failed_beside_a_cut_hour():
    campus = _campus(mill("open"))
    _, _, _, rows = report(campus, hour(campus), sc_ok=False)
    assert rows.at["switchgear", "status_as_is"] == "fail"


def test_only_a_bus_dead_in_every_solved_case_was_never_supplied():
    def flow(*dead, converged=True):
        return SimpleNamespace(converged=converged, not_supplied=dead)

    cases = [flow("X", "Y"), flow("X"), flow(converged=False)]
    supply = Supply([(2030, h, "intact", f) for h, f in enumerate(cases)])
    assert supply.never({"X", "Y"}, lambda f: f.not_supplied) == ["X"]


def test_a_transformer_without_supply_in_every_hour_is_not_adequate():
    spec = mill()
    c = spec["campus"]
    c["buses"]["HALL"] = {"vn_kv": 10.0}
    c["buses"]["HALL_LV"] = {"vn_kv": 0.4}
    c["transformers"]["TH"] = {
        **c["transformers"]["TA"],
        "hv_bus": "HALL",
        "lv_bus": "HALL_LV",
        "sn_mva": t(2.0),
        "vn_hv_kv": t(10.0),
        "vn_lv_kv": t(0.4),
    }
    c["switches"]["HALL-IN"] = coupler(from_bus="B", to_bus="HALL")
    campus = _campus(spec)
    flows, _, sizing, rows = report(campus, hour(campus))
    trafo = flows[(2030, 0)]["intact"].trafo.set_index("trafo")
    assert trafo.at["TH", "s_mva"] == 0.0 and math.isnan(trafo.at["TH", "loading_pct"])
    th = sizing.set_index("group").loc["TH"]
    assert not th["adequate"] and th["recommended_unit_mva"] == 2.0
    assert th["not_judged"] == (
        "Not judged: transformer “TH” has no supply in any hour."
    )
    assert sizing.set_index("group").at["TA", "adequate"]
    row = rows.loc["transformer_loading"]
    assert (
        row["status_as_is"] == "unknown"
        and "transformer “TH” has no supply" in row["detail"]
    )
    assert "MVA recommended" not in row["detail"]
    row = rows.loc["campus_voltage"]
    assert row["status_as_is"] == "unknown"
    assert row["detail"].startswith(
        "Not judged: buses “HALL” and “HALL_LV” have no supply in any hour."
    )
    # nothing is to be resized, so the voltages need no new check
    assert rows.at["pcc_voltage", "status_with_measures"] == "pass"
    # with the hall switched on, all of it is judged
    on = with_position(campus, {"TS-PUMPS": "A", "BC": "open", "HALL-IN": "closed"})
    _, _, sizing, rows = report(on, hour(on))
    assert sizing["adequate"].all()
    assert rows.at["campus_voltage", "status_as_is"] == "pass"


def test_a_bus_fed_only_while_a_healthy_transformer_is_out_fails():
    spec = two_bars()
    c = spec["campus"]
    c["transformers"]["TR2"]["lv_bus"] = "MV1"
    c["interlocks"] = {"IL": {"members": ["TR1", "BC-20"], "max_closed": 1}}
    campus = _campus(spec)  # MV3 hangs on the coupler, which may close with TR1 out
    f = F.solve_cases(campus, hour(campus))
    assert all(
        x.no_supply.startswith("No supply: “DC_2” at bus “MV3” has") for x in f.values()
    )
    _, _, _, rows = report(campus, hour(campus))
    assert rows.at["campus_voltage", "status_as_is"] == "fail"


@pytest.mark.parametrize("first", [True, False])
def test_a_voltage_that_is_no_number_fails_and_hides_nothing(first):
    def rows(*vm):
        return pd.DataFrame(
            [
                {"period": 1, "hour": h, "case": "intact", "bus": "A", "vm_pu": v}
                for h, v in enumerate(vm)
            ]
        )

    vm = (math.nan, 0.5) if first else (0.5, math.nan)
    status, value, _, where, *_ = _voltage(rows(*vm), PROFILE, {"A": 10.0})
    assert status == "fail" and math.isnan(value) and where == (1, 0 if first else 1)
    assert _voltage(rows(1.0, 0.5), PROFILE, {"A": 10.0})[1] == 0.5


def test_a_closed_coupler_shares_unequal_transformers_and_judges_each_on_its_own():
    spec = mill()
    c = spec["campus"]
    c["switches"]["BC"]["normal_position"] = "closed"
    c["transformers"]["TB"]["sn_mva"] = t(12.0)
    campus = _campus(spec)
    rows = hour(campus, PRESS=9.0)
    flows, _, sizing, _ = report(campus, rows)
    cases = flows[(2030, 0)]
    assert set(cases) == {"intact", "N-1:TA", "N-1:TB"}
    s = {k: f.trafo.set_index("trafo")["s_mva"] for k, f in cases.items()}
    # z = uk / Sr: TA 8 %/20 MVA against TB 12 %/12 MVA, so TA carries 2.5 times as much
    assert s["intact"]["TA"] / s["intact"]["TB"] == pytest.approx(2.5, rel=0.02)
    total = abs(9 + 9j * math.tan(math.acos(0.95)) + 4 + 3 + 3j * 0.75)
    assert s["N-1:TA"]["TB"] == pytest.approx(total, rel=0.1)
    (row,) = sizing.to_dict("records")
    # 120 % of the whole load is on TB when TA is out, against TB's 12 MVA and not TA's 20
    assert row["utilisation"] == pytest.approx(1.2 * s["N-1:TA"]["TB"] / 12.0)
    assert (row["group"], row["worst_unit"], row["adequate"]) == ("TA+TB", "TB", False)


# --------------------------------------------------------------------------
# the current of a switch


def currents(f):
    return f.switch.set_index("contact")


def test_the_current_of_a_coupler_by_hand_with_two_power_factors():
    # TB is missing: the dryer (4 MW, 1.0) and the pumps (3 MW, 0.8) hang on the coupler
    spec = mill("B", transformers=("TA",), i_rated_ka=1.0)
    spec["campus"]["switches"]["BC"]["normal_position"] = "closed"
    campus = _campus(spec)
    f = F.solve_cases(campus, hour(campus))["intact"]
    kv = 10.0 * dict(zip(f.bus["bus"], f.bus["vm_pu"]))["B"]
    got = currents(f)
    # sqrt(7² + 2.25²) = 7.353 MVA, and not 4 + 3.75
    assert got.at["BC", "i_ka"] == pytest.approx(math.hypot(7, 2.25) / 3**0.5 / kv)
    assert got.at["TS-PUMPS~2", "i_ka"] == pytest.approx(3.75 / 3**0.5 / kv)
    assert got.at["BC", "loading_pct"] == pytest.approx(100 * got.at["BC", "i_ka"])
    assert tuple(got.loc["TS-PUMPS~1", ["i_ka", "state"]]) == (0.0, "open")


@pytest.mark.parametrize("pumps_on", ["A", "B"])
def test_the_current_of_a_coupler_against_a_short_line_in_its_place(pumps_on):
    spec = mill(pumps_on, i_rated_ka=1.0)
    c = spec["campus"]
    c["switches"]["BC"]["normal_position"] = "closed"
    c["compensation"] = [
        {
            "name": "CAP",
            "bus": "A",
            "kind": "capacitor_bank",
            "q_mvar": t(2.0),
            "steps": 1,
        }
    ]
    c["units"]["ROOF"] = {
        "kind": "pv",
        "bus": "B",
        "p_mw": t(5.0),
        "s_mva": t(5.5),
        "k_sc": t(1.1),
        "rx_sc": t(0.1),
    }
    campus = _campus(spec)
    rows = hour(campus, ROOF=-5.0)
    on = {"shunt_step": {"CAP": 1}}
    got = F.solve_cases(campus, rows, setpoints=on)["intact"]
    line = _campus(spec)
    net = line.net
    net.switch.loc[net.switch["name"] == "BC", "closed"] = False
    a, b = (net.bus.index[net.bus["name"] == x][0] for x in "AB")
    pp.create_line_from_parameters(net, a, b, 1.0, 5e-4, 5e-4, 0.0, 10.0, name="BC")
    F.apply_hour(line, rows)
    F.apply_setpoints(net, on)
    pp.runpp(net, tolerance_mva=1e-9)
    want = float(net.res_line["i_ka"].iloc[-1])
    assert currents(got).at["BC", "i_ka"] == pytest.approx(want, rel=5e-3)
    assert want > 0.05


@pytest.mark.parametrize("case", ["intact", "N-1:TA", "N-1:TB"])
def test_the_current_of_a_switch_at_the_connection_point_and_with_a_transformer_out(
    case,
):
    spec = mill("A", i_rated_ka=2.0)
    c = spec["campus"]
    c["switches"]["BC"]["normal_position"] = "closed"
    c["buses"]["HV2"] = {"vn_kv": 33.0}
    c["transformers"]["TB"]["hv_bus"] = "HV2"
    c["switches"]["HV"] = coupler(
        from_bus="PCC", to_bus="HV2", normal_position="closed"
    )
    campus = _campus(spec)
    got = currents(F.solve_cases(campus, hour(campus))[case])["i_ka"]
    line = _campus(spec)
    net = line.net
    for name, *ends in (("BC", "A", "B"), ("HV", "PCC", "HV2")):
        net.switch.loc[net.switch["name"] == name, "closed"] = False
        a, b = (net.bus.index[net.bus["name"] == x][0] for x in ends)
        pp.create_line_from_parameters(net, a, b, 1.0, 5e-4, 5e-4, 0.0, 10.0, name=name)
    net.trafo.loc[net.trafo["name"] == case.removeprefix("N-1:"), "in_service"] = False
    F.apply_hour(line, hour(campus))
    pp.runpp(net, tolerance_mva=1e-9)
    want = dict(zip(net.line["name"], net.res_line["i_ka"]))
    for name in ("BC", "HV"):
        assert got[name] == pytest.approx(want[name], abs=1e-3), name
    assert max(want.values()) > 0.05


def test_a_switch_is_not_called_adequate_with_measures_nobody_solved():
    spec = mill("A", i_rated_ka=2.0)
    campus = _campus(spec)
    ok = report(campus, hour(campus))[3].loc["switch_loading"]
    assert (ok["status_as_is"], ok["status_with_measures"]) == ("pass", "pass")
    spec["campus"]["units"]["PRESS"].update(p_mw=t(9.0), pf=t(0.7))
    campus = _campus(spec)
    _, reactive, _, rows = report(campus, hour(campus))
    assert (size_compensation(reactive)["recommended_mvar"] > 0).any()
    row = rows.loc["switch_loading"]
    assert (row["status_as_is"], row["status_with_measures"]) == (
        "pass",
        "not_rechecked",
    )
    # a closed switch without a rating beside a judged one: unknown, with measures or not
    del spec["campus"]["switches"]["BC"]["i_rated_ka"]
    spec["campus"]["switches"]["BC"]["normal_position"] = "closed"
    campus = _campus(spec)
    row = report(campus, hour(campus))[3].loc["switch_loading"]
    assert row["status_with_measures"] == "unknown"


def test_two_closed_ways_beside_each_other_are_not_evaluated():
    spec = mill("A", i_rated_ka=1.0)
    c = spec["campus"]["switches"]
    c["BC"]["normal_position"] = "closed"
    c["BC2"] = {**c["BC"]}
    campus = _campus(spec)
    flows, _, _, rows = report(campus, hour(campus))
    got = currents(flows[(2030, 0)]["intact"])
    assert set(got.loc[["BC", "BC2"], "state"]) == {IN_A_LOOP}
    assert got.loc[["BC", "BC2"], ["i_ka", "loading_pct"]].isna().all(axis=None)
    assert got.at["TS-PUMPS~1", "state"] == "closed"
    row = rows.loc["switch_loading"]
    assert row["status_as_is"] == "unknown" and row["detail"].startswith(
        "Not judged: switches “BC” and “BC2” have a closed path in parallel, so "
        "their shares of the current are not known. "
    )


def shared(**ratings):
    """The mill with the coupler closed, the pumps on board A, and each closed switch rated."""
    spec = mill("A", **ratings)
    spec["campus"]["switches"]["BC"]["normal_position"] = "closed"
    return spec


@pytest.mark.parametrize("rated, status", [(9.0, "unknown"), (0.2, "fail")])
def test_a_case_without_a_solution_keeps_the_switches_from_passing(rated, status):
    # with TA out, TB (5 MVA) is to carry 25 MW, and the load flow has no solution
    spec = shared(i_rated_ka=rated)
    c = spec["campus"]
    c["transformers"]["TA"].update(sn_mva=t(63.0), vk_percent=t(12.0))
    c["transformers"]["TB"].update(sn_mva=t(5.0))
    c["units"]["PRESS"].update(p_mw=t(18.0), pf=t(0.99))
    c["units"]["PUMPS"].update(pf=t(0.99))
    campus = _campus(spec)
    flows, _, _, rows = report(campus, hour(campus))
    cases = flows[(2030, 0)]
    assert {k: f.converged for k, f in cases.items()} == {
        "intact": True,
        "N-1:TA": False,
        "N-1:TB": True,
    }
    assert not cases["N-1:TA"].no_supply
    row = rows.loc["switch_loading"]
    assert row["status_as_is"] == status
    assert row["status_with_measures"] in (status, "not_rechecked")
    assert (
        "No load-flow solution in 1 case: period 2030 hour 0 N-1:TA." in row["detail"]
    )
    assert row["detail"].startswith("Worst: “BC”, ")


def test_an_overloaded_switch_fails_beside_one_that_is_not_judged():
    spec = shared(i_rated_ka=0.2)
    del spec["campus"]["switches"]["BC"]["i_rated_ka"]
    campus = _campus(spec)
    row = report(campus, hour(campus))[3].loc["switch_loading"]
    assert row["status_as_is"] == row["status_with_measures"] == "fail"
    assert row["detail"].startswith("Worst: “TS-PUMPS”, ")
    assert row["detail"].endswith(
        " kA of 0.2 kA, with “TA” out. "
        "Not judged: switch “BC” has no rated current. Enter it."
    )


def test_a_switch_overloaded_only_with_a_transformer_out_fails():
    spec = shared(i_rated_ka=0.24)
    spec["campus"]["transformers"]["TB"]["vk_percent"] = t(8.0)
    campus = _campus(spec)
    flows, _, _, rows = report(campus, hour(campus))
    intact = flows[(2030, 0)]["intact"].switch
    row = rows.loc["switch_loading"]
    assert intact["loading_pct"].max() < 100.0
    assert (row["status_as_is"], row["worst_case"]) == ("fail", "N-1:TA")
    assert row["value"] == pytest.approx(244.5, abs=0.1)


def test_the_row_of_the_switches_passes_only_when_every_closed_one_is_judged():
    def row(**ratings):
        campus = _campus(mill("A", **ratings))
        return report(campus, hour(campus))[3].loc["switch_loading"]

    ok = row(i_rated_ka=2.0)
    assert ok["status_as_is"] == "pass" and ok["detail"].endswith(
        " kA of 2 kA, intact. Open in every case: “BC”."
    )
    # 3.75 MVA at 10 kV are about 0.22 kA
    small = row(i_rated_ka=0.2)
    assert small["status_as_is"] == "fail" and small["value"] > 100.0
    assert "Worst: “TS-PUMPS”, " in small["detail"]
    missing = row()
    assert missing["status_as_is"] == "unknown"
    assert missing["detail"].startswith(
        "Not judged: switch “TS-PUMPS” has no rated current."
    )


@pytest.mark.parametrize("state, one, two, some", [
    ("no_supply", "switch “S1” has no supply.", "switches “S1” and “S2” have no supply.", "switch “S1” has no supply there."),
    ("no_rating", "switch “S1” has no rated current. Enter it.",
     "switches “S1” and “S2” have no rated current. Enter them.", None),
    ("in_a_loop", "switch “S1” has a closed path in parallel, so its share of the current is not known.",
     "switches “S1” and “S2” have a closed path in parallel, so their shares of the current are not known.",
     "switch “S1” has a closed path in parallel there, so its share of the current is not known."),
    ("no_balance",
     "the calculated power on the two sides of switch “S1” does not balance, so its current is not known.",
     "the calculated power on the two sides of switches “S1” and “S2” does not balance, so their currents are not known.",
     "the calculated power on the two sides of switch “S1” does not balance there, so its current is not known."),
])  # fmt: skip
def test_the_words_for_a_switch_that_is_not_judged(state, one, two, some):
    assert unjudged(state, ["S1"]) == f"Not judged: {one}"
    assert unjudged(state, ["S1", "S2"]) == f"Not judged: {two}"
    assert unjudged(state, ["S1"], "1 of 8") == (
        f"Not judged in 1 of 8 cases: {some}" if some else f"Not judged: {one}"
    )


def test_the_row_says_in_how_many_cases_a_switch_is_not_judged():
    def flow(*states):
        rows = [(n, n, 0.1, 10.0, s) for n, s in zip(("BC", "TS", "B2", "T2"), states)]
        return F.HourFlow(True, *(math.nan,) * 3, *(pd.DataFrame(),) * 2, switch=pd.DataFrame(rows, columns=list(SWITCH_COLUMNS)))  # fmt: skip

    cases = [
        (2030, 0, "intact", flow("closed", "closed", "closed", "no_rating")),
        (2030, 0, "N-1:TA", flow("no_supply", "closed", "no_supply", "no_rating")),
        (2030, 1, "intact", flow("no_supply", "no_rating", "closed", "open")),
    ]
    detail = _switch_row(SimpleNamespace(cases=cases), False)["detail"]
    assert detail.startswith(
        "Not judged: switches “T2” and “TS” have no rated current. Enter them. "
        "Not judged in 1 of 3 cases: switch “B2” has no supply there. "
        "Not judged in 2 of 3 cases: switch “BC” has no supply there. Worst: “"
    )


def test_a_contact_between_dead_buses_and_a_balance_that_fails_are_not_evaluated():
    campus = _campus(mill("open"))
    net = with_position(campus, {"TS-PUMPS": "A", "BC": "open"}).net
    net.load.loc[net.load["name"] != "DRYER", "in_service"] = False
    net.trafo.loc[net.trafo["name"] == "TA", "in_service"] = False
    pp.runpp(net)
    got = switch_flow(net, {}).set_index("contact")
    assert got.at["TS-PUMPS~1", "state"] == DEAD
    for wrong in (6.01, math.nan):
        net = _campus(mill("A")).net
        pp.runpp(net)
        net.res_load.loc[net.load["name"] == "PRESS", "p_mw"] = wrong
        got = switch_flow(net, {}).set_index("contact")
        assert got.at["TS-PUMPS~1", "state"] == NO_BALANCE


def test_a_campus_without_switches_has_no_new_row_or_column():
    campus = _campus(one_bar(two_bars()))
    f = F.solve_cases(campus, hour(campus))["intact"]
    assert f.switch.empty and f.not_supplied == ()
    sizing = F.size_transformers({(1, 1): {"intact": f}}, campus)
    assert list(sizing) == F.SIZING_COLUMNS


def test_what_stands_on_a_dead_bus_gives_the_connection_point_nothing():
    spec = mill("open")
    c = spec["campus"]
    c["compensation"] = [
        {
            "name": "CAP",
            "bus": "PUMP_BOARD",
            "kind": "capacitor_bank",
            "q_mvar": t(2.0),
            "steps": 2,
        },
        {"name": "STAT", "bus": "PUMP_BOARD", "kind": "statcom", "q_mvar": t(2.0)},
    ]
    c["units"]["BATTERY"] = {
        "kind": "bess",
        "bus": "PUMP_BOARD",
        "p_mw": t(2.0),
        "e_mwh": t(4.0),
        "s_mva": t(2.5),
        "k_sc": t(1.2),
        "rx_sc": t(0.1),
    }
    campus = _campus(spec)
    req = ReactiveRequirement(0.5, "c", "assumed", 20.0)
    r = reactive_need(campus, hour(campus, PUMPS=0.0), req, residual=False)
    assert r.converged and r.unit_q == {}
    assert r.q_final_mvar == pytest.approx(r.q0_mvar) and r.q0_mvar > 0.5
    assert r.dispatch["CAP"]["steps"] == 0 and r.dispatch["STAT"]["q_mvar"] == 0.0
    # a bank that has supply switches in its own steps and none of the dead one's
    c["compensation"].append({**c["compensation"][0], "name": "CAP_A", "bus": "A"})
    campus = _campus(spec)
    r = reactive_need(campus, hour(campus, PUMPS=0.0), req, residual=False)
    assert r.dispatch["CAP"]["steps"] == 0 and r.dispatch["CAP_A"]["steps"] > 0


def test_the_plant_controller_refuses_a_campus_with_switches():
    campus = _campus(mill())
    with pytest.raises(ContractError, match="does not support switches yet"):
        F.solve_cases(campus, hour(campus), control=object())


def test_an_hour_cut_off_is_not_counted_as_one_without_a_solution():
    """The reactive table has a failed row for an hour that a switch cuts off, too."""
    hours = pd.DataFrame(
        [
            {"period": 2030, "hour": h, "converged": False, "q0_mvar": float("nan")}
            for h in (0, 1)
        ]
    )
    pcc = hours.assign(case="intact")
    found = unsolved_cases(hours, pcc, cut=[(2030, 0, "intact")])
    assert found.cases == found.as_is == found.after == ((2030, 1, "intact"),)
    every = [(2030, 0, "intact"), (2030, 1, "intact")]
    assert unsolved_cases(hours, pcc, cut=every) == ((), (), ())


def test_with_every_hour_cut_off_the_reactive_row_names_no_failed_load_flow():
    hours = pd.DataFrame([{"converged": False, "q0_mvar": float("nan")}])
    limit = {"q_limit_mvar": 1.0, "clause": "c", "source": "assumed"}
    row = _reactive_row(hours, None, limit, Unsolved())
    assert row["status_as_is"] == "unknown" and row["detail"] == NO_RESULT
