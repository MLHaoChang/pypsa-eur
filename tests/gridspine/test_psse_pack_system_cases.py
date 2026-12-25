# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
DC 47 PR2: the system-event cases in the PSS/E pack.

Oracles: the RAW the pack writes, parsed back here field by field (never the
writer's own helper), hand-written bus numbers and machine ids of the island
fixture, and the pack's bytes on origin/master 7f170830 without the new
arguments.
"""

import copy
import dataclasses
import hashlib
import json
import math
from types import SimpleNamespace

import pandapower as pp
import pandas as pd
import pytest

from gridspine.handoff import campus_bundle as CB
from gridspine.handoff import psse_pack as PP
from gridspine.handoff import test_battery as TB
from gridspine.handoff.psse_system_cases import (
    DispatchPoint,
    PlaybackSource,
    SysChannel,
    SystemCase,
    case_grids,
    check_targets,
    dispatch_ids,
    not_held,
    write_system_scripts,
)
from gridspine.handoff.raw_writer import raw_elements, write_raw
from gridspine.ingest.campus import build_campus
from gridspine.readback.pack import judge_pack, read_manifest
from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC
from tests.gridspine.test_campus_series_capacitors import cap_spec
from tests.gridspine.test_island_flow import rows, spec
from tests.gridspine.test_island_schema import genset
from tests.gridspine.test_psse_pack import PLANT, _gfl_bess, _hour_campus, _write
from tests.gridspine.test_psse_system_cases import run_script

# the fixture's RAW numbering, by hand: PCC 1, MV1 2, MV2 3
BESS, PV, GEN, LOAD = (2, "1"), (2, "2"), (3, "1"), (3, "1")
TR1, TR2, CABLE = (1, 2, "1"), (1, 2, "2"), (2, 3, "1")
FB = SysChannel("fdev_pu", 3)
SPD = SysChannel("speed_pu", *GEN)
BP = SysChannel("bess_p_pu", *BESS)
SERIES = ((0.0, 1.5), (0.02, -2.0), (0.04, 3.0))
CHAIN = "0123456789abcdef" * 4
SOLVE = "ab" * 32  # the solve's network file
RUN = "cd" * 32  # the smoothing run a series was read from
HOURS = {"peak": (2030, 18), "night": (2030, 3)}
ISLANDED = "the grid is disconnected, so its strength does not affect this case"
PART = "opening (2, 3, '1') cuts off bus 3; bus 2 stays connected to the grid"
PATH = "forms no island; the site stays connected through branch (1, 2, '2')"
REAL = {"other_corner_not_run": ""}  # a real islanding needs no reason
WHY = "one corner is enough for this test"


def source(point="peak", **kw):
    period, hour = HOURS[point]
    load = {"peak": 25.0, "night": 12.0}[point]
    args = {
        "kind": "smoothing_run",
        "digest": RUN,
        "network_sha256": SOLVE,
        "period": period,
        "hour": hour,
        "start_s": 600.0,
        "length_s": 60.0,
        "load": "DC_LOAD",
        "dispatch_load_mw": load,
    }
    return PlaybackSource(**(args | kw))


def hour_of(r=None, point="peak", unit_rows=None):
    """The ``DispatchHour`` of ``point`` with the hourly rows ``r``."""
    return CB.DispatchHour(*HOURS[point], SOLVE, rows() if r is None else r, unit_rows)


def at(camp, point="peak"):
    """A ready hour campus as the ``DispatchPoint`` of ``point``."""
    return DispatchPoint(*HOURS[point], SOLVE, camp, ())


def _points(points):
    """``points`` with each bare hour campus as its label's ``DispatchPoint``."""
    if not isinstance(points, dict):
        return points
    return {
        k: at(v, k if k in HOURS else "peak") if hasattr(v, "net") else v
        for k, v in points.items()
    }


def sys_case(kind="unit_trip", /, point="peak", **kw):
    args = {
        "case_id": f"sys_{kind}",
        "kind": kind,
        "dispatch_point": point,
        "raw": f"dp_{point}.raw",
        "t_event_s": 1.0,
        "t_end_s": 5.0,
        "channels": (FB,),
        "grid_corner": "minimum",
        "other_corner_not_run": WHY,
    } | {
        "unit_trip": {"target": GEN},
        "bess_trip": {"target": BESS},
        "load_step": {"target": LOAD, "params": {"step_mw": -2.5}},
        "load_playback": {
            "target": LOAD,
            "playback": SERIES,
            "source": source(point if point in HOURS else "peak"),
        },
        "islanding": {"target": TR1},
        "bus_fault": {
            "target": (3,),
            "params": {"duration_s": 0.12, "base_kv": 20.0},
            "clear_branch": CABLE,
        },
    }[kind]
    return SystemCase(**(args | kw))


def night_rows():
    """GEN1 off, a lighter load, PV1 down."""
    r = rows(load=12.0, pv=0.0, gen=0.0, bess=3.0)
    r.loc[r["unit_id"] == "GEN1", "status"] = 0
    return r


def campus_at(r=None, s=None):
    camp = build_campus(s or _gfl_bess())
    return CB._hour_campus(camp, rows() if r is None else r)[1]


CASES = (
    sys_case("unit_trip", channels=(SPD, BP, FB)),
    sys_case("bess_trip", point="night", channels=(BP,)),
    sys_case("load_step", grid_corner="maximum"),
    sys_case("load_playback", point="night"),
    sys_case("islanding"),
    sys_case("bus_fault"),
)


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    camp = build_campus(_gfl_bess())
    b = CB.export_campus_bundle(
        tmp_path_factory.mktemp("sys"),
        camp,
        rows(),
        "h18",
        plant=PLANT,
        system_cases=CASES,
        dispatch_rows={"peak": hour_of(), "night": hour_of(night_rows(), "night")},
        chain_fingerprint=CHAIN,
        chain_stage="planning",
    )
    pack = b.path / PP.SUBDIR
    return b, pack, json.loads((pack / "manifest.json").read_text())


@pytest.fixture(scope="module")
def direct(tmp_path_factory):
    """``write_psse_pack``'s own inputs, for the refusals."""
    return _hour_campus(tmp_path_factory.mktemp("direct"), _gfl_bess())


def _refused(tmp_path, direct, match, cases=None, points=None, cases_=None, **kw):
    """``cases`` are the system cases, ``cases_`` the pack's battery."""
    hc, case, lines, grid = direct
    out = tmp_path / "pack"
    with pytest.raises(ContractError, match=match):
        PP.write_psse_pack(
            out,
            hc,
            case,
            lines,
            grid,
            system_cases=[sys_case()] if cases is None else cases,
            dispatch_points={"peak": at(campus_at())}
            if points is None
            else _points(points),
            cases=cases_,
            **kw,
        )
    return out


# --- the RAW, parsed back by hand --------------------------------------------------------


def _section(text, name):
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if f"BEGIN {name} DATA" in ln)
    stop = next(i for i, ln in enumerate(lines) if f"END OF {name} DATA" in ln)
    return [
        [f.strip().strip("'").strip() for f in ln.split(",")]
        for ln in lines[start + 1 : stop]
    ]


def parse_raw(text):
    """Bus, load, generator and branch ids with their stated status and values (v35)."""
    buses = {int(f[0]): (int(f[3]) != 4, float(f[2])) for f in _section(text, "BUS")}
    loads = {
        (int(f[0]), f[1]): (f[2] == "1", float(f[5])) for f in _section(text, "LOAD")
    }
    # I, ID, PG, QG, QT, QB, VS, IREG, NREG, MBASE, ZR, ZX, RT, XT, GTAP, STAT
    machines = {
        (int(f[0]), f[1]): (f[15] == "1", float(f[3]), float(f[4]) > float(f[5]))
        for f in _section(text, "GENERATOR")
    }
    # I, J, CKT, R, X, B, NAME, RATE1..12, GI, BI, GJ, BJ, ST
    branches = {
        (int(f[0]), int(f[1]), f[2]): f[23] == "1" for f in _section(text, "BRANCH")
    }
    # I, J, K, CKT, CW, CZ, CM, MAG1, MAG2, NMETR, NAME, STAT: the first of four lines
    for f in _section(text, "TRANSFORMER")[::4]:
        branches[(int(f[0]), int(f[1]), f[3])] = f[11] == "1"
    return buses, loads, machines, branches


def _dead_bus_campus():
    """The peak hour with a bus out of service that carries a load, a BESS and a cable."""
    s = _gfl_bess()
    s["campus"]["buses"]["MV3"] = {"vn_kv": 20.0}
    s["campus"]["cables"]["CB9"] = copy.deepcopy(s["campus"]["cables"]["CB1"])
    s["campus"]["cables"]["CB9"] |= {"from_bus": "MV2", "to_bus": "MV3"}
    camp = build_campus(s)
    b = camp.net.bus.index[camp.net.bus["name"] == "MV3"][0]
    camp.net.bus.at[b, "vn_kv"] = 11.54756
    camp.net.bus.at[b, "in_service"] = False
    camp.net.load.loc[0, "bus"] = b
    camp.net.sgen.loc[0, "bus"] = b
    return camp


def _two_load_campus():
    camp = campus_at()
    pp.create_load(camp.net, 2, p_mw=4.0, name="DC_LOAD2")  # (3, '2') beside (3, '1')
    return camp


def _gen_at_the_grid():
    camp = campus_at()
    pp.create_gen(camp.net, 0, p_mw=1.0, name="G9")
    return camp


def _scaled_campus():
    """The peak hour at 80 % load, with 5 Mvar from every converter at 60 %."""
    camp = campus_at()
    camp.net.load["scaling"] = 0.8
    camp.net.sgen[["q_mvar", "scaling"]] = [5.0, 0.6]
    return camp


def _cap_campus(closed):
    camp = build_campus(cap_spec())
    if closed:
        camp = dataclasses.replace(camp, net=copy.deepcopy(camp.net))
        c = SC.series_caps(camp.net, live_only=False).iloc[0]
        pp.create_switch(camp.net, c["from_bus"], c["to_bus"], et="b", closed=True)
    return camp


CAMPUSES = {
    "peak": campus_at,
    "night": lambda: campus_at(night_rows()),
    "scaled": _scaled_campus,
    "two loads": lambda: _two_load_campus(),
    "generator at the grid": lambda: _gen_at_the_grid(),
    "dead bus": _dead_bus_campus,
    "capacitor": lambda: _cap_campus(False),
    "capacitor bypassed": lambda: _cap_campus(True),
}


@pytest.mark.parametrize("name", CAMPUSES)
def test_raw_ids_are_what_the_written_raw_holds(tmp_path, name):
    camp = CAMPUSES[name]()
    write_raw(camp.net, tmp_path / "x.raw", version=35)
    buses, loads, machines, branches = parse_raw((tmp_path / "x.raw").read_text())
    raw = raw_elements(camp.net)
    assert raw.buses == buses
    assert raw.loads == loads
    assert {
        k: (on, qg, kind != "fixed")
        for k, (_name, on, kind, qg) in raw.machines.items()
    } == machines
    assert raw.branches == branches

    ids = dispatch_ids(camp, name)
    assert ids.buses == set(buses) and ids.loads == set(loads)
    assert ids.branches == set(branches)
    assert ids.bus_kv == {b: kv for b, (_on, kv) in buses.items()}
    assert ids.load_mw == {k: pl for k, (_on, pl) in loads.items()}
    live = {b for b, (on, _kv) in buses.items() if on}
    want = {("bus", (b,)) for b in set(buses) - live}
    want |= {("load", k) for k, v in loads.items() if not v[0] or k[0] not in live}
    want |= {
        ("branch", k)
        for k, on in branches.items()
        if not (on and k[0] in live and k[1] in live)
    }
    for kind, keys in (("machine", ids.machines), ("bess", ids.bess)):
        want |= {(kind, k) for k in keys if not machines[k][0] or k[0] not in live}
    assert ids.off == want


def test_raw_ids_name_the_fixtures_elements_by_hand():
    ids = dispatch_ids(campus_at(night_rows()), "night")
    assert (ids.machines, ids.bess, ids.loads) == (
        {GEN},
        {BESS},
        {LOAD},
    )  # not PV or grid
    assert ids.branches == {TR1, TR2, CABLE} and ids.buses == {1, 2, 3}
    assert ids.off == {("machine", GEN)}
    assert ids.bus_kv == {1: 110.0, 2: 20.0, 3: 20.0} and ids.load_mw == {LOAD: 12.0}
    dead = dispatch_ids(_dead_bus_campus(), "dead")
    assert dead.off == {
        ("bus", (4,)),
        ("load", (4, "1")),
        ("bess", (4, "1")),
        ("branch", (3, 4, "1")),
    }
    assert dead.bus_kv[4] == 11.5476  # BASKV as the RAW writes it, four decimals


def test_a_load_off_on_a_live_bus_is_off_and_no_case_may_step_it(tmp_path, direct):
    r = rows()
    r.loc[r["unit_id"] == "DC_LOAD", "status"] = 0
    camp = campus_at(r)
    ids = dispatch_ids(camp, "peak")
    assert ids.off == {("load", LOAD)}
    why = r"sys_load_step: target: load \(3, '1'\) is out of service"
    _refused(
        tmp_path, direct, why, cases=[sys_case("load_step")], points={"peak": at(camp)}
    )


def test_a_load_change_is_judged_on_its_own_load():
    ids = dispatch_ids(_two_load_campus(), "peak")
    assert ids.load_mw == {LOAD: 25.0, (3, "2"): 4.0}
    step = {"params": {"step_mw": -10.0}}
    check_targets(sys_case("load_step", **step), ids)
    with pytest.raises(ContractError, match="-10.0 MW on the dispatch point's 4.0 MW"):
        check_targets(sys_case("load_step", target=(3, "2"), **step), ids)


def test_a_generator_beside_the_grid_takes_the_first_id():
    machines = raw_elements(_gen_at_the_grid().net).machines
    assert (machines[1, "1"].name, machines[1, "2"].name) == ("G9", "GRID")


def test_the_one_branch_of_a_two_bus_network_is_in_service():
    net = pp.create_empty_network(f_hz=50.0)
    a, b = (pp.create_bus(net, 110.0, name=n) for n in "AB")
    pp.create_ext_grid(net, a, name="GRID", s_sc_min_mva=1000.0, rx_min=0.1)
    pp.create_line_from_parameters(
        net, a, b, 1.0, 0.1, 0.4, 0.0, max_i_ka=1.0, name="L"
    )
    camp = SimpleNamespace(net=net, units=pd.DataFrame({"kind": []}))
    ids = dispatch_ids(camp, "x")
    assert ids.branches == {(1, 2, "1")} and ids.off == set()


def test_a_bypass_breaker_follows_its_switch():
    closed, opened = (dispatch_ids(_cap_campus(c), "x") for c in (True, False))
    (bypass,) = opened.off - closed.off
    assert bypass[0] == "branch" and bypass[1][2] == "2"
    assert closed.off == set()


def test_both_halves_of_a_combined_cycle_unit_are_synchronous_machines():
    camp = CB._split_combined_cycle(
        build_campus(spec(gen_island=genset() | {"prime_mover": "combined_cycle"}))
    )
    ids = dispatch_ids(camp, "x")
    raw = raw_elements(camp.net)
    assert {raw.machines[k][0] for k in ids.machines} == {"GEN1", "GEN1_ST"}


def test_two_branches_with_one_id_are_refused():
    camp = campus_at()
    ln = camp.net.line.index[0]
    camp.net.line.at[ln, "from_bus"] = 1  # MV1 -> PCC beside TR1, both circuit 1
    camp.net.line.at[ln, "to_bus"] = 0
    with pytest.raises(ContractError, match="two branches are 1-2 circuit '1'"):
        raw_elements(camp.net)


# --- the pack ------------------------------------------------------------------------------


def test_each_dispatch_point_has_its_own_raw_of_its_own_hour(exported):
    b, pack, m = exported
    peak = parse_raw((pack / "dp_peak.raw").read_text())
    night = parse_raw((pack / "dp_night.raw").read_text())
    assert peak[1] == {LOAD: (True, 25.0)} and night[1] == {LOAD: (True, 12.0)}
    assert peak[2][GEN][0] and not night[2][GEN][0]
    # the pack's own RAW is the same hour as peak: only its title line differs
    own = (pack / f"{b.path.name}.raw").read_text().splitlines()
    mine = (pack / "dp_peak.raw").read_text().splitlines()
    assert own[:1] + own[2:] == mine[:1] + mine[2:]
    assert mine[1] == f"{b.path.name} dispatch point peak"
    for c in CASES:
        text = (pack / f"run_{c.case_id}.py").read_text()
        assert f"RAW = os.path.join(HERE, 'dp_{c.dispatch_point}.raw')" in text
        assert f"DYR = os.path.join(HERE, '{PP.SYSTEM_DYR}')" in text


def test_the_manifest_binds_case_raw_and_playback(exported):
    _b, pack, m = exported
    sha = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in pack.iterdir()}
    new = {"dp_peak.raw", "dp_night.raw", "sys_load_playback.playback.csv"}
    new.add("system_cases.json")
    new |= {f"run_{c.case_id}.py" for c in CASES}
    assert new < set(m["files"]) and len(m["files"]) == len(sha) - 1
    assert all(m["files"][f] == sha[f] for f in m["files"])
    assert (m["chain_fingerprint"], m["chain_stage"]) == (CHAIN, "planning")
    assert list(m["system_cases"]) == [c.case_id for c in CASES]
    assert {p: (v["raw"], v["sha256"]) for p, v in m["dispatch_points"].items()} == {
        p: (f"dp_{p}.raw", sha[f"dp_{p}.raw"]) for p in ("peak", "night")
    }
    row = m["system_cases"]["sys_load_playback"]
    assert row["playback"] == {
        "file": "sys_load_playback.playback.csv",
        "sha256": sha["sys_load_playback.playback.csv"],
        "samples": 3,
        "first_step_mw": 1.5,  # the dispatch point's load to the first sample
        "source": {
            "kind": "smoothing_run",
            "digest": RUN,
            "network_sha256": SOLVE,
            "period": 2030,
            "hour": 3,
            "start_s": 600.0,
            "length_s": 60.0,
            "load": "DC_LOAD",
            "dispatch_load_mw": 12.0,
        },
    }
    assert [
        (p["period"], p["hour"], p["network_sha256"])
        for p in m["dispatch_points"].values()
    ] == [(2030, 18, SOLVE), (2030, 3, SOLVE)]
    assert row["conl_split_pct"] == {"PI": 100.0, "PY": 0.0, "QI": 0.0, "QY": 100.0}
    assert "zero-order hold" in row["load_change"]
    assert "zero-order" not in m["system_cases"]["sys_load_step"]["load_change"]
    fault = m["system_cases"]["sys_bus_fault"]
    assert (fault["target"], fault["clear_branch"]) == ([3], [2, 3, "1"])
    assert fault["params"] == {"base_kv": 20.0, "duration_s": 0.12}
    assert (fault["t_event_s"], fault["t_end_s"]) == (1.0, 5.0)
    assert fault["playback"] is None and "conl_split_pct" not in fault
    trip = m["system_cases"]["sys_unit_trip"]
    assert (trip["kind"], trip["dispatch_point"], trip["raw"]) == (
        "unit_trip",
        "peak",
        "dp_peak.raw",
    )
    assert trip["clear_branch"] is None
    assert trip["outputs"] == ["results/sys_unit_trip.out", "results/sys_unit_trip.csv"]
    assert [(c["name"], c["unit"], c["base"]) for c in trip["channels"]] == [
        ("speed_pu__3_1", "pu", None),
        ("bess_p_pu__2_1", "pu", None),
        ("fdev_pu__3", "pu", None),
    ]
    assert all("base unverified" in c["base_note"] for c in trip["channels"])
    assert not set(m["outputs"]) & set(m["system_cases"])  # the battery's stay its own


def test_an_angle_channel_has_no_base_to_verify(tmp_path, direct):
    hc, case, lines, grid = direct
    ang = SysChannel("angle_deg", *GEN)
    m = PP.write_psse_pack(
        tmp_path,
        hc,
        case,
        lines,
        grid,
        system_cases=[sys_case(channels=(ang,))],
        dispatch_points={"peak": at(campus_at())},
    )
    assert m["system_cases"]["sys_unit_trip"]["channels"] == [
        {"name": "angle_deg__3_1", "unit": "deg"}
    ]
    assert "chain_fingerprint" not in m  # allowed without one, and not invented


def test_the_readme_states_the_cases_the_loads_and_what_is_not_held(exported):
    _b, pack, m = exported
    text = (pack / "README.md").read_text()
    assert f"- record: the planning stage's\n- fingerprint: `{CHAIN}`" in text
    for c in CASES:
        name = "branch opening" if c.kind == "islanding" else c.kind  # TR2 stays
        assert f"| `run_{c.case_id}.py` | {name} | `{c.raw}` |" in text
    assert (
        "| `dp_peak.raw` | minimum | (3, '1') | none |" in text
    )  # unit_trip: no parameters
    assert (
        "| bus_fault | `dp_peak.raw` | minimum | 3 | " in text
    )  # one bus, not a tuple
    assert "PI 100 %, PY 0 %, QI 0 %, QY 100 %" in text
    assert "zero-order hold" in text and "clears by tripping (2, 3, '1')" in text
    assert m["system_cases"]["sys_load_playback"]["playback"]["sha256"] in text
    assert "base unverified" in text
    assert "each event at both corners unless the table says why one is not run" in text
    assert f"**sys_islanding**: opening (1, 2, '1') {PATH}" in text  # TR2 stays
    not_run = "| not run | unit_trip | `dp_peak.raw` | maximum | (3, '1') |"
    assert f"{not_run} {WHY} | | |" in text
    row = "| not run | branch opening | `dp_peak.raw` | maximum | (1, 2, '1') |"
    assert f"{row} {WHY} | | |" in text
    assert (
        "load DC_LOAD, period 2030 hour 3, 60 s from 600 s of the smoothing_run" in text
    )
    assert "first sample +1.5 MW" in text
    assert "replaces the RAW's own grid impedance (0.15 pu)" in text
    z1 = "Sk'' 2000 MVA, R/X 0.12, c 1.1: Z1 = 0.00655299 + j0.0546082 pu on 100 MVA"
    assert text.count(z1) == 2  # one line per dispatch point and corner
    line = "- `dp_peak.raw`, maximum corner, bus 1, id '1': Sk'' 3000 MVA, R/X 0.1, c 1: Z1 ="
    assert text.count(line) == text.count("maximum corner, bus") == 1
    assert (
        "| `run_sys_islanding.py` | branch opening | `dp_peak.raw` | minimum |" in text
    )
    assert "| `run_sys_load_step.py` | load_step | `dp_peak.raw` | maximum |" in text
    top = (exported[0].path / "README.md").read_text()
    assert "an infinite bus, until the islanding trip; it sits behind the RAW's" in top
    q = "assumed 0 Mvar: the dispatch point does not hold Q; the cases run without its"
    assert f"- GEN1 (bus 3, id '1') QG: {q} reactive support" in text
    assert "gives no reactive support before the event" in text
    assert (
        "every bus VM, VA: flat start; the power flow solves them (starting value"
        in text
    )


def test_a_readme_without_a_playback_does_not_describe_one(tmp_path, direct):
    hc, case, lines, grid = direct
    PP.write_psse_pack(
        tmp_path,
        hc,
        case,
        lines,
        grid,
        system_cases=[sys_case("load_step")],
        dispatch_points={"peak": at(campus_at())},
    )
    text = (tmp_path / "README.md").read_text()
    assert "### Loads" in text and "zero-order" not in text


# --- what the RAW fills but the dispatch point does not hold --------------------------------


def _held(camp, xdpp=None):
    held = not_held(camp, {GEN: 0.15} if xdpp is None else xdpp)
    return {(n["element"].split(" (")[0], n["field"]): n for n in held}


def test_a_fixed_q_machine_is_assumed_and_a_voltage_controlled_one_solved():
    camp = campus_at()
    i = camp.net.sgen.index[camp.net.sgen["name"] == "PV1"][0]
    camp.net.sgen.loc[i, ["min_q_mvar", "max_q_mvar"]] = [-5.0, 5.0]
    held = _held(camp)
    assert set(held) == {
        ("every bus", "VM, VA"),
        ("GRID", "PG, QG"),
        ("BESS1", "QG"),
        ("PV1", "QG"),
        ("PV1", "VS"),
        ("GEN1", "QG"),
        *((name, "ZR, ZX") for name in ("GRID", "BESS1", "PV1")),
        ("GEN1", "ZR"),
    }
    solved = {k for k, n in held.items() if n["handling"] == "starting value, solved"}
    assert held["GRID", "ZR, ZX"]["handling"] == "replaced by each script"
    assert solved == {("every bus", "VM, VA"), ("GRID", "PG, QG"), ("PV1", "QG")}
    assert held["GEN1", "QG"]["handling"] == "assumed"
    assert held["GEN1", "QG"]["reason"] == (
        "assumed 0 Mvar: the dispatch point does not hold Q; the cases run without its "
        "reactive support"
    )
    assert held["PV1", "VS"]["reason"].startswith("assumed 1 pu")
    # QT = QB is fixed Q, and one finite limit alone is no range
    for lo, hi in ((5.0, 5.0), (float("nan"), 5.0), (-5.0, float("nan"))):
        camp.net.sgen.loc[i, ["min_q_mvar", "max_q_mvar"]] = [lo, hi]
        assert _held(camp)["PV1", "QG"]["handling"] == "assumed"


def test_the_source_impedance_is_assumed_against_what_the_campus_states(tmp_path):
    camp = campus_at()
    write_raw(camp.net, tmp_path / "x.raw", version=35, xdpp={GEN: 0.22})
    records = _section((tmp_path / "x.raw").read_text(), "GENERATOR")
    zx = {(int(f[0]), f[1]): (float(f[10]), float(f[11])) for f in records}
    assert zx.pop(GEN) == (0.0, 0.22) and set(zx.values()) == {(0.0, 0.15)}
    mbase = {(int(f[0]), f[1]): float(f[9]) for f in records}
    held = {k: n for k, n in _held(camp, {GEN: 0.22}).items() if k[1][:2] == "ZR"}
    assert held.pop(("GRID", "ZR, ZX")) == {
        "element": "GRID (bus 1, id '1')",
        "field": "ZR, ZX",
        "handling": "replaced by each script",
        "reason": "0 and 0.15 pu; see the grid of each case",
    }
    assert {n["handling"] for n in held.values()} == {"assumed"}
    assert held["GEN1", "ZR"]["reason"] == (  # rx_sc 0.07 x 0.22
        "assumed 0; the pack's .seq has R = rx_sc X''d = 0.0154 pu for this machine"
    )
    none = "it has no X''d in the .dyr"
    assert held["PV1", "ZR, ZX"]["reason"] == (
        f"assumed 0 and 0.15 pu on {mbase[PV]:g} MVA: {none}"
    )
    # a genset with no record keeps the assumed value, and says so
    assert _held(camp, {})["GEN1", "ZR, ZX"]["reason"] == (
        f"assumed 0 and 0.15 pu on {mbase[GEN]:g} MVA: {none}"
    )


def test_a_pv_generator_regulates_to_its_own_setpoint():
    camp = campus_at()
    pp.create_gen(camp.net, 1, p_mw=1.0, vm_pu=1.02, name="G9")
    held = _held(camp)
    assert held["G9", "QG"]["handling"] == "starting value, solved"
    assert "within QB to QT" in held["G9", "QG"]["reason"]
    assert ("G9", "VS") not in held  # vm_pu is the network's, not a default


def test_a_machine_out_of_service_assumes_nothing(exported):
    _b, _pack, m = exported
    names = {
        p: {n["element"].split(" (")[0] for n in v["not_held"]}
        for p, v in m["dispatch_points"].items()
    }
    assert "GEN1" in names["peak"] and "GEN1" not in names["night"]
    # each case row carries its own dispatch point's assumptions
    peak = m["system_cases"]["sys_load_step"]["assumed"]
    night = m["system_cases"]["sys_load_playback"]["assumed"]
    z = ["GRID", "BESS1", "PV1", "GEN1"]
    for got, q, zs in ((peak, z[1:], ["GEN1"]), (night, z[1:3], [])):
        assert [a.split(" ")[0] for a in got if " QG: " in a] == q
        assert [a.split(" ")[0] for a in got if " ZR, ZX: " in a] == z[1:3]
        assert [a.split(" ")[0] for a in got if " ZR: " in a] == zs
        assert len(got) == len(q) + 2 + len(zs)
    assert "BESS1" not in {name for name, _f in _held(_dead_bus_campus())}


# --- refusals ------------------------------------------------------------------------------


def _switched(et, closed, element=0, bus=1, **off):
    camp = campus_at()
    pp.create_switch(camp.net, bus, element, et=et, closed=closed)
    for table in off:
        getattr(camp.net, table).loc[element, "in_service"] = False
    return camp


@pytest.mark.parametrize(
    "et, closed, element, bus, why",
    [
        ("l", False, 0, 1, "switch 0 opens line '.*'; the RAW would write it closed"),
        ("t", False, 0, 0, "switch 0 opens transformer 'TR1'"),
        ("b", True, 2, 1, "closed switch 0 joins buses 'MV1' and 'MV2'"),
    ],
)
def test_a_switch_the_raw_does_not_hold_refuses_the_dispatch_point(
    tmp_path, direct, et, closed, element, bus, why
):
    camp = _switched(et, closed, element, bus)
    # the case targets none of the switch's elements: the whole point refuses
    out = _refused(
        tmp_path, direct, f"dispatch point peak: {why}", points={"peak": at(camp)}
    )
    assert not out.exists()


def test_an_open_switch_of_a_kind_the_raw_has_no_branch_for_is_refused():
    camp = campus_at()
    pp.create_switch(camp.net, 1, 0, et="l", closed=False)
    camp.net.switch.loc[0, "et"] = "t3"
    with pytest.raises(ContractError, match=r"switch 0 opens element \(t3\) 0"):
        dispatch_ids(camp, "x")


def test_a_switch_the_raw_agrees_with_is_accepted():
    for camp in (
        _switched("l", True),
        _switched("t", True, 0, 0),
        _switched("b", False, 2, 1),
        _switched("t", False, 1, 0, trafo=True),  # out of service in the RAW too
    ):
        dispatch_ids(camp, "x")


def test_a_bus_without_a_grid_source_refuses_the_dispatch_point(tmp_path, direct):
    camp = campus_at()
    camp.net.ext_grid.loc[:, "in_service"] = False
    why = r"dispatch point peak: no in-service grid source supplies bus\(es\) \['MV1', 'MV2', 'PCC'\]"
    _refused(tmp_path, direct, why, points={"peak": at(camp)})
    camp = campus_at()
    camp.net.line.loc[:, "in_service"] = False
    _refused(
        tmp_path, direct, r"supplies bus\(es\) \['MV2'\]", points={"peak": at(camp)}
    )


def test_a_unit_on_at_one_dispatch_point_and_off_at_the_other(tmp_path, direct):
    points = {"peak": campus_at(), "night": campus_at(night_rows())}
    hc, case, lines, grid = direct
    ok = [sys_case(case_id="a"), sys_case("load_step", case_id="b", point="night")]
    m = PP.write_psse_pack(
        tmp_path / "ok",
        hc,
        case,
        lines,
        grid,
        system_cases=ok,
        dispatch_points=_points(points),
    )
    assert set(m["system_cases"]) == {"a", "b"}
    bad = [sys_case(case_id="a"), sys_case(case_id="b", point="night")]
    why = (
        r"system case b: target: machine \(3, '1'\) is out of service at dispatch "
        "point night"
    )
    assert not _refused(tmp_path, direct, why, bad, points).exists()


def _with(table, column, value, row=0):
    def make():
        camp = campus_at()
        getattr(camp.net, table).loc[row, column] = value
        return camp

    return make


def _renumbered():
    camp = campus_at()
    camp.net.bus = camp.net.bus.iloc[[0, 2, 1]]
    return camp


def _rewired():
    camp = campus_at()
    camp.net.line.loc[0, "from_bus"] = 0  # the cable now leaves the PCC
    return camp


@pytest.mark.parametrize(
    "make, why",
    [
        (
            _with("sgen", "sn_mva", 23.0),
            r"machine records differ .*\('BESS1', 2, '1', 22.0\)",
        ),
        (_with("sgen", "name", "BX"), "machine records differ .*'BX'"),
        (_renumbered, r"bus records differ .*\('MV1', 3\)"),
        (_rewired, r"branch records differ .*\(1, 3, '1'\)"),
    ],
)
def test_a_dispatch_point_the_shared_dyr_does_not_fit_is_refused(
    tmp_path, direct, make, why
):
    out = _refused(
        tmp_path, direct, f"dispatch point peak: its {why}", points={"peak": make()}
    )
    assert not out.exists()


def test_a_dispatch_point_at_another_frequency_is_refused(tmp_path, direct):
    camp = campus_at()
    camp.net.f_hz = 60.0
    _refused(
        tmp_path,
        direct,
        "peak: its frequency records differ",
        points={"peak": at(camp)},
    )


@pytest.mark.parametrize(
    "kw, why",
    [
        (
            dict(cases=[sys_case(point="noon")]),
            "sys_unit_trip: dispatch_point: 'noon' is not",
        ),
        (
            dict(cases=[sys_case(raw="dp_other.raw")]),
            "sys_unit_trip: raw: 'dp_other.raw' is not 'dp_peak.raw'",
        ),
        (dict(cases=[sys_case(), sys_case()]), "'sys_unit_trip' repeats"),
        (dict(cases=["x"]), "'x' is not a SystemCase"),
        (dict(cases=[], points={}), "no system cases"),
        (dict(points=[("peak", 1)]), "dispatch_points must map"),
        (
            dict(cases=[sys_case(target=PV)]),
            r"target: machine \(2, '2'\) is not in RAW",
        ),
        (
            dict(cases=[sys_case(target=(1, "1"))]),
            r"target: machine \(1, '1'\) is not in",
        ),
        (
            dict(
                cases=[
                    sys_case("bus_fault", params={"duration_s": 0.1, "base_kv": 110.0})
                ]
            ),
            "sys_bus_fault: params.base_kv: 110.0 kV is not the BASKV 20.0 kV of bus 3",
        ),
        (
            dict(cases=[sys_case("load_step", params={"step_mw": -25.1})]),
            "sys_load_step: params.step_mw: -25.1 MW on the dispatch point's 25.0 MW",
        ),
        (
            dict(cases=[sys_case("load_playback", playback=((0.0, -26.0),))]),
            "sys_load_playback: playback: -26.0 MW on",
        ),
        *(
            (dict(chain_fingerprint=v), "chain_fingerprint .* is not 64 lower-case hex")
            for v in (
                CHAIN.upper(),
                CHAIN[:-1],
                CHAIN + "0",
                CHAIN + "\n",
                "",
                5,
                b"0" * 64,
            )
        ),
    ],
)
def test_system_inputs_are_refused_before_anything_is_written(
    tmp_path, direct, kw, why
):
    assert not _refused(tmp_path, direct, why, **kw).exists()


def test_a_dispatch_point_no_case_uses_is_refused(tmp_path, direct):
    points = {"peak": campus_at(), "night": campus_at(night_rows())}
    _refused(tmp_path, direct, r"no system case uses .*\['night'\]", points=points)


@pytest.mark.parametrize("given", ["system_cases", "dispatch_points"])
def test_cases_and_dispatch_points_come_together(tmp_path, direct, given):
    hc, case, lines, grid = direct
    kw = {"system_cases": [sys_case()], "dispatch_points": {"peak": at(campus_at())}}
    with pytest.raises(ContractError, match="together, or neither"):
        PP.write_psse_pack(tmp_path / "p", hc, case, lines, grid, **{given: kw[given]})
    assert not (tmp_path / "p").exists()


def test_a_machine_channel_without_a_dyr_record_is_refused(tmp_path):
    """The fixture's own BESS1 is grid-forming: the pack has no record for it."""
    direct = _hour_campus(tmp_path / "b")
    points = {"peak": campus_at(s=spec())}
    why = r"sys_unit_trip: channel bess_p_pu__2_1: machine \(2, '1'\) has no record"
    cases = [sys_case(channels=(FB, BP))]
    assert not _refused(tmp_path, direct, why, cases, points).exists()


def test_a_battery_case_id_is_refused(tmp_path, direct):
    c = sys_case(case_id="flat_skmax_xrmax")
    why = "system case flat_skmax_xrmax: case_id: is also a battery case"
    assert not _refused(tmp_path, direct, why, [c], plant=PLANT).exists()
    # the battery the caller gives counts, and only with a plant are there scripts
    own = PP._battery_cases(direct[0].net)[0][:1]
    c = sys_case(case_id=own[0].case_id)
    why = f"system case {own[0].case_id}: case_id: is also"
    _refused(tmp_path, direct, why, [c], plant=PLANT, cases_=own)
    hc, case, lines, grid = direct
    m = PP.write_psse_pack(
        tmp_path / "bare",
        hc,
        case,
        lines,
        grid,
        system_cases=[c],
        dispatch_points={"peak": at(campus_at())},
    )
    assert list(m["system_cases"]) == [own[0].case_id] and m["outputs"] == {}


def test_a_name_the_pack_already_has_is_refused(tmp_path, direct):
    hc, _case, lines, grid = direct
    # names compare without case: a study run on Windows would overwrite the file
    with pytest.raises(ContractError, match="raw: 'dp_peak.raw' is the pack's own RAW"):
        PP.write_psse_pack(
            tmp_path / "pack",
            hc,
            "DP_Peak",
            lines,
            grid,
            system_cases=[sys_case()],
            dispatch_points={"peak": at(campus_at())},
        )
    assert not (tmp_path / "pack").exists()


@pytest.mark.parametrize(
    "dispatch_rows, why",
    [
        (
            [1],
            "dispatch_rows must map each dispatch point to its DispatchHour, got list",
        ),
        ({"peak": rows()}, "dispatch point peak: DataFrame is not a DispatchHour"),
        (
            {"peak": hour_of(rows().iloc[1:])},
            "dispatch point peak: the hour has no row .*DC_LOAD",
        ),
    ],
)
def test_the_bundle_names_a_dispatch_point_it_cannot_apply(
    tmp_path, dispatch_rows, why
):
    camp = build_campus(_gfl_bess())
    with pytest.raises(ContractError, match=why):
        CB.export_campus_bundle(
            tmp_path / "b",
            camp,
            rows(),
            "h18",
            system_cases=[sys_case()],
            dispatch_rows=dispatch_rows,
        )
    assert not (tmp_path / "b").exists()


@pytest.mark.parametrize(
    "kw, why",
    [
        (dict(chain_fingerprint="abc"), "chain_fingerprint 'abc'"),
        (dict(chain_fingerprint=CHAIN), "chain_stage together, or neither"),
        (dict(system_cases=[sys_case()]), "together, or neither"),
        (dict(cases=[sys_case(target=PV)]), "target: machine"),
        (
            dict(cases=[sys_case(channels=(BP,))], s=spec()),
            "has no record in the pack's",
        ),
        (dict(cases=[sys_case(case_id="flat_skmax_xrmax")]), "is also a battery case"),
    ],
)
def test_a_refused_system_case_leaves_no_bundle(tmp_path, kw, why):
    kw = dict(kw)
    camp = build_campus(kw.pop("s", None) or _gfl_bess())
    if "cases" in kw:
        kw |= {"system_cases": kw.pop("cases"), "dispatch_rows": {"peak": hour_of()}}
    with pytest.raises(ContractError, match=why):
        CB.export_campus_bundle(tmp_path / "b", camp, rows(), "h18", plant=PLANT, **kw)
    assert not (tmp_path / "b").exists()


def test_the_bundle_accepts_the_cases_as_an_iterator(tmp_path):
    cases = [sys_case("load_step"), sys_case()]
    _pack, m = _bundle_cases(tmp_path, _gfl_bess(), iter(cases))
    assert list(m["system_cases"]) == ["sys_load_step", "sys_unit_trip"]


def test_what_the_raw_writer_refuses_is_refused_before_the_first_file(tmp_path, direct):
    camp = campus_at()
    camp.net.trafo.loc[0, "pfe_kw"] = float("nan")
    out = _refused(
        tmp_path, direct, "dispatch point peak: .*pfe", points={"peak": at(camp)}
    )
    assert not out.exists()


def _grid_campus(sk, sk_max):
    camp = campus_at()
    grid = {"s_sc_min_mva": sk, "rx_min": 0.12, "s_sc_max_mva": sk_max, "rx_max": 0.08}
    camp.net.ext_grid[list(grid)] = list(grid.values())
    return camp


def test_each_case_runs_on_its_own_dispatch_points_grid_at_its_own_corner(
    tmp_path, direct, monkeypatch
):
    hc, case, lines, grid = direct
    m = PP.write_psse_pack(
        tmp_path / "p",
        hc,
        case,
        lines,
        grid,
        system_cases=[
            sys_case(case_id="a", other_corner_not_run=""),
            sys_case(case_id="b", point="night"),
            sys_case(case_id="c", grid_corner="maximum", other_corner_not_run=""),
        ],
        dispatch_points={
            "peak": at(_grid_campus(2000.0, 5000.0)),
            "night": at(_grid_campus(800.0, 900.0), "night"),
        },
    )
    # |Z| = c * 100 MVA / Sk''; X = |Z| / sqrt(1 + (R/X)^2), by hand
    want = {
        "a": ("minimum", 2000.0, 0.12, 1.1, (0.00655298713401, 0.05460822611678)),
        "b": ("minimum", 800.0, 0.12, 1.1, (0.01638246783503, 0.13652056529195)),
        "c": ("maximum", 5000.0, 0.08, 1.0, (0.00159490444566, 0.01993630557072)),
    }
    for cid, (corner, sk, rx, c, z) in want.items():
        assert m["system_cases"][cid]["grid_corner"] == corner
        (row,) = m["system_cases"][cid]["grid"]
        assert row.pop("z1_pu") == pytest.approx(z, rel=1e-11)
        assert row == {
            "bus": 1,
            "mid": "1",
            "mbase_mva": 100.0,
            "sk_mva": sk,
            "r_over_x": rx,
            "c": c,
        }
        log = run_script(tmp_path / "p", cid, monkeypatch, macdat=(0, 100.0)).log
        (call,) = [e for e in log if e[0] == "machine_chng_2"]
        assert call[2:4] == (1, "1") and call[5][7:9] == pytest.approx(z, rel=1e-11)


@pytest.mark.parametrize(
    ("corner", "col"),
    [
        ("minimum", "s_sc_min_mva"),
        ("minimum", "rx_min"),
        ("maximum", "s_sc_max_mva"),
        ("maximum", "rx_max"),
    ],
)
@pytest.mark.parametrize("bad", [float("nan"), 0.0, None])
def test_a_grid_without_the_corners_data_refuses_the_case(
    tmp_path, direct, corner, col, bad
):
    camp = campus_at()
    if bad is None:
        camp.net.ext_grid = camp.net.ext_grid.drop(columns=col)
    else:
        camp.net.ext_grid[col] = bad
    why = (
        f"dispatch point peak: grid source 'GRID': {col} .* is not a finite number > 0"
    )
    cases = [sys_case(grid_corner=corner)]
    out = _refused(tmp_path, direct, why, cases=cases, points={"peak": at(camp)})
    assert not out.exists()


def test_every_grid_source_in_service_is_set_and_no_other():
    camp = campus_at()
    for bus, name in ((1, "G2"), (2, "G3")):
        pp.create_ext_grid(camp.net, bus, name=name, s_sc_min_mva=500.0, rx_min=0.3)
    camp.net.ext_grid.loc[2, "in_service"] = False
    raw = raw_elements(camp.net).machines
    grids = case_grids(sys_case(), dispatch_ids(camp, "x"))
    got = {raw[g.bus, g.mid].name: g.sk_mva for g in grids}
    assert got == {"GRID": 2000.0, "G2": 500.0}


def test_the_dispatch_points_leave_the_callers_campus_alone(tmp_path):
    camp = build_campus(_gfl_bess())
    before = camp.net.sgen.copy()
    CB._dispatch_points(
        camp, {"peak": hour_of(), "night": hour_of(night_rows(), "night")}
    )
    assert camp.net.sgen.equals(before)


@pytest.mark.parametrize(
    "table, column, unit",
    [
        ("load", "p_mw", "DC_LOAD"),
        ("load", "q_mvar", "DC_LOAD"),
        ("load", "scaling", "DC_LOAD"),
        ("sgen", "p_mw", "BESS1"),
        ("sgen", "q_mvar", "BESS1"),
        ("sgen", "scaling", "BESS1"),
        ("ext_grid", "vm_pu", "GRID"),
    ],
)
@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_a_dispatch_that_is_not_finite_is_refused(
    tmp_path, direct, table, column, unit, value
):
    camp = _with(table, column, value)()
    why = f"dispatch point peak: {table} '{unit}': {column} {value} is not a finite"
    assert not _refused(tmp_path, direct, why, points={"peak": at(camp)}).exists()


def test_a_generator_setpoint_that_is_not_finite_is_refused():
    for col in ("p_mw", "vm_pu", "scaling"):
        camp = campus_at()
        g = pp.create_gen(camp.net, 1, p_mw=1.0, vm_pu=1.0, name="G9")
        camp.net.gen.loc[g, col] = float("nan")
        with pytest.raises(ContractError, match=f"gen 'G9': {col} nan"):
            dispatch_ids(camp, "x")


# --- what an event does on this network ------------------------------------------------------


def _bundle_cases(tmp_path, s, cases, **kw):
    b = CB.export_campus_bundle(
        tmp_path,
        build_campus(s),
        rows(),
        "h18",
        system_cases=cases,
        dispatch_rows={"peak": hour_of()},
        **kw,
    )
    pack = b.path / PP.SUBDIR
    return pack, json.loads((pack / "manifest.json").read_text())


def test_a_fault_closes_the_bypass_of_a_shorted_series_capacitor(tmp_path, monkeypatch):
    s = cap_spec()  # MV1 2, MV2 3, MV1C 4: SC1 is 2-4 circuit 1, its bypass circuit 2
    fault = sys_case("bus_fault", clear_branch=None)
    pack, m = _bundle_cases(tmp_path, s, [fault, sys_case("load_step")])
    log = run_script(pack, "sys_bus_fault", monkeypatch, macdat=(0, 100.0)).log
    ev = [e for e in log if e[0].startswith("dist_")]
    assert [e[:2] for e in ev] == [
        ("dist_branch_close", 1.0),
        ("dist_bus_fault", 1.0),
        ("dist_clear_fault", 1.12),
        ("dist_branch_trip", 1.12),
    ]
    assert ev[0][2:] == ev[3][2:] == (2, 4, "2")
    assert "(2, 4, '2') are closed" in m["system_cases"]["sys_bus_fault"]["notes"][0]
    assert "BYPASS" not in (pack / "run_sys_load_step.py").read_text()
    assert m["system_cases"]["sys_load_step"]["notes"] == []
    # protection none: the fault levels keep the capacitor in, so the script does too
    pack, m = _bundle_cases(tmp_path / "none", cap_spec(protection="none"), [fault])
    assert "BYPASS" not in (pack / "run_sys_bus_fault.py").read_text()
    assert m["system_cases"]["sys_bus_fault"]["notes"] == []


def test_a_dispatch_points_unequal_plant_dispatch_is_listed_on_that_point(tmp_path):
    from tests.gridspine import test_psse_pack_detailed_plant as DP

    b = CB.export_campus_bundle(
        tmp_path,
        build_campus(DP._spec()),
        DP._rows(),
        "h18",
        plant=DP.DETAILED,
        system_cases=[
            sys_case("load_step"),
            sys_case("islanding", point="cloudy"),
        ],
        dispatch_rows={
            "peak": hour_of(DP._rows()),
            "cloudy": hour_of(DP._rows((10.0, 20.0, 40.0))),
        },
    )
    pack = b.path / PP.SUBDIR
    m = json.loads((pack / "manifest.json").read_text())
    assert (
        "plant_assumed" not in m and "plant_assumed" not in m["dispatch_points"]["peak"]
    )
    (note,) = m["dispatch_points"]["cloudy"]["plant_assumed"]
    assert "plant 'PV'" in note and "unequal pu P" in note
    assert f"- {note}" in (pack / "README.md").read_text()


def test_a_dispatch_raw_states_the_networks_own_frequency(tmp_path, direct):
    hc, case, lines, grid = direct
    hc = dataclasses.replace(hc, net=copy.deepcopy(hc.net))
    point = campus_at()
    hc.net.f_hz = point.net.f_hz = 60.0
    PP.write_psse_pack(
        tmp_path / "p",
        hc,
        case,
        lines,
        grid,
        system_cases=[sys_case()],
        dispatch_points={"peak": at(point)},
    )
    for raw in ("dp_peak.raw", f"{case}.raw"):  # IC, SBASE, REV, XFRRAT, NXFRAT, BASFRQ
        head = (tmp_path / "p" / raw).read_text().splitlines()[0]
        assert float(head.split("/")[0].split(",")[5]) == 60.0


def test_a_fault_closes_the_bypasses_of_its_own_dispatch_point(tmp_path):
    """The capacitor is already bypassed at the first point, so only the second's is closed."""
    camp = build_campus(cap_spec())
    hour = CB._hour_campus(camp, rows())[1]
    bypassed = CB._hour_campus(camp, rows())[1]
    c = SC.series_caps(bypassed.net, live_only=False).iloc[0]
    pp.create_switch(bypassed.net, c["from_bus"], c["to_bus"], et="b", closed=True)
    ids = {
        "dp_night.raw": dispatch_ids(bypassed, "night"),
        "dp_peak.raw": dispatch_ids(hour, "peak"),
    }
    assert [len(i.fault_bypasses) for i in ids.values()] == [0, 1]
    cases = [
        sys_case("bus_fault", point=p, case_id=p, clear_branch=None)
        for p in ("night", "peak")
    ]
    write_system_scripts(cases, tmp_path, dyr="x.dyr", ids=ids)
    got = {
        p: "BYPASS" in (tmp_path / f"run_{p}.py").read_text() for p in ("night", "peak")
    }
    assert got == {"night": False, "peak": True}


def test_opening_one_of_two_parallel_paths_is_said_to_form_no_island(tmp_path, direct):
    hc, case, lines, grid = direct
    flipped = sys_case("islanding", case_id="flipped", target=(2, 1, "1"))
    plain = sys_case("islanding")
    cable = sys_case("islanding", case_id="cable", target=CABLE)
    one = campus_at()
    one.net.trafo.loc[1, "in_service"] = False  # TR2 out: TR1 is the only path

    def notes(point, *cases):
        m = PP.write_psse_pack(
            tmp_path / "p",
            hc,
            case,
            lines,
            grid,
            system_cases=cases,
            dispatch_points={"peak": at(point)},
        )
        return {
            cid: (c["notes"], c["other_corner"]) for cid, c in m["system_cases"].items()
        }

    left_out = {"grid_corner": "maximum", "not_run": WHY}
    island = {"grid_corner": "maximum", "not_run": ISLANDED}
    assert notes(campus_at(), plain, flipped, cable) == {
        "sys_islanding": ([f"opening (1, 2, '1') {PATH}"], left_out),
        "flipped": ([f"opening (2, 1, '1') {PATH}"], left_out),
        "cable": ([PART], left_out),
    }
    text = (tmp_path / "p" / "README.md").read_text()
    assert f"**sys_islanding**: opening (1, 2, '1') {PATH}" in text
    assert "| `run_sys_islanding.py` | branch opening |" in text
    assert "| `run_cable.py` | islanding |" in text
    real = [dataclasses.replace(c, **REAL) for c in (plain, flipped)]
    assert notes(one, *real) == {"sys_islanding": ([], island), "flipped": ([], island)}


def test_an_opening_that_forms_no_island_runs_at_both_corners(tmp_path, direct):
    hc, case, lines, grid = direct
    both = [
        sys_case("islanding", case_id=c, grid_corner=c, **REAL)
        for c in ("minimum", "maximum")
    ]

    def write(point, cases):
        return PP.write_psse_pack(
            tmp_path / "p",
            hc,
            case,
            lines,
            grid,
            system_cases=cases,
            dispatch_points={"peak": at(point)},
        )["system_cases"]

    rows_ = write(campus_at(), both)
    assert [c["other_corner"] for c in rows_.values()] == [None, None]
    z = [c["grid"][0]["z1_pu"] for c in rows_.values()]
    assert z[0] != z[1]
    assert ISLANDED not in (tmp_path / "p" / "README.md").read_text()
    with pytest.raises(ContractError, match="minimum: other_corner_not_run: no case"):
        write(campus_at(), both[:1])
    # the other transformer is open already: a real islanding, one corner
    one = campus_at()
    one.net.trafo.loc[1, "in_service"] = False
    (row,) = write(one, both[:1]).values()
    assert row["other_corner"] == {"grid_corner": "maximum", "not_run": ISLANDED}
    with pytest.raises(ContractError, match="maximum: grid_corner: an islanding runs"):
        write(one, both)
    said = [dataclasses.replace(both[0], other_corner_not_run=WHY)]
    with pytest.raises(ContractError, match="minimum: other_corner_not_run: an island"):
        write(one, said)


def test_an_opening_that_cuts_off_a_part_runs_at_both_corners(tmp_path, direct):
    """BESS1 and PV1 stay on the grid at bus 2, so the grid's strength still matters."""
    hc, case, lines, grid = direct
    both = [
        sys_case("islanding", case_id=c, grid_corner=c, target=CABLE, **REAL)
        for c in ("minimum", "maximum")
    ]

    def write(point, cases):
        return PP.write_psse_pack(
            tmp_path / "p",
            hc,
            case,
            lines,
            grid,
            system_cases=cases,
            dispatch_points={"peak": at(point)},
        )["system_cases"]

    rows_ = write(campus_at(), both).values()
    assert [(c["notes"], c["other_corner"]) for c in rows_] == [([PART], None)] * 2
    text = (tmp_path / "p" / "README.md").read_text()
    assert "| `run_maximum.py` | islanding |" in text and ISLANDED not in text
    with pytest.raises(ContractError, match="minimum: other_corner_not_run: no case"):
        write(campus_at(), both[:1])
    # each of what can stay on the grid's side is enough for both corners
    bare = campus_at()
    bare.net.sgen.loc[bare.net.sgen["name"].isin(["BESS1", "PV1"]), "in_service"] = (
        False
    )
    (row,) = write(bare, both[:1]).values()
    assert row["other_corner"] == {"grid_corner": "maximum", "not_run": ISLANDED}
    assert row["notes"] == []
    pp.create_load(bare.net, bare.net.load["bus"].iloc[0], 0.0, name="OTHER")
    (row,) = write(bare, both[:1]).values()  # a load on the side that is cut off
    assert row["other_corner"]["not_run"] == ISLANDED
    mv1 = bare.net.trafo["lv_bus"].iloc[0]
    held = pp.create_load(bare.net, mv1, 1.0, name="HELD")
    assert [c["other_corner"] for c in write(bare, both).values()] == [None, None]
    bare.net.load.loc[held, "in_service"] = False
    with pytest.raises(ContractError, match="maximum: grid_corner: an islanding"):
        write(bare, both)


def test_an_opening_of_an_idle_site_with_another_path_is_no_islanding():
    """Nothing runs, so nothing is held; the site is on the grid all the same."""
    idle = campus_at()
    for table in (idle.net.load, idle.net.sgen, idle.net.gen):
        table["in_service"] = False
    c = sys_case("islanding")
    assert PP._opened(idle.net, c.target) == ([], [], [(1, 2, "2")])
    assert not PP._off_the_grid(c, idle.net)


def test_a_cases_notes_are_read_from_its_own_dispatch_point(tmp_path, direct):
    hc, case, lines, grid = direct
    one = campus_at()
    one.net.trafo.loc[1, "in_service"] = False
    m = PP.write_psse_pack(
        tmp_path / "p",
        hc,
        case,
        lines,
        grid,
        system_cases=[
            sys_case("islanding", case_id="two_paths"),
            sys_case("islanding", point="night", case_id="one_path", **REAL),
        ],
        dispatch_points={"peak": at(campus_at()), "night": at(one, "night")},
    )
    notes = {cid: c["notes"] for cid, c in m["system_cases"].items()}
    assert notes == {"two_paths": [f"opening (1, 2, '1') {PATH}"], "one_path": []}


def test_a_grid_source_out_of_service_supplies_no_bus():
    camp = campus_at()
    assert PP._opened(camp.net, TR1) == ([], [2, 3], [(1, 2, "2")])
    camp.net.trafo.loc[1, "in_service"] = False
    second = pp.create_ext_grid(camp.net, 1, name="GRID2")  # on MV1, behind TR1
    assert PP._opened(camp.net, TR1) == ([], [2, 3], [])  # a grid source on each side
    camp.net.ext_grid.loc[second, "in_service"] = False
    assert PP._opened(camp.net, TR1)[:2] == ([2, 3], [])


def _combined_cycle(**island):
    return spec(gen_island=genset() | {"prime_mover": "combined_cycle"} | island)


def test_a_trip_of_half_a_combined_cycle_unit_names_the_half_that_stays(tmp_path):
    steam = sys_case(case_id="steam", target=(3, "2"))
    _pack, m = _bundle_cases(tmp_path, _combined_cycle(), [sys_case(), steam])
    assert m["system_cases"]["sys_unit_trip"]["notes"] == [
        "GEN1 is one machine of a combined-cycle unit; its other machine GEN1_ST "
        "(bus 3, id '2') stays connected"
    ]
    assert (
        "its other machine GEN1 (bus 3, id '1')"
        in m["system_cases"]["steam"]["notes"][0]
    )


def test_a_trip_does_not_name_a_half_that_is_already_off():
    camp = CB._split_combined_cycle(build_campus(_combined_cycle()))
    for steam_on, n in ((True, 1), (False, 0)):
        camp.net.sgen.loc[camp.net.sgen["name"] == "GEN1_ST", "in_service"] = steam_on
        assert len(PP._case_notes(sys_case(), camp, {})) == n


def test_a_dispatch_point_with_its_own_dyr_record_is_refused(tmp_path):
    """
    Behind an isochronous gas turbine the steam turbine's TGOV1 limits are its
    hour's dispatch, so one .dyr cannot serve a second hour.
    """
    camp = build_campus(_combined_cycle(governor="isochronous"))

    def export(name, r):
        CB.export_campus_bundle(
            tmp_path / name,
            camp,
            rows(),
            "h18",
            system_cases=[sys_case("load_step")],
            dispatch_rows={"peak": hour_of(r)},
        )

    export("same", rows())
    export("off", night_rows())  # the unit is off there: its records act on nothing
    why = r"dispatch point peak: the TGOV1 record of machine \(3, '2'\) depends on the"
    with pytest.raises(ContractError, match=why):
        export("other", rows(gen=8.0))
    assert not (tmp_path / "other").exists()


# --- without the new arguments, and the read-back --------------------------------------------

#: sha256 of the plant pack's manifest.json, which holds every other file's, as
#: origin/master 7f170830 wrote it under ``_ieee_thevenin``, but for the DEGOV1
#: droop and K, since then on the machine's MBASE (engine check E3-06), and
#: the governor, since then a published one (E3-05). DC 47, issue 83: the manifest
#: lists the genset's ZX and the README explains it; the RAW is unchanged, since
#: this genset's X''d is 0.15 pu
MASTER_MANIFEST = {
    "gfm": "97a995846c9f9ac98250b3da7813adee25c7f70f0268be605e7fa08bf10cf06e",
    "gfl": "5caf39c25e4e2e82be579c51e9eb6e0e4f18f732874ea63bf85d9f1d4edd76e8",
}


def _ieee_thevenin(monkeypatch):
    """
    The grid source's R and X from IEEE 754 ``+ * /`` and ``sqrt`` alone, which
    round the same everywhere. ``atan``, ``cos``, ``sin`` and ``hypot`` (``abs``)
    may differ in the last bit between C libraries, and the scripts print every
    digit: Ubuntu 24.04 and 26.04 write a different ``Z0_PU``.
    """

    def rect(r, x_over_r):
        h = math.sqrt(1.0 + x_over_r * x_over_r)
        return complex(r / h, r * x_over_r / h)

    names = {**vars(math), "atan": lambda x_over_r: x_over_r}
    monkeypatch.setattr(TB, "math", SimpleNamespace(**names))
    monkeypatch.setattr(TB, "cmath", SimpleNamespace(rect=rect))
    monkeypatch.setattr(
        TB, "abs", lambda z: math.sqrt(z.real * z.real + z.imag * z.imag), raising=False
    )


@pytest.mark.parametrize("bess", sorted(MASTER_MANIFEST))
def test_a_pack_without_the_new_arguments_is_masters_byte_for_byte(
    tmp_path, bess, monkeypatch
):
    _ieee_thevenin(monkeypatch)
    s = _gfl_bess() if bess == "gfl" else None
    _hc, m, out = _write(tmp_path, s, plant=PLANT)
    data = (out / "manifest.json").read_bytes()
    assert hashlib.sha256(data).hexdigest() == MASTER_MANIFEST[bess]
    assert not {"system_cases", "dispatch_points", "chain_fingerprint"} & set(m)
    assert read_manifest(out) == m
    assert "system_case_results" not in judge_pack(out, _profile())["header"]


def _profile():
    from tests.gridspine.test_pack import PROFILE

    return PROFILE


@pytest.fixture
def fresh(exported, tmp_path):
    import shutil

    shutil.copytree(exported[1], tmp_path / "pack")
    return tmp_path / "pack"


@pytest.mark.parametrize(
    "data, why",
    [
        (b"[]", "is not an object"),
        (b"null", "is not an object"),
        (b"{", "does not parse"),
        (b"\xff", "is not UTF-8"),
        (b"[" * 200_000, "does not parse: it is nested too deep"),
        (b'{"a": ' + b"9" * 5000 + b"}", "does not parse: Exceeds the limit"),
    ],
)
def test_a_malformed_system_file_is_refused_by_name(fresh, data, why):
    (fresh / "system_cases.json").write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    _edit(fresh, lambda m: m["files"].update({"system_cases.json": sha}))
    with pytest.raises(ContractError, match=f"^system_cases.json {why}"):
        read_manifest(fresh)


def _edit(pack, change):
    m = json.loads((pack / "manifest.json").read_text())
    change(m)
    (pack / "manifest.json").write_text(json.dumps(m))


def test_a_pack_from_before_the_stage_was_cited_still_reads(fresh):
    """DC 47 wrote the fingerprint alone; a stage alone was never written, so it is refused."""
    path = fresh / "system_cases.json"
    written = json.loads(path.read_text())
    del written["chain_stage"]
    path.write_text(json.dumps(written))
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    _edit(
        fresh,
        lambda m: [m.pop("chain_stage"), m["files"].update({path.name: sha})],
    )
    assert read_manifest(fresh)["chain_fingerprint"] == CHAIN
    del written["chain_fingerprint"]
    path.write_text(json.dumps({**written, "chain_stage": "ram"}))
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    _edit(
        fresh,
        lambda m: [
            m.pop("chain_fingerprint"),
            m.update(chain_stage="ram"),
            m["files"].update({path.name: sha}),
        ],
    )
    with pytest.raises(ContractError, match="chain_stage without a chain_fingerprint"):
        read_manifest(fresh)


def test_the_read_back_accepts_the_pack_and_lists_its_system_results(fresh):
    assert read_manifest(fresh)["chain_fingerprint"] == CHAIN
    (fresh / "results").mkdir()
    for f in ("sys_unit_trip.csv", "sys_unit_trip.out", "stray.csv"):
        (fresh / "results" / f).write_text("x")
    header = judge_pack(fresh, _profile())["header"]
    assert header["extra_files"] == ["stray.csv"]
    assert header["system_case_results"] == ["sys_unit_trip.csv", "sys_unit_trip.out"]


@pytest.mark.parametrize("name", ["sys_load_playback.playback.csv", "dp_night.raw"])
def test_a_changed_or_missing_system_file_is_refused_by_name(fresh, name):
    with (fresh / name).open("a") as fh:
        fh.write("9.0,9.0\n")
    with pytest.raises(ContractError, match=f"{name}'s SHA-256 is not the manifest's"):
        read_manifest(fresh)
    (fresh / name).unlink()
    with pytest.raises(ContractError, match=f"{name} is listed .* but missing"):
        read_manifest(fresh)


def test_a_pack_without_the_system_file_is_refused(fresh):
    _edit(fresh, lambda m: m["files"].pop("system_cases.json"))
    with pytest.raises(ContractError, match="lists no system_cases.json"):
        read_manifest(fresh)


def _set(*path, to):
    def change(m):
        for k in path[:-1]:
            m = m[k]
        m[path[-1]] = to

    return change


PLAY = ("system_cases", "sys_load_playback")


@pytest.mark.parametrize(
    "change, why",
    [
        (_set(*PLAY, "playback", "sha256", to="0" * 64), "playback: the SHA-256 of"),
        (
            _set(*PLAY, "playback", "file", to="gone.csv"),
            "names 'gone.csv', which is not",
        ),
        (
            _set("system_cases", "sys_load_step", "playback", to={"file": "x.csv"}),
            "sys_load_step: playback names 'x.csv', which is not",
        ),
        (_set(*PLAY, "playback", to=None), "sys_load_playback: playback names None"),
        (_set(*PLAY, "raw", to="dp_peak.raw"), "runs on 'dp_peak.raw', not on the RAW"),
        (_set(*PLAY, "dispatch_point", to="noon"), "its dispatch point 'noon'"),
        (_set(*PLAY, "dispatch_point", to=["night"]), "its dispatch point"),
        (
            lambda m: m["system_cases"]["sys_load_playback"].update(
                raw="", dispatch_point="noon"
            ),
            "runs on '', not on the RAW",
        ),
        (
            lambda m: (
                m["system_cases"]["sys_load_playback"].pop("raw"),
                m["system_cases"]["sys_load_playback"].update(dispatch_point="noon"),
            ),
            "runs on None, not on the RAW",
        ),
        (_set(*PLAY, "outputs", to=None), "sys_load_playback is not a case entry"),
        (_set(*PLAY, to=[]), "sys_load_playback is not a case entry"),
        (
            _set("dispatch_points", "night", "sha256", to="0" * 64),
            "dispatch point night: the SHA-256 of dp_night.raw",
        ),
        (_set("dispatch_points", "night", to=7), "dispatch point night names None"),
        (
            _set("dispatch_points", "night", "raw", to=["x"]),
            "dispatch point night names",
        ),
        (
            _set("dispatch_points", to=None),
            "needs a system_cases and a dispatch_points",
        ),
        (_set("system_cases", to=[]), "needs a system_cases and a dispatch_points"),
        # a row no other file binds is system_cases.json's
        (_set(*PLAY, "target", to=[2, "1"]), "system_cases differs from system_cases"),
        (_set(*PLAY, "t_event_s", to=2.0), "system_cases differs from system_cases"),
        (
            _set("dispatch_points", "night", "not_held", to=[]),
            "dispatch_points differs from system_cases.json",
        ),
        (lambda m: m.pop("system_cases"), "needs a system_cases and a dispatch_points"),
        (
            lambda m: [m.pop(k) for k in ("system_cases", "dispatch_points")],
            "needs a system_cases and a dispatch_points",
        ),
        (
            lambda m: [m.pop("system_cases"), m["files"].pop("system_cases.json")],
            "needs a system_cases and a dispatch_points",
        ),
        (
            lambda m: [m.pop("dispatch_points"), m["files"].pop("system_cases.json")],
            "needs a system_cases and a dispatch_points",
        ),
        (
            lambda m: m["files"].pop("run_sys_unit_trip.py"),
            "lists no run_sys_unit_trip.py, system case sys_unit_trip's script",
        ),
        (_set("chain_fingerprint", to="0" * 64), "chain_fingerprint differs from"),
        (lambda m: m.pop("chain_fingerprint"), "chain_fingerprint differs from"),
        (_set("chain_fingerprint", to=CHAIN + "0"), "is not 64 lower-case hex"),
        (_set("chain_fingerprint", to="junk"), "chain_fingerprint 'junk' is not 64"),
        (_set("chain_fingerprint", to=None), "chain_fingerprint None is not 64"),
        (_set("chain_stage", to="dispatch"), "chain_stage differs from"),
        (lambda m: m.pop("chain_stage"), "chain_stage differs from"),
        (_set("chain_stage", to="Planning "), "chain_stage 'Planning ' is not a stage"),
    ],
)
def test_a_changed_manifest_entry_is_refused_by_name(fresh, change, why):
    _edit(fresh, change)
    with pytest.raises(ContractError, match=why):
        read_manifest(fresh)
