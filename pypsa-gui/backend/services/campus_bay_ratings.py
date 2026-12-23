# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The rated current and the price of a switchgear bay as project inputs (owner decision BAY-RATING-1).

Both live in the project's asset library, which the study buys from and prices with: ``i_rated_ka`` of its switchgear,
one value per voltage level, and ``capex_eur``, one per entry, as a bay for a higher short-circuit current costs more.
So a change is in the bay counts, the schedule and the investment of the next run,
and a run made before it reads out of date, both by the library's own rules. Saving here makes the project's copy of
the library when there is none, and changes nothing else in its text.
"""

from __future__ import annotations

import math

import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce

#: A bay is rated in amperes. The limits catch a value typed in kA; standard ratings go from 400 to 6300 A.
MIN_A, MAX_A = 100, 10_000
#: The limits of a price, in the library's currency, catch a value typed in thousands or millions.
MIN_EUR, MAX_EUR = 1_000, 10_000_000
#: The source tag of a value the user typed.
DECLARED = "declared"
FIELD = "i_rated_ka"
PRICE = "capex_eur"
NOTE = "typed by the user"


def _by_level(library: dict) -> dict[float, list]:
    out: dict[float, list] = {}
    for e in library["switchgear"]:
        out.setdefault(float(e["vn_kv"]["value"]), []).append(e)
    return out


def _dir(project):
    """The project's campus folder, which a read does not create."""
    return ce.project_registry.project_dir(project) / ce.SUBDIR


def stored_library(project) -> dict:
    """The library a study buys from, checked: a stored one that cannot be used is refused in words."""
    return ce.load_stored_library(ce.effective_library(_dir(project)))


def _voltage(kv) -> float:
    if isinstance(kv, bool) or not 0 < float(kv) < math.inf:
        raise ValueError("not a voltage")
    return float(kv)


def _campus_levels(d) -> set[float] | None:
    """The voltages of the campus file's buses; None without a readable file."""
    try:
        c = yaml.safe_load((d / ce.CAMPUS_FILE).read_text())["campus"]
        return {
            _voltage(c["pcc"]["vn_kv"]),
            *(_voltage(b["vn_kv"]) for b in c["buses"].values()),
        }
    except (
        OSError,
        yaml.YAMLError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        return None


def _still_library(e: dict, shipped: dict | None) -> str | None:
    """How the rating was changed ("higher" or "lower") when the price, made for the shipped one, was not."""
    if shipped is None or FIELD not in e or FIELD not in shipped:
        return None
    if e[PRICE]["value"] != shipped[PRICE]["value"] or e[PRICE]["source"] == DECLARED:
        return None
    now, then = e[FIELD]["value"], shipped[FIELD]["value"]
    return None if now == then else "higher" if now > then else "lower"


def _bay_price(e: dict, shipped: dict | None) -> dict:
    price = e[PRICE]
    return {
        "id": e["id"],
        "ik_rated_ka": e["ik_rated_ka"]["value"],
        "price_eur": price["value"],
        "source": price["source"],
        "still_library": _still_library(e, shipped),
    }


def _level(kv: float, entries: list, shipped: dict[str, dict]) -> dict:
    rated = [e.get(FIELD) for e in entries]
    amps = {None if r is None else round(r["value"] * 1e3, 6) for r in rated}
    one = amps.pop() if len(amps) == 1 else None
    return {
        "vn_kv": kv,
        # None: no rated current, or not the same one in every entry of this voltage
        "i_rated_a": one,
        "source": rated[0]["source"] if one is not None else None,
        "differs": bool(amps),  # one value alone was taken out above
        "prices": [
            _bay_price(e, shipped.get(e["id"]))
            for e in sorted(entries, key=lambda e: e["ik_rated_ka"]["value"])
        ],
    }


def by_voltage(levels) -> dict[float, float]:
    """``{kV: A}`` of the request's ``[{vn_kv, i_rated_a}]``; a voltage given twice is refused."""
    out = {}
    for x in levels or []:
        if float(x["vn_kv"]) in out:
            _refuse(
                f"The rated current per switchgear bay at {x['vn_kv']:g} kV is given twice."
            )
        out[float(x["vn_kv"])] = x["i_rated_a"]
    return out


def by_entry(prices) -> dict[str, float]:
    """``{entry id: price}`` of the request's ``[{id, price_eur}]``; an entry given twice is refused."""
    out = {}
    for x in prices or []:
        if x["id"] in out:
            _refuse(f"The price of the switchgear {_named(x['id'])} is given twice.")
        out[x["id"]] = x["price_eur"]
    return out


def library_levels(project, library: dict | None = None) -> list[dict]:
    """Every voltage of the library a study buys from, whether the campus has it or not. ``library``: that one, when
    it is loaded already."""
    library = _by_level(library or stored_library(project))
    shipped = {
        e["id"]: e
        for e in ce.cs.load_asset_library(ce.cs.ASSET_LIBRARY_PATH)["switchgear"]
    }
    return [
        _level(kv, entries, shipped)
        for kv, entries in sorted(library.items(), reverse=True)
    ]


def get_bay_ratings(project, library: dict | None = None) -> dict:
    """``{levels, not_priced_kv, price_year, currency}``: the rated current and prices of a bay per voltage of the campus (of
    the library when there is no campus file), the campus voltages the library has no switchgear for, and the year and
    currency of the library's money."""
    ce.require_capacity_expansion(project)
    library = library or stored_library(project)
    levels = library_levels(project, library)
    money = {"price_year": library["price_year"], "currency": library["currency"]}
    campus = _campus_levels(_dir(project))
    if campus is None:
        return {"levels": levels, "not_priced_kv": [], **money}
    return {
        "levels": [x for x in levels if x["vn_kv"] in campus],
        "not_priced_kv": sorted(campus - {x["vn_kv"] for x in levels}, reverse=True),
        **money,
    }


def _named(name: str) -> str:
    """A name from a request as a message can repeat it: short, and in characters that can be written."""
    short = name if len(name) <= 60 else f"{name[:60]}…"
    return f"“{short.encode('utf-8', 'replace').decode()}”"


def _refuse(message: str):
    raise HTTPException(status_code=422, detail=message)


def _checked(kv: float, amps) -> float:
    if isinstance(amps, bool) or not isinstance(amps, (int, float)):
        _refuse(
            f"Give the rated current per switchgear bay at {kv:g} kV in amperes, as a number, for example 1250."
        )
    if not MIN_A <= amps <= MAX_A:  # also not a number
        _refuse(
            f"The rated current per switchgear bay at {kv:g} kV must be between {MIN_A} and {MAX_A} A, "
            f"got {amps:.10g} A."
        )
    return float(amps)


def _checked_price(entry: dict, eur, currency: str) -> float:
    at = f"at {entry['vn_kv']['value']:g} kV, {entry['ik_rated_ka']['value']:g} kA"
    if isinstance(eur, bool) or not isinstance(eur, (int, float)):
        _refuse(
            f"Give the price per switchgear bay {at} in {currency}, as a number, for example 60000."
        )
    if not MIN_EUR <= eur <= MAX_EUR:  # also not a number
        _refuse(
            f"The price per switchgear bay {at} must be between {MIN_EUR:,} and {MAX_EUR:,} {currency}, "
            f"got {eur:,.10g} {currency}."
        )
    return float(eur)


def _keys(node: yaml.MappingNode) -> dict:
    return {k.value: (k, v) for k, v in node.value}


def _eur_text(eur: float) -> str:
    """Every digit the user typed; the limits keep it free of an exponent."""
    return repr(eur).removesuffix(".0")


def _tag_edits(tag: yaml.Node, value: str) -> list:
    """The edits that make this ``{value, source, note}`` the user's own ``value``."""
    words = {"value": value, "source": DECLARED, "note": f'"{NOTE}"'}
    return [
        (v.start_mark.index, v.end_mark.index, words[k])
        for k, (_, v) in _keys(tag).items()
    ]


def _with_values(text: str, amps: dict[float, float], prices: dict[str, float]) -> str:
    """The library ``text`` with these values, everything else as the user wrote it: YAML's own positions say where."""
    root = _keys(yaml.compose(text, Loader=yaml.SafeLoader))
    edits = []  # (start, end, new text)
    for node in root["switchgear"][1].value:
        entry = _keys(node)
        if (name := entry["id"][1].value) in prices:
            edits += _tag_edits(entry[PRICE][1], _eur_text(prices[name]))
        kv = float(_keys(entry["vn_kv"][1])["value"][1].value)
        if kv not in amps:
            continue
        new = f"{amps[kv] / 1e3:.10g}"
        if FIELD in entry:
            edits += _tag_edits(entry[FIELD][1], new)
        else:  # before the entry's first field
            at = node.value[0][0].start_mark
            gap = ", " if node.flow_style else "\n" + " " * at.column
            field = f"{FIELD}: {{value: {new}, source: {DECLARED}}}{gap}"
            edits.append((at.index, at.index, field))
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def _declare(entry: dict, field: str, value: float) -> None:
    had_note = "note" in entry.get(field, {})
    entry[field] = {"value": value, "source": DECLARED}
    if had_note:
        entry[field]["note"] = NOTE


def _edited(
    project, amps: dict[float, float], prices: dict[str, float] | None
) -> tuple[str, dict]:
    """The project's library with these values, as text and as loaded, after every check."""
    ce.require_capacity_expansion(project)
    want = stored_library(project)
    text = ce.effective_library(_dir(project)).read_text()
    levels = _by_level(want)
    entries = {e["id"]: e for e in want["switchgear"]}
    if not amps and not prices:
        _refuse("Give a rated current or a price for at least one switchgear bay.")
    ratings, eur = {}, {}
    for kv, a in amps.items():
        if float(kv) not in levels:
            _refuse(f"The asset library has no switchgear at {kv:g} kV.")
        ratings[float(kv)] = _checked(kv, a)
    for name, x in (prices or {}).items():
        if name not in entries:
            _refuse(f"The asset library has no switchgear {_named(name)}.")
        eur[name] = _checked_price(entries[name], x, want["currency"])
    try:
        new = yaml.safe_load(edited := _with_values(text, ratings, eur))
    except (KeyError, TypeError, ValueError, yaml.YAMLError):
        new = None  # two entries share one text by a YAML alias or merge key, or a number is written another way
    for e in want["switchgear"]:
        kv = float(e["vn_kv"]["value"])
        if kv in ratings:
            _declare(e, FIELD, float(f"{ratings[kv] / 1e3:.10g}"))
        if e["id"] in eur:
            _declare(e, PRICE, eur[e["id"]])
    if new != want:
        _refuse(
            "These values could not be written into this library's text. Change them in the equipment library."
        )
    return edited, want


def library_with_ratings(
    project, amps: dict[float, float], prices: dict[str, float] | None = None
) -> str:
    """The text of the project's library with these values, after every check; nothing is written."""
    return _edited(project, amps, prices)[0]


def save_bay_ratings(
    project, amps: dict[float, float], prices: dict[str, float] | None = None
) -> dict:
    """Keep the user's rated current ``{kV: A}`` and price ``{entry id: price}`` per bay in the project's library."""
    text, library = _edited(project, amps, prices)
    ce.save_library(project, text)
    return get_bay_ratings(project, library)
