# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The rated current of a switchgear bay as a project input (owner decision BAY-RATING-1).

The value lives in the project's asset library (``i_rated_ka`` of its switchgear, one per voltage level), which the
study buys from and prices with. So a change is in the bay counts, the schedule and the investment of the next run,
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
#: The source tag of a value the user typed.
DECLARED = "declared"
FIELD = "i_rated_ka"


def _by_level(library: dict) -> dict[float, list]:
    out: dict[float, list] = {}
    for e in library["switchgear"]:
        out.setdefault(float(e["vn_kv"]["value"]), []).append(e)
    return out


def _dir(project):
    """The project's campus folder, which a read does not create."""
    return ce.project_registry.project_dir(project) / ce.SUBDIR


def _library(project) -> dict:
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


def _level(kv: float, entries: list, shipped: list) -> dict:
    rated = [e.get(FIELD) for e in entries]
    amps = {None if r is None else round(r["value"] * 1e3, 6) for r in rated}
    default = {round(e[FIELD]["value"] * 1e3, 6) for e in shipped if FIELD in e}
    prices = [e["capex_eur"]["value"] for e in entries]
    one = amps.pop() if len(amps) == 1 else None
    return {
        "vn_kv": kv,
        # None: no rated current, or not the same one in every entry of this voltage
        "i_rated_a": one,
        "source": rated[0]["source"] if one is not None else None,
        "differs": bool(amps),  # one value alone was taken out above
        "price_eur_per_bay": [min(prices), max(prices)],
        # the prices are still the shipped ones, for a rating that is now "higher" or "lower"; else None
        "price_unchanged": None
        if one is None
        or default in (set(), {one})
        or {e["id"]: e["capex_eur"]["value"] for e in shipped}
        != {e["id"]: e["capex_eur"]["value"] for e in entries}
        else "higher"
        if one > min(default)
        else "lower",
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


def library_levels(project, library: dict | None = None) -> list[dict]:
    """Every voltage of the library a study buys from, whether the campus has it or not. ``library``: that one, when
    it is loaded already."""
    library = _by_level(library or _library(project))
    shipped = _by_level(ce.cs.load_asset_library(ce.cs.ASSET_LIBRARY_PATH))
    return [
        _level(kv, entries, shipped.get(kv, []))
        for kv, entries in sorted(library.items(), reverse=True)
    ]


def get_bay_ratings(project, library: dict | None = None) -> dict:
    """``{levels, not_priced_kv}``: the rated current and price of a bay per voltage of the campus (of the library
    when there is no campus file), and the campus voltages the library has no switchgear for."""
    ce.require_capacity_expansion(project)
    levels = library_levels(project, library)
    campus = _campus_levels(_dir(project))
    if campus is None:
        return {"levels": levels, "not_priced_kv": []}
    return {
        "levels": [x for x in levels if x["vn_kv"] in campus],
        "not_priced_kv": sorted(campus - {x["vn_kv"] for x in levels}, reverse=True),
    }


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


def _keys(node: yaml.MappingNode) -> dict:
    return {k.value: (k, v) for k, v in node.value}


def _with_ratings(text: str, amps: dict[float, float]) -> str:
    """The library ``text`` with these ratings, everything else as the user wrote it: YAML's own positions say where."""
    root = _keys(yaml.compose(text, Loader=yaml.SafeLoader))
    edits = []  # (start, end, new text)
    for node in root["switchgear"][1].value:
        entry = _keys(node)
        kv = float(_keys(entry["vn_kv"][1])["value"][1].value)
        if kv not in amps:
            continue
        new = f"{amps[kv] / 1e3:.10g}"
        if FIELD in entry:
            tag = _keys(entry[FIELD][1])
            words = {"value": new, "source": DECLARED, "note": '"typed by the user"'}
            edits += [
                (v.start_mark.index, v.end_mark.index, words[k])
                for k, (_, v) in tag.items()
            ]
        else:  # before the entry's first field
            at = node.value[0][0].start_mark
            gap = ", " if node.flow_style else "\n" + " " * at.column
            field = f"{FIELD}: {{value: {new}, source: {DECLARED}}}{gap}"
            edits.append((at.index, at.index, field))
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def _edited(project, amps: dict[float, float]) -> tuple[str, dict]:
    """The project's library with these ratings, as text and as loaded, after every check."""
    ce.require_capacity_expansion(project)
    want = _library(project)
    text = ce.effective_library(_dir(project)).read_text()
    levels = _by_level(want)
    if not amps:
        _refuse("Give a rated current per switchgear bay for at least one voltage.")
    checked = {}
    for kv, a in amps.items():
        if float(kv) not in levels:
            _refuse(f"The asset library has no switchgear at {kv:g} kV.")
        checked[float(kv)] = _checked(kv, a)
    try:
        new = yaml.safe_load(edited := _with_ratings(text, checked))
    except (KeyError, TypeError, ValueError, yaml.YAMLError):
        new = None  # two entries share one text by a YAML alias or merge key, or a number is written another way
    for e in want["switchgear"]:
        kv = float(e["vn_kv"]["value"])
        if kv in checked:
            had_note = "note" in e.get(FIELD, {})
            e[FIELD] = {"value": float(f"{checked[kv] / 1e3:.10g}"), "source": DECLARED}
            if had_note:
                e[FIELD]["note"] = "typed by the user"
    if new != want:
        _refuse(
            "The rated current could not be written into this library's text. Change it in the equipment library."
        )
    return edited, want


def library_with_ratings(project, amps: dict[float, float]) -> str:
    """The text of the project's library with these ratings, after every check; nothing is written."""
    return _edited(project, amps)[0]


def save_bay_ratings(project, amps: dict[float, float]) -> dict:
    """Keep the user's rated current per bay, ``{kV: A}``, in the project's asset library."""
    text, library = _edited(project, amps)
    ce.save_library(project, text)
    return get_bay_ratings(project, library)
