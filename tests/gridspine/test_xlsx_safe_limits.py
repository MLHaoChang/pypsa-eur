# SPDX-License-Identifier: MIT
"""The Excel guard checks ordinary workbooks before any reader opens them."""

import re
from io import BytesIO
from zipfile import ZipFile

import openpyxl
import pytest

from gridspine.ingest import excel_layout as layout
from gridspine.ingest import xlsx_safe


def _workbook(sheets=1):
    book = openpyxl.Workbook()
    for index in range(sheets):
        sheet = book.active if index == 0 else book.create_sheet()
        sheet.append(["Year", "Value"])
        sheet.append([2030, 12])
        sheet.append([2040, 18])
    data = BytesIO()
    book.save(data)
    return data.getvalue()


@pytest.mark.parametrize("input_kind", ["bytes", "path"])
@pytest.mark.parametrize(
    ("limit", "sheets", "at_limit"),
    [
        ("rows", 1, 3),
        ("columns", 1, 2),
        ("cells", 1, 6),
        ("workbook_cells", 2, 12),
        ("sheets", 2, 2),
        ("zip_members", 1, None),
        ("uncompressed_bytes", 1, None),
    ],
)
def test_ordinary_workbook_at_and_above_each_limit(
    monkeypatch, tmp_path, input_kind, limit, sheets, at_limit
):
    data = _workbook(sheets)
    if at_limit is None:
        with ZipFile(BytesIO(data)) as archive:
            at_limit = (
                len(archive.infolist())
                if limit == "zip_members"
                else sum(member.file_size for member in archive.infolist())
            )
    source = data
    if input_kind == "path":
        source = tmp_path / "Example.xlsx"
        source.write_bytes(data)

    monkeypatch.setitem(layout.LIMITS, limit, at_limit)
    xlsx_safe.check_xlsx(source)
    monkeypatch.setitem(layout.LIMITS, limit, at_limit - 1)
    with pytest.raises(layout.ImportLimitError) as caught:
        xlsx_safe.check_xlsx(source)
    assert caught.value.limit == limit


def test_plain_text_is_refused_as_an_unreadable_workbook():
    with pytest.raises(layout.ImportFormatError, match="not an Excel workbook"):
        xlsx_safe.check_xlsx(b"Example plain text")


def test_plain_text_has_a_distinct_non_zip_refusal():
    with pytest.raises(xlsx_safe.NotXlsxArchiveError):
        xlsx_safe.check_xlsx(b"Example plain text")


def test_malformed_xml_in_a_valid_zip_is_not_a_non_zip_refusal():
    rebuilt = BytesIO()
    with ZipFile(BytesIO(_workbook())) as original, ZipFile(rebuilt, "w") as changed:
        for member in original.infolist():
            content = original.read(member.filename)
            if member.filename == "xl/workbook.xml":
                content = b"<workbook"
            changed.writestr(member, content)
    with pytest.raises(layout.ImportFormatError) as caught:
        xlsx_safe.check_xlsx(rebuilt.getvalue())
    assert not isinstance(caught.value, xlsx_safe.NotXlsxArchiveError)


def test_distinct_xml_names_and_namespaces_are_capped_across_parts(
    monkeypatch,
):
    data = _workbook()
    source = BytesIO(data)
    rebuilt = BytesIO()
    with ZipFile(source) as original, ZipFile(rebuilt, "w") as changed:
        for member in original.infolist():
            content = original.read(member.filename)
            if member.filename in {"docProps/app.xml", "docProps/core.xml"}:
                declarations = " ".join(
                    f'xmlns:extra{index}="urn:unique:{member.filename}:{index}"'
                    for index in range(60)
                )
                content = re.sub(
                    rb"(<[^!?][^>]*?)>",
                    lambda match: match.group(1) + b" " + declarations.encode() + b">",
                    content,
                    count=1,
                )
            changed.writestr(member, content)
    with ZipFile(BytesIO(rebuilt.getvalue())) as archive:
        totals = xlsx_safe._XmlBudget()
        per_part = []
        for member in archive.infolist():
            single = xlsx_safe._XmlBudget()
            xlsx_safe._scan(archive, member, single)
            per_part.append(single)
            xlsx_safe._scan(archive, member, totals)
    for setting, limit, attr in (
        ("_MAX_XML_NAMES", "xml_names", "names"),
        ("_MAX_XML_NAMESPACES", "xml_namespaces", "namespaces"),
    ):
        total = len(getattr(totals, attr))
        assert max(len(getattr(part, attr)) for part in per_part) < total
        monkeypatch.setattr(xlsx_safe, setting, total)
        xlsx_safe.check_xlsx(rebuilt.getvalue())
        with monkeypatch.context() as bounded:
            bounded.setattr(xlsx_safe, setting, total - 1)
            with pytest.raises(layout.ImportLimitError) as caught:
                xlsx_safe.check_xlsx(rebuilt.getvalue())
            assert caught.value.limit == limit


def test_style_records_are_capped(monkeypatch):
    data = _workbook()
    with ZipFile(BytesIO(data)) as archive:
        styles = archive.read("xl/styles.xml")
    style_count = len(re.findall(rb"<(?:[a-zA-Z0-9_]+:)?xf(?:\s|>)", styles))
    rebuilt = BytesIO()
    with ZipFile(BytesIO(data)) as original, ZipFile(rebuilt, "w") as changed:
        for member in original.infolist():
            content = original.read(member.filename)
            if member.filename == "[Content_Types].xml":
                content = content.replace(
                    b"</Types>",
                    b'<Override PartName="/xl/styles-copy.xml" ContentType="'
                    b'application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                    b"</Types>",
                )
            changed.writestr(member, content)
            if member.filename == "xl/styles.xml":
                changed.writestr("xl/styles-copy.xml", content)
    monkeypatch.setattr(xlsx_safe, "_MAX_STYLES", style_count * 2)
    xlsx_safe.check_xlsx(rebuilt.getvalue())
    monkeypatch.setattr(xlsx_safe, "_MAX_STYLES", style_count * 2 - 1)
    with pytest.raises(layout.ImportLimitError) as caught:
        xlsx_safe.check_xlsx(rebuilt.getvalue())
    assert caught.value.limit == "styles"


def test_button_text_is_ignored_but_its_archive_size_counts(monkeypatch):
    rebuilt = BytesIO()
    with ZipFile(BytesIO(_workbook())) as original, ZipFile(rebuilt, "w") as changed:
        for member in original.infolist():
            changed.writestr(member, original.read(member))
        changed.writestr(
            "xl/drawings/vmlDrawing1.vml",
            '<xml xmlns:v="urn:schemas-microsoft-com:vml"><v:textbox>'
            "<div>First line<br>Second line</div></v:textbox></xml>",
        )
        total = sum(member.file_size for member in changed.infolist())
    monkeypatch.setitem(layout.LIMITS, "uncompressed_bytes", total)
    xlsx_safe.check_xlsx(rebuilt.getvalue())
    monkeypatch.setitem(layout.LIMITS, "uncompressed_bytes", total - 1)
    with pytest.raises(layout.ImportLimitError) as caught:
        xlsx_safe.check_xlsx(rebuilt.getvalue())
    assert caught.value.limit == "uncompressed_bytes"


def test_ordinary_metadata_obeys_the_workbook_element_budget(monkeypatch):
    data = _workbook()
    with ZipFile(BytesIO(data)) as archive:
        budget = xlsx_safe._XmlBudget()
        for member in archive.infolist():
            xlsx_safe._scan(archive, member, budget)
    monkeypatch.setattr(xlsx_safe, "_MAX_OTHER_ELEMENTS", budget.other_elements)
    xlsx_safe.check_xlsx(data)
    monkeypatch.setattr(xlsx_safe, "_MAX_OTHER_ELEMENTS", budget.other_elements - 1)
    with pytest.raises(layout.ImportLimitError) as caught:
        xlsx_safe.check_xlsx(data)
    assert caught.value.limit == "xml_elements"


def test_shared_text_has_its_own_workbook_budget(monkeypatch):
    rebuilt = BytesIO()
    with ZipFile(BytesIO(_workbook())) as original, ZipFile(rebuilt, "w") as changed:
        for member in original.infolist():
            content = original.read(member)
            if member.filename == "[Content_Types].xml":
                content = content.replace(
                    b"</Types>",
                    b'<Override PartName="/xl/sharedStrings.xml" ContentType="'
                    b'application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
                    b"</Types>",
                )
            changed.writestr(member, content)
        changed.writestr(
            "xl/sharedStrings.xml",
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Year</t></si><si><t>Value</t></si></sst>",
        )
    monkeypatch.setattr(xlsx_safe, "_MAX_SHARED_TEXTS", 2)
    xlsx_safe.check_xlsx(rebuilt.getvalue())
    monkeypatch.setattr(xlsx_safe, "_MAX_SHARED_TEXTS", 1)
    with pytest.raises(layout.ImportLimitError) as caught:
        xlsx_safe.check_xlsx(rebuilt.getvalue())
    assert caught.value.limit == "shared_texts"


def test_formulas_follow_the_workbook_relationship():
    book = openpyxl.Workbook()
    book.active["A1"] = "=1+2"
    output = BytesIO()
    book.save(output)
    moved = BytesIO()
    original_name = b"xl/worksheets/sheet1.xml"
    alternate_name = b"xl/worksheets/readings.part"
    with ZipFile(output) as original, ZipFile(moved, "w") as changed:
        for member in original.infolist():
            name = member.filename
            data = original.read(member)
            if name in {"[Content_Types].xml", "xl/_rels/workbook.xml.rels"}:
                data = data.replace(original_name, alternate_name)
            if name == original_name.decode():
                name = alternate_name.decode()
                text = data.decode().removeprefix(
                    "<?xml version='1.0' encoding='utf-8'?>"
                )
                data = text.encode("utf-16")
            changed.writestr(name, data)
    assert xlsx_safe.check_xlsx(moved.getvalue(), formulas=True) == {
        alternate_name.decode(): {(1, 1)}
    }


def test_recognition_reads_names_and_one_row_without_opening_a_workbook(
    monkeypatch, tmp_path
):
    book = openpyxl.Workbook(write_only=True)
    general = book.create_sheet("General")
    general.append(["FID(a:40)", "Descr(a:40)", "Val(a:40)"])
    general.append(["2", "VERSION", "7.0"])
    book.create_sheet("ElmTerm").append(["FID(a:40)"])
    path = tmp_path / "Description.xlsx"
    book.save(path)

    def forbidden(*args, **kwargs):
        pytest.fail(
            "Recognition should read only the checked names and requested header"
        )

    monkeypatch.setattr(openpyxl, "load_workbook", forbidden)
    monkeypatch.setitem(layout.LIMITS, "rows", 1)
    assert xlsx_safe.recognize_workbook(path, header="General") == (
        {"General", "ElmTerm"},
        ("FID(a:40)", "Descr(a:40)", "Val(a:40)"),
    )
    with pytest.raises(layout.ImportLimitError):
        xlsx_safe.check_xlsx(path)


def test_formula_coordinates_survive_one_native_open(monkeypatch, tmp_path):
    from gridspine.ingest.excel_import import _Sheets

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Example"
    sheet.append(["Reading", "Example formula"])
    sheet.append([42, "=1+2"])
    path = tmp_path / "Example.xlsx"
    book.save(path)
    original = openpyxl.load_workbook
    opens = []

    def load_once(*args, **kwargs):
        opens.append(kwargs.get("data_only"))
        return original(*args, **kwargs)

    monkeypatch.setattr(openpyxl, "load_workbook", load_once)
    parsed = _Sheets(path)
    assert parsed.cell("Example", 2, 1) == 42
    assert parsed.uncached_formula("Example", 2, 2)
    assert opens == [True]


def test_full_load_budget_is_opt_in_and_counts_worksheet_rectangles(monkeypatch):
    data = _workbook()
    monkeypatch.setattr(xlsx_safe, "_MAX_FULL_LOAD_CELLS", 6, raising=False)
    xlsx_safe.check_xlsx(data)
    xlsx_safe.check_xlsx(data, full_load=True)
    monkeypatch.setattr(xlsx_safe, "_MAX_FULL_LOAD_CELLS", 5)
    xlsx_safe.check_xlsx(data)
    with pytest.raises(layout.ImportLimitError, match="full load cells"):
        xlsx_safe.check_xlsx(data, full_load=True)


def test_archive_recognition_delegates_to_zipfile_is_zipfile(monkeypatch):
    data = _workbook()
    calls = []
    real = xlsx_safe.zipfile.is_zipfile

    def record(source):
        calls.append(source)
        return real(source)

    monkeypatch.setattr(xlsx_safe.zipfile, "is_zipfile", record)
    xlsx_safe.check_excel(data)
    assert len(calls) == 1
    assert isinstance(calls[0], BytesIO)


def test_local_name_normalization_is_namespace_independent():
    assert xlsx_safe._local_name("urn:example|comment") == "comment"
    assert xlsx_safe._local_name("comment") == "comment"


def test_optional_record_counters_use_local_names():
    prefix = "http://schemas.openxmlformats.org/spreadsheetml/2006/main|"
    comments = xlsx_safe._XmlBudget()
    part = xlsx_safe._Part(False, comments)
    part.start(prefix + "comments", {})
    part.start("urn:example|comment", {})
    assert comments.comments == 1

    tables = xlsx_safe._XmlBudget()
    part = xlsx_safe._Part(False, tables)
    part.start("table", {})
    assert tables.tables == 1


def test_full_load_cost_counts_merged_cells_independently():
    part = xlsx_safe._Part(False, xlsx_safe._XmlBudget())
    part.height = part.width = part.cells_seen = 1
    part.merged_cells = 2
    assert xlsx_safe._full_load_cost(part) == 3


def test_full_load_cost_counts_linked_cells_independently():
    part = xlsx_safe._Part(False, xlsx_safe._XmlBudget())
    part.height = part.width = part.cells_seen = 1
    part.linked_cells = 2
    assert xlsx_safe._full_load_cost(part) == 3


def test_full_load_budget_counts_ordinary_merged_and_linked_areas(monkeypatch):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["label", "value"])
    sheet.append(["Example", 17])
    sheet.merge_cells("C1:D1")
    sheet["A2"].hyperlink = "https://example.test/"
    output = BytesIO()
    book.save(output)
    data = output.getvalue()

    monkeypatch.setattr(xlsx_safe, "_MAX_FULL_LOAD_CELLS", 9)
    xlsx_safe.check_xlsx(data, full_load=True)
    monkeypatch.setattr(xlsx_safe, "_MAX_FULL_LOAD_CELLS", 8)
    with pytest.raises(layout.ImportLimitError, match="full load cells"):
        xlsx_safe.check_xlsx(data, full_load=True)


def test_non_zip_legacy_input_is_left_for_its_existing_reader(monkeypatch):
    checked = []
    monkeypatch.setattr(xlsx_safe.zipfile, "is_zipfile", lambda source: False)
    monkeypatch.setattr(
        xlsx_safe, "check_xlsx", lambda *args, **kwargs: checked.append(args)
    )
    xlsx_safe.check_excel(b"legacy workbook bytes")
    assert checked == []


def test_cell_attributes_keep_byte_cost_and_only_count_additional_names():
    prefix = next(ns for ns in xlsx_safe._SHEET_NAMESPACES if ns) + "|"
    budget = xlsx_safe._XmlBudget()
    part = xlsx_safe._Part(False, budget)
    part.start(prefix + "worksheet", {})
    part.start(prefix + "sheetData", {})
    part.start(prefix + "row", {"r": "1"})
    attrs = {"r": "A1", "s": "0", "t": "n", "cm": "0"}
    part.start(prefix + "c", attrs)
    assert budget.attributes == 2
    assert budget.attribute_bytes == len("r1rA1s0tncm0")
    assert set(attrs) <= budget.names
