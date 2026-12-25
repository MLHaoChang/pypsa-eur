# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
DC 47 issue 83: a machine's ZX in every RAW is the X''d of its GENROU or GENSAL
record in the .dyr written beside it. Both files are parsed here by hand and
compared as printed.
"""

import copy
import hashlib
import json

import pytest

from gridspine.drivers.planning import CASE39_F_HZ
from gridspine.handoff import campus_bundle as CB
from gridspine.handoff import dyr_writer as DW
from gridspine.handoff import psse_pack as PP
from gridspine.handoff.psse_system_cases import not_held
from gridspine.handoff.raw_writer import write_raw
from gridspine.ingest.campus import build_campus
from gridspine.ingest.pandapower_source import load_case39, load_case39_res
from gridspine.ingest.psse_import import read_psse
from gridspine.readback.pack import read_manifest
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_bundle import bundle, snapshot  # noqa: F401 (fixtures)
from tests.gridspine.test_island_flow import rows, spec
from tests.gridspine.test_psse_pack import PLANT, _gfl_bess, _write
from tests.gridspine.test_psse_pack_system_cases import (
    _section,
    campus_at,
    hour_of,
    sys_case,
)

#: values of a GENROU and a GENSAL record, and X''d's place in it, by hand
LAYOUT = {"GENROU": (14, 10), "GENSAL": (12, 8)}


def raw_machines(text):
    """``{(bus, id): (MBASE, ZR, ZX, STAT)}``, a number kept as printed."""
    # I, ID, PG, QG, QT, QB, VS, IREG, (NREG in v35,) MBASE, ZR, ZX, RT, XT, GTAP, STAT
    out, k = {}, int(text.split(",")[2].strip() == "35")
    for f in _section(text, "GENERATOR"):
        out[int(f[0]), f[1]] = (float(f[8 + k]), f[9 + k], f[10 + k], f[14 + k])
    return out


def dyr_xdpp(text):
    out = {}
    for ln in text.splitlines():
        p = ln.split("'")
        if len(p) > 3 and p[1] in LAYOUT:
            n, at = LAYOUT[p[1]]
            values = p[4].replace("/", " ").split()
            assert len(values) == n
            out[int(p[0]), p[3].strip()] = values[at]
    return out


def two_gensets(**island):
    """GEN1 and GEN2 on one bus with their own X''d and bases."""
    s = _gfl_bess()
    units = s["campus"]["units"]
    units["GEN1"]["island"].update(island)
    units["GEN2"] = copy.deepcopy(units["GEN1"])
    units["GEN1"]["xd_pp"] = {"value": 0.23, "source": "datasheet"}
    units["GEN2"]["xd_pp"] = {"value": 0.31, "source": "datasheet"}
    units["GEN2"]["s_mva"] = {"value": 14.0, "source": "datasheet"}
    return s


def hour(r, off=()):
    r = r.copy()
    g2 = r[r["unit_id"] == "GEN1"].assign(unit_id="GEN2")
    r = type(r)(r.to_dict("records") + g2.to_dict("records"))
    r.loc[r["unit_id"].isin(off), "status"] = 0
    r.loc[r["unit_id"].isin(off), "p_mw"] = 0.0
    return r


@pytest.fixture(scope="module", params=["reciprocating", "combined_cycle"])
def campus_files(request, tmp_path_factory):
    """Every RAW of a campus bundle with a pack and dispatch points, and its .dyr."""
    camp = build_campus(two_gensets(prime_mover=request.param))
    b = CB.export_campus_bundle(
        tmp_path_factory.mktemp("zx"),
        camp,
        hour(rows()),
        "h18",
        system_cases=[
            sys_case("load_step", case_id="a", target=(3, "1")),
            sys_case("load_step", case_id="b", point="night", target=(3, "1")),
        ],
        dispatch_rows={
            "peak": hour_of(hour(rows())),
            "night": hour_of(hour(rows(), off=["GEN2"]), "night"),
        },
    )
    case, pack = b.path.name, b.path / PP.SUBDIR
    dyr, pack_dyr = b.path / f"{case}.dyr", pack / f"{case}.dyr"
    return {
        "bundle": (b.path / f"{case}.raw", dyr),
        "pack": (pack / f"{case}.raw", pack_dyr),
        "peak": (pack / "dp_peak.raw", pack_dyr),
        "night": (pack / "dp_night.raw", pack_dyr),
    }


@pytest.mark.parametrize("which", ["bundle", "pack", "peak", "night"])
def test_each_gensets_zx_is_the_xdpp_of_its_own_record(campus_files, which):
    raw, dyr = campus_files[which]
    machines, xdpp = raw_machines(raw.read_text()), dyr_xdpp(dyr.read_text())
    gensets = {k for k in machines if k in xdpp}
    assert gensets == set(xdpp) and len(gensets) >= 2
    assert {bus for bus, _ in gensets} == {3}  # on one bus: the id tells them apart
    assert {k: machines[k][2] for k in gensets} == xdpp  # as printed
    assert sorted(set(xdpp.values())) == ["0.23000", "0.31000"]
    assert all(machines[k][0] != 100.0 for k in gensets)
    assert {m[1] for m in machines.values()} == {"0.00000"}
    # the grid (1), the BESS and the PV (2) have no such record
    rest = {k: m[2] for k, m in machines.items() if k not in gensets}
    assert rest == dict.fromkeys([(1, "1"), (2, "1"), (2, "2")], "0.15000")


def test_a_genset_out_of_service_keeps_its_xdpp(campus_files):
    machines = raw_machines(campus_files["night"][0].read_text()).values()
    # GEN2, both of its machines as a combined-cycle unit
    assert {zx for _mbase, _zr, zx, stat in machines if stat == "0"} == {"0.31000"}


def test_the_case39_bundles_machines_have_their_own_xdpp(bundle):  # noqa: F811
    (raw,), (dyr,) = bundle.glob("*.raw"), bundle.glob("*.dyr")
    machines, xdpp = raw_machines(raw.read_text()), dyr_xdpp(dyr.read_text())
    assert len(xdpp) >= 9 and len(set(xdpp.values())) > 1
    for k, m in machines.items():
        assert m[1:3] == ("0.00000", xdpp.get(k, "0.15000")), k
    assert set(xdpp) <= set(machines) and set(machines) - set(xdpp)


def test_the_importer_reads_the_xdpp_back(campus_files):
    raw, dyr = campus_files["pack"]
    got = read_psse([raw], {}).network.generators["source_x_pu"].to_dict()
    want = {
        f"Gen MV{b - 1} {i}": float(v)
        for (b, i), v in dyr_xdpp(dyr.read_text()).items()
    }
    others = {"Gen PCC 1": 0.15, "Gen MV1 1": 0.15, "Gen MV1 2": 0.15}
    assert got == {**want, **others}


# --- the map and the writer ---------------------------------------------------------------


def _line(model, n, at, value="0.27000"):
    cons = [f"{i}.50000" for i in range(1, n + 1)]
    cons[at] = value
    return f"    7 '{model}' '2 ' " + " ".join(cons) + " /"


@pytest.mark.parametrize("model", sorted(LAYOUT))
def test_the_map_reads_xdpp_and_nothing_else(model):
    lines = [
        "    7 'GENCLS' '1 '    0.00000   0.00000 /",
        _line(model, *LAYOUT[model]),
        "    7 'SEXS' '2 '    0.10000  10.00000 100.00000   0.10000   0.00000   5.00000 /",
        "    8 'REGCA1' '1 '     1    0.90000   0.02000",
        "   10.00000   0.90000 /",
    ]
    assert DW.source_reactances(lines) == {(7, "2"): 0.27}


def test_every_synchronous_model_states_an_xdpp():
    # a model added to DYR_CONS needs one, or a stated rule of its own
    assert {m: ("xd_pp" in cons) for m, cons in DW.DYR_CONS.items()} == {
        "GENROU": True,
        "GENSAL": True,
    }


def test_a_synchronous_model_without_an_xdpp_is_refused(monkeypatch):
    monkeypatch.setitem(DW.DYR_CONS, "GENTRA", ("t_do_p", "h_s", "d", "xd"))
    with pytest.raises(ContractError, match=r"GENTRA at bus 7, id '2'.*no X''d"):
        DW.source_reactances(["    7 'GENTRA' '2 ' 5.0 3.0 0.0 1.8 /"])


def test_a_record_is_read_as_psse_reads_it():
    """Over several lines, with a remark after the slash that holds a quote."""
    head, _, tail = _line("GENSAL", 12, 8).partition("1.50000 ")
    lines = [head, "  1.50000 " + tail + " unit 2's own record"]
    assert DW.source_reactances(lines) == {(7, "2"): 0.27}
    with pytest.raises(ContractError, match="no '/' before the end"):
        DW.source_reactances([head])


@pytest.mark.parametrize("n", [11, 13])
def test_a_record_of_another_length_is_refused(n):
    with pytest.raises(
        ContractError, match=rf"GENSAL at bus 7, id '2': {n} values, not 12"
    ):
        DW.source_reactances([_line("GENSAL", n, 8)])


def test_two_synchronous_records_of_one_machine_are_refused():
    with pytest.raises(ContractError, match="bus 7, id '2': two synchronous records"):
        DW.source_reactances([_line("GENSAL", 12, 8), _line("GENROU", 14, 10)])


@pytest.mark.parametrize(
    "bad", [float("nan"), float("inf"), 0.0, -0.2, 4e-6, None, True, "0.2"]
)
def test_a_reactance_the_raw_cannot_print_above_zero_is_refused(tmp_path, bad):
    with pytest.raises(ContractError, match=r"bus 3, id '1': X''d .* prints as"):
        write_raw(campus_at().net, tmp_path / "x.raw", xdpp={(3, "1"): bad})
    assert not (tmp_path / "x.raw").exists()


@pytest.mark.parametrize("key", [(3, "2"), (9, "1")])
def test_a_reactance_of_no_machine_is_refused(tmp_path, key):
    with pytest.raises(
        ContractError, match=rf"X''d given for \[\({key[0]}, '{key[1]}'\)\]"
    ):
        write_raw(campus_at().net, tmp_path / "x.raw", xdpp={(3, "1"): 0.2, key: 0.2})
    assert not (tmp_path / "x.raw").exists()


@pytest.mark.parametrize(
    "load, title, sha256",
    [  # as origin/master 4ac43655 writes them (computed there and on this branch)
        (
            load_case39,
            "case39 UC dispatch hour 7",  # planning.py's call
            "0acfa37e40c6ba103e9a0c5c37f338e84cc09bdf9118fc10d410077e53297bd2",
        ),
        (
            load_case39_res,
            "case39_res UC dispatch hour 7",  # year_study.py's call
            "dc2e4d8db4328addb8b1c03a2b8e6d47bbccc2baf500e07b5f7bc537a3771036",
        ),
    ],
    ids=["planning", "year_study"],
)
def test_a_raw_without_the_map_keeps_masters_bytes(tmp_path, load, title, sha256):
    write_raw(load(), tmp_path / "x.raw", title=title, f_hz=CASE39_F_HZ)
    assert hashlib.sha256((tmp_path / "x.raw").read_bytes()).hexdigest() == sha256


@pytest.mark.parametrize("version", [33, 35])
def test_only_the_named_machines_zx_moves(tmp_path, version):
    net = campus_at().net
    write_raw(net, tmp_path / "a.raw", version=version)
    write_raw(net, tmp_path / "b.raw", version=version, xdpp={(3, "1"): 0.226})
    a, b = ((tmp_path / f"{n}.raw").read_text().splitlines() for n in "ab")
    ((was, now),) = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
    assert now == was.replace("0.00000,0.15000", "0.00000,0.22600", 1)
    assert was.startswith("3,'1 '")


# --- what the pack says ---------------------------------------------------------------------


def test_only_zr_stays_assumed_for_a_machine_with_its_xdpp():
    camp = campus_at(hour(rows()), two_gensets())
    held = {
        n["element"].split(" ")[0]: n
        for n in not_held(camp, {(3, "1"): 0.23})
        if n["field"].startswith("ZR")
    }
    rx = camp.params.set_index(["element", "param"])["value"]["GEN1", "rx_sc"]
    assert held["GEN1"]["field"] == "ZR" and held["GEN1"]["handling"] == "assumed"
    assert held["GEN1"]["reason"] == (
        f"assumed 0; the pack's .seq has R = rx_sc X''d = {rx * 0.23:g} pu for this machine"
    )
    for name in ("GEN2", "BESS1", "PV1"):  # no record: 0.15 pu, still assumed
        assert held[name]["field"] == "ZR, ZX", name
        assert held[name]["reason"].startswith("assumed 0 and 0.15 pu on "), name
    assert held["GRID"]["handling"] == "replaced by each script"


def test_the_readme_states_the_rule_its_source_and_the_open_saturation(campus_files):
    text = (campus_files["pack"][0].parent / "README.md").read_text()
    assert "Model Development Procedure Manual v9.0, XSOURCE Table" in text
    assert "the campus does not state whether it is the saturated or the" in text
    assert "GEN1 (bus 3, id '1') ZR: assumed 0;" in text
    assert "GEN1 (bus 3, id '1') ZR, ZX" not in text


def test_a_pack_without_system_cases_states_it_too_and_one_without_a_genset_does_not(
    tmp_path,
):
    _hc, m, out = _write(tmp_path / "a", None)
    assert m["raw_genset_zx"] == [{"bus": 3, "id": "1", "zx_pu": 0.15}]
    assert PP.ZX_NOTE in (out / "README.md").read_text()
    s = spec()
    del s["campus"]["units"]["GEN1"]
    r = rows()
    camp = build_campus(s)
    b = CB.export_campus_bundle(tmp_path / "b", camp, r[r["unit_id"] != "GEN1"], "h18")
    pack = b.path / PP.SUBDIR
    assert "raw_genset_zx" not in json.loads((pack / "manifest.json").read_text())
    assert "Genset source impedance" not in (pack / "README.md").read_text()


def test_a_pack_with_the_old_zx_is_still_read(tmp_path, monkeypatch):
    """As master wrote it: ZX 0.15 beside X''d 0.22, no word of it in the manifest."""
    monkeypatch.setattr(PP, "source_reactances", lambda lines: {})
    s = spec()
    s["campus"]["units"]["GEN1"]["xd_pp"]["value"] = 0.22
    _hc, m, out = _write(tmp_path, s, plant=PLANT)
    raw, dyr = next(out.glob("*.raw")), next(out.glob("*.dyr"))
    assert raw_machines(raw.read_text())[3, "1"][2] == "0.15000"
    assert dyr_xdpp(dyr.read_text())[3, "1"] == "0.22000"
    assert "raw_genset_zx" not in m and read_manifest(out) == m
