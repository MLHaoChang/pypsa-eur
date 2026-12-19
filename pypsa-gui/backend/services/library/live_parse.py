"""
The L4 tariff parser, child side (SCU 05 PR4; plan
`.scratch/site-commercial-ux/l4-live-fetch-security-plan.md` §9, §12, §12a).

`extract(document, fmt, profile)` turns a published tariff document's bytes
into a candidate `Tariff` payload, one source span per value, and the values
it refused with a reason. It is pure and runs only inside the sandbox child
that `live_parse_sandbox` starts (`main` is the child's entry): the document
is hostile input, so every byte is data, never an instruction, and nothing in
it can widen what the parser does.

What maps a row to a tariff item is the server-held `TariffProfile` (the
allowlist entry's, PR4b/L6), never the document: a row whose normalised label
equals a rule's label gives that item's rate in that period. Units are read
from the row through a closed table (`_UNITS`); ct/kWh and per-MWh rates are
converted to `per_kwh` explicitly. A value that has no rule, an unknown unit,
a unit the item kind cannot carry, an unreadable or out-of-bounds number, or a
second row for the same rule is refused by name, never approximated. Every
string that came from the document is cut to its cap (quotes 200 characters,
others 120). The operator's timezone (the site clock of `TariffPeriod` hours)
and `price_basis` travel in `meta`: `Tariff` has neither field.

Formats: XLSX through its own `zipfile` + `defusedxml` reader (member size and
ratio caps checked before a member is read; DTDs, entities and external
references refused); PDF through `pypdf` with its decompression limits
lowered; HTML through the stdlib `HTMLParser` (tables only, nothing fetched).
HTML has no magic bytes: its format check is only "starts with neither `PK`
nor `%PDF`", and its bound is the size cap (`INPUT_MAX`, 10 MB).

Imports no HTTP client (a test asserts it), nor `services.library.items`
(it pulls in fastapi and http.client): the parent re-validates this module's
output with `items.validate_payload("tariff", …)`.
"""

from __future__ import annotations

import io
import json
import re
import sys
import unicodedata
import zipfile
from datetime import date
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from models import commercial as M

FORMATS = ("xlsx", "pdf", "html")
DOCUMENT_MAX = 50 * 1024 * 1024  # bytes handed to the child (the XLSX cap)
# Per-format input caps, checked by the parent before spawning and again here
# (GK B Q1). HTML has no member caps, so its cap is the input cap.
INPUT_MAX = {"xlsx": DOCUMENT_MAX, "pdf": 10 * 1024 * 1024, "html": 10 * 1024 * 1024}
HEADER_MAX = 64 * 1024  # the profile line on stdin
QUOTE_MAX = 200  # a span quote (§9)
TEXT_MAX = 120  # any other string from the document (§9)
VALUES_MAX = 200
REFUSED_MAX = 200
ROWS_MAX = 100_000
CELLS_MAX = 200  # cells read per row
# Attachment links an HTML page lists (plan §9): the parent validates each
# against §3 and hands the model an id, never the URL. A link that is longer,
# not printable ASCII, or past the count is dropped, never shortened.
LINKS_MAX = 50
LINK_MAX = 2048
# XLSX (§12a): checked on each member's declared size before it is opened and
# on the bytes actually read.
XLSX_TOTAL_MAX = 50 * 1024 * 1024
XLSX_MEMBER_MAX = 20 * 1024 * 1024
XLSX_RATIO_MAX = 100
XLSX_MEMBERS_MAX = 500
PDF_PAGES_MAX = 200
PDF_STREAM_MAX = 32 * 1024 * 1024  # pypdf's per-stream decode limits

# Upper bounds per unit, in the tariff currency after conversion. A negative
# rate or one above its bound is refused (`out_of_bounds`), never proposed.
BOUNDS: dict[str, float] = {
    "per_kwh": 5.0,
    "per_kw_month": 500.0,
    "per_kw_year": 5_000.0,
    "per_kva_year": 5_000.0,
    "per_month": 100_000.0,
    "per_day": 5_000.0,
}
# Which units each item kind can carry.
KIND_UNITS: dict[str, frozenset[str]] = {
    "energy": frozenset({"per_kwh"}),
    "certificate": frozenset({"per_kwh"}),
    "tax_levy": frozenset({"per_kwh", "per_month"}),
    "demand": frozenset({"per_kw_month", "per_kw_year"}),
    "capacity": frozenset({"per_kw_month", "per_kw_year", "per_kva_year"}),
    "fixed": frozenset({"per_month", "per_day"}),
}
# Normalised unit (currency written `C`, minor unit `ct`) → (factor to the
# major currency unit, TariffUnit). Closed: anything else is `unit_unmappable`.
# A unit's currency must be the profile's; `ct` is valid only for a currency
# named in `_SUBUNITS` (GK B Q4). Either mismatch is `unit_mismatch`.
_UNITS: dict[str, tuple[Decimal, str]] = {
    "ct/kwh": (Decimal("0.01"), "per_kwh"),
    "C/kwh": (Decimal(1), "per_kwh"),
    "C/mwh": (Decimal("0.001"), "per_kwh"),
    "C/kw/month": (Decimal(1), "per_kw_month"),
    "C/kw/a": (Decimal(1), "per_kw_year"),
    "C/kva/a": (Decimal(1), "per_kva_year"),
    "C/month": (Decimal(1), "per_month"),
    "C/day": (Decimal(1), "per_day"),
}
_SUBUNITS = {"EUR": "ct"}
_WORDS = {
    "jahr": "a",
    "year": "a",
    "yr": "a",
    "monat": "month",
    "mon": "month",
    "tag": "day",
    "cent": "ct",
    "cents": "ct",
    "€": "eur",
    "·": "/",
}
_UNITISH = re.compile(
    r"(?:kwh|mwh|kw|kva|month|monat|jahr|year|day|tag)\b|/\s*a\b", re.I
)
_LETTER = re.compile(r"[^\W\d_]")

RefusalCode = Literal[
    "no_rule",
    "not_found",
    "duplicate",
    "number_unreadable",
    "unit_missing",
    "unit_unmappable",
    "unit_mismatch",
    "kind_unit_mismatch",
    "unit_conflict",
    "out_of_bounds",
    "too_many",
]


class ParseLimit(Exception):
    """A size, count or decode limit was hit: `live_fetch_parse_limit`."""


class ParseFailed(Exception):
    """The document is not readable as its declared format: `live_fetch_parse_failed`."""


# --- the server-held profile -------------------------------------------------

_ID = r"^[a-z0-9][a-z0-9_-]{0,63}$"


class ProfileRule(BaseModel):
    """One document row label → one item's rate in one period."""

    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=TEXT_MAX)
    item_id: str = Field(pattern=_ID)
    kind: M.TariffItemKind
    period: str = Field(default="all", pattern=_ID)
    months: list[int] = Field(default_factory=list)
    weekdays: list[int] = Field(default_factory=list)
    start_hour: int | None = Field(default=None, ge=0, le=23)
    end_hour: int | None = Field(default=None, ge=1, le=24)
    settlement: M.Settlement = "15min"

    @model_validator(mode="after")
    def _window(self) -> ProfileRule:
        M.TariffPeriod(
            name=self.period,
            rate=0.0,
            months=self.months,
            weekdays=self.weekdays,
            start_hour=self.start_hour,
            end_hour=self.end_hour,
        )
        return self


class PriceBasis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vat_included: bool
    levies_included: bool


class TariffProfile(BaseModel):
    """How one operator's document maps onto a `Tariff`: server state (the
    allowlist entry's), never taken from the document or the model."""

    model_config = ConfigDict(extra="forbid")
    tariff_id: str = Field(pattern=_ID)
    name: str = Field(min_length=1, max_length=TEXT_MAX)
    operator: str = Field(min_length=1, max_length=TEXT_MAX)
    jurisdiction: str = Field(min_length=2, max_length=16)
    timezone: str = Field(min_length=1, max_length=64)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    valid_from: date
    valid_to: date | None = None
    decimal: Literal[",", "."]
    price_basis: PriceBasis
    rules: list[ProfileRule] = Field(min_length=1, max_length=100)

    @field_validator("timezone")
    @classmethod
    def _iana(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown IANA timezone: {v}") from exc
        return v

    @model_validator(mode="after")
    def _consistent(self) -> TariffProfile:
        labels = [_norm_label(r.label) for r in self.rules]
        if len(labels) != len(set(labels)):
            raise ValueError("rule labels must be unique after normalisation")
        kinds: dict[str, tuple[str, str]] = {}
        seen: set[tuple[str, str]] = set()
        for r in self.rules:
            if kinds.setdefault(r.item_id, (r.kind, r.settlement)) != (
                r.kind,
                r.settlement,
            ):
                raise ValueError(
                    f"item {r.item_id} has rules of different kind or settlement"
                )
            if (r.item_id, r.period) in seen:
                raise ValueError(f"item {r.item_id} names period {r.period} twice")
            seen.add((r.item_id, r.period))
        return self


# --- text helpers --------------------------------------------------------------


def _cap(text: str, limit: int) -> str:
    """`text` with control characters dropped and whitespace collapsed, cut at `limit`."""
    clean = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in text)
    return " ".join(clean.split())[:limit]


def _norm_label(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).rstrip(" :")


def _norm_unit(text: str, currency: str) -> str:
    """The unit in `_UNITS`' spelling, or the cleaned text (then unmappable)."""
    t = unicodedata.normalize("NFKC", text).replace("€", " eur ").replace("·", "/")
    parts = [p for p in re.split(r"\s*/\s*|\s+per\s+", t.strip().casefold()) if p]
    out = []
    for p in parts:
        p = "".join(p.split())
        p = _WORDS.get(p, p)
        out.append("C" if p == currency.casefold() else p)
    return "/".join(out)


def _number(text: str, decimal: str) -> Decimal | None:
    # Whitespace inside a number is refused, never joined: "1 4,52" may be a zone
    # or footnote number before the price (GK B Q5).
    t = text.strip().replace("\u2212", "-")
    if not t or len(t) > 32 or any(c.isspace() for c in t):
        return None
    sep, group = (",", ".") if decimal == "," else (".", ",")
    g = re.escape(group)
    s = re.escape(sep)
    # Grouping is read only with a decimal part after it: "1.234" under "," (and
    # "1,234" under ".") could be either, so it is refused, not guessed (GK B Q5).
    if not re.fullmatch(rf"-?(?:\d{{1,3}}(?:{g}\d{{3}})+{s}\d+|\d+(?:{s}\d+)?)", t):
        return None
    try:
        return Decimal(t.replace(group, "").replace(sep, "."))
    except InvalidOperation:
        return None


def _xlsx_number(text: str) -> Decimal | None:
    if not re.fullmatch(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d{1,3})?", text.strip()):
        return None
    try:
        return Decimal(text.strip())
    except InvalidOperation:
        return None


# --- format readers: bytes → rows of (cells, loc) ------------------------------
# A cell is (text, numeric) where numeric marks an XLSX number cell ("." decimal).

Cell = tuple[str, bool]
Row = tuple[list[Cell], str]


def _xml(data: bytes):
    try:
        from defusedxml import ElementTree as DET
        from defusedxml.common import DefusedXmlException
    except ImportError as exc:  # never fall back to the stdlib parser
        raise ParseFailed("defusedxml_missing") from exc
    from xml.etree.ElementTree import ParseError

    try:
        return DET.fromstring(
            data, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except DefusedXmlException as exc:
        raise ParseFailed("xml_forbidden") from exc
    except ParseError as exc:
        raise ParseFailed("xml_malformed") from exc


def _xlsx_rows(data: bytes) -> list[Row]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError) as exc:
        raise ParseFailed("not_xlsx") from exc
    infos = zf.infolist()
    if len(infos) > XLSX_MEMBERS_MAX:
        raise ParseLimit("xlsx_members")
    if sum(i.file_size for i in infos) > XLSX_TOTAL_MAX:
        raise ParseLimit("xlsx_total")
    for i in infos:
        if i.file_size > XLSX_MEMBER_MAX:
            raise ParseLimit("xlsx_member")
        if i.file_size > XLSX_RATIO_MAX * max(i.compress_size, 1):
            raise ParseLimit("xlsx_ratio")
    by_name = {i.filename: i for i in infos}
    read_total = 0

    def read(name: str) -> bytes | None:
        nonlocal read_total
        info = by_name.get(name)
        if info is None:
            return None
        try:
            with zf.open(info) as fh:
                buf = fh.read(info.file_size + 1)  # a lying header reads past it
        except (
            zipfile.BadZipFile,
            NotImplementedError,
            RuntimeError,
            OSError,
            EOFError,
        ) as exc:
            raise ParseFailed("xlsx_member_unreadable") from exc
        read_total += len(buf)
        if len(buf) > info.file_size or read_total > XLSX_TOTAL_MAX:
            raise ParseLimit("xlsx_member_size")
        return buf

    ns = {
        "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "p": "http://schemas.openxmlformats.org/package/2006/relationships",
    }
    wb_bytes = read("xl/workbook.xml")
    rels_bytes = read("xl/_rels/workbook.xml.rels")
    if wb_bytes is None or rels_bytes is None:
        raise ParseFailed("not_xlsx")
    targets = {
        r.get("Id"): r.get("Target", "")
        for r in _xml(rels_bytes).findall("p:Relationship", ns)
    }
    sheets: list[tuple[str, str]] = []
    for s in _xml(wb_bytes).findall("m:sheets/m:sheet", ns):
        target = targets.get(s.get(f"{{{ns['r']}}}id"), "")
        target = target.lstrip("/")
        path = target if target.startswith("xl/") else f"xl/{target}"
        sheets.append((_cap(s.get("name", ""), 31), path))
    shared: list[str] = []
    ss = read("xl/sharedStrings.xml")
    if ss is not None:
        for si in _xml(ss).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    rows: list[Row] = []
    for name, path in sheets:
        body = read(path)
        if body is None:
            continue
        for row in _xml(body).iter(f"{{{ns['m']}}}row"):
            cells: list[Cell] = []
            first = ""
            for c in row.findall("m:c", ns)[:CELLS_MAX]:
                kind, v = c.get("t"), c.find("m:v", ns)
                if kind == "s":
                    idx = (v.text or "").strip() if v is not None else ""
                    # digits only: `int` would take "-1" and read the last string
                    ok = idx.isascii() and idx.isdigit() and int(idx) < len(shared)
                    text, numeric = (shared[int(idx)] if ok else ""), False
                elif kind == "inlineStr":
                    text, numeric = (
                        "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t")),
                        False,
                    )
                elif kind in (None, "n"):
                    text, numeric = (v.text or "") if v is not None else "", True
                else:
                    text, numeric = (v.text or "") if v is not None else "", False
                if text.strip():
                    first = first or c.get("r", "")
                    cells.append((text, numeric))
            if cells:
                rows.append((cells, f"{name}!{_cap(first, 12)}"))
                if len(rows) > ROWS_MAX:
                    raise ParseLimit("rows")
    return rows


class _Tables(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[Row] = []
        self.table = 0
        self.row_no = 0
        self.cells: list[Cell] | None = None
        self.cell: list[str] | None = None
        self.skip = 0
        self.links: list[str] = []
        self.links_over = 0  # valid hrefs past LINKS_MAX, each occurrence (audited)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = next((v for k, v in attrs if k == "href" and v), None)
            if (
                href
                and len(href) <= LINK_MAX
                and href.isascii()
                and href.isprintable()
                and href not in self.links
            ):
                if len(self.links) < LINKS_MAX:
                    self.links.append(href)
                else:
                    self.links_over += 1
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "table":
            self.table += 1
            self.row_no = 0
        elif tag == "tr":
            self._end_row()
            self.row_no += 1
            self.cells = []
        elif tag in ("td", "th") and self.cells is not None:
            self._end_cell()
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th"):
            self._end_cell()
        elif tag in ("tr", "table"):
            self._end_row()

    def handle_data(self, data):
        if self.cell is not None and not self.skip:
            self.cell.append(data)

    def _end_cell(self):
        if (
            self.cell is not None
            and self.cells is not None
            and len(self.cells) < CELLS_MAX
        ):
            text = "".join(self.cell)
            if text.strip():
                self.cells.append((text, False))
        self.cell = None

    def _end_row(self):
        self._end_cell()
        if self.cells:
            self.rows.append((self.cells, f"t{self.table} r{self.row_no}"))
            if len(self.rows) > ROWS_MAX:
                raise ParseLimit("rows")
        self.cells = None


def _html_rows(data: bytes) -> list[Row]:
    return _html_tables(data).rows


def _html_tables(data: bytes) -> _Tables:
    p = _Tables()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        # Not UTF-8: windows-1252 is the common legacy charset of the operators'
        # pages (its 0x80 is "€"); a byte it lacks becomes U+FFFD, never a guess.
        text = data.decode("cp1252", errors="replace")
    p.feed(text)
    p.close()
    p._end_row()
    return p


_PDF_LINE = re.compile(
    r"^(?P<label>.*?[^\W\d_].*?)\s+(?P<num>[-\u2212]?\d[\d.,\s]*?)\s*"
    r"(?P<unit>(?:ct|cent|€|[A-Za-z]{3})\s*/\s*\S.*)$",
    re.I,
)


def _pdf_limits() -> None:
    """Lower pypdf's decode limits to `PDF_STREAM_MAX`: `Configuration` from pypdf 7,
    module constants before. No zlib limit to set fails closed."""
    import pypdf

    if hasattr(pypdf, "overwrite_configuration"):
        names = (
            "maximum_declared_stream_length",
            "array_based_stream_maximum_output_length",
            "jbig2_maximum_output_length",
            "lzw_maximum_output_length",
            "run_length_maximum_output_length",
            "zlib_maximum_output_length",
            "brotli_maximum_output_length",
            "image_maximum_buffer_size",
            "embedded_files_maximum_output_length",
        )
        current = pypdf.get_configuration()
        pypdf.overwrite_configuration(
            **{n: PDF_STREAM_MAX for n in names if hasattr(current, n)}
        )
        if pypdf.get_configuration().zlib_maximum_output_length != PDF_STREAM_MAX:
            raise ParseFailed("pdf_limits_unavailable")
        return
    import pypdf.filters as F

    if not hasattr(F, "ZLIB_MAX_OUTPUT_LENGTH"):
        raise ParseFailed("pdf_limits_unavailable")
    for name in (
        "ZLIB_MAX_OUTPUT_LENGTH",
        "LZW_MAX_OUTPUT_LENGTH",
        "RUN_LENGTH_MAX_OUTPUT_LENGTH",
        "MAX_DECLARED_STREAM_LENGTH",
        "MAX_ARRAY_BASED_STREAM_OUTPUT_LENGTH",
        "JBIG2_MAX_OUTPUT_LENGTH",
        "FLATE_MAX_BUFFER_SIZE",
    ):
        if hasattr(F, name):
            setattr(F, name, PDF_STREAM_MAX)


def _pdf_rows(data: bytes) -> list[Row]:
    import pypdf
    from pypdf.errors import LimitReachedError

    _pdf_limits()
    rows: list[Row] = []
    try:
        reader = pypdf.PdfReader(io.BytesIO(data), strict=False)
        if len(reader.pages) > PDF_PAGES_MAX:
            raise ParseLimit("pdf_pages")
        for p_no, page in enumerate(reader.pages, start=1):
            for l_no, line in enumerate(
                (page.extract_text() or "").splitlines(), start=1
            ):
                m = _PDF_LINE.match(line.strip())
                if m:
                    cells = [(m["label"], False), (m["num"], False), (m["unit"], False)]
                elif line.strip():
                    cells = [(line, False)]
                else:
                    continue
                rows.append((cells, f"p{p_no} l{l_no}"))
                if len(rows) > ROWS_MAX:
                    raise ParseLimit("rows")
    except (ParseLimit, ParseFailed):
        raise
    except LimitReachedError as exc:
        raise ParseLimit("pdf_stream") from exc
    except (MemoryError, RecursionError) as exc:
        raise ParseLimit("pdf_resources") from exc
    except Exception as exc:  # hostile bytes can raise anything inside pypdf
        raise ParseFailed("pdf_unreadable") from exc
    return rows


_READERS = {"xlsx": _xlsx_rows, "pdf": _pdf_rows, "html": _html_rows}


# --- rows → candidate tariff ----------------------------------------------------


def _row_parts(cells: list[Cell], currency: str, decimal: str):
    """(label, number, number text, unit text) of one row; any may be None."""
    label = num = num_text = unit = None
    for text, numeric in cells:
        t = text.strip()
        if label is None:
            if _LETTER.search(t) and not (numeric or _UNITISH.search(t) and "/" in t):
                label = t
            continue
        if num is None:
            n = _xlsx_number(t) if numeric else _number(t, decimal)
            if n is None and not numeric:
                m = re.match(
                    r"^\s*([-\u2212]?\d[\d.,\s]*?)\s*((?:ct|cent|€|[A-Za-z]{3})\s*/.*)$",
                    t,
                    re.I,
                )
                if m:
                    n, num_text, unit = (
                        _number(m.group(1), decimal),
                        m.group(1),
                        m.group(2),
                    )
                    if n is not None:
                        num = n
                        continue
            if n is not None:
                num, num_text = n, t
                continue
            if num_text is None and re.search(r"\d", t) and not _UNITISH.search(t):
                num_text = t  # a number we could not read
                continue
        if unit is None and "/" in t:
            unit = t  # mapped or refused by `_UNITS`
    return label, num, num_text, unit


def _quote(cells: list[Cell]) -> str:
    return _cap(" | ".join(t for t, _ in cells), QUOTE_MAX)


_MAGIC = {"xlsx": b"PK\x03\x04", "pdf": b"%PDF-"}


def check_input(document: bytes, fmt: str) -> None:
    """The format is known, the size within its cap and the magic bytes match
    (GK B Q1); raises `ParseFailed` or `ParseLimit`."""
    if fmt not in _READERS:
        raise ParseFailed("format_unknown")
    if len(document) > INPUT_MAX[fmt]:
        raise ParseLimit("document_size")
    magic = _MAGIC.get(fmt)
    if magic is not None and not document.startswith(magic):
        raise ParseFailed("format_mismatch")
    if magic is None and document.startswith(tuple(_MAGIC.values())):
        raise ParseFailed("format_mismatch")


def extract(document: bytes, fmt: str, profile: TariffProfile) -> dict[str, Any]:
    """The candidate result for `document`: `{"tariff", "values", "refused", "meta",
    "links"}` (links: an HTML page's `<a href>` values, raw; empty otherwise).
    Raises `ParseLimit` or `ParseFailed` for the whole document."""
    check_input(document, fmt)
    links: list[str] = []
    links_dropped = 0
    if fmt == "html":
        page = _html_tables(document)
        rows, links, links_dropped = page.rows, page.links, page.links_over
    else:
        rows = _READERS[fmt](document)
    rules = {_norm_label(r.label): r for r in profile.rules}
    found: dict[str, tuple[str, str]] = {}  # rule label → first loc
    values: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    rates: dict[tuple[str, str], tuple[float, str]] = {}

    def refuse(label: str, quote: str, loc: str | None, reason: RefusalCode) -> None:
        if len(refused) < REFUSED_MAX:
            refused.append(
                {
                    "label": _cap(label, TEXT_MAX),
                    "quote": quote,
                    "loc": loc,
                    "reason": reason,
                }
            )
        elif refused[-1]["reason"] != "too_many":
            refused[-1] = {"label": "", "quote": "", "loc": None, "reason": "too_many"}

    for cells, loc in rows:
        label, num, num_text, unit = _row_parts(
            cells, profile.currency, profile.decimal
        )
        if label is None:
            continue
        rule = rules.get(_norm_label(label))
        quote = _quote(cells)
        if rule is None:
            if num is not None and unit is not None:
                refuse(label, quote, loc, "no_rule")  # a priced row nobody mapped
            continue
        key = _norm_label(rule.label)
        if key in found:
            refuse(label, quote, loc, "duplicate")
            continue
        found[key] = (loc, quote)
        if num is None:
            refuse(label, quote, loc, "number_unreadable")
            continue
        if unit is None:
            refuse(label, quote, loc, "unit_missing")
            continue
        nu = _norm_unit(unit, profile.currency)
        head, _, rest = nu.partition("/")
        if nu not in _UNITS:
            foreign = re.fullmatch(r"[a-z]{3}", head) and f"C/{rest}" in _UNITS
            refuse(label, quote, loc, "unit_mismatch" if foreign else "unit_unmappable")
            continue
        if head == "ct" and _SUBUNITS.get(profile.currency) != "ct":
            refuse(label, quote, loc, "unit_mismatch")
            continue
        factor, t_unit = _UNITS[nu]
        if t_unit not in KIND_UNITS[rule.kind]:
            refuse(label, quote, loc, "kind_unit_mismatch")
            continue
        rate = float(num * factor)
        if not (0.0 <= rate <= BOUNDS[t_unit]):
            refuse(label, quote, loc, "out_of_bounds")
            continue
        item_units = {u for (i, _), (_, u) in rates.items() if i == rule.item_id}
        if item_units and t_unit not in item_units:
            refuse(label, quote, loc, "unit_conflict")
            continue
        rates[(rule.item_id, rule.period)] = (rate, t_unit)
        if len(values) < VALUES_MAX:
            values.append(
                {
                    "item_id": rule.item_id,
                    "period": rule.period,
                    "value": rate,
                    "unit": t_unit,
                    "source_value": _cap(num_text or "", TEXT_MAX),
                    "source_unit": _cap(unit, TEXT_MAX),
                    "span": {"loc": loc, "quote": quote},
                }
            )
    for r in profile.rules:
        if _norm_label(r.label) not in found:
            refuse(r.label, "", None, "not_found")

    items: dict[str, dict[str, Any]] = {}
    for r in profile.rules:
        got = rates.get((r.item_id, r.period))
        if got is None:
            continue
        item = items.setdefault(
            r.item_id,
            {
                "id": r.item_id,
                "kind": r.kind,
                "unit": got[1],
                "settlement": r.settlement,
                "periods": [],
            },
        )
        period: dict[str, Any] = {
            "name": r.period,
            "rate": got[0],
            "months": r.months,
            "weekdays": r.weekdays,
        }
        if r.start_hour is not None or r.end_hour is not None:
            period.update(start_hour=r.start_hour, end_hour=r.end_hour)
        item["periods"].append(period)
    tariff = None
    if items:
        tariff = {
            "id": profile.tariff_id,
            "name": profile.name,
            "jurisdiction": profile.jurisdiction,
            "dso_or_retailer": profile.operator,
            "valid_from": profile.valid_from.isoformat(),
            "currency": profile.currency,
            "items": list(items.values()),
        }
        if profile.valid_to is not None:
            tariff["valid_to"] = profile.valid_to.isoformat()
        try:
            M.Tariff.model_validate(tariff)
        except (ValidationError, ValueError) as exc:
            raise ParseFailed("tariff_invalid") from exc
    meta = {
        "operator": profile.operator,
        "timezone": profile.timezone,
        "price_basis": profile.price_basis.model_dump(),
        "format": fmt,
        "currency": profile.currency,
    }
    return {
        "tariff": tariff,
        "values": values,
        "refused": refused,
        "meta": meta,
        "links": links,
        "links_dropped": links_dropped,
    }


# --- the child's entry -----------------------------------------------------------


def main() -> int:
    """Child entry: stdin is one JSON header line `{"fmt", "profile"}` then the
    document bytes; stdout is one JSON envelope. Exit 0 with an envelope for a
    parsed or refused document; anything else is a limit to the parent."""
    raw = sys.stdin.buffer.read(DOCUMENT_MAX + HEADER_MAX + 2)
    head, sep, document = raw.partition(b"\n")
    if not sep or len(head) > HEADER_MAX or len(document) > DOCUMENT_MAX:
        out = {"ok": False, "kind": "live_fetch_parse_limit", "reason": "input_size"}
    else:
        try:
            header = json.loads(head)
            profile = TariffProfile.model_validate(header["profile"])
            out = {"ok": True, "result": extract(document, str(header["fmt"]), profile)}
        except ParseLimit as exc:
            out = {"ok": False, "kind": "live_fetch_parse_limit", "reason": str(exc)}
        except ParseFailed as exc:
            out = {"ok": False, "kind": "live_fetch_parse_failed", "reason": str(exc)}
        except (ValueError, KeyError, TypeError):
            out = {
                "ok": False,
                "kind": "live_fetch_parse_failed",
                "reason": "header_invalid",
            }
    sys.stdout.write(json.dumps(out, ensure_ascii=True, allow_nan=False))
    sys.stdout.flush()
    return 0
