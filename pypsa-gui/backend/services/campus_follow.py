# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The campus file follows the latest solve (GridSpine coherence 02).

Each campus run, and each trial of the frequency-cuts loop, merges the campus
file with a new draft of the solve it reads (``gridspine.producers.
campus_merge``): a value the app wrote follows, a value the user typed stays
and is named (owner decisions CAMPUS-NEW-UNIT-1, CAMPUS-RATING-1).

- ``campus_electrical/campus_drafted.json`` (``RECORD_FILE``) is what the app
  last wrote: ``{"campus": <mapping>, "left_out": …, "restored": …}``. A file
  that equals the mapping was not typed; the other two are the merge's
  ``names``, ``{section: names}`` each.
- ``run/campus_follow.json`` (``NOTES_FILE``) holds the sentences of the run:
  ``{"lines": [{kind, check, text, all}]}``. They are written once, here; the
  panel, the reports, the compliance pack and the assistant print them.
  ``all`` is every name, for a sentence that counts some of them.
- ``campus_electrical/campus_input_before_update.yaml`` (``BACKUP_FILE``) is
  the campus file as it was before its first update without a record. It is
  never overwritten.

Locks: the run's lock, then the island sidecar's, then ``campus_lock``. Every
writer of the campus file holds ``campus_lock``.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import yaml

from services import campus_electrical_service as ce
from services import project_registry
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

REFUSED = "The grid checks did not run."
REDRAFT = "Or draft the campus file again, which replaces your edits."


class FollowRefused(ce.ContractError):
    """The campus file cannot follow the solve; the message says why."""


@dataclass
class Plan:
    """``old``: the campus file's text as read; ``text``: what it becomes
    (``old`` itself when nothing changes); ``record`` and ``names``: the next record;
    ``lines``: the sentences; ``changes``: the cuts loop's list
    (``{unit, field, from, to}``, ``{unit, added: True}``)."""

    old: str
    text: str
    spec: dict
    record: dict
    names: dict
    lines: list
    changes: list
    first: bool


def campus_lock(project):
    """The lock every writer of the campus file holds."""
    return ce._lock(ce.campus_dir(project) / ce.CAMPUS_FILE)


# ── the record ──────────────────────────────────────────────────────────────


def _shallow(v, depth=0) -> bool:
    if depth > MAX_DEPTH:
        return False
    items = v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()
    return all(_shallow(x, depth + 1) for x in items)


def _well_formed(campus) -> bool:
    if not isinstance(campus, dict) or not isinstance(campus.get("pcc"), dict) or not _shallow(campus):
        return False
    if not isinstance(campus["pcc"].get("bus", ""), str) or not isinstance(campus.get("island", {}), dict):
        return False
    for section in SECTIONS:
        elements = campus.get(section, {})
        if not isinstance(elements, dict):
            return False
        for el in elements.values():
            if not isinstance(el, dict) or not isinstance(el.get("island", {}), dict):
                return False
            names = [el.get(f) for f in ("pypsa_name", "bus", "hv_bus", "lv_bus", "from_bus", "to_bus")]
            if any(x is not None and not isinstance(x, str) for x in names):
                return False
    return True


def _names(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def read_record(project) -> tuple[dict | None, bool]:
    """``(record, unreadable)``, the record as ``{campus, left_out, restored}``. The file
    may come from an imported bundle, so one that holds anything else is no
    record at all."""
    path = ce.campus_dir(project) / RECORD_FILE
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
    record = {"campus": data.get("campus"), **{k: data.get(k, {}) for k in NAMES}}
    named = all(isinstance(record[k], dict) and all(map(_names, record[k].values())) for k in NAMES)
    return (record, False) if named and _well_formed(record["campus"]) else (None, True)


def write_record(project, campus: dict, names: dict | None = None) -> None:
    """The caller holds ``campus_lock``."""
    text = json.dumps({"campus": campus, **dict.fromkeys(NAMES, {}), **(names or {})})
    atomic_write_text(ce.campus_dir(project) / RECORD_FILE, text)


# ── the plan ────────────────────────────────────────────────────────────────


def _layout(project):
    """The project's layout, when the campus file was drafted from it (R8)."""
    from services import dc_layout

    try:
        layout = ce.project_layout(project)
    except dc_layout.DcLayoutError as exc:
        raise FollowRefused(str(exc)) from exc
    drafted = ce._layout_record(ce.campus_dir(project) / ce.LAYOUT_DRAFTED_FILE)
    if drafted != (dc_layout.digest(layout) or "none"):
        raise FollowRefused(
            "The deployment-unit layout of the project changed after the campus file was drafted. "
            "Draft the campus file again, which replaces your edits."
        )
    return layout


def plan(project, nc) -> Plan:
    """The campus file merged with a new draft of the solve ``nc``; nothing is
    written. Raises ``FollowRefused``."""
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config

    old = (ce.campus_dir(project) / ce.CAMPUS_FILE).read_text()
    spec = ce.check_campus_text(old)
    record, unreadable = read_record(project)
    layout = _layout(project)
    island = load_island_config(project_registry.project_dir(project) / SIDECAR_NAME)
    with ce._netcdf_lock():
        try:
            done = ce.cs.follow_project(
                nc,
                record and record["campus"],
                spec,
                island=island,
                layout=layout,
                names=record and {k: record[k] for k in NAMES},
            )
        except ce.cs.CampusMergeRefused as exc:
            raise FollowRefused(f"{exc} {REDRAFT}") from exc
        except ce.ContractError as exc:
            raise FollowRefused(str(exc)) from exc
    merged = {**spec, "campus": done.campus}
    changed = done.campus != spec["campus"]
    text = yaml.safe_dump(merged, sort_keys=False) if changed else old
    if len(text.encode()) > ce.MAX_CAMPUS_BYTES:
        raise FollowRefused(
            f"With the units of the latest solve the campus file would be larger than {ce.MAX_CAMPUS_BYTES} bytes."
        )
    lines = _lines(done, no_record=record is None, unreadable=unreadable, spec=merged)
    return Plan(
        old, text, merged, done.record, done.names, lines, _changes(done.notes), first=record is None and changed
    )


def write(project, p: Plan) -> bool:
    """Keep what ``p`` planned, unless the campus file moved since it was
    read: then nothing is written, and False says so."""
    d = ce.campus_dir(project)
    with campus_lock(project):
        path = d / ce.CAMPUS_FILE
        if not path.is_file() or path.read_text() != p.old:
            return False
        if p.first and not (d / BACKUP_FILE).exists():
            atomic_write_text(d / BACKUP_FILE, p.old)
        if p.text != p.old:
            ce._write_campus(project, p.text)
        write_record(project, p.record, p.names)
    return True


def _changes(notes) -> list:
    out = []
    for x in notes:
        if x["section"] != "units":
            continue
        if x["what"] == "added":
            out.append({"unit": x["id"], "added": True})
        elif x["what"] == "updated" and x["field"] in ("p_mw", "s_mva", "e_mwh"):
            out.append({"unit": x["id"], "field": x["field"], "from": x["from"], "to": x["to"]})
        elif x["what"] == "kept" and x["field"] == "p_mw":
            out.append({"unit": x["id"], "field": "p_mw", "kept": x["from"], "solve": x["to"]})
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


def _pair(a, b, unit) -> tuple[str, str]:
    """Both values in words, with as many digits as it takes to tell them apart."""
    for digits in range(4, 13):
        out = _value(a, unit, digits), _value(b, unit, digits)
        if out[0] != out[1]:
            break
    return out


def _named(field) -> tuple[str, str]:
    return FIELDS.get(field) or (str(field).replace("_", " "), "")


def _of_element(notes, what) -> list:
    """The notes of one kind, per element, without those that only follow
    another note of the same element."""
    groups = {}
    for x in notes:
        if x["what"] == what:
            groups.setdefault((x["section"], x["id"]), []).append(x)
    out = []
    for group in groups.values():
        fields = {x["field"] for x in group}
        out.append([x for x in group if FOLLOWS.get(x["field"]) not in fields])
    return out


def _updated(group) -> str:
    parts = []
    for x in group:
        name, unit = _named(x["field"])
        a, b = _pair(x["from"], x["to"], unit)
        parts.append(f"{'' if x['field'] == 'p_mw' else name + ' '}from {a} to {b}")
    return f"Updated from the latest solve: “{group[0]['name']}” {', '.join(parts)}."


def _kept(x, above) -> str:
    who = f"“{x['name']}”"
    if x["field"] is None:
        return f"{who} is drawn as several elements in the campus file, so their data is kept. Check that they add up."
    name, unit = _named(x["field"])
    a, b = _pair(x["from"], x["to"], unit)
    if x["field"] != "p_mw":
        return f"Your value is kept: the {name} of {who} is {a} in the campus file. The latest solve gives {b}."
    text = f"Your value is kept: {who} is {a} in the campus file. The latest solve built {b}."
    if above:
        hours = "hour" if above["hours"] == 1 else "hours"
        text += (
            f" The solve runs {who} above your {a} in {above['hours']:,} {'' if above['of_year'] else 'modelled '}{hours}, "
            f"by up to {_num(above['excess'])} MW. The load flow uses the solve's power in those hours, and the "
            "fault levels use your rating."
        )
    return text


_TYPICAL = {
    "units": "Check its data in the campus file.",
    "transformers": "Its size is the next standard one above the solve's rating; its impedance and losses are assumed. "
    "Check them in the campus file.",
    "tie": "Its current rating is the solve's; its length and impedance are assumed. Check them in the campus file.",
    "line": "Its length, impedance and current rating are the project's. Check them in the campus file.",
}


#: After an added element, when nothing says whether the file ever had it.
NOT_KNOWN = " The app has no earlier record of this file, so it cannot tell whether you had removed it on purpose."


def _added(x, spec) -> str:
    who = f"“{x['name']}”"
    if x["section"] == "units":
        return f"Added with assumed typical data: {who} ({_value(x['to'], 'MW')}). {_TYPICAL['units']}"
    kind = x["section"]
    if kind == "cables":
        # a Link's bus tie has the draft's typical data; a Line its own
        kind = "tie" if ce.cs.is_typical_tie(spec["campus"]["cables"][x["id"]]) else "line"
    word = "transformer" if kind == "transformers" else "cable"
    return f"Added from the latest solve: {word} {who}. {_TYPICAL[kind]}"


def _tie(x) -> str | None:
    """A normally open branch: the file cannot say it is open."""
    who = f"{'transformer' if x['section'] == 'transformers' else 'cable'} “{x['name']}”"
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


def _listed(names, rest="") -> str:
    """The names in a sentence: five at most, then how many more and ``rest``."""
    more = len(names) - MOST_NAMED
    names = [*names[:MOST_NAMED], *([f"{more} more{rest}"] if more > 0 else [])]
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
        f"“{name}” ({_value(mw, 'MW')})" if section == "units" else f"the {WORD[section]} “{name}”"
        for (section, name), mw in ordered
    ]
    units = [mw for (section, _), mw in ordered if section == "units"]
    of_units = f", {_value(sum(units), 'MW')} of units together" if units else ""
    one = len(names) == 1
    text = (
        f"The grid checks leave out {_listed(names, f' ({len(names)} in all{of_units})')}, because "
        f"{'it is' if one else 'they are'} not in the campus file. To include {'it, add it' if one else 'them, add them'}"
        " in the Text view, or draft the file again, which replaces your edits."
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
        "“{}” is {}, and the latest solve built {}.".format(c["unit"], *_pair(c["kept"], c["solve"], "MW"))
        for c in short[:MOST_NAMED]
    ]
    if more > 0:
        each.append(f"and {more} more {'unit is' if more == 1 else 'units are'} also below what the solve built.")
    return (
        f"The checks used your {'size' if one else 'sizes'} from the campus file. {' '.join(each)} That can be why some "
        f"checks still fail. To check what the solve built, enter {'that size' if one else 'those sizes'} in the campus "
        "file and run the grid checks again."
    )


def _lines(done, *, no_record, unreadable, spec) -> list:
    out = []

    def line(kind, text, check=False, **more):
        out.append({"kind": kind, "check": check, "text": text, **more})

    updated = _of_element(done.notes, "updated")
    removed = [x for x in done.notes if x["what"] == "removed"]
    if no_record and (updated or removed):
        why = (
            "The app's record of the values it wrote could not be read"
            if unreadable
            else "This project was saved before the app recorded which values it wrote"
        )
        line(
            "no_record",
            f"{why}, so all of these were taken as the app's own. If you typed one of them, enter it again in the "
            f"campus file. An exported project holds the earlier file as campus_electrical/{BACKUP_FILE}.",
            True,
        )
    above = {x["id"]: x for x in done.above}
    for x in done.notes:
        if x["what"] == "added":
            line("added", _added(x, spec) + (NOT_KNOWN if no_record else ""), True)
    for group in _of_element(done.notes, "kept"):
        for x in group:
            line("kept", _kept(x, above.get(x["id"]) if x["field"] == "p_mw" else None), True)
    for x in done.notes:
        if x["what"] == "check":
            name, unit = _named(x["field"])
            line(
                "check",
                f"Your value is kept: the {name} of “{x['name']}” is {_value(x['from'], unit)}, on a rating that "
                "changed with the latest solve. Check it in the campus file.",
                True,
            )
    ties = [(x["what"], text) for x in done.notes if (text := _tie(x))]
    for what, text in ties:
        if what == "counted_closed":
            line(what, text, True)
    if left := _left_out(done.notes):
        line("left_out", check=True, **left)
    for x in done.notes:
        if x["what"] == "unprotected":
            one = len(x["to"]) == 1
            loads = _listed([f"“{load}”" for load in x["to"]])
            line(
                "unprotected",
                f"The UPS “{x['name']}” does not protect {loads} in the grid checks, because "
                f"{'that load is' if one else 'those loads are'} not in the campus file.",
                True,
            )
    for text in done.balance:
        line("balance", f"{text[0].upper()}{text[1:]}.", True)
    for what, text in ties:
        if what == LAST:
            line(what, text, True)
    for group in updated:
        line("updated", _updated(group))
    for x in removed:
        line("removed", f"Removed, because the latest solve no longer builds it: “{x['name']}”.")
    return out


#: The kind of line to check that comes after the others: a tie left out needs no action.
LAST = "left_open"

MOVED = {
    "kind": "moved",
    "check": True,
    "text": "The campus file was edited while the grid checks ran, so the values of the latest solve were not "
    "written to it. Run the grid checks again.",
}


def joined(earlier, lines) -> list:
    """The lines of an update and those of the run right after it, each once,
    the ones to check first."""
    out = list({x["text"]: x for x in [*earlier, *lines]}.values())
    return sorted(out, key=lambda x: (not x["check"], x["kind"] == LAST))


def write_lines(run_dir, lines) -> None:
    (run_dir / NOTES_FILE).write_text(json.dumps({"lines": lines}, ensure_ascii=False))


def document_texts(lines) -> list:
    """The sentences for a document. Its reader cannot open the panel, so one
    that counts some names is followed by all of them, one each."""
    out = []
    for x in lines:
        out.append(x["text"])
        if len(x.get("all", ())) > MOST_NAMED:
            out += [f"Left out of the grid checks: {name}." for name in x["all"]]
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
        for x in (lines if isinstance(lines, list) else [])
        if isinstance(x, dict) and isinstance(x.get("text"), str)
    ]
