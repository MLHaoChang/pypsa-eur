"""
Opening an uploaded .xlsx safely, shared by the workbook readers (the Excel
input workbook, the DGS workbook): one path, so no reader is looser than
another (GK B E2, GK A2 X5).

- The zip is checked before openpyxl sees it: member count and inflated size
  against `excel_layout.LIMITS`.
- A sheet's declared size is checked before any cell is read (a small file
  can declare A1:XFD1048576), and rows are counted as they stream.
- `open_workbook` opens read-only, without external links, and keeps
  formulas as formulas (`data_only=False`): a reader sees a formula cell as
  one and never takes its cached value, or its absence, for data.
- openpyxl hardens its XML parser only when defusedxml is importable;
  ``pypsa-gui/backend/tests/test_packaging_requirements.py`` pins that it is.

No pypsa here: a sniff can open a workbook without loading the engine.
"""

from __future__ import annotations

import logging
import pathlib
import re
import zipfile
import zlib
from functools import cache
from io import BytesIO
from xml.parsers import expat

from gridspine.ingest import excel_layout as L

logger = logging.getLogger(__name__)


_SHEET_NAMESPACES = frozenset(
    {
        "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "http://purl.oclc.org/ooxml/spreadsheetml/main",
    }
)
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
_MAX_XML_DEPTH = 128
_MAX_XML_NAMES = 32_768
_MAX_XML_NAME_BYTES = 256
_MAX_STYLES = 100_000


class NotXlsxArchiveError(L.ImportFormatError):
    """The input does not have a readable ZIP archive container."""


def _limit(key: str, value: int) -> None:
    if value > L.LIMITS[key]:
        raise L.ImportLimitError(key, value)


class _WorkbookLimitError(L.ImportLimitError):
    """A shared workbook limit that is local to this guard, not layout-wide."""

    def __init__(self, limit: str, value: int, maximum: int):
        self.limit = limit
        self.value = value
        L.ImportFormatError.__init__(
            self,
            f"The workbook is too large: {limit.replace('_', ' ')} {value:,} "
            f"exceeds {maximum:,}.",
        )


def _bounded(limit: str, value: int, maximum: int) -> None:
    if value > maximum:
        raise _WorkbookLimitError(limit, value, maximum)


@cache
def _column(letters: str) -> int:
    # Only Excel column letters of at most three characters reach this cache.
    out = 0
    for letter in letters:
        out = out * 26 + ord(letter) - ord("A") + 1
    return out


def _coordinates(ref: str) -> tuple[int, int]:
    match = _CELL.fullmatch(ref)
    if match is None:
        raise L.ImportFormatError("The workbook contains an invalid cell reference.")
    return int(match[2]), _column(match[1])


def _refuse_xml(*_args) -> None:
    raise L.ImportFormatError("The workbook contains an unsafe XML declaration.")


class _Part:
    """Keep worksheet extents and optionally formula coordinates, without cell values."""

    def __init__(
        self,
        formulas: bool,
        names: set[str] | None = None,
        namespaces: set[str] | None = None,
    ):
        self.depth = 0
        self.prefix = ""
        self.kind = ""
        self.names = names if names is not None else set()
        self.namespaces = namespaces if namespaces is not None else set()
        self.sheets = 0
        self.styles = 0
        self.row = self.col = self.height = self.width = 0
        self.cells_seen = 0
        self.rows_seen = 0
        self.cell: tuple[int, int] | None = None
        self.formulas: set[tuple[int, int]] | None = set() if formulas else None

    def check_name_budget(self) -> None:
        _bounded("xml_names", len(self.names) * (len(self.namespaces) + 2), _MAX_XML_NAMES)

    def name(self, name: str) -> None:
        if name in self.names:
            return
        if len(name.rsplit("|", 1)[-1].encode("utf-8")) > _MAX_XML_NAME_BYTES:
            raise L.ImportFormatError(
                "The workbook contains an XML name that is too long."
            )
        self.names.add(name)
        self.check_name_budget()

    def namespace(self, _prefix: str | None, uri: str | None) -> None:
        if uri and len(uri.encode("utf-8")) > _MAX_XML_NAME_BYTES:
            raise L.ImportFormatError(
                "The workbook contains an XML namespace that is too long."
            )
        if uri and uri not in self.namespaces:
            self.namespaces.add(uri)
            self.check_name_budget()

    def bounds(self, row: int, col: int) -> None:
        _limit("rows", row)
        _limit("columns", col)
        self.height = max(self.height, row)
        self.width = max(self.width, col)
        _limit("cells", self.height * self.width)

    def start(self, qualified: str, attrs: dict[str, str]) -> None:
        self.depth += 1
        if self.depth > _MAX_XML_DEPTH:
            raise L.ImportFormatError("The workbook contains XML nested too deeply.")
        if qualified not in self.names:
            self.name(qualified)
        for key in attrs:
            if key not in self.names:
                self.name(key)
        if self.depth == 1:
            ns, _, tag = qualified.rpartition("|")
            if ns in _SHEET_NAMESPACES:
                self.kind = tag
                self.prefix = ns + "|"
        elif self.kind == "workbook":
            if qualified == self.prefix + "sheet":
                self.sheets += 1
                _limit("sheets", self.sheets)
        elif self.kind == "styleSheet" and qualified == self.prefix + "xf":
            self.styles += 1
            _bounded("styles", self.styles, _MAX_STYLES)
        elif self.kind == "worksheet" and (
            self.depth <= 4 or (self.depth == 5 and self.formulas is not None)
        ):
            self.worksheet_element(qualified, attrs)

    def worksheet_element(self, qualified: str, attrs: dict[str, str]) -> None:
        if self.depth == 2 and qualified == self.prefix + "dimension":
            ref = attrs.get("ref")
            if ref:
                self.bounds(*_coordinates(ref.rsplit(":", 1)[-1].replace("$", "")))
        elif self.depth == 3 and qualified == self.prefix + "row":
            raw = attrs.get("r")
            if raw is not None and (not re.fullmatch(r"[1-9][0-9]{0,6}", raw)):
                raise L.ImportFormatError(
                    "The workbook contains an invalid row reference."
                )
            self.rows_seen += 1
            _limit("rows", self.rows_seen)
            self.row = int(raw) if raw is not None else self.row + 1
            self.col = 0
            self.bounds(self.row, self.width)
        elif self.depth == 4 and qualified == self.prefix + "c":
            ref = attrs.get("r")
            row, self.col = _coordinates(ref) if ref else (self.row, self.col + 1)
            self.cells_seen += 1
            _limit("cells", self.cells_seen)
            if row > self.height or self.col > self.width:
                self.bounds(row, self.col)
            if self.formulas is not None:
                self.cell = (row, self.col)
        elif self.depth == 5 and qualified == self.prefix + "f":
            if self.formulas is not None and self.cell is not None:
                self.formulas.add(self.cell)

    def end(self, _qualified: str) -> None:
        if self.depth == 4:
            self.cell = None
        self.depth -= 1


def _scan(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    formulas: bool,
    names: set[str],
    namespaces: set[str],
) -> _Part:
    part = _Part(formulas, names, namespaces)
    with archive.open(info) as stream:
        head = stream.read(1 << 16)
        xml = info.filename.lower().endswith((".xml", ".rels"))
        if not xml and not head.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<"):
            return part
        parser = expat.ParserCreate(namespace_separator="|")
        parser.StartDoctypeDeclHandler = _refuse_xml
        parser.ExternalEntityRefHandler = _refuse_xml
        parser.StartNamespaceDeclHandler = part.namespace
        parser.StartElementHandler = part.start
        parser.EndElementHandler = part.end
        parser.Parse(head, not head)
        if head:
            while chunk := stream.read(1 << 16):
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
    return part


def check_xlsx(
    source: str | pathlib.Path | bytes, *, formulas: bool = False
) -> dict[str, set[tuple[int, int]]]:
    """Bound archive and worksheet work before a native workbook reader opens it."""
    try:
        archive = zipfile.ZipFile(
            BytesIO(source) if isinstance(source, bytes) else source
        )
    except zipfile.BadZipFile as exc:
        raise NotXlsxArchiveError(
            "The file is not an Excel workbook (.xlsx)."
        ) from exc
    except (
        zipfile.LargeZipFile,
        OSError,
        NotImplementedError,
        ValueError,
        EOFError,
    ) as exc:
        raise L.ImportFormatError("The file is not an Excel workbook (.xlsx).") from exc
    cells = sheets = styles = 0
    found = {}
    names: set[str] = set()
    namespaces: set[str] = set()
    try:
        with archive:
            infos = archive.infolist()
            _limit("zip_members", len(infos))
            _limit("uncompressed_bytes", sum(info.file_size for info in infos))
            for info in infos:
                if info.is_dir():
                    continue
                part = _scan(archive, info, formulas, names, namespaces)
                styles += part.styles
                _bounded("styles", styles, _MAX_STYLES)
                if part.kind != "worksheet":
                    continue
                sheets += 1
                cells += max(part.cells_seen, part.height * part.width)
                _limit("sheets", sheets)
                _limit("workbook_cells", cells)
                if part.formulas:
                    found[info.filename] = part.formulas
    except (
        expat.ExpatError,
        zlib.error,
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        OSError,
        NotImplementedError,
        ValueError,
        EOFError,
        RuntimeError,
    ) as exc:
        if isinstance(exc, L.ImportFormatError):
            raise
        raise L.ImportFormatError("The file is not a readable Excel workbook.") from exc
    return found


def check_zip(path: pathlib.Path) -> None:
    check_xlsx(path)


def declared_within_limits(ws) -> int:
    """
    Refuse a sheet whose declared size passes the limits before any cell is read
    (E2): a small file can declare A1:XFD1048576.
    """
    rows, cols = ws.max_row or 0, ws.max_column or 0
    if rows > L.LIMITS["rows"]:
        raise L.ImportLimitError("rows", rows)
    if cols > L.LIMITS["columns"]:
        raise L.ImportLimitError("columns", cols)
    if rows * cols > L.LIMITS["cells"]:
        raise L.ImportLimitError("cells", rows * cols)
    return rows * cols


def capped(rows):
    """Each (row number, row), refusing past the row and column limits."""
    for r, row in enumerate(rows, start=1):
        if r > L.LIMITS["rows"]:
            raise L.ImportLimitError("rows", r)
        if len(row) > L.LIMITS["columns"]:
            raise L.ImportLimitError("columns", len(row))
        yield r, row


def open_workbook(path: pathlib.Path):
    """
    The workbook at `path`, read-only, formulas kept, no external links;
    refused as `excel_layout.ImportFormatError` when it is not a readable
    .xlsx or passes a limit. The caller closes it.
    """
    import openpyxl

    check_zip(path)
    try:
        wb = openpyxl.load_workbook(
            path, read_only=True, data_only=False, keep_links=False
        )
    except Exception as exc:  # noqa: BLE001 - any parser failure is one refusal
        logger.warning("Workbook %s refused as unreadable", path.name, exc_info=True)
        raise L.ImportFormatError("The file is not a readable Excel workbook.") from exc
    if len(wb.sheetnames) > L.LIMITS["sheets"]:
        wb.close()
        raise L.ImportLimitError("sheets", len(wb.sheetnames))
    return wb


#: Sheet names only the app's Excel workbooks use: the input workbook's own
#: sheets (``excel_layout``) and the older export's ``network`` sheet.
EXCEL_SHEETS = frozenset(
    {L.ABOUT, L.HORIZON, L.TIME_SERIES, "network"} | {sheet for _, sheet, _ in L.SHEETS}
)


def is_excel_input_workbook(path) -> bool:
    """
    Whether the workbook at ``path`` has a sheet only the app's Excel
    workbooks use (``EXCEL_SHEETS``), for the import registry to route a
    ``.xlsx``. Sheet names only, no cell is read; a file that cannot be
    opened safely is not one.
    """
    try:
        wb = open_workbook(pathlib.Path(path))
    except L.ImportFormatError:
        return False
    try:
        return bool(EXCEL_SHEETS & set(wb.sheetnames))
    finally:
        wb.close()
