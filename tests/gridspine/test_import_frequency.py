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
from gridspine.ingest.frequency import kept_note, network_frequency, set_frequency
from gridspine.producers.campus import draft_campus
from gridspine.schema.contracts import ContractError
from tests.gridspine import test_dgs_import as D
from tests.gridspine import test_excel_workbook as X
from tests.gridspine import test_psse_import as P
from tests.gridspine.test_campus_from_pypsa import hub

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
    assert _assumed_lines(skipped) == [
        "f_hz 60 assumed (the imported file states no frequency)"
    ]


#: What the draft assumes for a stated frequency the studies cannot use.
ODD = [("59.94", 60), ("16.7", 50)]


@pytest.mark.parametrize("stated, used", ODD)
@pytest.mark.parametrize("fmt", ["psse", "dgs"])
def test_a_frequency_the_studies_cannot_use_is_warned_and_never_silent(
    tmp_path, fmt, stated, used
):
    if fmt == "psse":
        head = f" 0, 100.00, 33, 0, 0, {stated}"
        res = P._case(
            tmp_path, head=head, BUS=P._BUSES, GENERATOR=[P._SWING], BRANCH=[LINE]
        )
    else:
        res = _dgs(tmp_path, f"2;Grid;{stated}")
    value = f"{float(stated):g}"
    (w,) = [w for w in res.report.warnings if "frequency" in w]
    assert f"states a grid frequency of {value} Hz" in w and f"{used} Hz" in w
    if fmt == "dgs":
        _keep_only_the_grid(res.network)
    campus, skipped = _campus(res.network, "A" if fmt == "psse" else "EHV")
    assert campus["f_hz"] == used
    assert _assumed_lines(skipped) == [
        f"f_hz {used} assumed (the imported file states {value} Hz; the studies run at 50 or 60)"
    ]


@pytest.mark.parametrize(
    "meta, note",
    [
        ({}, "f_hz 50 kept from the campus file (no frequency on the network)"),
        ({"f_hz": 50}, None),
        (
            {"f_hz": 60},
            "f_hz 50 kept from the campus file (the imported network states 60 Hz)",
        ),
        (
            {"f_hz": 60, "f_hz_assumed": True},
            "f_hz 50 kept from the campus file (the imported file states none; 60 was assumed)",
        ),
        (
            {"f_hz_file": 59.94},
            "f_hz 50 kept from the campus file (the imported network states 59.94 Hz)",
        ),
    ],
)
def test_the_campus_file_s_frequency_wins_and_the_note_names_both(meta, note):
    n = hub()
    n.meta.update(meta)
    draft = draft_campus(n, f_hz=50)
    assert draft.spec["campus"]["f_hz"] == 50
    assert _assumed_lines(draft.skipped) == ([note] if note else [])


def test_a_campus_file_frequency_other_than_50_or_60_is_refused():
    with pytest.raises(ContractError, match="55"):
        draft_campus(hub(), f_hz=55)


@pytest.mark.parametrize("blank", [None, float("nan")])
def test_a_blank_frequency_records_nothing(blank):
    n = hub()
    assert set_frequency(n, blank) is None
    assert not n.meta


def _keep_only_the_grid(n):
    """The fixture's other machines are on buses the draft would have to type."""
    n.remove("Generator", [g for g in n.generators.index if g != "Grid"])


def _dgs(tmp_path, *grids):
    return D.read_text(tmp_path, D.dgs_text({**D.ROWS, "ElmNet": list(grids)}))


@pytest.mark.parametrize("freq", [50, 60])
def test_a_powerfactory_file_sets_its_own_frequency(tmp_path, freq):
    res = _dgs(tmp_path, f"2;Grid;{freq}.0")
    assert res.network.meta["f_hz"] == freq


def test_the_powerfactory_frequency_reaches_the_draft(tmp_path):
    n = _dgs(tmp_path, "2;Grid;60.0").network
    _keep_only_the_grid(n)
    campus, skipped = _campus(n, "EHV")
    assert campus["f_hz"] == 60 and _assumed_lines(skipped) == []


def test_a_powerfactory_file_without_a_frequency_leaves_it_unset(tmp_path):
    res = _dgs(tmp_path, "2;Grid;")
    assert dict(res.network.meta) == {}
    assert not any("frequency" in w for w in res.report.warnings)
    _keep_only_the_grid(res.network)
    campus, skipped = _campus(res.network, "EHV")
    assert campus["f_hz"] == 50
    assert _assumed_lines(skipped) == ["f_hz 50 assumed (no frequency on the network)"]


def test_powerfactory_grids_of_two_frequencies_are_warned_and_left_unset(tmp_path):
    res = _dgs(tmp_path, "2;North;50.0", "3;South;60.0")
    assert "f_hz" not in res.network.meta
    (w,) = [w for w in res.report.warnings if "frequenc" in w]
    assert "North" in w and "South" in w and "50" in w and "60" in w


def test_a_powerfactory_frequency_that_is_text_is_warned_and_left_unset(tmp_path):
    rows = {**D.ROWS, "ElmNet": ["2;Grid;sixty"]}
    text = D.dgs_text(rows).replace("frnom(r)", "frnom(a:20)")
    assert "frnom(a:20)" in text
    res = D.read_text(tmp_path, text)
    assert dict(res.network.meta) == {}
    (w,) = [w for w in res.report.warnings if "frequency" in w]
    assert "Grid" in w and "sixty" in w


@pytest.mark.parametrize(
    "meta",
    [
        {"f_hz": 50},
        {"f_hz": 60},
        {"f_hz": 60, "f_hz_assumed": True},
        {"f_hz_file": 59.94},
    ],
)
def test_the_workbook_carries_the_frequency_and_whether_it_is_assumed(tmp_path, meta):
    n = X._network(False)
    n.meta.update(meta)
    res = X._read(X._write(n, tmp_path))
    assert dict(res.network.meta) == meta
    assert X._um(res) == []
    assert len(res.report.warnings) == ("f_hz_file" in meta)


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


@pytest.mark.parametrize("bad", ["fifty", True])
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


#: What an uploaded netCDF can hold in ``meta``: any JSON value.
UNREADABLE = ["60", "x" * 10_000, [60], {"a": 60}, None, True, float("nan")]
UNREADABLE += [float("inf"), 10**400, 0, -50]


@pytest.mark.parametrize("key", ["f_hz", "f_hz_file"])
@pytest.mark.parametrize("value", UNREADABLE, ids=lambda v: str(v)[:12])
def test_a_stored_frequency_that_is_no_number_is_named_and_not_used(
    tmp_path, key, value
):
    meta = {key: value, "f_hz_assumed": [1]}
    why = "the frequency stored with the network cannot be read"
    if key == "f_hz":
        with pytest.raises(ContractError, match="f_hz stored.*50 or 60") as exc:
            network_frequency(meta)
        assert len(str(exc.value)) < 200
    else:
        assert network_frequency(meta) == (50, f"f_hz 50 assumed ({why})")
    assert kept_note(60, meta) == f"f_hz 60 kept from the campus file ({why})"
    n = X._network(False)
    n._meta = meta
    assert "f_hz" not in X._read(X._write(n, tmp_path)).network.meta


@pytest.mark.parametrize("meta", [[1], "f_hz", 5])
def test_a_meta_that_is_no_mapping_states_no_frequency(meta):
    note = "f_hz 50 assumed (no frequency on the network)"
    assert network_frequency(meta) == (50, note)
    assert "no frequency on the network" in kept_note(50, meta)


def test_a_stored_frequency_other_than_50_or_60_is_refused_unless_the_campus_file_states_one():
    with pytest.raises(ContractError, match="52.5"):
        network_frequency({"f_hz": 52.5})
    assert "52.5 Hz" in kept_note(50, {"f_hz": 52.5})


@pytest.mark.parametrize("value", [float("inf"), -float("inf"), 10**400, 0, -50.0])
def test_a_frequency_that_is_not_finite_is_warned_and_not_recorded(value):
    n = X._network(False)
    warning = set_frequency(n, value)
    assert "not a finite number above 0" in warning and len(warning) < 300
    assert dict(n.meta) == {}


@pytest.mark.parametrize("text", ["inf", "nan", "1e999", "1_0", "0", "-50", "9" * 5000])
def test_a_powerfactory_frequency_that_is_no_finite_number_is_warned(tmp_path, text):
    rows = {**D.ROWS, "ElmNet": [f"2;Grid;{text}"]}
    text = D.dgs_text(rows).replace("frnom(r)", "frnom(a:6000)")
    res = D.read_text(tmp_path, text)
    assert dict(res.network.meta) == {}
    (w,) = [w for w in res.report.warnings if "frequency" in w]
    assert "Grid" in w and len(w) < 300


@pytest.mark.parametrize("stated", ["sixty", "different"])
def test_many_powerfactory_grids_give_one_short_warning(tmp_path, stated):
    name = "N" * 200
    grids = [
        f"{900 + i if i else 2};{name}{i};{stated if stated == 'sixty' else 40 + i}"
        for i in range(500)
    ]
    text = D.dgs_text({**D.ROWS, "ElmNet": grids}).replace("frnom(r)", "frnom(a:20)")
    res = D.read_text(tmp_path, text)
    (w,) = [w for w in res.report.warnings if "frequenc" in w]
    assert "and 495 more" in w and len(w) < 1000


def test_five_grids_that_disagree_are_all_named(tmp_path):
    grids = [f"{900 + i if i else 2};N{i};{40 + i}" for i in range(5)]
    res = _dgs(tmp_path, *grids)
    (w,) = [w for w in res.report.warnings if "frequenc" in w]
    assert "N0" in w and "N4" in w and "more" not in w


@pytest.mark.parametrize(
    "fmt, stated", [("psse", "0.0"), ("psse", "-60"), ("dgs", "0.0")]
)
def test_a_frequency_not_above_zero_is_warned_with_its_value_and_not_read(
    tmp_path, fmt, stated
):
    if fmt == "psse":
        head = f" 0, 100.00, 33, 0, 0, {stated}"
        res = P._case(
            tmp_path, head=head, BUS=P._BUSES, GENERATOR=[P._SWING], BRANCH=[LINE]
        )
    else:
        res = _dgs(tmp_path, f"2;Grid;{stated}")
        _keep_only_the_grid(res.network)
    (w,) = [w for w in res.report.warnings if "frequency" in w]
    assert str(float(stated)) in w and "not read" in w
    assert dict(res.network.meta) == {}
    campus, skipped = _campus(res.network, "A" if fmt == "psse" else "EHV")
    assert campus["f_hz"] == 50
    assert _assumed_lines(skipped) == ["f_hz 50 assumed (no frequency on the network)"]


def test_the_assumed_mark_belongs_to_f_hz_alone():
    note = kept_note(50, {"f_hz_file": 59.94, "f_hz_assumed": True})
    assert "the imported network states 59.94 Hz" in note
