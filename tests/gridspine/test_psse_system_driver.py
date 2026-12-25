# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
DC 47 PR 3: the campus run writes system-event cases into its PSS/E packs.

Oracles: the RAW the pack holds, parsed back by hand (``parse_raw``), hours and
powers written into a hand-made run, and the read-back of what was written.
"""

import copy
import dataclasses
import itertools
import json
import math
import shutil

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.handoff import campus_bundle as CB
from gridspine.handoff import psse_pack as PP
from gridspine.handoff import psse_system_cases as SC
from gridspine.ingest.campus import build_campus
from gridspine.readback import pack as RB
from gridspine.readback.pack import read_manifest
from gridspine.schema.contracts import QUOTED_CHARS, ContractError, quoted
from gridspine.schema.island import ISLAND_HOURLY_CSV, ISLAND_UNIT_HOURLY_CSV
from gridspine.static.parallel import Stopped
from tests.gridspine.test_campus_island_frequency_driver import campus_spec, write_run
from tests.gridspine.test_campus_psse_driver import PLANT, THREE
from tests.gridspine.test_island_flow import rows
from tests.gridspine.test_psse_pack import PLANT as FIXTURE_PLANT
from tests.gridspine.test_psse_pack import _gfl_bess
from tests.gridspine.test_psse_pack_system_cases import (
    CHAIN,
    GEN,
    SOLVE,
    direct,  # noqa: F401 (a fixture)
    hour_of,
    parse_raw,
    source,
    sys_case,
)
from tests.gridspine.test_zx_xdpp import hour as two_genset_hour
from tests.gridspine.test_zx_xdpp import two_gensets

SHA = "ef" * 32


# --- the caps --------------------------------------------------------------------------


def _steps(n, **kw):
    return [
        sys_case("load_step", case_id=f"c{k}", params={"step_mw": -1.0 - k / 100}, **kw)
        for k in range(n)
    ]


def _endless():
    return (sys_case("load_step", case_id=f"c{k}") for k in itertools.count())


def _bundle(tmp_path, cases, dispatch=None, camp=None):
    return CB.export_campus_bundle(
        tmp_path / "b",
        camp or build_campus(_gfl_bess()),
        rows(),
        "h18",
        system_cases=cases,
        dispatch_rows={"peak": hour_of()} if dispatch is None else dispatch,
    )


def test_half_a_request_is_refused_before_a_copy(tmp_path, monkeypatch):
    camp = build_campus(_gfl_bess())
    _no_copy(monkeypatch)
    for kw in ({"dispatch_rows": {"p": hour_of()}}, {"system_cases": [sys_case()]}):
        with pytest.raises(ContractError, match="together, or neither"):
            CB.export_campus_bundle(tmp_path / "b", camp, rows(), "h18", **kw)


def _no_copy(monkeypatch):
    def copied(*_a, **_k):
        raise AssertionError("the network was copied before the caps were checked")

    monkeypatch.setattr(CB.copy, "deepcopy", copied)


def _playbacks(n, samples):
    series = tuple((k * 0.001, 0.0) for k in range(samples))
    return [
        sys_case("load_playback", case_id=f"p{k}", playback=series, t_end_s=99.0 + k)
        for k in range(n)
    ]


def test_the_caps_are_the_agreed_ones():
    assert (SC.MAX_CASES, SC.MAX_DISPATCH_POINTS, SC.MAX_PACK_SAMPLES) == (
        24,
        6,
        100_000,
    )
    assert D.MAX_RUN_SYSTEM == (96, 24, 400_000)


def test_the_cap_itself_is_accepted():
    assert len(SC.check_caps(iter(_steps(24)), range(6), "x")) == 24
    assert len(SC.check_caps(_playbacks(5, 20_000), "p", "x")) == 5  # 100 000 samples


@pytest.mark.parametrize(
    ("cases", "points", "why"),
    [
        (lambda: _steps(25), 1, "system cases: more than 24"),
        (_endless, 1, "system cases: more than 24"),
        (lambda: _steps(1), 7, "7 dispatch points, more than 6"),
        (
            lambda: [
                *_playbacks(5, 20_000),
                sys_case("load_playback", playback=((0.0, 1.0),)),
            ],
            1,
            "100001 playback samples, more than 100000",
        ),
    ],
)
def test_over_a_cap_is_refused_before_a_copy_or_a_file(
    tmp_path, monkeypatch, cases, points, why
):
    camp = build_campus(_gfl_bess())
    dispatch = {f"p{k}": hour_of() for k in range(points)}
    _no_copy(monkeypatch)
    with pytest.raises(ContractError, match=why):
        _bundle(tmp_path, cases(), dispatch, camp)
    assert not (tmp_path / "b").exists()


def test_what_is_no_case_and_no_dispatch_point_is_refused(direct):  # noqa: F811
    hc, case, lines, _grid = direct
    with pytest.raises(ContractError, match="'unit_trip' is not a SystemCase"):
        SC.check_caps(["unit_trip"], 1, "x")
    with pytest.raises(
        ContractError, match="point peak: Campus is not a DispatchPoint"
    ):
        PP.check_system_request(
            hc, case, lines, system_cases=[sys_case()], dispatch_points={"peak": hc}
        )
    for bad in ("AB" * 32, None, ["x"]):
        with pytest.raises(ContractError, match="dispatch point: network_sha256: "):
            PP.DispatchPoint(2030, 1, bad, hc, ())


# --- which gensets run -----------------------------------------------------------------


def _pack(b):
    pack = b.path / PP.SUBDIR
    return pack, json.loads((pack / "manifest.json").read_text())


def _two(tmp_path, r, unit_rows=None, cases=None, **island):
    b = CB.export_campus_bundle(
        tmp_path,
        build_campus(two_gensets(**island)),
        two_genset_hour(rows()),
        "h18",
        system_cases=cases or [sys_case("load_step")],
        dispatch_rows={"peak": hour_of(r, unit_rows=unit_rows)},
    )
    return _pack(b)


def _idle(uid="GEN2"):
    """Both gensets built; ``uid`` delivers nothing in the hour."""
    r = two_genset_hour(rows())
    r.loc[r["unit_id"] == uid, "p_mw"] = 0.0
    return r


GEN2 = (3, "2")
UNIT = {"value": 2.0, "source": "datasheet"}


def _online(**share):
    return pd.DataFrame({"unit_id": list(share), "online": list(share.values())})


def test_an_idle_genset_is_out_of_service_at_the_dispatch_point(tmp_path):
    pack, _m = _two(tmp_path, _idle())
    machines = parse_raw((pack / "dp_peak.raw").read_text())[2]
    assert machines[GEN][0] and not machines[GEN2][0]
    # the pack's own RAW is master's: every built genset is in it
    own = next(p for p in pack.glob("*.raw") if not p.name.startswith("dp_"))
    assert parse_raw(own.read_text())[2][GEN2][0]


def test_an_always_running_genset_at_0_mw_stays_in(tmp_path):
    pack, _m = _two(tmp_path, _idle(), _online(GEN1=1.0, GEN2=1.0))
    assert parse_raw((pack / "dp_peak.raw").read_text())[2][GEN2][0]


def test_a_genset_without_island_data_follows_the_same_rule(tmp_path):
    s = two_gensets()
    del s["campus"]["units"]["GEN2"]["island"]
    point = CB._dispatch_point(build_campus(s), hour_of(_idle()))
    on = dict(zip(point.campus.net.sgen["name"], point.campus.net.sgen["in_service"]))
    assert on["GEN1"] and not on["GEN2"]
    point = CB._dispatch_point(build_campus(s), hour_of(two_genset_hour(rows())))
    on = dict(zip(point.campus.net.sgen["name"], point.campus.net.sgen["in_service"]))
    assert on["GEN2"]


def test_a_case_on_an_idle_genset_is_refused_by_name(tmp_path):
    why = r"sys_unit_trip: target: machine \(3, '2'\) is out of service at dispatch point peak"
    with pytest.raises(ContractError, match=why):
        _two(tmp_path, _idle(), cases=[sys_case(target=GEN2)])


def test_a_genset_of_several_units_is_named_with_its_running_and_built_units(tmp_path):
    pack, m = _two(tmp_path, _idle(), unit_mw=UNIT)
    camp = build_campus(two_gensets(unit_mw=UNIT))
    r = rows().set_index("unit_id")
    p, rating = float(r.at["GEN1", "p_mw"]), float(camp.units.at["GEN1", "p_mw"])
    want = {
        "unit": "GEN1",
        "p_mw": p,
        "running": math.ceil(p / 2),
        "built": math.ceil(rating / 2),
        "unit_mw": 2.0,
    }
    gen1, gen2 = m["dispatch_points"]["peak"]["gensets"]
    assert gen1 == want and want["running"] < want["built"]
    assert (gen2["unit"], gen2["running"]) == ("GEN2", 0)
    said = [
        n for n in m["dispatch_points"]["peak"]["not_held"] if n["field"] == "MBASE, H"
    ]
    assert [n["element"] for n in said] == ["GEN1"]  # an idle genset acts on nothing
    text = (
        f"one machine stands for all {want['built']} built units of 2 MW, and "
        f"{want['running']} of them carry this hour's {p:g} MW"
    )
    assert text in said[0]["reason"] and "loses the whole genset" in said[0]["reason"]
    assert text in (pack / "README.md").read_text()
    assert any(text in a for a in m["system_cases"]["sys_load_step"]["assumed"])


def test_a_genset_with_no_stated_unit_size_is_not_named(tmp_path):
    _pack_dir, m = _two(tmp_path, _idle())
    assert m["dispatch_points"]["peak"]["gensets"] == []


# --- the corners -----------------------------------------------------------------------


def test_an_event_at_both_corners_needs_no_reason(tmp_path):
    two = [
        sys_case(case_id=c, grid_corner=c, other_corner_not_run="")
        for c in ("minimum", "maximum")
    ]
    pack, m = _pack(_bundle(tmp_path, two))
    assert [c["other_corner"] for c in m["system_cases"].values()] == [None, None]
    assert "| not run |" not in (pack / "README.md").read_text()


@pytest.mark.parametrize(
    ("cases", "why"),
    [
        (
            [sys_case(other_corner_not_run="")],
            "sys_unit_trip: other_corner_not_run: no case runs this event at the maximum",
        ),
        (
            [
                sys_case(case_id="a", other_corner_not_run=""),
                sys_case(case_id="b", grid_corner="maximum"),
            ],
            "system case b: other_corner_not_run: a case at the minimum corner is in",
        ),
        (  # another event is no twin
            [
                sys_case("load_step", other_corner_not_run=""),
                sys_case(
                    "load_step",
                    case_id="b",
                    params={"step_mw": -2.0},
                    grid_corner="maximum",
                ),
            ],
            "sys_load_step: other_corner_not_run: no case runs this event",
        ),
    ],
)
def test_a_corner_left_out_says_why(tmp_path, cases, why):
    with pytest.raises(ContractError, match=why):
        _bundle(tmp_path, cases)


@pytest.mark.parametrize("bad", ["a\nb", " x", "x" * 201, 1, None, "a\x00b"])
def test_a_reason_is_one_line(bad):
    with pytest.raises(ContractError, match="other_corner_not_run: .* is not one line"):
        sys_case(other_corner_not_run=bad)


# --- the playback's source ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("kw", "why"),
    [
        (
            {"hour": 17},
            "source.hour: the series is of hour 17, and dispatch point peak of 18",
        ),
        (
            {"period": 2031},
            "source.period: the series is of period 2031, and .* of 2030",
        ),
        # the project was solved again and the series renewed; the campus run is older
        (
            {"network_sha256": SHA},
            f"source.network_sha256: the series is of solve .*{SHA}",
        ),
        (
            {"load": "OTHER"},
            r"source.load: the series is load 'OTHER''s, .*\(3, '1'\) is 'DC_LOAD'",
        ),
        (
            {"dispatch_load_mw": 24.9},
            "source.dispatch_load_mw: .* 24.9 MW, .* has 25.0 MW there",
        ),
    ],
)
def test_a_series_of_another_hour_solve_or_load_is_refused(tmp_path, kw, why):
    with pytest.raises(ContractError, match=f"system case sys_load_playback: {why}"):
        _bundle(tmp_path, [sys_case("load_playback", source=source(**kw))])
    assert not (tmp_path / "b").exists()


@pytest.mark.parametrize(
    ("kw", "why"),
    [
        ({"kind": "upload"}, "kind: 'upload' is not one of"),
        ({"kind": ["x"]}, "kind: "),
        ({"digest": "AB" * 32}, "digest: .* 64 lower-case hex"),
        ({"network_sha256": None}, "network_sha256: None is not 64"),
        ({"period": True}, "period: True is not a whole"),
        ({"hour": -1}, "hour: -1 is not a whole"),
        ({"start_s": math.nan}, "start_s: nan is not a finite"),
        ({"length_s": 0.0}, "length_s: 0.0 is not above 0"),
        ({"start_s": 3541.0}, "length_s: 60.0 runs past the end of the hour"),
        ({"load": ""}, "load: '' is not a load"),
        ({"dispatch_load_mw": math.inf}, "dispatch_load_mw: inf is not a finite"),
    ],
)
def test_a_malformed_source_is_refused_by_field(kw, why):
    with pytest.raises(ContractError, match=f"playback source: {why}"):
        source(**kw)


def test_only_a_playback_has_a_source_and_it_must():
    with pytest.raises(ContractError, match="source: a load_playback case needs its"):
        sys_case("load_playback", source=None)
    with pytest.raises(ContractError, match="source: kind unit_trip takes no playback"):
        sys_case(source=source())


def test_a_sample_past_the_sources_window_is_refused():
    with pytest.raises(
        ContractError, match=r"playback\[2\]: the last sample at 0.04 s"
    ):
        sys_case("load_playback", source=source(length_s=0.03))
    sys_case("load_playback", source=source(length_s=0.05))


# --- the driver ------------------------------------------------------------------------


def _run(tmp_path, converged=(True, True, True)):
    run = write_run(tmp_path / "run", campus_spec(), selected=THREE)
    (run / D.CAMPUS_MANIFEST).write_text(json.dumps({"network_sha256": SHA}))
    pd.DataFrame(
        [
            {"period": 2030, "hour": h, "case": case, "converged": ok and case != "x"}
            for h, ok in enumerate(converged)
            for case in ("x", "intact")  # an outage's row never decides
        ]
    ).to_csv(run / D.LF_PCC_CSV, index=False)
    return run


def _request(cases=None, points=None, **kw):
    """Cases on the run's hours 0 and 1, by hand: load 25 MW at (3, '1')."""
    if cases is None:
        src = source(period=2030, hour=1, network_sha256=SHA)
        cases = [
            sys_case("load_step", point="a"),
            sys_case("load_playback", point="b", source=src),
        ]
    points = {"a": (2030, 0), "b": (2030, 1)} if points is None else points
    return D.SystemRequest(cases, points, **kw)


def test_the_run_writes_the_cases_from_its_own_hours_and_they_read_back(tmp_path):
    run = _run(tmp_path)
    b0, b2 = D.psse_campus(
        run,
        plant=PLANT,
        system={(2030, 0): _request(iter(_request().cases))},
        chain_fingerprint=CHAIN,
        chain_stage="planning",
    )
    m = read_manifest(b0.path / PP.SUBDIR)
    assert list(m["system_cases"]) == ["sys_load_step", "sys_load_playback"]
    assert {
        k: (p["period"], p["hour"], p["network_sha256"])
        for k, p in m["dispatch_points"].items()
    } == {"a": (2030, 0, SHA), "b": (2030, 1, SHA)}
    assert (m["chain_fingerprint"], m["chain_stage"]) == (CHAIN, "planning")
    assert "system_cases" not in read_manifest(b2.path / PP.SUBDIR)
    # no path and no project of the run is in any file of the pack
    for f in (b0.path / PP.SUBDIR).iterdir():
        assert str(tmp_path) not in f.read_text(encoding="utf-8"), f.name


def test_an_hour_carries_the_runs_island_rows_when_it_has_them(tmp_path):
    """They say which gensets run in the hour (``cold_gensets``)."""
    run = _run(tmp_path)
    hourly = pd.read_csv(run / "campus_hourly.csv", dtype={"unit_id": str})
    got = D._dispatch_hours(run, {"b": (2030, 1)}, hourly)["b"].unit_rows
    assert set(got["hour"]) == {1} and list(got["unit_id"]) == ["GEN1", "UPS1"]
    for table in (ISLAND_HOURLY_CSV, ISLAND_UNIT_HOURLY_CSV):
        (run / table).unlink()
    assert D._dispatch_hours(run, {"b": (2030, 1)}, hourly)["b"].unit_rows is None


def _tree(root):
    return {
        str(f.relative_to(root)): f.read_bytes() for f in root.rglob("*") if f.is_file()
    }


def test_no_request_writes_the_same_bytes(tmp_path):
    run = _run(tmp_path)
    D.psse_campus(run)
    before = _tree(run / D.PSSE_DIR)
    D.psse_campus(run, system={}, should_stop=lambda: False)
    assert _tree(run / D.PSSE_DIR) == before


@pytest.mark.parametrize(
    ("request_", "converged", "why"),
    [
        (
            lambda: _request(points={"a": (2030, 0), "b": (2030, 2)}),
            (True, True, False),
            r"dispatch point b \(period 2030, hour 2\): the run's load flow has no solution",
        ),
        (
            lambda: _request(points={"a": (2030, 0), "b": (2030, 7)}),
            (True, True, True),
            r"dispatch point b \(period 2030, hour 7\): the run solved no load flow",
        ),
        (lambda: _request(_endless()), (True,) * 3, "bundle .*more than 24"),
        (  # solved again and the series renewed: this run is of the solve before
            lambda: _request(
                [
                    sys_case(
                        "load_playback",
                        point="a",
                        source=source(period=2030, hour=0, network_sha256=SOLVE),
                    )
                ],
                {"a": (2030, 0)},
            ),
            (True,) * 3,
            f"sys_load_playback: source.network_sha256: .*{SOLVE}.*{SHA}",
        ),
        (
            lambda: _request(points={f"p{k}": (2030, 0) for k in range(7)}),
            (True,) * 3,
            "7 dispatch points, more than 6",
        ),
        (
            lambda: _request([sys_case(target=(9, "1"), point="a")], {"a": (2030, 0)}),
            (True,) * 3,
            "sys_unit_trip: target",
        ),
    ],
)
def test_a_refused_request_keeps_the_earlier_packs(tmp_path, request_, converged, why):
    run = _run(tmp_path, converged)
    D.psse_campus(run)
    before = _tree(run)
    with pytest.raises(ContractError, match=why):
        D.psse_campus(run, system={(2030, 2): request_()})
    assert _tree(run) == before


@pytest.mark.parametrize(
    ("system", "why"),
    [
        ({(2030, 1): _request()}, r"given for \[\(2030, 1\)\], which are not bundles"),
        ({(2030, 0): [_request()]}, "must map"),
        ([_request()], "must map"),
    ],
)
def test_a_request_for_no_bundle_is_refused(tmp_path, system, why):
    with pytest.raises(ContractError, match=why):
        D.psse_campus(_run(tmp_path), system=system)


def test_only_the_playback_of_another_solve_is_left_out(tmp_path):
    run = _run(tmp_path)
    kept = _request()
    old = source(period=2030, hour=1, network_sha256=SOLVE)
    stale = _request(
        [
            sys_case("load_step", point="a"),
            sys_case("load_playback", point="b", source=old),
        ]
    )
    alone = _request([stale.cases[1]], {"b": (2030, 1)})
    system, reasons = D.current_cases(run, {(2030, 0): stale, (2030, 2): kept})
    assert system[2030, 2] == dataclasses.replace(kept, cases=tuple(kept.cases))
    assert [c.case_id for c in system[2030, 0].cases] == ["sys_load_step"]
    assert system[2030, 0].points == {"a": (2030, 0)}
    (why,) = reasons
    assert "sys_load_playback of (2030, 0): its series is of another solve" in why
    assert [b.path.name for b in D.psse_campus(run, system=system)]
    assert D.current_cases(run, {(2030, 0): alone}) == ({}, reasons)
    with pytest.raises(ContractError, match="more than 24"):
        D.current_cases(run, {(2030, 0): _request(_endless())})


def test_the_runs_own_caps_hold_over_all_bundles(tmp_path, monkeypatch):
    run = _run(tmp_path)
    _no_copy(monkeypatch)
    two = {(2030, h): _request(_steps(3, point="a"), {"a": (2030, 0)}) for h in (0, 2)}
    monkeypatch.setattr(D, "MAX_RUN_SYSTEM", (5, 24, 400_000))
    with pytest.raises(ContractError, match="the run's system cases: .*more than 5"):
        D.psse_campus(run, system=two)
    monkeypatch.setattr(D, "MAX_RUN_SYSTEM", (6, 1, 400_000))
    with pytest.raises(ContractError, match="2 dispatch points, more than 1"):
        D.psse_campus(run, system=two)
    assert not (run / D.PSSE_DIR).exists()


def test_a_stop_between_two_packs_keeps_the_earlier_ones(tmp_path):
    run = _run(tmp_path)
    D.psse_campus(run)
    before, asked = _tree(run), []

    def stop():
        asked.append(1)
        return len(asked) == 2

    with pytest.raises(Stopped):
        D.psse_campus(run, should_stop=stop)
    assert len(asked) == 2 and _tree(run) == before


# --- a hostile campus and a hostile pack -------------------------------------------------


def test_no_name_of_the_campus_reaches_a_script(tmp_path):
    """Through the export itself, the campus's own name (its files' names) included."""
    evil = 'x\'"""\n'
    camp = build_campus(_gfl_bess())
    net = copy.deepcopy(camp.net)
    r = rows()
    # every unit and element name of the campus, renamed after the build
    renamed = {u: f"{evil}{u}" for u in camp.units.index}
    for table in ("load", "sgen", "line", "trafo", "bus"):
        net[table]["name"] = [renamed.get(n, f"{evil}{n}") for n in net[table]["name"]]
    units = camp.units.rename(index=renamed)
    params = camp.params.assign(element=camp.params["element"].replace(renamed))
    island = camp.island | {
        "units": {renamed[u]: b for u, b in camp.island["units"].items()}
    }
    camp = dataclasses.replace(
        camp, name=evil, net=net, units=units, params=params, island=island
    )
    r["unit_id"] = r["unit_id"].replace(renamed)
    cases = [
        sys_case("load_step"),
        sys_case("load_playback", source=source(load=renamed["DC_LOAD"])),
        sys_case(),
        sys_case("bus_fault"),
        sys_case("islanding"),
        sys_case("bess_trip"),
    ]
    point = CB._dispatch_point(camp, hour_of(r))
    lines, *_ = CB._draft_records(point.campus)
    ids = {"dp_peak.raw": SC.dispatch_ids(point.campus, "peak")}
    (tmp_path / "own.dyr").write_text("".join(lines))
    PP._write_system(tmp_path, cases, {"peak": point}, ids, "own.dyr", "t", {})
    scripts = sorted(tmp_path.glob("*.py"))
    assert len(scripts) == 6
    for f in scripts:
        text = f.read_text()
        assert "x'" not in text and "DC_LOAD" not in text and "own" not in text
        assert f"'{PP.SYSTEM_DYR}'" in text
        compile(text, f.name, "exec")


def test_the_packs_own_dyr_is_the_one_the_scripts_read(tmp_path):
    pack, m = _pack(_bundle(tmp_path, [sys_case()]))
    (own,) = [n for n in m["files"] if n.endswith(".dyr") and n != PP.SYSTEM_DYR]
    assert m["files"][PP.SYSTEM_DYR] == m["files"][own]
    assert own[:-4] not in (pack / "run_sys_unit_trip.py").read_text()


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    b = CB.export_campus_bundle(
        tmp_path_factory.mktemp("w"),
        build_campus(_gfl_bess()),
        rows(),
        "h18",
        plant=FIXTURE_PLANT,
        system_cases=[sys_case("load_step"), sys_case("load_playback")],
        dispatch_rows={"peak": hour_of()},
        chain_fingerprint=CHAIN,
        chain_stage="planning",
    )
    return b.path / PP.SUBDIR


@pytest.fixture
def fresh(written, tmp_path):
    return shutil.copytree(written, tmp_path / "pack")


def _edit(pack, change):
    """Change the manifest and, alike, ``system_cases.json``, then bind it again."""
    m = json.loads((pack / "manifest.json").read_text())
    change(m)
    if "system_cases.json" in m["files"]:
        keys = ("dispatch_points", "system_cases", "chain_fingerprint", "chain_stage")
        text = json.dumps({k: m[k] for k in keys if k in m})
        (pack / "system_cases.json").write_text(text)
        m["files"]["system_cases.json"] = RB.file_sha256(text)
    (pack / "manifest.json").write_text(json.dumps(m))


def _strip(m, *, also=()):
    del m["system_cases"], m["dispatch_points"], m["files"]["system_cases.json"]
    for name in [n for n in m["files"] if n.startswith(tuple(also) or ("\0",))]:
        del m["files"][name]


def test_a_pack_stripped_of_its_system_cases_is_refused(fresh):
    _edit(fresh, _strip)
    with pytest.raises(
        ContractError, match="states no system cases, but the pack holds"
    ):
        read_manifest(fresh)


@pytest.mark.parametrize(
    ("left", "also"),
    [
        ("dp_peak.raw", ("run_sys_", "sys_", "dispatch_")),
        ("dispatch_points.dyr", ("run_sys_", "sys_", "dp_")),
        ("run_sys_load_playback.py", ("dp_", "sys_", "dispatch_", "run_sys_load_step")),
        ("sys_load_playback.playback.csv", ("dp_", "run_sys_", "dispatch_")),
    ],
)
def test_one_file_left_over_is_enough(fresh, left, also):
    _edit(fresh, lambda m: _strip(m, also=also))
    (fresh / "system_cases.json").unlink()
    with pytest.raises(ContractError, match=f"the pack holds '{left}'"):
        read_manifest(fresh)


def test_the_file_beside_the_manifest_is_enough_and_a_clean_pack_reads(fresh):
    every = ("dp_", "run_sys_", "sys_", "dispatch_")
    _edit(fresh, lambda m: _strip(m, also=every))
    with pytest.raises(ContractError, match="the pack holds 'system_cases.json'"):
        read_manifest(fresh)
    (fresh / "system_cases.json").unlink()
    # the documented limit: nothing is left that says the pack had any
    assert "system_cases" not in read_manifest(fresh)
    # what an engineer put under results/ is never listed and never refuses
    (fresh / "results").mkdir(exist_ok=True)
    for name in ("run_sys_x.py", "system_cases.json", "dp_x.raw", "x.playback.csv"):
        (fresh / "results" / name).write_text("x")
    read_manifest(fresh)


def test_a_pack_written_before_corners_and_sources_is_refused(fresh):
    def old(m):
        del m["system_cases"]["sys_load_step"]["grid_corner"]

    _edit(fresh, old)
    with pytest.raises(ContractError, match="sys_load_step states no grid corner"):
        read_manifest(fresh)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (
            lambda c, p: c["playback"].pop("source"),
            "sys_load_playback: playback names no source",
        ),
        (
            lambda c, p: c["playback"]["source"].update(hour=17),
            "the playback's hour 17 is not its dispatch point's 18",
        ),
        (
            lambda c, p: c["playback"]["source"].update(network_sha256=SHA),
            "the playback's network_sha256 .* is not its dispatch point's",
        ),
        (lambda c, p: p.pop("hour"), "dispatch point peak states no hour: None"),
        (lambda c, p: p.update(period=True), "dispatch point peak states no period"),
        (
            lambda c, p: c.update(outputs=[["x"]]),
            "sys_load_playback is not a case entry",
        ),
    ],
)
def test_the_hours_and_the_solve_are_read_back(fresh, change, why):
    def both(m):
        change(m["system_cases"]["sys_load_playback"], m["dispatch_points"]["peak"])

    _edit(fresh, both)
    with pytest.raises(ContractError, match=why):
        read_manifest(fresh)


@pytest.mark.parametrize("key", ["system_cases", "dispatch_points", "files"])
def test_a_version_1_emt_pack_has_no_system_cases(fresh, key):
    def legacy(m):
        m.update(pack="pscad_emt", pack_version="1")
        for k in ("system_cases", "dispatch_points"):
            if k != key:
                del m[k]
        if key != "files":
            del m["files"]["system_cases.json"]

    _edit(fresh, legacy)
    with pytest.raises(ContractError, match="pscad_emt version 1 pack has no system"):
        read_manifest(fresh)


BAD_JSON = {
    "not utf-8": (b'{"a": "\xff"}', "is not UTF-8"),
    "too deep": (b"[" * 200_000, "nested too deep|does not parse"),
    "long number": (b'{"a": ' + b"9" * 5000 + b"}", "does not parse"),
    "a list": (b"[]", "is not an object"),
}


@pytest.mark.parametrize("name", ["manifest.json", "system_cases.json", "battery.json"])
@pytest.mark.parametrize("data", BAD_JSON)
def test_a_file_that_cannot_be_read_is_refused_by_name(fresh, name, data):
    data, why = BAD_JSON[data]
    m = json.loads((fresh / "manifest.json").read_text())
    (fresh / name).write_bytes(data)
    if name != "manifest.json":
        m["files"][name] = RB.file_sha256(data)
        (fresh / "manifest.json").write_text(json.dumps(m))
    who = "battery" if name == "battery.json" else name
    with pytest.raises(ContractError, match=f"(?s){who}.*({why})"):
        RB.judge_pack(fresh, {})


WRONG = [None, True, 1, 1e400, "", "x", "\0", "\ud800", [], ["x"], {}, {"x": []}, [[]]]


def _paths(doc, at=()):
    """Every key path of a JSON document, containers and leaves."""
    items = doc.items() if isinstance(doc, dict) else enumerate(doc)
    for k, v in items:
        yield (*at, k)
        if isinstance(v, dict | list):
            yield from _paths(v, (*at, k))


def test_a_wrong_type_anywhere_is_refused_or_read_and_never_crashes(fresh):
    """Every key of the manifest (and so of ``system_cases.json``) and of the battery."""
    manifest = (fresh / "manifest.json").read_text()
    system = (fresh / "system_cases.json").read_text()
    seen = set()
    for path in _paths(json.loads(manifest)):
        shape = tuple("*" if isinstance(p, int) else p for p in path)
        if path[0] == "files" and len(path) > 1:
            shape = ("files", "*")
        if shape in seen or path[0] in ("models", "converters", "outputs"):
            continue
        seen.add(shape)
        for wrong in WRONG:

            def change(m, path=path, wrong=wrong):
                for p in path[:-1]:
                    m = m[p]
                m[path[-1]] = wrong

            m = json.loads(manifest)
            change(m)
            if isinstance(m.get("files"), dict):
                keys = (
                    "dispatch_points",
                    "system_cases",
                    "chain_fingerprint",
                    "chain_stage",
                )
                text = json.dumps({k: m[k] for k in keys if k in m})
                (fresh / "system_cases.json").write_text(text)
                m["files"]["system_cases.json"] = RB.file_sha256(text)
            (fresh / "manifest.json").write_text(json.dumps(m))
            try:
                read_manifest(fresh)
            except ContractError:
                pass
            except Exception as exc:  # noqa: BLE001
                pytest.fail(f"{path} = {wrong!r}: {type(exc).__name__}: {exc}")
    (fresh / "system_cases.json").write_text(system)


def test_a_wrong_type_in_the_battery_is_refused_or_read(written):
    text = (written / "battery.json").read_text()
    doc = json.loads(text)
    doc["cases"] = doc["cases"][:1]
    text, seen = json.dumps(doc), set()
    for path in _paths(doc):
        for wrong in WRONG:
            m = d = json.loads(text)
            for p in path[:-1]:
                d = d[p]
            d[path[-1]] = wrong
            seen.add(path)
            try:
                RB.cases_from_json(json.dumps(m))
            except ContractError:
                pass
            except Exception as exc:  # noqa: BLE001
                pytest.fail(f"{path} = {wrong!r}: {type(exc).__name__}: {exc}")
    assert len(seen) > 10


@pytest.mark.parametrize(
    "name", ["", "/etc/x", "../x", "a/../x", "a\\x", "a\nb", "x" * 256, "."]
)
def test_a_listed_name_that_is_no_plain_file_is_refused(fresh, name):
    _edit(fresh, lambda m: m["files"].update({name: "0" * 64}))
    with pytest.raises(ContractError, match="which is not a file inside the pack"):
        read_manifest(fresh)


@pytest.mark.parametrize("version", [["2"], {"2": 1}, 2])
def test_a_battery_version_that_is_not_text_is_refused(version):
    with pytest.raises(ContractError, match="contract_version .* is not one of"):
        RB.cases_from_json(json.dumps({"contract_version": version, "cases": []}))


def test_a_refusal_never_quotes_a_whole_value(fresh, tmp_path):
    long = "f" * 100_000
    _edit(fresh, lambda m: m.update(chain_fingerprint=long))
    with pytest.raises(ContractError, match="chain_fingerprint 'fff") as exc:
        read_manifest(fresh)
    assert len(str(exc.value)) < 300 and "(str, 100002 characters)" in str(exc.value)
    with pytest.raises(ContractError, match="chain_fingerprint 'fff") as exc:
        CB.export_campus_bundle(
            tmp_path / "b",
            build_campus(_gfl_bess()),
            rows(),
            "h",
            chain_fingerprint=long,
        )
    assert len(str(exc.value)) < 300
    _edit(fresh, lambda m: m.update(chain_fingerprint=CHAIN, chain_stage=long.upper()))
    with pytest.raises(ContractError, match="chain_stage 'FFF") as exc:
        read_manifest(fresh)
    assert len(str(exc.value)) < 300
    assert quoted("ab" * 32) == repr("ab" * 32)  # a hash is quoted whole
    assert len(quoted("a" * (QUOTED_CHARS + 1))) < 120
    assert quoted(10**5000) == "(int, cannot be printed)"


# --- the grid ---------------------------------------------------------------------------


@pytest.mark.parametrize("corner", ["minimum", "maximum"])
@pytest.mark.parametrize("sk", [1e-320, 1e-100])
def test_an_impedance_that_is_not_finite_is_refused(corner, sk):
    col = SC.GRID_CORNERS[corner][0]
    data = {"s_sc_min_mva": 500.0, "rx_min": 0.3, "s_sc_max_mva": 1e3, "rx_max": 0.1}
    machine = SC.GridMachine("dp x", 1, "G", 1e9, 400.0, data | {col: sk})
    if sk == 1e-320:
        with pytest.raises(ContractError, match=f"dp x: {col} .* not two finite"):
            SC.grid_source(machine, corner)
    else:
        assert all(map(math.isfinite, SC.grid_source(machine, corner).z1_pu))


def test_a_grid_source_on_a_dead_bus_is_no_grid_and_supplies_nothing():
    import pandapower as pp

    camp = build_campus(_gfl_bess())
    net = copy.deepcopy(camp.net)
    spare = pp.create_bus(net, 110.0, name="SPARE", in_service=False)
    data = dict(s_sc_min_mva=1e3, rx_min=0.1, s_sc_max_mva=2e3, rx_max=0.1)
    pp.create_ext_grid(net, spare, name="GRID2", **data)
    ids = SC.dispatch_ids(dataclasses.replace(camp, net=net), "x")
    assert [g.bus for g in ids.grids] == [1]  # in service, but on a dead bus
    net.ext_grid.loc[net.ext_grid["name"] != "GRID2", "in_service"] = False
    with pytest.raises(ContractError, match="no in-service grid source supplies"):
        SC.dispatch_ids(dataclasses.replace(camp, net=net), "x")
