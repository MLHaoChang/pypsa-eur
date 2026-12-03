"""
GC-01f slice 7: the EMT pack takes a series capacitor. Its workbook gets a
``series_capacitors`` sheet (written only when the campus has one, so a
campus without stays byte-identical), and the bundle writes the pack.
"""

import hashlib
import json

import pandas as pd
import pytest

from gridspine.handoff.campus_bundle import export_campus_bundle
from gridspine.handoff.emt_pack import write_emt_pack
from gridspine.handoff.emt_workbook import (
    EMT_ONLY,
    PARAM_UNITS,
    RSCAD_NOTES,
    SHEET_FIELDS,
    SHEETS,
    rscad_notes,
    workbook,
)
from gridspine.ingest.campus import build_campus
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_campus_series_capacitors import cap_spec
from tests.gridspine.test_island_flow import rows

SHEET = "series_capacitors"
CSV = f"{SHEET}.csv"
#: The EMT-only fields of the sheet, and the ones a bank with no
#: voltage-limiting device has no use for.
CAP_EMT = (
    "i_rated_ka",
    "mov_protective_level_kv",
    "mov_energy_mj",
    "damping_reactor_mh",
)
DEVICE = ("mov_protective_level_kv", "mov_energy_mj", "damping_reactor_mh")


def cap_sheet(spec):
    frames, gaps = workbook(build_campus(spec))
    return frames[SHEET].set_index("element"), gaps[gaps["sheet"] == SHEET]


def test_the_sheet_holds_xc_from_an_xc_entry_with_its_tag():
    sheet, _ = cap_sheet(cap_spec())
    row = sheet.loc["SC1"]
    assert (row["from_bus"], row["to_bus"], row["protection"]) == (
        "MV1",
        "MV1C",
        "bypassed",
    )
    assert row["xc_ohm [ohm]"] == 0.1
    assert row["xc_ohm source"] == "datasheet"


def test_the_sheet_holds_xc_from_a_k_entry_tagged_with_k_source():
    # Xc = k * X(CB1) = 0.5 * (0.11 ohm/km * 2 km) = 0.11 ohm
    sheet, _ = cap_sheet(cap_spec(xc_ohm=None, k=t(0.5, "measured"), line="CB1"))
    row = sheet.loc["SC1"]
    assert row["xc_ohm [ohm]"] == pytest.approx(0.11, abs=1e-12)
    assert row["xc_ohm source"] == "measured"


def test_a_bypassed_bank_lists_every_emt_field_as_to_be_supplied():
    sheet, gaps = cap_sheet(cap_spec())
    assert sorted(gaps["param"]) == sorted(CAP_EMT)
    assert set(gaps["element"]) == {"SC1"}
    for f in CAP_EMT:
        assert gaps.set_index("param").at[f, "why"] == EMT_ONLY[f]
        assert pd.isna(sheet.at["SC1", f"{f} [{PARAM_UNITS[f]}]"])  # empty, never 0
    assert "shorts it" in sheet.at["SC1", "fault_model"]


def test_a_bank_with_no_device_asks_for_no_device_data_and_says_it_stays_in():
    sheet, gaps = cap_sheet(cap_spec(protection="none"))
    assert list(gaps["param"]) == ["i_rated_ka"]
    assert sheet.at["SC1", "protection"] == "none"
    note = sheet.at["SC1", "fault_model"]
    assert "no voltage-limiting device" in note
    assert "keeps it in circuit" in note


def test_every_cap_field_has_a_unit_and_every_emt_one_a_public_citation():
    assert SHEET_FIELDS[SHEET] == ("xc_ohm", *CAP_EMT)
    for f in SHEET_FIELDS[SHEET]:
        assert f in PARAM_UNITS, f
    for f in CAP_EMT:
        assert "IEC 60143" in EMT_ONLY[f] or "TRGC" in EMT_ONLY[f], f
    assert (PARAM_UNITS["mov_energy_mj"], PARAM_UNITS["damping_reactor_mh"]) == (
        "MJ",
        "mH",
    )


def test_a_campus_without_a_capacitor_gets_no_sheet_and_the_old_notes():
    frames, gaps = workbook(build_campus(campus_spec()))
    assert SHEET not in frames and SHEET not in SHEETS
    assert SHEET not in set(gaps["sheet"])
    assert "series_capacitors" not in rscad_notes()


def test_the_pack_writes_the_sheet_and_hashes_it(tmp_path):
    p = write_emt_pack(tmp_path / "emt", build_campus(cap_spec()))
    files = p.manifest["files"]
    assert CSV in files
    body = (p.path / CSV).read_bytes()
    assert files[CSV] == hashlib.sha256(body).hexdigest()
    notes = (p.path / RSCAD_NOTES).read_text()
    assert notes == rscad_notes(series_caps=True)
    assert f"`{CSV}`" in notes
    assert set(
        p.to_be_supplied.loc[p.to_be_supplied["sheet"] == SHEET, "param"]
    ) == set(CAP_EMT)


def test_changing_xc_moves_the_data_hash(tmp_path):
    a = write_emt_pack(tmp_path / "a", build_campus(cap_spec()))
    b = write_emt_pack(
        tmp_path / "b", build_campus(cap_spec(xc_ohm=t(0.2, "datasheet")))
    )
    assert a.manifest["files"][CSV] != b.manifest["files"][CSV]
    assert a.manifest["data_hash"] != b.manifest["data_hash"]


def test_the_bundle_writes_the_pack_for_a_capacitor_campus(tmp_path):
    out = export_campus_bundle(tmp_path, build_campus(cap_spec()), rows(), "h18").path
    top = json.loads((out / "manifest.json").read_text())
    emt = json.loads((out / "emt" / "manifest.json").read_text())
    assert top["emt_pack"] == {
        "manifest": "emt/manifest.json",
        "data_hash": emt["data_hash"],
    }
    assert CSV in emt["files"]
