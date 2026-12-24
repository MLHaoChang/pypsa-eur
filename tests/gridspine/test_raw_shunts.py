"""
Capacitor banks and shunt reactors in the PSS/E files of a campus hour.

Oracles:
* voltages: the .raw, read back by the importer (its own parser, a PyPSA network), has the bus voltages of the
  campus's own load flow (pandapower) of that hour, and they differ from those without the banks;
* values: GL and BL by hand, at 1.0 pu of the bus, for the steps that are in;
* nothing is silent: a bank with no step in is written off, and both READMEs and manifests name every bank.
"""

import copy
import json

import pandapower as pp
import pytest

from gridspine.handoff import campus_bundle as CB
from gridspine.handoff.psse_pack import SUBDIR
from gridspine.handoff.raw_writer import raw_shunts, write_raw
from gridspine.ingest.campus import build_campus
from gridspine.ingest.psse_import import read_psse
from gridspine.static.campus_flow import apply_hour
from tests.gridspine.test_island_flow import rows, spec


def tagged(v):
    return {"value": v, "source": "assumed"}


def campus(steps):
    s = copy.deepcopy(spec())
    bus = build_campus(s).net.bus["name"].iloc[-1]
    s["campus"]["compensation"] = [
        {
            "name": "CAP1",
            "bus": bus,
            "kind": "capacitor_bank",
            "q_mvar": tagged(6.0),
            "steps": 3,
        },
        {
            "name": "CAP2",
            "bus": bus,
            "kind": "capacitor_bank",
            "q_mvar": tagged(4.0),
            "steps": 1,
        },
        {"name": "REA1", "bus": bus, "kind": "shunt_reactor", "q_mvar": tagged(3.0)},
    ]
    camp = build_campus(s)
    camp.net.shunt["step"] = steps
    return camp


def fixed(path):
    sh = read_psse([path], {}).network.shunt_impedances
    return sh[sh["shunt_kind"] == "fixed"]


def raw_voltages(path):
    n = read_psse([path], {}).network
    # PyPSA 1.1.2 counts a shunt that is off in its power flow; the file's status says that it is off
    n.remove("ShuntImpedance", n.shunt_impedances.index[~n.shunt_impedances["active"]])
    assert n.pf()["converged"].to_numpy().all()
    return n.buses_t.v_mag_pu.iloc[0]


@pytest.mark.parametrize("steps", [[2, 0, 0], [0, 0, 1], [3, 1, 1], [0, 0, 0]])
def test_the_raw_read_back_has_the_voltages_of_the_hours_load_flow(tmp_path, steps):
    camp = campus(steps)
    camp.net.shunt["p_mw"] = [0.02, 0.01, 0.3]
    b = CB.export_campus_bundle(tmp_path, camp, rows(), "h18")
    hour = copy.deepcopy(camp)
    apply_hour(hour, rows())
    pp.runpp(hour.net, calculate_voltage_angles=True)
    want = dict(zip(hour.net.bus["name"], hour.net.res_bus["vm_pu"]))
    for raw in (b.path / f"{b.path.name}.raw", *(b.path / SUBDIR).glob("*.raw")):
        got = raw_voltages(raw)
        for bus, vm in want.items():
            assert got[bus] == pytest.approx(vm, abs=2e-5), (raw.name, bus)
    if any(steps):
        bare = copy.deepcopy(hour.net)
        bare.shunt["in_service"] = False
        pp.runpp(bare, calculate_voltage_angles=True)
        assert abs(bare.res_bus["vm_pu"] - hour.net.res_bus["vm_pu"]).max() > 1e-3


def test_the_record_holds_the_steps_that_are_in_at_the_buss_voltage():
    camp = campus([2, 0, 1])
    net = camp.net
    net.shunt["p_mw"] = [0.02, 0.01, 0.3]
    kv = net.bus.at[net.shunt["bus"].iloc[0], "vn_kv"]
    net.shunt.loc[net.shunt["name"] == "REA1", "vn_kv"] = kv * 1.1
    cap, off, rea = raw_shunts(net)
    assert (cap.id, cap.on, cap.steps, cap.max_steps) == ("1", True, 2, 3)
    assert (cap.gl_mw, cap.bl_mvar) == pytest.approx((0.04, 4.0))
    assert (off.id, off.on, off.gl_mw, off.bl_mvar) == (
        "2",
        False,
        pytest.approx(0.01),
        pytest.approx(4.0),
    )
    assert (rea.id, rea.on) == ("3", True)
    assert (rea.gl_mw, rea.bl_mvar) == pytest.approx((0.3 / 1.21, -3.0 / 1.21))
    net.shunt["in_service"] = False
    assert [s.on for s in raw_shunts(net)] == [False, False, False]


def test_a_bank_out_of_service_keeps_its_status_in_the_file(tmp_path):
    camp = campus([2, 0, 1])
    camp.net.shunt.loc[camp.net.shunt["name"] == "CAP1", "in_service"] = False
    write_raw(camp.net, tmp_path / "c.raw")
    sh = fixed(tmp_path / "c.raw")
    assert sh["active"].tolist() == [False, False, True]


def test_a_name_cannot_break_the_record(tmp_path):
    camp = campus([1, 1, 1])
    camp.net.shunt["name"] = ["CAP\n1", None, float("nan")]
    write_raw(camp.net, tmp_path / "c.raw")
    assert [s.comment for s in raw_shunts(camp.net)] == ["CAP 1", "shunt_1", "shunt_2"]
    assert len(fixed(tmp_path / "c.raw")) == 3


def test_both_readmes_and_manifests_name_every_bank(tmp_path):
    b = CB.export_campus_bundle(tmp_path, campus([2, 0, 1]), rows(), "h18")
    for where in (b.path, b.path / SUBDIR):
        readme = (where / "README.md").read_text()
        man = json.loads((where / "manifest.json").read_text())["shunts"]
        assert [(s["name"], s["on"]) for s in man["records"]] == [
            ("CAP1", True),
            ("CAP2", False),
            ("REA1", True),
        ]
        assert (
            "- CAP1: bus " in readme
            and "on, 2 of 3 steps in, GL 0 MW, BL 4 Mvar" in readme
        )
        assert "- CAP2: bus " in readme and "off (status 0), 0 of 1 steps in" in readme
        assert "BL -3 Mvar" in readme
        assert (
            "before any reactive correction" in readme
            and "the .dgs file does not hold the active power" in readme
        )


def test_a_campus_without_a_bank_says_nothing_of_them(tmp_path):
    b = CB.export_campus_bundle(tmp_path, build_campus(spec()), rows(), "h18")
    for where in (b.path, b.path / SUBDIR):
        assert "Capacitor banks" not in (where / "README.md").read_text()
        assert "shunts" not in json.loads((where / "manifest.json").read_text())
