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
  element keeps its new id and the references of the draft follow it. A
  cable or transformer that stands for several links (``pypsa_names``) is
  matched by any of them, and takes the project's list when its own was the
  app's: two elements that the project now calls one connection become one.
* ``GROUPS`` are values that only mean something together: one typed value
  keeps the group.
* A unit's MVA is its MW over the power factor the merged unit states.
* An element the solve newly built is added. Refused by name: one whose bus
  the file does not have, one the user deleted, and a branch beside one of
  the file that the project does not know (the path would count twice).
* A typed kind stays, and the unit then has that kind's fields: its size
  follows the solve, its short-circuit data and island block are the file's.
  Refused by name when the project's kind changed too, without a record, where
  nothing says which one moved, and when the solved hours of the project's kind
  cannot be read as the typed one's (``_same_hours``) or take power.
* A unit the user drew in shares stays as drawn, unless the app had split it.
* Without a record nothing says what is new. A file that holds a rating of the
  app gets the units and branches whose buses it has, and what it cannot take
  is left out and named at every run. A file without such a rating was written
  by hand: nothing is added to it or removed from it, and it is never refused;
  what it lacks is left out and named, and a project that cannot be drafted
  leaves it as it is (``follow_solve``).
* ``names`` go with the record. ``left_out``: what the file goes without, until
  it has the element or the project no longer does. ``restored``: what a file
  without a record was given. It may have been removed on purpose, so it is
  left out, not refused, when the user removes it (CAMPUS-NEW-UNIT-2).
* The file cannot say that a branch is open, except for the whole connection
  (``pcc.tie_normally_open``). A new branch that never conducts is left out,
  of the record too, so it is added once it conducts; one of the file that
  the solve opens stays and counts as closed. Both are named at every run.
* An element the draft no longer has goes when nothing in it was typed, else
  the merge is refused. A unit that the project still has, but the solve did
  not build (``unbuilt``), stays with its typed data and is named: the study
  counts it out of service.
* A bus, transformer or cable that a switch or an interlock names never goes:
  refused by name. A new branch beside a switch is refused like one beside a
  branch.
* A source tag that only another version of the draft would write (``assumed``
  for a value that now names the project) is no change, and stays.
* The ``load_kind`` of a load that is in the file stays, also none, and with it
  the default power factor that goes by the kind. A load that comes has the
  draft's.
* The island blocks of units the file already has, and the island
  requirements, stay as they are (issue 03): only the lists of units in them
  (``ride_through_storage``, ``it_load``) follow a unit added or removed.
* ``f_hz`` and ``name`` are the file's.
* Without a record (``None``), ``legacy_record`` tells the app's values from
  their tags and from how the draft works them out. It holds no island block
  of a unit that stays: nothing says who wrote it.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass

from gridspine.ingest.campus import LOAD_KIND, LOAD_KINDS, build_campus, campus_f_hz
from gridspine.ingest.load_pf import default_load_pf
from gridspine.producers.campus import (
    _SERIES,
    GENSET_PF,
    I0_PERCENT,
    INVERTER_PF,
    PFE_KW_PER_MVA,
    TIE_C,
    TIE_KM,
    TIE_R,
    TIE_X,
    TYPICAL_SK_MVA,
    _find,
    _injection,
    _never_conducts,
    _trafo_class,
    balance_note,
    campus_hourly,
    draft_campus,
    links_of,
    not_built,
    rated_mva,
    short_names,
    units_by_pypsa_name,
)
from gridspine.schema.campus import STANDARD_MVA
from gridspine.schema.contracts import ContractError
from gridspine.schema.sources import ASSUMED, PROJECT, WRITTEN_BY_DRAFT
from gridspine.schema.switches import BLOCKS as SWITCH_BLOCKS

SECTIONS = ("buses", "transformers", "cables", "units")
#: The unit kinds in the app's words (``equipment_schedule.KIND_LABELS``).
KIND_WORDS = {
    "genset": "genset",
    "bess": "battery storage",
    "ups": "UPS",
    "fuel_cell": "fuel cell",
    "pv": "solar PV",
    "wind": "wind",
    "load": "load",
}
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
GROUPS = {
    "units": (_RATING,),
    "transformers": (_TRAFO,),
    "cables": (_LINE,),
    "pcc": (_GRID,),
}
#: Fields whose kept difference is noted on every run, not only when the draft
#: moved: they are the project's, not a typical value the user improved on.
PROJECT_FIELDS = frozenset(
    ("p_mw", "e_mwh", "sn_mva", "max_i_ka", "length_km", "sk_max_mva", "sk_min_mva")
    + ("p_connection_mw", "bus", "hv_bus", "lv_bus", "from_bus", "to_bus", "vn_kv")
    + ("kind",)
)
#: Per-unit data on the unit's own MVA: typed values of these are noted when it moved.
ON_RATING = ("xd_pp", "k_sc", "rx_sc")
#: A solved MW is over a typed rating beyond this: the solver's own tolerance.
ABOVE_TOL_MW = 1e-3
_BUS_REFS = ("bus", "hv_bus", "lv_bus", "from_bus", "to_bus")
_BRANCHES = ("transformers", "cables")
_LINKS = ("pypsa_name", "pypsa_names")
_IDENTITY = (*_LINKS, "pypsa_share")
#: The source of a load's kind that the app filled in from the project's template (never ``user``).
_TEMPLATE = "template"
_MISSING = object()


@dataclass
class CampusMerge:
    """
    ``campus``: the merged mapping; ``record``: what to keep as the next
    record; ``notes``: ``{what, section, id, name, field, from, to}`` dicts.
    ``what``: ``updated``, ``added``, ``removed``, ``kept``, ``check`` (typed
    data on an MVA that moved), ``left_out``, ``left_open``, ``counted_closed``,
    ``not_built`` (a typed unit that the solve did not build), ``unprotected`` (``to``: the loads of a UPS that the file does not have),
    ``not_compared`` (``follow_solve``). ``from`` of ``removed`` is a unit's kind.
    ``names``: ``{left_out, restored}``, each ``{section: names}``.
    """

    campus: dict
    record: dict
    notes: list
    names: dict


class SplitMoved(ContractError):
    """The campus file splits a unit otherwise than the project's layout does."""


class CampusMergeRefused(ContractError):
    """The campus file cannot follow the solve; the message names each element."""


def _tagged(v) -> bool:
    return isinstance(v, dict) and set(v) == {"value", "source"}


def _by_draft(v) -> bool:
    """The tagged value ``v`` has a source that a draft writes itself."""
    return isinstance(v["source"], str) and v["source"] in WRITTEN_BY_DRAFT


def _same(a, b) -> bool:
    """Equal, numbers to 1e-9 relative. A changed source tag is a change."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        try:
            return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
        except OverflowError:  # an integer no float holds
            return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _as_drafted(a, b) -> bool:
    """``_same``, but a tag for another that only a draft writes is no change."""
    if isinstance(a, dict) and isinstance(b, dict) and set(a) == set(b):
        if _tagged(a) and _by_draft(a) and _by_draft(b):
            return _same(a["value"], b["value"])
        return all(_as_drafted(a[k], b[k]) for k in a)
    return _same(a, b)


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
    return ", ".join(links_of(el)) or str(eid)


def _splits(section) -> set:
    """The project's elements that ``section`` holds in shares."""
    return {el.get("pypsa_name") for el in section.values() if "pypsa_share" in el}


def _keys(eid, el, splits) -> list:
    """What an element is matched by; several for a branch that stands for several links."""
    names = links_of(el)
    if not names:
        return [("id", eid)]
    return [("share", x, eid) if x in splits else ("name", x) for x in names]


def _by_key(section, splits) -> dict:
    """
    The ids of ``section`` by what they are matched by. ``splits`` are those of
    the draft or record it is matched with: a unit that one does not split
    is one element there, also when the user drew it in shares.
    """
    out = {}
    for eid, el in section.items():
        for key in _keys(eid, el, splits):
            out.setdefault(key, []).append(eid)
    return out


def _is_load(el) -> bool:
    return el.get("kind") == "load"


def _drawn_as_several(section, drafted) -> set:
    """
    The ids of ``section`` that share a name of the project, where the draft's
    section ``drafted`` has fewer of it: a load and a generator, or a line and
    a link, may have one name.
    """
    splits = _splits(drafted)

    def named(elements):
        parts = [
            {i: x for i, x in elements.items() if _is_load(x) is y}
            for y in (True, False)
        ]
        return [_by_key(part, splits) for part in parts]

    return {
        i
        for mine, new in zip(named(section), named(drafted))
        for key, ids in mine.items()
        if len(ids) > max(1, len(new.get(key, ())))
        for i in ids
    }


def _matched(elements, have, splits) -> dict:
    """
    ``{id in elements: id in have}`` of the elements the two share, each once:
    a load with a load first, and of several the one with the same id.
    """
    keys, out = _by_key(have, splits), {}
    for loads_apart in (True, False):
        for eid, el in elements.items():
            if eid in out:
                continue
            ids = [
                i
                for k in _keys(eid, el, splits)
                for i in keys.get(k, ())
                if i not in out.values()
                and (not loads_apart or _is_load(have[i]) == _is_load(el))
            ]
            if ids:
                out[eid] = eid if eid in ids else ids[0]
    return out


def _elements(campus, section) -> dict:
    return campus.get(section) or {}


def _relabel(campus, mine) -> dict:
    """
    ``campus`` (a draft or a record) with the ids of ``mine`` for every
    element the two share, and its references with them. An id that ``mine``
    gives to another element is replaced by a free one.
    """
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
        splits = _splits(_elements(out, section))
        used = taken["buses" if section == "buses" else "branch"]
        idmap = _matched(_elements(out, section), _elements(mine, section), splits)
        for eid in _elements(out, section):
            if eid in idmap:
                continue
            if eid in used:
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
    lists = [
        (u.get("island") or {}, "it_load") for u in _elements(out, "units").values()
    ]
    for block, f in [*lists, (out.get("island") or {}, "ride_through_storage")]:
        if f in block:
            block[f] = [units.get(i, i) for i in block[f]]
    return out


def _merge_fields(mine, base, new, groups, note, by_hand=False):
    """
    Merge one element's fields into ``mine``. A group follows only when
    none of its values was typed. A file written ``by_hand`` gets no field that
    it lacks.
    """
    if by_hand:
        new = {f: v for f, v in new.items() if f in mine}
    grouped = {f for g in groups for f in g}
    singles = [(f,) for f in dict.fromkeys([*new, *base]) if f not in grouped]
    for group in [*groups, *singles]:
        moved = [f for f in group if not _as_drafted(_get(mine, f), _get(new, f))]
        if any(not _as_drafted(_get(mine, f), _get(base, f)) for f in moved):
            for f in moved:
                if _same(_plain(_get(mine, f)), _plain(_get(new, f))):
                    continue  # the user changed only its source
                if f in PROJECT_FIELDS or not _same(_get(new, f), _get(base, f)):
                    note("kept", f, _get(mine, f), _get(new, f))
            continue
        for f in moved:
            old = _get(mine, f)
            _put(mine, f, _get(new, f))
            note("updated", f, old, _get(new, f))


def _all_drafted(v) -> bool:
    """No value in ``v``, however deep, has a source that a draft does not write."""
    if _tagged(v):
        return _by_draft(v) or v["source"] == _TEMPLATE
    return all(map(_all_drafted, v.values())) if isinstance(v, dict) else True


def _untouched(el, base) -> bool:
    if base is None:
        return False
    skip = set(_IDENTITY)
    if "island" not in base and _all_drafted(el.get("island")):
        skip.add("island")  # a legacy record holds no island block
    return all(_as_drafted(_get(el, f), _get(base, f)) for f in {*el, *base} - skip)


def _users_kind(el) -> bool:
    """The load's kind is one a person gave it: plain text, or the source ``user``."""
    kind = el.get(LOAD_KIND)
    return kind is not None and not (
        isinstance(kind, dict) and kind.get("source") == _TEMPLATE
    )


def _assumed_pf(el) -> bool:
    return _tagged(el.get("pf")) and el["pf"]["source"] == ASSUMED


def _named_by_switches(campus) -> dict:
    """``{bus or branch id: the switch or interlock that names it}``."""
    out = {}
    for block in SWITCH_BLOCKS:
        for name, x in _elements(campus, block).items():
            for ref in (*_switch_buses(x), *x.get("members", ())):
                out.setdefault(ref, name)
    return out


def _switch_buses(switch) -> tuple:
    ends = [switch[f] for f in ("from_bus", "to_bus", "load_bus") if f in switch]
    return (*ends, *switch.get("source_buses", ()))


def _follow_links(target, was, el, app_made, note) -> None:
    """The project links a branch of the file stands for become the draft's, unless they were typed."""
    now = links_of(el)
    have = links_of(target)
    if set(have) == set(now) or not have:
        return
    if app_made and set(links_of(was) or have) == set(have):
        for f in _LINKS:
            _put(target, f, _get(el, f))
    note(
        "updated" if links_of(target) == now else "kept",
        "pypsa_names",
        ", ".join(have),
        ", ".join(now),
    )


def _ends(el) -> frozenset:
    return frozenset(el[r] for r in _BUS_REFS if r in el)


def _unit_lists(campus):
    """``(owner, block, field)`` of every list of unit ids in the island data."""
    for uid, u in _elements(campus, "units").items():
        if "it_load" in (u.get("island") or {}):
            yield uid, u["island"], "it_load"
    if "ride_through_storage" in (campus.get("island") or {}):
        yield None, campus["island"], "ride_through_storage"


def _follow_lists(campus, drafted, added, removed, refusals):
    """
    Take the units the merge removed out of the island lists of
    ``campus``, and put in those it added where the draft lists them
    (``drafted``: ``{(owner, field): ids}``).
    """
    for owner, block, f in _unit_lists(campus):
        if owner in added:
            continue  # the draft's own block
        have = [i for i in block[f] if i not in removed]
        have += [i for i in drafted.get((owner, f), ()) if i in added and i not in have]
        if f == "it_load" and not have:
            refusals.append(
                f"The UPS “{owner}” protects only loads that are no longer in the solved project. Remove it from "
                "the campus file, or name the loads it protects."
            )
        if f == "ride_through_storage" and not have:
            left = [
                f"“{uid}”"
                for uid, u in _elements(campus, "units").items()
                if u.get("kind") == "bess"
            ]
            if not left:
                del block[f]  # as a draft without a battery
                continue
            gone = ", ".join(f"“{i}”" for i in block[f])
            refusals.append(
                f"The latest solve no longer builds {gone}, the only storage of ride_through_storage in the campus "
                f"file. Without that list {' and '.join(left)} would ride through too. Name there the storage that does."
            )
            continue
        block[f] = have


def _without(el, *fields) -> dict:
    return {f: v for f, v in el.items() if f not in fields}


def _same_hours(a, b) -> bool:
    """
    Solved hours of the one kind can stand for the other's: both are read
    from one table of the project, and both only deliver. A load, a UPS and a
    battery also take power, or hold energy, so none of them is another kind.
    """
    return not {a, b} & {"load", "ups", "bess"} and any(
        a in kinds and b in kinds for _, _, kinds in _SERIES
    )


def _under_kind(target, was, el) -> tuple:
    """
    ``(was, el)`` as far as they hold for a unit whose kind the user typed:
    its bus and its size, with the MVA over the power factor of ``target``.
    """
    was, el = ({f: c[f] for f in ("bus", *_RATING) if f in c} for c in (was, el))
    if _same(target["s_mva"]["value"], rated_mva(target)):
        was["s_mva"] = target["s_mva"]  # the app's own, at this kind
    return was, el


_NOT_READ = "the checks cannot read its solved hours as those of the kind in the file"
_TAKES_POWER = "it takes power in some of its solved hours"


def _refuse_kind(name, mine, now, why) -> str:
    return (
        f"The kind of “{name}” is {kind_word(mine)} in the campus file and {kind_word(now)} in the solved project, "
        f"and {why}. Change its kind in the campus file."
    )


def merge_campus(
    record: dict | None,
    mine: dict,
    new: dict,
    open_ties=frozenset(),
    names=None,
    unbuilt=frozenset(),
    project=frozenset(),
) -> CampusMerge:
    """
    See the module docstring. ``open_ties`` are the project's branches that
    never conduct (``campus._never_conducts``); ``names`` are the last merge's,
    which go with ``record``; ``unbuilt`` are the names of the units the project
    has and the solve did not build; ``project`` are the names of all its
    elements, so that one the user removed, or the merge left out, is still
    known when a solve that did not draft it is followed by one that does. The
    inputs are not changed. Raises
    ``CampusMergeRefused`` naming every element that stands in the way.
    """
    out = copy.deepcopy(mine)
    new = _relabel(new, mine)
    for section in SECTIONS:
        out[section] = out.get(section) or {}
    by_hand = record is None and written_by_hand(mine)
    if by_hand:
        base = {"pcc": {}}
    elif record is None:
        base = legacy_record(mine, new)
    else:
        base = _relabel(record, mine)
    names = names or {}
    drafted = {(owner, f): block[f] for owner, block, f in _unit_lists(new)}
    notes, refusals = [], []
    added, removed, left_open = set(), set(), []
    known = {
        x for s in _BRANCHES for b in _elements(new, s).values() for x in links_of(b)
    }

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
    _merge_fields(out["pcc"], *pcc, GROUPS["pcc"], note, by_hand)

    # What went, first: a removed bus must not take a new element.
    switched, stays = _named_by_switches(mine), {}
    for section in reversed(SECTIONS):
        news, bases = _elements(new, section), _elements(base, section)
        for eid, el in list(_elements(out, section).items()):
            if eid in news:
                continue
            links = set(links_of(el))
            joined = [
                x
                for s in _BRANCHES
                for x in _elements(new, s).values()
                if links & set(links_of(x))
            ]
            if section in _BRANCHES and eid in bases and joined and eid not in switched:
                # the project now counts its links and another element's as one connection
                one = _name(eid, joined[0])
                if _untouched(el, bases[eid]):
                    del out[section][eid]
                    removed.add((section, eid))
                    noter(section, eid, _name(eid, el))("removed", None, _MISSING, one)
                else:
                    refusals.append(
                        f"The project now counts “{one}” as one connection, so one element of the campus file stands "
                        f"for it. You typed data for the {WORD[section]} “{_name(eid, el)}”, which is a second one. "
                        "Enter what you need in the first, and remove the second there."
                    )
                continue
            unused = (
                section == "units"
                and not _is_load(el)
                and el.get("pypsa_name") in unbuilt
            )
            if unused and not (eid in bases and _untouched(el, bases[eid])):
                noter(section, eid, _name(eid, el))("not_built", None, el.get("kind"))
                if eid in bases:
                    stays[section, eid] = bases[
                        eid
                    ]  # what is the app's in it follows once it is built
                continue
            if eid not in bases:
                continue  # the user's own element
            if section != "units" and eid in switched:
                refusals.append(
                    f"The latest solve no longer has the {WORD[section]} “{_name(eid, el)}”, but “{switched[eid]}” of "
                    f"the campus file names it. Take it out of “{switched[eid]}” and remove it there."
                )
                continue
            if _untouched(el, bases[eid]):
                del out[section][eid]
                removed.add((section, eid))
                noter(section, eid, _name(eid, el))("removed", None, el.get("kind"))
            else:
                refusals.append(
                    f"The latest solve no longer builds the {WORD[section]} “{_name(eid, el)}”, but you typed data "
                    "for it in the campus file. Remove it there."
                )
        for eid, el in bases.items():
            # removed by the user, and not in this draft: still removed when a later draft has it
            if (
                eid not in news
                and eid not in _elements(mine, section)
                and set(links_of(el)) & set(project)
                and not (section in _BRANCHES and known & set(links_of(el)))
            ):
                stays[section, eid] = el
    if record is None:
        leave = _unrecorded(new, by_hand, out, known, open_ties)
    else:
        leave = _still_left_out(new, base, out, names)
    for section in SECTIONS:
        news, bases = _elements(new, section), _elements(base, section)
        shared = _drawn_as_several(_elements(mine, section), news)
        for eid, el in news.items():
            note = noter(section, eid, _name(eid, el))
            target = _elements(out, section).get(eid)
            if (section, eid) in leave:
                note(
                    "left_out",
                    "p_mw" if section == "units" else None,
                    _MISSING,
                    _get(el, "p_mw"),
                )
                continue
            if target is None:
                deleted = eid in bases
                if _counts_as_closed(section, el, out, open_ties):
                    note("left_open")
                    if not deleted:
                        left_open.append((section, eid))
                    continue
                _add(section, eid, el, deleted, known, out, note, refusals)
                added.add((section, eid))
                continue
            if _counts_as_closed(section, el, out, open_ties):
                note("counted_closed")
            if eid in shared:  # the user drew one element as several
                note("kept", None, _MISSING, _MISSING)
                continue
            was = bases.get(eid, {})
            if (
                not by_hand
                and not _same(target.get("kind"), el.get("kind"))
                and not _same(was.get("kind"), el.get("kind"))  # else it was typed
            ):
                if not _untouched(target, bases.get(eid)):
                    refusals.append(
                        _refuse_kind(
                            _name(eid, el),
                            target.get("kind"),
                            el.get("kind"),
                            "you typed data for it",
                        )
                    )
                    continue
                note("updated", "kind", target["kind"], el["kind"])
                out[section][eid] = copy.deepcopy(el)
                added.add((section, eid))
                removed.add((section, eid))  # of the lists that named the old kind
                continue
            before, data = _get(target, "s_mva"), el
            if section == "units":
                _put(
                    el, "island", _get(was, "island")
                )  # the record's: this block did not follow
            if section == "units" and not by_hand and target["kind"] != el["kind"]:
                kinds = target["kind"], el["kind"]
                if not _same_hours(*kinds):
                    refusals.append(_refuse_kind(_name(eid, el), *kinds, _NOT_READ))
                    continue
                note("kept", "kind", *kinds)
                was, el = _under_kind(target, was, el)
            if "s_mva" in el:
                # the new MW over the power factor the file's unit states
                mva = rated_mva({**target, "p_mw": el["p_mw"]})
                el["s_mva"] = {**el["s_mva"], "value": mva}
            if section in _BRANCHES:
                _follow_links(target, was, el, was and not by_hand, note)
            drop = (*_IDENTITY, "island", LOAD_KIND)
            if section == "units" and not _users_kind(target):
                _put(el, LOAD_KIND, _get(target, LOAD_KIND))
            if _assumed_pf(was) and _assumed_pf(el):  # each the default of its kind
                el["pf"] = dict(was["pf"])
            _merge_fields(
                target,
                _without(was, *drop),
                _without(el, *drop),
                GROUPS.get(section, ()),
                note,
                by_hand,
            )
            if not _same(before, _get(target, "s_mva")):
                for f in ON_RATING:
                    if f in target and not _same(target[f], _get(data, f)):
                        note("check", f, target[f], _get(data, f))
    gone = {eid for s, eid in leave if s == "units"}
    for section, eid in added:
        block = (
            _elements(out, section).get(eid, {}).get("island") or {}
        )  # not there: refused above
        if gone & set(block.get("it_load", ())):
            block["it_load"] = [i for i in block["it_load"] if i not in gone]
            new[section][eid]["island"]["it_load"] = list(block["it_load"])
            if not block["it_load"]:
                refusals.append(
                    f"The latest solve built the UPS “{eid}”, which protects only loads that are not in the campus "
                    "file. Add them there."
                )
    for (owner, f), ids in drafted.items():
        ups = _elements(out, "units").get(owner)
        if ups is not None and (lacks := gone & set(ids)):
            loads = sorted(_name(i, new["units"][i]) for i in lacks)
            noter("units", owner, _name(owner, ups))("unprotected", f, now=loads)
    units = [{eid for s, eid in ids if s == "units"} for ids in (added, removed)]
    _follow_lists(out, drafted, *units, refusals)
    _put(new, "island", _get(base, "island"))
    _follow_lists(new, drafted, *units, [])
    lost = (_reached(mine) - _reached(out)) & set(_elements(out, "buses"))
    if lost:
        branches = sorted(i for i in leave if i[0] in ("transformers", "cables"))
        ties, absent = (
            [(s, i) for s, i in ids if _ends(_elements(new, s)[i]) & lost]
            for ids in (left_open, branches)
        )
        ties = _joined(_name(i, new[s][i]) for s, i in ties)
        buses = _joined(_name(b, out["buses"][b]) for b in sorted(lost))
        if absent:
            refusals.append(_only_absent(absent, lost, buses, new, out))
        else:
            refusals.append(
                f"In the latest solve {f'only the normally open tie {ties}' if ties else 'no branch'} joins {buses} to "
                "the rest of the campus. The campus file cannot state an open branch, so the checks cannot cover "
                f"{buses}. Remove it from the campus file with everything on it."
            )
    given = {
        (s, i)
        for s in SECTIONS
        for i, el in _elements(new, s).items()
        if _is_named(i, el, _names(names, "restored", s))
    }
    kept = {
        what: {
            s: sorted(held)
            for s in SECTIONS
            if (
                held := {_name(i, new[s][i]) for x, i in ids if x == s}
                | _undrafted(names, what, s, new, out, project)
            )
        }
        for what, ids in (
            ("left_out", leave),
            ("restored", given | (added if record is None else set())),
        )
    }
    for section, eid in [*left_open, *leave]:
        del new[section][eid]
    for (section, eid), el in stays.items():
        new.setdefault(section, {}).setdefault(eid, copy.deepcopy(el))
    if refusals:
        raise CampusMergeRefused(" ".join(refusals))
    for section in SECTIONS:
        if not out[section] and not mine.get(section):
            _put(out, section, _get(mine, section))
    for f in ("f_hz", "name"):
        _put(new, f, _get(mine, f))
    return CampusMerge(campus=out, record=new, notes=notes, names=kept)


def kind_word(kind) -> str:
    """A unit's kind as the app names it."""
    return KIND_WORDS.get(kind, f"“{kind}”")


def _joined(names) -> str:
    return " and ".join(f"“{x}”" for x in names)


def _only_absent(absent, lost, buses, new, out) -> str:
    """
    The refusal when only branches the file goes without (``absent``) still
    join the buses ``lost`` to the rest of the campus.
    """
    names = _joined(_name(i, new[s][i]) for s, i in absent)
    who = f"The buses {buses} are" if len(lost) > 1 else f"The bus {buses} is"
    if len(absent) == 1:
        by = (
            f"the {WORD[absent[0][0]]} {names}, which is not in the campus file. Add it"
        )
    else:
        each_is_enough = all(
            lost <= _reached({**out, s: {**_elements(out, s), i: new[s][i]}})
            for s, i in absent
        )
        which = "at least one of them" if each_is_enough else "them"
        by = f"{names}, which are not in the campus file. Add {which}"
    return f"{who} joined to the rest of the campus only by {by} there."


def _missing_ends(el, out) -> list:
    buses = set(_elements(out, "buses")) | {out["pcc"]["bus"]}
    return [el[r] for r in _BUS_REFS if r in el and el[r] not in buses]


def _beside(el, out, known):
    """
    ``(word, id)`` of a branch of ``out`` between the same buses as
    ``el`` that names no branch of the project, or of a switch between them.
    """
    for s in ("transformers", "cables"):
        for i, b in _elements(out, s).items():
            if _ends(b) == _ends(el) and not known & set(links_of(b)):
                return WORD[s], i
    for i, x in _elements(out, "switches").items():
        if len(_ends(el)) > 1 and _ends(el) <= set(_switch_buses(x)):
            return "switch", i
    return None


def _unrecorded(new, by_hand, out, known, open_ties) -> set:
    """``(section, id)`` of what a file without a record goes without."""
    lacks = {
        (s, i): el
        for s in SECTIONS
        for i, el in _elements(new, s).items()
        if i not in _elements(out, s)
    }
    leave = set()
    for (s, i), el in lacks.items():
        if s == "buses" or _missing_ends(el, out):
            leave.add((s, i))
        elif not _counts_as_closed(
            s, el, out, open_ties
        ):  # an open tie comes once it conducts
            if by_hand or _beside(el, out, known):
                leave.add((s, i))
    for (s, i), el in lacks.items():
        loads = (el.get("island") or {}).get("it_load")
        if loads and all(("units", x) in leave for x in loads):
            leave.add((s, i))  # a UPS of nothing in the file
    return leave


def _names(names, what, section):
    return names.get(what, {}).get(section, ())


def _undrafted(names, what, section, new, out, project) -> set:
    """
    The names of the last merge's list ``what`` that the project has and this
    draft does not. One that the file has again is no longer left out.
    """
    have = list(_elements(new, section).items())
    if what == "left_out":
        have += _elements(out, section).items()
    drafted = {x for i, el in have for x in (_name(i, el), *links_of(el))}
    return {
        x
        for x in _names(names, what, section)
        if x not in drafted
        and any(y in project and y not in drafted for y in (x, *x.split(", ")))
    }


def _is_named(eid, el, names) -> bool:
    """``names`` (of a last merge) hold the element, or one of the links it stands for."""
    return any(x in names for x in (_name(eid, el), *links_of(el)))


def _still_left_out(new, base, out, names) -> set:
    """
    What was left out before, unless the file has it now or had it since,
    and what the app gave a file without a record and the user removed.
    """
    leave = set()
    for s in SECTIONS:
        for i, el in _elements(new, s).items():
            if i in _elements(out, s):
                continue
            before = "restored" if i in _elements(base, s) else "left_out"
            if _is_named(i, el, _names(names, before, s)):
                leave.add((s, i))
    return leave


def _counts_as_closed(section, el, out, open_ties) -> bool:
    """The branch never conducts, and the file ``out`` cannot say so."""
    links = links_of(el)
    if section not in _BRANCHES or not links or not set(links) <= set(open_ties):
        return False
    return not (out["pcc"].get("tie_normally_open") and out["pcc"]["bus"] in _ends(el))


def _reached(campus) -> set:
    """The buses the branches and switches of ``campus`` join to its connection point."""
    branches = [
        _ends(b)
        for s in ("transformers", "cables")
        for b in _elements(campus, s).values()
    ] + [frozenset(_switch_buses(x)) for x in _elements(campus, "switches").values()]
    seen, more = set(), {campus["pcc"]["bus"]}
    while more:
        seen |= more
        more = {x for ends in branches if ends & seen for x in ends} - seen
    return seen


def _add(section, eid, el, deleted, known, out, note, refusals):
    """A drafted element the campus file does not have."""
    name = _name(eid, el)
    word = (
        f"“{name}” ({_plain(el['p_mw']):.4g} MW)"
        if section == "units"
        else f"the {WORD[section]} “{name}”"
    )
    if deleted:
        refusals.append(
            f"The latest solve built {word}, but it was removed from the campus file. Add it there."
        )
        return
    if section == "buses":
        refusals.append(
            f"The project has {word}, which is not in the campus file. Add it there."
        )
        return
    missing = [f"“{x}”" for x in _missing_ends(el, out)]
    if missing:
        refusals.append(
            f"The latest solve built {word}, but its bus {' and '.join(missing)} is not in the campus file. Add "
            "the bus there."
        )
        return
    if beside := _beside(el, out, known):
        what, i = beside
        if what == "switch":
            refusals.append(
                f"The latest solve built {word} between the same buses as the switch “{i}” of the campus file, so the "
                "path could count twice. Keep one of the two there."
            )
            return
        refusals.append(
            f"The latest solve built {word} between the same buses as the {what} “{i}” of the campus "
            "file, which names no branch of the project, so the path could count twice. If they are the "
            f"same, give “{i}” the pypsa_name {name}."
        )
        return
    out.setdefault(section, {})[eid] = copy.deepcopy(el)
    note("added", "p_mw" if section == "units" else None, _MISSING, _get(el, "p_mw"))


# ── a campus file from before the record ────────────────────────────────────


def _drafted(el, *fields) -> bool:
    """Each of ``fields`` has a source that a draft writes itself."""
    return all(_tagged(el.get(f)) and _by_draft(el[f]) for f in fields)


def _app_rating(el) -> bool:
    """
    The MW and MVA are a draft's: with a source a draft writes, and the MVA the
    MW over the draft's constant or over the power factor the unit states. A
    load has the default power factor of a kind, or the project's own.
    """
    if "s_mva" not in el:
        if not _drafted(el, "p_mw", "pf"):
            return False
        pf = el["pf"]
        return pf["source"] == PROJECT or any(
            _same(pf["value"], default_load_pf(kind)) for kind in (None, *LOAD_KINDS)
        )
    if not _drafted(el, *_RATING):
        return False
    p, s = el["p_mw"]["value"], el["s_mva"]["value"]
    try:
        return _same(
            s, p / (GENSET_PF if el.get("kind") == "genset" else INVERTER_PF)
        ) or _same(s, rated_mva(el))
    except (ContractError, KeyError, TypeError):
        return False


def _app_trafo(el) -> bool:
    if not _drafted(el, *_TRAFO):
        return False
    sn = el["sn_mva"]["value"]
    if not any(_same(sn, s) for s in STANDARD_MVA):
        return False
    vk, vkr = _trafo_class(sn)
    want = (sn, vk, vkr, PFE_KW_PER_MVA * sn, I0_PERCENT)
    return all(_same(el[f]["value"], w) for f, w in zip(_TRAFO, want))


def is_typical_tie(el) -> bool:
    """The cable holds the typical data the draft gives a bus tie."""
    return _drafted(el, *_LINE) and all(
        _same(el[f]["value"], w) for f, w in zip(_LINE, (TIE_KM, TIE_R, TIE_X, TIE_C))
    )


def _app_grid(pcc) -> bool:
    if not _drafted(pcc, *_GRID):
        return False
    sk, low, rx, rx_low = (pcc[f]["value"] for f in _GRID)
    return (
        _same(sk, low)
        and _same(rx, rx_low)
        and any(
            (_same(sk, s) or pcc["sk_max_mva"]["source"] == PROJECT) and _same(rx, r)
            for _, s, r in TYPICAL_SK_MVA
        )
    )


def _app_fields(section, el, now) -> tuple:
    """The fields of one element that are the app's, before its island block."""
    if _app_rating(el):  # of a unit: nothing else has a p_mw
        return tuple(f for f in (*_RATING, "pf", "e_mwh") if _drafted(el, f))
    if _app_trafo(el):
        return _TRAFO
    if section == "cables":
        drafted = _drafted(el, *_LINE) and all(
            _same(el[f]["value"], _plain(_get(now or {}, f))) for f in _LINE
        )
        if drafted or is_typical_tie(el):
            return (*_LINE, *(("max_i_ka",) if _drafted(el, "max_i_ka") else ()))
    return ()


def written_by_hand(campus: dict) -> bool:
    """
    No unit of ``campus`` holds a rating as the draft works it out. A
    standard transformer or a typical tie alone does not make a draft.
    """
    units = _elements(campus, "units").values()
    return not any("pypsa_name" in u and _app_rating(u) for u in units)


def legacy_record(mine: dict, new: dict) -> dict:
    """
    A record for a campus file that has none: each element of ``mine`` with
    only the values that are the app's (module docstring). ``new`` is the new
    draft with the ids of ``mine``. An element the draft no longer has is the
    app's when its rating is and it holds only assumed values.
    """
    out = {"pcc": {f: mine["pcc"][f] for f in _GRID} if _app_grid(mine["pcc"]) else {}}
    for section in SECTIONS:
        out[section] = {}
        have = _elements(mine, section)
        shared = _drawn_as_several(have, _elements(new, section))
        for eid, el in have.items():
            if eid in shared:
                continue  # the user drew one element as several
            now = _elements(new, section).get(eid)
            fields = _app_fields(section, el, now)
            if now is None:
                if not links_of(el):
                    continue  # the user's own element
                whole = _all_drafted(el) and (fields or section == "buses")
                out[section][eid] = copy.deepcopy(el) if whole else {}
                continue
            out[section][eid] = {f: copy.deepcopy(el[f]) for f in fields}
    return copy.deepcopy(out)


def follow_island_edit(record: dict, old: dict, new: dict) -> dict:
    """
    ``record`` after the app itself changed units' island data (the block and
    ``xd_pp``) in the campus file from ``old`` to ``new``: what it changed is
    its own, not typed. A unit whose block the record does not hold, though
    the file had one, stays as it is.
    """
    out = _relabel(record, new)
    for uid, unit in _elements(new, "units").items():
        held, before = (_elements(c, "units").get(uid) for c in (out, old))
        if held is None or before is None:
            continue
        if "xd_pp" in held and not _same(_get(before, "xd_pp"), _get(unit, "xd_pp")):
            _put(held, "xd_pp", _get(unit, "xd_pp"))
        was, now = before.get("island") or {}, unit.get("island") or {}
        if was and not held.get("island"):
            continue
        block = held.get("island") or {}
        for f in {*was, *now}:
            if not _same(_get(was, f), _get(now, f)):
                _put(block, f, _get(now, f))
        _put(held, "island", block or _MISSING)
    return out


def _check_splits(record, mine, new) -> None:
    """
    Refuse a unit that a deployment-unit layout splits (DC 14) when the
    file and the draft split it into other units or other shares. A split the
    user drew, of a unit the app never split, stays.
    """
    have, drafted = (
        {
            name: dict(ids)
            for loads in (True, False)  # a load and a generator may have one name
            for name, ids in units_by_pypsa_name(
                {i: u for i, u in _elements(c, "units").items() if _is_load(u) is loads}
            ).items()
        }
        for c in (mine, new)
    )
    split = _splits(_elements(record or {}, "units"))

    def words(split):
        return ", ".join(f"{u} ({s:g})" for u, s in sorted(split.items()))

    for name, ids in sorted(drafted.items()):
        if name not in have or len(ids) + len(have[name]) == 2:
            continue  # one unit each: its id is the user's
        if len(ids) == 1 and name not in split:
            continue
        if set(ids) != set(have[name]) or any(
            not math.isclose(ids[u], have[name][u], rel_tol=0.0, abs_tol=1e-9)
            for u in ids
        ):
            raise SplitMoved(
                f"The campus file splits {name} as {words(have[name])}, but the project's layout drafts "
                f"{words(ids)}. Draft the campus file again, which replaces your edits."
            )


# ── the solved project ──────────────────────────────────────────────────────


@dataclass
class Followed(CampusMerge):
    """
    A merge with the solved project ``n``. ``above``: the hours the solve
    runs a unit over a typed MW, ``{id, name, rated, hours, excess, of_year}``
    each. ``balance``: ``campus._balance_note``'s line for the merged file.
    """

    above: list
    balance: list


def _project_names(n) -> set:
    tables = (n.buses, n.lines, n.links, n.transformers, n.generators, n.storage_units)
    return {str(x) for tbl in (*tables, n.loads) for x in tbl.index}


def _draw(n, f_hz) -> dict:
    return draft_campus(n, f_hz=f_hz).spec["campus"]


def follow_solve(
    n,
    record: dict | None,
    mine: dict,
    *,
    draw=_draw,
    names=None,
    by_hand=False,
    state=None,
) -> Followed:
    """
    ``mine`` (the mapping under ``campus``) merged with the draft of ``n``
    at the file's own frequency, as ``draw(n, f_hz)`` gives it; ``record`` and
    ``names`` as in ``merge_campus``. A file written ``by_hand`` never came
    from a draft, so a project that cannot be drafted does not refuse it: it
    stays as it is, with a ``not_compared`` note whose ``to`` is the reason.
    ``state(units)`` writes into the draft's units what the app knows of them
    and the project's network does not say (the kinds of its loads).
    """
    try:
        new = draw(n, campus_f_hz(mine))
    except ContractError as exc:
        if not by_hand:
            raise
        note = {
            "what": "not_compared",
            "section": "pcc",
            "id": None,
            "name": None,
            "field": None,
            "from": None,
            "to": str(exc),
        }
        return Followed(
            copy.deepcopy(mine),
            record,
            [note],
            names or {},
            above=[],
            balance=balance_note(n, {"campus": mine}),
        )
    if state is not None:
        state(new["units"])
    _check_splits(record, mine, new)
    ties = {x for x in n.links.index if _never_conducts(n, x)}
    unbuilt = {
        name
        for u in _elements(mine, "units").values()
        if (name := u.get("pypsa_name")) and not_built(n, name)
    }
    merge = merge_campus(
        record,
        mine,
        new,
        open_ties=ties,
        names=names,
        unbuilt=unbuilt,
        project=_project_names(n),
    )
    if not by_hand:
        _check_tables(n, merge)
    spec = {"campus": merge.campus}
    build_campus(spec, __name__)
    return Followed(
        merge.campus,
        merge.record,
        merge.notes,
        merge.names,
        above=_above(n, spec, merge.notes),
        balance=balance_note(n, spec),
    )


def _check_tables(n, merge) -> None:
    """
    Refuse a kept kind that the unit's own table of the project cannot hold,
    or whose solved hours take power (a generator with a negative minimum).
    """
    for x in merge.notes:
        if x["what"] == "kept" and x["field"] == "kind":
            name, kind = merge.campus["units"][x["id"]]["pypsa_name"], x["from"]
            try:
                table = _find(n, name, kind, x["id"])
            except ContractError as exc:
                raise CampusMergeRefused(
                    _refuse_kind(x["name"], kind, x["to"], _NOT_READ)
                ) from exc
            hours = _injection(n, *table, name, x["id"], solved=True, kind=kind)
            if (hours < -ABOVE_TOL_MW).any():
                raise CampusMergeRefused(
                    _refuse_kind(x["name"], kind, x["to"], _TAKES_POWER)
                )


def _above(n, spec, notes) -> list:
    kept = {x["id"]: x for x in notes if x["what"] == "kept" and x["field"] == "p_mw"}
    if not kept:
        return []
    hourly, pcc = campus_hourly(n, spec)
    of_year = pcc["period"].nunique() == 1 and bool((pcc["weight"] == 1.0).all())
    out = []
    for uid, note in kept.items():
        rated = float(spec["campus"]["units"][uid]["p_mw"]["value"])
        over = hourly.loc[hourly["unit_id"] == uid, "p_mw"].abs() - rated
        over = over[over > ABOVE_TOL_MW]
        if len(over):
            out.append(
                {
                    "id": uid,
                    "name": note["name"],
                    "rated": rated,
                    "hours": len(over),
                    "excess": float(over.max()),
                    "of_year": of_year,
                }
            )
    return out
