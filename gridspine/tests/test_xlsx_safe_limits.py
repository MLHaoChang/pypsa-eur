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
                    lambda match: match.group(1)
                    + b" "
                    + declarations.encode()
                    + b">",
                    content,
                    count=1,
                )
            changed.writestr(member, content)
    with ZipFile(BytesIO(rebuilt.getvalue())) as archive:
        part_products = []
        names = set()
        namespaces = set()
        for member in archive.infolist():
            part_names = set()
            part_namespaces = set()
            xlsx_safe._scan(archive, member, False, part_names, part_namespaces)
            if part_names:
                part_products.append(len(part_names) * (len(part_namespaces) + 2))
            xlsx_safe._scan(archive, member, False, names, namespaces)
        product = len(names) * (len(namespaces) + 2)
    assert max(part_products) < product
    monkeypatch.setattr(xlsx_safe, "_MAX_XML_NAMES", product)
    xlsx_safe.check_xlsx(rebuilt.getvalue())
    monkeypatch.setattr(xlsx_safe, "_MAX_XML_NAMES", product - 1)
    with pytest.raises(layout.ImportLimitError) as caught:
        xlsx_safe.check_xlsx(rebuilt.getvalue())
    assert caught.value.limit == "xml_names"


def test_style_records_are_capped(monkeypatch):
    data = _workbook()
    with ZipFile(BytesIO(data)) as archive:
        styles = archive.read("xl/styles.xml")
    style_count = len(re.findall(rb"<(?:[a-zA-Z0-9_]+:)?xf(?:\s|>)", styles))
    rebuilt = BytesIO()
    with ZipFile(BytesIO(data)) as original, ZipFile(rebuilt, "w") as changed:
        for member in original.infolist():
            content = original.read(member.filename)
            changed.writestr(member, content)
            if member.filename == "xl/styles.xml":
                changed.writestr("xl/styles-copy.xml", content)
    monkeypatch.setattr(xlsx_safe, "_MAX_STYLES", style_count * 2)
    xlsx_safe.check_xlsx(rebuilt.getvalue())
    monkeypatch.setattr(xlsx_safe, "_MAX_STYLES", style_count * 2 - 1)
    with pytest.raises(layout.ImportLimitError) as caught:
        xlsx_safe.check_xlsx(rebuilt.getvalue())
    assert caught.value.limit == "styles"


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
