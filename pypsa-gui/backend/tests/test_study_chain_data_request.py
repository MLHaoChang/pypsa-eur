"""The data-request workbook (DC chain 41)."""

from __future__ import annotations

import io

from openpyxl import load_workbook

from services.study_chain import data_gaps, data_request as D

LEDGER = [
    {
        "item": "gen_size",
        "label": "Unit size",
        "value": 10.0,
        "unit": "MW",
        "source": "assumed",
        "component": "Generator",
        "entity": "gas",
        "field": "p_nom",
    },
    {
        "item": "bess_eff",
        "label": "BESS round trip",
        "value": 90.0,
        "unit": "%",
        "source": "assumed",
        "component": "StorageUnit",
        "entity": "bess",
        "field": "efficiency",
    },
    {
        "item": "pv_cap",
        "label": "PV capacity",
        "value": 5.0,
        "unit": "MW",
        "source": "assumed",
        "component": "Generator",
        "entity": "pv",
        "field": "p_nom_max",
    },
    {
        "item": "fc",
        "label": "Fuel cell size",
        "value": 2.0,
        "unit": "MW",
        "source": "assumed",
        "component": "Generator",
        "entity": "fuel_cell",
        "field": "p_nom",
    },
    {"item": "pue", "label": "PUE", "value": 1.3, "source": "assumed"},
    {
        "item": "out",
        "label": "Outage rate",
        "value": 2.0,
        "unit": "1/yr",
        "source": "assumed",
        "component": "Generator",
        "entity": "gas",
        "field": "outage_rate_value",
    },
    {"item": "site", "value": "x", "source": "user"},
]


def _fill(data: bytes, fills: dict[str, tuple]) -> bytes:
    wb = load_workbook(io.BytesIO(data))
    for ws in wb:
        for row in ws.iter_rows(min_row=5):
            key = row[0].value
            if key in fills:
                v, prov, status = fills[key]
                row[6].value, row[7].value, row[8].value = v, prov, status
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_one_sheet_per_class_with_rows():
    wb = load_workbook(io.BytesIO(D.export_workbook(LEDGER)))
    assert tuple(wb.sheetnames) == D.SHEETS
    names = {ws.title: [r[0].value for r in ws.iter_rows(min_row=5)] for ws in wb}
    assert names["Generation"] == ["field:Generator/gas/p_nom"]
    assert names["BESS and PCS"] == ["field:StorageUnit/bess/efficiency"]
    assert names["PV"] == ["field:Generator/pv/p_nom_max"]
    assert names["Fuel cell"] == ["field:Generator/fuel_cell/p_nom"]
    assert names["Load"] == ["item:pue"]
    assert names["Reliability data"] == ["field:Generator/gas/outage_rate_value"]


def test_round_trip_without_answers_is_same_ledger():
    answers, problems = D.read_answers(D.export_workbook(LEDGER), LEDGER)
    assert (answers, problems) == ([], [])
    assert D.apply_answers(LEDGER, answers) == LEDGER


def test_out_of_range_names_cell_and_range():
    key = "field:Generator/gas/p_nom"
    data = _fill(D.export_workbook(LEDGER), {key: (-5, "datasheet", "confirmed")})
    answers, problems = D.read_answers(data, LEDGER)
    assert answers == []
    assert problems[0]["cell"] == "Generation!G5"
    assert problems[0]["allowed"] == [0.0, 100000.0]


def test_supplied_value_replaces_assumed_row_with_provenance():
    key = "field:Generator/gas/p_nom"
    data = _fill(
        D.export_workbook(LEDGER), {key: (12.5, "client-supplied", "confirmed")}
    )
    answers, problems = D.read_answers(data, LEDGER)
    assert problems == []
    ledger = D.apply_answers(LEDGER, answers)
    rows = data_gaps.merge_rows(ledger=ledger)
    mine = [r for r in rows if r["key"] == f"ledger:{key}"]
    assert len(mine) == 1
    assert (
        mine[0]["provenance"] == "client-supplied" and mine[0]["status"] == "confirmed"
    )
    assert mine[0]["shown"] == "12.5 MW"


def test_unfilled_required_stay_gaps_and_assumed_answer_stays_gap():
    key = "field:Generator/gas/p_nom"
    assert key in D.unfilled_required(LEDGER)
    data = _fill(D.export_workbook(LEDGER), {key: (11, "assumed", "provisional")})
    ledger = D.apply_answers(LEDGER, D.read_answers(data, LEDGER)[0])
    assert key in D.unfilled_required(ledger)


def test_bad_provenance_is_rejected():
    key = "field:Generator/gas/p_nom"
    data = _fill(D.export_workbook(LEDGER), {key: (1, "rumour", "confirmed")})
    answers, problems = D.read_answers(data, LEDGER)
    assert answers == [] and "provenance" in problems[0]["problem"]


GEN = "field:Generator/gas/p_nom"
PUE = "item:pue"


def _read(fills, *, blank_limits=False):
    data = _fill(D.export_workbook(LEDGER), fills)
    if blank_limits:  # a returned workbook whose own min/max cells are cleared
        wb = load_workbook(io.BytesIO(data))
        for ws in wb:
            for row in ws.iter_rows(min_row=5):
                row[4].value = row[5].value = None
        buf = io.BytesIO()
        wb.save(buf)
        data = buf.getvalue()
    return D.read_answers(data, LEDGER)


def test_range_comes_from_the_ledger_not_the_cells():
    answers, problems = _read(
        {GEN: (-5e9, "datasheet", "confirmed")}, blank_limits=True
    )
    assert answers == [] and problems[0]["allowed"] == [0.0, 100000.0]


def test_both_range_ends_and_the_boundaries():
    for bad in (-0.1, 100000.1):
        assert _read({GEN: (bad, "datasheet", "confirmed")})[0] == []
    for ok in (0, 100000):
        assert _read({GEN: (ok, "datasheet", "confirmed")})[0][0]["value"] == ok


def test_a_number_is_needed_for_a_numeric_row():
    for v in ("high", True, "nan", "inf"):
        answers, problems = _read({PUE: (v, "datasheet", "confirmed")})
        assert answers == [] and problems[0]["problem"] == "a number is needed", v
        answers, problems = _read({GEN: (v, "datasheet", "confirmed")})
        assert answers == [] and problems[0]["problem"] == "a number is needed", v


def test_unitless_numeric_row_has_no_range():
    answers, _ = _read({PUE: (7, "datasheet", "confirmed")})
    assert answers[0]["value"] == 7.0


def test_text_row_takes_text():
    ledger = [{"item": "arch", "value": "N+1", "source": "assumed"}]
    wb = D.export_workbook(ledger)
    answers, problems = D.read_answers(
        _fill(wb, {"item:arch": ("2N", "datasheet", None)}), ledger
    )
    assert problems == [] and answers[0]["value"] == "2N"


def test_status_must_be_known_and_blank_is_none():
    answers, problems = _read({GEN: (1, "datasheet", "maybe")})
    assert answers == [] and "status" in problems[0]["problem"]
    answers, _ = _read({GEN: (1, "datasheet", None)})
    assert answers[0]["status"] is None
    rows = data_gaps.merge_rows(ledger=D.apply_answers(LEDGER, answers))
    assert [r["status"] for r in rows if r["key"] == f"ledger:{GEN}"] == [None]


def test_unknown_and_duplicate_keys_are_reported():
    data = _fill(D.export_workbook(LEDGER), {GEN: (1, "datasheet", "confirmed")})
    wb = load_workbook(io.BytesIO(data))
    ws = wb["Generation"]
    ws.append(
        ["field:Nope/x/y", "x", "", "optional", None, None, 3, "datasheet", "confirmed"]
    )
    ws.append([GEN, "dup", "MW", "required", 0, 1, 2, "datasheet", "confirmed"])
    buf = io.BytesIO()
    wb.save(buf)
    answers, problems = D.read_answers(buf.getvalue(), LEDGER)
    assert [a["key"] for a in answers] == [GEN]
    assert sorted(p["problem"] for p in problems) == [
        "answered twice",
        "not a row of this request",
    ]


def test_round_trip_with_answers():
    data = _fill(
        D.export_workbook(LEDGER), {GEN: (12.5, "client-supplied", "confirmed")}
    )
    ledger = D.apply_answers(LEDGER, D.read_answers(data, LEDGER)[0])
    assert ledger[0]["value"] == 12.5 and ledger[0]["source"] == "client-supplied"
    assert ledger[1:] == LEDGER[1:]
    again = D.read_answers(D.export_workbook(ledger), ledger)
    assert again == ([], [])
    assert GEN not in D.unfilled_required(ledger)


def test_only_answered_rows_with_a_status_key_show_as_supplied():
    ledger = [
        {"item": "a", "value": 1, "source": "measured"},
        {"item": "b", "value": 2, "source": "measured", "status": "confirmed"},
        {"item": "c", "value": 3, "source": "assumed", "status": "provisional"},
        {"item": "d", "value": 4, "source": "user", "status": "confirmed"},
    ]
    rows = {r["key"]: r for r in data_gaps.merge_rows(ledger=ledger)}
    assert set(rows) == {"ledger:item:b", "ledger:item:c"}
    assert rows["ledger:item:b"]["provenance"] == "measured"
    assert rows["ledger:item:c"]["provenance"] == "assumed"


def _row(**kw):
    return {"value": 1.0, "source": "assumed", **kw}


def test_sheet_of_each_signal_alone():
    cases = [
        (_row(field="outage_rate_value", entity="x", item="y"), "Reliability data"),
        (_row(field="f", entity="x", item="forced trip"), "Reliability data"),
        (_row(field="f", entity="fuel cell stack"), "Fuel cell"),
        (_row(field="f", entity="fuel_cell"), "Fuel cell"),
        (_row(field="f", entity="array pv"), "PV"),
        (_row(field="f", entity="pv_roof"), "PV"),
        (_row(field="f", entity="roof_pv"), "PV"),
        (_row(field="f", entity="solar farm"), "PV"),
        (_row(field="f", entity="battery"), "BESS and PCS"),
        (_row(field="f", entity="x", component="StorageUnit"), "BESS and PCS"),
        (_row(field="f", entity="x", component="Store"), "BESS and PCS"),
        (_row(field="f", entity="x", component="Load"), "Load"),
        (_row(field="f", entity="campus load"), "Load"),
        (_row(field="f", entity="x", item="pue"), "Load"),
        (_row(field="f", entity="x", component="Generator"), "Generation"),
    ]
    for row, sheet in cases:
        assert D.sheet_of(row) == sheet, row


def test_required_flag_and_bool_value_and_empty_inputs():
    ledger = [
        _row(item="a", required=True),
        _row(item="b"),
        {"item": "flag", "value": True, "source": "assumed"},
        {"value": 1, "source": "assumed"},  # no key: not asked
    ]
    rows = D.request_rows(ledger)
    asked = {r["key"]: r for rs in rows.values() for r in rs}
    assert set(asked) == {"item:a", "item:b", "item:flag"}
    assert asked["item:a"]["required"] and not asked["item:b"]["required"]
    assert asked["item:flag"]["numeric"] is False
    assert all(v == [] for v in D.request_rows(None).values())
    assert D.apply_answers(None, []) == []


def test_workbook_missing_sheets_is_read():
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "Load"
    buf = io.BytesIO()
    wb.save(buf)
    assert D.read_answers(buf.getvalue(), LEDGER) == ([], [])


def test_unset_value_of_a_unit_field_is_still_numeric():
    ledger = [{"item": "u", "value": None, "unit": "MW", "source": "assumed"}]
    data = D.export_workbook(ledger)
    answers, problems = D.read_answers(
        _fill(data, {"item:u": ("lots", "datasheet", None)}), ledger
    )
    assert answers == [] and problems[0]["problem"] == "a number is needed"
    answers, _ = D.read_answers(
        _fill(data, {"item:u": (12, "datasheet", None)}), ledger
    )
    assert answers[0]["value"] == 12.0 and isinstance(answers[0]["value"], float)


def test_the_rows_own_limits_override_the_unit_range():
    ledger = [
        {
            "item": "u",
            "value": 5.5,
            "unit": "MW",
            "min": 5,
            "max": 6,
            "source": "assumed",
        }
    ]
    data = D.export_workbook(ledger)
    answers, problems = D.read_answers(
        _fill(data, {"item:u": (7, "datasheet", None)}), ledger
    )
    assert answers == [] and problems[0]["allowed"] == [5, 6]
    assert D.read_answers(_fill(data, {"item:u": (5.5, "datasheet", None)}), ledger)[0]


def test_text_answer_goes_through_the_workbooks_safe_text(monkeypatch):
    # openpyxl refuses control characters when writing, so a clean file cannot
    # carry one; the read must still pass text through the workbook's cleaner.
    from gridspine.ingest import excel_layout

    ledger = [{"item": "arch", "value": "N+1", "source": "assumed"}]
    data = _fill(D.export_workbook(ledger), {"item:arch": ("2N", "datasheet", None)})
    monkeypatch.setattr(excel_layout, "safe_text", lambda t: f"<{t}>")
    answers, _ = D.read_answers(data, ledger)
    assert answers[0]["value"] == "<2N>"


def test_every_merged_row_has_a_status_key():
    rows = data_gaps.merge_rows(dc_assumed=["backup.mode"])
    assert rows and all("status" in r and r["status"] is None for r in rows)


def test_unset_unitless_row_with_a_limit_is_numeric():
    ledger = [{"item": "u", "value": None, "min": 0, "source": "assumed"}]
    data = D.export_workbook(ledger)
    answers, problems = D.read_answers(
        _fill(data, {"item:u": ("lots", "datasheet", None)}), ledger
    )
    assert answers == [] and problems[0]["problem"] == "a number is needed"
    answers, _ = D.read_answers(_fill(data, {"item:u": (3, "datasheet", None)}), ledger)
    assert answers[0]["value"] == 3.0 and isinstance(answers[0]["value"], float)
    ledger = [{"item": "v", "value": None, "max": 9, "source": "assumed"}]
    answers, problems = D.read_answers(
        _fill(D.export_workbook(ledger), {"item:v": ("x", "datasheet", None)}), ledger
    )
    assert answers == [] and problems[0]["problem"] == "a number is needed"


def test_growth_placeholder_rows_are_not_requested():
    ledger = [
        {
            "item": "placeholder load 2030",
            "value": 1.0,
            "unit": "MW",
            "source": "assumed",
        }
    ] + LEDGER[:1]
    asked = [r["key"] for rows in D.request_rows(ledger).values() for r in rows]
    assert asked == [GEN]


def test_h2_hub_request_has_no_campus_or_data_centre_wording_and_text_rows_have_a_unit():
    """Reports issue 11: the file goes to an outside party; a described setting's unit cell says "text"."""
    import json
    from pathlib import Path

    ledger = json.loads(
        (
            Path(D.__file__).parents[2]
            / "project_templates"
            / "eh_h2_hub"
            / "eh_template.json"
        ).read_text()
    )["ledger"]
    wb = load_workbook(io.BytesIO(D.export_workbook(ledger)))
    cells = [
        str(c.value)
        for ws in wb
        for row in ws.iter_rows()
        for c in row
        if c.value is not None
    ]
    blob = " ".join(cells).lower()
    for word in (
        "campus",
        "data center",
        "data centre",
        "gridspine",
        "demand facility",
    ):
        assert word not in blob
    gen = wb["Generation"]
    header = [c.value for c in gen[4]]
    unit = header.index("unit")
    assert all(r[unit].value for r in gen.iter_rows(min_row=5) if r[0].value)


def test_unit_cell_says_text_only_for_a_described_row_with_no_unit():
    rows = [
        {
            "item": "plain_number",
            "label": "Plain number",
            "value": 5.0,
            "source": "assumed",
        },
        {
            "item": "kv_text",
            "label": "Voltage word",
            "value": "medium voltage",
            "unit": "kV",
            "source": "assumed",
        },
        {
            "item": "described",
            "label": "Described",
            "value": "seamless",
            "source": "assumed",
        },
    ]
    ws = load_workbook(io.BytesIO(D.export_workbook(rows)))["Generation"]
    header = [c.value for c in ws[4]]
    unit = header.index("unit")
    by_key = {r[0].value: r[unit].value for r in ws.iter_rows(min_row=5) if r[0].value}
    assert by_key == {
        "item:plain_number": None,
        "item:kv_text": "kV",
        "item:described": "text",
    }
