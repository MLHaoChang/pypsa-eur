# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Transformers and cables with build years: each period is studied with the
branches that stand in it.

The oracle is the campus file without the branch: a period that does not have
it gives what that file gives.
"""

import copy
import math

import pandapower as pp
import pandas as pd
import pypsa
import pytest
from pandas.testing import assert_frame_equal

from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static import branch_years as BY
from gridspine.static import frequency as F
from gridspine.static import island_hours as IH
from gridspine.static.campus_compliance import _not_supplied, supply_of
from gridspine.static.campus_flow import (
    apply_hour,
    size_transformers,
    solve_cases,
    trafo_groups,
)
from gridspine.static.campus_invest import select_assets
from gridspine.static.campus_joint import select_joint
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from gridspine.static.campus_sc import campus_fault_levels
from gridspine.static.campus_taps import Taps
from gridspine.templates.grid_codes import load_grid_code
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_campus_flow import rows
from tests.gridspine.test_campus_invest import (
    dark_hours,
    existing_campus,
    existing_lib,
    library,
    rewound_spec,
    tr,
)
from tests.gridspine.test_island_hours import campus_spec as island_spec
from tests.gridspine.test_island_hours import hourly as island_hourly

PROFILE = load_grid_code("eu_rfg_dcc_ce")
REQ = ReactiveRequirement(5.0, "test clause", "assumed", 20.0)
HOUR = {"DC_LOAD": -30.0, "BESS1": 0.0, "PV1": 5.0, "GEN1": 0.0}


def years(spec, name, build, life=None):
    c = spec["campus"]
    branch = c["transformers"].get(name) or c["cables"][name]
    branch["build_year"] = t(build)
    if life is not None:
        branch["lifetime"] = t(life)
    return spec


def without(spec, name):
    spec = copy.deepcopy(spec)
    for block in ("transformers", "cables"):
        spec["campus"][block].pop(name, None)
    return spec


def with_second_cable():
    spec = campus_spec()
    c = spec["campus"]
    c["cables"]["CB2"] = copy.deepcopy(c["cables"]["CB1"])
    for unit in c["transformers"].values():
        unit["tap"] = {
            "changer": "on_load",
            "side": "hv",
            "neutral": 0,
            "min": -9,
            "max": 9,
            "step_percent": t(1.5),
            "pos": 0,
        }
    c["relays"] = {}
    del c["relays"]
    return spec


def flows_of(campus, period):
    return {(period, 0): solve_cases(campus, rows(hour=HOUR, period=period))}


# -- when a branch is in service ------------------------------------------------


@pytest.mark.parametrize("build", [0, 2029, 2030, 2031, 2040, 2041])
@pytest.mark.parametrize("life", [None, 1, 9.5, 10, 10.5, 25])
def test_a_branch_stands_in_the_periods_that_pypsa_counts_for_it(build, life):
    n = pypsa.Network()
    n.set_snapshots([0])
    n.set_investment_periods([2030, 2040])
    n.add("Bus", ["a", "b"])
    n.add(
        "Line",
        "TR2",
        bus0="a",
        bus1="b",
        build_year=build,
        lifetime=math.inf if life is None else life,
    )
    campus = build_campus(years(campus_spec(), "TR2", build, life))
    for period in (2030, 2040):
        here = "TR2" not in BY.outside(campus, period)
        assert here == bool(n.get_active_assets("Line", period)["TR2"])


@pytest.mark.parametrize(
    "field, value, words",
    [
        ("build_year", t(2030.5), "whole year"),
        ("build_year", t(-1), "non-negative"),
        ("build_year", 2030, "'value' and 'source'"),
        ("lifetime", t(0), "positive"),
        ("lifetime", t(math.inf), "finite"),
    ],
)
@pytest.mark.parametrize("name", ["TR2", "CB1"])
def test_wrong_years_are_refused_by_name(name, field, value, words):
    spec = years(campus_spec(), name, 2030, 20)
    c = spec["campus"]
    (c["transformers"].get(name) or c["cables"][name])[field] = value
    with pytest.raises(ContractError, match=rf"{name}.{field}.*{words}"):
        build_campus(spec)


def test_a_lifetime_needs_a_build_year():
    spec = campus_spec()
    spec["campus"]["cables"]["CB1"]["lifetime"] = t(20)
    with pytest.raises(ContractError, match="CB1: lifetime needs a build_year"):
        build_campus(spec)


def test_a_campus_with_years_is_not_calculated_without_its_period():
    campus = build_campus(years(campus_spec(), "TR2", 2040))
    hour = rows(hour=HOUR)
    for call in (
        lambda: apply_hour(campus, hour),
        lambda: solve_cases(campus, hour),
        lambda: reactive_need(campus, hour, REQ),
        lambda: campus_fault_levels(campus, set()),
    ):
        with pytest.raises(ContractError, match="needs the period"):
            call()


# -- a branch outside its years is like one that is not there ---------------------

CASES = {
    "transformer": ("TR2", campus_spec),
    "cable beside another": ("CB2", with_second_cable),
}


@pytest.mark.parametrize("case", CASES)
def test_a_branch_outside_its_years_is_like_one_the_file_does_not_have(case):
    name, spec = CASES[case]
    spec = spec()
    campus = build_campus(years(copy.deepcopy(spec), name, 2040))
    for period, alone in ((2030, without(spec, name)), (2040, spec)):
        at, other = BY.at_period(campus, period), build_campus(alone)
        assert trafo_groups(at) == trafo_groups(other)
        a, b = (flows_of(c, period)[(period, 0)] for c in (at, other))
        assert list(a) == list(b)
        for c in a:
            for table in ("trafo", "bus", "line"):
                assert_frame_equal(
                    getattr(a[c], table).reset_index(drop=True),
                    getattr(b[c], table).reset_index(drop=True),
                    rtol=1e-9,
                )
            assert a[c].pcc_q_mvar == pytest.approx(b[c].pcc_q_mvar, abs=1e-9)
        got, want = (reactive_need(c, rows(hour=HOUR), REQ) for c in (at, other))
        assert got.q0_mvar == pytest.approx(want.q0_mvar, abs=1e-9)
        assert got.dispatch == want.dispatch
        assert_frame_equal(
            campus_fault_levels(at, {"GEN1", "BESS1"}),
            campus_fault_levels(other, {"GEN1", "BESS1"}),
            rtol=1e-9,
        )
        assert_groups_alike(Taps(at, PROFILE), Taps(other, PROFILE))
    assert campus.net.line["in_service"].all() and campus.net.trafo["in_service"].all()


def assert_groups_alike(a, b):
    assert [(g.name, g.members, g.fed, g.depth) for g in a.groups] == [
        (g.name, g.members, g.fed, g.depth) for g in b.groups
    ]


def test_the_taps_of_a_campus_follow_the_period():
    spec = years(with_second_cable(), "TR2", 2040)
    taps = Taps(build_campus(spec), PROFILE)
    assert [g.members for g in taps.of(2030).groups] == [("TR1",)]
    assert [g.members for g in taps.of(2040).groups] == [("TR1", "TR2")]
    assert taps.of(2040).of(2030) is taps.of(2040)


# -- the size of a group ---------------------------------------------------------


def test_each_period_sizes_the_units_that_stand_in_it():
    """One unit alone in 2030 carries what two share in 2040."""
    campus = build_campus(years(campus_spec(), "TR2", 2040))
    flows = {}
    for period in (2030, 2040):
        flows |= flows_of(BY.at_period(campus, period), period)
    alone = {}
    for period, spec in ((2030, without(campus_spec(), "TR2")), (2040, campus_spec())):
        other = build_campus(spec)
        alone[period] = size_transformers(flows_of(other, period), other).iloc[0]
        part = {k: v for k, v in flows.items() if k[0] == period}
        mine = size_transformers(part, campus).iloc[0]
        for col in ("required_unit_mva", "utilisation", "max_s_n1_mva", "worst_unit"):
            assert mine[col] == alone[period][col]
    both = size_transformers(flows, campus).iloc[0]
    assert both["required_unit_mva"] == max(
        r["required_unit_mva"] for r in alone.values()
    )
    assert (both["group"], both["units"]) == ("TR1+TR2", 2)
    assert alone[2030]["max_s_n1_mva"] == 0 < alone[2040]["max_s_n1_mva"]


def test_a_group_in_no_studied_period_is_not_judged():
    spec = years(years(campus_spec(), "TR1", 2050), "TR2", 2050)
    spec["campus"]["transformers"]["TR3"] = copy.deepcopy(
        campus_spec()["campus"]["transformers"]["TR1"]
    )
    spec["campus"]["buses"]["MV3"] = {"vn_kv": 20.0}
    spec["campus"]["transformers"]["TR3"]["lv_bus"] = "MV3"
    spec["campus"]["cables"]["CB3"] = copy.deepcopy(spec["campus"]["cables"]["CB1"])
    spec["campus"]["cables"]["CB3"]["from_bus"] = "MV3"
    campus = build_campus(spec)
    out = size_transformers(flows_of(BY.at_period(campus, 2030), 2030), campus)
    out = out.set_index("group")
    assert not out.at["TR1+TR2", "adequate"]
    assert out.at["TR1+TR2", "not_judged"] == (
        "Not judged: TR1+TR2 is in service in no studied period."
    )
    assert out.at["TR3", "adequate"] and out.at["TR3", "not_judged"] == ""


def test_no_new_column_where_every_branch_stands_in_every_period():
    campus = build_campus(years(campus_spec(), "TR2", 2030, 30))
    out = size_transformers(flows_of(BY.at_period(campus, 2030), 2030), campus)
    plain = build_campus(campus_spec())
    assert_frame_equal(out, size_transformers(flows_of(plain, 2030), plain))


# -- a bus that a later branch feeds ---------------------------------------------


def later_board(p_mw=10.0):
    """MV3 with a load hangs on TR3, which stands from 2040."""
    spec = campus_spec()
    c = spec["campus"]
    c["buses"]["MV3"] = {"vn_kv": 20.0}
    c["transformers"]["TR3"] = {
        **copy.deepcopy(c["transformers"]["TR1"]),
        "lv_bus": "MV3",
    }
    c["units"]["DC_3"] = {"kind": "load", "bus": "MV3", "p_mw": t(p_mw), "pf": t(0.98)}
    return years(spec, "TR3", 2040)


def test_a_load_that_draws_before_its_feeder_is_built_has_no_supply():
    campus = build_campus(later_board())
    hour = rows(hour={**HOUR, "DC_3": -10.0})
    f = solve_cases(BY.at_period(campus, 2030), hour)["intact"]
    assert not f.converged
    assert f.no_supply == (
        "No supply: “DC_3” at bus “MV3” has no way to the grid connection "
        "through closed switches. Not in service in this period: “TR3 (from 2040)”."
    )
    r = reactive_need(BY.at_period(campus, 2030), hour, REQ)
    assert not r.converged and r.no_supply == f.no_supply
    assert solve_cases(BY.at_period(campus, 2040), hour)["intact"].converged


def test_a_bus_where_nothing_draws_has_no_voltage_and_no_fault_level():
    campus = BY.at_period(build_campus(later_board()), 2030)
    f = solve_cases(campus, rows(hour={**HOUR, "DC_3": 0.0}))["intact"]
    assert f.converged and f.not_supplied == ("MV3",)
    assert "MV3" not in set(f.bus["bus"])
    levels = campus_fault_levels(campus, {"GEN1"}, end_of_fault=True)
    assert set(levels["bus"]) == {"PCC", "MV1", "MV2"}


def test_a_period_in_which_nothing_draws_at_a_bus_is_named():
    campus = build_campus(later_board())
    flows = {
        (period, 0): solve_cases(
            BY.at_period(campus, period), rows(hour={**HOUR, "DC_3": p_mw})
        )
        for period, p_mw in ((2030, 0.0), (2040, -10.0))
    }
    voltage = [{"check": "campus_voltage", "detail": "worst at MV1"}]
    _not_supplied(voltage, supply_of(campus, flows), pd.DataFrame())
    assert voltage[0]["detail"] == (
        "worst at MV1; in 2030 nothing to judge at bus “MV3”: no supply, and nothing draws there"
    )


# -- purchases ------------------------------------------------------------------


def bought(tmp_path, load_2030, load_2040):
    """The two existing 40 MVA units, the second from 2040, and what is bought for the loads."""
    spec = rewound_spec()
    trafos = spec["campus"]["transformers"]
    trafos["TR1"]["build_year"] = t(0)
    trafos["TR2"]["build_year"] = t(2040)
    lib = library(tmp_path, transformers=[tr("T63", 63.0, 1.2e6)])
    table, sel = dark_hours((2030, load_2030), (2040, load_2040))
    return select_assets(
        spec, table, sel, lib, ReactiveRequirement(100.0, "band", "assumed"), PROFILE
    )


@pytest.mark.parametrize(
    ("load_2030", "load_2040", "year"),
    [(50.0, 15.0, 2030), (15.0, 50.0, 2040), (50.0, 50.0, 2030), (15.0, 15.0, None)],
)
def test_a_group_is_bought_for_the_first_period_that_needs_it(
    tmp_path, load_2030, load_2040, year
):
    out = bought(tmp_path, load_2030, load_2040)
    inv = out["investment"]
    new = inv[(inv["need"] == "transformer TR1+TR2") & (inv["status"] == "chosen")]
    sizing = out["state"].study.sizing.iloc[0]
    if year is None:
        assert new.empty
    else:
        # bought once: what is bought for 2030 stands in 2040 too
        assert list(new["invest_period"]) == [year]
        assert list(new["library_id"]) == ["T63"]
    assert bool(sizing["adequate"])


def test_the_bays_of_a_transformer_follow_the_periods_it_stands_in(tmp_path):
    """
    TR2 stands from 2040. The 50 MW of 2030 pass TR1 alone, so TR1 needs two 600 A bays at MV1. TR2 carries only
    its share of the 15 MW of 2040 and needs one. The board is bought once, in the first period, with the bays of
    both.
    """
    from tests.gridspine.test_campus_invest import sg

    spec = rewound_spec()
    trafos = spec["campus"]["transformers"]
    trafos["TR1"]["build_year"] = t(0)
    trafos["TR2"]["build_year"] = t(2040)
    bay = {**sg("SG_MV", 20.0, 40.0, 30e3), "i_rated_ka": t(0.6)}
    lib = library(tmp_path, transformers=[tr("T63", 63.0, 1.2e6)], switchgear=[bay])
    table, sel = dark_hours((2030, 50.0), (2040, 15.0))
    out = select_assets(
        spec, table, sel, lib, ReactiveRequirement(100.0, "band", "assumed"), PROFILE
    )
    state, entry = out["state"], lib["switchgear"][0]
    currents = state.study.currents
    assert 0.0 < currents[("MV1", "TR2")] < 0.5 < currents[("MV1", "TR1")]
    bays = state.bays.per_feeder(spec["campus"], "MV1", entry, currents)
    assert (bays["TR1"], bays["TR2"]) == (2, 1)
    inv = out["investment"]
    board = inv[(inv["need"] == "switchgear MV1") & (inv["status"] == "chosen")]
    assert list(board["invest_period"]) == [2030]
    assert int(board["units"].iloc[0]) >= state.bays.count(
        spec["campus"], "MV1", entry, currents
    )


@pytest.mark.parametrize("joint", [False, True], ids=["least cost", "joint search"])
@pytest.mark.parametrize(
    "outside",
    [{"build_year": t(2000), "lifetime": t(10)}, {"build_year": t(2050)}],
    ids=["retired before the first period", "built after the last"],
)
def test_a_cable_that_stands_in_no_period_gets_no_bay(tmp_path, outside, joint):
    """
    A second cable beside CB1 takes one more 600 A bay at each of its boards. With years outside 2030 and 2040 it
    takes none, like a unit that is never built: the boards are bought as without it.
    """
    from tests.gridspine.test_campus_invest import sg

    bay = {**sg("SG_MV", 20.0, 40.0, 30e3), "i_rated_ka": t(0.6)}
    lib = library(tmp_path, transformers=[tr("T63", 63.0, 1.2e6)], switchgear=[bay])
    table, sel = dark_hours((2030, 30.0), (2040, 30.0))
    hours = list(sel.itertuples(index=False, name=None))
    req = ReactiveRequirement(100.0, "band", "assumed")

    def bays(second):
        spec = rewound_spec()
        cables = spec["campus"]["cables"]
        if second is not None:
            cables["CB2"] = {**copy.deepcopy(cables["CB1"]), **second}
        if joint:
            out = select_joint(spec, table, hours, hours, lib, req, PROFILE)
        else:
            out = select_assets(spec, table, sel, lib, req, PROFILE)
        inv = out["investment"]
        boards = inv[(inv["kind"] == "switchgear") & (inv["status"] == "chosen")]
        return dict(zip(boards["need"], boards["units"]))

    alone = bays(None)
    assert bays(outside) == alone
    assert bays({}) == {board: n + 1 for board, n in alone.items()}


def test_a_unit_bought_beside_the_existing_ones_stands_as_long_as_they_do(tmp_path):
    spec = existing_campus()
    for unit in spec["campus"]["transformers"].values():
        unit.update(existing=True, build_year=t(2020), lifetime=t(50))
    table, sel = dark_hours((2030, 50.0))
    out = select_assets(
        spec,
        table,
        sel,
        existing_lib(tmp_path),
        ReactiveRequirement(100.0, "band", "assumed"),
        PROFILE,
    )
    found = out["spec"]["campus"]["transformers"]
    assert {"TR1", "TR2"} < set(found)
    for name in set(found) - {"TR1", "TR2"}:
        new = found[name]
        assert (new["build_year"]["value"], new["lifetime"]["value"]) == (2020, 50)


@pytest.mark.parametrize(
    ("life", "want"),
    [
        (None, [("keep", 2000, 2040), ("renew", 2040, 2060)]),
        (45, [("keep", 2000, 2040), ("renew", 2040, 2045)]),
        (40, [("keep", 2000, 2040)]),
        (35, [("keep", 2000, 2035)]),
    ],
)
def test_nothing_is_bought_again_after_the_last_year_of_the_file(tmp_path, life, want):
    """
    The library's life (40 years) says when a unit is bought again, from its
    build year; the file's ``lifetime`` says how long the branch stands at all.
    """
    spec = existing_campus(None, None, cable_year=1995)
    for unit in spec["campus"]["transformers"].values():
        unit["build_year"] = t(2000)
        if life is not None:
            unit["lifetime"] = t(life)
    table, sel = dark_hours((2030, 20.0))
    out = select_assets(
        spec,
        table,
        sel,
        existing_lib(tmp_path),
        ReactiveRequirement(100.0, "band", "assumed"),
        PROFILE,
        period_years={2030: 30},
    )
    inv = out["investment"]
    rows_ = inv[inv["need"] == "transformer TR1+TR2"]
    assert [
        (a, int(b), int(e))
        for a, b, e in zip(rows_["action"], rows_["build_year"], rows_["service_to"])
    ] == want


# -- the island -------------------------------------------------------------------


def both_periods(gen=8.0):
    table = island_hourly(gen=gen)
    return pd.concat([table, table.assign(period=2040)], ignore_index=True)


@pytest.mark.parametrize("study", ["static", "frequency"])
def test_the_island_of_each_hour_has_the_branches_of_its_period(study):
    def run(spec, period):
        camp, hours = build_campus(spec), [(period, 0)]
        if study == "static":
            st = IH.island_static_study(camp, both_periods(), hours)
            return {name: getattr(st, name) for name, _ in IH.TABLES}
        st = F.campus_frequency_study(camp, both_periods(), hours, t_end=3.0)
        return {"events": st.events, "losses": st.losses}

    whole = island_spec()
    staged = years(copy.deepcopy(whole), "TR2", 2040)
    before = without(whole, "TR2")
    for period, same in ((2030, before), (2040, whole)):
        got, want = run(staged, period), run(same, period)
        for name, table in want.items():
            columns = [c for c in table.columns if c != "assumed"]
            mine = got[name]
            if name == "flow_branch" and period == 2030:
                mine = mine[mine["branch"] != "TR2"].reset_index(drop=True)
            assert_frame_equal(mine[columns], table[columns], check_dtype=False)


def later_feeder(unit=None):
    """The island's site with the board MV3 behind NEWC, which is built for 2040; ``unit`` stands on it."""
    spec = island_spec()
    c = spec["campus"]
    c["buses"]["MV3"] = {"vn_kv": 20.0}
    c["cables"]["NEWC"] = {**c["cables"]["CB1"], "from_bus": "MV1", "to_bus": "MV3"}
    if unit:
        c["units"]["NEW1"] = {**copy.deepcopy(c["units"][unit]), "bus": "MV3"}
    return years(spec, "NEWC", 2040)


@pytest.mark.parametrize("unit", [None, "BESS1"])
@pytest.mark.parametrize("study", ["static", "frequency"])
def test_a_board_without_supply_yet_does_not_stop_the_island(study, unit):
    """In 2030 the island is the one of the site without the board, value by value; from 2040 the board counts."""

    def run(spec, unit=None):
        table = both_periods()
        if unit:
            idle = table[table["unit_id"] == unit].assign(unit_id="NEW1", p_mw=0.0)
            table = pd.concat([table, idle], ignore_index=True)
        camp, hours = build_campus(spec), [(2030, 0), (2040, 0)]
        if study == "static":
            st = IH.island_static_study(camp, table, hours)
            return {name: getattr(st, name) for name, _ in IH.TABLES}
        st = F.campus_frequency_study(camp, table, hours, t_end=3.0)
        return {"events": st.events, "losses": st.losses}

    got, want = run(later_feeder(unit), unit), run(island_spec())
    viable = ("flow", "viable") if study == "static" else ("losses", "i4_viable")
    assert list(got[viable[0]][viable[1]]) == [True, True]
    if study == "static":
        named = got["flow_bus"].groupby("period")["bus"].agg(set)
        assert named[2040] - named[2030] == {"MV3"}
    for name, table in want.items():
        if name in ("sc", "unbalanced", "earth"):  # these list every board of the site
            got[name] = got[name][got[name]["bus"] != "MV3"]
        mine, table = (
            x[x["period"] == 2030].reset_index(drop=True) for x in (got[name], table)
        )
        if "unit_id" in mine:
            mine = mine[mine["unit_id"] != "NEW1"].reset_index(drop=True)
        if "branch" in mine and name == "flow_branch":
            mine = mine[mine["branch"] != "NEWC"].reset_index(drop=True)
        columns = [c for c in table.columns if c != "assumed"]
        assert_frame_equal(mine[columns], table[columns], check_dtype=False)


def test_a_load_without_a_way_to_the_sources_has_no_island():
    spec = years(island_spec(), "CB1", 2040)
    st = IH.island_static_study(
        build_campus(spec), both_periods(), [(2030, 0), (2040, 0)]
    )
    flow = st.flow.set_index("period")
    assert not flow.at[2030, "viable"] and flow.at[2040, "viable"]
    assert "CB1" in flow.at[2030, "reason"] and "from 2040" in flow.at[2030, "reason"]


@pytest.mark.parametrize("p_mw", [-2.0, -1e-3])
def test_a_load_behind_a_later_feeder_has_no_island_until_it_is_built(p_mw):
    table = both_periods()
    load = table[table["unit_id"] == "DC_LOAD"].assign(unit_id="NEW1", p_mw=p_mw)
    st = IH.island_static_study(
        build_campus(later_feeder("DC_LOAD")),
        pd.concat([table, load], ignore_index=True),
        [(2030, 0), (2040, 0)],
    )
    flow = st.flow.set_index("period")
    assert not flow.at[2030, "viable"] and flow.at[2040, "viable"]
    assert "NEW1" in flow.at[2030, "reason"] and "NEWC" in flow.at[2030, "reason"]


@pytest.mark.parametrize(
    "unit, p_mw", [(None, 0.0), ("DC_LOAD", -2.0), ("PV1", 2.0), ("PV1", 0.0)]
)
def test_behind_an_open_switch_only_an_empty_board_is_not_judged(unit, p_mw):
    """No build years here, so nothing but the voltage says that a unit is cut off."""
    spec = later_feeder(unit)
    for key in ("build_year", "lifetime"):
        spec["campus"]["cables"]["NEWC"].pop(key, None)
    camp = build_campus(spec)
    table = both_periods().query("period == 2030")
    if unit:
        new = table[table["unit_id"] == unit].assign(unit_id="NEW1", p_mw=p_mw)
        table = pd.concat([table, new], ignore_index=True)
    line = camp.net.line.index[camp.net.line["name"] == "NEWC"][0]
    pp.create_switch(
        camp.net, int(camp.net.line.at[line, "from_bus"]), line, et="l", closed=False
    )
    flow = IH.island_static_study(camp, table, [(2030, 0)]).flow.iloc[0]
    assert flow["viable"] == (unit is None)
    if unit:
        assert "voltage out of band at MV3" in flow["reason"]


def test_an_island_that_does_not_reach_the_grid_connection_is_not_viable():
    camp = build_campus(island_spec())
    for i, row in camp.net.trafo.iterrows():
        pp.create_switch(camp.net, int(row["hv_bus"]), i, et="t", closed=False)
    table = both_periods().query("period == 2030")
    flow = IH.island_static_study(camp, table, [(2030, 0)]).flow.iloc[0]
    assert not flow["viable"] and "PCC" in flow["reason"]


def test_the_joint_choice_has_the_branches_of_each_period(tmp_path):
    spec = rewound_spec()
    trafos = spec["campus"]["transformers"]
    trafos["TR1"]["build_year"], trafos["TR2"]["build_year"] = t(0), t(2040)
    lib = library(tmp_path, transformers=[tr("T63", 63.0, 1.2e6)])
    table, sel = dark_hours((2030, 15.0), (2040, 50.0))
    hours = [(2030, 1), (2040, 1)]
    out = select_joint(
        spec,
        table,
        hours,
        hours,
        lib,
        ReactiveRequirement(100.0, "band", "assumed"),
        PROFILE,
    )
    # TR1 and the bought unit feed a fault in 2030, TR2 too in 2040
    fault = out["short_circuit"].set_index(["period", "bus"])["ikss_max_ka"]
    assert fault[(2030, "MV1")] < 0.9 * fault[(2040, "MV1")]
    new = out["investment"]
    new = new[(new["need"] == "transformer TR1+TR2") & (new["status"] == "chosen")]
    assert list(new["invest_period"]) == [2040]


def test_the_words_for_names_and_years():
    assert BY.named(list("ab")) == "“a” and “b”"
    assert BY.named(list("abcde")) == "“a”, “b”, “c”, “d” and “e”"
    assert BY.named(list("abcdef")) == "“a”, “b”, “c”, “d”, “e” and 1 more"
    assert BY.years_text((0, math.inf)) == "always"
    assert BY.years_text((0, 2035)) == "until 2035"
    assert BY.years_text((2030, math.inf)) == "from 2030"
    assert BY.years_text((2030, 5)) == "from 2030 until 2035"


def test_the_reasons_for_a_year_that_is_missing_and_for_links_that_do_not_stand():
    both = {"later": {"NEW": [2030]}, "partly_there": {"BR": [2035]}}
    assert BY.no_year(both) == (
        "the campus file gives no build year for “NEW”, which the project has in some periods only, and the study "
        "counts links of “BR” before or after their years in service"
    )
    assert BY.no_year_periods(both) == {2030, 2035}
    assert BY.what_helps(both) == (
        f"Enter the years there and run the study again. {BY.LINKS_WAY_ON}"
    )
    for one in ("later", "partly_there"):
        assert BY.is_no_year(BY.no_year({one: both[one]}))
    assert not BY.no_year({"later": {}, "notes": ["n"]}) and not BY.is_no_year("x")


def test_what_needs_one_network_gets_it_where_the_periods_have_the_same():
    campus = build_campus(years(campus_spec(), "CB1", 2040))
    assert BY.not_there(campus) == {}
    assert BY.states(campus, [2040, 2050])[0][0] == ""
    assert BY.one_state(campus, [2040, 2050], "This").period == 2040
    with pytest.raises(ContractError, match="here they change"):
        BY.one_state(campus, [2030, 2040], "This")
    plain = build_campus(campus_spec())
    assert BY.one_state(plain, [2030, 2040], "This") is plain
