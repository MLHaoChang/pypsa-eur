# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
A campus file follows a new solve without losing what its user typed
(GridSpine coherence review 2026-12-22, issue 02).

``merge_campus`` is a three-way merge of campus mappings (the value under the
``campus`` key): the *record* (the last draft the app wrote), *mine* (the
campus file now) and the *new* draft of the latest solve. A value of the file
that equals its record is the app's and follows the new draft; any other value
was typed and stays. Every change and every kept difference is a note.

Rules beyond that:

* Elements are matched by ``pypsa_name`` (a unit split by a deployment-unit
  layout by name and id; an element without a name by id), so a renamed
  element keeps its new id and the references of the draft follow it.
* ``GROUPS`` are values that only mean something together: one typed value
  keeps the group.
* A unit's MVA is its MW over the power factor the merged unit states.
* An element the solve newly built is added. One whose bus the file does not
  have, or a unit the user deleted, is refused. A branch the user deleted
  stays out and is noted.
* An element the draft no longer has goes when nothing in it was typed, else
  the merge is refused.
* ``f_hz`` and ``name`` are the file's.
* Without a record (``None``), ``legacy_record`` tells the app's values from
  their tags and from how the draft works them out.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass

from gridspine.producers.campus import (
    GENSET_PF,
    INVERTER_PF,
    LOAD_PF,
    PFE_KW_PER_MVA,
    I0_PERCENT,
    TIE_C,
    TIE_KM,
    TIE_R,
    TIE_X,
    TYPICAL_SK_MVA,
    _trafo_class,
    rated_mva,
    short_names,
)
from gridspine.schema.campus import STANDARD_MVA
from gridspine.schema.contracts import ContractError

SECTIONS = ("buses", "transformers", "cables", "units")
#: What one element of a section is called in a message.
WORD = {
    "buses": "bus",
    "transformers": "transformer",
    "cables": "cable",
    "units": "unit",
}
_RATING = ("p_mw", "s_mva")
_TRAFO = ("sn_mva", "vk_percent", "vkr_percent", "pfe_kw", "i0_percent")
_LINE = ("length_km", "r_ohm_per_km", "x_ohm_per_km", "c_nf_per_km")
_GRID = ("sk_max_mva", "sk_min_mva", "rx_max", "rx_min")
_TIE = ("p_connection_mw", "tie_normally_open")
GROUPS = {
    "units": (_RATING,),
    "transformers": (_TRAFO,),
    "cables": (_LINE,),
    "pcc": (_GRID, _TIE),
}
#: Fields whose kept difference is noted on every run, not only when the draft
#: moved: they are the project's, not a typical value the user improved on.
PROJECT_FIELDS = frozenset(
    ("p_mw", "e_mwh", "sn_mva", "max_i_ka", "length_km", "sk_max_mva", "sk_min_mva")
    + ("p_connection_mw", "bus", "hv_bus", "lv_bus", "from_bus", "to_bus", "vn_kv")
)
#: Per-unit data on the unit's own MVA: typed values of these are noted when it moved.
ON_RATING = ("xd_pp", "k_sc", "rx_sc")
_BUS_REFS = ("bus", "hv_bus", "lv_bus", "from_bus", "to_bus")
_IDENTITY = ("pypsa_name", "pypsa_share")
_MISSING = object()


@dataclass
class CampusMerge:
    """``campus``: the merged mapping; ``record``: what to keep as the next
    record; ``notes``: ``{what, section, id, name, field, from, to}`` dicts.
    ``what``: ``updated``, ``added``, ``removed``, ``kept``, ``left_out`` (a
    branch the user deleted), ``dropped`` (a typed value the new control mode
    does not take), ``check`` (typed data on an MVA that moved)."""

    campus: dict
    record: dict
    notes: list


class CampusMergeRefused(ContractError):
    """The campus file cannot follow the solve; the message names each element."""


def _tagged(v) -> bool:
    return isinstance(v, dict) and set(v) == {"value", "source"}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _same(a, b) -> bool:
    """Equal, numbers to 1e-9 relative. A changed source tag is a change."""
    if a is _MISSING or b is _MISSING:
        return a is b
    if _num(a) and _num(b):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _plain(v):
    if v is _MISSING:
        return None
    return v["value"] if _tagged(v) else v


def _get(d, f):
    return d.get(f, _MISSING)


def _put(d, f, v):
    if v is _MISSING:
        d.pop(f, None)
    else:
        d[f] = copy.deepcopy(v)


def _name(eid, el) -> str:
    return str(el.get("pypsa_name") or eid)


def _key(eid, el):
    name = el.get("pypsa_name")
    if name is None:
        return ("id", eid)
    return ("share", name, eid) if "pypsa_share" in el else ("name", name)


def _by_key(section) -> dict:
    out = {}
    for eid, el in section.items():
        out.setdefault(_key(eid, el), []).append(eid)
    return out


def _elements(campus, section) -> dict:
    return campus.get(section) or {}


def _relabel(campus, mine) -> dict:
    """``campus`` (a draft or a record) with the ids of ``mine`` for every
    element the two share, and its references with them. An id that ``mine``
    gives to another element is replaced by a free one."""
    out = copy.deepcopy(campus)
    maps = {}
    branch_ids = {
        i for s in ("transformers", "cables", "units") for i in _elements(mine, s)
    }
    taken = {
        "buses": set(_elements(mine, "buses")) | {mine["pcc"]["bus"]},
        "branch": set(branch_ids),
    }
    for section in SECTIONS:
        have = _by_key(_elements(mine, section))
        used = taken["buses" if section == "buses" else "branch"]
        idmap = {}
        for eid, el in _elements(out, section).items():
            ids = have.get(_key(eid, el))
            if ids:
                idmap[eid] = ids[0]
            elif eid in used:
                idmap[eid] = short_names([eid], used)[0]
                used.add(idmap[eid])
            else:
                idmap[eid] = eid
                used.add(eid)
        maps[section] = idmap
        if section in out:
            out[section] = {idmap[e]: el for e, el in out[section].items()}
    buses = {**maps["buses"], out["pcc"]["bus"]: mine["pcc"]["bus"]}
    out["pcc"]["bus"] = mine["pcc"]["bus"]
    for section in ("transformers", "cables", "units"):
        for el in _elements(out, section).values():
            for ref in _BUS_REFS:
                if ref in el:
                    el[ref] = buses.get(el[ref], el[ref])
    units = maps["units"]
    lists = [(u.get("island") or {}, "it_load") for u in _elements(out, "units").values()]
    for block, f in [*lists, (out.get("island") or {}, "ride_through_storage")]:
        if f in block:
            block[f] = [units.get(i, i) for i in block[f]]
    return out


def _merge_fields(mine, base, new, groups, note):
    """Merge one element's fields into ``mine``. A group follows only when
    none of its values was typed."""
    grouped = {f for g in groups for f in g}
    singles = [(f,) for f in dict.fromkeys([*new, *base]) if f not in grouped]
    for group in [*groups, *singles]:
        moved = [f for f in group if not _same(_get(mine, f), _get(new, f))]
        if not moved:
            continue
        if any(not _same(_get(mine, f), _get(base, f)) for f in moved):
            for f in moved:
                if f in PROJECT_FIELDS or not _same(_get(new, f), _get(base, f)):
                    note("kept", f, _get(mine, f), _get(new, f))
            continue
        for f in moved:
            old = _get(mine, f)
            _put(mine, f, _get(new, f))
            note("updated", f, old, _get(new, f))


def _merge_block(mine, base, new, note):
    """Merge an island block or the island requirements into ``mine`` (all
    three mappings): field by field, a nested mapping (the frequency limits)
    by its own fields. A typed control mode keeps the block; a new one drops
    the typed fields it does not take."""
    m, b, n = (_get(d, "control") for d in (mine, base, new))
    if not _same(m, n):
        if not _same(m, b):
            note("kept", "control", m, n)
            return
        for f in [f for f in mine if f not in new]:
            if not _same(mine[f], _get(base, f)):
                note("dropped", f, mine[f], _MISSING)
            del mine[f]
    for f in dict.fromkeys([*new, *base]):
        m, b, n = _get(mine, f), _get(base, f), _get(new, f)
        if _same(m, n):
            continue
        if all(isinstance(v, dict) and not _tagged(v) for v in (m, n)):
            _merge_block(
                m,
                b if isinstance(b, dict) else {},
                n,
                lambda what, g, old, now, f=f: note(what, f"{f}.{g}", old, now),
            )
        elif _same(m, b):
            _put(mine, f, n)
            note("updated", f, m, n)
        else:
            note("kept", f, m, n)


def _merge_island(mine, base, new, note):
    m, b, n = (_get(d, "island") for d in (mine, base, new))
    if _same(m, n):
        return
    if isinstance(m, dict) and isinstance(n, dict):
        _merge_block(m, b if isinstance(b, dict) else {}, n, note)
    elif _same(m, b):
        _put(mine, "island", n)
        note("updated", "island", m, n)
    else:
        note("kept", "island", m, n)


def _untouched(el, base) -> bool:
    return base is not None and all(
        _same(_get(el, f), _get(base, f)) for f in {*el, *base} - set(_IDENTITY)
    )


def _without(el, *fields) -> dict:
    return {f: v for f, v in el.items() if f not in fields}


def _rated(el) -> bool:
    return "s_mva" in el and "p_mw" in el


def merge_campus(record: dict | None, mine: dict, new: dict) -> CampusMerge:
    """See the module docstring. The inputs are not changed. Raises
    ``CampusMergeRefused`` naming every element that stands in the way."""
    out = copy.deepcopy(mine)
    new = _relabel(new, mine)
    base = (
        legacy_record(mine, new) if record is None else _relabel(record, mine)
    )
    notes, refusals = [], []

    def noter(section, eid, name):
        def note(what, field=None, old=_MISSING, now=_MISSING):
            notes.append(
                {
                    "what": what,
                    "section": section,
                    "id": eid,
                    "name": name,
                    "field": field,
                    "from": _plain(old),
                    "to": _plain(now),
                }
            )

        return note

    note = noter("pcc", mine["pcc"]["bus"], _name(mine["pcc"]["bus"], mine["pcc"]))
    pcc = [_without(c["pcc"], *_IDENTITY) for c in (base, new)]
    _merge_fields(out["pcc"], *pcc, GROUPS["pcc"], note)

    # What went, first: a removed bus must not take a new element.
    for section in reversed(SECTIONS):
        news, bases = _elements(new, section), _elements(base, section)
        for eid, el in list(_elements(out, section).items()):
            if eid in news or eid not in bases:
                continue  # still there, or the user's own element
            if _untouched(el, bases[eid]):
                del out[section][eid]
                noter(section, eid, _name(eid, el))("removed")
            else:
                refusals.append(
                    f"{WORD[section]} {_name(eid, el)} is no longer in the solved project, but its data in "
                    "the campus file was typed by you: remove it from the campus file"
                )
    for section in SECTIONS:
        news, bases = _elements(new, section), _elements(base, section)
        shared = {
            i
            for ids in _by_key(_elements(mine, section)).values()
            if len(ids) > 1
            for i in ids
        }
        for eid, el in news.items():
            note = noter(section, eid, _name(eid, el))
            target = _elements(out, section).get(eid)
            if target is None:
                _add(section, eid, el, record is not None and eid in bases, out, note, refusals)
                continue
            if eid in shared:  # the user drew one element as several
                note("kept", None, _MISSING, _MISSING)
                continue
            was = bases.get(eid, {})
            if section == "units" and not _same(target.get("kind"), el.get("kind")):
                if not _untouched(target, bases.get(eid)):
                    refusals.append(
                        f"unit {_name(eid, el)} is a {target.get('kind')} in the campus file and a "
                        f"{el.get('kind')} in the solved project, and you typed data for it: change its kind "
                        "in the campus file"
                    )
                    continue
                note("updated", "kind", target["kind"], el["kind"])
                out[section][eid] = copy.deepcopy(el)
                continue
            before = _get(target, "s_mva")
            if section == "units":
                _merge_island(target, was, el, note)
                if _rated(el):  # the new MW over the power factor the merged unit states
                    mva = rated_mva({**target, "p_mw": el["p_mw"]})
                    el["s_mva"] = {**el["s_mva"], "value": mva}
            drop = (*_IDENTITY, "island")
            _merge_fields(
                target, _without(was, *drop), _without(el, *drop), GROUPS.get(section, ()), note
            )
            if section == "units" and not _same(before, _get(target, "s_mva")):
                for f in ON_RATING:
                    if f in target and f in el and not _same(target[f], el[f]):
                        note("check", f, target[f], el[f])
    if isinstance(out.get("island"), dict) and isinstance(new.get("island"), dict):
        note = noter("island", "island", "island requirements")
        _merge_block(out["island"], base.get("island") or {}, new["island"], note)
    else:
        _merge_island(out, base, new, noter("island", "island", "island requirements"))
    if refusals:
        raise CampusMergeRefused("; ".join(refusals))
    for section in ("cables", "transformers"):
        if section not in mine and not out.get(section):
            out.pop(section, None)
    for f in ("f_hz", "name"):
        _put(new, f, _get(mine, f))
    return CampusMerge(campus=out, record=new, notes=notes)


def _add(section, eid, el, deleted, out, note, refusals):
    """A drafted element the campus file does not have."""
    word, name = WORD[section], _name(eid, el)
    if deleted and section != "units":
        note("left_out")
        return
    if deleted:
        refusals.append(
            f"the solve built {word} {name} ({_plain(el['p_mw']):.4g} MW), which you removed from the campus file: "
            "add it back"
        )
        return
    if section == "buses":
        refusals.append(f"bus {name} is new in the solved project and not in the campus file: add it")
        return
    buses = set(_elements(out, "buses")) | {out["pcc"]["bus"]}
    missing = [el[r] for r in _BUS_REFS if r in el and el[r] not in buses]
    if missing:
        refusals.append(
            f"the solve built {word} {name}, but its bus {', '.join(map(str, missing))} is not in the campus "
            "file: add the bus"
        )
        return
    out.setdefault(section, {})[eid] = copy.deepcopy(el)
    note("added", "p_mw" if section == "units" else None, _MISSING, _get(el, "p_mw"))


# ── a campus file from before the record ────────────────────────────────────


def _assumed(el, *fields) -> bool:
    return all(_tagged(el.get(f)) and el[f]["source"] == "assumed" for f in fields)


def _app_rating(el) -> bool:
    """The MW and MVA are a draft's: tagged assumed, and the MVA the MW over
    the draft's constant or over the power factor the unit states."""
    if "s_mva" not in el:
        return _assumed(el, "p_mw") and _same(_get(el, "pf"), {"value": LOAD_PF, "source": "assumed"})
    if not _assumed(el, *_RATING):
        return False
    p, s = el["p_mw"]["value"], el["s_mva"]["value"]
    try:
        return _same(s, p / (GENSET_PF if el.get("kind") == "genset" else INVERTER_PF)) or _same(s, rated_mva(el))
    except (ContractError, KeyError, TypeError):
        return False


def _app_trafo(el) -> bool:
    if not _assumed(el, *_TRAFO):
        return False
    sn = el["sn_mva"]["value"]
    if not any(_same(sn, s) for s in STANDARD_MVA):
        return False
    vk, vkr = _trafo_class(sn)
    want = (sn, vk, vkr, PFE_KW_PER_MVA * sn, I0_PERCENT)
    return all(_same(el[f]["value"], w) for f, w in zip(_TRAFO, want))


def _app_tie(el) -> bool:
    return _assumed(el, *_LINE) and all(
        _same(el[f]["value"], w) for f, w in zip(_LINE, (TIE_KM, TIE_R, TIE_X, TIE_C))
    )


def _app_grid(pcc) -> bool:
    if not _assumed(pcc, *_GRID):
        return False
    sk, low, rx, rx_low = (pcc[f]["value"] for f in _GRID)
    return _same(sk, low) and _same(rx, rx_low) and any(
        _same(sk, s) and _same(rx, r) for _, s, r in TYPICAL_SK_MVA
    )


def _legacy_block(mine, new) -> dict:
    """The settings win, unless the file states a value it measured or read
    from a datasheet where the settings assume one."""
    out = {}
    for f, m in mine.items():
        n = _get(new, f)
        if _tagged(m):
            typed = m["source"] != "assumed" and (not _tagged(n) or n["source"] == "assumed")
        elif isinstance(m, dict) and isinstance(n, dict):
            out[f] = _legacy_block(m, n)
            continue
        else:
            typed = False
        if not typed:
            out[f] = m
    return out


def _app_fields(section, el, now) -> tuple:
    """The fields of one element that are the app's, before its island block."""
    if section == "units" and _app_rating(el):
        return tuple(f for f in (*_RATING, "pf", "e_mwh") if f in el and _assumed(el, f))
    if section == "transformers" and _app_trafo(el):
        return _TRAFO
    if section == "cables":
        drafted = now is not None and _assumed(el, *_LINE) and all(_same(el[f], _get(now, f)) for f in _LINE)
        if drafted or _app_tie(el):
            return (*_LINE, *(("max_i_ka",) if _assumed(el, "max_i_ka") else ()))
    return ()


def legacy_record(mine: dict, new: dict) -> dict:
    """A record for a campus file that has none: each element of ``mine`` with
    only the values that are the app's (module docstring). ``new`` is the new
    draft with the ids of ``mine``. An element the draft no longer has is the
    app's when its rating is and it holds only assumed values."""
    out = {"pcc": {f: mine["pcc"][f] for f in _GRID} if _app_grid(mine["pcc"]) else {}}
    for section in SECTIONS:
        out[section] = {}
        for ids in _by_key(_elements(mine, section)).values():
            if len(ids) > 1:
                continue  # the user drew one element as several
            (eid,) = ids
            el, now = mine[section][eid], _elements(new, section).get(eid)
            fields = _app_fields(section, el, now)
            if now is None:
                if "pypsa_name" not in el:
                    continue  # the user's own element
                assumed = all(not _tagged(v) or v["source"] == "assumed" for v in el.values())
                whole = assumed and (fields or section == "buses")
                out[section][eid] = copy.deepcopy(el) if whole else {}
                continue
            out[section][eid] = {f: copy.deepcopy(el[f]) for f in fields}
            if isinstance(el.get("island"), dict):
                out[section][eid]["island"] = _legacy_block(el["island"], now.get("island") or {})
    if isinstance(mine.get("island"), dict):
        out["island"] = _legacy_block(mine["island"], new.get("island") or {})
    return copy.deepcopy(out)
