"""Read project-brief proposals and their literal source quotes. This service writes nothing."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from heapq import merge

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


_MW = (("MW", 0), ("GW", 3), ("kW", -3), ("W", -6))
_MVA = (("MVA", 0), ("GVA", 3), ("kVA", -3), ("VA", -6))
_MWH = (("MWh", 0), ("GWh", 3), ("kWh", -3), ("Wh", -6))
_KV = (("kV", 0), ("V", -3), ("MV", 3))
_CONNECTION = ("connection capacity", "grid capacity", "connection rating")
_HOURS = (
    ("h", 0), ("hour", 0), ("hours", 0), ("h/year", 0), ("h/yr", 0),
    ("hours/year", 0), ("hours/yr", 0), ("h/a", 0),
)
FIELDS = (
    Field("load", "Load", "MW", ("peak load", "load", "demand", "data centre", "data center"), _MW),
    Field("critical_load", "Critical load", "MW", ("critical load", "essential load"), _MW),
    Field("connection_voltage", "Connection voltage", "kV",
          ("connection voltage", "grid voltage", "voltage at the connection", "voltage"), _KV),
    Field("connection_capacity_mw", "Connection capacity (active power)", "MW", _CONNECTION, _MW),
    Field("connection_capacity_mva", "Connection capacity (apparent power)", "MVA", _CONNECTION, _MVA),
    Field("short_circuit_power", "Short-circuit power", "MVA",
          ("short-circuit power", "short circuit power", "short-circuit level", "fault level"), _MVA),
    Field("frequency", "Frequency", "Hz", ("grid frequency", "frequency"), (("Hz", 0),)),
    Field("battery_power", "Battery power", "MW", ("battery power", "storage power", "battery"), _MW),
    Field("battery_energy", "Battery energy", "MWh",
          ("battery energy", "battery capacity", "storage energy", "battery"), _MWH),
    Field("solar", "Solar", "MW", ("solar capacity", "solar power", "solar", "photovoltaic", "PV"), _MW),
    Field("outage_hours", "Allowed hours without supply per year", "h",
          ("allowed hours without supply", "hours without supply", "without supply", "allowed outage",
           "outage hours", "hours of outage", "unserved hours", "hours without power"), _HOURS),
    Field("availability", "Availability", "%",
          ("supply availability", "availability", "uptime"), (("%", 0), ("percent", 0), ("per cent", 0))),
    Field("start_year", "Start year", None, ("start year", "commissioning year", "starting year"), ()),
)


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


# These are lexical boundaries only. Decimal marks, grouping, and conversion to
# Decimal are interpreted by document_values.numbers on each short candidate.
# Separator and digit runs consume disjoint characters and the pattern has no
# trailing assertion that could cause backtracking through their combinations.
_CANDIDATE = re.compile(r"\d+(?:[.,．，]\d+|[^\S\r\n]+\d+)*")
_NUMBER_PART = re.compile(r"\S+")
_SENTENCE_END = re.compile(r"[.!?。！？．]+")
_CLOSING_TAGS = re.compile(r"(?:</[A-Za-z][A-Za-z0-9:-]*>)+")
_APPROX_DOT = re.compile(r"\bapprox\Z", re.IGNORECASE)
_UNIT = re.compile(r"\s*(per\s+cent\b|[%％]|[^\W\d_]\w*(?:\s*[/·⋅]\s*\w+)?(?:\^\d+)?)", re.IGNORECASE)
_UNIT_BASE = re.compile(r"[^\W\d_]+")
_UNIT_SLASH = re.compile(r"\s*/\s*")
_VOLTAGE_ITEM_END = re.compile(r"\s*(?:,|[.!?]|$)")
_COMMA_GAP = re.compile(r"\s*,\s*")
_EXPONENT = re.compile(r"[eE][+\-−]?\d")
_RANGE_LINK = re.compile(r"\s*(?:[-\u2010-\u2015\u2212]|to|bis|\.{2,3}|\u2026)\s*[+\-−]?", re.IGNORECASE)
_TOLERANCE_LINK = re.compile(r"\s*(?:±|\+/-|\+-)\s*")
_BOUND = re.compile(
    r"\b(up\s+to|no\s+more\s+than|at\s+least|less\s+than|more\s+than|at\s+most)"
    r"\s*:?\s*(?:(?:about|approx\.?|approximately|around|[~≈])\s*)?\+?$", re.IGNORECASE,
)
_ABOUT = re.compile(r"(?:\b(?:about|approx\.?|approximately|around)\b\.?|[~≈])\s*\+?$", re.IGNORECASE)
_NO = re.compile(r"\b(?:no|without)\s+$", re.IGNORECASE)
_LONG_SPACE = re.compile(r"\s{4}")

# Recognize commonly confused written units even if no field accepts them.
_UNIT_SCALES = {field: dict(field.units) for field in FIELDS}
_UNIT_KEYS = frozenset(unit.lower() for field in FIELDS for unit, _ in field.units)
_RECOGNIZED_UNITS = _UNIT_KEYS | {"wth", "kwth", "mwth", "kwp", "mwp", "kvac", "kvdc", "a", "ka", "ma"}
_WORD_UNITS = {"hour", "hours", "percent", "per cent", "hours/year", "hours/yr"}


def _announcers():
    aliases = {}
    for field in FIELDS:
        for word in field.words:
            aliases.setdefault(word, []).append(field)
    words = tuple(sorted(aliases, key=len, reverse=True))
    # The matching capture identifies its alias without recopying or case-folding
    # the matched text. This also uses exactly the regex's Unicode caseless rules.
    groups = [r"\s+".join(map(re.escape, word.split())) for word in words]
    pattern = "|".join(f"({group})" for group in groups)
    return (
        re.compile(rf"\s+|(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE),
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
        between_digits = at > 0 and end < len(line) and line[at - 1].isdecimal() and line[end].isdecimal()
        if between_digits and match[0] in (".", "．", "..", "..."):
            continue
        if match[0] in ("..", "..."):
            continue
        if match[0] == "." and _APPROX_DOT.search(line[max(start, at - 7):at]):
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
        if signed and start > 1 and sentence[start - 2] in "eE" and start > 2 and sentence[start - 3].isdecimal():
            continue
        token = _screen_number(sentence, start, end)
        if token is None:
            continue
        parsed = numbers(token, mark)
        value = parsed[0]["value"] if len(parsed) == 1 and parsed[0]["text"] == token else None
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
    if end - start > 4 * MAX_DIGITS:
        # An arbitrarily long whitespace run can still be a valid group separator.
        # Avoid copying the run, or materializing an overlong digit run.
        parts = []
        size = 0
        for part in _NUMBER_PART.finditer(sentence, start, end):
            size += part.end() - part.start()
            if size > 2 * MAX_DIGITS:
                return None
            parts.append(part[0])
        token = normal(" ".join(parts))
    else:
        token = normal(sentence[start:end])
    return token if sum(character.isdecimal() for character in token) <= MAX_DIGITS else None


def _linked(sentence: str, mark: str | None):
    """Pair adjacent endpoints before assigning fields; the written unit stays literal."""
    previous = None
    before = None
    for current in _quantities(sentence, mark):
        if previous is not None:
            between = None
            if _RANGE_LINK.fullmatch(sentence, previous.unit_end, current.start):
                between = "range"
                # An adjacent hyphen is punctuation in a range, rather than a
                # minus sign on its second endpoint. A separate sign stays.
                if sentence[current.start - 1] in "-−" and current.value is not None:
                    link = sentence[previous.unit_end:current.start].rstrip()
                    if link in ("-", "−"):
                        current = replace(current, value=current.value.copy_abs())
            elif _TOLERANCE_LINK.fullmatch(sentence, previous.unit_end, current.start):
                between = "read_it"
            yield previous, before, (between, current) if between else None
            before = (between, previous) if between else None
        previous = current
    if previous is not None:
        yield previous, before, None


def _quote(sentence: str, start: int, end: int) -> str:
    if len(sentence) <= MAX_QUOTE:
        return sentence
    midpoint = start + min(end - start, MAX_QUOTE // 2) // 2
    left = max(0, min(midpoint - MAX_QUOTE // 2, len(sentence) - MAX_QUOTE))
    return sentence[left:left + MAX_QUOTE]


def _context_before(sentence: str, end: int) -> str:
    width = 48
    tail = sentence[max(0, end - width):end]
    if end <= width or not _LONG_SPACE.search(tail):
        return tail

    # Compress long whitespace runs before considering the nearby qualifier.
    # Only a fixed number of visible characters and separators are retained.
    context = []
    while end and len(context) < width:
        character = sentence[end - 1]
        if character.isspace():
            while end and sentence[end - 1].isspace():
                end -= 1
            context.append(" ")
        else:
            end -= 1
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
    return tuple(dict.fromkeys(field for alternatives in nearby for field in alternatives))


def _quantity_find(quantity, before, after, nearby, sentence, place) -> Find:
    state = (before or after or ("found",))[0]
    effective_unit = quantity.unit or (before and before[1].unit) or (after and after[1].unit)
    key = _key(effective_unit)
    fields = _choose(nearby, key)
    quote = _quote(sentence, quantity.start, quantity.end)
    if len(fields) != 1:
        return Find(None, quantity.value, quantity.unit, None, None, place["line"], place, quote,
                    "unclear_field", tuple(field.id for field in fields))
    field = fields[0]
    value = quantity.value
    prefix = _context_before(sentence, quantity.start)
    normalized = None
    bound = _BOUND.search(prefix)
    if state == "read_it" or (bound and (field.id != "outage_hours" or normal(bound[1]).lower() != "at most")):
        state = "read_it"
    elif value is None:
        state = "unclear_number"
    elif value < 0:
        state = "read_it"
    elif key is None and field.unit is not None:
        state = "no_unit" if state != "range" else state
    elif key is not None and key not in _UNIT_SCALES[field]:
        state = "read_it"
    else:
        sign, digits, exponent = value.as_tuple()
        normalized = Decimal((sign, digits, exponent + _UNIT_SCALES[field].get(key, 0)))
        if (field.id == "frequency" and normalized not in (50, 60) or
                field.id == "start_year" and not (1000 <= normalized <= 9999 and normalized == normalized.to_integral_value())):
            state, normalized = "read_it", None
        elif state == "found" and _ABOUT.search(prefix):
            state = "about"
    return Find(field.id, value, quantity.unit, normalized, field.unit, place["line"], place, quote, state)


def _in_sentence(sentence, place, mentioned, mark):
    announcements = [
        (match.start(), match.end(), _ANNOUNCING_WORDS[match.lastindex - 1])
        for match in _ANNOUNCERS.finditer(sentence) if match.lastindex is not None
    ]
    if not announcements:
        return
    negated = set()
    for start, _, alias in announcements:
        alternatives = _ALIASES[alias]
        if len(alternatives) == 1:
            mentioned.add(alternatives[0].id)
        if any(field.id in _BATTERY_FIELDS for field in alternatives) and _NO.search(_context_before(sentence, start)):
            negated.add(start)

    def negatives():
        for start, end, alias in announcements:
            if start in negated:
                for field in _ALIASES[alias]:
                    yield start, Find(field.id, None, None, None, field.unit, place["line"], place,
                                      _quote(sentence, start, end), "read_it")

    def finds():
        right = 0
        last_load_end = None
        for quantity, before, after in _linked(sentence, mark):
            while right < len(announcements) and announcements[right][0] < quantity.start:
                right += 1
            previous = announcements[right - 1] if right else None
            following = announcements[right] if right < len(announcements) else None
            left_distance = max(0, quantity.start - previous[1]) if previous else float("inf")
            right_distance = max(0, following[0] - quantity.end) if following else float("inf")
            nearest = []
            if previous and left_distance <= right_distance:
                nearest.append(previous)
            if following and right_distance <= left_distance:
                nearest.append(following)
            if len(nearest) == 1 and nearest[0][0] in negated:
                last_load_end = None
                continue
            nearby = [_ALIASES[announcement[2]] for announcement in nearest]
            # In "data centre, 60 MW, 110 kV", the standalone item after the
            # load names its dimension. A nearer or equally near field wins.
            if (_key(quantity.unit) == "kV" and previous and nearest == [previous]
                    and previous[2] in ("data centre", "data center") and last_load_end is not None
                    and _COMMA_GAP.fullmatch(sentence, last_load_end, quantity.start)
                    and _VOLTAGE_ITEM_END.match(sentence, quantity.unit_end)):
                nearby = [(_VOLTAGE,)]
            find = _quantity_find(quantity, before, after, nearby, sentence, place)
            last_load_end = quantity.unit_end if find.field == "load" and find.normalized_value is not None else None
            yield quantity.start, find

    yield from merge(negatives(), finds(), key=lambda item: item[0])


def read(
    lines: Iterable[tuple[int, str] | Mapping] | Mapping,
    fields: Iterable[Field] = FIELDS,
    decimal_mark: str | None = None,
) -> Brief:
    """Read (line, text) pairs or upload_text's numbered rows, optionally wrapped in its result.

    Physical lines and upload previews are separate evidence boundaries. Omitted
    counts finds past the result cap in inspected rows; omitted_lines counts rows
    beyond the input cap or reported missing by a paginated upload.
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
    for position, row in enumerate(rows):
        if position >= MAX_LINES:
            omitted_lines += 1
            continue
        if isinstance(row, Mapping):
            number, text = row["n"], row["text"]
            place = {"line": number, "where": row.get("where", f"line {number}")}
            if "part" in row:
                place["part"] = row["part"]
        else:
            number, text = row
            place = {"line": number, "where": f"line {number}"}
        if not selected:
            continue
        for sentence in _sentences(text):
            for _, find in _in_sentence(sentence, place, mentioned, decimal_mark):
                mentioned.update(find.fields if find.field is None else (find.field,))
                if find.field not in selected_ids and not (selected_ids & set(find.fields)):
                    continue
                if find.state == "found":
                    if proposal_values.setdefault(find.field, find.normalized_value) != find.normalized_value:
                        conflicts.add(find.field)
                if len(kept) < MAX_FINDS:
                    kept.append(find)
                else:
                    omitted += 1
    return Brief(
        tuple(replace(find, state="two_values") if find.state == "found" and find.field in conflicts else find
              for find in kept),
        tuple(field.id for field in selected if field.id not in mentioned),
        bool(omitted or omitted_lines), omitted, omitted_lines,
    )
