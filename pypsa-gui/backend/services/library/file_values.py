"""Preview Library values from parsed pages or a mapped equipment table.

The preview keeps source text and its location, and reads the supplied shelf
entries as a snapshot. It has no upload, publication or persistence side effects.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from decimal import Decimal, DecimalException

from services import document_values as D
from services import equipment_table as T

MAX_VALUES = 500

# Parameter keys follow the defaults pack. A money denominator excludes its
# currency, which is preserved independently of the unit's scale.
_INVESTMENT = {
    "kW": ("MW", 1_000),
    "MW": ("MW", 1),
    "kWh": ("MWh", 1_000),
    "MWh": ("MWh", 1),
    "km": ("km", 1),
    "unit": ("unit", 1),
    "bay": ("bay", 1),
    "kvar": ("Mvar", 1_000),
    "Mvar": ("Mvar", 1),
}
_FRACTION = {
    "%": ("per unit", Decimal("0.01")),
    "per unit": ("per unit", 1),
    "fraction": ("per unit", 1),
    "p.u.": ("per unit", 1),
}
_SIZE = {
    "kW": ("MW", Decimal("0.001")),
    "MW": ("MW", 1),
    "kWh": ("MWh", Decimal("0.001")),
    "MWh": ("MWh", 1),
}
_PARAMETERS = {
    "overnight": (
        "Investment",
        r"investment(?: cost)?|capital cost|capex|overnight(?: cost)?",
        {},
        _INVESTMENT,
    ),
    "fom_share": (
        "Yearly fixed cost",
        r"yearly fixed cost|annual fixed cost|fixed (?:cost|o\s*&\s*m|upkeep)|fom",
        {"%/year": ("share/year", Decimal("0.01")), "share/year": ("share/year", 1)},
        {
            f"{key}/year": (f"{unit}/year", scale)
            for key, (unit, scale) in _INVESTMENT.items()
        },
    ),
    "vom": (
        "Running cost",
        r"running cost|operating cost|variable (?:cost|o\s*&\s*m)|vom",
        {},
        {key: _INVESTMENT[key] for key in ("kWh", "MWh")},
    ),
    "lifetime": (
        "Lifetime",
        r"lifetime|service life|life",
        {
            "years": ("years", 1),
            "year": ("years", 1),
            "yr": ("years", 1),
            "a": ("years", 1),
        },
        {},
    ),
    "round_trip_efficiency": (
        "Round-trip efficiency",
        r"round[ -]trip efficiency|rte",
        _FRACTION,
        {},
    ),
    "efficiency": ("Efficiency", r"efficiency", _FRACTION, {}),
    "size_from": ("Size from", r"size from|minimum size|min size", _SIZE, {}),
    "size_to": ("Size to", r"size to|maximum size|max size", _SIZE, {}),
}
_WORDS = {
    key: re.compile(rf"\b(?:{record[1]})\b", re.I)
    for key, record in _PARAMETERS.items()
}
_TECHNICAL_UNITS = {
    key: [(D._unit_re(unit), stored, scale) for unit, (stored, scale) in units.items()]
    for key, (_, _, units, _) in _PARAMETERS.items()
}
_MONEY_UNITS = {
    key: [
        (D._unit_re(f"/{unit}"), stored, scale)
        for unit, (stored, scale) in units.items()
    ]
    for key, (_, _, _, units) in _PARAMETERS.items()
}
_MONEY_LEAD = re.compile(r"^\s*(?:(?P<prefix>[kM])?\s*(?P<code>[A-Z]{3}|[€£$]))?")
_ANNUAL = re.compile(r"\s+(?:a|each)\s+year\b", re.I)
_ANNUAL_PRICE_END = re.compile(
    r"(?:\s*[-\u2010-\u2015−*·×]\s*(?:years?|yr|a|annum)|\s+(?:yearly|annually|p\.a\.))$",
    re.I,
)
_NEXT_SENTENCE = re.compile(r"(?<=\.)\s+(?=[A-Z])")
_YEAR_CURRENCY = rf"(?-i:{'|'.join(sorted(D._CODES))}|[€£$])|euros?"
_YEAR = r"(?P<year>(?:19|20|21)\d{2})"
_VALUE_YEAR_PREFIX = r"\b(?:for|in|projection(?: year)?|forecast(?: year)?)\s*[:=]?\s*"
_MONEY_YEAR = re.compile(
    rf"\b(?:(?:prices?\s+(?:of|in)|price\s+year|money\s+year|currency\s+year)\s*[:=]?\s*{_YEAR}\b"
    r"|(?P<leading>(?:19|20|21)\d{2})\s+(?:prices?|money)\b)",
    re.I,
)
_CURRENCY_YEAR = re.compile(
    rf"(?:{_VALUE_YEAR_PREFIX}|(?<!\w)){_YEAR}\s+(?P<currency>{_YEAR_CURRENCY})"
    r"(?!\w|\s*(?:/|per\b))",
    re.I,
)
_MALFORMED_MONEY_YEAR = re.compile(
    r"\b(?:prices?\s+(?:of|in)|price\s+year|money\s+year|currency\s+year)\s*[:=]?\s*\d{4}\w",
    re.I,
)
_CURRENCY_WORD = re.compile(
    r"\b(?:EUR|USD|GBP|CHF|CAD|AUD|NZD|DKK|SEK|NOK|PLN|CZK|HUF|JPY|CNY)\b|[€£$]"
)
_VALUE_YEAR = re.compile(rf"{_VALUE_YEAR_PREFIX}{_YEAR}\b", re.I)
_RANGE = re.compile(r"\s*(?:[-\u2010-\u2015−]|\bto\b|\bbis\b|\.{2,3}|…)\s*$", re.I)
_INCOMPLETE_NUMBER = re.compile(r"^[.,]\d")
_LEADING_DECIMAL = re.compile(r"(?<!\w)[.,]$")
_NARRATIVE = re.compile(
    r"(?:\s+(?:is|was|are|were|has|of|costs|at|estimated|estimated at))+$", re.I
)


def _name(text):
    return " ".join(re.findall(r"[^\W_]+", D.normal(text).casefold()))


def match(name, entries, *, exact_only=False):
    """Return an exact or unique whole-word match, or up to five choices."""
    wanted = _name(name)
    possible = []
    exact = []
    for entry in entries:
        names = {_name(entry.name), _name(entry.pack_technology or "")}
        for figure in entry.figures:
            key = (figure.pack_key or "").rsplit(".", 1)[-1]
            pattern = _WORDS.get(key)
            if pattern and (label := pattern.search(figure.label)):
                technology = figure.label[: label.start()].split(" (", 1)[0]
                names.add(_name(technology))
        names.discard("")
        if wanted in names:
            exact.append(entry)
        elif (
            not exact_only
            and wanted
            and any(set(wanted.split()) <= set(alias.split()) for alias in names)
        ):
            possible.append(entry)
    matches = exact or possible
    if len(matches) == 1:
        return {"entry": matches[0]}
    if matches:
        return {
            "choose": sorted(matches, key=lambda item: (item.name.casefold(), item.id))[
                :5
            ]
        }
    return {"new": name}


def _parameter(text):
    clean = D.normal(text).casefold()
    exact = clean.replace(" ", "_").replace("-", "_")
    if exact in _PARAMETERS:
        return exact
    clean = clean.replace("_", " ")
    return next((key for key, pattern in _WORDS.items() if pattern.search(clean)), None)


def _unit(text, parameter):
    text = _ANNUAL.sub("/year", text)
    lead = _MONEY_LEAD.match(text)
    code = lead["code"]
    named = D.quoted_currencies(code or "")
    currency = next(iter(named - {"$"}), None)
    money_scale = {None: 1, "k": 1_000, "M": 1_000_000}[lead["prefix"]]
    for pattern, stored, scale in _TECHNICAL_UNITS[parameter]:
        if pattern.fullmatch(text):
            return parameter, stored, scale, False, None, None
    tail = text[lead.end() :]
    for pattern, denominator, scale in _MONEY_UNITS[parameter]:
        if pattern.fullmatch(tail):
            return parameter, denominator, scale * money_scale, True, currency, code
    return None


def _page_unit(text, parameter):
    text = D.normal(text).rstrip(" ,;")
    if _MONEY_UNITS[parameter]:
        text = _ANNUAL_PRICE_END.sub("/year", text)
    return _unit(text, parameter) or _unit(text.rstrip(" ,;."), parameter)


def _currency(code, stated):
    if code not in {None, "$"} or not isinstance(stated, str):
        return None
    stated = stated.upper()
    named = D.quoted_currencies(stated)
    if stated not in named or (
        code == "$" and stated not in {"USD", "CAD", "AUD", "NZD"}
    ):
        return None
    return stated


def _year(text):
    currency_matches = list(_CURRENCY_YEAR.finditer(text))
    money_matches = [*_MONEY_YEAR.finditer(text), *currency_matches]
    money_years = {int(hit["year"] or hit["leading"]) for hit in money_matches}
    year_matches = [
        hit
        for hit in _VALUE_YEAR.finditer(text)
        if not any(
            money.start() <= hit.start("year") < money.end() for money in money_matches
        )
    ]
    years = {int(hit["year"]) for hit in year_matches}
    spans = [hit.span() for hit in (*money_matches, *year_matches)]
    currencies = {
        "EUR" if hit["currency"].casefold().startswith("euro") else hit["currency"]
        for hit in currency_matches
    }
    return (
        next(iter(money_years)) if len(money_years) == 1 else None,
        next(iter(years)) if len(years) == 1 else None,
        spans,
        currencies,
    )


def _place(source, kind, location):
    if not location or not (source.get("filename") and source.get("sha256")):
        return None
    return {
        "kind": kind,
        "file": source["filename"],
        "sha256": source["sha256"],
        "text": str(location),
    }


def _now(entry, name, parameter, unit, *, strict_unit=False):
    candidates = []
    for figure in entry.figures if entry else ():
        key = (figure.pack_key or "").rsplit(".", 1)[-1]
        if (key if figure.pack_key else _parameter(figure.label)) != parameter:
            continue
        if T._number(figure.value) is not None:
            candidates.append(figure)
    lead, _, basis = unit.partition("/")
    monetary = lead in D.quoted_currencies(unit) | {"currency"}
    by_unit = [
        f
        for f in candidates
        if f.unit == unit
        or (
            monetary
            and D.quoted_currencies(f.unit)
            and f.unit.partition("/")[2] == basis
        )
    ]
    figures = by_unit
    if not strict_unit:
        name_prefix = _name(name) + " "
        by_name = [
            f for f in by_unit or candidates if _name(f.label).startswith(name_prefix)
        ]
        figures = by_name or by_unit or candidates
    if len(figures) != 1:
        return None
    figure = figures[0]
    currencies = D.quoted_currencies(figure.unit) - {"$"}
    return {
        "value": T._as_value(T._number(figure.value)),
        "unit": figure.unit,
        "currency": next(iter(currencies)) if len(currencies) == 1 else None,
        "money_year": figure.money_year,
        "year": figure.projection_year,
    }


def _comparison(value, unit, currency, money_year, money, now, notes):
    if money:
        if currency is None:
            notes.append("Currency is missing or ambiguous.")
        if money_year is None:
            notes.append("Money year is not stated or is ambiguous.")
        if currency is None or money_year is None:
            return "not_comparable", None
    if money and unit.endswith("/year"):
        notes.append(
            "An annual fixed price is a different form from a share of investment."
        )
        return "not_comparable", None
    if now is None:
        return "new", None
    if money and (currency, money_year) != (now["currency"], now["money_year"]):
        notes.append("Currency or money year differs from the Library value.")
        return "not_comparable", None
    if unit != now["unit"]:
        notes.append("The unit differs from the Library value.")
        return "not_comparable", None
    if value is None:
        notes.append("The source reports a range.")
        return "not_comparable", None
    if math.isclose(value, now["value"], rel_tol=1e-9, abs_tol=0):
        return "same", 0 if now["value"] else None
    percent = (value / now["value"] - 1) * 100 if now["value"] else None
    return "replaces", round(percent, 1) if percent is not None and math.isfinite(
        percent
    ) else None


def _row(name, nums, spec, quote, place, money_year, year, facts, entries):
    key, basis, scale, money, currency, code = spec
    currency = (currency or _currency(code, facts.get("currency"))) if money else None
    unit = f"{currency or 'currency'}/{basis}" if money else basis
    if not all(math.isfinite(n) for n in nums):
        return None
    scaled = [T._as_value(n * scale) for n in nums]
    if not all(math.isfinite(n) for n in scaled):
        return None
    value, low, high = (scaled[0], None, None) if len(scaled) == 1 else (None, *scaled)
    matched = match(name, entries)
    entry = matched.get("entry")
    target = (
        {"entry": entry.id, "parameter": key}
        if entry
        else {"new": name, "parameter": key}
    )
    if "choose" in matched:
        target = {
            "parameter": key,
            "choose": [
                {"entry": item.id, "label": item.name} for item in matched["choose"]
            ],
        }
    now = _now(entry, name, key, unit)
    notes = []
    money_year = money_year if money else None
    state, percent = _comparison(value, unit, currency, money_year, money, now, notes)
    if "choose" in matched and state != "not_comparable":
        state = "choose_entry"
    identity = json.dumps(
        [place, quote, target, year], sort_keys=True, ensure_ascii=False
    )
    return {
        "id": hashlib.sha256(identity.encode()).hexdigest(),
        "group": entry.name if entry else name,
        "target": target,
        "label": _PARAMETERS[key][0],
        "value": value,
        "unit": unit,
        "low": low,
        "high": high,
        "currency": currency,
        "money_year": money_year,
        "year": year,
        "region": facts.get("region"),
        "now": now,
        "now_known": now is not None,
        "place": place,
        "quote": quote,
        "state": state,
        "notes": notes,
        "difference_percent": percent,
    }


def _omitted(reason, place, quote):
    return {"reason": reason, "place": place, "quote": quote[: D.MAX_QUOTE_CHARS]}


def _preview(candidates):
    values, left_out = [], []
    seen = defaultdict(set)
    overflow = 0
    for row in candidates:
        if "reason" in row:
            left_out.append(row)
            continue
        target = row["target"]
        if "choose" not in target:
            seen[_target_key(row)].add(_signature(row))
        if len(values) < MAX_VALUES:
            values.append(row)
        else:
            overflow += 1
    for row in values:
        target = row["target"]
        if "choose" in target:
            continue
        if len(seen[_target_key(row)]) > 1:
            row["notes"].append("The file reports another value for this target.")
            if row["state"] != "not_comparable":
                row.update(state="conflict", difference_percent=None)
    if overflow:
        left_out.append({"reason": "value limit", "count": overflow})
    return {"values": values, "left_out": left_out}


def _target_key(row):
    target = row["target"]
    return (
        target.get("entry"),
        _name(target.get("new", "")),
        target["parameter"],
        row["year"],
    )


def _signature(row):
    return tuple(row[key] for key in ("value", "low", "high", "unit", "money_year"))


def _signed(number):
    return -number["value"] if number["negative"] else number["value"]


def _bounds(line, first, last, spec):
    between = line[first["end"] : last["start"]]
    separator = _RANGE.search(between)
    end = last["value"]
    if last["negative"] and (signed_separator := _RANGE.search(between[:-1])):
        separator, end = signed_separator, -end
    if separator is None:
        return None
    first_unit = between[: separator.start()].strip()
    first_spec = _page_unit(first_unit, spec[0]) if first_unit and spec else spec
    start = _signed(first)
    if first_spec != spec or start > end:
        return None
    return [start, end]


def _page_name(before, parameter, *, monetary):
    label = _WORDS[parameter].search(before) if parameter else None
    if label:
        before = before[: label.start()]
    if monetary:
        before = _CURRENCY_WORD.sub(" ", before)
    return _NARRATIVE.sub("", before.strip(" ,:;–—()")).strip(" ,:;–—()")


def _inferred_unit(before, tail, entries):
    # A known unit is evidence for a field only on an exact entry with
    # one compatible figure. An energy price, for example, can fit two fields.
    candidates = []
    for parameter in _PARAMETERS:
        spec = _page_unit(tail, parameter)
        if spec is None:
            continue
        name = _page_name(before, None, monetary=spec[3])
        entry = match(name, entries, exact_only=True).get("entry")
        if entry is None:
            continue
        unit = f"{spec[4] or 'currency'}/{spec[1]}" if spec[3] else spec[1]
        if _now(entry, name, parameter, unit, strict_unit=True) is not None:
            candidates.append(spec)
    return candidates[0] if len(candidates) == 1 else None


def _page_rows(pages, source, facts, entries, decimal_mark):
    for page, raw in enumerate(pages, 1):
        place = _place(source, "page", page)
        for quote in dict.fromkeys((raw or "").splitlines()):
            line = D.normal(quote)
            if not (line and re.search(r"\d", line)):
                continue
            if place is None or len(quote) > D.MAX_QUOTE_CHARS:
                yield _omitted(
                    "missing provenance" if place is None else "quote too long",
                    place,
                    quote,
                )
                continue
            if _MALFORMED_MONEY_YEAR.search(line):
                yield _omitted("unclear number", place, quote)
                continue
            money_year, year, spans, year_currencies = _year(line)
            nums = [
                n
                for n in D.numbers(line, decimal_mark)
                if not any(start <= n["start"] < end for start, end in spans)
            ]
            if not nums:
                continue
            last = nums[-1]
            tail = line[last["end"] :]
            # Mask overlapping annotations without moving the numeric offsets.
            without_years = line
            for start, end in spans:
                without_years = (
                    without_years[:start] + " " * (end - start) + without_years[end:]
                )
            before = re.sub(r"\(\s*\)", " ", without_years[: nums[0]["start"]]).rstrip(
                "+-− "
            )
            unit_text = re.sub(r"\(\s*\)", "", without_years[last["end"] :])
            unit_text = _NEXT_SENTENCE.split(unit_text, maxsplit=1)[0]
            parameter = _parameter(before)
            spec = (
                _page_unit(unit_text, parameter)
                if parameter
                else _inferred_unit(before, unit_text, entries)
            )
            if any(
                n["value"] is None
                or n["plusminus"]
                or _LEADING_DECIMAL.search(line[: n["start"]])
                for n in nums
            ):
                yield _omitted("unclear number", place, quote)
                continue
            if len(nums) == 1 and not (
                last["range"] or _RANGE.search(tail) or _INCOMPLETE_NUMBER.match(tail)
            ):
                figures = [_signed(last)]
            elif len(nums) == 2:
                figures = _bounds(line, nums[0], last, spec)
            else:
                figures = None
            if figures is None:
                yield _omitted("unclear number", place, quote)
                continue
            if spec is None:
                yield _omitted(
                    "no unit" if parameter else "no known parameter", place, quote
                )
                continue
            if spec[3]:
                named = D.quoted_currencies(
                    " ".join((line, *year_currencies, spec[4] or ""))
                )
                if len(named) > 1:
                    yield _omitted("unclear number", place, quote)
                    continue
                if spec[4] is None and len(named) == 1 and "$" not in named:
                    spec = (*spec[:4], next(iter(named)), spec[5])
            name = _page_name(before, parameter, monetary=spec[3])
            if not _name(name):
                yield _omitted("no technology", place, quote)
                continue
            yield (
                _row(
                    name, figures, spec, quote, place, money_year, year, facts, entries
                )
                or _omitted("unclear number", place, quote)
            )


def from_pages(pages, source, facts, entries, *, decimal_mark=None):
    """Read one technology and one value or range per PDF line, retaining its raw quote."""
    if decimal_mark is not None and decimal_mark not in D.DECIMAL_MARKS:
        raise ValueError("decimal_mark must be '.' or ','")
    return _preview(_page_rows(pages, source, facts, tuple(entries), decimal_mark))


def _table_rows(table, columns, facts, entries):
    source = table["source"]
    technology = columns["technology"]
    for row in table["rows"]:
        cells = row["cells"]
        name = str(cells.get(technology, {}).get("raw") or "").strip()
        for header, column in columns["parameters"].items():
            cell = cells.get(header, {})
            location = cell.get("cell")
            if location and source.get("sheet"):
                location = f"{source['sheet']}!{location}"
            place = _place(source, "cell", location)
            raw = cell.get("raw")
            quote = "" if raw is None else str(raw)
            parameter = _parameter(column.get("parameter") or "")
            unit = D.normal(column.get("unit") or "")
            spec = _unit(unit, parameter) if unit and parameter else None
            try:
                number = T._number(raw)
            except DecimalException:
                number = None
            if place is None:
                yield _omitted("missing provenance", place, quote)
            elif not _name(name):
                yield _omitted("no technology", place, quote)
            elif len(quote) > D.MAX_QUOTE_CHARS:
                yield _omitted("quote too long", place, quote)
            elif not quote.strip():
                yield _omitted("empty cell", place, quote)
            elif parameter is None:
                yield _omitted("no known parameter", place, quote)
            elif spec is None:
                yield _omitted("no unit", place, quote)
            elif number is None or cell.get("formula"):
                yield _omitted("unclear number", place, quote)
            else:
                yield (
                    _row(
                        name,
                        [number],
                        spec,
                        quote,
                        place,
                        column.get("money_year", facts.get("money_year")),
                        column.get("year"),
                        facts,
                        entries,
                    )
                    or _omitted("unclear number", place, quote)
                )


def from_table(table, columns, facts, entries):
    """Read equipment-table cells using a named technology header and parameter map.

    Each parameter column declares its parameter, unit and optional value year
    and money year. The latter defaults to the source facts.
    """
    return _preview(_table_rows(table, columns, facts, tuple(entries)))
