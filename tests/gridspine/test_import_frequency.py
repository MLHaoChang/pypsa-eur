# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The grid frequency of an imported file reaches the campus drafted from it.

PSS/E, PowerFactory and the Excel workbook each set ``network.meta["f_hz"]``,
which ``draft_campus`` reads (GridSpine coherence review 2026-12-22, issue 13).
"""

import math

import openpyxl
import pytest

from gridspine.ingest import excel_layout as L
from gridspine.producers.campus import draft_campus
from tests.gridspine import test_dgs_import as D
from tests.gridspine import test_excel_workbook as X
from tests.gridspine import test_psse_import as P

#: Per unit on 100 MVA and 110 kV: 0.0121 p.u. is 1e-4 S.
CHARGING_PU, CHARGING_S = 0.0121, 1e-4
LINE = f"1,2,'1',0.01,0.1,{CHARGING_PU},100.0"


def _raw(tmp_path, freq):
    head = " 0, 100.00, 33, 0, 0" + ("" if freq is None else f", {freq}")
    return P._case(
        tmp_path, head=head, BUS=P._BUSES, GENERATOR=[P._SWING], BRANCH=[LINE]
    ).network


def _campus(n, pcc):
    n.buses["eh_poc"] = n.buses.index == pcc
    n.generators["carrier"] = "grid"
    draft = draft_campus(n)
    return draft.spec["campus"], draft.skipped


def _assumed_lines(skipped):
    return [s for s in skipped if s.startswith("f_hz")]


@pytest.mark.parametrize("freq", [50, 60])
def test_a_psse_case_drafts_at_its_own_frequency(tmp_path, freq):
    campus, skipped = _campus(_raw(tmp_path, f"{freq}.00"), "A")
    assert campus["f_hz"] == freq
    assert _assumed_lines(skipped) == []
    (cable,) = campus["cables"].values()
    # C = B / (2 pi f), in nF, whatever length the cable is stated at
    c_nf = cable["c_nf_per_km"]["value"] * cable["length_km"]["value"]
    assert c_nf == pytest.approx(CHARGING_S / (2 * math.pi * freq) * 1e9)


def test_a_psse_case_without_a_frequency_reads_assumed(tmp_path):
    """PSS/E's own default is 60 Hz; the draft uses it and says the file states none."""
    campus, skipped = _campus(_raw(tmp_path, None), "A")
    assert campus["f_hz"] == 60
    (line,) = _assumed_lines(skipped)
    assert "60" in line and "assumed" in line


def _dgs(tmp_path, *grids):
    return D.read_text(tmp_path, D.dgs_text({**D.ROWS, "ElmNet": list(grids)}))


@pytest.mark.parametrize("freq", [50, 60])
def test_a_powerfactory_file_sets_its_own_frequency(tmp_path, freq):
    res = _dgs(tmp_path, f"2;Grid;{freq}.0")
    assert res.network.meta["f_hz"] == freq


def test_the_powerfactory_frequency_reaches_the_draft(tmp_path):
    n = _dgs(tmp_path, "2;Grid;60.0").network
    n.remove("Generator", [g for g in n.generators.index if g != "Grid"])
    campus, skipped = _campus(n, "EHV")
    assert campus["f_hz"] == 60 and _assumed_lines(skipped) == []


@pytest.mark.parametrize("freq", ["", "0.0"])
def test_a_powerfactory_file_without_a_frequency_leaves_it_unset(tmp_path, freq):
    res = _dgs(tmp_path, f"2;Grid;{freq}")
    assert "f_hz" not in res.network.meta


def test_powerfactory_grids_of_two_frequencies_are_warned_and_left_unset(tmp_path):
    res = _dgs(tmp_path, "2;North;50.0", "3;South;60.0")
    assert "f_hz" not in res.network.meta
    (w,) = [w for w in res.report.warnings if "frequenc" in w]
    assert "North" in w and "South" in w and "50" in w and "60" in w


@pytest.mark.parametrize("freq", [50, 60, 60.0])
def test_the_workbook_carries_the_frequency(tmp_path, freq):
    n = X._network(False)
    n.meta["f_hz"] = freq
    res = X._read(X._write(n, tmp_path))
    assert res.network.meta["f_hz"] == freq
    assert X._um(res) == []


def test_a_workbook_without_a_frequency_leaves_it_unset(tmp_path):
    """No frequency on the network, and a workbook written before the row existed."""
    path = X._write(X._network(False), tmp_path)
    assert "f_hz" not in X._read(path).network.meta
    wb = openpyxl.load_workbook(path)
    ws = wb[L.HORIZON]
    (row,) = [c.row for c in ws["D"] if c.value == "f_hz"]
    for col in range(1, 5):
        ws.cell(row, col).value = None
    wb.save(path)
    res = X._read(path)
    assert "f_hz" not in res.network.meta and X._um(res) == []


@pytest.mark.parametrize("bad", [55, "fifty", True])
def test_a_workbook_frequency_the_studies_cannot_use_is_reported(tmp_path, bad):
    path = X._write(X._network(False), tmp_path)
    wb = openpyxl.load_workbook(path)
    ws = wb[L.HORIZON]
    (row,) = [c.row for c in ws["D"] if c.value == "f_hz"]
    ws.cell(row, 2).value = bad
    wb.save(path)
    res = X._read(path)
    assert "f_hz" not in res.network.meta
    assert [item for item, _ in X._um(res)] == [f"{L.HORIZON} · Grid frequency"]
