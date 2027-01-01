# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Check design rows against what the app actually writes, without solving."""

from dataclasses import replace
from pathlib import Path

import pandapower as pp
import pytest
import yaml

from gridspine.handoff.dgs_writer import write_dgs
from gridspine.handoff.raw_writer import write_raw
from gridspine.ingest.campus import load_campus
from gridspine.ingest.dgs_parse import parse_dgs
from gridspine.ingest.psse_raw_parse import read_raw
from gridspine.readback.case_equipment import (
    Expected,
    compare,
    equipment_of_dgs,
    equipment_of_raw,
)

FORMATS = (33, 35, 36, "dgs")


def _written(net, fmt, tmp_path):
    case = tmp_path / f"case.{fmt}"
    if fmt == "dgs":
        write_dgs(net, case)
        return equipment_of_dgs(parse_dgs(case))
    write_raw(net, case, version=fmt)
    return equipment_of_raw(read_raw(case))


@pytest.fixture
def design():
    expected = (
        Expected("G1", "GEN_BUS", "machine", 10, 8, True),
        Expected("G2", "GEN_BUS", "machine", 10, 8, True),
        Expected("G3", "GEN_BUS", "machine", 12, 8, False),
        Expected("load", "Spare Bus", "load", None, 3, True),
    )
    net = pp.create_empty_network()
    gen_bus = pp.create_bus(net, 20, name="GEN_BUS")
    spare = pp.create_bus(net, 20, name="Spare Bus")
    grid = pp.create_bus(net, 20, name="PCC")
    pp.create_ext_grid(
        net,
        grid,
        name="GRID",
        s_sc_min_mva=100,
        s_sc_max_mva=200,
        rx_min=0.1,
        rx_max=0.1,
    )
    pp.create_gen(net, gen_bus, 8, name="G1", sn_mva=10)
    pp.create_sgen(net, gen_bus, 8, name="G2", sn_mva=10)
    pp.create_sgen(net, gen_bus, 8, name="G3", sn_mva=12, in_service=False)
    pp.create_load(net, spare, 6, name="load", scaling=0.5)
    return expected, net, gen_bus, spare


@pytest.mark.parametrize("fmt", FORMATS)
def test_export_matches_frozen_design(fmt, design, tmp_path):
    expected, net, _, _ = design
    result = compare(expected, _written(net, fmt, tmp_path))
    assert result.ok and result.compared == 4 and not result.findings
    assert any("PCC" in name or "GRID" in name for name in result.not_compared)
    assert result.rating_not_compared == ("load",)
    assert result.rating_tolerance_mva == 0.01
    assert result.power_tolerance_mw == (0 if fmt == "dgs" else 0.001)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize(
    ("edit", "finding_kind", "values"),
    [
        ("rating", "other_rating", (10, 12.5, "MVA")),
        ("power", "other_power", (3, 6, "MW")),
        ("status", "other_status", (False, True, "in service")),
        ("missing", "missing", None),
        ("extra", "not_expected", None),
        ("bus", "other_bus", ("GEN_BUS", "Spare Bus", "bus")),
    ],
)
def test_one_network_edit_changes_one_equipment_fact(
    fmt, edit, finding_kind, values, design, tmp_path
):
    expected, net, gen_bus, spare = design
    if edit == "rating":
        net.sgen.loc[0, "sn_mva"] = 12.5
    elif edit == "power":
        net.load.loc[0, "scaling"] = 1.0
    elif edit == "status":
        net.sgen.loc[1, "in_service"] = True
    elif edit == "missing":
        net.sgen.drop(index=0, inplace=True)
    elif edit == "extra":
        pp.create_sgen(net, gen_bus, 9, name="extra", sn_mva=15)
    elif edit == "bus":
        net.sgen.loc[1, "bus"] = spare

    found = _written(net, fmt, tmp_path)
    result = compare(expected, found)
    assert not result.ok and not result.undecided
    if edit == "bus" and fmt != "dgs":
        assert {f.kind for f in result.findings} == {"missing", "not_expected"}
        assert len(result.findings) == 2
    else:
        (finding,) = result.findings
        assert finding.kind == finding_kind
        if values:
            assert (finding.design, finding.file, finding.unit) == values
        else:
            side = finding.design if edit == "missing" else finding.file
            assert side.mva == (10 if edit == "missing" else 15)
    assert compare(reversed(expected), found) == result


def test_an_empty_design_and_export_does_not_pass(tmp_path):
    net = pp.create_empty_network()
    pp.create_bus(net, 20, name="PCC")
    result = compare([], _written(net, 33, tmp_path))
    assert not result.ok and result.compared == 0


@pytest.mark.parametrize("fmt", (35, "dgs"))
def test_without_rating_reports_what_writer_filled(fmt, design, tmp_path):
    expected, net, _, _ = design
    expected = (expected[0], replace(expected[1], mva=None), *expected[2:])
    net.sgen.loc[0, "sn_mva"] = float("nan")
    found = _written(net, fmt, tmp_path)
    result = compare(expected, found)
    assert result.ok and result.rating_not_compared == ("G2", "load")
    assert any(row.mva == 8 for row in found.rows)
    assert compare(design[0], found).findings[0].kind == "other_rating"


@pytest.mark.parametrize("fmt", (35, "dgs"))
def test_no_machine_is_required_if_the_design_has_only_load(fmt, design, tmp_path):
    expected, net, _, _ = design
    net.gen.drop(index=net.gen.index, inplace=True)
    net.sgen.drop(index=net.sgen.index, inplace=True)
    result = compare([expected[-1]], _written(net, fmt, tmp_path))
    assert result.ok and result.compared == 1


def test_duplicate_design_name_and_raw_truncated_bus_collision(design, tmp_path):
    expected, net, _, _ = design
    found = _written(net, 35, tmp_path)
    assert compare((*expected, replace(expected[0], bus="Other Bus")), found).undecided
    collision = [replace(e, bus="ABCDEFGHIJKL" + e.name) for e in expected[:2]]
    assert compare(collision, found).undecided


def test_raw_preserves_bus_case_and_interior_spaces(design, tmp_path):
    expected, net, _, spare = design
    net.bus.loc[spare, "name"] = "spare Bus"
    result = compare(expected, _written(net, 35, tmp_path))
    assert {(f.kind, f.bus) for f in result.findings} == {
        ("missing", "Spare Bus"),
        ("not_expected", "spare Bus"),
    }


def test_raw_three_equal_machines_on_one_bus_and_found_order(design, tmp_path):
    expected, net, _, _ = design
    net.sgen.loc[1, "sn_mva"] = 10
    expected = (*expected[:2], replace(expected[2], mva=10), expected[-1])
    path = tmp_path / "case.raw"
    write_raw(net, path)
    parsed = read_raw(path)
    result = compare(expected, equipment_of_raw(parsed))
    assert result.ok
    parsed.tables["generator"] = parsed.tables["generator"].iloc[::-1]
    assert compare(expected, equipment_of_raw(parsed)) == result


@pytest.mark.parametrize("offline", (False, True))
def test_raw_refuses_ambiguous_external_source(offline, design, tmp_path):
    expected, net, _, _ = design
    pcc = net.ext_grid.iloc[0]["bus"]
    if offline:
        net.bus.loc[pcc, "in_service"] = net.ext_grid.loc[0, "in_service"] = False
    else:
        pp.create_gen(net, pcc, 0, sn_mva=100, name="real zero plant")
    result = compare(expected, _written(net, 35, tmp_path))
    assert not result.ok and any("source" in issue for issue in result.undecided)


@pytest.mark.parametrize("fmt", (35, "dgs"))
@pytest.mark.parametrize("damage", ("nan", "missing column"))
def test_incomplete_read_table_is_undecided(fmt, damage, design, tmp_path):
    expected, net, _, _ = design
    path = tmp_path / "case"
    if fmt == "dgs":
        write_dgs(net, path)
        parsed = parse_dgs(path)
        table, column, adapter = "ElmGenstat", "sgn", equipment_of_dgs
    else:
        write_raw(net, path, version=fmt)
        parsed = read_raw(path)
        table, column, adapter = "generator", "MBASE", equipment_of_raw
    if damage == "nan":
        parsed.tables[table].iloc[0, parsed.tables[table].columns.get_loc(column)] = (
            float("nan")
        )
    else:
        parsed.tables[table] = parsed.tables[table].drop(columns=column)
    result = compare(expected, adapter(parsed))
    assert not result.ok and any(column in issue for issue in result.undecided)


def test_raw_unmapped_equipment_uses_reader_words(design, tmp_path):
    expected, net, _, _ = design
    path = tmp_path / "case.raw"
    write_raw(net, path)
    parsed = read_raw(path)
    parsed.unmapped += [
        ("substation record at line 12", "no switch asset"),
        (
            "induction machine record at line 13",
            "induction machine: no equivalent asset",
        ),
    ]
    result = compare(expected, equipment_of_raw(parsed))
    assert not result.ok
    assert result.undecided == (
        "induction machine record at line 13: induction machine: no equivalent asset",
    )


@pytest.mark.parametrize("fmt", (35, "dgs"))
def test_shipped_microgrid_design_file(fmt, tmp_path, monkeypatch):
    backend = Path(__file__).parents[2] / "pypsa-gui" / "backend"
    monkeypatch.syspath_prepend(backend)
    from project_templates.eh_templates import build_eh_microgrid

    from gridspine.producers.campus import draft_campus

    spec = draft_campus(build_eh_microgrid()).spec
    path = tmp_path / "campus.yaml"
    path.write_text(yaml.safe_dump(spec))
    units = yaml.safe_load(path.read_text())["campus"]["units"]
    expected = [
        Expected(
            name,
            unit["bus"],
            "load" if unit["kind"] == "load" else "machine",
            unit["s_mva"]["value"] if "s_mva" in unit else None,
            0 if unit["kind"] in {"bess", "ups"} else unit["p_mw"]["value"],
            True,
        )
        for name, unit in units.items()
    ]
    assert expected and {e.kind for e in expected} == {"machine", "load"}
    assert compare(expected, _written(load_campus(path).net, fmt, tmp_path)).ok


def test_raw_source_can_be_the_missing_design_plant(design, tmp_path):
    expected, net, _, _ = design
    wanted = (*expected, Expected("real zero plant", "PCC", "machine", 100, 0, True))
    result = compare(wanted, _written(net, 35, tmp_path))
    assert not result.ok and "indistinguishable" in result.undecided[0]


def test_raw_exact_match_uses_inclusive_tolerances_and_status(design, tmp_path):
    expected, net, _, _ = design
    net.gen.loc[0, ["sn_mva", "p_mw"]] = [10.01, 8.001]
    net.sgen.loc[0, ["sn_mva", "p_mw", "in_service"]] = [9.999, 8.001, False]
    expected = (expected[0], replace(expected[1], in_service=False), *expected[2:])
    assert compare(expected, _written(net, 35, tmp_path)).ok


def test_dgs_applies_writer_labels_and_refuses_collisions(design, tmp_path):
    expected, net, _, spare = design
    bus, name = "B" * 40 + " tail", "load;" + "L" * 40
    net.bus.loc[spare, "name"], net.load.loc[0, "name"] = bus, name
    wanted = (*expected[:-1], Expected(name, bus, "load", None, 3, True))
    found = _written(net, "dgs", tmp_path)
    assert compare(wanted, found).ok
    for other in (
        Expected(name + " next", bus, "load", None, 3, True),
        Expected("extra", bus + " next", "load", None, 3, True),
    ):
        assert compare((*wanted, other), found).undecided
    other_bus = bus + " next"
    right = pp.create_bus(net, 20, name=other_bus)
    wanted = (*wanted[:-1], replace(wanted[-1], bus=other_bus))
    for location in (spare, right):
        net.load.loc[0, "bus"] = location
        result = compare(wanted, _written(net, "dgs", tmp_path))
        assert not result.ok and "terminal" in result.undecided[0]


def test_duplicate_dgs_terminal_label_cannot_hide_a_move(design, tmp_path):
    expected, net, _, spare = design
    net.sgen.loc[0, "bus"] = spare
    path = tmp_path / "ambiguous.dgs"
    write_dgs(net, path)
    tables = parse_dgs(path)
    assert compare(expected, equipment_of_dgs(tables)).findings[0].kind == "other_bus"
    labels = tables.tables["ElmTerm"]["loc_name"]
    labels.loc[labels == "Spare Bus"] = "GEN_BUS"
    assert compare(expected, equipment_of_dgs(tables)).undecided
