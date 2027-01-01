"""Read draw.io bytes and propose parts without altering a project."""

from __future__ import annotations

import base64
import html.parser
import io
import json
import re
import math
import string
import unicodedata
import urllib.parse
import zlib
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from itertools import islice
from typing import Any

from defusedxml import ElementTree as DET

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_UNPACKED_BYTES = 20 * 1024 * 1024
MAX_PAGES = 20
MAX_PARTS = 5000
MAX_DEPTH = 50
MAX_XML_DEPTH = 256
MAX_XML_ELEMENTS = 4 * MAX_PARTS
MAX_NAME_CHARS = 200
MAX_TEXT_CHARS = 600
MAX_OUTPUT_BYTES = 1024 * 1024
MAX_LIST = 1000
REFUSAL = "Diagram file cannot be read. Check that it is a valid, supported draw.io file within the size limits."


class DiagramFileError(ValueError):
    """Fixed public refusal for every unsupported or damaged input."""


@dataclass(frozen=True)
class Shape:
    id: str
    text: str
    style: str
    x: float
    y: float
    w: float
    h: float
    inside: str
    parent: str = ""
    valid_geometry: bool = True


@dataclass(frozen=True)
class Line:
    id: str
    source: str
    target: str
    text: str
    arrow: str


@dataclass(frozen=True)
class Page:
    name: str
    shapes: tuple[Shape, ...]
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class Drawing:
    pages: tuple[Page, ...]


_BLOCK_TAGS = frozenset({"div", "p", "li", "table", "tr", "td", "th"})


class _PlainText(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def _break(self) -> None:
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br" or tag in _BLOCK_TAGS:
            self._break()

    def handle_endtag(self, tag: str) -> None:
        if tag in _BLOCK_TAGS:
            self._break()

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _clean(value: str, limit: int) -> str:
    readable = (
        ch
        for ch in value
        if ch in "\n\t" or unicodedata.category(ch) not in {"Cc", "Cs"}
    )
    return "".join(islice(readable, limit)).strip()


def _label(value: str) -> str:
    parser = _PlainText()
    parser.feed(value)
    parser.close()
    return _clean("".join(parser.parts), MAX_TEXT_CHARS)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _finite(value: str | None) -> float | None:
    if value is None or len(value) > 64:
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _xml_document(data: bytes) -> list[tuple[str, bytes]]:
    """Stream outer XML; retain only bounded diagram payloads."""
    if len(data) > MAX_FILE_BYTES or not data:
        raise DiagramFileError(REFUSAL)
    data.decode("utf-8")  # Reject non-UTF-8 before parser behavior can vary.
    pages: list[tuple[str, bytes]] = []
    parts = 0
    depth = elements = 0
    for event, elem in DET.iterparse(
        io.BytesIO(data), events=("start", "end"), forbid_dtd=True
    ):
        tag = _local(elem.tag)
        if event == "start":
            depth += 1
            elements += 1
            if depth > MAX_XML_DEPTH or elements > MAX_XML_ELEMENTS:
                raise DiagramFileError(REFUSAL)
            if depth == 1 and tag != "mxfile":
                raise DiagramFileError(REFUSAL)
            if tag == "diagram" and depth != 2:
                raise DiagramFileError(REFUSAL)
            if tag == "mxCell":
                parts += 1
                if parts > MAX_PARTS:
                    raise DiagramFileError(REFUSAL)
            continue
        depth -= 1
        if tag == "diagram":
            name = _clean(elem.attrib.get("name", ""), MAX_NAME_CHARS)
            if len(elem):
                if len(elem) != 1 or _local(elem[0].tag) != "mxGraphModel":
                    raise DiagramFileError(REFUSAL)
                raw = DET.tostring(elem[0], encoding="utf-8")
            else:
                raw = (elem.text or "").strip().encode("utf-8")
            pages.append((name or f"Page {len(pages) + 1}", raw))
            if len(pages) > MAX_PAGES:
                raise DiagramFileError(REFUSAL)
        if depth <= 1:
            elem.clear()
    if not pages:
        raise DiagramFileError(REFUSAL)
    return pages


def _inflate(raw: bytes, total: int) -> bytes:
    cap = MAX_UNPACKED_BYTES - total
    inflater = zlib.decompressobj(-15)
    escaped = inflater.decompress(base64.b64decode(raw, validate=True), cap + 1)
    if len(escaped) > cap or not inflater.eof or inflater.unused_data:
        raise DiagramFileError(REFUSAL)
    return urllib.parse.unquote_to_bytes(escaped.decode("ascii"))


def _identifier(value: str) -> str:
    if value != _clean(value, MAX_NAME_CHARS):
        raise DiagramFileError(REFUSAL)
    return value


def _page(
    data: bytes, page_name: str, total: int, parts: int, elements: int
) -> tuple[Page, int, int, int]:
    if not data.startswith(b"<"):
        data = _inflate(data, total)
    total += len(data)
    if total > MAX_UNPACKED_BYTES:
        raise DiagramFileError(REFUSAL)
    data.decode("utf-8")
    shapes: list[Shape] = []
    lines: list[Line] = []
    layers = {"", "0", "1"}
    stack = []
    used_wrappers = set()
    for event, elem in DET.iterparse(
        io.BytesIO(data), events=("start", "end"), forbid_dtd=True
    ):
        tag = _local(elem.tag)
        if event == "start":
            stack.append(elem)
            depth = len(stack)
            elements += 1
            if (
                depth > MAX_XML_DEPTH
                or elements > MAX_XML_ELEMENTS
                or (depth <= 2 and tag != ("mxGraphModel", "root")[depth - 1])
            ):
                raise DiagramFileError(REFUSAL)
            continue
        stack.pop()
        parent_elem = stack[-1] if stack else None
        if tag != "mxCell":
            used_wrappers.discard(elem)
            if parent_elem is not None and not (
                tag == "mxGeometry" and _local(parent_elem.tag) == "mxCell"
            ):
                parent_elem.remove(elem)
            continue
        parts += 1
        if parts > MAX_PARTS:
            raise DiagramFileError(REFUSAL)
        attrs = elem.attrib
        if parent_elem is not None and _local(parent_elem.tag).lower() in {
            "object",
            "userobject",
        }:
            if parent_elem in used_wrappers:
                raise DiagramFileError(REFUSAL)
            used_wrappers.add(parent_elem)
            attrs = attrs | parent_elem.attrib
        ident = _identifier(attrs.get("id", ""))
        parent = _identifier(attrs.get("parent", ""))
        if not ident or ident in {"0", "1"}:
            if parent_elem is not None:
                parent_elem.remove(elem)
            continue
        text = _label(attrs.get("label", attrs.get("value", "")))
        style = _clean(attrs.get("style", ""), MAX_TEXT_CHARS)
        if attrs.get("edge") == "1":
            source, target = (
                _identifier(attrs.get(k, "")) for k in ("source", "target")
            )
            arrow = next(
                (
                    item.partition("=")[2]
                    for item in style.split(";")
                    if item.startswith("endArrow=")
                ),
                "",
            )
            lines.append(Line(ident, source, target, text, arrow))
        elif attrs.get("vertex") == "1":
            geom = next((x.attrib for x in elem if _local(x.tag) == "mxGeometry"), {})
            measures = [
                _finite(geom.get(k, "0")) for k in ("x", "y", "width", "height")
            ]
            x, y, w, h = (m or 0.0 for m in measures)
            valid = (
                None not in measures
                and max(abs(x), abs(y), w, h) <= 1e9
                and min(w, h) >= 0
            )
            shapes.append(Shape(ident, text, style, x, y, w, h, "", parent, valid))
        elif parent == "0":
            layers.add(ident)
        if parent_elem is not None:
            parent_elem.remove(elem)
    by_id = {shape.id: shape for shape in shapes}
    if len({line.id for line in lines} | by_id.keys()) != len(lines) + len(shapes):
        raise DiagramFileError(REFUSAL)
    line_labels = {line.id: [line.text] for line in lines}
    positioned = []
    for shape in shapes:
        if shape.parent in line_labels and "edgeLabel" in shape.style.split(";"):
            line_labels[shape.parent].append(shape.text)
            continue
        chain, seen, node = [shape], {shape.id}, shape
        valid = shape.valid_geometry
        while node.parent not in layers:
            parent = by_id.get(node.parent)
            if parent is None or parent.id in seen or len(chain) >= MAX_DEPTH:
                valid = False
                break
            valid = valid and parent.valid_geometry
            chain.append(parent)
            seen.add(parent.id)
            node = parent
        if not valid:
            positioned.append(replace(shape, valid_geometry=False))
        else:
            parent = by_id.get(shape.parent)
            inside = (parent.text or parent.id) if parent else ""
            positioned.append(
                replace(
                    shape,
                    x=sum(item.x for item in chain),
                    y=sum(item.y for item in chain),
                    inside=_clean(inside, MAX_NAME_CHARS),
                )
            )
    labeled_lines = tuple(
        replace(line, text=_clean("\n".join(line_labels[line.id]), MAX_TEXT_CHARS))
        for line in lines
    )
    return Page(page_name, tuple(positioned), labeled_lines), total, parts, elements


def read_drawing(blob: bytes, filename: str = "diagram.drawio") -> Drawing:
    """Read normal XML or draw.io's base64/raw-deflate page encoding."""
    try:
        if not isinstance(blob, bytes) or not isinstance(filename, str):
            raise DiagramFileError(REFUSAL)
        suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if suffix not in {"drawio", "xml"}:
            raise DiagramFileError(REFUSAL)
        pages: list[Page] = []
        total = parts = elements = 0
        for name, body in _xml_document(blob):
            page, total, parts, elements = _page(body, name, total, parts, elements)
            pages.append(page)
        return Drawing(tuple(pages))
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None


_WORD_SEPARATORS = str.maketrans(dict.fromkeys(string.punctuation, " "))


def _kind(text: str, style: str) -> tuple[str, str, list[str]]:
    aliases = {
        "bus": "busbar",
        "trafo": "transformer",
        "photovoltaic": "solar",
        "storage": "battery",
    }
    kinds = (
        "busbar transformer line load generator solar wind battery grid switch".split()
    )
    names = " ".join(
        item.removeprefix("shape=")
        for item in style.split(";")
        if "=" not in item or item.startswith("shape=")
    )
    for source, evidence in ((text, "text"), (names, "shape name")):
        words = source.lower().translate(_WORD_SEPARATORS).split()
        hits = set(kinds).intersection(words)
        hits.update(kind for alias, kind in aliases.items() if alias in words)
        if len(hits) == 1:
            return hits.pop(), evidence, []
        if hits:
            return "unknown", f"ambiguous {evidence}", sorted(hits)
    return "unknown", "no recognized text or shape name", []


_UNITS = frozenset("mva kva kv mw mwh kw kwh mvar kvar h min".split())
_QUANTITIES = dict(
    kv="voltage", h="duration", min="duration", mwh="energy", kwh="energy"
)


def _number_end(text: str, start: int) -> int:
    end = start
    while end < len(text) and (text[end].isdecimal() or text[end] in ".,eE+-−"):
        end += 1
    return end if any(ch.isdigit() for ch in text[start:end]) else start


def _space_end(text: str, start: int) -> int:
    while start < len(text) and text[start] in " \t\u00a0\u202f":
        start += 1
    return start


_NUMERIC_PREFIX = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?[ \t\u00a0\u202f'’–—−-]+$")


def _values(
    text: str, ident: str, place: str
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Retain written quantities and surface ambiguous numeric separations."""
    out: list[dict[str, str]] = []
    unclear: list[dict[str, str]] = []
    index = 0
    while index < len(text):
        start = index
        digits = start + int(text[start] in "+-−")
        index = _number_end(text, digits)
        if index == digits:
            index = start + 1
            continue
        value = text[start:index]
        index = _space_end(text, index)
        separator = text[index : index + 1].lower()
        if separator in ("x", "×", "/"):
            next_start = _space_end(text, index + 1)
            index = _number_end(text, next_start)
            if index == next_start:
                continue
            joiner = "/" if separator == "/" else " x "
            value += joiner + text[next_start:index]
        unit_start = index = _space_end(text, index)
        while index < len(text) and text[index].isalpha():
            index += 1
        unit = text[unit_start:index]
        slash = _space_end(text, index)
        compound = False
        while text[slash : slash + 1] == "/":
            next_start = _space_end(text, slash + 1)
            next_end = _number_end(text, next_start)
            if next_end == next_start:
                break
            index = _space_end(text, next_end)
            while index < len(text) and text[index].isalpha():
                index += 1
            compound = True
            slash = _space_end(text, index)
        if not compound and (
            unit.lower() not in _UNITS or text[slash : slash + 1] == "/"
        ):
            continue
        signed_label = start > 0 and digits > start and text[start - 1].isalpha()
        ambiguous = (
            compound or signed_label or bool(_NUMERIC_PREFIX.search(text[:start]))
        )
        try:
            for part in value.replace(" x ", "/").split("/"):
                Decimal(part.replace(",", ".").replace("−", "-"))
        except InvalidOperation:
            ambiguous = True
        if ambiguous:
            if not unclear:
                unclear.append(
                    {
                        "id": ident,
                        "place": place,
                        "reason": "number not clear",
                        "text": text,
                    }
                )
            continue
        quote = text[max(0, start - 24) : index + 24].strip()
        quantity = _QUANTITIES.get(unit.lower(), "capacity")
        out.append(
            dict(
                unit=ident,
                quantity=quantity,
                value=value,
                unit_text=unit,
                quote=quote,
                place=place,
            )
        )
    return out, unclear


def _place(page: str, ident: str, shape: Shape | None = None) -> str:
    title = page if page.lower().startswith("page ") else f"Page {page}"
    if shape is None:
        return f"{title}, line '{ident}'"
    name = _clean(shape.text or ident, MAX_NAME_CHARS)
    inside = f" in '{shape.inside}'" if shape.inside else ""
    return f"{title}, box '{name}'{inside}"


def _bounded_result(result: dict[str, Any]) -> dict[str, Any]:
    # Reserve room for the list names, separators, and one count per list.
    budget = MAX_OUTPUT_BYTES - 512
    omissions = {}
    for key, items in result.items():
        kept = []
        for item in items[:MAX_LIST]:
            size = len(json.dumps(item, allow_nan=False).encode()) + 2
            if size > budget:
                break
            budget -= size
            kept.append(item)
        if len(kept) < len(items):
            omissions[key] = len(items) - len(kept)
        result[key] = kept
    if omissions:
        if len(result["open"]) == MAX_LIST:
            result["open"].pop()
            omissions["open"] = omissions.get("open", 0) + 1
        details = ", ".join(f"{count} {key}" for key, count in omissions.items())
        result["open"].append(dict(reason=f"Output limit omitted {details}"))
    return result


def propose(drawing: Drawing, page: int = 0) -> dict[str, Any]:
    """Return conservative unit, connection and written-value suggestions."""
    try:
        if not isinstance(drawing, Drawing) or type(page) is not int:
            raise DiagramFileError(REFUSAL)
        if not 0 <= page < len(drawing.pages):
            raise DiagramFileError(REFUSAL)
        selected = drawing.pages[page]
        shapes = {shape.id: shape for shape in selected.shapes}
        result = dict(units=[], connections=[], values=[], open=[])
        omitted_values = 0

        def add_values(text, ident, place):
            nonlocal omitted_values
            entries, unclear = _values(text, ident, place)
            result["open"].extend(unclear)
            keep = max(0, MAX_LIST - len(result["values"]))
            result["values"].extend(entries[:keep])
            omitted_values += max(0, len(entries) - keep)

        for shape in selected.shapes:
            place = _place(selected.name, shape.id, shape)
            if not shape.valid_geometry:
                result["open"].append(
                    {"id": shape.id, "place": place, "reason": "invalid geometry"}
                )
                continue
            kind, why, options = _kind(shape.text, shape.style)
            name = _clean(shape.text or shape.id, MAX_NAME_CHARS)
            item = dict(id=shape.id, name=name, kind=kind, why=why, place=place)
            if options:
                item["candidates"] = options
            result["units"].append(item)
            add_values(shape.text, shape.id, place)
        lines = {line.id: line for line in selected.lines}
        adjacency = {ident: set() for ident in lines}
        valid_shapes = {
            ident for ident, shape in shapes.items() if shape.valid_geometry
        }
        for ident, line in lines.items():
            place = _place(selected.name, ident)
            add_values(line.text, ident, place)
            for end in (line.source, line.target):
                if end in lines:
                    adjacency[ident].add(end)
                    adjacency[end].add(ident)
        seen: set[str] = set()
        for start in sorted(lines):
            if start in seen:
                continue
            stack, component = [start], {start}
            seen.add(start)
            while stack:
                neighbours = adjacency[stack.pop()] - seen
                component.update(neighbours)
                seen.update(neighbours)
                stack.extend(neighbours)
            ends = {
                end
                for ident in component
                for end in (lines[ident].source, lines[ident].target)
            }
            anchors = sorted(ends & valid_shapes)
            valid_component = not (ends - adjacency.keys() - valid_shapes)
            place = _place(selected.name, start)
            if not valid_component or len(anchors) != 2:
                reason = (
                    "loose, missing, or unresolved junction endpoint"
                    if not valid_component or len(anchors) < 2
                    else "junction has more than two candidate endpoints"
                )
                result["open"].extend(
                    dict(id=ident, place=_place(selected.name, ident), reason=reason)
                    for ident in sorted(component)
                )
                continue
            left, right = anchors
            why = "draw.io " + (
                "endpoint IDs" if len(component) == 1 else "line junction"
            )
            result["connections"].append(
                {
                    "from": left,
                    "to": right,
                    "why": why,
                    "place": place,
                    "lines": sorted(component)[:64],
                }
            )
            if len(component) > 64:
                skipped = len(component) - 64
                reason = f"{skipped} joined line IDs omitted by output limit"
                result["open"].append(dict(place=place, reason=reason))
        if omitted_values:
            reason = f"Output limit omitted {omitted_values} values"
            result["open"].insert(0, dict(reason=reason))
        return _bounded_result(result)
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None
