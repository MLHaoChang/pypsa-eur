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
import posixpath
import re
import zipfile
import zlib
from collections import deque
from functools import cache
from io import BytesIO
from xml.etree.ElementTree import TreeBuilder
from xml.parsers import expat

from gridspine.ingest import excel_layout as L

logger = logging.getLogger(__name__)


_SHEET_NAMESPACES = frozenset(
    {
        "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "http://purl.oclc.org/ooxml/spreadsheetml/main",
    }
)
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]*)")
_COLUMN_ONLY = re.compile(r"[A-Z]{1,3}")
_ROW = re.compile(r"[1-9][0-9]*")
_MAX_XML_DEPTH = 128
_MAX_XML_NAMES = 32_768
_MAX_XML_NAMESPACES = 1_024
_MAX_XML_NAME_BYTES = 256
_MAX_STYLES = 100_000
_MAX_OTHER_ELEMENTS = 1_000_000
_MAX_SHARED_TEXTS = 5_000_000
_MAX_XML_ATTRIBUTES = 2_000_000
_MAX_XML_ATTRIBUTE_BYTES = 64 * 1024 * 1024
_MAX_MERGED_RANGES = 100_000
# Full-load readers allocate cells and may iterate the used rectangle.
_MAX_FULL_LOAD_CELLS = 1_000_000
_MAX_COMMENTS = 100_000
_MAX_TABLES = 400
_PACKAGE_NS = "http://schemas.openxmlformats.org/package/2006/"
_RELATIONSHIP_NAMESPACES = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "http://purl.oclc.org/ooxml/officeDocument/relationships",
)
_WORKBOOK_TYPES = (
    "application/vnd.ms-excel.template.macroEnabled.main+xml",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml",
    "application/vnd.ms-excel.sheet.macroEnabled.main+xml",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
)
_OPTIONAL_XML_PARTS = frozenset(
    {"theme", "core-properties", "extended-properties", "custom-properties", "drawing"}
)
_XML_REL_TYPES = frozenset(
    {
        "officedocument",
        "worksheet",
        "chartsheet",
        "sharedstrings",
        "styles",
        "theme",
        "core-properties",
        "extended-properties",
        "custom-properties",
        "drawing",
        "chart",
        "comments",
        "table",
        "pivottable",
        "pivotcachedefinition",
        "pivotcacherecords",
        "externallink",
    }
)


class _FirstRow(Exception):
    """The bounded metadata reader has collected everything it needs."""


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


def _full_load_cost(part: _Part) -> int:
    """Upper-bound materialized cells and the rectangle a reader iterates."""
    return (
        max(part.height * part.width, part.cells_seen + part.merged_cells)
        + part.linked_cells
    )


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
    if len(match[2]) > 7:
        raise L.ImportLimitError("rows", 10_000_000)
    return int(match[2]), _column(match[1])


def _refuse_xml(*_args) -> None:
    raise L.ImportFormatError("The workbook contains an unsafe XML declaration.")


def _local_name(qualified: str) -> str:
    """Return an XML element local name, independent of its namespace URI."""
    return qualified.rpartition("|")[2]


def _tree_name(qualified: str) -> str:
    namespace, _, name = qualified.rpartition("|")
    return f"{{{namespace}}}{name}" if namespace else name


class _XmlBudget:
    def __init__(self):
        self.names: set[str] = set()
        self.namespaces: set[str] = set()
        self.other_elements = 0
        self.shared_texts = 0
        self.attributes = 0
        self.attribute_bytes = 0
        self.comments = 0
        self.tables = 0


class _Part:
    """Keep worksheet extents and optionally formula coordinates, without cell values."""

    def __init__(
        self,
        formulas: bool,
        budget,
        *,
        sheet: bool = False,
        header_only: bool = False,
        bound_declared_rows: bool = True,
        full_load: bool = False,
        element=None,
    ):
        self.depth = 0
        self.prefix = ""
        self.kind = ""
        self.budget = budget
        self.names = budget.names
        self.namespaces = budget.namespaces
        self.expected_sheet = sheet
        self.header_only = header_only
        self.bound_declared_rows = bound_declared_rows
        self.full_load = full_load
        self.element = element
        self.sheets = 0
        self.styles = 0
        self.row = self.col = self.height = self.width = 0
        self.cells_seen = 0
        self.rows_seen = 0
        self.merged_ranges = 0
        self.merged_cells = 0
        self.linked_cells = 0
        self.cell_parts: set[str] = set()
        self.text_levels: set[int] = set()
        self.cell: tuple[int, int] | None = None
        self.formulas: set[tuple[int, int]] | None = set() if formulas else None
        self.sheet_data = self.in_row = self.in_cell = False
        self.inline_text = False
        self.header: TreeBuilder | None = None
        self.header_row = None

    def name(self, name: str) -> None:
        if name in self.names:
            return
        if len(name.rsplit("|", 1)[-1].encode("utf-8")) > _MAX_XML_NAME_BYTES:
            raise L.ImportFormatError(
                "The workbook contains an XML name that is too long."
            )
        self.names.add(name)
        _bounded("xml_names", len(self.names), _MAX_XML_NAMES)

    def namespace(self, _prefix: str | None, uri: str | None) -> None:
        if uri and len(uri.encode("utf-8")) > _MAX_XML_NAME_BYTES:
            raise L.ImportFormatError(
                "The workbook contains an XML namespace that is too long."
            )
        if uri and uri not in self.namespaces:
            self.namespaces.add(uri)
            _bounded("xml_namespaces", len(self.namespaces), _MAX_XML_NAMESPACES)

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
        attributes = len(attrs)
        if (
            self.kind == "worksheet"
            and self.depth == 4
            and self.in_row
            and qualified == self.prefix + "c"
        ):
            attributes -= ("r" in attrs) + ("s" in attrs) + ("t" in attrs)
        self.budget.attributes += attributes
        self.budget.attribute_bytes += sum(
            len(key.encode("utf-8")) + len(value.encode("utf-8"))
            for key, value in attrs.items()
        )
        _bounded("xml_attributes", self.budget.attributes, _MAX_XML_ATTRIBUTES)
        _bounded(
            "xml_attribute_bytes", self.budget.attribute_bytes, _MAX_XML_ATTRIBUTE_BYTES
        )
        if self.depth == 1:
            ns, _, tag = qualified.rpartition("|")
            if ns in _SHEET_NAMESPACES or tag in {"comments", "table"}:
                self.kind = tag
                self.prefix = ns + "|" if ns else ""
            if self.expected_sheet and self.kind != "worksheet":
                self.invalid_sheet()
        if self.element is not None:
            self.element(qualified, attrs)
        if self.kind == "worksheet":
            self.worksheet_element(qualified, attrs)
            if self.header is not None:
                self.header.start(
                    _tree_name(qualified),
                    {_tree_name(key): value for key, value in attrs.items()},
                )
        elif self.kind == "workbook":
            if qualified == self.prefix + "sheet":
                self.sheets += 1
                _limit("sheets", self.sheets)
        elif self.kind == "styleSheet" and qualified == self.prefix + "xf":
            self.styles += 1
            _bounded("styles", self.styles, _MAX_STYLES)
        if self.kind == "comments" and _local_name(qualified) == "comment":
            self.budget.comments += 1
            _bounded("comments", self.budget.comments, _MAX_COMMENTS)
        if self.kind == "table" and _local_name(qualified) == "table":
            self.budget.tables += 1
            _bounded("tables", self.budget.tables, _MAX_TABLES)
        if self.kind == "sst" and qualified == self.prefix + "si":
            self.text_levels.clear()
            self.budget.shared_texts += 1
            _bounded("shared_texts", self.budget.shared_texts, _MAX_SHARED_TEXTS)
        elif not self.data_element(qualified):
            self.budget.other_elements += 1
            _bounded("xml_elements", self.budget.other_elements, _MAX_OTHER_ELEMENTS)

    def data_text(self, qualified: str, direct_depth: int) -> bool:
        if self.depth == direct_depth and qualified == self.prefix + "r":
            self.text_levels.discard(direct_depth + 1)
        if qualified != self.prefix + "t" or self.depth not in (
            direct_depth,
            direct_depth + 1,
        ):
            return False
        if self.depth in self.text_levels:
            return False
        self.text_levels.add(self.depth)
        return True

    def data_element(self, qualified: str) -> bool:
        if self.kind == "sst":
            return self.data_text(qualified, 3)
        if self.kind != "worksheet" or not self.in_row:
            return False
        if self.depth == 3:
            return qualified == self.prefix + "row"
        if self.depth == 4:
            return self.in_cell and qualified == self.prefix + "c"
        if (
            self.depth == 5
            and self.in_cell
            and qualified
            in (
                self.prefix + "v",
                self.prefix + "f",
                self.prefix + "is",
            )
        ):
            if qualified in self.cell_parts:
                return False
            self.cell_parts.add(qualified)
            return True
        return self.inline_text and self.data_text(qualified, 6)

    @staticmethod
    def invalid_sheet() -> None:
        raise L.ImportFormatError("The workbook contains an invalid worksheet.")

    def worksheet_element(self, qualified: str, attrs: dict[str, str]) -> None:
        if _local_name(qualified) == "mergeCell":
            self.merged_ranges += 1
            _bounded("merged_ranges", self.merged_ranges, _MAX_MERGED_RANGES)
            first, _, last = attrs.get("ref", "").partition(":")
            start_row, start_col = _coordinates(first)
            end_row, end_col = _coordinates(last or first)
            if end_row < start_row or end_col < start_col:
                self.invalid_sheet()
            self.bounds(end_row, end_col)
            self.merged_cells += (end_row - start_row + 1) * (end_col - start_col + 1)
            _limit("cells", self.merged_cells)
        if self.full_load and _local_name(qualified) == "hyperlink":
            first, _, last = attrs.get("ref", "").replace("$", "").partition(":")
            start_row, start_col = _coordinates(first)
            end_row, end_col = _coordinates(last or first)
            if end_row < start_row or end_col < start_col:
                self.invalid_sheet()
            self.bounds(end_row, end_col)
            self.linked_cells += (end_row - start_row + 1) * (end_col - start_col + 1)
        if (
            self.depth == 4
            and self.in_row
            and qualified
            not in (
                self.prefix + "c",
                self.prefix + "extLst",
            )
        ):
            self.invalid_sheet()
        if qualified == self.prefix + "sheetData" and self.depth == 2:
            self.sheet_data = True
        elif qualified == self.prefix + "dimension":
            if self.depth != 2:
                self.invalid_sheet()
            ref = attrs.get("ref")
            if ref:
                start, separator, end = ref.replace("$", "").rpartition(":")
                if (
                    separator
                    and _COLUMN_ONLY.fullmatch(start)
                    and _COLUMN_ONLY.fullmatch(end)
                ):
                    row, col = 1, _column(end)
                    if _column(start) > col:
                        self.invalid_sheet()
                else:
                    row, col = _coordinates(end)
                self.bounds(row if self.bound_declared_rows else 1, col)
        elif qualified == self.prefix + "row":
            if self.depth != 3 or not self.sheet_data:
                self.invalid_sheet()
            raw = attrs.get("r")
            if raw is not None:
                if not _ROW.fullmatch(raw):
                    raise L.ImportFormatError(
                        "The workbook contains an invalid row reference."
                    )
                if len(raw) > 7:
                    raise L.ImportLimitError("rows", 10_000_000)
            self.rows_seen += 1
            _limit("rows", self.rows_seen)
            self.row = int(raw) if raw is not None else self.row + 1
            if self.header_only:
                if self.row != 1:
                    raise _FirstRow
                self.header = TreeBuilder()
            self.in_row = True
            self.col = 0
            self.bounds(self.row, self.width)
        elif qualified == self.prefix + "c":
            if self.depth != 4 or not self.in_row:
                self.invalid_sheet()
            self.in_cell = True
            self.cell_parts.clear()
            self.text_levels.clear()
            ref = attrs.get("r")
            row, self.col = _coordinates(ref) if ref else (self.row, self.col + 1)
            self.cells_seen += 1
            _limit("cells", self.cells_seen)
            if row > self.height or self.col > self.width:
                self.bounds(row, self.col)
            if row != self.row:
                self.invalid_sheet()
            if self.formulas is not None:
                self.cell = (row, self.col)
        elif qualified == self.prefix + "is" and self.depth == 5 and self.in_cell:
            self.inline_text = True
        elif qualified == self.prefix + "f":
            if self.depth != 5 or not self.in_cell:
                self.invalid_sheet()
            if self.formulas is not None and self.cell is not None:
                self.formulas.add(self.cell)

    def text(self, text: str) -> None:
        if self.header is not None:
            self.header.data(text)

    def end(self, qualified: str) -> None:
        if self.header is not None:
            self.header.end(_tree_name(qualified))
            if self.depth == 3:
                self.header_row = self.header.close()
                raise _FirstRow
        if self.depth == 5:
            self.inline_text = False
        if self.depth == 4:
            self.cell = None
            self.in_cell = False
        if self.depth == 3:
            self.in_row = False
        if self.depth == 2:
            self.sheet_data = False
        self.depth -= 1


def _scan(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    budget: _XmlBudget,
    *,
    formulas: bool = False,
    sheet: bool = False,
    header_only: bool = False,
    bound_declared_rows: bool = True,
    full_load: bool = False,
    element=None,
) -> _Part:
    part = _Part(
        formulas,
        budget,
        sheet=sheet,
        header_only=header_only,
        bound_declared_rows=bound_declared_rows,
        full_load=full_load,
        element=element,
    )
    with archive.open(info) as stream:
        parser = expat.ParserCreate(namespace_separator="|")
        parser.StartDoctypeDeclHandler = _refuse_xml
        parser.ExternalEntityRefHandler = _refuse_xml
        parser.StartNamespaceDeclHandler = part.namespace
        parser.StartElementHandler = part.start
        parser.EndElementHandler = part.end
        if header_only:
            parser.CharacterDataHandler = part.text
        try:
            while chunk := stream.read(1 << 16):
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
        except _FirstRow:
            pass
    return part


class _Catalog:
    """Resolve package parts using the same names the workbook reader uses."""

    def __init__(self, members: dict[str, zipfile.ZipInfo]):
        self.members = members
        self.overrides: dict[str, str] = {}
        self.defaults: set[str] = set()
        self.targets: set[str] = set()
        self.declared_worksheets: set[str] = set()
        self.drawings: set[str] = set()
        self.relationships: dict[str, dict[str, tuple[str, str]]] = {}
        self.titles: dict[str, str] = {}
        self.external_references: set[str] = set()

    @staticmethod
    def reference_id(attrs: dict[str, str]) -> str:
        for namespace in _RELATIONSHIP_NAMESPACES:
            if identifier := attrs.get(namespace + "|id"):
                return identifier
        return attrs.get("id", "")

    def xml_part(self, name: str) -> str:
        if name not in self.members:
            raise L.ImportFormatError("The workbook refers to an invalid XML part.")
        self.targets.add(name)
        return name

    def content_type(self, name: str, attrs: dict[str, str]) -> None:
        content_type = attrs.get("ContentType", "")
        if name == _PACKAGE_NS + "content-types|Override":
            raw = attrs.get("PartName", "")
            if not raw.startswith("/"):
                raise L.ImportFormatError(
                    "The workbook contains an invalid content type."
                )
            part = raw[1:]
            if part in self.overrides:
                raise L.ImportFormatError(
                    "The workbook contains a duplicate content type."
                )
            self.overrides[part] = content_type
            stem = content_type.lower().removesuffix("+xml")
            kind = stem.rsplit(".", 1)[-1]
            if content_type in _WORKBOOK_TYPES or kind in (
                "worksheet",
                "chartsheet",
                "sharedstrings",
                "styles",
                "theme",
                "core-properties",
                "extended-properties",
                "custom-properties",
                "drawing",
                "chart",
                "comments",
                "table",
                "pivottable",
                "pivotcachedefinition",
                "pivotcacherecords",
                "externallink",
            ):
                if part in self.members or kind not in _OPTIONAL_XML_PARTS:
                    self.xml_part(part)
            if kind == "worksheet":
                self.declared_worksheets.add(part)
            elif kind == "drawing" and part in self.members:
                self.drawings.add(part)
        elif name == _PACKAGE_NS + "content-types|Default":
            self.defaults.add(content_type)
        elif name.rpartition("|")[2] in {"Override", "Default"} and not name.startswith(
            _PACKAGE_NS + "content-types|"
        ):
            raise L.ImportFormatError("The workbook contains an invalid content type.")

    def workbook_part(self) -> str:
        for content_type in _WORKBOOK_TYPES:
            for name, actual in self.overrides.items():
                if actual == content_type:
                    return self.xml_part(name)
        if self.defaults.intersection(_WORKBOOK_TYPES):
            return self.xml_part("xl/workbook.xml")
        raise L.ImportFormatError("The file is not a readable Excel workbook.")

    def relationship(self, rels_name: str, name: str, attrs: dict[str, str]) -> None:
        if name != _PACKAGE_NS + "relationships|Relationship":
            if name.rpartition("|")[2] == "Relationship":
                raise L.ImportFormatError(
                    "The workbook contains an invalid relationship."
                )
            return
        relationship_type = attrs.get("Type", "")
        kind = relationship_type.rsplit("/", 1)[-1].lower()
        target = attrs.get("Target", "")
        if attrs.get("TargetMode") == "External":
            target = ""
        elif target.startswith("/"):
            target = target[1:]
        else:
            parent = posixpath.dirname(posixpath.dirname(rels_name))
            target = posixpath.normpath(posixpath.join(parent, target))
        if (
            kind in _XML_REL_TYPES
            and target
            and (target in self.members or kind not in _OPTIONAL_XML_PARTS)
        ):
            self.xml_part(target)
            if kind == "worksheet":
                self.declared_worksheets.add(target)
            elif kind == "drawing":
                self.drawings.add(target)
        if identifier := attrs.get("Id"):
            relations = self.relationships.setdefault(rels_name, {})
            if identifier in relations:
                raise L.ImportFormatError(
                    "The workbook contains a duplicate relationship."
                )
            relations[identifier] = (relationship_type, target)

    def workbook_element(self, name: str, attrs: dict[str, str]) -> None:
        namespace, _, tag = name.rpartition("|")
        if tag not in {"sheet", "externalReference"}:
            return
        if namespace not in _SHEET_NAMESPACES:
            raise L.ImportFormatError("The workbook contains an invalid sheet entry.")
        identifier = self.reference_id(attrs)
        if not identifier:
            return
        if tag == "externalReference":
            self.external_references.add(identifier)
            return
        title = attrs.get("name", "")
        if title in self.titles:
            raise L.ImportFormatError("The workbook contains a duplicate sheet name.")
        self.titles[title] = identifier

    def xml_relationship(self, part: str, identifier: str) -> tuple[str, str]:
        relationships = self.relationships.get(_rels_path(part), {})
        kind, name = relationships.get(identifier, ("", ""))
        return kind, self.xml_part(name)

    def worksheet_parts(self, workbook: str) -> dict[str, str]:
        sheets = {}
        for title, identifier in self.titles.items():
            kind, name = self.xml_relationship(workbook, identifier)
            if "chartsheet" not in kind:
                sheets[title] = name
        return sheets

    def drawing_element(self, part: str, name: str, attrs: dict[str, str]) -> None:
        if name.rpartition("|")[2] == "chart" and (
            identifier := self.reference_id(attrs)
        ):
            self.xml_relationship(part, identifier)


def _rels_path(part: str) -> str:
    folder, filename = posixpath.split(part)
    return posixpath.join(folder, "_rels", filename + ".rels")


def _zip(source: str | pathlib.Path | bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(BytesIO(source) if isinstance(source, bytes) else source)
    except zipfile.BadZipFile as exc:
        raise NotXlsxArchiveError("The file is not an Excel workbook (.xlsx).") from exc
    except (
        zipfile.LargeZipFile,
        OSError,
        NotImplementedError,
        ValueError,
        EOFError,
    ) as exc:
        raise L.ImportFormatError("The file is not an Excel workbook (.xlsx).") from exc


def _check_archive(
    archive: zipfile.ZipFile,
    *,
    formulas: bool,
    recognize: bool,
    header: str | None,
    full_load: bool = False,
):
    infos = archive.infolist()
    _limit("zip_members", len(infos))
    _limit("uncompressed_bytes", sum(info.file_size for info in infos))
    files = {}
    for info in infos:
        if info.is_dir():
            if info.file_size:
                raise L.ImportFormatError(
                    "The workbook contains an invalid archive entry."
                )
            continue
        if info.filename in files:
            raise L.ImportFormatError("The workbook contains an invalid archive entry.")
        files[info.filename] = info
    if "[Content_Types].xml" not in files:
        raise L.ImportFormatError("The file is not a readable Excel workbook.")

    budget = _XmlBudget()
    catalog = _Catalog(files)
    _scan(archive, files["[Content_Types].xml"], budget, element=catalog.content_type)
    workbook = catalog.workbook_part()
    conventional_parts = (
        "docProps/core.xml",
        "docProps/custom.xml",
        "xl/styles.xml",
        "xl/theme/theme1.xml",
    )
    catalog.targets.update(name for name in conventional_parts if name in files)
    if (
        _scan(archive, files[workbook], budget, element=catalog.workbook_element).kind
        != "workbook"
    ):
        raise L.ImportFormatError("The file is not a readable Excel workbook.")

    def check_relationships(part_name: str) -> None:
        rels_name = _rels_path(part_name)
        if rels_name in files:
            _scan(
                archive,
                files[rels_name],
                budget,
                element=lambda tag, attrs: catalog.relationship(rels_name, tag, attrs),
            )

    check_relationships(workbook)
    worksheets = catalog.worksheet_parts(workbook)
    for identifier in catalog.external_references:
        catalog.xml_relationship(workbook, identifier)
    queued = {"", *catalog.targets}
    queued.discard(workbook)
    queue = deque(sorted(queued))
    queued.add(workbook)
    visited = {workbook}
    drawings_read: set[str] = set()
    while queue:
        part_name = queue.popleft()
        check_relationships(part_name)
        visited.add(part_name)
        for name in sorted((catalog.drawings & visited) - drawings_read):
            _scan(
                archive,
                files[name],
                budget,
                element=lambda tag, attrs: catalog.drawing_element(name, tag, attrs),
            )
            drawings_read.add(name)
        newly_queued = catalog.targets - queued
        queued.update(newly_queued)
        queue.extend(sorted(newly_queued))
    worksheet_parts = set(worksheets.values()) | catalog.declared_worksheets
    _limit("sheets", len(worksheet_parts))

    cells = sheets = styles = full_load_cells = 0
    found = {}
    for name, info in files.items():
        if name == workbook or name in catalog.drawings or name not in catalog.targets:
            continue
        if recognize and name in worksheet_parts:
            continue
        part = _scan(
            archive,
            info,
            budget,
            formulas=formulas,
            sheet=name in worksheet_parts,
            full_load=full_load,
        )
        styles += part.styles
        _bounded("styles", styles, _MAX_STYLES)
        if part.kind == "worksheet":
            sheets += 1
            cells += max(part.cells_seen, part.height * part.width, part.merged_cells)
            _limit("sheets", sheets)
            _limit("workbook_cells", cells)
            if full_load:
                # Native full-load parsing creates actual cells and merged cells;
                # callers that iterate the sheet also touch its full rectangle.
                full_load_cells += _full_load_cost(part)
                _bounded("full_load_cells", full_load_cells, _MAX_FULL_LOAD_CELLS)
            if part.formulas:
                found[name] = part.formulas

    header_values = ()
    header_sheet = (
        next(iter(worksheets.values()), None)
        if header == "*"
        else worksheets.get(header)
        if header is not None
        else None
    )
    if header_sheet is not None:
        sheet = header_sheet
        # The pending readback visits one row only. Named-header recognition
        # still checks the sheet extent for importers that will read it in full.
        part = _scan(
            archive,
            files[sheet],
            budget,
            sheet=True,
            header_only=True,
            bound_declared_rows=header != "*",
        )
        if part.header_row is not None:
            from openpyxl.reader.strings import read_string_table
            from openpyxl.worksheet._reader import WorkSheetParser

            strings = []
            if any(cell.get("t") == "s" for cell in part.header_row):
                for name, content_type in catalog.overrides.items():
                    if content_type.endswith(".sharedStrings+xml"):
                        with archive.open(files[name]) as stream:
                            strings = read_string_table(stream)
                        break
            _, row = WorkSheetParser(None, strings).parse_row(part.header_row)
            header_values = tuple(cell["value"] for cell in row)
    return found, set(catalog.titles), header_values


def _checked_workbook(
    source: str | pathlib.Path | bytes,
    *,
    formulas: bool = False,
    recognize: bool = False,
    header: str | None = None,
    full_load: bool = False,
):
    try:
        with _zip(source) as archive:
            return _check_archive(
                archive,
                formulas=formulas,
                recognize=recognize,
                header=header,
                full_load=full_load,
            )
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
        LookupError,
        TypeError,
        OverflowError,
    ) as exc:
        if isinstance(exc, L.ImportFormatError):
            raise
        raise L.ImportFormatError("The file is not a readable Excel workbook.") from exc


def check_xlsx(
    source: str | pathlib.Path | bytes,
    *,
    formulas: bool = False,
    full_load: bool = False,
) -> dict[str, set[tuple[int, int]]]:
    """Bound package and worksheet work before a native workbook reader opens it."""
    found, _, _ = _checked_workbook(source, formulas=formulas, full_load=full_load)
    return found


def _is_zip_source(source: str | pathlib.Path | bytes) -> bool:
    """Use the standard ZIP recognizer for both in-memory and path inputs."""
    if isinstance(source, bytes):
        return zipfile.is_zipfile(BytesIO(source))
    try:
        return zipfile.is_zipfile(source)
    except (OSError, TypeError, ValueError):
        # Let the established reader produce its caller-specific error.
        return False


def check_excel(source: str | pathlib.Path | bytes, *, full_load: bool = False) -> None:
    """Check OOXML ZIP workbooks while preserving legacy Excel reader support."""
    if _is_zip_source(source):
        check_xlsx(source, full_load=full_load)


def check_excel_header(source: str | pathlib.Path | bytes) -> None:
    """Check an XLSX package and the first sheet header for a header-only read."""
    if _is_zip_source(source):
        _checked_workbook(source, recognize=True, header="*")


def recognize_workbook(path, *, header: str | None = None) -> tuple[set[str], tuple]:
    """Read workbook names and, if requested, one bounded first row."""
    _, names, row = _checked_workbook(path, recognize=True, header=header)
    return names, row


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
        names, _ = recognize_workbook(pathlib.Path(path))
    except L.ImportFormatError:
        return False
    return bool(EXCEL_SHEETS & names)
