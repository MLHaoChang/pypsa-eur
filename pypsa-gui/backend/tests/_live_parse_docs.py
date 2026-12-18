"""Fixture documents for the L4 parser tests, built in memory (no bomb is committed)."""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from html import escape

from services.library.live_parse import TariffProfile

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def profile(**over) -> TariffProfile:
    base = dict(
        tariff_id="de-netz-2027",
        name="Netz 2027",
        operator="Netz GmbH",
        jurisdiction="DE",
        timezone="Europe/Berlin",
        currency="EUR",
        valid_from="2027-01-01",
        decimal=",",
        price_basis={"vat_included": False, "levies_included": False},
        rules=[
            {"label": "Arbeitspreis", "item_id": "energy", "kind": "energy"},
            {"label": "Leistungspreis", "item_id": "demand", "kind": "demand"},
        ],
    )
    base.update(over)
    return TariffProfile.model_validate(base)


def html(rows: list[list[str]], extra: str = "") -> bytes:
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in rows
    )
    return f"<html><body>{extra}<table>{body}</table></body></html>".encode()


def xlsx(
    rows: list[list[object]],
    *,
    sheet_xml: bytes | None = None,
    shared_xml: bytes | None = None,
    extra: dict[str, bytes] | None = None,
) -> bytes:
    """A minimal workbook, one sheet "Preise". Strings go to sharedStrings, numbers
    are number cells."""
    strings: list[str] = []
    xml_rows = []
    for r_no, row in enumerate(rows, start=1):
        cells = []
        for c_no, v in enumerate(row):
            ref = f"{chr(65 + c_no)}{r_no}"
            if isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                strings.append(str(v))
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
        xml_rows.append(f'<row r="{r_no}">{"".join(cells)}</row>')
    sheet = (
        sheet_xml
        or (
            f'<worksheet xmlns="{_MAIN}"><sheetData>{"".join(xml_rows)}'
            f"</sheetData></worksheet>"
        ).encode()
    )
    shared = (
        shared_xml
        or (
            f'<sst xmlns="{_MAIN}">'
            + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings)
            + "</sst>"
        ).encode()
    )
    members = {
        "[Content_Types].xml": b"<Types/>",
        "xl/workbook.xml": (
            f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets>'
            f'<sheet name="Preise" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ).encode(),
        "xl/_rels/workbook.xml.rels": (
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'
        ),
        "xl/worksheets/sheet1.xml": sheet,
        "xl/sharedStrings.xml": shared,
        **(extra or {}),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def lie_about_size(doc: bytes, member: str, size: int) -> bytes:
    """`doc` with `member`'s declared uncompressed size set to `size` in both the
    local and the central header (the data is unchanged)."""
    out = bytearray(doc)
    name = member.encode()
    for sig, size_at, name_at in ((b"PK\x03\x04", 22, 30), (b"PK\x01\x02", 24, 46)):
        pos = out.find(sig)
        while pos != -1:
            if out[pos + name_at : pos + name_at + len(name)] == name:
                out[pos + size_at : pos + size_at + 4] = struct.pack("<I", size)
            pos = out.find(sig, pos + 4)
    return bytes(out)


def pdf(lines: list[str] = (), stream: bytes | None = None) -> bytes:
    """A one-page PDF showing `lines`, or with `stream` as its Flate content stream."""
    if stream is None:
        text = " ".join(f"({ln}) Tj T*" for ln in lines)
        stream, filt = f"BT /F1 10 Tf 12 TL 40 800 Td {text} ET".encode("latin-1"), b""
    else:
        filt = b"/Filter /FlateDecode "
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< "
        + filt
        + b"/Length %d >>\nstream\n" % len(stream)
        + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offsets:
        out += b"%010d 00000 n \n" % o
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1,
        xref,
    )
    return bytes(out)


def pdf_flate_bomb(megabytes: int) -> bytes:
    """A PDF whose one content stream inflates to `megabytes` MB of zeros."""
    comp = zlib.compressobj(9)
    chunk = b"\0" * (1 << 20)
    stream = b"".join(comp.compress(chunk) for _ in range(megabytes)) + comp.flush()
    return pdf(stream=stream)
