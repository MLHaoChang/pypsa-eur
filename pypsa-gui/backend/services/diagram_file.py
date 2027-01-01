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
from dataclasses import dataclass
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
    source_point: tuple[float, float] | None = None
    target_point: tuple[float, float] | None = None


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


def _xml_document(data: bytes) -> list[tuple[str, str, bytes]]:
    """Stream outer XML; retain only bounded diagram payloads."""
    if len(data) > MAX_FILE_BYTES or not data:
        raise DiagramFileError(REFUSAL)
    data.decode("utf-8")  # Reject non-UTF-8 before parser behavior can vary.
    pages: list[tuple[str, str, bytes]] = []
    parts = 0
    chars = 0
    depth = 0
    inside_diagram = False
    try:
        for event, elem in DET.iterparse(io.BytesIO(data), events=("start", "end")):
            tag = _local(elem.tag)
            if event == "start":
                depth += 1
                if depth > MAX_XML_DEPTH:
                    raise DiagramFileError(REFUSAL)
                if tag == "diagram":
                    inside_diagram = True
                if tag == "mxCell":
                    parts += 1
                    if parts > MAX_PARTS:
                        raise DiagramFileError(REFUSAL)
                continue
            depth -= 1
            if tag == "diagram":
                name = _clean(elem.attrib.get("name", ""), MAX_NAME_CHARS)
                ident = _clean(elem.attrib.get("id", ""), MAX_NAME_CHARS)
                if len(elem):
                    raw = DET.tostring(elem[0], encoding="utf-8")
                else:
                    raw = (elem.text or "").strip().encode("utf-8")
                pages.append((name or f"Page {len(pages) + 1}", ident, raw))
                if len(pages) > MAX_PAGES:
                    raise DiagramFileError(REFUSAL)
                inside_diagram = False
            if elem.text:
                chars += len(elem.text)
                if chars > MAX_UNPACKED_BYTES:
                    raise DiagramFileError(REFUSAL)
            if not inside_diagram:
                elem.clear()
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None
    if not pages:
        raise DiagramFileError(REFUSAL)
    return pages


def _inflate(raw: bytes, total: int) -> tuple[bytes, int]:
    try:
        compressed = base64.b64decode(raw, validate=True)
        inflater = zlib.decompressobj(-15)
        chunks: list[bytes] = []
        size = 0
        pending = compressed
        while pending:
            chunk = inflater.decompress(pending, min(65536, MAX_UNPACKED_BYTES - total - size + 1))
            chunks.append(chunk)
            size += len(chunk)
            if total + size > MAX_UNPACKED_BYTES:
                raise DiagramFileError(REFUSAL)
            pending = inflater.unconsumed_tail
            if not pending:
                break
        tail = inflater.flush(min(65536, MAX_UNPACKED_BYTES - total - size + 1))
        chunks.append(tail)
        size += len(tail)
        if total + size > MAX_UNPACKED_BYTES or not inflater.eof:
            raise DiagramFileError(REFUSAL)
        escaped = b"".join(chunks)
        page_xml = urllib.parse.unquote_to_bytes(escaped.decode("ascii"))
        if total + len(page_xml) > MAX_UNPACKED_BYTES:
            raise DiagramFileError(REFUSAL)
        return page_xml, total + len(page_xml)
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None


def _point(elem: Any, name: str) -> tuple[float, float] | None:
    for child in elem.iter():
        if _local(child.tag) == "mxPoint" and child.attrib.get("as") == name:
            x, y = _finite(child.attrib.get("x")), _finite(child.attrib.get("y"))
            if x is not None and y is not None:
                return x, y
    return None


def _page(data: bytes, page_name: str, total: int, prior_parts: int = 0) -> tuple[Page, int, int]:
    if not data:
        raise DiagramFileError(REFUSAL)
    if data[:1] == b"<" and data.startswith(b"<diagram"):
        try:
            wrapper = DET.fromstring(data)
            if len(wrapper):
                data = DET.tostring(wrapper[0], encoding="utf-8")
        except Exception:
            raise DiagramFileError(REFUSAL) from None
    if data[:1] != b"<":
        data, total = _inflate(data, total)
    else:
        total += len(data)
        if total > MAX_UNPACKED_BYTES:
            raise DiagramFileError(REFUSAL)
    shapes: list[Shape] = []
    lines: list[Line] = []
    parents: dict[str, tuple[str, float, float, int]] = {}
    parts = 0
    depth = 0
    try:
        for event, elem in DET.iterparse(io.BytesIO(data), events=("start", "end")):
            tag = _local(elem.tag)
            if event == "start":
                depth += 1
                if depth > MAX_XML_DEPTH:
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
            label = _label(elem.attrib.get("value", ""))
            parent = _clean(elem.attrib.get("parent", ""), MAX_NAME_CHARS)
            geom = next((x for x in elem if _local(x.tag) == "mxGeometry"), None)
            if elem.attrib.get("edge") == "1":
                lines.append(Line(ident, _clean(elem.attrib.get("source", ""), MAX_NAME_CHARS),
                                  _clean(elem.attrib.get("target", ""), MAX_NAME_CHARS), label,
                                  _clean(elem.attrib.get("style", ""), MAX_TEXT_CHARS),
                                  _point(geom, "sourcePoint") if geom is not None else None,
                                  _point(geom, "targetPoint") if geom is not None else None))
            elif elem.attrib.get("vertex") == "1":
                x = _finite(geom.attrib.get("x")) if geom is not None else 0.0
                y = _finite(geom.attrib.get("y")) if geom is not None else 0.0
                w = _finite(geom.attrib.get("width")) if geom is not None else 0.0
                h = _finite(geom.attrib.get("height")) if geom is not None else 0.0
                valid = all(v is not None and abs(v) <= 1_000_000_000 for v in (x, y, w, h)) and w >= 0 and h >= 0
                x, y, w, h = (v if v is not None else 0.0 for v in (x, y, w, h))
                parent_id = parent
                parent_shape = next((s for s in shapes if s.id == parent_id), None)
                container = (parent_shape.text or parent_shape.id) if parent_shape else ""
                parent_depth = 0
                if parent in parents:
                    ancestor, px, py, parent_depth = parents[parent]
                    x, y = x + px, y + py
                    parent = ancestor
                if parent_depth >= MAX_DEPTH:
                    valid = False
                inside = _clean(container, MAX_NAME_CHARS)
                shape = Shape(ident, label, _clean(elem.attrib.get("style", ""), MAX_TEXT_CHARS),
                              x, y, w, h, inside, parent, valid)
                shapes.append(shape)
                # Any vertex may act as a draw.io container, even when its style
                # does not contain the word "group" (a common saved form).
                parents[ident] = (parent, x, y, parent_depth + 1)
            elem.clear()
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None
    return Page(page_name, tuple(shapes), tuple(lines)), total, parts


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
        for name, _ident, body in raw_pages:
            page, total, page_parts = _page(body, name, total, parts)
            parts += page_parts
            pages.append(page)
        return Drawing(tuple(pages))
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None


def _kind(text: str, style: str) -> tuple[str, str, list[str]]:
    names = (("busbar", "busbar"), ("bus", "busbar"), ("transformer", "transformer"),
             ("trafo", "transformer"), ("line", "line"), ("load", "load"),
             ("generator", "generator"), ("solar", "solar"), ("photovoltaic", "solar"),
             ("wind", "wind"), ("battery", "battery"), ("storage", "battery"),
             ("grid", "grid"), ("switch", "switch"))

    def matches(source: str) -> list[str]:
        found: list[str] = []
        for needle, kind in names:
            if needle in source and kind not in found:
                found.append(kind)
        return found

    found = matches(text.lower())
    if len(found) == 1:
        return found[0], "text", []
    if len(found) > 1:
        return "unknown", "ambiguous text", found
    found = matches(style.lower())
    if len(found) == 1:
        return found[0], "shape name", []
    if found:
        return "unknown", "ambiguous shape name", found
    return "unknown", "no recognized text or shape name", []


def _values(text: str, ident: str, place: str) -> list[dict[str, str]]:
    """Read numeric value followed by a known unit without converting it."""
    units = ("MVA", "kV", "MW", "MWh", "kW", "kWh", "MVAr", "kvar", "Mvar", "h", "min")
    out: list[dict[str, str]] = []
    i = 0
    while i < len(text) and len(out) < 32:
        start = i
        if text[i] in "+-":
            i += 1
        digit = False
        while i < len(text) and (text[i].isdigit() or text[i] in ".,"):
            digit = digit or text[i].isdigit()
            i += 1
        if not digit:
            i = start + 1
            continue
        first_end = i
        while i < len(text) and text[i] in " \t":
            i += 1
        count = text[start:first_end].strip()
        if text[i:i + 1] == "/":
            i += 1
            ratio_start = i
            while i < len(text) and (text[i].isdigit() or text[i] in ".,"):
                i += 1
            if i == ratio_start:
                i = start + 1
                continue
            value = f"{count}/{text[ratio_start:i]}"
        elif text[i:i + 1].lower() == "x":
            i += 1
            while i < len(text) and text[i] in " \t":
                i += 1
            number_start = i
            while i < len(text) and (text[i].isdigit() or text[i] in ".,"):
                i += 1
            if i == number_start:
                i = start + 1
                continue
            value = f"{count} x {text[number_start:i]}"
        else:
            value = count
        while i < len(text) and text[i] in " \t":
            i += 1
        unit = next((u for u in units if text[i:i + len(u)].lower() == u.lower()), None)
        if unit is None:
            i = max(i, start + 1)
            continue
        end = i + len(unit)
        if end < len(text) and text[end].isalpha():
            i = end
            continue
        quote = _clean(text[max(0, start - 24):min(len(text), end + 24)], MAX_TEXT_CHARS)
        lower_unit = unit.lower()
        quantity = ("voltage" if lower_unit == "kv" else
                    "duration" if lower_unit in {"h", "min"} else
                    "energy" if lower_unit in {"mwh", "kwh"} else "capacity")
        out.append({"unit": ident, "quantity": quantity, "value": value,
                    "unit_text": unit, "quote": quote, "place": place})
        i = end
    return out


def _place(page: str, shape: Shape | None, ident: str) -> str:
    name = shape.text if shape and shape.text else ident
    suffix = f" in '{shape.inside}'" if shape and shape.inside else ""
    return (f"Page {page}, box '{_clean(name, MAX_NAME_CHARS)}'{suffix}" if shape
            else f"Page {page}, line '{_clean(ident, MAX_NAME_CHARS)}'")


def _json_safe(result: dict[str, Any]) -> dict[str, Any]:
    # Bound the full public result by dropping the tail with a count, then enforce strict JSON.
    for key in ("units", "connections", "values", "open"):
        items = result[key]
        if len(items) > MAX_LIST:
            result[key] = items[:MAX_LIST]
            result["open"].append({"reason": f"{len(items) - MAX_LIST} {key} item(s) omitted by output limit"})
    try:
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8", "strict")
    except Exception:
        raise DiagramFileError(REFUSAL) from None
    if len(encoded) > MAX_OUTPUT_BYTES:
        raise DiagramFileError(REFUSAL)
    return result


def propose(drawing: Drawing, page: int = 0) -> dict[str, Any]:
    """Return conservative unit, connection and written-value suggestions."""
    try:
        if not isinstance(drawing, Drawing) or isinstance(page, bool) or not isinstance(page, int):
            raise DiagramFileError(REFUSAL)
        if page < 0 or page >= len(drawing.pages):
            raise DiagramFileError(REFUSAL)
        selected = drawing.pages[page]
        shapes = {shape.id: shape for shape in selected.shapes}
        result: dict[str, Any] = {"units": [], "connections": [], "values": [], "open": []}
        candidates: dict[str, str] = {}
        for shape in selected.shapes:
            place = _place(selected.name, shape, shape.id)
            if not shape.valid_geometry:
                result["open"].append({"id": shape.id, "place": place, "reason": "invalid geometry"})
                continue
            kind, why, options = _kind(shape.text, shape.style)
            item = {"id": shape.id, "name": shape.text or shape.id, "kind": kind,
                    "why": why, "place": place}
            if options:
                item["candidates"] = options
            result["units"].append(item)
            candidates[shape.id] = kind
            result["values"].extend(_values(shape.text, shape.id, place))
        line_ids = {line.id for line in selected.lines}
        resolved: dict[str, list[str]] = {}
        adjacency: dict[str, set[str]] = {line.id: set() for line in selected.lines}
        for line in selected.lines:
            line_place = _place(selected.name, None, line.id)
            result["values"].extend(_values(line.text, line.id, line_place))
            endpoints: list[str] = []
            for endpoint, point in ((line.source, line.source_point), (line.target, line.target_point)):
                if endpoint in shapes and shapes[endpoint].valid_geometry:
                    endpoints.append(endpoint)
                elif endpoint in line_ids:
                    endpoints.append("@" + endpoint)
                    adjacency[line.id].add(endpoint)
                    adjacency[endpoint].add(line.id)
                elif point is not None:
                    hits = [s.id for s in selected.shapes if s.valid_geometry and
                            s.x <= point[0] <= s.x + s.w and s.y <= point[1] <= s.y + s.h]
                    endpoints.append(hits[0] if len(hits) == 1 else "")
                else:
                    endpoints.append("")
            resolved[line.id] = endpoints
        seen: set[str] = set()
        for start in line_ids:
            if start in seen:
                continue
            stack, component = [start], []
            seen.add(start)
            while stack:
                current = stack.pop()
                component.append(current)
                for neighbour in adjacency[current]:
                    if neighbour not in seen:
                        seen.add(neighbour)
                        stack.append(neighbour)
            anchors = sorted({end for ident in component for end in resolved[ident]
                              if end and not end.startswith("@")})
            valid_component = all(all(end for end in resolved[ident]) for ident in component)
            place = _place(selected.name, None, start)
            if not valid_component or len(anchors) < 2:
                for ident in component:
                    result["open"].append({"id": ident, "place": _place(selected.name, None, ident),
                                           "reason": "loose, missing, or unresolved junction endpoint"})
                continue
            # The diagram's explicit line-to-line joints connect its endpoint units.
            line_refs = component[:64]
            omitted = 0
            for index, left in enumerate(anchors):
                for right in anchors[index + 1:]:
                    if len(result["connections"]) < MAX_LIST:
                        result["connections"].append({"from": left, "to": right,
                                                      "why": "draw.io endpoint IDs and line junction",
                                                      "place": place, "lines": line_refs})
                    else:
                        omitted += 1
            if len(component) > len(line_refs) or omitted:
                result["open"].append({"place": place,
                                       "reason": f"{len(component) - len(line_refs)} joined line IDs and {omitted} connection(s) omitted by output limit"})
        return _json_safe(result)
    except DiagramFileError:
        raise
    except Exception:
        raise DiagramFileError(REFUSAL) from None
