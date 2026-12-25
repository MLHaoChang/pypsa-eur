# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The PSS/E files of a campus hour hold it after the study's reactive correction.

Oracle: the .raw read back by the importer (its own parser, a PyPSA network)
has the bus voltages and the PCC Q of the study's own corrected load flow
(pandapower, ``solve_cases(setpoints=...)``), which is inside the Q band.
"""

import json

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.handoff import campus_bundle as CB
from gridspine.handoff.harmonic_filter_export import FilterBranch
from gridspine.handoff.hour_reactive import HourReactive, reactive_manifest
from gridspine.handoff.psse_pack import SUBDIR
from gridspine.static.campus_flow import solve_cases
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from tests.gridspine.test_island_flow import rows
from tests.gridspine.test_raw_shunts import campus, fixed, raw_voltages


def corrected(limit, steps=(0, 0, 0)):
    camp = campus(list(steps))
    r = reactive_need(camp, rows(), ReactiveRequirement(limit, "clause", "source"))
    assert r.converged
    return camp, r


@pytest.mark.parametrize("limit", [0.5, 4.0])
def test_the_raw_read_back_is_the_corrected_load_flow(tmp_path, limit):
    camp, r = corrected(limit)
    held = HourReactive(r.setpoints, r.q_comp_mvar)
    b = CB.export_campus_bundle(tmp_path, camp, rows(), "h18", reactive=held)
    want = solve_cases(camp, rows(), setpoints=r.setpoints)["intact"]
    before = solve_cases(camp, rows())["intact"]
    assert abs(want.pcc_q_mvar) < abs(before.pcc_q_mvar) - 1
    voltages = dict(zip(want.bus["bus"], want.bus["vm_pu"]))
    for raw in (b.path / f"{b.path.name}.raw", *(b.path / SUBDIR).glob("*.raw")):
        got = raw_voltages(raw)
        for bus, vm in voltages.items():
            assert got[bus] == pytest.approx(vm, abs=2e-5), (raw.name, bus)
        steps = [d["steps"] for d in r.dispatch.values()]
        assert fixed(raw)["active"].tolist() == [k > 0 for k in steps]


def test_the_emt_files_hold_the_corrected_hour_and_no_longer_miss_it(tmp_path):
    camp, r = corrected(4.0)
    held = {**r.setpoints, "shunt_step": {**r.setpoints["shunt_step"], "CAP1": 2}}
    for name, reactive in (("after", HourReactive(held)), ("before", HourReactive())):
        b = CB.export_campus_bundle(
            tmp_path / name, camp, rows(), "h18", reactive=reactive
        )
        emt = b.path / "emt"
        units = pd.read_csv(emt / "network/injections.csv").set_index("name")
        shunts = pd.read_csv(emt / "network/shunts.csv").set_index("name")
        q, step = units["q_mvar [Mvar]"], shunts["step [-]"]
        missing = pd.read_csv(emt / "to_be_supplied.csv")
        missing = set(missing.loc[missing["param"].isin(["q_mvar", "step"]), "element"])
        text = (emt / "README.md").read_text()
        if name == "after":
            assert {u: q[u] for u in held["sgen_q"]} == pytest.approx(held["sgen_q"])
            assert step.to_dict() == held["shunt_step"]
            assert not missing and "after the study's reactive correction" in text
        else:
            assert q[list(held["sgen_q"])].isna().all() and step.isna().all()
            assert missing == {*held["sgen_q"], *held["shunt_step"]}
            assert "holds P and status only" in text


def test_both_readmes_name_the_hour_and_the_dispatch(tmp_path):
    camp, r = corrected(0.5)
    b = CB.export_campus_bundle(
        tmp_path, camp, rows(), "p1_h18", reactive=HourReactive(r.setpoints, 1.25)
    )
    for where in (b.path, b.path / SUBDIR):
        text = (where / "README.md").read_text()
        man = json.loads((where / "manifest.json").read_text())["reactive"]
        assert man["state"] == "after"
        assert man["converters_mvar"] == r.setpoints["sgen_q"]
        assert man["steps"] == r.setpoints["shunt_step"]
        assert "This case is hour p1_h18 after reactive correction" in text
        assert "1.25 Mvar (capacitive) are missing. They are in no file." in text
        for unit in r.setpoints["sgen_q"]:
            assert f"- {unit}: " in text


def test_an_hour_inside_the_band_says_that_it_needed_none():
    def text(short=0.0, **setpoints):
        return reactive_manifest("h18", HourReactive(setpoints, short))["reactive"][
            "text"
        ]

    none = "None was needed"
    assert none in text(sgen_q={}, shunt_step={"CAP1": 0})
    assert none not in text(sgen_q={"PV": -1.0}, shunt_step={"CAP1": 0})
    assert none not in text(sgen_q={}, shunt_step={"CAP1": 1})
    assert none not in text(1.0, sgen_q={}, shunt_step={})
    moved = text(sgen_q={}, shunt_step={}, trafo_tap={"T1": 0})
    assert none not in moved and "tap positions" in moved
    assert "tap positions" not in text(sgen_q={}, shunt_step={})


def test_the_taps_the_study_moved_are_in_the_case_and_named(tmp_path):
    camp, r = corrected(0.5)
    trafo = camp.net.trafo.iloc[0]
    held = {**r.setpoints, "trafo_tap": {trafo["name"]: 2}}
    b = CB.export_campus_bundle(
        tmp_path, camp, rows(), "h18", reactive=HourReactive(held)
    )
    assert f"- {trafo['name']}: tap position 2" in (b.path / "README.md").read_text()
    want = solve_cases(camp, rows(), setpoints=held)["intact"]
    got = raw_voltages(b.path / f"{b.path.name}.raw")
    for bus, vm in zip(want.bus["bus"], want.bus["vm_pu"]):
        assert got[bus] == pytest.approx(vm, abs=2e-5), bus


def test_without_a_dispatch_the_files_say_before_and_why(tmp_path):
    camp, _ = corrected(0.5)
    b = CB.export_campus_bundle(
        tmp_path, camp, rows(), "h18", reactive=HourReactive(why="Run it again.")
    )
    for where in (b.path, b.path / SUBDIR):
        text = (where / "README.md").read_text()
        assert "hour h18 before reactive correction" in text
        assert "give 0 Mvar. Run it again." in text
        man = json.loads((where / "manifest.json").read_text())["reactive"]
        assert set(man) == {"state", "text", "why"} and man["state"] == "before"


def test_a_harmonic_filter_is_named_on_top_of_the_hour(tmp_path):
    camp, r = corrected(4.0)
    ten = FilterBranch("F1", "MV2", 20.0, "single-tuned", 10.0, 0.5, 40.0, 4.0, None, 0)
    for name, reactive in (("a", HourReactive(r.setpoints)), ("b", HourReactive())):
        b = CB.export_campus_bundle(
            tmp_path / name,
            camp,
            rows(),
            "h18",
            reactive=reactive,
            filter_branches=(ten,),
        )
        held = json.loads((b.path / "manifest.json").read_text())["reactive"]
        assert held["filters"] == [{"name": "F1", "bus": "MV2", "q_mvar": 10.0}]
        said = "comes on top of this hour: F1 at MV2 (10.00 Mvar)"
        assert said in held["text"] and "is not the study's" in held["text"]
        assert held["text"] in (b.path / "README.md").read_text()
        # these two are written without the filter
        for pack in (SUBDIR, "emt"):
            assert (
                "on top of this hour" not in (b.path / pack / "README.md").read_text()
            )


def store(path, **change):
    (path / cs.CAMPUS_MANIFEST).write_text(json.dumps({"campus_sha256": "own"}))
    entry = {
        "period": 1,
        "hour": 18,
        "campus_sha256": "own",
        "rows": cs._rows_key(rows()),
        "converged": True,
        "setpoints": {"sgen_q": {"X": 1.0}, "shunt_step": {}},
        "not_installed_mvar": 0.5,
    }
    (path / cs.REACTIVE_DISPATCH_JSON).write_text(json.dumps([entry | change]))


def test_a_gap_inside_the_checks_own_tolerance_is_none():
    for mvar, held in ((0.004, 0.0), (-0.5, -0.5)):
        r = reactive_manifest("h18", HourReactive({}, mvar))["reactive"]
        assert r["not_installed_mvar"] == held
        assert ("missing" in r["text"]) is (held != 0)


def test_the_stored_dispatch_is_used_for_its_own_hour_and_dispatch_only(tmp_path):
    held = cs.hour_reactive(tmp_path, 1, 18, rows())
    assert held.setpoints is None and "Run the study again" in held.why
    store(tmp_path)
    held = cs.hour_reactive(tmp_path, 1, 18, rows().iloc[::-1])
    assert (held.setpoints["sgen_q"], held.not_installed_mvar) == ({"X": 1.0}, 0.5)
    other = rows()
    other.loc[other.index[0], "p_mw"] += 1.0
    off = rows()
    off.loc[off.index[0], "status"] = 1 - off["status"].iloc[0]
    for args in ((1, 19, rows()), (2, 18, rows()), (1, 18, other), (1, 18, off)):
        held = cs.hour_reactive(tmp_path, *args)
        assert held.setpoints is None and "does not cover this hour" in held.why
    for mine, stored in (("own", "another campus file"), (None, None)):
        store(tmp_path, campus_sha256=stored)
        (tmp_path / cs.CAMPUS_MANIFEST).write_text(json.dumps({"campus_sha256": mine}))
        held = cs.hour_reactive(tmp_path, 1, 18, rows())
        assert held.setpoints is None and "does not cover this hour" in held.why
    store(tmp_path, converged=False)
    assert "no solution" in cs.hour_reactive(tmp_path, 1, 18, rows()).why


def test_a_sized_run_hands_both_tools_the_corrected_hour(tmp_path):
    from tests.gridspine.test_harmonics_campus import _hub, _run

    run, _ = _run(tmp_path, _hub())
    cs.rank_campus(run, k=1)
    cs.size_campus(run, pf=0.999)
    checked = pd.read_csv(run / cs.REACTIVE_CSV)
    checked = checked.merge(
        cs.study_hours(run)[["period", "hour"]]
    )  # the others are not kept
    row = checked[~checked["compliant_without"]].iloc[0]
    where = (int(row["period"]), int(row["hour"]))
    (psse,), (pf,) = (
        cs.psse_campus(run, [where]),
        cs.powerfactory_campus(run, [where]),
    )
    hourly, _ = cs.campus_tables(run)
    own = hourly[(hourly["period"] == where[0]) & (hourly["hour"] == where[1])]
    held = cs.hour_reactive(run, *where, own)
    assert held.setpoints and any(held.setpoints["sgen_q"].values())
    flow = solve_cases(cs.load_run_campus(run), own, setpoints=held.setpoints)["intact"]
    want = dict(zip(flow.bus["bus"], flow.bus["vm_pu"]))
    if not held.not_installed_mvar:
        assert flow.pcc_q_mvar == pytest.approx(row["q_final_mvar"], abs=1e-6)
    manifests = [
        json.loads((p / "manifest.json").read_text())["reactive"]
        for p in (psse.path, pf)
    ]
    assert manifests[0] == manifests[1] and manifests[0]["state"] == "after"
    got = raw_voltages(psse.path / f"{psse.path.name}.raw")
    lf = pd.read_csv(pf / "lf_bus.csv").set_index("bus")["vm_pu"]
    for bus, vm in want.items():
        assert got[bus] == pytest.approx(vm, abs=2e-5)
        assert lf[bus] == pytest.approx(vm, abs=1e-6)

    # the filter's Mvar is in both tools' files, on top of the same corrected hour
    bus = cs.load_run_campus(run).net.bus.iloc[-1]
    x_c = bus["vn_kv"] ** 2 / 10.0 + 1.0
    ten = FilterBranch(
        *("F1", bus["name"], bus["vn_kv"], "single-tuned"),
        *(10.0, 0.0, x_c, 1.0, None, 0.0),
    )
    (psse,), (pf,) = (
        cs.psse_campus(run, [where], filter_branches=(ten,)),
        cs.powerfactory_campus(run, [where], filter_branches=(ten,)),
    )
    for p in (psse.path, pf):
        text = json.loads((p / "manifest.json").read_text())["reactive"]["text"]
        assert f"F1 at {bus['name']} (10.00 Mvar)" in text

    # the folder prepared again from another campus file: the study corrected the hours of the first
    network = json.loads((run / cs.CAMPUS_MANIFEST).read_text())["network_path"]
    spec = yaml.safe_load((run / cs.CAMPUS_YAML).read_text())
    for unit in spec["campus"]["units"].values():
        if unit["kind"] == "load":
            unit["pf"] = {"value": 0.8, "source": "assumed"}
    cs.prepare_campus(run, spec, network)
    cs.rank_campus(run, k=1)
    (psse,), (pf,) = (
        cs.psse_campus(run, [where]),
        cs.powerfactory_campus(run, [where]),
    )
    for p in (psse.path, pf):
        held = json.loads((p / "manifest.json").read_text())["reactive"]
        assert held["state"] == "before" and "Run the study again" in held["why"]
