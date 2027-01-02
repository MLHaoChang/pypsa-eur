"""Read project-brief proposals and their literal source quotes. This service writes nothing."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from heapq import merge
from itertools import islice

from services.document_values import DECIMAL_MARKS, normal, numbers

MAX_LINES = 2_000
MAX_FINDS = 200
MAX_QUOTE = 300
MAX_DIGITS = 30


@dataclass(frozen=True)
class Field:
    id: str
    label: str
    unit: str | None
    words: tuple[str, ...]
    # The integer is a power of ten so conversion remains exact, even at the 30-digit limit.
    units: tuple[tuple[str, int], ...]


_SCALES = {
    "MW": (("MW", 0), ("GW", 3), ("kW", -3), ("W", -6)),
    "MVA": (("MVA", 0), ("GVA", 3), ("kVA", -3), ("VA", -6)),
    "MWh": (("MWh", 0), ("GWh", 3), ("kWh", -3), ("Wh", -6)),
    "kV": (("kV", 0), ("V", -3), ("MV", 3)),
    "Hz": (("Hz", 0),),
    "h": tuple(
        (unit, 0) for unit in "h hour hours h/year h/yr hours/year hours/yr h/a".split()
    ),
    "%": (("%", 0), ("percent", 0), ("per cent", 0)),
    "": (),
}
_CONNECTION = "connection capacity, grid capacity, connection rating"
_OUTAGE = (
    "allowed hours without supply, hours without supply, without supply, allowed outage, "
    "outage hours, hours of outage, unserved hours, hours without power"
)
# Field ID | label | unit | announcing phrases
_FIELD_ROWS = f"""\
load | Load | MW | peak load, load, demand, data centre, data center
critical_load | Critical load | MW | critical load, essential load
connection_voltage | Connection voltage | kV | connection voltage, grid voltage, voltage at the connection, voltage
connection_capacity_mw | Connection capacity (active power) | MW | {_CONNECTION}
connection_capacity_mva | Connection capacity (apparent power) | MVA | {_CONNECTION}
short_circuit_power | Short-circuit power | MVA | short-circuit power, short circuit power, short-circuit level, fault level
frequency | Frequency | Hz | grid frequency, frequency
battery_power | Battery power | MW | battery power, storage power, battery
battery_energy | Battery energy | MWh | battery energy, battery capacity, storage energy, battery
solar | Solar | MW | solar capacity, solar power, solar, photovoltaic, PV
outage_hours | Allowed hours without supply per year | h | {_OUTAGE}
availability | Availability | % | supply availability, availability, uptime
start_year | Start year |  | start year, commissioning year, starting year
"""


def _field(row):
    field_id, label, unit, words = map(str.strip, row.split("|"))
    return Field(field_id, label, unit or None, tuple(words.split(", ")), _SCALES[unit])


FIELDS = tuple(map(_field, _FIELD_ROWS.splitlines()))


@dataclass(frozen=True)
class Find:
    field: str | None
    value: Decimal | None
    unit: str | None
    normalized_value: Decimal | None
    normalized_unit: str | None
    line: int
    place: dict
    quote: str
    state: str
    fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class Brief:
    finds: tuple[Find, ...]
    not_found: tuple[str, ...]
    more: bool
    omitted: int
    omitted_lines: int


@dataclass(frozen=True)
class _Quantity:
    start: int
    end: int
    value: Decimal | None
    unit: str | None
    unit_end: int


# Keep digit and separator runs disjoint. The shared reader interprets
# decimal marks and grouping only after these lexical bounds are screened.
_CANDIDATE = re.compile(r"\d+(?:[.,．，]\d+|[^\S\r\n]+\d+)*")
_NUMBER_PART = re.compile(r"\S+")
_SENTENCE_END = re.compile(r"[.!?。！？．]+")
_CLOSING_TAGS = re.compile(r"(?:</[A-Za-z][A-Za-z0-9:-]*>)+")
_APPROX_DOT = re.compile(r"\bapprox\Z", re.I)
_UNIT = re.compile(
    r"\s*(per\s+cent\b|[%％]|[^\W\d_]\w*(?:\s*[/·⋅]\s*\w+)?(?:\^\d+)?)", re.I
)
_UNIT_BASE = re.compile(r"[^\W\d_]+")
_UNIT_SLASH = re.compile(r"\s*/\s*")
_VOLTAGE_ITEM_END = re.compile(r"\s*(?:,|[.!?]|$)")
_COMMA_GAP = re.compile(r"\s*,\s*")
_EXPONENT = re.compile(r"[eE][+\-−]?\d")
_RANGE_LINK = re.compile(
    r"\s*(?:[-\u2010-\u2015\u2212]|to|bis|\.{2,3}|\u2026)\s*[+\-−]?", re.I
)
_TOLERANCE_LINK = re.compile(r"\s*(?:±|\+/-|\+-)\s*")
_BOUND = re.compile(
    r"\b(up\s+to|no\s+more\s+than|at\s+least|less\s+than|more\s+than|at\s+most)"
    r"\s*:?\s*(?:(?:about|approx\.?|approximately|around|[~≈])\s*)?\+?$",
    re.I,
)
_ABOUT = re.compile(
    r"(?:\b(?:about|approx\.?|approximately|around)\b\.?|[~≈])\s*\+?$", re.I
)
_NO = re.compile(r"\b(?:no|without)\s+$", re.I)
_LONG_SPACE = re.compile(r"\s{4}")

# Recognize commonly confused written units even if no field accepts them.
_UNIT_SCALES = {field: dict(field.units) for field in FIELDS}
_UNIT_KEYS = frozenset(unit.lower() for field in FIELDS for unit, _ in field.units)
_RECOGNIZED_UNITS = _UNIT_KEYS | set("wth kwth mwth kwp mwp kvac kvdc a ka ma".split())
_WORD_UNITS = {"hour", "hours", "percent", "per cent", "hours/year", "hours/yr"}


def _announcers():
    aliases = {}
    for field in FIELDS:
        for word in field.words:
            aliases.setdefault(word, []).append(field)
    words = tuple(sorted(aliases, key=len, reverse=True))
    # Capture IDs identify aliases through the regex's Unicode caseless rules.
    groups = [r"\s+".join(map(re.escape, word.split())) for word in words]
    pattern = "|".join(f"({group})" for group in groups)
    return (
        re.compile(rf"\s+|(?<!\w)(?:{pattern})(?!\w)", re.I),
        words,
        {alias: tuple(fields) for alias, fields in aliases.items()},
    )


_ANNOUNCERS, _ANNOUNCING_WORDS, _ALIASES = _announcers()
_VOLTAGE = next(field for field in FIELDS if field.id == "connection_voltage")
_BATTERY_FIELDS = {"battery_power", "battery_energy"}


def _sentences(line: str):
    start = 0
    for match in _SENTENCE_END.finditer(line):
        at, end = match.span()
        mark = match[0]
        if mark in ("..", "..."):
            continue
        if mark in (".", "．") and 0 < at < len(line) - 1:
            if line[at - 1].isdecimal() and line[end].isdecimal():
                continue
        if mark == "." and _APPROX_DOT.search(line[max(start, at - 7) : at]):
            continue
        closing = _CLOSING_TAGS.match(line, end)
        if closing:
            end = closing.end()
        yield line[start:end].strip()
        start = end
    if start < len(line):
        yield line[start:].strip()


def _quantities(sentence: str, mark: str | None):
    for match in _CANDIDATE.finditer(sentence):
        start, end = match.span()
        if _EXPONENT.match(sentence, end):
            continue
        before = sentence[start - 1] if start else ""
        if before and (before.isalnum() or before == "_"):
            continue
        signed = before in ("-", "−")
        exponent_tail = start > 2 and _EXPONENT.fullmatch(
            sentence, start - 2, start + 1
        )
        if signed and exponent_tail and sentence[start - 3].isdecimal():
            continue
        token = _screen_number(sentence, start, end)
        if token is None:
            continue
        parsed = numbers(token, mark)
        exact = len(parsed) == 1 and parsed[0]["text"] == token
        value = parsed[0]["value"] if exact else None
        if value is not None and not value.is_finite():
            continue
        if signed and value is not None:
            value = value.copy_negate()
        unit_match = _UNIT.match(sentence, end)
        unit = None
        if unit_match and unit_match.end(1) - unit_match.start(1) <= 64:
            written = unit_match[1]
            key = _key(written).lower()
            base = _UNIT_BASE.match(key)
            if key in _RECOGNIZED_UNITS or (base and base[0] in _RECOGNIZED_UNITS):
                unit = written
        yield _Quantity(start, end, value, unit, unit_match.end() if unit else end)


def _screen_number(sentence: str, start: int, end: int) -> str | None:
    # A long whitespace run can still group digits. Do not materialize it.
    parts, size = [], 0
    for part in _NUMBER_PART.finditer(sentence, start, end):
        size += part.end() - part.start()
        if size > 2 * MAX_DIGITS:
            return None
        parts.append(part[0])
    token = normal(" ".join(parts))
    digits = sum(character.isdecimal() for character in token)
    return token if digits <= MAX_DIGITS else None


def _linked(sentence: str, mark: str | None):
    """Pair adjacent endpoints before assigning fields; the written unit stays literal."""
    quantities = _quantities(sentence, mark)
    previous = next(quantities, None)
    if previous is None:
        return
    before = None
    for current in quantities:
        left, right = previous.unit_end, current.start
        between = None
        if _RANGE_LINK.fullmatch(sentence, left, right):
            between = "range"
            # An adjacent hyphen is punctuation in a range. A separate sign stays.
            if current.value is not None and sentence[right - 1] in "-−":
                if sentence[left:right].rstrip() in ("-", "−"):
                    current = replace(current, value=current.value.copy_abs())
        elif _TOLERANCE_LINK.fullmatch(sentence, left, right):
            between = "read_it"
        yield previous, before, (between, current) if between else None
        before = (between, previous) if between else None
        previous = current
    yield previous, before, None


def _quote(sentence: str, start: int, end: int) -> str:
    if len(sentence) <= MAX_QUOTE:
        return sentence
    midpoint = start + min(end - start, MAX_QUOTE // 2) // 2
    left = max(0, min(midpoint - MAX_QUOTE // 2, len(sentence) - MAX_QUOTE))
    return sentence[left : left + MAX_QUOTE]


def _context_before(sentence: str, end: int) -> str:
    width = 48
    tail = sentence[max(0, end - width) : end]
    if end <= width or not _LONG_SPACE.search(tail):
        return tail

    # Preserve nearby qualifier words across long runs of whitespace.
    context = []
    while end and len(context) < width:
        end -= 1
        character = sentence[end]
        if character.isspace():
            while end and sentence[end - 1].isspace():
                end -= 1
            character = " "
        context.append(character)
    return "".join(reversed(context))


def _key(unit):
    if unit is None:
        return None
    key = _UNIT_SLASH.sub("/", normal(unit))
    return key.lower() if key.lower() in _WORD_UNITS else key


def _choose(nearby: list[tuple[Field, ...]], unit: str | None):
    if len(nearby) == 1 and len(nearby[0]) > 1 and unit is not None:
        # These fields deliberately share one phrase ("battery", "connection
        # capacity"). Only its dimension can distinguish the two meanings.
        matching = tuple(field for field in nearby[0] if unit in _UNIT_SCALES[field])
        if matching:
            return matching
    return tuple(dict.fromkeys(field for group in nearby for field in group))


def _find(place, quote, state, field, value=None, unit=None, scaled=None, fields=()):
    field_id, target = (field.id, field.unit) if field else (None, None)
    line = place["line"]
    return Find(
        field_id, value, unit, scaled, target, line, place, quote, state, fields
    )


def _qualified_value(field, value, key, state, prefix):
    units = _UNIT_SCALES[field]
    bound = _BOUND.search(prefix)
    wording = normal(bound[1]).lower() if bound else None
    annual_limit = field.id == "outage_hours" and wording == "at most"
    if state == "read_it" or (bound and not annual_limit):
        return "read_it", None
    if value is None:
        return "unclear_number", None
    if value < 0 or (key is not None and key not in units):
        return "read_it", None
    if key is None and field.unit is not None:
        return ("range" if state == "range" else "no_unit"), None
    sign, digits, exponent = value.as_tuple()
    normalized = Decimal((sign, digits, exponent + units.get(key, 0)))
    if field.id == "frequency" and normalized not in (50, 60):
        return "read_it", None
    if field.id == "start_year":
        integral = normalized == normalized.to_integral_value()
        if not integral or not 1000 <= normalized <= 9999:
            return "read_it", None
    if state == "found" and _ABOUT.search(prefix):
        state = "about"
    return state, normalized


def _quantity_find(quantity, before, after, nearby, sentence, place) -> Find:
    state = (before or after or ("found",))[0]
    preceding_unit = before and before[1].unit
    following_unit = after and after[1].unit
    key = _key(quantity.unit or preceding_unit or following_unit)
    fields = _choose(nearby, key)
    value, unit = quantity.value, quantity.unit
    quote = _quote(sentence, quantity.start, quantity.end)
    if len(fields) != 1:
        field_ids = tuple(field.id for field in fields)
        return _find(place, quote, "unclear_field", None, value, unit, fields=field_ids)
    field = fields[0]
    prefix = _context_before(sentence, quantity.start)
    state, normalized = _qualified_value(field, value, key, state, prefix)
    return _find(place, quote, state, field, value, unit, normalized)


def _in_sentence(sentence, place, mentioned, mark):
    announcements = [
        (match.start(), match.end(), _ANNOUNCING_WORDS[match.lastindex - 1])
        for match in _ANNOUNCERS.finditer(sentence)
        if match.lastindex is not None
    ]
    if not announcements:
        return
    negated = set()
    for start, _, alias in announcements:
        alternatives = _ALIASES[alias]
        if len(alternatives) == 1:
            mentioned.add(alternatives[0].id)
        battery = any(field.id in _BATTERY_FIELDS for field in alternatives)
        if battery and _NO.search(_context_before(sentence, start)):
            negated.add(start)
    negative_finds = (
        (start, _find(place, _quote(sentence, start, end), "read_it", field))
        for start, end, alias in announcements
        if start in negated
        for field in _ALIASES[alias]
    )

    def finds():
        right = 0
        total, absent = len(announcements), len(sentence) + 1
        last_load_end = None
        for quantity, before, after in _linked(sentence, mark):
            position = quantity.start
            while right < total and announcements[right][0] < position:
                right += 1
            previous = announcements[right - 1] if right else None
            following = announcements[right] if right < total else None
            left = max(0, position - previous[1]) if previous else absent
            right_gap = max(0, following[0] - quantity.end) if following else absent
            nearest = []
            if previous and left <= right_gap:
                nearest.append(previous)
            if following and right_gap <= left:
                nearest.append(following)
            if len(nearest) == 1 and nearest[0][0] in negated:
                last_load_end = None
                continue
            nearby = [_ALIASES[announcement[2]] for announcement in nearest]
            # "Data centre, 60 MW, 110 kV" can name voltage without a keyword.
            data_centre = previous and previous[2] in ("data centre", "data center")
            if data_centre and nearest == [previous] and last_load_end is not None:
                comma = _COMMA_GAP.fullmatch(sentence, last_load_end, position)
                end = _VOLTAGE_ITEM_END.match(sentence, quantity.unit_end)
                if comma and end and _key(quantity.unit) == "kV":
                    nearby = [(_VOLTAGE,)]
            find = _quantity_find(quantity, before, after, nearby, sentence, place)
            stated_load = find.field == "load" and find.normalized_value is not None
            last_load_end = quantity.unit_end if stated_load else None
            yield quantity.start, find

    yield from merge(negative_finds, finds(), key=lambda item: item[0])


def read(
    lines: Iterable[tuple[int, str] | Mapping] | Mapping,
    fields: Iterable[Field] = FIELDS,
    decimal_mark: str | None = None,
) -> Brief:
    """Read (line, text) pairs or upload_text's numbered rows, optionally wrapped in its result.

    Rows are separate evidence boundaries. Omitted counts skipped finds in inspected
    rows; omitted_lines counts uninspected rows, including upload pagination.
    """
    if decimal_mark is not None and decimal_mark not in DECIMAL_MARKS:
        raise ValueError("decimal_mark must be '.' or ','")
    requested = tuple(fields)
    selected = tuple(field for field in FIELDS if field in requested)
    selected_ids = {field.id for field in selected}
    rows = lines
    omitted_lines = 0
    if isinstance(lines, Mapping):
        rows = lines["lines"]
        if lines.get("cut"):
            omitted_lines = lines["omitted"]
    kept = []
    mentioned = set()
    proposal_values: dict[str, Decimal] = {}
    conflicts = set()
    omitted = 0
    rows = iter(rows)
    for row in islice(rows, MAX_LINES):
        if isinstance(row, Mapping):
            number, text = row["n"], row["text"]
            place = {"line": number, "where": row.get("where", f"line {number}")}
            if "part" in row:
                place["part"] = row["part"]
        else:
            number, text = row
            place = {"line": number, "where": f"line {number}"}
        for sentence in _sentences(text) if selected else ():
            for _, find in _in_sentence(sentence, place, mentioned, decimal_mark):
                mentioned.update(find.fields if find.field is None else (find.field,))
                if find.field not in selected_ids and selected_ids.isdisjoint(
                    find.fields
                ):
                    continue
                if find.state == "found":
                    first = proposal_values.setdefault(
                        find.field, find.normalized_value
                    )
                    if first != find.normalized_value:
                        conflicts.add(find.field)
                if len(kept) < MAX_FINDS:
                    kept.append(find)
                else:
                    omitted += 1
    finds = tuple(
        replace(find, state="two_values")
        if find.state == "found" and find.field in conflicts
        else find
        for find in kept
    )
    missing = tuple(field.id for field in selected if field.id not in mentioned)
    omitted_lines += sum(1 for _ in rows)
    return Brief(finds, missing, bool(omitted or omitted_lines), omitted, omitted_lines)
