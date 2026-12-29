# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The campus file follows the latest solve (GridSpine coherence 02).

Each campus run, and each trial of the frequency-cuts loop, merges the campus
file with a new draft of the solve it reads (``gridspine.producers.
campus_merge``): a value the app wrote follows, a value the user typed stays
and is named (owner decisions CAMPUS-NEW-UNIT-1, CAMPUS-RATING-1).

- ``campus_electrical/campus_drafted.json`` (``RECORD_FILE``) is what the app
  last wrote: ``{"campus": <mapping>, "left_out": …, "restored": …, "by_hand":
  …}``. A file that equals the mapping was not typed; the next two are the
  merge's ``names``, ``{section: names}`` each. ``by_hand``: the file was
  never the app's draft, so it follows no deployment-unit layout.
- ``run/campus_follow.json`` (``NOTES_FILE``) holds the sentences of the run:
  ``{"lines": [{kind, check, text, all, values}]}``. They are written once,
  here; the panel, the reports, the compliance pack and the assistant print
  them. ``all`` is every name, for a sentence that counts some of them;
  ``values`` how many values an ``updated`` one tells of.
- ``campus_electrical/campus_input_before_update.yaml`` (``BACKUP_FILE``) is
  the campus file as it was before its first update without a record. It is
  never overwritten.

Locks: the run's lock, then ``ce.campus_file_lock``, which every writer of the
campus file and of the island settings holds.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import yaml

from services import campus_electrical_service as ce
from services import campus_island_sync
from services.atomic_io import atomic_write_text

logger = logging.getLogger(__name__)

RECORD_FILE = "campus_drafted.json"
NOTES_FILE = "campus_follow.json"
BACKUP_FILE = "campus_input_before_update.yaml"
#: A record is a campus file in JSON: a longer or deeper one was not written here.
MAX_RECORD_BYTES = 4 * ce.MAX_CAMPUS_BYTES
MAX_DEPTH = 12
SECTIONS = ("buses", "transformers", "cables", "units")
NAMES = ("left_out", "restored")

#: The names one sentence lists before it counts the rest.
MOST_NAMED = 5
WORD = {"buses": "bus", "transformers": "transformer", "cables": "cable"}
_LEFT_ORDER = ("units", "buses", "transformers", "cables")

_REDRAFT = "or draft the file again, which replaces your edits."


class FollowRefused(ce.ContractError):
    """The campus file cannot follow the solve; the message says why."""


def _or_redraft(refusal: str) -> str:
    """The merge's refusal, which ends in what to do in the file, with the other way on."""
    if refusal.endswith(" there."):
        return f"{refusal[:-1]} in the Text view, {_REDRAFT}"
    return f"{refusal} {_REDRAFT[0].upper()}{_REDRAFT[1:]}"


@dataclass
class Plan:
    """``old``: the campus file's text as read, with ``settings`` (the island
    settings' text, None without any) and ``drafted`` (the layout the file was
    drafted from), all three read under one lock; ``text``: what it becomes
    (``old`` itself when nothing changes); ``record`` (None: keep what is
    there), ``names`` and ``by_hand``: the next record;
    ``lines``: the sentences; ``changes``: the cuts loop's list
    (``{unit, field, from, to}``, ``{unit, added: True}``)."""

    old: str
    settings: str | None
    drafted: str
    text: str
    spec: dict
    record: dict | None
    names: dict
    by_hand: bool
    lines: list
    changes: list
    first: bool
    came: tuple = ()  # the project's names of the units added


# ── the record ──────────────────────────────────────────────────────────────


def _shallow(v, depth=0) -> bool:
    if depth > MAX_DEPTH:
        return False
    items = v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()
    return all(_shallow(x, depth + 1) for x in items)


def _well_formed(campus) -> bool:
    """``campus`` has the shape the merge reads, whatever its values are."""
    if (
        not isinstance(campus, dict)
        or not isinstance(campus.get("pcc"), dict)
        or not _shallow(campus)
    ):
        return False
    island = campus.get("island", {})
    if not isinstance(campus["pcc"].get("bus"), str) or not isinstance(island, dict):
        return False
    lists = [island.get("ride_through_storage", [])]
    for section in SECTIONS:
        elements = campus.get(section, {})
        if not isinstance(elements, dict):
            return False
        for el in elements.values():
            if not isinstance(el, dict) or not isinstance(el.get("island", {}), dict):
                return False
            names = [
                el.get(f)
                for f in ("pypsa_name", "bus", "hv_bus", "lv_bus", "from_bus", "to_bus")
            ]
            if any(x is not None and not isinstance(x, str) for x in names):
                return False
            lists.append(el.get("pypsa_names", []))
            lists.append(el.get("island", {}).get("it_load", []))
    return all(map(_names, lists))


def _names(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _read(d) -> tuple[dict | None, bool]:
    path = d / RECORD_FILE
    try:
        if path.stat().st_size > MAX_RECORD_BYTES:
            return None, True
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None, False
    except (OSError, ValueError, RecursionError):
        return None, True
    if not isinstance(data, dict):
        return None, True
    record = {
        "campus": data.get("campus"),
        **{k: data.get(k, {}) for k in NAMES},
        "by_hand": data.get("by_hand") is True,
    }
    named = all(
        isinstance(record[k], dict) and all(map(_names, record[k].values()))
        for k in NAMES
    )
    return (record, False) if named and _well_formed(record["campus"]) else (None, True)


def read_record(project) -> tuple[dict | None, bool]:
    """``(record, unreadable)``, the record as ``{campus, left_out, restored,
    by_hand}``. The file may come from an imported bundle, so one that holds
    anything else is no record at all."""
    return _read(ce.campus_dir(project))


def _write_record(d, campus, names, by_hand) -> None:
    text = json.dumps({"campus": campus, **names, "by_hand": by_hand})
    atomic_write_text(d / RECORD_FILE, text)


def write_record(
    project, campus: dict, names: dict | None = None, *, by_hand: bool = False
) -> None:
    """The caller holds ``ce.campus_file_lock``."""
    _write_record(ce.campus_dir(project), campus, names or {}, by_hand)


def record_island_edit(d, old: str | bytes, new: str) -> None:
    """The app itself changed island data in the campus file of ``d`` from the
    text ``old`` to ``new``: the record takes the new values too, so they do
    not count as typed. The caller holds ``ce.campus_file_lock``; the file is
    already written, so a record that cannot be is only logged."""
    record, _ = _read(d)
    if record is None:
        return
    try:
        before, after = (ce.load_yaml(text)["campus"] for text in (old, new))
        campus = ce.cs.follow_island_edit(record["campus"], before, after)
        _write_record(d, campus, {k: record[k] for k in NAMES}, record["by_hand"])
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
        logger.exception(
            "campus file: its record was not updated; the applied settings will count as typed"
        )


# ── the plan ────────────────────────────────────────────────────────────────


def _layout(project, drafted):
    """The project's layout, when the campus file was drafted from it (R8)."""
    from services import dc_layout

    try:
        layout = ce.project_layout(project)
    except dc_layout.DcLayoutError as exc:
        raise FollowRefused(str(exc)) from exc
    if drafted != (dc_layout.digest(layout) or "none"):
        raise FollowRefused(
            "The deployment-unit layout of the project changed after the campus file was drafted. "
            "Draft the campus file again, which replaces your edits."
        )
    return layout


def plan(project, nc) -> Plan:
    """The campus file merged with a new draft of the solve ``nc``; nothing is
    written. Raises ``FollowRefused``."""
    from services.adequacy.island_config import validate

    d = ce.campus_dir(project)
    with ce.campus_file_lock(project):  # an edit of the island settings writes both files under it
        old = _campus_text(d)
        settings = ce._island_settings(project)
        drafted = ce._layout_record(d / ce.LAYOUT_DRAFTED_FILE)
    spec = ce.check_campus_text(old)
    record, unreadable = read_record(project)
    by_hand = record["by_hand"] if record else ce.cs.written_by_hand(spec["campus"])
    layout = None if by_hand else _layout(project, drafted)
    switches = ce.has_switches(spec)
    try:
        # a campus with switches takes no island data (``refuse_beside_island``), so a new unit brings none
        island = None if settings is None or switches else validate(json.loads(settings))
    except json.JSONDecodeError as exc:
        raise FollowRefused(f"The island settings are not valid JSON: {exc}") from exc
    kinds = ce._site_kinds_or_none(project)
    with ce._netcdf_lock():
        try:
            done = ce.cs.follow_project(
                nc,
                record and record["campus"],
                spec,
                # settings that no longer fit the project are named beside the run, and keep only themselves out
                draw=lambda n, f_hz: campus_island_sync.draw(n, island, layout, f_hz)[0],
                names=record and {k: record[k] for k in NAMES},
                by_hand=by_hand,
                state=lambda units: ce.write_load_kinds(kinds, units),
            )
        except ce.cs.CampusMergeRefused as exc:
            # a new draft over a file with switches is refused too (``_refuse_dropping_switches``)
            raise FollowRefused(str(exc) if switches else _or_redraft(str(exc))) from exc
        except ce.ContractError as exc:
            raise FollowRefused(str(exc)) from exc
    merged = {**spec, "campus": done.campus}
    changed = done.campus != spec["campus"]
    text = yaml.safe_dump(merged, sort_keys=False) if changed else old
    if len(text.encode()) > ce.MAX_CAMPUS_BYTES:
        raise FollowRefused(
            f"With the units of the latest solve the campus file would be larger than {ce.MAX_CAMPUS_BYTES} bytes."
        )
    lines = _lines(
        done,
        no_record=record is None,
        unreadable=unreadable,
        changed=changed,
        spec=merged,
    )
    return Plan(
        old,
        settings,
        drafted,
        text,
        merged,
        done.record,
        done.names,
        by_hand,
        lines,
        _changes(done.notes, _loads(merged)),
        first=record is None and changed,
        came=tuple(x["name"] for x in done.notes if x["what"] == "added" and x["section"] == "units"),
    )


def _campus_text(d) -> str:
    """The campus file; one that cannot be read is refused by name."""
    spec, raw = ce.stored_campus(d / ce.CAMPUS_FILE), (d / ce.CAMPUS_FILE).read_bytes()
    try:
        return raw.decode()
    except UnicodeDecodeError:  # UTF-16, which a YAML file may be
        return yaml.safe_dump(spec, sort_keys=False)


def _loads(spec) -> set:
    return {
        uid
        for uid, u in (spec["campus"].get("units") or {}).items()
        if u.get("kind") == "load"
    }


def write(project, p: Plan) -> bool:
    """Keep what ``p`` planned, unless the campus file moved since it was
    read: then nothing is written, and False says so."""
    d = ce.campus_dir(project)
    with ce.campus_file_lock(project):
        path = d / ce.CAMPUS_FILE
        if not path.is_file() or _campus_text(d) != p.old:
            return False
        if p.first and not (d / BACKUP_FILE).exists():
            atomic_write_text(d / BACKUP_FILE, p.old)
        if p.text != p.old:
            ce._write_campus(project, p.text)
        if p.record is not None:
            write_record(project, p.record, p.names, by_hand=p.by_hand)
        campus_island_sync.units_came(project, p.came, p.settings)
    return True


def _changes(notes, loads) -> list:
    out = []
    for x in notes:
        if x["section"] != "units":
            continue
        if x["what"] == "added":
            out.append({"unit": x["id"], "added": True})
        elif x["what"] == "not_built" or (x["what"] == "removed" and x["from"] != "load"):
            out.append({"unit": x["id"], "built": False, "reason": f"this solve does not build {x['name']}"})
        elif x["what"] == "updated" and x["field"] in ("p_mw", "s_mva", "e_mwh"):
            out.append(
                {"unit": x["id"], "field": x["field"], "from": x["from"], "to": x["to"]}
            )
        elif x["what"] == "kept" and x["field"] == "p_mw" and x["id"] not in loads:
            out.append(
                {"unit": x["id"], "field": "p_mw", "kept": x["from"], "solve": x["to"]}
            )
    return out


# ── the sentences ───────────────────────────────────────────────────────────

#: Field: (its name in a sentence, its unit).
FIELDS = {
    "p_mw": ("size", "MW"),
    "s_mva": ("rating", "MVA"),
    "e_mwh": ("energy", "MWh"),
    "pf": ("power factor", ""),
    "k_sc": ("fault-current factor", "pu"),
    "xd_pp": ("subtransient reactance", "pu"),
    "rx_sc": ("fault R/X ratio", ""),
    "sn_mva": ("size", "MVA"),
    "vk_percent": ("short-circuit voltage", "%"),
    "vkr_percent": ("resistive short-circuit voltage", "%"),
    "pfe_kw": ("iron losses", "kW"),
    "i0_percent": ("no-load current", "%"),
    "vn_hv_kv": ("high voltage", "kV"),
    "vn_lv_kv": ("low voltage", "kV"),
    "vn_kv": ("voltage", "kV"),
    "max_i_ka": ("current rating", "kA"),
    "length_km": ("length", "km"),
    "r_ohm_per_km": ("resistance", "Ω/km"),
    "x_ohm_per_km": ("reactance", "Ω/km"),
    "c_nf_per_km": ("capacitance", "nF/km"),
    "sk_max_mva": ("highest grid fault level", "MVA"),
    "sk_min_mva": ("lowest grid fault level", "MVA"),
    "rx_max": ("grid R/X ratio at the highest fault level", ""),
    "rx_min": ("grid R/X ratio at the lowest fault level", ""),
    "vm_pu": ("grid voltage", "pu"),
    "p_connection_mw": ("connection capacity", "MW"),
    "tie_normally_open": ("normally open tie", ""),
    "bus": ("bus", ""),
    "hv_bus": ("high-voltage bus", ""),
    "lv_bus": ("low-voltage bus", ""),
    "from_bus": ("first bus", ""),
    "to_bus": ("second bus", ""),
    "kind": ("kind", ""),
    "pypsa_names": ("project link", ""),
}
#: Fields that go with another one: not named beside it.
FOLLOWS = {
    "s_mva": "p_mw",
    **dict.fromkeys(("vk_percent", "vkr_percent", "pfe_kw", "i0_percent"), "sn_mva"),
    **dict.fromkeys(("sk_min_mva", "rx_max", "rx_min"), "sk_max_mva"),
}


def _num(v, digits=4) -> str:
    return f"{float(f'{v:.{digits}g}'):,.12g}"


def _value(v, unit, digits=4) -> str:
    if v is None:
        return "not set"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        return f"{_num(v, digits)} {unit}".strip()
    return f"“{v}”"


def _pair(x, unit) -> tuple[str, str]:
    """Both values of a note in words, with as many digits as it takes to tell them apart."""
    a, b = x["from"], x["to"]
    if x["field"] == "kind":
        return ce.cs.kind_word(a), ce.cs.kind_word(b)
    for digits in range(4, 13):
        out = _value(a, unit, digits), _value(b, unit, digits)
        if out[0] != out[1]:
            break
    return out


def _named(field) -> tuple[str, str]:
    return FIELDS.get(field) or (str(field).replace("_", " "), "")


def _of_element(notes, what, every=False) -> list:
    """The notes of one kind, per element, without those that only follow
    another note of the same element, unless ``every`` one is asked for."""
    groups = {}
    for x in notes:
        if x["what"] == what:
            groups.setdefault((x["section"], x["id"]), []).append(x)
    out = []
    for group in groups.values():
        fields = {x["field"] for x in group}
        out.append(
            [
                x
                for x in group
                if every or x["field"] is None or FOLLOWS.get(x["field"]) not in fields
            ]
        )
    return out


def _updated(group) -> str:
    parts = []
    for x in group:
        name, unit = _named(x["field"])
        a, b = _pair(x, unit)
        parts.append(f"{'' if x['field'] == 'p_mw' else name + ' '}from {a} to {b}")
    return f"Updated from the latest solve: “{group[0]['name']}” {', '.join(parts)}."


def _kept(x, above, load) -> str:
    who = f"“{x['name']}”"
    if x["field"] is None:
        return f"{who} is drawn as several elements in the campus file, so their data is kept. Check that they add up."
    name, unit = _named(x["field"])
    a, b = _pair(x, unit)
    if x["field"] != "p_mw":
        return f"Your value is kept: the {name} of {who} is {a} in the campus file. The latest solve gives {b}."
    solved = "The project has" if load else "The latest solve built"
    text = f"Your value is kept: {who} is {a} in the campus file. {solved} {b}."
    if above:
        hours = "hour" if above["hours"] == 1 else "hours"
        over = f"{who} takes more than" if load else f"The solve runs {who} above"
        text += (
            f" {over} your {a} in {above['hours']:,} {'' if above['of_year'] else 'modelled '}{hours}, "
            f"by up to {_num(above['excess'])} MW. The load flow uses the solve's power in those hours, and the "
            "fault levels use your rating."
        )
    return text


#: What to check in one added element, and in several.
_TYPICAL = {
    "units": (
        "Check its data in the campus file.",
        "Check their data in the campus file.",
    ),
    "transformers": (
        "Its size is the next standard one above the solve's rating; its impedance and losses are assumed. Check them "
        "in the campus file.",
        "Their sizes are the next standard ones above the solve's ratings; their impedances and losses are assumed. "
        "Check them in the campus file.",
    ),
    "tie": (
        "Its current rating is the solve's; its length and impedance are assumed. Check them in the campus file.",
        "Their current ratings are the solve's; their lengths and impedances are assumed. Check them in the campus file.",
    ),
    "line": (
        "Its length, impedance and current rating are the project's. Check them in the campus file.",
        "Their lengths, impedances and current ratings are the project's. Check them in the campus file.",
    ),
}
#: After added elements, when nothing says whether the file ever had them.
_NOT_KNOWN = (
    " The app has no earlier record of this file, so it cannot tell whether you had removed it on purpose. If you had, "
    "remove it again.",
    " The app has no earlier record of this file, so it cannot tell whether you had removed them on purpose. If you had, "
    "remove them again.",
)


def _added(notes, spec, no_record) -> list:
    """``{text, all}`` per kind of element that was added."""
    groups = {}
    for x in notes:
        if x["what"] != "added":
            continue
        kind = x["section"]
        if kind == "cables":
            # a Link's bus tie has the draft's typical data; a Line its own
            kind = (
                "tie"
                if ce.cs.is_typical_tie(spec["campus"]["cables"][x["id"]])
                else "line"
            )
        name = f"“{x['name']}”"
        groups.setdefault(kind, []).append(
            f"{name} ({_value(x['to'], 'MW')})" if kind == "units" else name
        )
    out = []
    for kind, names in groups.items():
        many = len(names) > 1
        if kind == "units":
            start = "Added with assumed typical data:"
        else:
            start = f"Added from the latest solve: {'transformer' if kind == 'transformers' else 'cable'}{'s' if many else ''}"
        text = f"{start} {_listed(names)}. {_TYPICAL[kind][many]}{_NOT_KNOWN[many] if no_record else ''}"
        out.append({"text": text, "all": names})
    return out


def _removed_name(x) -> str:
    word = f"the {WORD[x['section']]} " if x["section"] in WORD else ""
    return f"{word}“{x['name']}”"


def _removed(x) -> str:
    if x["to"]:
        return f"Removed: {_removed_name(x)}, because “{x['to']}” is now one connection in the project."
    if x["section"] == "units" and x["from"] != "load":
        return f"Removed, because the latest solve no longer builds it: “{x['name']}”."
    return f"Removed, because the project no longer has it: {_removed_name(x)}."


def _tie(x) -> str | None:
    """A normally open branch: the file cannot say it is open."""
    who = (
        f"{'transformer' if x['section'] == 'transformers' else 'cable'} “{x['name']}”"
    )
    if x["what"] == "left_open":
        return (
            f"Left out of the campus file: the {who}, because it is normally open in the latest solve. The checks do "
            "not cover the site with it closed."
        )
    if x["what"] == "counted_closed":
        return (
            f"The {who} is normally open in the latest solve, but the checks count it as closed. To check the "
            "site with it open, remove it from the campus file in the Text view."
        )
    return None


def _listed(names) -> str:
    """The names in a sentence: five at most, then how many more."""
    more = len(names) - MOST_NAMED
    names = [*names[:MOST_NAMED], *([f"{more} more"] if more > 0 else [])]
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def _left_out(notes) -> dict | None:
    """What the project has and the campus file goes without, as ``{text,
    all}``: units first, the largest first, a unit that the layout splits once."""
    sizes = {}
    for x in notes:
        if x["what"] == "left_out":
            key = x["section"], x["name"]
            sizes[key] = sizes.get(key, 0.0) + (x["to"] or 0.0)
    if not sizes:
        return None
    ordered = sorted(sizes.items(), key=lambda x: (_LEFT_ORDER.index(x[0][0]), -x[1]))
    names = [
        f"“{name}” ({_value(mw, 'MW')})"
        if section == "units"
        else f"the {WORD[section]} “{name}”"
        for (section, name), mw in ordered
    ]
    what = _listed(names)
    if len(names) > MOST_NAMED:
        sections = {section for section, _ in sizes}
        units = [mw for (section, _), mw in ordered if section == "units"]
        word = (
            "elements"
            if sections - {"units", "buses"}
            else " and ".join(s for s in ("units", "buses") if s in sections)
        )
        together = " together" if sections == {"units"} else " of units"
        total = f" ({_value(sum(units), 'MW')}{together})" if units else ""
        what = f"{len(names)} {word}{total}"
    one = len(names) == 1
    listed = f": {_listed(names)}" if len(names) > MOST_NAMED else ""
    text = (
        f"The grid checks leave out {what}, because {'it is' if one else 'they are'} not in the campus file{listed}. "
        f"To include {'it, add it' if one else 'them, add them'} in the Text view, {_REDRAFT}"
    )
    return {"text": text, "all": names}


def kept_ratings(changes) -> str | None:
    """Why a cuts trial can keep failing: the sizes a typed value kept below
    what the solve built for the cuts."""
    short = [c for c in changes if "kept" in c and c["kept"] < c["solve"]]
    if not short:
        return None
    one, more = len(short) == 1, len(short) - MOST_NAMED
    each = [
        "“{}” is {}, and the latest solve built {}.".format(
            c["unit"],
            *_pair({"field": "p_mw", "from": c["kept"], "to": c["solve"]}, "MW"),
        )
        for c in short[:MOST_NAMED]
    ]
    if more > 0:
        each.append(
            f"And {more} more {'unit is' if more == 1 else 'units are'} also below what the solve built."
        )
    return (
        f"The checks used your {'size' if one else 'sizes'} from the campus file. {' '.join(each)} That can be why some "
        f"checks still fail. To check what the solve built, enter {'that size' if one else 'those sizes'} in the campus "
        "file and run the grid checks again."
    )


def _no_record(unreadable, values: int, removed: list, changed) -> str:
    text = (
        "The app's record of the values it wrote could not be read"
        if unreadable
        else "This project was saved before the app recorded which values it wrote"
    )
    if values == 1 and not removed:
        text += ", so the value below was taken as the app's own. If you typed it, enter it again in the campus file"
    elif len(removed) == 1 and not values:
        text += (
            f", so {_removed_name(removed[0])} was taken as the app's own. If you added it yourself, add it again in "
            "the campus file"
        )
    elif values or removed:
        text += ", so all of these were taken as the app's own. If you typed one of them, enter it again in the campus file"
    if changed:
        return (
            f"{text}. An exported project holds the campus file from before its first update as "
            f"campus_electrical/{BACKUP_FILE}."
        )
    return f"{text}. Where the campus file and the latest solve differ, the campus file was used."


def _lines(done, *, no_record, unreadable, changed, spec) -> list:
    out = []

    def line(kind, text, check=False, **more):
        out.append({"kind": kind, "check": check, "text": text, **more})

    updated = _of_element(done.notes, "updated", every=no_record)
    removed = [x for x in done.notes if x["what"] == "removed"]
    loads = _loads(spec)
    apart = [x for x in done.notes if x["what"] == "not_compared"]
    if not apart and (unreadable or (no_record and changed)):
        line(
            "no_record",
            _no_record(unreadable, sum(map(len, updated)), removed, changed),
            True,
        )
    for x in apart:
        line(
            "not_compared",
            f"The campus file was not compared with the latest solve: {x['to'].rstrip('.')}. The grid checks used it "
            "as it is.",
            True,
        )
    above = {x["id"]: x for x in done.above}
    for group in _of_element(done.notes, "kept"):
        for x in group:
            line(
                "kept",
                _kept(
                    x,
                    above.get(x["id"]) if x["field"] == "p_mw" else None,
                    x["id"] in loads,
                ),
                True,
            )
    for x in done.notes:
        if x["what"] == "check":
            name, unit = _named(x["field"])
            line(
                "check",
                f"Your value is kept: the {name} of “{x['name']}” is {_value(x['from'], unit)}, on a rating that "
                "changed with the latest solve. Check it in the campus file.",
                True,
            )
    for added in _added(done.notes, spec, no_record):
        line("added", check=True, **added)
    if left := _left_out(done.notes):
        line("left_out", check=True, **left)
    for x in done.notes:
        if x["what"] == "unprotected":
            one = len(x["to"]) == 1
            names = _listed([f"“{load}”" for load in x["to"]])
            line(
                "unprotected",
                f"The UPS “{x['name']}” does not protect {names} in the grid checks, because "
                f"{'that load is' if one else 'those loads are'} not in the campus file.",
                True,
            )
    ties = [(x["what"], text) for x in done.notes if (text := _tie(x))]
    for what, text in ties:
        if what == "counted_closed":
            line(what, text, True)
    for x in done.notes:
        if x["what"] == "not_built":
            line(
                "not_built",
                f"“{x['name']}” is out of service in the grid checks, because the latest solve does not build it. Your "
                "data for it stays in the campus file.",
                True,
            )
    for text in done.balance:
        line("balance", f"{text[0].upper()}{text[1:]}.", True)
    for what, text in ties:  # the least pressing of the lines to check, so the last
        if what == "left_open":
            line(what, text, True)
    for group in updated:
        line("updated", _updated(group), values=len(group))
    for x in removed:
        line("removed", _removed(x))
    return out


MOVED = {
    "kind": "moved",
    "check": True,
    "text": "The campus file was edited while the grid checks ran, so the values of the latest solve were not "
    "written to it. Run the grid checks again.",
}


def write_lines(run_dir, lines) -> None:
    (run_dir / NOTES_FILE).write_text(json.dumps({"lines": lines}, ensure_ascii=False))


def document_texts(lines) -> list:
    """The sentences for a document. Its reader cannot open the panel, so one
    that counts some names is followed by all of them, one each."""
    out = []
    for x in lines:
        out.append(x["text"])
        if len(x.get("all", ())) > MOST_NAMED:
            start = (
                "Added to the campus file"
                if x["kind"] == "added"
                else "Left out of the grid checks"
            )
            out += [f"{start}: {name}." for name in x["all"]]
    return out


def run_texts(project) -> list:
    """The sentences of the project's last run, for every document that prints
    its verdicts."""
    return document_texts(read_lines(ce.campus_dir(project) / "run"))


def read_lines(run_dir) -> list:
    """The run's sentences, [] for a run from before they were kept. The file
    may come from an imported bundle: anything else than sentences is left out."""
    try:
        data = json.loads((run_dir / NOTES_FILE).read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError):
        logger.warning("campus run: %s cannot be read", NOTES_FILE)
        return []
    lines = data.get("lines") if isinstance(data, dict) else None
    return [
        {"kind": str(x.get("kind")), "check": x.get("check") is True, "text": x["text"]}
        | ({"all": x["all"]} if _names(x.get("all")) else {})
        | ({"values": x["values"]} if type(x.get("values")) is int else {})
        for x in (lines if isinstance(lines, list) else [])
        if isinstance(x, dict) and isinstance(x.get("text"), str)
    ]
