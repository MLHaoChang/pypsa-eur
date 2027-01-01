# SPDX-License-Identifier: MIT
"""Inspect a workbook without applying changes, evaluating formulas or opening a project."""

from collections import Counter
from contextlib import closing
from decimal import DecimalException
from datetime import UTC, date, datetime, timedelta
from io import BytesIO, StringIO
from itertools import chain, islice
from pathlib import PurePosixPath
from xml.sax.handler import ContentHandler
from xml.sax.xmlreader import InputSource
from zipfile import ZipFile
import codecs
import csv
import json
import math
import re

from fastapi import HTTPException

from services import equipment_table as table

_MAX_BYTES = 25 * 1024 * 1024
_MAX_SHEETS, _MAX_ROWS, _MAX_COLUMNS = 20, 10_000, 200
_MAX_CELLS = 2_000_000
_MAX_OUTPUT = 1_000_000
_MAX_FIELD_CHARS, _HEADER_SEARCH = 32_767, 40
_MESSAGES = {
    "invalid_input": "Check the workbook filename, fields, names and file bytes.",
    "empty": "The upload contains no workbook or table.",
    "unsupported_table_format": "Choose a CSV or Excel workbook.",
    "unreadable_table": "The workbook could not be read.",
    "table_too_large": "The workbook exceeds the safe reading limits.",
    "table_unsafe": "The workbook contains unsafe content or compression.",
}
_NAMES = {
    "name",
    "unit name",
    "asset",
    "asset name",
    "equipment",
    "anlage",
    "anlagenname",
    "bezeichnung",
    "einheit",
}
_TIMES = {
    "time",
    "timestamp",
    "date time",
    "datetime",
    "date",
    "zeit",
    "zeitpunkt",
    "zeitstempel",
    "datum",
    "uhrzeit",
}
_VALUES = {"value", "wert", "amount", "betrag"}
_SYNONYMS = {
    "p_nom": {"nominal power", "rated capacity", "nennleistung", "wirkleistung"},
    "s_nom": {"rated apparent power", "scheinleistung", "nennscheinleistung"},
    "e_nom": {"energy capacity", "storage capacity", "speicherkapazität"},
    "capital_cost": {
        "capex",
        "capital expenditure",
        "investitionskosten",
        "anschaffungskosten",
    },
    "marginal_cost": {"variable cost", "variable kosten", "grenzkosten"},
    "efficiency": {"wirkungsgrad"},
}
_CONTROLS = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u00ad\u034f\u061c\u115f-\u1160"
    r"\u17b4-\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    r"\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8\U0001bca0-\U0001bca3"
    r"\U0001d173-\U0001d17a\U000e0000-\U000e0fff]"
)
_DOTTED_DATE = re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}(?:\s|$)")
_AMBIGUOUS_DOT = re.compile(r"[+-]?\d+\.\d{3}")
_XML_TOKENS = re.compile(rb"""[<>"']""")


class WorkbookScanError(ValueError):
    """A safe refusal; parser details and caller-supplied text stay private."""

    def __init__(self, kind):
        self.kind = kind
        super().__init__(_MESSAGES[kind])


def _limit(exceeded):
    if exceeded:
        raise WorkbookScanError("table_too_large")


def _safe(value, limit=600):
    return _CONTROLS.sub("�", str(value))[:limit]


def _key(text):
    return " ".join("".join(c if c.isalnum() else " " for c in text.casefold()).split())


def _header(value):
    text = _safe(value, 200) if value is not None else ""
    cleaned = text.strip()
    opening, close = ("[", "]") if cleaned.endswith("]") else ("(", ")")
    name, sep, unit = (
        cleaned[:-1].rpartition(opening) if cleaned.endswith(close) else ("", "", "")
    )
    return text, _key(name if sep else cleaned), unit.strip() or None


def _require_text(text, limit=200):
    if type(text) is not str or len(text) > limit:
        raise WorkbookScanError("invalid_input")
    if _CONTROLS.search(text):
        raise WorkbookScanError("invalid_input")
    text.encode("utf-8")


def _schema(fields, names):
    if (
        type(fields) is not dict
        or len(fields) > 50
        or (names is not None and type(names) is not dict)
    ):
        raise WorkbookScanError("invalid_input")
    indices, known = {}, {}
    field_count = name_count = 0
    for kind, options in fields.items():
        _require_text(kind)
        if type(options) is not list or len(options) > 200:
            raise WorkbookScanError("invalid_input")
        field_count += len(options)
        _limit(field_count > 2_000)
        index = indices[kind] = {}
        for option in options:
            if (
                type(option) is not dict
                or not {"field", "label", "units"} <= option.keys()
                or option.keys() - {"field", "label", "units", "currency"}
            ):
                raise WorkbookScanError("invalid_input")
            field, label, units = option["field"], option["label"], option["units"]
            _require_text(field)
            _require_text(label)
            if type(units) is not list or len(units) > 20:
                raise WorkbookScanError("invalid_input")
            for unit in units:
                _require_text(unit)
            if option.get("currency") is not None:
                _require_text(option["currency"])
            for score, labels in ((3, (field, label)), (2, _SYNONYMS.get(field, ()))):
                for key in {_key(word) for word in labels}:
                    if key:
                        index.setdefault(key, {}).setdefault(field, (score, option))
    for kind, values in (names or {}).items():
        _require_text(kind)
        if type(values) is not list:
            raise WorkbookScanError("invalid_input")
        name_count += len(values)
        _limit(name_count > 20_000 or len(known) >= 50)
        for value in values:
            _require_text(value)
        known[kind] = {_key(value): value for value in values}
    return indices, known


class _Extent:
    def __init__(self):
        self.top = self.left = self.bottom = self.right = 0
        self.formulas: dict[int, int] = {}

    def cell(self, row, column):
        self.top = min(self.top or row, row)
        self.left = min(self.left or column, column)
        self.bottom = max(self.bottom, row)
        self.right = max(self.right, column)

    def address(self):
        if not self.bottom:
            return None
        return f"{_letter(self.left)}{self.top}:{_letter(self.right)}{self.bottom}"


def _letter(index):
    return table._column_letter(index - 1)


class _TagReader:
    """Guard a single XML token before the parser materializes its attributes."""

    def __init__(self, stream):
        self.stream, self.position, self.start, self.quote = stream, 0, None, None
        self.decoder = codecs.getincrementaldecoder("utf-8")()

    def read(self, size):
        block = self.stream.read(size)
        try:
            self.decoder.decode(block, final=not block)
        except UnicodeDecodeError:
            raise WorkbookScanError("table_unsafe") from None
        if b"\x00" in block:
            raise WorkbookScanError("table_unsafe")
        for token in _XML_TOKENS.finditer(block):
            value, point = token[0], self.position + token.start()
            if self.start is not None:
                _limit(point - self.start > 65_536)
                if self.quote is not None:
                    if self.quote == value:
                        self.quote = None
                elif value in (b"'", b'"'):
                    self.quote = value
                elif value == b">":
                    self.start = None
            elif value == b"<":
                self.start = point
        self.position += len(block)
        _limit(self.start is not None and self.position - self.start > 65_536)
        return block

    def close(self):
        self.stream.close()


def _preflight(blob):
    from defusedxml.common import DefusedXmlException
    from defusedxml.expatreader import DefusedExpatParser
    from openpyxl.utils.cell import coordinate_to_tuple

    _limit(blob.count(b"PK\x01\x02") > 4096)
    try:
        table._check_xlsx(
            blob, cells=_MAX_CELLS, elements=5_000_000, attributes=10_000_000
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        kind = detail.get("error_kind")
        raise WorkbookScanError(
            kind if kind in _MESSAGES else "unreadable_table"
        ) from None

    class Counts(ContentHandler):
        cells = strings = sheets = 0

        def __init__(self):
            self.extents = {}

        def part(self, name, size):
            self.name, self.size = name, size
            self.extent = self.extents[name] = _Extent()
            self.row = self.column = self.in_row = 0
            self.current_cell = None

        def startElementNS(self, name, _qname, attrs):  # noqa: N802 - SAX callback
            ns, tag = name
            if ns != "http://schemas.openxmlformats.org/spreadsheetml/2006/main":
                return
            if tag == "sheet":
                self.sheets += 1
                _limit(self.sheets > _MAX_SHEETS)
            elif tag == "row":
                self.row = int(attrs.get((None, "r"), self.row + 1))
                self.column = self.in_row = 0
            elif tag == "c":
                self.cells += 1
                self.in_row += 1
                _limit(self.cells > _MAX_CELLS or self.in_row > _MAX_COLUMNS)
                ref = attrs.get((None, "r"))
                row, col = (
                    coordinate_to_tuple(ref) if ref else (self.row, self.column + 1)
                )
                if not (1 <= row <= table.MAX_XLSX_SHEET_ROWS and 1 <= col <= 16384):
                    raise WorkbookScanError("unreadable_table")
                self.extent.cell(row, col)
                self.column = col
                self.current_cell = row, col
            elif tag == "f" and self.current_cell is not None:
                row, col = self.current_cell
                if row <= _MAX_ROWS + _HEADER_SEARCH and col <= _MAX_COLUMNS:
                    self.extent.formulas[row] = self.extent.formulas.get(row, 0) | (
                        1 << (col - 1)
                    )
            elif tag == "sst":
                _limit(self.size > table.MAX_XLSX_TEXT_BYTES)
            elif tag == "si":
                self.strings += 1
                _limit(self.strings > table.MAX_XLSX_TEXTS)

        def endElementNS(self, name, _qname):  # noqa: N802 - SAX callback
            if name == (
                "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
                "c",
            ):
                self.current_cell = None

    counts = Counts()
    with ZipFile(BytesIO(blob)) as archive:
        members = archive.infolist()
        if len({part.filename for part in members}) != len(members):
            raise WorkbookScanError("unreadable_table")
        for part in members:
            with archive.open(part) as stream:
                prefix = stream.peek(1024)[:1024]
                if not (
                    part.filename.endswith((".xml", ".rels"))
                    or prefix.removeprefix(b"\xef\xbb\xbf").lstrip().startswith(b"<")
                ):
                    continue
                counts.part(part.filename, part.file_size)
                source = InputSource()
                source.setByteStream(_TagReader(stream))
                parser = DefusedExpatParser(
                    namespaceHandling=True, forbid_dtd=True, forbid_entities=True
                )
                parser.setContentHandler(counts)
                try:
                    parser.parse(source)
                except DefusedXmlException:
                    raise WorkbookScanError("table_unsafe") from None
    return counts.extents


def _xlsx(blob):
    from openpyxl import load_workbook

    extents = _preflight(blob)
    try:
        from gridspine.ingest.xlsx_safe import EXCEL_SHEETS
    except ImportError:
        EXCEL_SHEETS = frozenset(
            {"About", "Horizon and finance", "Time series", "network"}
        )

    with closing(
        load_workbook(BytesIO(blob), data_only=True, read_only=True, keep_links=False)
    ) as values:
        _limit(len(values.sheetnames) > _MAX_SHEETS)
        names = set(values.sheetnames)
        native = "network" in names or (
            "About" in names and len(EXCEL_SHEETS & names) >= 2
        )
        walked = 0
        for sheet in values.worksheets:
            extent = extents.get(sheet._worksheet_path, _Extent())
            limits = dict(
                max_row=min(extent.bottom, _MAX_ROWS + _HEADER_SEARCH),
                max_col=min(extent.right, _MAX_COLUMNS),
            )
            walked += limits["max_row"] * limits["max_col"]
            _limit(walked > _MAX_CELLS)
            rows = (
                (
                    (values, _formula_flags(extent.formulas.get(row, 0), len(values)))
                    for row, values in enumerate(
                        sheet.iter_rows(values_only=True, **limits), 1
                    )
                )
                if extent.bottom
                else ()
            )
            yield sheet.title, sheet.sheet_state != "visible", extent, native, ",", rows


def _formula_flags(mask: int, width: int) -> tuple[bool, ...]:
    return tuple(bool(mask >> bit & 1) for bit in range(width)) if mask else ()


def _csv(blob):
    text = blob.decode("utf-8-sig")
    if "\x00" in text:
        raise WorkbookScanError("unreadable_table")
    # Only inspect the first bounded physical record for dialect selection.
    line = text[:4096].split("\n", 1)[0]
    semis = len(next(csv.reader([line], delimiter=";"), []))
    commas = len(next(csv.reader([line], delimiter=","), []))
    delimiter = ";" if semis > commas else ","
    rows, extent, cells = [], _Extent(), 0
    # The stdlib reader applies its per-field bound during tokenization. Enforce
    # the workbook's tighter cell bound without changing a process-global limit.
    for r, row in enumerate(
        csv.reader(StringIO(text), delimiter=delimiter, strict=True), 1
    ):
        cells += len(row)
        _limit(
            cells > _MAX_CELLS
            or len(row) > _MAX_COLUMNS
            or r > table.MAX_XLSX_SHEET_ROWS
        )
        for c, value in enumerate(row, 1):
            _limit(len(value) > _MAX_FIELD_CHARS)
            if value:
                extent.cell(r, c)
        if r <= _MAX_ROWS + _HEADER_SEARCH:
            rows.append([value if value else None for value in row])
    yield (
        table.CSV_SHEET,
        False,
        extent,
        False,
        delimiter,
        ((row, ()) for row in rows[: extent.bottom]),
    )


def _number(value, delimiter):
    if isinstance(value, str):
        if len(value) > 80:
            return None
        if delimiter == ";" and _AMBIGUOUS_DOT.fullmatch(value.strip()):
            return None
        if delimiter == ";" and "," in value and "." not in value:
            value = value.replace(",", ".")
    try:
        number = table._number(value)
        if number is not None and math.isfinite(float(number)):
            return table._as_value(number)
    except (DecimalException, OverflowError):
        pass
    return None


def _time(value):
    if isinstance(value, date):
        stamp = (
            value
            if isinstance(value, datetime)
            else datetime.combine(value, datetime.min.time())
        )
    elif isinstance(value, str) and 8 <= len(value) <= 60:
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            try:
                stamp = datetime.strptime(value, "%d.%m.%Y %H:%M")
            except ValueError:
                return None
    else:
        return None
    return stamp.astimezone(UTC) if stamp.tzinfo is not None else stamp


def _find_header(head, vocabulary):
    scores = []
    for r, (values, _) in enumerate(head):
        words = [_header(v)[1] for v in values if isinstance(v, str)]
        recognized = sum(key in vocabulary for key in words)
        if len(words) >= 2 or recognized:
            scores.append((recognized * 3 + min(len(words), 2), r))
    return (
        max(scores, key=lambda choice: (choice[0], -choice[1]))[1] if scores else None
    )


def _columns(headers, limit):
    out = []
    for c in range(limit):
        header, _, unit = _header(headers[c] if c < len(headers) else None)
        out.append(
            dict(
                header=header,
                letter=_letter(c + 1),
                unit=unit,
                samples=[],
                numbers=0,
                texts=0,
                empty=0,
                lowest=None,
                highest=None,
                formula_without_value=0,
            )
        )
    return out


def _record(column, raw, formula, row, delimiter):
    number = _number(raw, delimiter)
    if raw is None:
        column["empty"] += 1
        column["formula_without_value"] += int(formula)
        return
    if number is None:
        column["texts"] += 1
    else:
        column["numbers"] += 1
        lo, hi = column["lowest"], column["highest"]
        column["lowest"] = number if lo is None else min(lo, number)
        column["highest"] = number if hi is None else max(hi, number)
    if len(column["samples"]) < 3:
        value = (
            raw
            if isinstance(raw, bool)
            else number
            if number is not None
            else _safe(raw)
        )
        sample = {"cell": f"{column['letter']}{row}", "value": value}
        if formula:
            sample["formula"] = True
        column["samples"].append(sample)


def _winner(scores):
    best = max(scores.values(), default=0)
    winners = [key for key, score in scores.items() if score == best]
    return winners[0] if best > 0 and len(winners) == 1 else None


def _proposals(columns, keys, index):
    matching = Counter()
    for column, key in zip(columns, keys, strict=True):
        options = index.get(key, {})
        best = max((score for score, _ in options.values()), default=0)
        top = [(score, option) for score, option in options.values() if score == best]
        if not top:
            column.update(why="No field matches this heading.", candidates=[])
            continue
        choices = [
            {
                "field": option["field"],
                "unit": column["unit"],
                "score": score,
                "why": "The heading matches this field."
                if column["unit"] in option["units"]
                else "The heading matches, but this unit is not accepted.",
                "money_confirmation": bool(option.get("currency")),
            }
            for score, option in top
        ]
        for choice in choices:
            if choice["money_confirmation"]:
                choice["why"] += " The currency and money year still need to be stated."
        accept = [
            choice
            for choice, (_, option) in zip(choices, top, strict=True)
            if column["unit"] in option["units"]
        ]
        matching.update(choice["field"] for choice in accept)
        if len(choices) == 1 and accept:
            column["proposal"] = accept[0]
        else:
            column["why"] = (
                "More than one field matches this heading."
                if len(choices) > 1
                else choices[0]["why"]
            )
            column["candidates"], column["candidates_omitted"] = (
                choices[:5],
                max(0, len(choices) - 5),
            )
    for column in columns:
        proposal = column.get("proposal")
        if proposal and matching[proposal["field"]] > 1:
            column["why"] = "Another column matches the same field."
            column["candidates"], column["candidates_omitted"] = (
                [column.pop("proposal")],
                0,
            )


def _series(times, index, columns, keys, known):
    aware = {stamp.tzinfo is not None for stamp in times}
    ordered = sorted(set(times)) if len(aware) <= 1 else []
    deltas = [(b - a).total_seconds() for a, b in zip(ordered, ordered[1:])]
    step = Counter(deltas).most_common(1)[0][0] if deltas else 0
    regular = bool(step) and all(delta % step == 0 for delta in deltas)
    matches = {
        column["letter"]: known[key]
        for c, (column, key) in enumerate(zip(columns, keys, strict=True))
        if c != index and key in known
    }
    return {
        "time_column": columns[index]["letter"],
        "timestamps": len(times),
        "first_time": min(ordered).isoformat() if ordered else None,
        "last_time": max(ordered).isoformat() if ordered else None,
        "step_minutes": step / 60 if regular else "changes",
        "gaps": int(sum(max(0, int(d / step) - 1) for d in deltas)) if regular else 0,
        "repeated_times": len(times) - len(set(times)),
        "known_names": dict(islice(matches.items(), 12)),
        "known_names_omitted": max(0, len(matches) - 12),
    }


def _unready(why):
    return {"kind": None, "why": why}


def _ready(sheet, columns, title, component, name_index, delimiter, sheet_index):
    if _CONTROLS.search(title):
        return _unready(
            "Remove invisible characters from the sheet name before importing."
        )
    header_row = sheet["header_row"]
    if header_row is None:
        return _unready("There is no table heading to use.")
    if header_row != 1:
        return _unready(
            f"The headers stand in row {header_row}; the reader needs them in row 1."
        )
    headers = [col["header"].strip() for col in columns if col["header"].strip()]
    if len(set(headers)) != len(headers):
        return _unready("The reader needs distinct column headings.")
    if sheet["kind"] == "units" and name_index is not None and component:
        proposals = {
            c["header"].strip(): c["proposal"] for c in columns if "proposal" in c
        }
        if any(p["money_confirmation"] for p in proposals.values()):
            return _unready("The currency and money year still need to be stated.")
        name = columns[name_index]["header"].strip()
        fits_reader = (
            delimiter == ","
            and sheet["rows"] <= table.MAX_ROWS
            and sheet["column_count"] <= table.MAX_COLUMNS
        )
        if fits_reader and name and proposals:
            args = dict(
                component_class=component,
                name_column=name,
                columns={
                    h: {"field": p["field"], "unit": p["unit"]}
                    for h, p in proposals.items()
                },
            )
            return {"kind": "equipment_table", "sheet": title, "args": args}
        return _unready(
            "The equipment reader needs an accepted mapping within its row, column and format limits."
        )
    if sheet["kind"] == "series":
        facts = sheet["series"]
        if facts["time_column"] != "A" or sheet_index or not facts["known_names"]:
            return _unready(
                "The load reader needs times in the first column of the first sheet and a known load."
            )
        if facts["repeated_times"]:
            return _unready(
                "State the time zone before loading the repeated wall-clock hours."
            )
        if sheet["rows_omitted"] or facts["timestamps"] != sheet["rows"]:
            return _unready("The full series needs readable timestamps before import.")
        if facts["step_minutes"] == "changes" or facts["step_minutes"] > 60:
            return _unready("The load reader needs hourly or finer timestamps.")
        start, stop = _time(facts["first_time"]), _time(facts["last_time"])
        if start is None or stop is None or start.year >= 9999 or facts["gaps"]:
            return _unready(
                "The scan cannot confirm uninterrupted calendar-year coverage."
            )
        year_start = datetime(start.year, 1, 1, tzinfo=start.tzinfo)
        year_end = datetime(start.year + 1, 1, 1, tzinfo=start.tzinfo)
        interval = timedelta(minutes=facts["step_minutes"])
        # The load reader may recover some holes after it knows the time zone
        # and values. A preview only says ready for an explicitly complete year.
        if start != year_start or year_end - stop != interval:
            return _unready(
                "The scan cannot confirm uninterrupted calendar-year coverage."
            )

        from services.profile_gen import load_upload

        names = set(facts["known_names"].values())
        try:
            matches, _ = load_upload._columns(headers, unit=None, only=names)
        except load_upload.LoadUploadError:
            matches = []
        eligible = [
            name
            for col in columns
            for raw, name, _ in matches
            if raw == col["header"].strip()
            and col["numbers"] == sheet["rows"]
            and col["lowest"] >= 0
        ]
        if not eligible:
            return _unready(
                "The scan needs a distinct known load column with a unit and complete, nonnegative readings."
            )
        return {
            "kind": "load_upload",
            "sheet": title,
            "args": {"unit": None, "only": eligible},
        }
    return _unready("No confirmed reader fits this sheet.")


def _verify_equipment_rows(sheet, rows, columns, name_index, native_names):
    """Prove there is something to plan, using the native exact-name rule."""
    from harness.edit_card import _check_rating

    ready = sheet["ready_for"]
    mapping = ready["args"]["columns"]
    positions = [
        (c, mapping[col["header"].strip()]["field"])
        for c, col in enumerate(columns)
        if col["header"].strip() in mapping
    ]
    known = set(native_names)

    def raw(row, index):
        return row[index] if index < len(row) else None

    def applicable(row, name, index, field):
        number = _number(raw(row, index), ",")
        if number is None:
            return False
        try:
            _check_rating(name, field, number, None)
        except HTTPException:
            return False
        return True

    names = [str(raw(row, name_index) or "").strip() for row in rows]
    seen = Counter(names)
    accepted, unresolved = 0, []
    for r, (row, name) in enumerate(zip(rows, names, strict=True), 2):
        if not name and not any(value not in (None, "") for value in row):
            continue
        if not name:
            kind = "name_missing"
        elif seen[name] > 1:
            kind = "duplicate_entity"
        elif name not in known:
            kind = "component_not_found"
        else:
            mapped = sum(
                applicable(row, name, index, field) for index, field in positions
            )
            accepted += bool(mapped)
            if mapped == len(positions):
                continue
            kind = "some_values_not_applicable" if mapped else "no_applicable_value"
        unresolved.append({"cell": f"{_letter(name_index + 1)}{r}", "kind": kind})

    sheet["unresolved_rows"] = unresolved[:12]
    sheet["unresolved_rows_omitted"] = max(0, len(unresolved) - 12)
    if not accepted:
        sheet["ready_for"] = _unready(
            "No exact, unique asset name has an applicable mapped value."
        )


def _sheet(raw, indices, known, sheet_index, native_names):
    title, hidden, extent, native, delimiter, iterator = raw
    rows, cols = (
        min(extent.bottom, _MAX_ROWS + _HEADER_SEARCH),
        min(extent.right, _MAX_COLUMNS),
    )
    head = list(islice(iterator, _HEADER_SEARCH))
    labels = set(chain.from_iterable(index for index in indices.values()))
    header = _find_header(head, labels | _NAMES | _TIMES | _VALUES)
    sheet = {
        "name": _safe(title, 200),
        "hidden": hidden,
        "used_range": extent.address(),
        "rows": max(0, extent.bottom - (header + 1 if header is not None else 0)),
        "header_row": header + 1 if header is not None else None,
        "columns": [],
        "notes": [],
    }
    sheet.update(
        rows_looked_at=min(sheet["rows"], _MAX_ROWS),
        rows_omitted=max(0, sheet["rows"] - _MAX_ROWS),
        columns_omitted=max(0, extent.right - cols),
        column_count=extent.right,
    )
    if sheet["rows_omitted"]:
        sheet["notes"].append(
            f"Looked at the first {_MAX_ROWS:,} of {sheet['rows']:,} rows."
        )
    if sheet["columns_omitted"]:
        sheet["notes"].append(f"Looked at the first {cols} of {extent.right} columns.")
    headers = head[header][0] if header is not None else ()
    first_data = header + 1 if header is not None else 0
    columns = _columns(headers, cols)
    keys = [_header(column["header"])[1] for column in columns]
    found = [set() for _ in columns]
    all_names = set(chain.from_iterable(known.values()))
    time_columns = [i for i, key in enumerate(keys) if key in _TIMES]
    time_index = time_columns[0] if len(time_columns) == 1 else None
    times = []
    dotted_dates = False
    ambiguous_number = None
    equipment_rows = []
    may_map = (
        header == 0
        and extent.right <= table.MAX_COLUMNS
        and sheet["rows"] <= table.MAX_ROWS
        and delimiter == ","
    )
    oversized = any(
        isinstance(v, str)
        and (len(v) > table.MAX_CELL_CHARS or _CONTROLS.search(v) is not None)
        for v in headers
    )
    scan_rows = islice(
        chain(head[first_data:], iterator),
        min(sheet["rows_looked_at"], rows - first_data),
    )
    for row, (values, flags) in enumerate(scan_rows, first_data + 1):
        if may_map:
            equipment_rows.append(values)
        for c, column in enumerate(columns):
            raw_value = values[c] if c < len(values) else None
            if isinstance(raw_value, str):
                _limit(len(raw_value) > _MAX_FIELD_CHARS)
                oversized |= len(raw_value) > table.MAX_CELL_CHARS
                if (
                    all_names
                    and len(raw_value) <= 200
                    and (key := _key(raw_value)) in all_names
                ):
                    found[c].add(key)
            if c == time_index and (stamp := _time(raw_value)) is not None:
                times.append(stamp)
                if isinstance(raw_value, str) and _DOTTED_DATE.match(raw_value.strip()):
                    dotted_dates = True
            elif (
                ambiguous_number is None
                and delimiter == ";"
                and isinstance(raw_value, str)
                and _AMBIGUOUS_DOT.fullmatch(raw_value.strip())
            ):
                ambiguous_number = f"{column['letter']}{row}: {raw_value.strip()}"
            _record(column, raw_value, c < len(flags) and flags[c], row, delimiter)
    sheet["columns"] = columns
    missing_formulas = sum(col["formula_without_value"] for col in columns)
    if missing_formulas:
        sheet["notes"].append(
            f"{missing_formulas:,} formula cells have no saved value."
        )
    sheet["rows_looked_at"] = max(0, min(sheet["rows_looked_at"], rows - first_data))
    sheet["rows_omitted"] = sheet["rows"] - sheet["rows_looked_at"]

    explicit = [i for i, key in enumerate(keys) if key in _NAMES]
    name_index = (
        explicit[0]
        if len(explicit) == 1
        else _winner({i: len(hits) for i, hits in enumerate(found)})
    )
    component = (
        _winner(
            {
                kind: len(found[name_index] & names.keys())
                for kind, names in known.items()
            }
        )
        if name_index is not None
        else None
    )
    kind, why = "other", "The headings do not identify an equipment or time table."
    if native:
        kind, why = (
            "gridspine_workbook",
            "The workbook contains GridSpine layout sheets.",
        )
    elif header is None:
        has_values = any(
            c["numbers"] or c["texts"] or c["formula_without_value"] for c in columns
        )
        kind, why = (
            ("other", "No table heading was found.")
            if has_values
            else ("empty", "There are no values.")
        )
    elif time_index is not None and len(times) >= 2:
        kind, why = "series", "One column names a time and contains timestamps."
        sheet["series"] = _series(
            times, time_index, columns, keys, known.get("Load", {})
        )
    elif (
        name_index is not None
        and any(key in _VALUES for key in keys)
        and not any(key in labels for key in keys)
    ):
        kind, why = "name_and_value", "The headings name a value for each row."
    elif name_index is not None and (component or any(key in labels for key in keys)):
        kind, why = (
            "units",
            "A column names assets and other columns contain their fields.",
        )
        sheet.update(
            component_class=component, name_column=columns[name_index]["letter"]
        )
        if component:
            _proposals(columns, keys, indices.get(component, {}))
    sheet.update(kind=kind, why=why)
    sheet["ready_for"] = _ready(
        sheet, columns, title, component, name_index, delimiter, sheet_index
    )
    if kind == "series" and dotted_dates:
        sheet["ready_for"] = _unready(
            "State the order of day and month before loading these text dates."
        )
    elif kind == "series" and ambiguous_number is not None:
        sheet["ready_for"] = _unready(
            f"{ambiguous_number} can be a decimal or use a thousands separator."
        )
    if kind == "units" and oversized:
        sheet["ready_for"] = {
            "kind": None,
            "why": "A cell is longer than the equipment reader accepts.",
        }
    if sheet["ready_for"]["kind"] == "equipment_table":
        _verify_equipment_rows(
            sheet, equipment_rows, columns, name_index, native_names.get(component, ())
        )
    return sheet


def _bounded(report):
    # JSON with escaped non-ASCII is the larger representation. Account for
    # independent column payloads once, keeping room for separators and counts.
    def size(value):
        return len(json.dumps(value, allow_nan=False))

    sheets = report["sheets"]
    metadata_budget = _MAX_OUTPUT // max(1, len(sheets)) - 400
    for sheet in sheets:
        if size({**sheet, "columns": []}) > metadata_budget:
            sheet["ready_for"] = _unready(
                "The preview cannot confirm all columns within its size limit."
            )
    used = size({**report, "sheets": []}) + sum(
        size({**sheet, "columns": []}) + 300 for sheet in sheets
    )
    for sheet in report["sheets"]:
        kept = []
        for column in sheet["columns"]:
            needed = size(column) + 2
            if used + needed > _MAX_OUTPUT:
                break
            kept.append(column)
            used += needed
        removed = len(sheet["columns"]) - len(kept)
        if removed:
            sheet["columns_omitted"] += removed
            sheet["columns"] = kept
            sheet["notes"].append(
                f"Left out {removed} columns to keep the preview within its size limit."
            )
            sheet["ready_for"] = {
                "kind": None,
                "why": "The preview cannot confirm all columns.",
            }
    return report


def scan(
    blob: bytes,
    filename: str,
    fields: dict[str, list[dict]],
    *,
    names: dict[str, list[str]] | None = None,
) -> dict:
    """Return inert, bounded inspection data and conservative import arguments."""
    if type(blob) is not bytes:
        raise WorkbookScanError("invalid_input")
    try:
        _require_text(filename)
        indices, known = _schema(fields, names)
    except UnicodeError:
        raise WorkbookScanError("invalid_input") from None
    if not blob:
        raise WorkbookScanError("empty")
    _limit(len(blob) > _MAX_BYTES)
    ending = PurePosixPath(filename).suffix.lower()
    if ending not in (".csv", ".xlsx", ".xlsm"):
        raise WorkbookScanError("unsupported_table_format")
    try:
        rows = _csv(blob) if ending == ".csv" else _xlsx(blob)
        return _bounded(
            {
                "filename": _safe(filename.replace("\\", "/").rsplit("/", 1)[-1], 200),
                "sheets": [
                    _sheet(raw, indices, known, i, names or {})
                    for i, raw in enumerate(rows)
                ],
            }
        )
    except WorkbookScanError:
        raise
    except Exception:  # noqa: BLE001 - formats and dependencies expose parser details
        raise WorkbookScanError("unreadable_table") from None
