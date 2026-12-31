"""Read uploaded notes as data only. The caller must fence any model-facing text.

Word uses a streaming parser instead of opening the package as a template.
It reads only main-body paragraphs and table rows. No external references.
"""

from __future__ import annotations

import codecs
import re
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

READS = ((".txt", "plain text"), (".docx", "Word paragraphs and table rows"))
READS_SENTENCE = (
    "This reader accepts "
    + " and ".join(f"{description} ({ending})" for ending, description in READS)
    + "."
)

_MESSAGES = {
    "empty": "The file contains no readable lines.",
    "not_text": "The file could not be read as plain text.",
    "unknown_ending": READS_SENTENCE,
    "damaged_word": "The Word document could not be read.",
    "unsafe_word": "The Word document contains an unsafe declaration or encoding.",
    "too_large": "The document exceeds the safe reading limits.",
    "invalid_input": "Check the filename, search text and reading range.",
}
_MAX_BYTES = 25 * 1024 * 1024
_MAX_UNPACKED = 100 * 1024 * 1024
_MAX_LINES = 250_000
_MAX_PARTS = 2_000_000
_MAX_LINE_CHARS = 2_000_000
# Even escaped as surrogate pairs (12 bytes each), plus 2,000 line records,
# a page fits under one million bytes. Search returns at most 100 x 600.
_PAGE_CHARS = 60_000
_PAGE_ROWS = 2_000
_MAIN = "word/document.xml"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_SPACE = re.compile(r"\s+")


class UploadTextError(ValueError):
    """One safe sentence for the caller, independent of parser diagnostics."""

    def __init__(self, kind: str):
        self.kind = kind
        super().__init__(_MESSAGES[kind])


def _limit(exceeded):
    if exceeded:
        raise UploadTextError("too_large")


def _plain(blob, notes):
    if blob.startswith((b"\xff\xfe", b"\xfe\xff")):
        return blob.decode("utf-16"), "utf-16"
    if b"\x00" in blob:
        raise UploadTextError("not_text")
    try:
        return blob.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        notes.append("Windows-1252 encoding was assumed.")
        return blob.decode("cp1252"), "windows-1252"


def _lines(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    _limit(text.count("\n") + (not text.endswith("\n")) > _MAX_LINES)
    if text:
        for line in text.removesuffix("\n").split("\n"):
            yield line, None


def _check_archive(archive):
    members = archive.infolist()
    _limit(sum(part.file_size for part in members) > _MAX_UNPACKED)
    seen = set()
    for part in members:
        _limit(part.file_size > 100 * part.compress_size)
        if part.filename == _MAIN:
            # Also bound parser buffers for a single huge XML attribute or text node.
            _limit(part.file_size > _MAX_BYTES)
        if part.filename in seen or part.compress_type not in (
            ZIP_STORED,
            ZIP_DEFLATED,
        ):
            raise UploadTextError("damaged_word")
        seen.add(part.filename)
    # Scan every member before parsing anything, even one with an arbitrary
    # name. Do not load its tree, resolve a relationship or run a field.
    for part in members:
        tail = b""
        pending = b""
        decoder = None
        with archive.open(part) as stream:
            while block := stream.read(262144):
                if not tail:
                    _check_encoding(block[:65536])
                    if part.filename.endswith(
                        (".xml", ".rels")
                    ) or block.lstrip().startswith(b"<"):
                        decoder = codecs.getincrementaldecoder("utf-8")()
                if decoder:
                    _check_utf8(decoder, block)
                if b"<" in block or b"<" in tail:
                    data = tail + block
                    if b"<!" in data:
                        lower = data.lower()
                        if b"<!doctype" in lower or b"<!entity" in lower:
                            raise UploadTextError("unsafe_word")
                tail = block[-16:]
                if part.filename == _MAIN:
                    pending = _check_tags(pending + block)
        if decoder:
            _check_utf8(decoder, b"")
    return seen


def _check_utf8(decoder, block):
    if b"\x00" in block:
        raise UploadTextError("unsafe_word")
    try:
        decoder.decode(block, final=not block)
    except UnicodeDecodeError:
        raise UploadTextError("unsafe_word") from None


def _check_tags(data):
    # ElementTree materialises the entire opening tag before the start event.
    # Check each one first, carrying any incomplete tag into the next chunk.
    sections = data.split(b"<")
    for i, section in enumerate(sections[1:], 1):
        quote = None
        for token in re.finditer(rb"""["'>]""", section):
            if quote:
                if token[0] == quote:
                    quote = None
            elif token[0] == b">":
                _limit(
                    token.start() > 16384 or section.count(b"=", 0, token.start()) > 256
                )
                break
            else:
                quote = token[0]
        else:
            _limit(len(section) > 16384)
            if i == len(sections) - 1:
                return b"<" + section
    return b""


def _check_encoding(data):
    if data.startswith(
        (
            b"\xff\xfe",
            b"\xfe\xff",
            b"\x00<",
            b"\x00\x00\x00<",
            b"\x00\x00\xfe\xff",
            b"<\x00",
            b"\x4c\x6f\xa7\x94",
        )
    ):
        raise UploadTextError("unsafe_word")
    data = data.removeprefix(b"\xef\xbb\xbf").lstrip().lower()
    if not data:
        raise UploadTextError("unsafe_word")
    if data.startswith(b"<?xml"):
        declaration, end, _ = data.partition(b"?>")
        if not end:
            raise UploadTextError("unsafe_word")
        if b"encoding" in declaration:
            encoding = (
                declaration.partition(b"encoding")[2]
                .lstrip()
                .removeprefix(b"=")
                .lstrip()
            )
            if not encoding.startswith((b'"utf-8"', b"'utf-8'", b'"utf8"', b"'utf8'")):
                raise UploadTextError("unsafe_word")


def _word(blob, notes):
    from defusedxml.ElementTree import iterparse

    # Bound the central directory before ZipFile materialises its entries.
    _limit(blob.count(b"PK\x01\x02") > 4096)
    with ZipFile(BytesIO(blob)) as archive:
        members = _check_archive(archive)
        notes.add("Text hidden by styles may be included because styles are not read.")
        if "word/footnotes.xml" in members:
            notes.add("Footnotes are not read.")
        with archive.open(_MAIN) as stream:
            events = iterparse(stream, events=("start", "end"), forbid_dtd=True)
            yield from _body(events, notes)


def _body(events, notes):
    stack = []
    parts = []
    elements = chars = paragraphs = tables = row = fields = skip = 0
    body = False
    path = []  # Logical ancestry without transparent Word content controls.
    where = None
    for event, node in events:
        tag = node.tag
        if event == "start":
            stack.append(node)
            elements += 1
            _limit(len(stack) > 128 or elements > 1_000_000)
            if tag in (_W + "sdt", _W + "sdtContent"):
                continue
            path.append(tag)
            depth = len(path)
            if depth == 1 and tag != _W + "document":
                raise UploadTextError("damaged_word")
            if tag == _W + "txbxContent":
                notes.add("Text boxes are not read.")
            if tag == _W + "footnoteReference":
                notes.add("Footnotes are not read.")
            if skip:
                continue
            if depth == 2 and tag == _W + "body":
                body = True
            elif depth == 2 or tag in (
                _W + "txbxContent",
                _W + "del",
                _W + "fldSimple",
                _W + "object",
                _W + "moveFrom",
                _W + "comment",
                "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback",
            ):
                skip = depth
                notes.add("Some Word content was omitted.")
            elif tag in (_W + "vanish", _W + "webHidden", _W + "specVanish"):
                if node.get(_W + "val") in ("0", "false", "off"):
                    continue
                # A run's properties precede the run's text.
                skip = next(
                    (i for i in range(depth, 0, -1) if path[i - 1] == _W + "r"),
                    depth,
                )
                notes.add("Hidden text was omitted.")
            elif tag == _W + "fldChar":
                kind = node.get(_W + "fldCharType")
                fields = max(0, fields + (kind == "begin") - (kind == "end"))
                notes.add("Fields were omitted.")
            elif depth == 3 and tag == _W + "p":
                paragraphs += 1
                where = f"paragraph {paragraphs}"
            elif depth == 3 and tag == _W + "tbl":
                tables += 1
                row = 0
            elif depth == 4 and tag == _W + "tr" and path[-2] == _W + "tbl":
                row += 1
                where = f"table {tables}, row {row}"
            continue

        stack.pop()
        if tag in (_W + "sdt", _W + "sdtContent"):
            depth = -1
        else:
            depth = len(path)
            path.pop()
        if not skip and where:
            if tag == _W + "t" and not fields:
                parts.append(node.text or "")
                chars += len(node.text or "")
                _limit(chars > _MAX_LINE_CHARS)
            elif tag in (_W + "br", _W + "cr", _W + "tab") and not fields:
                parts.append("\t" if tag == _W + "tab" else "\n")
            elif tag == _W + "p" and depth > 4:
                parts.append("\n")
            elif tag == _W + "tc" and depth == 5:
                if parts and parts[-1] == "\n":
                    parts.pop()
                parts.append("\t")
            elif (depth == 3 and tag == _W + "p") or (depth == 4 and tag == _W + "tr"):
                if depth == 4 and parts and parts[-1] == "\t":
                    parts.pop()
                yield "".join(parts), where
                chars = 0
                parts.clear()
                where = None
        if skip == depth:
            skip = 0
        node.clear()
        if stack:
            stack[-1].remove(node)
    if not body:
        raise UploadTextError("damaged_word")


def _positive(*values):
    if not all(type(v) is int and 1 <= v <= 2**31 - 1 for v in values):
        raise UploadTextError("invalid_input")


def _normalize(text):
    return _SPACE.sub(" ", text.casefold()).strip()


def _read(blob, filename, start, part, budget, wanted=None, hits=0):
    if type(blob) is not bytes or type(filename) is not str or len(filename) > 200:
        raise UploadTextError("invalid_input")
    try:
        filename.encode()
    except UnicodeError:
        raise UploadTextError("invalid_input") from None
    word = filename.lower().endswith(".docx")
    if not word and not filename.lower().endswith(".txt"):
        raise UploadTextError("unknown_ending")
    if not blob:
        raise UploadTextError("empty")
    _limit(len(blob) > _MAX_BYTES)
    notes = []
    word_notes = set()
    check_controls = word
    try:
        if word:
            rows, encoding = _word(blob, word_notes), "utf-8"
        else:
            text, encoding = _plain(blob, notes)
            rows = _lines(text)
            check_controls = _CONTROLS.search(text) is not None
        result = _collect(
            rows, start, part, budget, wanted, hits, notes, check_controls
        )
    except UploadTextError:
        raise
    except Exception:  # noqa: BLE001 - archive and decoder errors contain input data
        raise UploadTextError("damaged_word" if word else "not_text") from None
    return dict(
        result,
        format="word" if word else "text",
        encoding=encoding,
        notes=notes + sorted(word_notes),
    )


def _collect(rows, start, part, budget, wanted, hits, notes, check_controls):
    lines = []
    n = controls = total = omitted = used = 0
    cursor = None
    for n, (text, where) in enumerate(rows, 1):
        if n > _MAX_LINES or len(text) > _MAX_LINE_CHARS:
            raise UploadTextError("too_large")
        if check_controls:
            text, count = _CONTROLS.subn("�", text)
            controls += count
        if wanted is not None:
            if wanted in _normalize(text):
                if len(lines) < hits:
                    lines.append(dict(n=n, where=where or f"line {n}", text=text[:600]))
                    if len(text) > 600:
                        lines[-1]["omitted_chars"] = len(text) - 600
                else:
                    omitted += 1
            continue
        parts = 1 if len(text) <= budget else (len(text) + budget - 1) // budget
        total += parts
        if total > _MAX_PARTS:
            raise UploadTextError("too_large")
        if n < start:
            continue
        if cursor:
            omitted += parts
            continue
        first = part if n == start else 1
        if first > parts:
            raise UploadTextError("invalid_input")
        for index in range(first, parts + 1):
            piece = text[(index - 1) * budget : index * budget]
            if used + len(piece) > budget or len(lines) >= _PAGE_ROWS:
                cursor = (n, index)
                omitted += parts - index + 1
                break
            line = dict(n=n, text=piece, where=where or f"line {n}")
            if parts > 1:
                line["part"] = index
            lines.append(line)
            used += len(piece)
    if n == 0:
        raise UploadTextError("empty")
    if controls:
        notes.append(f"{controls} control characters replaced.")
    if wanted is not None:
        return dict(hits=lines, total_lines=n, omitted=omitted)
    if not lines:
        raise UploadTextError("invalid_input")
    if total > n:
        notes.append("Long lines are split into numbered parts.")
    next_line, next_part = cursor or (None, None)
    return dict(
        total_lines=n,
        first_line=start,
        last_line=lines[-1]["n"],
        lines=lines,
        cut=bool(cursor),
        next_line=next_line,
        next_part=next_part,
        omitted=omitted,
    )


def read_text(
    blob: bytes,
    filename: str,
    *,
    start_line: int = 1,
    start_part: int = 1,
    max_chars: int = 12_000,
) -> dict:
    """Continue with next_line and next_part as start_line and start_part, keeping max_chars."""
    _positive(start_line, start_part, max_chars)
    return _read(blob, filename, start_line, start_part, min(max_chars, _PAGE_CHARS))


def find(blob: bytes, filename: str, wanted: str, *, max_hits: int = 20) -> dict:
    """Search whole lines for a phrase. Return numbered previews and an omitted count."""
    _positive(max_hits)
    if type(wanted) is not str or len(wanted) > 600 or not wanted.strip():
        raise UploadTextError("invalid_input")
    try:
        wanted.encode()
    except UnicodeError:
        raise UploadTextError("invalid_input") from None
    return _read(blob, filename, 1, 1, 1, _normalize(wanted), min(max_hits, 100))
