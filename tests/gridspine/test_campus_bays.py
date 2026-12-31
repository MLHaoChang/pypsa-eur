# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Switchgear bays (owner decisions BAY-1 and BAY-GRID-1): one per feeder, more
where the feeder's design current asks for them. Every current is worked out
here from a load flow solved straight in pandapower.
"""

import math

import pandapower as pp
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static.campus_bays import (
    GRID_FEEDER,
    NOT_CHECKED,
    BayRule,
    bank_current,
    feeder_currents,
    feeders,
    rated_currents,
    worst_currents,
)
from tests.gridspine.test_campus import campus_spec, direct_net

OWN_CABLE = "Bays side by side share the current only when each has its own cable"
UNITS = frozenset({"DC_LOAD", "BESS1", "PV1", "GEN1"})


def entry(amps=None):
    e = {"id": "SG"}
    if amps is not None:
        e["i_rated_ka"] = {"value": amps / 1e3, "source": "assumed"}
    return e


def solved(net):
    pp.runpp(net)
    return {(r.bus, r.feeder): r.i_ka for r in feeder_currents(net).itertuples()}


def test_a_feeder_is_a_connection_and_a_cable_is_one_with_all_its_runs():
    campus = campus_spec()["campus"]
    campus["cables"]["CB1"]["parallel"] = 3
    campus["compensation"] = [{"name": "CAP", "bus": "MV1"}]
    assert feeders(campus, "MV1", UNITS) == ["TR1", "TR2", "CB1", "BESS1", "PV1", "CAP"]
    assert feeders(campus, "MV2", UNITS - {"GEN1"}) == ["CB1", "DC_LOAD"]
    assert feeders(campus, "PCC", UNITS) == ["TR1", "TR2", GRID_FEEDER]
    assert feeders(campus, "PCC", UNITS, grid_side=False) == ["TR1", "TR2"]
    campus |= {"cables": None, "transformers": None}  # an empty section of the file
    assert feeders(campus, "MV2", UNITS) == ["DC_LOAD", "GEN1"]


def test_the_currents_are_those_of_the_load_flow_at_each_end():
    net = direct_net()
    got = solved(net)
    kv = 20.0 * net.res_bus.at[2, "vm_pu"]
    load = 50.0 / 0.98 / (math.sqrt(3) * kv)
    assert got["MV2", "DC_LOAD"] == pytest.approx(load, rel=1e-6)
    assert got["PCC", "TR1"] == pytest.approx(net.res_trafo.at[0, "i_hv_ka"])
    assert got["MV1", "TR1"] == pytest.approx(net.res_trafo.at[0, "i_lv_ka"])
    assert got["MV1", "TR1"] > 5 * got["PCC", "TR1"]
    # the two transformers carry what the grid connection brings
    assert got["PCC", GRID_FEEDER] == pytest.approx(2 * got["PCC", "TR1"], rel=1e-6)


def test_the_runs_of_a_cable_are_summed():
    net = direct_net()
    one = solved(net)["MV1", "CB1"]
    net.line.at[0, "parallel"] = 2
    assert solved(net)["MV1", "CB1"] == pytest.approx(one, rel=0.02)


def test_the_worst_hour_and_case_decide():
    import pandas as pd

    from gridspine.static.campus_flow import apply_hour, solve_cases

    campus = build_campus(campus_spec())

    def rows(p):
        return pd.DataFrame(
            [
                {"unit_id": u, "status": 1, "p_mw": mw}
                for u, mw in {
                    "DC_LOAD": -p,
                    "BESS1": 0.0,
                    "PV1": 0.0,
                    "GEN1": 0.0,
                }.items()
            ]
        )

    flows = {
        (2030, 1): solve_cases(campus, rows(20.0)),
        (2030, 2): solve_cases(campus, rows(40.0)),
    }
    apply_hour(campus, rows(40.0))
    net = campus.net
    out = net.trafo.index[net.trafo["name"] == "TR1"]
    net.trafo.loc[out, "in_service"] = False
    alone = solved(net)
    assert worst_currents({}) == {}  # no hour was solved
    worst = worst_currents(flows)
    assert worst["MV1", "TR2"] == pytest.approx(alone["MV1", "TR2"], rel=1e-6)
    assert (
        worst["MV1", "TR2"]
        > 1.9
        * flows[2030, 2]["intact"].feeders.set_index(["bus", "feeder"])["i_ka"][
            "MV1", "TR2"
        ]
    )


@pytest.mark.parametrize(
    "amps, bays", [(1000.0, 2), (1200.0, 1), (1199.0, 2), (599.0, 3)]
)
def test_a_feeder_above_the_rated_current_has_more_bays(amps, bays):
    """1000 A with the 20 % margin are 1200 A."""
    campus = campus_spec()["campus"]
    campus["units"]["DC_LOAD"]["p_mw"]["value"] = 1.0
    rule = BayRule(UNITS, 0.2)
    currents = {
        ("MV2", "CB1"): 1.0,
        ("MV2", "DC_LOAD"): 0.1,
        ("MV2", "GEN1"): 0.0,
        ("MV1", "CB1"): 9.0,
    }
    assert rule.per_feeder(campus, "MV2", entry(amps), currents) == {
        "CB1": bays,
        "DC_LOAD": 1,
        "GEN1": 1,
    }
    assert rule.count(campus, "MV2", entry(amps), currents) == bays + 2
    note = rule.note(campus, "MV2", entry(amps), currents)
    assert note == (
        ""
        if bays == 1
        else f"“CB1” has {bays} bays: 1,200 A with the 20 % margin, above the {amps:,.0f} A of one bay. {OWN_CABLE}"
    )


def test_without_a_rated_current_the_count_says_that_it_was_not_checked():
    campus = campus_spec()["campus"]
    rule = BayRule(UNITS, 0.2)
    currents = {("MV2", "CB1"): 99.0}
    assert rule.count(campus, "MV2", entry(), currents) == 3
    assert rule.note(campus, "MV2", entry(), currents).startswith(NOT_CHECKED)


def test_a_connection_without_a_load_flow_current_is_named_as_not_checked():
    campus = campus_spec()["campus"]
    note = BayRule(UNITS, 0.2).note(campus, "MV2", entry(4000.0), {})
    assert note == f"{NOT_CHECKED}: no load flow gives the current of “CB1”"


def test_a_unit_counts_with_its_rating_when_no_studied_hour_loads_it():
    """The study solves the ranked hours only; the genset may stand still in all of them."""
    campus = campus_spec()["campus"]
    campus["units"]["GEN1"]["s_mva"]["value"] = 45.0
    campus["buses"]["MV1"]["vn_kv"] = 33.0  # another bus's voltage doesn't count
    campus["compensation"] = [
        {"name": "CAP", "bus": "MV2", "q_mvar": {"value": 40.0, "source": "assumed"}}
    ]
    rule = BayRule(UNITS, 0.2)
    idle = {("MV2", f): 0.0 for f in ("CB1", "DC_LOAD", "GEN1", "CAP")}
    amps = rule.amps(campus, "MV2", idle)
    root3_kv = math.sqrt(3) * 20.0
    assert amps == pytest.approx(
        {
            "CB1": 0.0,
            "DC_LOAD": 1.2 * 50.0 / 0.98 / root3_kv,  # a demand, so with the margin
            "GEN1": 45.0 / root3_kv,
            "CAP": 40.0 / root3_kv,
        }
    )
    assert rule.per_feeder(campus, "MV2", entry(1250.0), idle)["GEN1"] == 2
    assert rated_currents(campus, "PCC") == {}


@pytest.mark.parametrize(
    "solved_a, bays, why",
    [
        (2600.0, 3, "its load-flow current is 2,600 A"),  # a low voltage
        (
            1500.0,
            2,
            "its rated current is 1,500 A",
        ),  # at its nameplate: no margin on top
        (0.0, 2, "its rated current is 1,500 A"),
    ],
)
def test_a_unit_with_a_nameplate_gets_no_margin(solved_a, bays, why):
    campus = campus_spec()["campus"]
    campus["units"]["GEN1"]["s_mva"]["value"] = 1.5 * math.sqrt(3) * 20.0
    campus["units"]["DC_LOAD"]["p_mw"]["value"] = 1.0
    rule = BayRule(UNITS, 0.2)
    currents = {("MV2", "GEN1"): solved_a / 1e3, ("MV2", "CB1"): 0.1}
    assert rule.per_feeder(campus, "MV2", entry(1250.0), currents)["GEN1"] == bays
    note = rule.note(campus, "MV2", entry(1250.0), currents)
    assert (
        note
        == f"“GEN1” has {bays} bays: {why}, above the 1,250 A of one bay. {OWN_CABLE}"
    )


def test_a_load_gets_the_margin_on_its_peak_and_on_its_load_flow_current():
    campus = campus_spec()["campus"]
    campus["units"]["DC_LOAD"]["p_mw"]["value"] = 1.0 * math.sqrt(3) * 20.0 * 0.98
    campus["units"]["GEN1"]["s_mva"]["value"] = 1.0
    rule = BayRule(UNITS, 0.2)
    for solved_ka, amps in ((0.0, 1200), (1.1, 1320)):
        currents = {("MV2", "DC_LOAD"): solved_ka, ("MV2", "CB1"): 0.1}
        note = rule.note(campus, "MV2", entry(1150.0), currents)
        assert note.startswith(
            f"“DC_LOAD” has 2 bays: {amps:,} A with the 20 % margin, above the 1,150 A of one bay"
        )


def test_two_bays_that_are_too_few_at_the_lowest_voltage_are_named_as_two():
    campus = campus_spec()["campus"]
    campus["units"]["GEN1"]["s_mva"]["value"] = 2.4 * math.sqrt(3) * 20.0
    campus["units"]["DC_LOAD"]["p_mw"]["value"] = 1.0
    note = BayRule(UNITS, 0.2).note(campus, "MV2", entry(1250.0), {})
    assert (
        "“GEN1” can take 2,667 A at the lowest allowed voltage (0.9 pu), above the 2,500 A of its 2 bays"
        in note
    )
    assert note.endswith(
        ". Bay current not checked: no load flow gives the current of “CB1”"
    )


@pytest.mark.parametrize(
    "n, end", [(5, "“X4”, “X5”"), (6, "“X5” and 1 more"), (8, "“X5” and 3 more")]
)
def test_the_reason_lists_at_most_five_names(n, end):
    campus = {
        "pcc": {"bus": "PCC", "vn_kv": 110.0},
        "buses": {"MV2": {"vn_kv": 20.0}},
        "transformers": {},
        "cables": {f"X{i + 1}": {"from_bus": "MV2", "to_bus": "PCC"} for i in range(n)},
        "units": {},
    }
    note = BayRule(frozenset(), 0.2).note(campus, "MV2", entry(1250.0), {})
    assert note.startswith(
        f"{NOT_CHECKED}: no load flow gives the current of “X1”, “X2”"
    )
    assert note.endswith(end)


def test_a_units_name_keeps_its_spelling_at_the_start_of_a_sentence():
    campus = campus_spec()["campus"]
    unit = campus["units"].pop("GEN1")
    unit["s_mva"]["value"] = 1.5 * math.sqrt(3) * 20.0
    campus["units"] |= {"gen1": unit, "gen2": unit}
    rule = BayRule(frozenset({"gen1", "gen2"}), 0.2)
    note = rule.note(campus, "MV2", entry(1250.0), {("MV2", "CB1"): 0.1})
    assert "“gen1” has 2 bays" in note and ". “gen2” has 2 bays" in note


def _with_bank(kind, amps):
    campus = campus_spec()["campus"]
    campus["units"]["DC_LOAD"]["p_mw"]["value"] = 1.0
    q = {"value": amps / 1e3 * math.sqrt(3) * 20.0, "source": "assumed"}
    campus["compensation"] = [{"name": "CAP", "bus": "MV2", "kind": kind, "q_mvar": q}]
    return campus


@pytest.mark.parametrize(
    "kind, amps, bays",
    [
        ("capacitor_bank", 874.0, 1),  # 1.43 x 874 A = 1249.8 A
        ("capacitor_bank", 875.0, 2),  # 1.43 x 875 A = 1251.3 A
        ("statcom", 1250.0, 1),  # a converter limits its own current
        ("statcom", 1251.0, 2),
        ("shunt_reactor", 1250.0, 1),
    ],
)
def test_only_a_capacitor_bank_carries_more_than_its_rated_current(kind, amps, bays):
    """GK ruling on E6-10, 1.3 for the overload times 1.1 for the capacitance."""
    campus, rule = _with_bank(kind, amps), BayRule(UNITS, 0.2)
    solved = {("MV2", "CB1"): 0.1, ("MV2", "CAP"): amps / 1e3}
    assert rule.per_feeder(campus, "MV2", entry(1250.0), solved)["CAP"] == bays
    note = rule.note(campus, "MV2", entry(1250.0), solved)
    if bays == 1:
        assert note == ""
    elif kind == "capacitor_bank":
        assert note.startswith(
            "“CAP” has 2 bays: its current can stay as high as 1,251 A, above the 1,250 A of one bay"
        )
    else:
        assert note.startswith("“CAP” has 2 bays: its rated current is 1,251 A")


def test_a_filters_calculated_current_counts_when_it_is_the_larger_one():
    q = 1.0 * math.sqrt(3) * 20.0  # 1000 A
    assert bank_current(q, 20.0) == pytest.approx(1.43)
    assert bank_current(q, 20.0, 1.4) == pytest.approx(1.43)
    assert bank_current(q, 20.0, 1.5) == pytest.approx(1.5)


def low_ka(rule, campus):
    """GEN1's rated current at the lowest allowed voltage of its bus."""
    return rated_currents(campus, "MV2")["GEN1"] / rule.lowest_pu(campus, "MV2")


@pytest.mark.parametrize(
    "profile, v_min, low_a",
    [
        (None, "0.9", 1389),
        ({"campus_voltage": {"v_min": 0.95}}, "0.95", 1316),
        ({"voltage_bands": [{"kv_min": 1, "kv_max": 36, "v_min": 0.8}]}, "0.8", 1562),
        (
            {"voltage_bands": [{"kv_min": 110, "kv_max": 300, "v_min": 0.8}]},
            "0.9",
            1389,
        ),
    ],
)
def test_exactly_the_rated_current_is_one_bay_and_the_lowest_voltage_is_a_note(
    profile, v_min, low_a
):
    campus = campus_spec()["campus"]
    campus["units"]["GEN1"]["s_mva"]["value"] = 1.25 * math.sqrt(3) * 20.0
    campus["units"]["DC_LOAD"]["p_mw"]["value"] = 1.0
    rule = BayRule(UNITS, 0.2, profile=profile)
    currents = {("MV2", "CB1"): 0.1}
    assert rule.per_feeder(campus, "MV2", entry(1250.0), currents)["GEN1"] == 1
    assert rule.note(campus, "MV2", entry(1250.0), currents) == (
        f"“GEN1” can take {low_a:,} A at the lowest allowed voltage ({v_min} pu), above the 1,250 A of its bay"
    )
    # exactly the bay's current at the lowest voltage is no remark
    at_limit = low_ka(rule, campus)
    assert rule.note(campus, "MV2", entry(at_limit * 1e3), currents) == ""
    # 2210 A need two bays, and so do its 2455 A at 0.9 pu: nothing more to say
    campus["units"]["GEN1"]["s_mva"]["value"] = 2.21 * math.sqrt(3) * 20.0
    if v_min != "0.8":
        assert "lowest allowed" not in rule.note(campus, "MV2", entry(1250.0), currents)


def test_the_pcc_band_is_the_grid_codes_and_not_the_campus_one():
    campus = campus_spec()["campus"]
    profile = {
        "campus_voltage": {"v_min": 0.95},
        "voltage_bands": [{"kv_min": 100, "kv_max": 300, "v_min": 0.85}],
    }
    rule = BayRule(UNITS, 0.2, profile=profile)
    assert (rule.lowest_pu(campus, "PCC"), rule.lowest_pu(campus, "MV2")) == (
        0.85,
        0.95,
    )


def test_a_compensation_bank_takes_no_more_current_at_low_voltage():
    campus = campus_spec()["campus"]
    campus["compensation"] = [
        {
            "name": "CAP",
            "bus": "MV2",
            "q_mvar": {"value": 1.25 * math.sqrt(3) * 20.0, "source": "assumed"},
        }
    ]
    campus["units"]["DC_LOAD"]["p_mw"]["value"] = 1.0
    assert (
        BayRule(UNITS, 0.2).note(campus, "MV2", entry(1250.0), {("MV2", "CB1"): 0.1})
        == ""
    )


@pytest.mark.parametrize(
    "unsolved, cases", [(1, "1 load-flow case"), (2, "2 load-flow cases")]
)
def test_cases_without_a_solution_are_not_a_checked_current(unsolved, cases):
    campus = campus_spec()["campus"]
    currents = {("PCC", f): 0.1 for f in ("TR1", "TR2", GRID_FEEDER)}
    rule = BayRule(UNITS, 0.2)
    assert rule.note(campus, "PCC", entry(3150.0), currents) == ""
    said = rule.note(campus, "PCC", entry(3150.0), currents, unsolved)
    assert said == f"{NOT_CHECKED} in {cases} without a solution"


def test_a_board_without_a_rating_is_not_checked():
    note = BayRule(UNITS, 0.2).note(campus_spec()["campus"], "MV2", {}, {})
    assert note == f"{NOT_CHECKED}: no switchgear rating is chosen"


def test_a_switchgear_without_a_rated_current_does_not_win_on_price():
    """Its bays are not checked: cheaper only because its count may be too low."""
    from gridspine.static.campus_invest import _switchgear_candidates
    from gridspine.templates.campus_assets import load_asset_library

    lib = load_asset_library()
    unrated, rated = (
        e for e in lib["switchgear"] if e["id"] in ("SG_20_25p0", "SG_20_31p5")
    )
    lib["switchgear"] = [unrated, rated]
    del unrated["i_rated_ka"]
    bays = lambda e: 1 if e is unrated else 5  # noqa: E731
    got = _switchgear_candidates(lib, 20.0, 1.0, 2.5, 50, bays)
    assert [c.items[0][1] for c in got] == [rated["id"], unrated["id"]]


def test_the_cheapest_board_and_not_the_cheapest_bay_comes_first():
    from gridspine.static.campus_invest import _switchgear_candidates
    from gridspine.templates.campus_assets import load_asset_library

    lib = load_asset_library()
    cheap_bay, dear_bay = lib["switchgear"] = [
        e for e in lib["switchgear"] if e["id"] in ("SG_20_25p0", "SG_20_31p5")
    ]
    assert cheap_bay["capex_eur"]["value"] < dear_bay["capex_eur"]["value"]
    bays = lambda e: 4 if e is cheap_bay else 2  # noqa: E731
    got = _switchgear_candidates(lib, 20.0, 1.0, 2.5, 50, bays)
    assert [c.items[0][1] for c in got] == [dear_bay["id"], cheap_bay["id"]]
