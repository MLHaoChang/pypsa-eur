# SPDX-License-Identifier: MIT
"""The read-only scanner proposes only mappings the native planner accepts."""

from datetime import datetime, timedelta
from io import BytesIO
import json
import random
import tracemalloc
from time import monotonic
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
import pytest

from services import equipment_table, workbook_scan as scanner


FIELDS = {
    "p_nom": {
        "label": "Rated power",
        "editable": True,
        "derived": False,
        "native_type": "float",
        "unit_storage": "MW",
    },
    "capital_cost": {
        "label": "Investment cost",
        "editable": True,
        "derived": False,
        "native_type": "float",
        "unit_storage": "EUR/kW",
    },
}
SCHEMA = {"Generator": equipment_table.mappable_fields(FIELDS)}
NAMES = {"Generator": ["Example unit"], "Load": ["Example load"]}


def workbook(rows, hidden_rows=None):
    book = Workbook()
    ws = book.active
    ws.title = "Example"
    for row in rows:
        ws.append(row)
    if hidden_rows is not None:
        sheet = book.create_sheet("Example hidden")
        sheet.sheet_state = "hidden"
        for row in hidden_rows:
            sheet.append(row)
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def first(blob, filename="example.xlsx", *, fields=SCHEMA, names=NAMES):
    return scanner.scan(blob, filename, fields, names=names)["sheets"][0]


def repack(blob, *, member=None, content=None, extra=None):
    out = BytesIO()
    with ZipFile(BytesIO(blob)) as old, ZipFile(out, "w", ZIP_DEFLATED) as new:
        for name in old.namelist():
            new.writestr(name, content if name == member else old.read(name))
        if extra:
            new.writestr(*extra)
    return out.getvalue()


def test_reuses_exact_plan_arguments_on_native_equipment_table():
    from types import SimpleNamespace

    import pandas as pd

    blob = b"Name,Rated power [MW]\nExample unit,3.75\n"
    report = first(blob, "example.csv")
    ready = report["ready_for"]
    assert ready["kind"] == "equipment_table"
    headers, data = equipment_table._read_csv(blob)
    table = {
        "headers": headers,
        "rows": [
            {
                "row": 2,
                "cells": {
                    header: {**cell, "row": 2, "column": letter, "cell": letter + "2"}
                    for header, cell, letter in zip(headers, data[0], "AB", strict=True)
                },
            },
        ],
        "source": {
            "upload_id": "example",
            "filename": "example.csv",
            "sheet": "(csv)",
            "sha256": "example",
        },
    }
    n = SimpleNamespace(generators=pd.DataFrame({"p_nom": [1]}, index=["Example unit"]))
    proposed = equipment_table.plan(n, table, fields=FIELDS, **ready["args"])
    manual = equipment_table.plan(
        n,
        table,
        "Generator",
        "Name",
        {
            "Rated power [MW]": {"field": "p_nom", "unit": "MW"},
        },
        fields=FIELDS,
    )
    assert proposed["cells"] == manual["cells"]
    assert proposed["targets"] == {"Example unit": {"p_nom": 3.75}}
    assert n.generators.loc["Example unit", "p_nom"] == 1


def test_title_rows_german_synonym_hidden_sheet_and_sample_address():
    blob = workbook(
        [
            ["Example equipment"],
            [],
            [],
            ["Name", "Nennleistung (MW)"],
            ["Example unit", 1.25],
        ],
        [],
    )
    report = scanner.scan(blob, "example.xlsx", SCHEMA, names=NAMES)
    sheet, hidden = report["sheets"]
    assert sheet["kind"] == "units" and sheet["header_row"] == 4
    assert sheet["used_range"] == "A1:B5"
    assert sheet["ready_for"]["kind"] is None and "row 4" in sheet["ready_for"]["why"]
    assert sheet["columns"][1]["proposal"]["field"] == "p_nom"
    assert sheet["columns"][1]["samples"] == [{"cell": "B5", "value": 1.25}]
    assert hidden["hidden"] and hidden["kind"] == "empty"
    assert scanner.scan(blob, "example.xlsx", SCHEMA, names=NAMES) == report


def test_equal_candidates_remain_unresolved_and_costs_need_money_evidence():
    fields = {
        "Generator": SCHEMA["Generator"]
        + [
            {
                "field": "p_alt",
                "label": "Rated power",
                "units": ["MW"],
                "currency": None,
            },
        ]
    }
    sheet = first(
        workbook(
            [
                [
                    "Name",
                    "Rated power [MW]",
                    "CAPEX [EUR/kW]",
                    "Investment cost (EUR/kW)",
                ],
                ["Example unit", 100, 42, 43],
            ]
        ),
        fields=fields,
    )
    power, cost, duplicate = sheet["columns"][1:]
    assert all("proposal" not in col for col in [power, cost, duplicate])
    assert {item["field"] for item in power["candidates"]} == {"p_nom", "p_alt"}
    assert all(
        col["candidates"][0]["field"] == "capital_cost" for col in [cost, duplicate]
    )
    assert all(col["candidates"][0]["money_confirmation"] for col in [cost, duplicate])


def test_recognizes_but_does_not_convert_unaccepted_units_or_assume_a_class():
    sheet = first(workbook([["Name", "Rated power [kW]"], ["Example unit", 900]]))
    assert sheet["columns"][1]["unit"] == "kW"
    assert "not accepted" in sheet["columns"][1]["why"]
    assert "proposal" not in sheet["columns"][1]
    tied = first(
        workbook([["Name", "Rated power [MW]"], ["Example unit", 1]]),
        names={"Generator": ["Example unit"], "StorageUnit": ["Example unit"]},
    )
    assert tied["component_class"] is None


def test_formula_uses_saved_value_and_counts_missing_formula(monkeypatch):
    import openpyxl

    original_open = openpyxl.load_workbook
    opens = []

    def tracked_open(*args, **kwargs):
        opens.append(kwargs["data_only"])
        return original_open(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", tracked_open)
    blob = workbook(
        [["Name", "Rated power [MW]"], ["Example unit", "=1+2"], ["Next unit", "=2+4"]]
    )
    member = "xl/worksheets/sheet1.xml"
    with ZipFile(BytesIO(blob)) as z:
        xml = z.read(member)
    blob = repack(
        blob,
        member=member,
        content=xml.replace(b"<f>1+2</f><v></v>", b"<f>1+2</f><v>3</v>"),
    )
    column = first(blob)["columns"][1]
    assert (column["numbers"], column["empty"], column["formula_without_value"]) == (
        1,
        1,
        1,
    )
    assert column["samples"][0] == {"cell": "B2", "value": 3, "formula": True}
    assert "1+2" not in json.dumps(column)
    assert opens == [True]


def test_wall_clock_year_says_hourly_and_keeps_both_dst_events():
    start = datetime(2025, 1, 1)
    times = [start + timedelta(hours=i) for i in range(365 * 24)]
    gap, repeated = datetime(2025, 3, 30, 2), datetime(2025, 10, 26, 2)
    times.remove(gap)
    times.insert(times.index(repeated), repeated)
    rows = ["Time;Example load [MW]"] + [
        f"{stamp.isoformat(sep=' ')};1,25" for stamp in times
    ]
    sheet = first("\n".join(rows).encode(), "example.csv")
    assert sheet["kind"] == "series" and sheet["rows"] == 8760
    assert sheet["series"]["step_minutes"] == 60
    assert sheet["series"]["gaps"] == 1 and sheet["series"]["repeated_times"] == 1
    assert sheet["series"]["known_names"] == {"B": "Example load"}
    assert sheet["columns"][1]["lowest"] == 1.25


def test_quarter_hours_and_row_limit_are_honest():
    start = datetime(2025, 1, 1)
    text = b"Time,Example load [MW]\n" + b"\n".join(
        f"{start + timedelta(minutes=15 * i):%Y-%m-%d %H:%M},1".encode()
        for i in range(2976)
    )
    sheet = first(text, "example.csv")
    assert sheet["rows"] == 2976
    assert sheet["series"]["step_minutes"] == 15 and sheet["series"]["gaps"] == 0
    long = first(b"Name,Value\n" + b"Example,1\n" * 12000, "example.csv")
    assert long["rows"] == 12000 and long["rows_looked_at"] == 10000
    assert "first 10,000 of 12,000" in " ".join(long["notes"])


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {"Generator": [["bad"]]},
        {"Generator": [{"field": 10**400}]},
        {"Generator": [{"field": float("nan")}]},
        {"Generator": [{"field": "\ud800"}]},
    ],
)
def test_invalid_field_shape_is_a_fixed_refusal(bad):
    with pytest.raises(scanner.WorkbookScanError) as error:
        first(b"Name,Value\nA,1", "example.csv", fields=bad)
    assert error.value.kind == "invalid_input"
    str(error.value).encode("utf-8", errors="strict")


def test_nesting_is_rejected_without_recursing_through_input():
    nested = []
    for _ in range(100_000):
        nested = [nested]
    with pytest.raises(scanner.WorkbookScanError, match="fields, names"):
        first(b"Name,Value\nA,1", "example.csv", fields={"Generator": nested})


@pytest.mark.parametrize(
    "blob",
    [b"", b"random bytes", workbook([["A", "B"]])[:-20]],
    ids=["empty", "random bytes", "cut off"],
)
def test_one_safe_refusal_for_invalid_or_damaged_file(blob):
    with pytest.raises(scanner.WorkbookScanError) as error:
        first(blob, "/secret/example.xlsx")
    assert "secret" not in str(error.value)


def test_row_cell_limit_before_parser(monkeypatch):
    import openpyxl

    blob = workbook([list(range(201))])
    monkeypatch.setattr(
        openpyxl,
        "load_workbook",
        lambda *a, **k: pytest.fail("opened before preflight"),
    )
    with pytest.raises(scanner.WorkbookScanError) as error:
        first(blob)
    assert error.value.kind == "table_too_large"


def test_strict_json_control_removal_and_sample_caps():
    text = ("😀" * 300) + "\x01"
    blob = ("Name;Value\nExample;" + text + "\n").encode()
    report = scanner.scan(blob, "example.csv", SCHEMA, names=NAMES)
    output = json.dumps(report, allow_nan=False).encode("utf-8")
    assert len(output) < 1_000_000 and b"\\u0001" not in output
    assert len(report["sheets"][0]["columns"][1]["samples"]) <= 3


@pytest.mark.parametrize(
    "member,body",
    [
        (
            "xl/worksheets/sheet1.xml",
            "<worksheet>"
            + ("<row>" + "<c/>" * 200 + "</row>") * 10_001
            + "</worksheet>",
        ),
        ("xl/sharedStrings.xml", "<sst>" + "<si/>" * 1_000_001 + "</sst>"),
        (
            "xl/sharedStrings.xml",
            "<sst><si><t>" + "x" * (20 * 1024 * 1024) + "</t></si></sst>",
        ),
    ],
)
def test_xml_budgets_refuse_before_openpyxl(monkeypatch, member, body):
    import openpyxl

    base = workbook([["Example"]])
    out = BytesIO()
    with ZipFile(BytesIO(base)) as old, ZipFile(out, "w") as new:
        for name in old.namelist():
            if name != member:
                new.writestr(name, old.read(name))
        body = body.replace(
            ">",
            ' xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
            1,
        )
        new.writestr(member, body)
    monkeypatch.setattr(
        openpyxl,
        "load_workbook",
        lambda *a, **k: pytest.fail("opened before preflight"),
    )
    with pytest.raises(scanner.WorkbookScanError) as error:
        first(out.getvalue())
    assert error.value.kind == "table_too_large"


def test_near_inflate_limit_stays_bounded():
    blob = workbook([["Name", "Rated power [MW]"], ["Example unit", 1]])
    rows = BytesIO()
    random_bytes = random.Random(31).randbytes(1024)
    block = b"x" * (65536 - len(random_bytes)) + random_bytes
    with ZipFile(BytesIO(blob)) as old, ZipFile(rows, "w", ZIP_DEFLATED) as packed:
        for name in old.namelist():
            packed.writestr(name, old.read(name))
        remainder = sum(entry.file_size for entry in old.infolist())
        with packed.open("example-filler.bin", "w") as file:
            for _ in range(1599):
                file.write(block)
            file.write(block[: 65536 - remainder])
    assert len(rows.getvalue()) < 3_000_000
    tracemalloc.start()
    try:
        start = monotonic()
        assert first(rows.getvalue())["kind"] == "units"
        assert monotonic() - start < 5
        assert tracemalloc.get_traced_memory()[1] < 500_000_000
    finally:
        tracemalloc.stop()


def test_classifies_generic_value_rows_and_a_native_workbook():
    generic = first(b"Name,Value\nExample unit,1", "example.csv")
    assert generic["kind"] == "name_and_value"
    book = Workbook()
    book.active.title = "About"
    book.active.append(["Example GridSpine input workbook"])
    book.create_sheet("Horizon and finance").append(["Setting", "Value"])
    out = BytesIO()
    book.save(out)
    assert [
        sheet["kind"]
        for sheet in scanner.scan(out.getvalue(), "example.xlsx", SCHEMA)["sheets"]
    ] == ["gridspine_workbook", "gridspine_workbook"]


def test_a_unique_cost_proposal_needs_money_confirmation():
    result = first(
        workbook([["Name", "Anschaffungskosten [EUR/kW]"], ["Example unit", 2]])
    )
    proposal = result["columns"][1]["proposal"]
    assert proposal["field"] == "capital_cost" and proposal["money_confirmation"]
    assert "currency and money year" in proposal["why"]
    assert result["ready_for"]["kind"] is None


def test_numeric_sheet_without_a_header_still_reports_its_columns():
    result = first(workbook([[1, 2], [3, 4]]))
    assert result["kind"] == "other" and result["header_row"] is None
    assert result["rows"] == result["rows_looked_at"] == 2
    assert [
        (col["header"], col["numbers"], col["lowest"], col["highest"])
        for col in result["columns"]
    ] == [("", 2, 1, 3), ("", 2, 2, 4)]
    assert result["columns"][0]["samples"][0] == {"cell": "A1", "value": 1}
    assert result["ready_for"]["kind"] is None


def test_ambiguous_cost_candidates_still_explain_the_money_confirmation():
    fields = {
        "Generator": SCHEMA["Generator"]
        + [
            {
                "field": "replacement_cost",
                "label": "Investment cost",
                "units": ["EUR/kW"],
                "currency": "EUR",
            },
        ]
    }
    result = first(
        workbook([["Name", "Investment cost [EUR/kW]"], ["Example unit", 2]]),
        fields=fields,
    )
    options = result["columns"][1]["candidates"]
    assert len(options) == 2
    assert all("currency and money year" in item["why"] for item in options)


def test_calendar_endpoints_do_not_hide_most_of_a_year_missing():
    blob = (
        b"Time,Example load [MW]\n2025-01-01T00:00,1\n2025-01-01T01:00,1\n"
        b"2025-12-31T22:00,1\n2025-12-31T23:00,1\n"
    )
    result = first(blob, "example.csv")
    assert result["series"]["gaps"] == 8756
    assert result["ready_for"]["kind"] is None
    assert "coverage" in result["ready_for"]["why"]


@pytest.mark.parametrize("missing", [False, True])
def test_full_hourly_series_requires_complete_readings_for_readiness(missing):
    start = datetime(2025, 1, 1)
    rows = ["Time;Example load [MW]"]
    for h in range(8760):
        value = "" if missing and h == 100 else "1,25"
        rows.append(f"{start + timedelta(hours=h):%Y-%m-%d %H:%M};{value}")
    ready = first("\n".join(rows).encode(), "example.csv")["ready_for"]
    assert ready["kind"] == (None if missing else "load_upload")
    if missing:
        assert "complete" in ready["why"]
    else:
        assert ready["args"] == {"unit": None, "only": ["Example load"]}


@pytest.mark.parametrize(
    "body, kind",
    [
        ("example unit,3.5\n", "component_not_found"),
        ("Example unit,unknown\n", "no_applicable_value"),
        ("Example unit,-3.5\n", "no_applicable_value"),
        ("Example unit,3.5\nExample unit,4\n", "duplicate_entity"),
    ],
)
def test_equipment_readiness_requires_an_exact_unique_name_and_native_value(body, kind):
    report = first(("Name,Rated power [MW]\n" + body).encode(), "example.csv")
    assert report["kind"] == "units" and report["component_class"] == "Generator"
    assert report["columns"][1]["proposal"]["field"] == "p_nom"
    assert report["ready_for"]["kind"] is None
    assert {row["kind"] for row in report["unresolved_rows"]} == {kind}


def test_ready_equipment_mapping_names_its_unresolved_rows():
    report = first(
        b"Name,Rated power [MW]\nExample unit,3.5\nexample unit,4\n", "example.csv"
    )
    assert report["ready_for"]["kind"] == "equipment_table"
    assert report["unresolved_rows"] == [{"cell": "A3", "kind": "component_not_found"}]
    assert report["unresolved_rows_omitted"] == 0


def test_invisible_heading_and_sample_characters_are_visible_replacements():
    result = first(
        workbook([["Name", "Rated\u200b power [MW]"], ["Example\u202e unit", 12]])
    )
    assert result["columns"][1]["header"] == "Rated� power [MW]"
    assert result["columns"][0]["samples"][0]["value"] == "Example� unit"


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("date", "order of day and month"),
        ("decimal", "1.250"),
    ],
)
def test_ambiguous_load_inputs_cannot_be_ready(case, message):
    start = datetime(2025, 1, 1)
    rows = ["Time;Example load [MW]"]
    for h in range(8760):
        stamp = start + timedelta(hours=h)
        label = (
            stamp.strftime("%d.%m.%Y %H:%M") if case == "date" else stamp.isoformat()
        )
        value = (
            "1.250"
            if case == "decimal" and h == 5
            else str(stamp.month * 100 + stamp.day)
        )
        rows.append(f"{label};{value}")
    result = first("\n".join(rows).encode(), "example.csv")
    assert result["kind"] == "series"
    assert result["ready_for"]["kind"] is None
    assert message in result["ready_for"]["why"]
    if case == "decimal":
        assert result["columns"][1]["numbers"] == 8759
        assert result["columns"][1]["lowest"] == 101


def test_invisible_sheet_name_does_not_escape_via_ready_arguments():
    book = Workbook()
    sheet = book.active
    sheet.title = "Example\u200b sheet"
    sheet.append(["Name", "Rated power [MW]"])
    sheet.append(["Example unit", 12])
    out = BytesIO()
    book.save(out)
    result = first(out.getvalue())
    assert result["name"] == "Example� sheet"
    assert "\u200b" not in json.dumps(result, ensure_ascii=False)
    assert result["ready_for"]["kind"] is None
