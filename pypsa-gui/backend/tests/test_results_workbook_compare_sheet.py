# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

from dataclasses import replace
from io import BytesIO
from time import perf_counter

import pytest
from openpyxl import Workbook, load_workbook

from services.compare.many import Column, Figure, table
from services.results_workbook.cells import NOT_ESTABLISHED
from services.results_workbook.compare_sheet import write_comparison


BASIS = {
    "hours": 8760,
    "years": [2030, 2040],
    "way": "joint",
    "currency": "EUR",
    "money_year": 2025,
    "price_basis": "real",
}


def scenario(id, figures, *, name=None, state="up_to_date", **basis):
    return Column(id, id if name is None else name, state, BASIS | basis, figures)


def reload_sheet(comparison, *, title="Comparison", book=None):
    workbook = Workbook() if book is None else book
    sheet = write_comparison(workbook, comparison, title=title)
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return load_workbook(output)[sheet.title]


@pytest.fixture
def comparison():
    figures = {
        "cost": Figure(100, "k€", "Costs", "Total cost", "lower", kind="money"),
        "zero": Figure(0, "k€", "Costs", "Zero base", kind="money"),
        "rate": Figure(6, "%", "Checks", "Return", "higher", kind="rate"),
        "size": Figure(1.234567891234, "MW", "Checks", "Power", kind="other"),
        "text": Figure("=1+1", "", "Checks", "@check", kind="other"),
        "yes": Figure(True, "", "Checks", "Yes or no", kind="other"),
        "missing": Figure(None, "MW", "Checks", "Unknown", kind="other"),
    }
    changed = {
        key: replace(figure, value=value)
        for (key, figure), value in zip(
            figures.items(),
            [112.5, 10, 9, 1.445678912345, "+other", False, 1],
            strict=True,
        )
    }
    base = scenario("base", figures, name="=1+1")
    return table(
        [
            scenario("current", changed, name="B"),
            base,
            scenario("currency", changed, name="+same", currency="USD"),
            scenario("year", changed, name="+same", money_year=2020),
            scenario(
                "units", {"size": replace(changed["size"], unit="kW")}, name="@units"
            ),
            scenario("old", changed, name="Old\x01" + "!" * 300, state="out_of_date"),
            scenario("failed", {}, name="@failed", state="failed", money_year=None),
        ],
        base_id=base.id,
    )


def test_round_trip_preserves_every_table_cell(comparison):
    sheet = reload_sheet(comparison)
    assert sheet["A1"].value == "Comparison"
    assert sheet["A1"].font.bold
    assert (sheet["A2"].value, sheet["B2"].value) == ("Base", "=1+1")
    assert sheet.freeze_panes == "B8"
    assert sheet.column_dimensions["A"].width > sheet.column_dimensions["B"].width
    assert [sheet.cell(7, c).value for c in range(1, 9)] == [
        "Label",
        "Unit",
        "Value",
        "Reason",
        "Value",
        "Difference",
        "%",
        "Reason",
    ]

    starts = [3, 5, 9, 13, 17, 21, 25]
    for start, column in zip(starts, comparison.columns, strict=True):
        assert [sheet.cell(r, start).value for r in (3, 4, 5, 6)] == [
            column.name.replace("\x01", "�"),
            column.state,
            column.currency,
            column.money_year if column.money_year is not None else NOT_ESTABLISHED,
        ]
    for address in ("B2", "C3", "I3", "M3", "Q3", "U3", "Y3"):
        assert sheet[address].data_type == "s"
    assert all(cell.data_type != "f" for line in sheet for cell in line)

    assert (sheet["A8"].value, sheet["A11"].value) == ("Costs", "Checks")
    assert sheet["A8"].font.bold and sheet["A11"].font.bold
    for r, row in zip([9, 10, 12, 13, 14, 15, 16], comparison.rows, strict=True):
        assert sheet.cell(r, 1).value == row.label
        assert sheet.cell(r, 2).value
        for index, (start, column) in enumerate(
            zip(starts, comparison.columns, strict=True)
        ):
            cell = row.cells[column.id]
            fields = (
                (cell.value, cell.diff_abs, cell.diff_pct) if index else (cell.value,)
            )
            for offset, value in enumerate(fields):
                written = sheet.cell(r, start + offset)
                if value is None:
                    assert written.value == NOT_ESTABLISHED
                    assert sheet.cell(r, start + len(fields)).value not in (None, "—")
                elif isinstance(value, bool):
                    assert written.value is value and written.data_type == "b"
                elif isinstance(value, (float, int)):
                    # XLSX stores at most 16 significant digits through openpyxl.
                    assert written.value == float(format(value, ".16g"))
                    assert (
                        written.data_type == "n" and written.number_format != "General"
                    )
                else:
                    assert written.value == value and written.data_type == "s"
            expected = cell.reason
            if expected is None and cell.diff_unit == "percentage points":
                expected = "difference in percentage points"
            assert sheet.cell(r, start + len(fields)).value == (expected or "—")

    assert [sheet.cell(18, i).value for i in range(1, 3)] == [
        "Better",
        "Higher or lower describes the preferred value for the indicated metric.",
    ]
    assert [line[:3] for line in list(sheet.values)[18:20]] == [
        ("Total cost", "lower", "Costs"),
        ("Return", "higher", "Checks"),
    ]
    assert [(sheet.cell(r, 1).value, sheet.cell(r, 2).value) for r in (22, 23)] == [
        (comparison.columns[-2].name.replace("\x01", "�"), "out_of_date"),
        ("@failed", "failed"),
    ]


def test_hand_calculation_mixed_bases_and_percentage_points(comparison):
    sheet = reload_sheet(comparison)
    assert [sheet.cell(9, i).value for i in (3, 5, 6, 7)] == [100, 112.5, 12.5, 12.5]
    assert "%" not in sheet["G9"].number_format
    assert sheet["G10"].value == NOT_ESTABLISHED
    assert sheet["H10"].value == "no percent: the base is not above zero"

    for value, reason, amount in (
        ("I9", "L9", "different currency"),
        ("M9", "P9", "different money year"),
        ("Q13", "T13", "different units"),
    ):
        cell = sheet[value]
        assert cell.data_type == "n"
        assert sheet.cell(cell.row, cell.column + 1).value == NOT_ESTABLISHED
        assert sheet.cell(cell.row, cell.column + 2).value == NOT_ESTABLISHED
        assert sheet[reason].value == amount
    assert "+same (I: k€ [USD, 2025 money year])" in sheet["B9"].value
    assert "+same (M: k€ [EUR, 2020 money year])" in sheet["B9"].value
    assert "USD, 2025 money year" in sheet["I9"].number_format
    assert "EUR, 2020 money year" in sheet["M9"].number_format
    assert "kW" in sheet["Q13"].number_format

    assert sheet["F12"].value == 3
    assert "percentage points" in sheet["F12"].number_format
    assert sheet["G12"].value == NOT_ESTABLISHED
    assert sheet["H12"].value == "difference in percentage points"
    assert sheet["H12"].data_type == "s"


def test_unsafe_unit_stays_in_literal_unit_mapping():
    figure = Figure(3.125, "MW", "Sizes", "Size", kind="other")
    unsafe = 'kW";0%;[Red]"\x01'
    base = scenario("base", {"size": figure})
    peer = scenario(
        "peer", {"size": replace(figure, value=4.125, unit=unsafe)}, name="@peer"
    )
    sheet = reload_sheet(table([base, peer], base_id="base"))
    assert '@peer (E: kW";0%;[Red]"�)' in sheet["B9"].value
    assert sheet["E9"].value == 4.125
    assert sheet["E9"].number_format == "#,##0.00########"


def test_empty_text_and_excel_error_words_remain_literal():
    literal = Figure("#N/A", "", "Checks", "#N/A", kind="other")
    empty = Figure("", "", "Checks", "Empty", kind="other")
    base = scenario("base", {"literal": literal, "empty": empty}, name="#N/A")
    peer = scenario("peer", {"literal": literal})
    sheet = reload_sheet(table([base, peer], base_id="base"))

    for address in ("B2", "C3", "A9", "C9", "E9"):
        assert (sheet[address].value, sheet[address].data_type) == ("#N/A", "s")
    assert (sheet["C10"].value, sheet["C10"].data_type) == ("", "s")
    assert sheet["E10"].value == NOT_ESTABLISHED
    assert sheet["H10"].value not in (None, "—")


@pytest.mark.parametrize("wide_units", [False, True])
def test_large_mixed_unit_mapping_keeps_every_value_identified(wide_units):
    units = [f'"u{i}"' + ("u" * 700 + "\x01" if wide_units else "") for i in range(50)]
    columns = [
        scenario(
            str(i),
            {"size": Figure(i + 0.125, unit, "Sizes", "Size", kind="other")},
            name=f"S{i:03}" + "n" * 700,
        )
        for i, unit in enumerate(units)
    ]
    sheet = reload_sheet(table(columns, base_id="0"))

    last = sheet.cell(9, 197)
    assert (last.value, last.data_type) == (49.125, "n")
    if wide_units:
        assert sheet["B9"].value == "See notes on the value cells for units."
        assert sheet["C9"].comment is not None
        assert last.comment is not None
        assert sheet["C9"].comment.text == units[0].replace("\x01", "�")
        assert last.comment.text == units[-1].replace("\x01", "�")
    else:
        assert f"{last.column_letter}: {units[-1]}" in sheet["B9"].value


def test_export_uses_finished_values_without_recalculating():
    figure = Figure(30, "MW", "Sizes", "Size", kind="other")
    base = scenario("base", {"size": figure}, state="out_of_date")
    peer = scenario("peer", {"size": replace(figure, value=107)})
    result = table([base, peer], base_id="base")
    row = result.rows[0]
    cells = dict(row.cells)
    cells["peer"] = replace(
        cells["peer"], diff_abs=9.75, diff_pct=17.125, reason="Stored differences"
    )
    sheet = reload_sheet(replace(result, rows=(replace(row, cells=cells),)))
    assert (sheet["F9"].value, sheet["G9"].value, sheet["H9"].value) == (
        9.75,
        17.125,
        "Stored differences",
    )
    assert (sheet["A13"].value, sheet["B13"].value) == ("base", "out_of_date")


def test_untrusted_sheet_names_are_valid_and_unique():
    workbook = Workbook()
    workbook.active.title = "comparison"
    comparison = table([scenario("base", {})], base_id="base")
    assert reload_sheet(comparison, book=workbook).title == "Comparison (2)"
    unsafe = "=+@'bad:/?*[\\]\x01" + "x" * 300
    first = reload_sheet(comparison, title=unsafe, book=workbook)
    second = reload_sheet(comparison, title=unsafe.upper(), book=workbook)
    assert first.title.casefold() != second.title.casefold()
    assert second.title.endswith(" (2)")
    for sheet, title in ((first, unsafe), (second, unsafe.upper())):
        assert len(sheet.title) <= 31
        assert not set(sheet.title).intersection(":/?*[\\]\x01'")
        assert sheet["A1"].value == title.replace("\x01", "�")
        assert sheet["A1"].data_type == "s"
    assert reload_sheet(comparison, title="  ", book=workbook).title == "Comparison (3)"
    assert reload_sheet(comparison, title="History", book=workbook).title != "History"


def test_base_only_and_no_rows():
    no_rows = reload_sheet(table([scenario("base", {})], base_id="base"))
    assert no_rows.max_column == 4
    assert no_rows["A8"].value is None
    assert no_rows["A9"].value == "Better"
    base = scenario(
        "base", {"size": Figure(None, "MW", "Sizes", "=size", kind="other")}
    )
    base_only = reload_sheet(table([base], base_id="base"))
    assert base_only.max_column == 4
    assert base_only["A9"].value == "=size" and base_only["A9"].data_type == "s"
    assert base_only["C9"].value == NOT_ESTABLISHED
    assert base_only["D9"].value == "no value"


def test_excel_column_limit_refuses_before_writing():
    columns = [scenario(str(i), {}) for i in range(4097)]
    workbook = Workbook()
    before = workbook.sheetnames
    with pytest.raises(ValueError, match=r"Excel.*16,384.*columns"):
        write_comparison(workbook, table(columns, base_id="0"))
    assert workbook.sheetnames == before

    at_limit = write_comparison(workbook, table(columns[:-1], base_id="0"))
    assert at_limit.max_column == 16_384
    assert at_limit["XFD7"].value == "Reason"


def test_200_rows_and_50_scenarios_write_and_save_under_five_seconds(capsys):
    result = table(
        [
            scenario(
                str(i),
                {
                    str(j): Figure(
                        100 + j + i / 8,
                        ("MW", "k€")[j // 100],
                        ("Sizes", "Costs")[j // 100],
                        f"Metric {j}",
                        kind=("other", "money")[j // 100],
                    )
                    for j in range(200)
                },
            )
            for i in range(50)
        ],
        base_id="0",
    )
    workbook = Workbook()
    output = BytesIO()
    start = perf_counter()
    sheet = write_comparison(workbook, result)
    workbook.save(output)
    elapsed = perf_counter() - start
    with capsys.disabled():
        print(f"200 rows × 50 scenarios, write and save: {elapsed:.3f} s")
    assert elapsed < 5
    assert sheet.max_column == 200
    assert sheet.cell(209, 198).value == 49 / 8
