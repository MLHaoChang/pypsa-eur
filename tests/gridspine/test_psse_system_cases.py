# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 47 PR1: PSS/E system-event cases, their scripts and channels."""

import ast
import dataclasses
import math
import sys

import pytest

from gridspine.handoff import psse_system_cases as sc
from gridspine.handoff.psse_system_cases import (
    MAX_PLAYBACK_SAMPLES,
    MAX_REASON,
    MIN_PLAYBACK_DT_S,
    PLAYBACK_HEADER,
    QUANTITIES,
    SYSTEM_CHANNEL_CALLS,
    SYSTEM_EVENT_CALLS,
    SYSTEM_KIND_PARAMS,
    DispatchPoint,
    Genset,
    GridMachine,
    PlaybackSource,
    RawIds,
    SysChannel,
    SystemCase,
    case_grids,
    check_targets,
    grid_source,
    playback_csv,
    whole_gensets,
    write_system_scripts,
)
from gridspine.handoff.psspy_scripts import check_script
from gridspine.schema.contracts import ContractError

DYR = "pack.dyr"
ANG = SysChannel("angle_deg", 101, "1")
SPD = SysChannel("speed_pu", 101, "1")
PEL = SysChannel("pelec_pu", 101, "1")
PMC = SysChannel("pmech_pu", 101, "1")
EFD = SysChannel("efd_pu", 101, "1")
BP = SysChannel("bess_p_pu", 301, "B1")
BQ = SysChannel("bess_q_pu", 301, "B1")
FB = SysChannel("fdev_pu", 201)
ALL = (ANG, SPD, PEL, PMC, EFD, BP, BQ, FB)


def grid_machine(bus=1, mid="G", kv=33.0, **data):
    data = {
        "s_sc_min_mva": 500.0,
        "rx_min": 0.3,
        "s_sc_max_mva": 1000.0,
        "rx_max": 0.1,
    } | data
    return GridMachine("dp x", bus, mid, 250.0, kv, data)


GRID = grid_machine()
IDS = RawIds(
    buses=frozenset({1, 101, 201, 301}),
    machines=frozenset({(101, "1")}),
    bess=frozenset({(301, "B1")}),
    loads=frozenset({(201, "1")}),
    branches=frozenset({(1, 201, "1"), (201, 301, "2")}),
    off=frozenset(),
    bus_kv={1: 110.0, 101: 11.0, 201: 33.0, 301: 33.0},
    load_mw={(201, "1"): 10.0},
    grids=(GRID,),
    load_units={(201, "1"): "DC"},
)
SERIES = ((0.0, 1.5), (0.02, 2.0), (0.04, -1.0))
SOURCE = PlaybackSource(
    "hires_window", "12" * 32, "34" * 32, 2030, 18, 0.0, 3600.0, "DC", 10.0
)


def case(kind="unit_trip", /, **kw):
    base = {
        "unit_trip": dict(target=(101, "1")),
        "bess_trip": dict(target=(301, "B1")),
        "load_step": dict(target=(201, "1"), params={"step_mw": -2.5}),
        "load_playback": dict(target=(201, "1"), playback=SERIES, source=SOURCE),
        "islanding": dict(target=(1, 201, "1")),
        "bus_fault": dict(
            target=(201,),
            params={"duration_s": 0.12, "base_kv": 33.0},
            clear_branch=(201, 301, "2"),
        ),
    }[kind]
    kw = dict(kw)
    args = dict(
        case_id=kw.pop("case_id", kind),
        kind=kw.pop("kind", kind),
        dispatch_point="dp_peak",
        raw="dp_peak.raw",
        t_event_s=1.0,
        t_end_s=5.0,
        channels=ALL,
        grid_corner="minimum",
    )
    args.update(base)
    args.update(kw)
    return SystemCase(**args)


# --- fake PSS/E: logs every call with the simulation time it happened at -----------------


class FakePsspy:
    def __init__(self, delt=0.01, macdat=(0, 250.0)):
        self.t, self.log, self.delt, self.channels = 0.0, [], delt, []
        self._mbase = macdat

    def macdat(self, bus, mid, name):
        self.log.append(("macdat", self.t, bus, mid, name))
        return self._mbase

    def run(self, _opt, t, *_a):
        self.t = t
        self.log.append(("run", t))

    def solved(self):
        return 0

    def dsrval(self, name):
        assert name == "DELT"
        return 0, self.delt

    def getdefaultint(self):
        return -1

    def getdefaultreal(self):
        return -9.9e9

    def machine_array_channel(self, status, mid, ident):
        self.channels.append(ident)
        self.log.append(("machine_array_channel", tuple(status), mid, ident))

    def bus_frequency_channel(self, status, ident):
        self.channels.append(ident)
        self.log.append(("bus_frequency_channel", tuple(status), ident))

    def __getattr__(self, name):
        def call(*args):
            self.log.append((name, self.t, *args))
            return 0

        return call


class FakeDyntools:
    def __init__(self, psspy):
        self.psspy = psspy

    def CHNF(self, _out):
        names = self.psspy.channels

        class C:
            def get_data(self):
                idents = {"time": "time", **{k + 1: n for k, n in enumerate(names)}}
                values = {
                    "time": [0.0, 1.0],
                    # each channel its own values, so a column under the wrong header shows
                    **{k + 1: [k + 0.5, k + 0.25] for k in range(len(names))},
                }
                return "title", idents, values

        return C()


def run_script(pack, cid, monkeypatch, delt=0.01, macdat=(0, 250.0)):
    fake = FakePsspy(delt, macdat)
    monkeypatch.setitem(sys.modules, "psspy", fake)
    monkeypatch.setitem(sys.modules, "dyntools", FakeDyntools(fake))
    path = pack / f"run_{cid}.py"
    code = compile(path.read_text(), str(path), "exec")
    exec(code, {"__file__": str(path), "__name__": "__main__"})
    return fake


def written(tmp_path, *cases, ids=None):
    ids = {"dp_peak.raw": IDS} if ids is None else ids
    return write_system_scripts(cases, tmp_path, dyr=DYR, ids=ids)


# --- every kind: a script that compiles, passes check_script and runs its event at T_EVENT ---


@pytest.mark.parametrize("kind", sorted(SYSTEM_KIND_PARAMS))
def test_every_kind_writes_a_checked_script(tmp_path, kind):
    c = case(kind)
    files = written(tmp_path, c, ids={"dp_peak.raw": IDS})[kind]
    text = (tmp_path / files[0]).read_text()
    ast.parse(text)
    inputs = {c.playback_file} if c.playback_file else set()
    check_script(
        text,
        {"dp_peak.raw", DYR, f"results/{kind}.out", f"results/{kind}.csv"},
        [ch.name for ch in ALL],
        inputs,
    )
    assert "dispatch point dp_peak" in text
    assert "RAW = os.path.join(HERE, 'dp_peak.raw')" in text


def test_kind_tables_agree():
    assert set(SYSTEM_EVENT_CALLS) == set(SYSTEM_KIND_PARAMS) == set(sc._TARGET)
    assert set(SYSTEM_CHANNEL_CALLS) == set(QUANTITIES)


def _event_stop(log):
    """The calls between the run to T_EVENT and the next run."""
    i = log.index(("run", 1.0))
    j = next(k for k in range(i + 1, len(log)) if log[k][0] == "run")
    return [
        e for e in log[i + 1 : j] if e[0] not in ("getdefaultint", "getdefaultreal")
    ], log[j:]


@pytest.mark.parametrize(
    "kind, call",
    [
        ("unit_trip", ("dist_machine_trip", 1.0, 101, "1")),
        ("bess_trip", ("dist_machine_trip", 1.0, 301, "B1")),
        ("islanding", ("dist_branch_trip", 1.0, 1, 201, "1")),
    ],
)
def test_trips_happen_at_exactly_t_event(tmp_path, monkeypatch, kind, call):
    written(tmp_path, case(kind))
    fake = run_script(tmp_path, kind, monkeypatch)
    at, rest = _event_stop(fake.log)
    assert at == [call]
    assert rest == [("run", 5.0)] + rest[1:]


def test_a_load_step_sets_pl_to_the_signed_step(tmp_path, monkeypatch):
    written(tmp_path, case("load_step"))
    fake = run_script(tmp_path, "load_step", monkeypatch)
    at, _ = _event_stop(fake.log)
    assert at == [("load_chng_5", 1.0, 201, "1", [-1] * 6, [-2.5] + [-9.9e9] * 7)]


def test_conl_split_is_the_batterys_and_stated(tmp_path, monkeypatch):
    written(tmp_path, case("load_step"))
    text = (tmp_path / "run_load_step.py").read_text()
    assert "conl split [PI, PY, QI, QY] = [100.0, 0.0, 0.0, 100.0] %" in text
    fake = run_script(tmp_path, "load_step", monkeypatch)
    conl = [e for e in fake.log if e[0] == "conl"]
    assert [e[4] for e in conl] == [1, 2, 3]
    assert all(e[6] == [100.0, 0.0, 0.0, 100.0] for e in conl)


def test_a_bus_fault_clears_at_exactly_t_event_plus_duration(tmp_path, monkeypatch):
    written(tmp_path, case("bus_fault"))
    fake = run_script(tmp_path, "bus_fault", monkeypatch)
    at, rest = _event_stop(fake.log)
    assert at == [("dist_bus_fault", 1.0, 201, 1, 33.0, [0.0, -2.0e11])]
    assert rest[0] == ("run", 1.0 + 0.12)
    assert rest[1:4] == [
        ("dist_clear_fault", 1.12, 1),
        ("dist_branch_trip", 1.12, 201, 301, "2"),
        ("run", 5.0),
    ]


def test_a_bus_fault_without_clear_branch_trips_nothing(tmp_path, monkeypatch):
    written(tmp_path, case("bus_fault", clear_branch=None))
    fake = run_script(tmp_path, "bus_fault", monkeypatch)
    assert not [e for e in fake.log if e[0] == "dist_branch_trip"]


def test_the_solve_precedes_dynamics_and_a_failed_solve_stops(tmp_path, monkeypatch):
    written(tmp_path, case())
    fake = run_script(tmp_path, "unit_trip", monkeypatch)
    names = [e[0] for e in fake.log]
    assert names.index("fnsl") < names.index("cong") < names.index("strt")

    class Unsolved(FakePsspy):
        def solved(self):
            return 1

    monkeypatch.setitem(sys.modules, "psspy", Unsolved())
    path = tmp_path / "run_unit_trip.py"
    with pytest.raises(SystemExit, match="power flow did not converge"):
        exec(compile(path.read_text(), str(path), "exec"), {"__file__": str(path)})


# --- playback: zero-order hold over the pack CSV --------------------------------------------


def test_playback_is_a_zero_order_hold_with_stops_at_each_sample(tmp_path, monkeypatch):
    out = written(tmp_path, case("load_playback"))
    assert out["load_playback"] == [
        "run_load_playback.py",
        "load_playback.playback.csv",
    ]
    fake = run_script(tmp_path, "load_playback", monkeypatch)
    i = fake.log.index(("run", 1.0))
    ev = [e for e in fake.log[i + 1 :] if e[0] in ("run", "load_chng_5")]
    pl = lambda v: ("load_chng_5", None, 201, "1", [-1] * 6, [v] + [-9.9e9] * 7)  # noqa: E731
    got = [(e[0], None, *e[2:]) if e[0] == "load_chng_5" else e for e in ev]
    assert got == [
        pl(1.5),
        ("run", 1.0 + 0.02),
        pl(2.0),
        ("run", 1.0 + 0.04),
        pl(-1.0),
        ("run", 5.0),
    ]
    # each PL is set at the stop it holds from
    sets = [e for e in fake.log if e[0] == "load_chng_5"]
    assert [e[1] for e in sets] == [1.0, 1.02, 1.04]


def test_the_playback_csv_holds_the_series_exactly(tmp_path):
    written(tmp_path, case("load_playback"))
    text = (tmp_path / "load_playback.playback.csv").read_text()
    assert text == f"{PLAYBACK_HEADER}\n0.0,1.5\n0.02,2.0\n0.04,-1.0\n"
    assert text == playback_csv(case("load_playback"))


def test_playback_closer_than_delt_stops_the_script(tmp_path, monkeypatch):
    written(tmp_path, case("load_playback"))
    with pytest.raises(SystemExit, match="closer than the time step"):
        run_script(tmp_path, "load_playback", monkeypatch, delt=0.025)
    # exactly one step apart runs
    run_script(tmp_path, "load_playback", monkeypatch, delt=0.02)


@pytest.mark.parametrize(
    "text, why",
    [
        ("t,d\n0.0,1.5\n0.02,2.0\n0.04,-1.0\n", "header"),
        (f"{PLAYBACK_HEADER}\n0.0,1.5\n0.02,2.0\n", "rows"),
        (f"{PLAYBACK_HEADER}\n0.0,1.5\n0.02,2.0\n0.04,-1.0\n0.06,0.0\n", "rows"),
        (f"{PLAYBACK_HEADER}\n0.0,1.5\n0.02,2.0,3\n0.04,-1.0\n", "rows"),
    ],
)
def test_a_playback_csv_that_differs_from_the_pack_stops_the_script(
    tmp_path, monkeypatch, text, why
):
    written(tmp_path, case("load_playback"))
    (tmp_path / "load_playback.playback.csv").write_text(text)
    with pytest.raises(SystemExit, match=why):
        run_script(tmp_path, "load_playback", monkeypatch)


def test_the_playback_file_is_read_before_the_run_starts(tmp_path, monkeypatch):
    written(tmp_path, case("load_playback"))
    (tmp_path / "load_playback.playback.csv").write_text("bad\n")
    fake = FakePsspy()
    monkeypatch.setitem(sys.modules, "psspy", fake)
    monkeypatch.setitem(sys.modules, "dyntools", FakeDyntools(fake))
    path = tmp_path / "run_load_playback.py"
    with pytest.raises(SystemExit, match="header differs"):
        exec(compile(path.read_text(), str(path), "exec"), {"__file__": str(path)})
    assert not [e for e in fake.log if e[0] == "run"]


# --- channels: codes, units, CSV -------------------------------------------------------------


def test_channel_calls_and_codes(tmp_path, monkeypatch):
    written(tmp_path, case())
    fake = run_script(tmp_path, "unit_trip", monkeypatch)
    rec = [e for e in fake.log if e[0].endswith("_channel")]
    assert rec == [
        ("machine_array_channel", (-1, 1, 101), "1", "angle_deg__101_1"),
        ("machine_array_channel", (-1, 7, 101), "1", "speed_pu__101_1"),
        ("machine_array_channel", (-1, 2, 101), "1", "pelec_pu__101_1"),
        ("machine_array_channel", (-1, 6, 101), "1", "pmech_pu__101_1"),
        ("machine_array_channel", (-1, 5, 101), "1", "efd_pu__101_1"),
        ("machine_array_channel", (-1, 2, 301), "B1", "bess_p_pu__301_B1"),
        ("machine_array_channel", (-1, 3, 301), "B1", "bess_q_pu__301_B1"),
        ("bus_frequency_channel", (-1, 201), "fdev_pu__201"),
    ]


def test_powers_are_pu_with_the_base_unverified():
    # D1: no MW column until a public PSS/E document cites the base
    for q in ("pelec_pu", "pmech_pu", "bess_p_pu", "bess_q_pu"):
        assert QUANTITIES[q].unit == "pu"
        assert "base unverified" in QUANTITIES[q].meaning
        assert "unverified" in SYSTEM_CHANNEL_CALLS[q][1]
    assert all(not q.endswith("_mw") for q in QUANTITIES)


def test_the_csv_is_written_as_recorded_with_units(tmp_path, monkeypatch):
    written(tmp_path, case())
    run_script(tmp_path, "unit_trip", monkeypatch)
    rows = (tmp_path / "results" / "unit_trip.csv").read_text().splitlines()
    assert rows[0] == ",".join(["time [s]", *(f"{c.name} [{c.unit}]" for c in ALL)])
    assert rows[0].startswith("time [s],angle_deg__101_1 [deg],speed_pu__101_1 [pu]")
    # recorded in channel order 0..7, so channel k reads k + 0.5 then k + 0.25
    assert rows[1:] == [
        "0.0,0.5,1.5,2.5,3.5,4.5,5.5,6.5,7.5",
        "1.0,0.25,1.25,2.25,3.25,4.25,5.25,6.25,7.25",
    ]


# --- D8: SystemCase refuses up front, naming case and field ----------------------------------


@pytest.mark.parametrize(
    "kind, kw, why",
    [
        ("unit_trip", dict(kind="gen_trip"), "kind: unknown"),
        (
            "load_step",
            dict(params={"step_mw": 1.0, "extra": 1.0}),
            r"params: kind load_step takes no \['extra'\]",
        ),
        ("load_step", dict(params={}), "params: kind load_step needs"),
        ("load_step", dict(params={"step_mw": True}), "params.step_mw: True"),
        ("load_step", dict(params={"step_mw": float("nan")}), "params.step_mw: nan"),
        ("load_step", dict(params={"step_mw": math.inf}), "params.step_mw: inf"),
        ("load_step", dict(params={"step_mw": 0.0}), "step_mw: must be nonzero"),
        ("unit_trip", dict(t_event_s=0.0), "t_event_s: 0.0 must be > 0"),
        ("unit_trip", dict(t_event_s=-1.0), "t_event_s: -1.0 must be > 0"),
        ("unit_trip", dict(t_event_s=5.0), "t_event_s: 5.0 is not before"),
        ("unit_trip", dict(t_event_s=True), "t_event_s: True"),
        ("unit_trip", dict(t_end_s=float("nan")), "t_end_s: nan"),
        ("unit_trip", dict(channels=()), "channels: names no output channels"),
        ("unit_trip", dict(channels=(ANG, ANG)), "channels: repeats"),
        (
            "unit_trip",
            dict(channels=(SysChannel("volt_pu", 1, "1"),)),
            "unknown quantity",
        ),
        ("unit_trip", dict(channels=(SysChannel("fdev_pu", 201, "1"),)), "bus channel"),
        ("unit_trip", dict(channels=(SysChannel("speed_pu", 201),)), r"channels\[0\]"),
        ("unit_trip", dict(channels=("angle_deg",)), "not a SysChannel"),
        ("unit_trip", dict(target=(101,)), "target"),
        ("unit_trip", dict(target=(101, True)), "target"),
        ("unit_trip", dict(target=(True, "1")), "target"),
        ("islanding", dict(target=(1, 1, "1")), "target"),
        ("islanding", dict(target=(1, 201, 1)), "target"),
        ("bus_fault", dict(target=(0,)), "target"),
        (
            "bus_fault",
            dict(params={"duration_s": 0.0, "base_kv": 33.0}),
            "duration_s: 0.0 is below 0.001 s",
        ),
        (
            "bus_fault",
            dict(params={"duration_s": 0.000999, "base_kv": 33.0}),
            "duration_s: 0.000999 is below 0.001 s",
        ),
        (
            "bus_fault",
            dict(params={"duration_s": 1e-17, "base_kv": 33.0}),
            "duration_s: 1e-17 is below 0.001 s",
        ),
        ("unit_trip", dict(kind=["unit_trip"]), r"kind: unknown \['unit_trip'\]"),
        (
            "unit_trip",
            dict(channels=(SysChannel(["speed_pu"], 101, "1"),)),
            r"channels\[0\]: unknown quantity \['speed_pu'\]",
        ),
        (
            "load_step",
            dict(params={"step_mw": 1.0, 5: 1.0, "x": 1.0}),
            r"params: kind load_step takes no \[5, 'x'\]",
        ),
        (
            "bus_fault",
            dict(params={"duration_s": 4.0, "base_kv": 33.0}),
            "clears at 5.0 s, not before",
        ),
        (
            "bus_fault",
            dict(params={"duration_s": 0.1, "base_kv": 0.0}),
            "base_kv: 0.0 must be > 0",
        ),
        ("bus_fault", dict(clear_branch=(201, "2")), "clear_branch"),
        (
            "unit_trip",
            dict(clear_branch=(201, 301, "2")),
            "clear_branch: kind unit_trip",
        ),
        ("unit_trip", dict(playback=SERIES), "playback: kind unit_trip"),
        ("load_playback", dict(playback=()), "non-empty series"),
        (
            "load_playback",
            dict(playback=((0.0, 1.0), (0.0005, 1.0))),
            r"playback\[1\]: spacing",
        ),
        (
            "load_playback",
            dict(playback=((0.0, 1.0), (-0.1, 1.0))),
            r"playback\[1\]: spacing",
        ),
        (
            "load_playback",
            dict(playback=((0.1, 1.0),)),
            r"playback\[0\]: t_rel_s=0.1 must be 0",
        ),
        ("load_playback", dict(playback=((0.0, math.nan),)), r"playback\[0\]"),
        (
            "load_playback",
            dict(playback=((0.0, 1.0), (math.inf, 1.0))),
            r"playback\[1\]",
        ),
        ("load_playback", dict(playback=((0.0, 1.0, 2.0),)), r"playback\[0\]"),
        (
            "load_playback",
            dict(playback=((0.0, 1.0), (4.0, 1.0))),
            r"playback\[1\]: last sample at 5.0",
        ),
        ("unit_trip", dict(dispatch_point="Peak Hour"), "dispatch_point"),
        ("unit_trip", dict(raw="../dp.raw"), "not pack-local"),
        ("unit_trip", dict(raw="/abs/dp.raw"), "absolute"),
        ("unit_trip", dict(case_id="Bad Id"), "not a lower-case id"),
        ("unit_trip", dict(case_id=5), "not a lower-case id"),
        ("unit_trip", dict(dispatch_point=5), "dispatch_point: 5"),
        ("load_step", dict(params={"step_mw": "1.0"}), "params.step_mw: '1.0'"),
        ("load_step", dict(params={"step_mw": 10**400}), "params.step_mw: 1000"),
        ("unit_trip", dict(t_end_s=10**400), "t_end_s: 1000"),
        ("load_step", dict(params=[("step_mw", 1.0)]), "params: must be a mapping"),
        ("unit_trip", dict(target=None), "target: None"),
        ("unit_trip", dict(target=("101", "1")), "target"),
        ("unit_trip", dict(target=(101, "ABC")), "target"),
        ("bus_fault", dict(target=None), "target: None"),
        ("bus_fault", dict(target=(201, 1)), "target"),
        ("islanding", dict(target=None), "target: None"),
        ("islanding", dict(target=(1, 201, "1", "x")), "target"),
        ("islanding", dict(target=("1", 201, "1")), "target"),
        ("islanding", dict(target=(1, "201", "1")), "target"),
        ("islanding", dict(target=(1, 201, "ABC")), "target"),
        ("unit_trip", dict(channels=5), "channels: names no output channels"),
        ("load_playback", dict(playback=5), "non-empty series"),
        (
            "load_playback",
            dict(playback=("ab",)),
            r"playback\[0\]: 'ab' is not a \(t_rel_s, delta_mw\) pair",
        ),
        (
            "load_playback",
            dict(playback=((0.0, 1.0), (math.nan, 1.0))),
            r"playback\[1\]: \(nan, 1.0\) is not two finite",
        ),
        (
            "load_playback",
            dict(playback=((0.0, 1.0), (0.1, 10**400))),
            r"playback\[1\]: .* is not two finite",
        ),
    ],
)
def test_refusals_name_case_and_field(kind, kw, why):
    with pytest.raises(ContractError, match=why) as e:
        case(kind, **kw)
    # D8: every refusal names its case (the id refusals name the bad id itself)
    head = "system case id " if "case_id" in kw else f"system case {kind}: "
    assert str(e.value).startswith(head)


def test_the_sample_cap_refuses_a_long_series_promptly():
    n = MAX_PLAYBACK_SAMPLES + 1
    rows = tuple((k * MIN_PLAYBACK_DT_S, 0.0) for k in range(n))
    with pytest.raises(ContractError, match=f"{n} samples, more than"):
        case("load_playback", playback=rows, t_end_s=100.0)
    ok = rows[:-1]
    assert len(case("load_playback", playback=ok, t_end_s=100.0).playback) == n - 1


def test_spacing_exactly_at_the_minimum_is_accepted():
    c = case("load_playback", playback=((0.0, 1.0), (MIN_PLAYBACK_DT_S, 2.0)))
    assert c.playback == ((0.0, 1.0), (MIN_PLAYBACK_DT_S, 2.0))


# --- D2: targets bound to the RAW's own numbering --------------------------------------------


@pytest.mark.parametrize(
    "kind, kw, why",
    [
        (
            "unit_trip",
            dict(target=(101, "2")),
            r"target: machine \(101, '2'\) is not in RAW",
        ),
        ("unit_trip", dict(target=(301, "B1")), "target: machine"),
        ("bess_trip", dict(target=(101, "1")), "target: bess"),
        ("load_step", dict(target=(201, "9")), "target: load"),
        ("islanding", dict(target=(1, 201, "2")), "target: branch"),
        ("islanding", dict(target=(1, 301, "1")), "target: branch"),
        ("bus_fault", dict(target=(999,)), "target: bus"),
        ("bus_fault", dict(clear_branch=(201, 301, "1")), "clear_branch: branch"),
        (
            "unit_trip",
            dict(channels=(SysChannel("speed_pu", 301, "B1"),)),
            "speed_pu__301_B1: machine",
        ),
        (
            "unit_trip",
            dict(channels=(SysChannel("speed_pu", 201, "1"),)),
            "speed_pu__201_1: machine",
        ),
        (
            "unit_trip",
            dict(channels=(SysChannel("bess_p_pu", 101, "1"),)),
            "bess_p_pu__101_1: bess",
        ),
        ("unit_trip", dict(channels=(SysChannel("fdev_pu", 7),)), "fdev_pu__7: bus"),
    ],
)
def test_check_targets_refuses_what_the_raw_does_not_hold(kind, kw, why):
    with pytest.raises(ContractError, match=why):
        check_targets(case(kind, **kw), IDS)


def test_a_branch_is_found_in_either_orientation():
    check_targets(case("islanding", target=(201, 1, "1")), IDS)


def test_writing_checks_every_case_before_writing_any(tmp_path):
    good, bad = case(), case("bess_trip", target=(301, "B9"))
    with pytest.raises(ContractError, match="target: bess"):
        written(tmp_path / "p", good, bad, ids={"dp_peak.raw": IDS})
    assert not (tmp_path / "p").exists()
    with pytest.raises(ContractError, match="has no RawIds"):
        written(tmp_path / "p", good, ids={"other.raw": IDS})


def test_write_refuses_repeats_and_empties(tmp_path):
    with pytest.raises(ContractError, match="repeats"):
        written(tmp_path, case(), case())
    with pytest.raises(ContractError, match="no system cases"):
        written(tmp_path)
    with pytest.raises(ContractError, match="not a SystemCase"):
        written(tmp_path, "unit_trip")
    with pytest.raises(ContractError, match="not pack-local"):
        write_system_scripts([case()], tmp_path, dyr="a/pack.dyr", ids={})
    with pytest.raises(ContractError, match="ids must map"):
        write_system_scripts([case()], tmp_path, dyr=DYR, ids=None)
    with pytest.raises(ContractError, match="has no RawIds"):
        written(tmp_path, case(), ids={"dp_peak.raw": "not ids"})
    # a generator of cases is taken whole
    assert list(
        write_system_scripts(
            (c for c in [case()]), tmp_path, dyr=DYR, ids={"dp_peak.raw": IDS}
        )
    ) == ["unit_trip"]


# --- D6: the one read check_script allows ----------------------------------------------------

_HEAD = (
    "import os\nimport psspy\nHERE = os.path.dirname(os.path.abspath(__file__))\n"
    "psspy.fnsl([0])\nif psspy.solved() != 0:\n    raise SystemExit('x')\npsspy.cong(0)\n"
)
_IN = "c.playback.csv"


def _check(body, inputs=(_IN,), allowed=("results/c.csv",)):
    return check_script(_HEAD + body, set(allowed), (), inputs)


def test_a_with_read_of_a_declared_input_passes():
    files = _check(
        f"with open(os.path.join(HERE, {_IN!r}), 'r') as fh:\n    fh.read()\n"
    )
    assert _IN in files


@pytest.mark.parametrize(
    "body, inputs, why",
    [
        (
            f"with open(os.path.join(HERE, {_IN!r}), 'w') as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
        (
            f"with open(os.path.join(HERE, {_IN!r}), 'a') as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
        (
            f"with open(os.path.join(HERE, {_IN!r}), 'r+') as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
        (
            f"with open(os.path.join(HERE, {_IN!r}), 'rb') as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
        (
            f"with open(os.path.join(HERE, {_IN!r})) as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
        (
            f"with open(os.path.join(HERE, {_IN!r}), mode='r') as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
        (
            "with open(os.path.join(HERE, 'other.csv'), 'r') as fh:\n    pass\n",
            (_IN,),
            "other.csv",
        ),
        (
            f"with open(os.path.join(HERE, {_IN!r}), 'r') as fh:\n    pass\n",
            (),
            "c.playback.csv",
        ),
        (
            f"N = {_IN!r}\nwith open(os.path.join(HERE, N), 'r') as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
        (
            f"with open(os.path.join('.', {_IN!r}), 'r') as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
        (f"with open({_IN!r}, 'r') as fh:\n    pass\n", (_IN,), "call to open"),
        (f"fh = open(os.path.join(HERE, {_IN!r}), 'r')\n", (_IN,), "call to open"),
        (
            f"with open(os.path.join(HERE, {_IN!r}, 'x'), 'r') as fh:\n    pass\n",
            (_IN,),
            "call to open",
        ),
    ],
)
def test_every_other_read_is_refused(body, inputs, why):
    with pytest.raises(ContractError, match=why):
        _check(body, inputs)


@pytest.mark.parametrize(
    "name, why",
    [
        ("../c.csv", "not pack-local"),
        ("/tmp/c.csv", "absolute"),
        ("", "not a file name"),
    ],
)
def test_inputs_must_be_pack_local(name, why):
    with pytest.raises(ContractError, match=why):
        _check("", (name,))


def test_an_input_is_never_writable_even_if_also_allowed():
    body = f"with open(os.path.join(HERE, {_IN!r}), 'w') as fh:\n    pass\n"
    _check(body, (), allowed=(_IN,))  # an output: writable as before
    with pytest.raises(ContractError, match="call to open"):
        _check(body, (_IN,), allowed=(_IN,))


def test_the_delt_guard_stops_a_playback_script(tmp_path, monkeypatch):
    written(tmp_path, case("load_playback"))

    class NoDelt(FakePsspy):
        def dsrval(self, name):
            return 1, 0.01

    for fake in (NoDelt(), FakePsspy(delt=0.0)):
        monkeypatch.setitem(sys.modules, "psspy", fake)
        monkeypatch.setitem(sys.modules, "dyntools", FakeDyntools(fake))
        path = tmp_path / "run_load_playback.py"
        with pytest.raises(SystemExit, match="time step DELT not read"):
            exec(compile(path.read_text(), str(path), "exec"), {"__file__": str(path)})
        assert not [e for e in fake.log if e[0] == "run"]


def test_the_conl_split_is_the_batterys_literal():
    from gridspine.handoff import psspy_scripts

    src = open(psspy_scripts.__file__).read()
    assert f"psspy.conl(0, 1, k, [0, 0], {list(sc.CONL_SPLIT)!r})" in src


def test_the_docstring_names_the_parameters(tmp_path):
    written(tmp_path, case(), case("load_step"))
    assert "parameters: none." in (tmp_path / "run_unit_trip.py").read_text()
    assert "parameters: step_mw=-2.5." in (tmp_path / "run_load_step.py").read_text()


def test_channel_call_rows():
    assert SYSTEM_CHANNEL_CALLS["fdev_pu"] == (
        "bus_frequency_channel",
        QUANTITIES["fdev_pu"].meaning,
    )
    assert SYSTEM_CHANNEL_CALLS["angle_deg"] == (
        "machine_array_channel",
        "code 1 (rotor angle); code unverified",
    )
    assert all(
        v[0] == "machine_array_channel"
        for k, v in SYSTEM_CHANNEL_CALLS.items()
        if k != "fdev_pu"
    )


def test_a_failing_case_leaves_no_file(tmp_path, monkeypatch):
    # every script is built and checked before any is written
    real = sc.check_script
    calls = []

    def second_fails(text, *a):
        calls.append(1)
        if len(calls) == 2:
            raise ContractError("psspy script: boom")
        return real(text, *a)

    monkeypatch.setattr(sc, "check_script", second_fails)
    with pytest.raises(ContractError, match="boom"):
        written(tmp_path / "p", case(), case("bess_trip"))
    assert not (tmp_path / "p").exists()


@pytest.mark.parametrize(
    "body, why",
    [
        (
            f"with open(os.path.join(HERE, {_IN!r}), 'r', encoding='utf-8') as fh:\n    pass\n",
            "call to open",
        ),
        (
            f"with open(os.path.join(HERE, {_IN!r}, x=1), 'r') as fh:\n    pass\n",
            "call to open",
        ),
        (
            f"THERE = HERE\nwith open(os.path.join(THERE, {_IN!r}), 'r') as fh:\n    pass\n",
            "call to open",
        ),
        (
            "with open(os.path.join(HERE, 'data'), 'r') as fh:\n    pass\n",
            "call to open",
        ),
        (
            f"M = 'r'\nwith open(os.path.join(HERE, {_IN!r}), M) as fh:\n    pass\n",
            "call to open",
        ),
        (
            f"with open(os.path.relpath(HERE, {_IN!r}), 'r') as fh:\n    pass\n",
            "call to open",
        ),
        (
            f"with eval(os.path.join(HERE, {_IN!r}), 'r') as fh:\n    pass\n",
            "call to eval",
        ),
        (
            "with eval(os.path.join(HERE, 'results/c.csv'), 'w') as fh:\n    pass\n",
            "call to eval",
        ),
    ],
)
def test_read_guard_edges(body, why):
    with pytest.raises(ContractError, match=why):
        _check(body)


def test_the_spacing_bound_is_inclusive_at_its_tolerance():
    edge = sc.MIN_PLAYBACK_DT_S - sc._TIME_EPS
    c = case("load_playback", playback=((0.0, 1.0), (edge, 2.0)))
    assert c.playback[1][0] == edge
    with pytest.raises(
        ContractError, match=r"^system case load_playback: playback\[1\]: spacing"
    ):
        case("load_playback", playback=((0.0, 1.0), (edge - 1e-12, 2.0)))


@pytest.mark.parametrize(
    "series, delt",
    [
        (((0.0, 1.0), (0.02 - 1e-9, 2.0)), 0.02),
        (((0.0, 1.0), (0.2, 2.0), (0.3, 3.0)), 0.1),  # 0.3 - 0.2 is just under 0.1
    ],
)
def test_the_script_spacing_guard_keeps_its_tolerance(
    tmp_path, monkeypatch, series, delt
):
    written(tmp_path, case("load_playback", playback=series))
    fake = run_script(tmp_path, "load_playback", monkeypatch, delt=delt)
    sets = [e for e in fake.log if e[0] == "load_chng_5"]
    assert [e[1] for e in sets] == [1.0 + t for t, _ in series]


def _source(**kw):
    return dataclasses.replace(SOURCE, **kw)


@pytest.mark.parametrize(
    ("kw", "why"),
    [
        ({"hour": 18.0}, "hour: 18.0 is not a whole number"),
        ({"period": "2030"}, "period: '2030' is not a whole number"),
        ({"start_s": -1.0}, "start_s: .*is not a finite number of 0 or more"),
        ({"dispatch_load_mw": -0.1}, "dispatch_load_mw: .*0 or more"),
        ({"length_s": 0.0}, "length_s: .*is not above 0"),
        ({"start_s": 1.0}, "length_s: .*runs past the end of the hour"),
        ({"load": 5}, "load: .*is not a load's unit id"),
        ({"load": ""}, "load: .*is not a load's unit id"),
    ],
)
def test_a_playback_source_refuses_what_no_hour_holds(kw, why):
    with pytest.raises(ContractError, match=why):
        _source(**kw)


def test_the_last_sample_lies_inside_the_sources_window():
    """A zero-order hold: a window of L s has its last sample before L."""
    case("load_playback", source=_source(length_s=0.05))
    with pytest.raises(ContractError, match="last sample at 0.04 s is past the source"):
        case("load_playback", source=_source(length_s=0.03))


def test_a_reason_may_fill_its_line_and_no_more():
    assert case(other_corner_not_run="x" * MAX_REASON)
    with pytest.raises(ContractError, match="other_corner_not_run: .*at most 200"):
        case(other_corner_not_run="x" * (MAX_REASON + 1))


def test_only_a_running_genset_of_several_units_is_named_as_one_machine():
    gensets = (
        Genset("MANY", 4.0, 2, 3, 2.0),
        Genset("ONE", 2.0, 1, 1, 2.0),
        Genset("OFF", 0.0, 0, 3, 2.0),
    )
    point = DispatchPoint(2030, 18, "12" * 32, None, gensets)
    assert [r["element"] for r in whole_gensets(point)] == ["MANY"]


# --- the grid's source impedance (GK A (69) R1-R6) -----------------------------------------


# |Z1| = c * 250 MVA / Sk'' on MBASE, X = |Z1| / sqrt(1 + (R/X)^2), by hand
MINIMUM = (0.15804133706148, 0.52680445687163)  # c 1.1, 500 MVA, R/X 0.3
MAXIMUM = (0.02487592975525, 0.24875929755249)  # c 1.0, 1000 MVA, R/X 0.1


@pytest.mark.parametrize(
    ("corner", "kv", "want", "row"),
    [
        ("minimum", 33.0, MINIMUM, (500.0, 0.3, 1.1)),
        ("maximum", 33.0, MAXIMUM, (1000.0, 0.1, 1.0)),
        # c_min is 0.95 at low voltage
        ("maximum", 0.4, (0.02363213326749, 0.23632133267487), (1000.0, 0.1, 0.95)),
    ],
)
def test_the_grid_source_is_the_corners_own_case_by_hand(corner, kv, want, row):
    g = grid_source(grid_machine(kv=kv), corner)
    assert g.z1_pu == pytest.approx(want, rel=1e-12)
    assert (g.bus, g.mid, g.mbase_mva) == (1, "G", 250.0)
    assert (g.sk_mva, g.r_over_x, g.c) == row


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), 0.0, -1.0, "5"])
@pytest.mark.parametrize(
    ("corner", "other", "name"),
    [
        ("minimum", "maximum", "s_sc_min_mva"),
        ("minimum", "maximum", "rx_min"),
        ("maximum", "minimum", "s_sc_max_mva"),
        ("maximum", "minimum", "rx_max"),
    ],
)
def test_a_corner_without_its_data_is_refused_and_the_other_is_not(
    tmp_path, corner, other, name, bad
):
    ids = dataclasses.replace(IDS, grids=(GRID, grid_machine(201, "H", **{name: bad})))
    why = f"^system case unit_trip: grid_corner {corner}: dp x: {name} .* is not a finite number"
    with pytest.raises(ContractError, match=why):
        written(tmp_path / "p", case(grid_corner=corner), ids={"dp_peak.raw": ids})
    assert not (tmp_path / "p").exists()
    assert len(case_grids(case(grid_corner=other), ids)) == 2


@pytest.mark.parametrize(
    "data",
    [
        {"s_sc_min_mva": 1e-310, "rx_min": 0.3},  # overflows: nan + j nan
        {"s_sc_min_mva": 1e308, "rx_min": 1e160},  # underflows: X = 0
    ],
)
def test_a_grid_strength_no_float_can_hold_is_refused(data):
    with pytest.raises(ContractError, match="not two finite numbers > 0"):
        grid_source(grid_machine(**data), "minimum")


@pytest.mark.parametrize("bad", ["min", "Minimum", "", None, True, ["minimum"]])
def test_an_unknown_grid_corner_is_refused(bad):
    with pytest.raises(
        ContractError, match="^system case unit_trip: grid_corner: unknown"
    ):
        case(grid_corner=bad)


def test_a_case_must_name_its_grid_corner():
    (f,) = [f for f in dataclasses.fields(SystemCase) if f.name == "grid_corner"]
    assert f.default is f.default_factory is dataclasses.MISSING


@pytest.mark.parametrize(
    ("corner", "first"), [("minimum", MINIMUM), ("maximum", MAXIMUM)]
)
def test_every_grid_machine_is_set_before_the_power_flow(
    tmp_path, monkeypatch, corner, first
):
    second = grid_machine(201, "H", s_sc_min_mva=800.0, s_sc_max_mva=900.0)
    ids = dataclasses.replace(IDS, grids=(GRID, second))
    written(tmp_path, case(grid_corner=corner), ids={"dp_peak.raw": ids})
    log = run_script(tmp_path, "unit_trip", monkeypatch).log
    names = [e[0] for e in log]
    assert names[2:7] == [*["macdat", "machine_chng_2"] * 2, "fnsl"]
    default_i, default_f = -1, -9.9e9
    sets = [e[2:] for e in log if e[0] == "machine_chng_2"]
    assert sets == [
        (
            g.bus,
            g.mid,
            [default_i] * 6,
            [default_f] * 7 + list(g.z1_pu) + [default_f] * 8,
        )
        for g in (grid_source(GRID, corner), grid_source(second, corner))
    ]
    assert sets[0][3][7:9] == pytest.approx(first, rel=1e-12)
    assert [e[2:] for e in log if e[0] == "macdat"] == [
        (1, "G", "MBASE"),
        (201, "H", "MBASE"),
    ]
    text = (tmp_path / "run_unit_trip.py").read_text()
    assert f"at the {corner} grid corner" in text


@pytest.mark.parametrize("macdat", [(1, 250.0), (0, 250.1), (0, 100.0)])
def test_another_grid_mbase_stops_the_script(tmp_path, monkeypatch, macdat):
    written(tmp_path, case())
    with pytest.raises(SystemExit, match="grid machine MBASE differs"):
        run_script(tmp_path, "unit_trip", monkeypatch, macdat=macdat)
    names = [e[0] for e in sys.modules["psspy"].log]
    assert "machine_chng_2" not in names and "fnsl" not in names


# --- second pass S1-S3: each case on its own RAW; the preamble's order and paths ---------

NIGHT = RawIds(
    buses=IDS.buses | {102},
    machines=frozenset({(102, "1")}),
    bess=IDS.bess,
    loads=IDS.loads,
    branches=IDS.branches,
    off=IDS.off,
    bus_kv=IDS.bus_kv | {102: 11.0},
    load_mw=IDS.load_mw,
    grids=IDS.grids,
)


def test_each_case_runs_on_and_is_checked_against_its_own_raw(tmp_path):
    peak = case(case_id="peak_trip")
    night = case(
        case_id="night_trip",
        raw="dp_night.raw",
        dispatch_point="dp_night",
        target=(102, "1"),
        channels=(SysChannel("angle_deg", 102, "1"),),
    )
    ids = {"dp_peak.raw": IDS, "dp_night.raw": NIGHT}
    written(tmp_path, peak, night, ids=ids)
    for cid, raw in (("peak_trip", "dp_peak.raw"), ("night_trip", "dp_night.raw")):
        text = (tmp_path / f"run_{cid}.py").read_text()
        assert f"RAW = os.path.join(HERE, {raw!r})" in text
    # a peak case on the night-only machine refuses, whichever RAW comes first
    bad = case(case_id="peak_bad", target=(102, "1"), channels=(ANG,))
    for order in (ids, {"dp_night.raw": NIGHT, "dp_peak.raw": IDS}):
        with pytest.raises(
            ContractError, match=r"^system case peak_bad: target: machine \(102, '1'\)"
        ):
            written(tmp_path / "x", bad, ids=order)


def test_the_preamble_order_and_paths(tmp_path, monkeypatch):
    written(tmp_path, case())
    fake = run_script(tmp_path, "unit_trip", monkeypatch)
    names = [e[0] for e in fake.log]
    upto = names[: names.index("strt") + 1]
    assert upto == [
        "psseinit",
        "read",
        "macdat",
        "machine_chng_2",
        "fnsl",
        "cong",
        "conl",
        "conl",
        "conl",
        "ordr",
        "fact",
        "tysl",
        "dyre_new",
        *["machine_array_channel"] * 7,
        "bus_frequency_channel",
        "strt",
    ]
    read = next(e for e in fake.log if e[0] == "read")
    assert read[2] == 0 and read[3] == str(tmp_path / "dp_peak.raw")
    dyre = next(e for e in fake.log if e[0] == "dyre_new")
    assert dyre[2:] == ([1, 1, 1, 1], str(tmp_path / DYR), "", "", "")
    strt = next(e for e in fake.log if e[0] == "strt")
    assert strt[2:] == (0, str(tmp_path / "results" / "unit_trip.out"))


# --- PR2: what the RAW now says about a case (status, BASKV, load), and the fault's floor -----


def _ids(**kw):
    return dataclasses.replace(IDS, **kw)


@pytest.mark.parametrize(
    "kind, kw, off, why",
    [
        ("unit_trip", {}, ("machine", (101, "1")), r"target: machine \(101, '1'\)"),
        ("bess_trip", {}, ("bess", (301, "B1")), r"target: bess \(301, 'B1'\)"),
        ("load_step", {}, ("load", (201, "1")), r"target: load \(201, '1'\)"),
        ("load_playback", {}, ("load", (201, "1")), r"target: load \(201, '1'\)"),
        ("islanding", {}, ("branch", (1, 201, "1")), r"target: branch \(1, 201, '1'\)"),
        (
            "islanding",
            dict(target=(201, 1, "1")),
            ("branch", (1, 201, "1")),
            r"target: branch \(201, 1, '1'\)",
        ),
        ("bus_fault", {}, ("bus", (201,)), r"target: bus \(201,\)"),
        (
            "bus_fault",
            {},
            ("branch", (201, 301, "2")),
            r"clear_branch: branch \(201, 301, '2'\)",
        ),
        (
            "load_step",
            dict(channels=(SPD,)),
            ("machine", (101, "1")),
            r"channel speed_pu__101_1: machine \(101, '1'\)",
        ),
    ],
)
def test_an_element_out_of_service_is_refused_by_name(kind, kw, off, why):
    kw = {"channels": (FB,) if kind != "bus_fault" else (SPD,)} | kw
    check_targets(case(kind, **kw), IDS)
    with pytest.raises(
        ContractError,
        match=f"system case {kind}: {why} is out of service at dispatch point dp_peak$",
    ):
        check_targets(case(kind, **kw), _ids(off=frozenset({off})))


def test_a_fault_base_kv_is_the_raws_baskv():
    def fault(kv):
        return case("bus_fault", params={"duration_s": 0.1, "base_kv": kv})

    check_targets(fault(33.0 * (1 + 0.9e-9)), IDS)
    with pytest.raises(
        ContractError,
        match=r"bus_fault: params.base_kv: 33.1 kV is not the BASKV 33.0 kV of bus 201",
    ):
        check_targets(fault(33.1), IDS)
    with pytest.raises(ContractError, match="params.base_kv"):
        check_targets(fault(33.0 * (1 + 1.2e-9)), IDS)


def test_the_shortest_fault_accepted_is_one_millisecond():
    c = case("bus_fault", params={"duration_s": 0.001, "base_kv": 33.0})
    assert c.params["duration_s"] == 0.001


def test_a_load_change_may_undershoot_by_the_raws_rounding():
    none = _ids(load_mw={(201, "1"): 0.0})  # PL has three decimals: 5e-4 MW is its half
    check_targets(case("load_step", params={"step_mw": -5e-4}), none)
    with pytest.raises(ContractError, match="below 0 MW"):
        check_targets(case("load_step", params={"step_mw": -5.1e-4}), none)


def test_a_load_change_never_takes_the_load_below_zero():
    check_targets(case("load_step", params={"step_mw": -10.0}), IDS)  # to exactly 0 MW
    with pytest.raises(
        ContractError,
        match=r"load_step: params.step_mw: -10.001 MW on the dispatch point's 10.0 MW "
        r"takes load \(201, '1'\) below 0 MW",
    ):
        check_targets(case("load_step", params={"step_mw": -10.001}), IDS)
    # the lowest sample decides, wherever it is in the series
    deep = ((0.0, 1.0), (0.1, -10.5), (0.2, 2.0))
    with pytest.raises(ContractError, match="load_playback: playback: -10.5 MW on"):
        check_targets(case("load_playback", playback=deep), IDS)
    of = dataclasses.replace(SOURCE, dispatch_load_mw=10.5)
    check_targets(
        case("load_playback", playback=deep, source=of),
        _ids(load_mw={(201, "1"): 10.5}),
    )


@pytest.mark.parametrize(
    "raw, dyr, why",
    [
        ("load_playback.playback.csv", DYR, "raw: 'load_playback.playback.csv'"),
        ("Load_Playback.Playback.CSV", DYR, "raw: 'Load_Playback.Playback.CSV'"),
        ("dp_peak.raw", "run_load_playback.py", "dyr: 'run_load_playback.py'"),
    ],
)
def test_a_raw_or_dyr_named_as_a_written_file_is_refused(tmp_path, raw, dyr, why):
    c = case("load_playback", raw=raw)
    with pytest.raises(
        ContractError,
        match=f"system case load_playback: {why} is the name of a file system case "
        "load_playback writes",
    ):
        write_system_scripts([c], tmp_path / "p", dyr=dyr, ids={raw: IDS})
    assert not (tmp_path / "p").exists()


def test_a_fault_shorter_than_the_time_step_stops_the_script(tmp_path, monkeypatch):
    delt = 0.0083
    kw = dict(channels=ALL)
    at = case(
        "bus_fault",
        case_id="at",
        params={"duration_s": delt, "base_kv": 33.0},
        **kw,
    )
    under = case(
        "bus_fault",
        case_id="under",
        params={"duration_s": delt - 1e-6, "base_kv": 33.0},
        **kw,
    )
    written(tmp_path, at, under)
    log = run_script(tmp_path, "at", monkeypatch, delt=delt).log
    assert ("dist_clear_fault", 1.0 + delt, 1) in log
    with pytest.raises(SystemExit, match="fault duration shorter than the time step"):
        run_script(tmp_path, "under", monkeypatch, delt=delt)
    assert not [
        e for e in sys.modules["psspy"].log if e[0] in ("run", "dist_bus_fault")
    ]
    for bad in (0.0, -0.01):
        with pytest.raises(SystemExit, match="DELT not read: fault duration"):
            run_script(tmp_path, "at", monkeypatch, delt=bad)
    monkeypatch.setattr(FakePsspy, "dsrval", lambda _self, _name: (1, delt))
    with pytest.raises(SystemExit, match="DELT not read: fault duration"):
        run_script(tmp_path, "at", monkeypatch, delt=delt)


def test_only_fault_and_playback_scripts_read_the_time_step(tmp_path):
    written(tmp_path, *(case(k) for k in SYSTEM_KIND_PARAMS))
    reads = {
        k
        for k in SYSTEM_KIND_PARAMS
        if "dsrval" in (tmp_path / f"run_{k}.py").read_text()
    }
    assert reads == {"bus_fault", "load_playback"}
