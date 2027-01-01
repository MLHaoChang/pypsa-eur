"""Bounded, read-only draw.io single-line diagram reader and proposal builder.

This module accepts bytes and returns plain data. It never opens a path, follows
links, executes embedded content, changes a project, or creates model parts.
"""

from __future__ import annotations

import base64
import html.parser
import io
import json
import math
import urllib.parse
import zlib
from dataclasses import dataclass, replace
from typing import Any

from defusedxml import ElementTree as DET

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_UNPACKED_BYTES = 20 * 1024 * 1024
MAX_PAGES = 20
MAX_PARTS = 5000
MAX_DEPTH = 50
MAX_XML_DEPTH = 256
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


class _PlainText(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _clean(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    out: list[str] = []
    for ch in value:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            continue
        if code < 32 and ch not in "\n\t":
            continue
        out.append(ch)
        if len(out) >= limit:
            break
    return "".join(out).strip()


def _label(value: str) -> str:
    parser = _PlainText()
    try:
        parser.feed(value)
        parser.close()
        return _clean("".join(parser.parts), MAX_TEXT_CHARS)
    except Exception:
        return _clean(value, MAX_TEXT_CHARS)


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
    depth = 0
    inside_diagram = False
    for event, elem in DET.iterparse(
        io.BytesIO(data), events=("start", "end"), forbid_dtd=True
    ):
        tag = _local(elem.tag)
        if event == "start":
            depth += 1
            if depth > MAX_XML_DEPTH:
                raise DiagramFileError(REFUSAL)
            if depth == 1 and tag != "mxfile":
                raise DiagramFileError(REFUSAL)
            if tag == "diagram":
                if depth != 2:
                    raise DiagramFileError(REFUSAL)
                inside_diagram = True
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
            inside_diagram = False
        if not inside_diagram:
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


def _page(
    data: bytes, page_name: str, total: int, prior_parts: int = 0
) -> tuple[Page, int, int]:
    if not data.startswith(b"<"):
        data = _inflate(data, total)
    total += len(data)
    if total > MAX_UNPACKED_BYTES:
        raise DiagramFileError(REFUSAL)
    data.decode("utf-8")
    shapes: list[Shape] = []
    lines: list[Line] = []
    parts = 0
    depth = 0
    for event, elem in DET.iterparse(
        io.BytesIO(data), events=("start", "end"), forbid_dtd=True
    ):
        tag = _local(elem.tag)
        if event == "start":
            depth += 1
            if depth > MAX_XML_DEPTH:
                raise DiagramFileError(REFUSAL)
            if depth == 1 and tag != "mxGraphModel":
                raise DiagramFileError(REFUSAL)
            if depth == 2 and tag != "root":
                raise DiagramFileError(REFUSAL)
            continue
        depth -= 1
        if tag != "mxCell":
            continue
        parts += 1
        if prior_parts + parts > MAX_PARTS:
            raise DiagramFileError(REFUSAL)
        ident = _clean(elem.attrib.get("id", ""), MAX_NAME_CHARS)
        if not ident or ident in ("0", "1"):
            elem.clear()
            continue
        attrs = elem.attrib
        text = _label(attrs.get("value", ""))
        style = _clean(attrs.get("style", ""), MAX_TEXT_CHARS)
        if attrs.get("edge") == "1":
            source, target = (
                _clean(attrs.get(k, ""), MAX_NAME_CHARS) for k in ("source", "target")
            )
            lines.append(Line(ident, source, target, text, style))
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
            parent = _clean(attrs.get("parent", ""), MAX_NAME_CHARS)
            shapes.append(Shape(ident, text, style, x, y, w, h, "", parent, valid))
        elem.clear()
    by_id = {shape.id: shape for shape in shapes}
    if len({line.id for line in lines} | by_id.keys()) != len(lines) + len(shapes):
        raise DiagramFileError(REFUSAL)
    positioned = []
    for shape in shapes:
        chain, seen, node = [shape], {shape.id}, shape
        valid = shape.valid_geometry
        while node.parent not in ("", "0", "1"):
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
    return Page(page_name, tuple(positioned), tuple(lines)), total, parts


def read_drawing(blob: bytes, filename: str = "diagram.drawio") -> Drawing:
    """Read normal XML or draw.io's base64/raw-deflate page encoding."""
    try:
        if not isinstance(blob, bytes) or not isinstance(filename, str):
            raise DiagramFileError(REFUSAL)
        suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if suffix not in {"drawio", "xml"}:
            raise DiagramFileError(REFUSAL)
        raw_pages = _xml_document(blob)
        pages: list[Page] = []
        total = 0
        parts = 0
        for name, body in raw_pages:
            page, total, page_parts = _page(body, name, total, parts)
            parts += page_parts
            pages.append(page)
        return Drawing(tuple(pages))
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None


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
    for source, evidence in ((text, "text"), (style, "shape name")):
        lower = source.lower()
        hits = {kind for kind in kinds if kind in lower}
        hits.update(kind for alias, kind in aliases.items() if alias in lower)
        if len(hits) == 1:
            return hits.pop(), evidence, []
        if hits:
            return "unknown", f"ambiguous {evidence}", sorted(hits)
    return "unknown", "no recognized text or shape name", []


_UNITS = frozenset("mva kv mw mwh kw kwh mvar kvar h min".split())
_QUANTITIES = dict(
    kv="voltage", h="duration", min="duration", mwh="energy", kwh="energy"
)


def _number_end(text: str, start: int) -> int:
    end = start
    while end < len(text) and (text[end].isdigit() or text[end] in ".,"):
        end += 1
    return end if any(ch.isdigit() for ch in text[start:end]) else start


def _space_end(text: str, start: int) -> int:
    while start < len(text) and text[start] in " 	":
        start += 1
    return start


def _values(text: str, ident: str, place: str) -> list[dict[str, str]]:
    """Read explicit numeric values with units and retain their original spelling."""
    out: list[dict[str, str]] = []
    index = 0
    while index < len(text) and len(out) < 32:
        start = index
        digits = start + int(text[start] in "+-")
        index = _number_end(text, digits)
        if index == digits:
            index = start + 1
            continue
        value = text[start:index]
        index = _space_end(text, index)
        separator = text[index : index + 1].lower()
        if separator in ("x", "/"):
            next_start = _space_end(text, index + 1)
            index = _number_end(text, next_start)
            if index == next_start:
                index = start + 1
                continue
            joiner = " x " if separator == "x" else "/"
            value += joiner + text[next_start:index]
        unit_start = index = _space_end(text, index)
        while index < len(text) and text[index].isalpha():
            index += 1
        unit = text[unit_start:index]
        if unit.lower() not in _UNITS:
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
    return out


def _place(page: str, shape: Shape | None, ident: str) -> str:
    name = shape.text if shape and shape.text else ident
    suffix = f" in '{shape.inside}'" if shape and shape.inside else ""
    return (
        f"Page {page}, box '{_clean(name, MAX_NAME_CHARS)}'{suffix}"
        if shape
        else f"Page {page}, line '{_clean(ident, MAX_NAME_CHARS)}'"
    )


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
        if (
            not isinstance(drawing, Drawing)
            or isinstance(page, bool)
            or not isinstance(page, int)
        ):
            raise DiagramFileError(REFUSAL)
        if not 0 <= page < len(drawing.pages):
            raise DiagramFileError(REFUSAL)
        selected = drawing.pages[page]
        shapes = {shape.id: shape for shape in selected.shapes}
        result = dict(units=[], connections=[], values=[], open=[])
        for shape in selected.shapes:
            place = _place(selected.name, shape, shape.id)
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
            result["values"].extend(_values(shape.text, shape.id, place))
        lines = {line.id: line for line in selected.lines}
        adjacency = {ident: set() for ident in lines}
        valid_shapes = {
            ident for ident, shape in shapes.items() if shape.valid_geometry
        }
        for ident, line in lines.items():
            place = _place(selected.name, None, ident)
            result["values"].extend(_values(line.text, ident, place))
            for end in (line.source, line.target):
                if end in lines:
                    adjacency[ident].add(end)
                    adjacency[end].add(ident)
        seen: set[str] = set()
        for start in sorted(lines):
            if start in seen:
                continue
            stack, component = [start], []
            seen.add(start)
            while stack:
                current = stack.pop()
                component.append(current)
                for neighbour in sorted(adjacency[current]):
                    if neighbour not in seen:
                        seen.add(neighbour)
                        stack.append(neighbour)
            ends = {
                end
                for ident in component
                for end in (lines[ident].source, lines[ident].target)
            }
            anchors = sorted(ends & valid_shapes)
            valid_component = not (ends - adjacency.keys() - valid_shapes)
            place = _place(selected.name, None, start)
            if not valid_component or len(anchors) != 2:
                reason = (
                    "loose, missing, or unresolved junction endpoint"
                    if not valid_component or len(anchors) < 2
                    else "junction has more than two candidate endpoints"
                )
                for ident in component:
                    result["open"].append(
                        {
                            "id": ident,
                            "place": _place(selected.name, None, ident),
                            "reason": reason,
                        }
                    )
                continue
            left, right = anchors
            why = (
                "draw.io endpoint IDs"
                if len(component) == 1
                else "draw.io line junction"
            )
            result["connections"].append(
                {
                    "from": left,
                    "to": right,
                    "why": why,
                    "place": place,
                    "lines": component[:64],
                }
            )
            if len(component) > 64:
                reason = (
                    f"{len(component) - 64} joined line IDs omitted by output limit"
                )
                result["open"].append(dict(place=place, reason=reason))
        return _bounded_result(result)
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None
