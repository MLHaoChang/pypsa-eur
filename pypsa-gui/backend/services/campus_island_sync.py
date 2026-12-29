"""The island settings carried into the campus file (microgrid walkthrough issue 05).

The campus file is drafted once and then edited by hand, so an edit of the island settings
(``island_config.json``) used to stop at the settings: a grid run went on with the old values. This
module carries an edit over and keeps what somebody changed in the campus file.

It is a three-way comparison, value by value: what the OLD settings draw, what the NEW settings draw
(both by gridspine's own draft, on the same network and layout) and what the campus file holds.

* The edit does not change the value: the campus file keeps its own.
* It does, and the file holds the old drawing: the new one replaces it.
* It does, and the file holds a third value: that one stays, and a note names both.
* A unit's ``control`` changes: its block goes over whole, or stays whole and is named.

Nothing here refuses a save: what cannot be carried over becomes a note.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import pathlib
from collections.abc import Iterator

import yaml
from fastapi import HTTPException

from services.adequacy.island_config import ContractError

# Guarded like island_config: a build without gridspine refuses the settings before anything here draws.
try:
    from gridspine.producers.campus import draft_campus, draft_requirements
    from gridspine.schema.island import ffr_sizing
    from gridspine.schema.refusal import load_yaml
except ImportError:  # pragma: no cover - build-shape branch
    draft_campus = draft_requirements = ffr_sizing = load_yaml = None

#: The fields an FFR preset sizes from the unit's rating (``ffr_sizing``).
_FFR_SIZED = ("fw_k_mw_per_hz", "fw_ramp_mw_per_s", "fw_p_limit_mw")
#: Fields that hold campus unit ids.
_ID_FIELDS = ("it_load", "ride_through_storage")
_ABSENT = object()
#: What a note calls the island requirements, beside the units' names.
REQUIREMENTS = "requirements"
#: ``{"notes": [...], "base": config}`` beside the campus file. ``base``: the settings the campus file
#: last followed, kept while a later edit could not be carried over.
SYNC_FILE = "island_sync.json"

Path = tuple[str, ...]
log = logging.getLogger(__name__)
#: Why a value was not carried over, when the cause is not one a user can name; the log has the error.
_NO_FIT = "do not fit the campus file"


class NotSolved(ContractError):
    """The project has no solved network, so nothing can be drawn from its settings."""


class Unreadable(ContractError):
    """The campus file or the network file is damaged; the message says which."""


def _campus_spec(path: pathlib.Path) -> dict:
    """The parsed campus file, its units each a block, and each ``island`` in it."""

    def block(x) -> bool:
        return x is None or isinstance(x, dict) and "value" not in x

    try:
        spec = load_yaml(path.read_bytes())
        campus = spec["campus"]
        units = list(campus["units"].values())
        if all(isinstance(unit, dict) for unit in units) and all(
            block(x.get("island")) for x in (campus, *units)
        ):
            return spec
    except (yaml.YAMLError, ValueError, KeyError, TypeError) as exc:
        log.warning("the campus file was not read: %s", exc)
    except (AttributeError, RecursionError, OSError) as exc:
        log.warning("the campus file was not read: %s", type(exc).__name__)
    raise Unreadable("the campus file cannot be read")


def note(what: str, field: str | None, settings, campus) -> dict:
    """One value that differs: the unit (or "requirements"), the field, and both values."""
    return {"unit": what, "field": field, "settings": settings, "campus": campus}


def reason(text: str, unit: str | None = None) -> dict:
    return {"unit": unit, "reason": text}


# ── values ──────────────────────────────────────────────────────────────────


def _leaves(block, path: Path = ()) -> Iterator[tuple[Path, object]]:
    """The values of a campus-file block by path; a tagged number (``{value, source}``) is one value."""
    if isinstance(block, dict) and "value" not in block:
        for key, inner in block.items():
            yield from _leaves(inner, (*path, str(key)))
    elif block is not None:
        yield path, block


def plain(leaf):
    """A leaf without its source tag; None for an absent one."""
    if leaf is _ABSENT:
        return None
    return leaf["value"] if isinstance(leaf, dict) and "value" in leaf else leaf


def same(a, b) -> bool:
    """Equal as values: the source tag, 2 against 2.0 and a tuple against a list do not count."""
    if (a is _ABSENT) != (b is _ABSENT):
        return False
    return _equal(plain(a), plain(b))


def _equal(a, b) -> bool:
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b))
    if any(isinstance(x, (bool, str)) or x is None for x in (a, b)):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-9)
    return a == b


def _sized_together(leaves: dict[Path, object]) -> bool:
    """Whether the block's FFR numbers are what the preset sizes for ONE rating, whichever: the campus
    file's rating follows a later solve without them, and nobody edited anything then."""
    held = {f: leaves.get((f,)) for f in _FFR_SIZED}
    if any(not isinstance(plain(v), (int, float)) for v in held.values()):
        return False
    try:
        sized = ffr_sizing(plain(held["fw_p_limit_mw"]))
    except ContractError:
        return False
    return all(same(held[f], sized[f]) for f in _FFR_SIZED)


def differing(
    settings: dict | None, campus: dict | None, *, any_rating: bool = False
) -> list[tuple[Path, object, object]]:
    """``(path, settings' value, campus file's value)`` of each value the two blocks hold differently.
    ``any_rating``: FFR numbers sized for two different ratings count as equal."""
    a, b = dict(_leaves(settings or {})), dict(_leaves(campus or {}))
    skip = (
        _FFR_SIZED if any_rating and _sized_together(a) and _sized_together(b) else ()
    )
    return [
        (path, a.get(path, _ABSENT), b.get(path, _ABSENT))
        for path in dict.fromkeys([*a, *b])
        if path[0] not in skip and not same(a.get(path, _ABSENT), b.get(path, _ABSENT))
    ]


def _put(block: dict, path: Path, leaf) -> None:
    *parents, last = path
    for key in parents:
        block = block.setdefault(key, {})
    if leaf is _ABSENT:
        block.pop(last, None)
    else:
        block[last] = copy.deepcopy(leaf)


# ── one block ───────────────────────────────────────────────────────────────


def merge_block(
    what: str, old: dict | None, new: dict | None, campus: dict | None
) -> tuple[dict | None, list[dict]]:
    """The campus file's block after the edit from ``old`` to ``new``, and the notes on what it kept."""
    moved = differing(new, old)
    if not moved:
        return campus, []
    whole = old is None or new is None or old.get("control") != new.get("control")
    if whole:
        if not differing(old, campus, any_rating=True):
            return copy.deepcopy(new), []
        if not differing(new, campus, any_rating=True):
            return campus, []
        return campus, [note(what, None, None, None)]
    out, notes = copy.deepcopy(campus or {}), []
    held = dict(_leaves(out))
    sized = _sized_together(dict(_leaves(old))) and _sized_together(held)
    for path, after, before in moved:
        mine = held.get(path, _ABSENT)
        if same(mine, before) or (sized and path[0] in _FFR_SIZED):
            _put(out, path, after)
        elif not same(mine, after):
            notes.append(note(what, ".".join(path), plain(after), plain(mine)))
    return out, notes


# ── the whole campus ────────────────────────────────────────────────────────


def _unit_ids(campus: dict, drawn: dict) -> dict[str, str]:
    """Campus-file unit id by drafted unit id: the same id for the same PyPSA element, else the element's
    only unit on both sides (a unit renamed by hand)."""

    def by_name(units: dict) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for uid, unit in units.items():
            if isinstance(unit, dict) and unit.get("pypsa_name") is not None:
                out.setdefault(str(unit["pypsa_name"]), []).append(uid)
        return out

    mine, drafted = by_name(campus), by_name(drawn)
    ids = {}
    for name, uids in drafted.items():
        held = mine.get(name, [])
        for uid in uids:
            if uid in held:
                ids[uid] = uid
            elif len(uids) == len(held) == 1:
                ids[uid] = held[0]
    return ids


def _renamed(block: dict | None, ids: dict[str, str]) -> dict | None:
    """``block`` with the unit ids it names as the campus file writes them."""
    if not block:
        return block
    out = dict(block)
    for field in _ID_FIELDS:
        if isinstance(out.get(field), list):
            out[field] = [ids.get(uid, uid) for uid in out[field]]
    return out


def _unit_block(unit: dict | None) -> dict | None:
    """A unit's island block with ``xd_pp``, which the file keeps on the unit itself."""
    if unit is None:
        return None
    block = dict(unit.get("island") or {})
    if "xd_pp" in unit:
        block["xd_pp"] = unit["xd_pp"]
    return block or None


def merge_campus(
    old: dict, new: dict, campus: dict, *, left_out: frozenset[str] = frozenset()
) -> tuple[dict, list[dict]]:
    """The campus description after the edit, and the notes. ``old`` and ``new`` are what the settings
    before and after draw; ``left_out`` the PyPSA names the draft refused."""
    out, notes = copy.deepcopy(campus), []
    ids = _unit_ids(out["units"], new["units"])
    for uid, drawn in new["units"].items():
        name = str(drawn.get("pypsa_name"))
        if name in left_out:
            continue
        before, after = (
            _renamed(_unit_block(d["units"].get(uid)), ids) for d in (old, new)
        )
        if not differing(after, before):
            continue
        if uid not in ids:
            notes.append(
                reason(
                    f"“{name}” is not in the campus file, so its new settings are not there either.",
                    name,
                )
            )
            continue
        unit = out["units"][ids[uid]]
        block, kept = merge_block(name, before, after, _unit_block(unit))
        notes += kept
        block = dict(block or {})
        for field, value in (
            ("xd_pp", block.pop("xd_pp", None)),
            ("island", block or None),
        ):
            if value is None:
                unit.pop(field, None)
            else:
                unit[field] = value
    block, kept = merge_block(
        REQUIREMENTS,
        _renamed(old.get("island"), ids),
        _renamed(new.get("island"), ids),
        out.get("island"),
    )
    notes += kept
    if block:
        out["island"] = block
    return out, notes


def campus_differences(
    drawn: dict, campus: dict, *, left_out: frozenset[str] = frozenset()
) -> list[dict]:
    """Every island value the campus file holds differently from what the settings draw now."""
    ids = _unit_ids(campus["units"], drawn["units"])
    pairs = [
        (
            str(unit.get("pypsa_name")),
            _unit_block(unit),
            _unit_block(campus["units"][ids[uid]]),
        )
        for uid, unit in drawn["units"].items()
        if uid in ids and str(unit.get("pypsa_name")) not in left_out
    ]
    pairs.append((REQUIREMENTS, drawn.get("island"), campus.get("island")))
    found = [
        note(what, ".".join(path), plain(a), plain(b))
        for what, mine, theirs in pairs
        for path, a, b in differing(_renamed(mine, ids), theirs, any_rating=True)
    ]
    return [
        x for k, x in enumerate(found) if x not in found[:k]
    ]  # split units say it once


# ── what the settings draw ──────────────────────────────────────────────────


def _refusal(n, name: str, exc: ContractError) -> str:
    """Why the draft left the unit ``name`` out, in words; the error's own text goes to the log."""
    kinds = ("generators", "storage_units", "stores", "links", "loads")
    if not any(name in getattr(n, kind).index for kind in kinds):
        return "the network has no component of that name"
    log.warning("the draft refused the island settings of %s: %s", name, exc)
    return f"its settings {_NO_FIT}"


def draw(n, island: dict | None, layout: dict | None, f_hz: float | None = None) -> tuple[dict, dict[str, str]]:
    """The campus the settings ``island`` (validated) draw on ``n``, and why a unit was left out, by its
    PyPSA name. A unit the draft refuses keeps out only itself."""

    def attempt(cfg):
        return draft_campus(n, island=cfg, layout=layout, f_hz=f_hz).spec["campus"]

    def only(units, ride_through):
        needs = {**island["requirements"], "ride_through_storage": ride_through}
        return {**island, "units": units, "requirements": needs}

    try:
        return attempt(island), {}
    except ContractError:
        if not island or not island["units"]:
            raise
    refused = {}
    for name, block in island["units"].items():
        try:
            attempt(only({name: block}, []))
        except ContractError as exc:
            refused[name] = _refusal(n, name, exc)
    if not refused:
        raise ContractError(
            "the island settings draw no campus together, though each unit does alone"
        )
    ride_through = [
        x
        for x in island["requirements"]["ride_through_storage"] or []
        if x not in refused
    ]
    kept = {
        name: block for name, block in island["units"].items() if name not in refused
    }
    return attempt(only(kept, ride_through)), refused


# ── a run ───────────────────────────────────────────────────────────────────


#: In a run directory: what the island settings and the campus file held differently when it started.
DIFFERENCES_FILE = "island_differences.json"
#: Which part of a run reads which of the two files.
WHO_USES_WHICH = (
    "The hourly island steps use the island settings; the load flow, short-circuit and frequency "
    "checks use the campus file."
)
NOT_RECORDED = "This run does not say which island settings it used. Run the study again before using these numbers."
CHANGED = "The island settings have changed since this run. Run the study again before using these numbers."


def fingerprint(path) -> str:
    """The values of the island settings at ``path``; "none" without the file."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return "none"
    try:
        # Without the source tags: an undone edit has the old values and its own source.
        values = {
            ".".join(path): plain(leaf) for path, leaf in _leaves(json.loads(text))
        }
        text = json.dumps(values, sort_keys=True)
    except (ValueError, AttributeError, TypeError):
        pass
    return hashlib.sha256(text.encode()).hexdigest()


def used_by_run(run) -> str | None:
    """The fingerprint of the settings the run at ``run`` read (its own copy); None when it has island
    tables but no copy, a run from before the copy was kept."""
    from services.adequacy.island_config import ISLAND_HOURLY_CSV, SIDECAR_NAME

    used = fingerprint(run / SIDECAR_NAME)
    return None if used == "none" and (run / ISLAND_HOURLY_CSV).is_file() else used


def out_of_date(run, sidecar) -> str | None:
    """Why the run at ``run`` does not describe the island settings of now, in words; None when it does."""
    used = used_by_run(run)
    if used is None:
        return NOT_RECORDED
    return None if used == fingerprint(sidecar) else CHANGED


def compare_at_run(
    n, island: dict | None, campus: dict, layout: dict | None
) -> list[dict]:
    """What ``island`` (validated) and the campus file hold differently, for a run on ``n``."""
    if island is None:
        return []
    try:
        drawn, refused = draw(n, island, layout)
    except ContractError as exc:
        log.warning(
            "the island settings and the campus file were not compared: %s", exc
        )
        return [
            reason(
                f"The units were not compared: their island settings {_NO_FIT}. The requirements were."
            ),
            *_requirements_differing(island, campus),
        ]
    out = campus_differences(drawn, campus, left_out=frozenset(refused))
    return out + [
        reason(f"Not compared: {why}.", name) for name, why in refused.items()
    ]


def _requirements_differing(island: dict, campus: dict) -> list[dict]:
    """The requirements the two hold differently, read without drawing a unit. The ride-through storage,
    unit names on one side and campus ids on the other, is no limit of a check and is left out."""
    found = differing(draft_requirements(island["requirements"]), campus.get("island"))
    return [
        note(REQUIREMENTS, ".".join(path), plain(a), plain(b))
        for path, a, b in found
        if path[0] != "ride_through_storage"
    ]


def requirement_differences(differences: list[dict]) -> dict[str, tuple]:
    """``{requirement: (settings' value, campus file's value)}``, for the checks held to one."""
    return {
        x["field"]: (x["settings"], x["campus"])
        for x in differences
        if x["unit"] == REQUIREMENTS and x.get("field")
    }


# ── the project's files ─────────────────────────────────────────────────────


def _record(project) -> dict:
    from services import campus_electrical_service as ce

    return _read_record(ce.campus_dir(project) / SYNC_FILE)


def _read_record(path: pathlib.Path) -> dict:
    try:
        return _checked_record(json.loads(path.read_text()))
    except (OSError, ValueError, RecursionError):
        return {}


#: The file travels in a project bundle: at most this many notes, and texts this long, are read from it.
_MAX_NOTES, _MAX_TEXT = 200, 500


def _checked_record(record) -> dict:
    """What of a sync file has the shape this module writes; the rest is dropped, never refused."""
    if not isinstance(record, dict):
        return {}
    held = record.get("notes")
    notes = [_checked_note(x) for x in (held if isinstance(held, list) else [])]
    out: dict = {"notes": [x for x in notes if x is not None][:_MAX_NOTES]}
    if "base" in record:
        try:
            if record["base"] is not None:
                _validated_base(record["base"])
            out["base"] = record["base"]
        except Exception as exc:  # noqa: BLE001 — whatever an odd file raises, a save goes on without it
            log.warning(
                "the base in %s was not read: %s", SYNC_FILE, type(exc).__name__
            )
    return out


def _validated_base(base: dict) -> dict:
    """``base`` (raw) checked and completed as settings are. Its ride-through storage may name nothing, which
    settings may not: every storage was left out (`_base_without`)."""
    from services.adequacy.island_config import validate

    base = copy.deepcopy(base)
    needs = base.get("requirements")
    none = isinstance(needs, dict) and needs.get("ride_through_storage") == []
    if none:
        del needs["ride_through_storage"]
    config = validate(base)
    if none:
        config["requirements"]["ride_through_storage"] = []
    return config


def _checked_note(x) -> dict | None:
    def text(v) -> bool:
        return isinstance(v, str) and v.isprintable()

    def value(v) -> bool:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return -1e15 < v < 1e15
        return v is None or isinstance(v, bool) or text(v) and len(v) <= _MAX_TEXT

    if not isinstance(x, dict):
        return None
    unit = x.get("unit")
    if not (unit is None or text(unit) and len(unit) <= _MAX_TEXT):
        return None
    if "reason" in x:
        return reason(x["reason"][:_MAX_TEXT], unit) if text(x["reason"]) else None
    if unit is None or not {"field", "settings", "campus"} <= set(x):
        return None
    if not (text(x["field"]) and len(x["field"]) <= _MAX_TEXT):
        return None
    for v in (x["settings"], x["campus"]):
        if not all(map(value, v if isinstance(v, list) and len(v) <= 100 else [v])):
            return None
    return note(unit, x["field"], x["settings"], x["campus"])


def keep_record(project, record: dict) -> None:
    """Write (or, empty, remove) the notes."""
    from services import campus_electrical_service as ce

    _write_record(ce.campus_dir(project) / SYNC_FILE, record)


def units_came(project, names, settings: str | None) -> None:
    """The campus file got the units ``names`` with the island ``settings`` (the file's text): a note that one's
    settings did not reach it is gone, and the next edit starts from them. The caller holds ``ce.campus_file_lock``."""
    record = _record(project)
    notes = record.get("notes", [])
    came = {x["unit"] for x in notes if "field" not in x} & set(names)
    if not came:
        return
    record["notes"] = [x for x in notes if "field" in x or x["unit"] not in came]
    held = (json.loads(settings) if settings else {}).get("units") or {}
    if (record.get("base") or {}).get("units") is not None:
        record["base"]["units"].update({k: held[k] for k in came if k in held})
    keep_record(project, record)


def follow_apply(path: pathlib.Path, old_text: str | None, new_text: str) -> None:
    """An apply wrote the same values into the settings and the campus file: the record at ``path`` follows,
    or the next edit would take them for hand edits (``base``) or name a value that is gone (the notes)."""
    record = _read_record(path)
    if not record.get("notes"):
        return
    new = json.loads(new_text)
    if isinstance(record.get("base"), dict):
        for p, after, _ in differing(new, json.loads(old_text) if old_text else None):
            _put(record["base"], p, after)
    record["notes"] = [
        y
        for x in record["notes"]
        for y in (_restated([x], new) if "field" in x else [x])
    ]
    _write_record(path, record)


def _write_record(path: pathlib.Path, record: dict) -> None:
    from services.atomic_io import atomic_write_text

    if record.get("notes"):
        atomic_write_text(path, json.dumps(record, indent=2))
    else:
        path.unlink(missing_ok=True)


def _network_and_layout(project):
    """The solved network a draft reads, and the project's layout."""
    from services import campus_electrical_service as ce

    try:
        path = ce._network(project)
    except HTTPException as exc:
        raise NotSolved("the project has no saved network") from exc
    try:
        with ce._netcdf_lock():
            n = ce.cs.load_solved_network(path)
    except (RuntimeError, OSError) as exc:  # what netCDF raises for a damaged file
        log.warning("the network was not read: %s", exc)
        raise Unreadable("the project's network file cannot be read") from exc
    if not ce.cs.is_solved(n):
        raise NotSolved("the project is not solved")
    return n, ce.project_layout(project)


def carry_over(project, old: dict | None, new: dict) -> tuple[str | None, dict | None]:
    """The campus file's text after the island settings go from ``old`` to ``new`` (raw, ``new`` already
    checked), None when it does not change; and the record to keep, None to leave it as it is. Never
    refuses: a network that is missing or not solved, or a campus the new values do not fit, is a note."""
    from services import campus_electrical_service as ce
    from services.adequacy.island_config import validate

    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    if not path.is_file():
        return None, {}
    record = _record(project)
    base = record.get("base", old)
    if base == new and "base" not in record:
        return None, None
    earlier = _restated([x for x in record.get("notes", []) if "field" in x], new)
    try:
        spec = _campus_spec(path)
        n, layout = _network_and_layout(project)
        # A unit refused before and not now has no block in ``before``: the campus file takes it if it has none.
        before, _ = draw(n, None if base is None else _validated_base(base), layout)
        after, refused = draw(n, validate(new), layout)
        merged, kept = merge_campus(
            before, after, spec["campus"], left_out=frozenset(refused)
        )
        text = None
        if merged != spec["campus"]:
            text = yaml.safe_dump({**spec, "campus": merged}, sort_keys=False)
            ce.check_campus_text(text)
    except (HTTPException, ValueError, KeyError, TypeError, OSError) as exc:
        text = "The last change of the island settings did not reach the campus file"
        if isinstance(exc, NotSolved):
            text += " because the project is not solved. Solve it, then save the island settings again."
        elif isinstance(exc, Unreadable):
            text += f": {exc}."
        else:
            log.warning("the island settings were not carried over: %s", exc)
            text += f": the new values {_NO_FIT}."
        return None, {"notes": [*earlier, reason(text)], "base": base}
    whole = {x["unit"] for x in kept if x.get("field") is None and "field" in x}
    named = {(x["unit"], x["field"]) for x in [*kept, *earlier] if "field" in x}
    notes = [
        x
        for x in campus_differences(after, merged, left_out=frozenset(refused))
        if x["unit"] in whole or (x["unit"], x["field"]) in named
    ]
    notes += [x for x in kept if "field" not in x]
    notes += [
        reason(f"The settings of “{name}” did not reach the campus file: {why}.", name)
        for name, why in refused.items()
    ]
    if refused:
        return text, {"notes": notes, "base": _base_without(refused, base, new, after)}
    return text, {"notes": notes}


def _base_without(refused: dict, base: dict | None, new: dict, after: dict) -> dict:
    """The settings the campus file follows after an edit that left out the ``refused`` units: the new ones,
    with those units as they were. ``after``: what was drawn without them. Its ride-through storage is
    written out, since a list left to the default would hold them again."""
    out, before = copy.deepcopy(new), (base or {}).get("units") or {}
    for name in refused:
        out["units"].pop(name, None)
        if name in before:
            out["units"][name] = copy.deepcopy(before[name])
    if out.get("requirements"):
        held = (after.get("island") or {}).get("ride_through_storage") or []
        out["requirements"]["ride_through_storage"] = [
            after["units"][uid]["pypsa_name"] for uid in held
        ]
    return out


def _restated(notes: list[dict], settings: dict) -> list[dict]:
    """The notes on a value, each with what ``settings`` (raw) hold for it now."""
    held, out = dict(_leaves(settings)), []
    for x in notes:
        head = (REQUIREMENTS,) if x["unit"] == REQUIREMENTS else ("units", x["unit"])
        path = (*head, *x["field"].split("."))
        if path in held:
            x = {**x, "settings": plain(held[path])}
        out.append(x)
    return out


def notes(project) -> list[dict]:
    """The notes that still hold: one whose value in the campus file has since become the settings' is
    gone, one edited to another value shows that value."""
    from services import campus_electrical_service as ce

    kept = _record(project).get("notes") or []
    if not kept:
        return []
    try:
        campus = _campus_spec(ce.campus_dir(project) / ce.CAMPUS_FILE)["campus"]
        held: dict[str, list[dict]] = {
            REQUIREMENTS: [dict(_leaves(campus.get("island") or {}))]
        }
        for unit in campus["units"].values():
            held.setdefault(str(unit.get("pypsa_name")), []).append(
                dict(_leaves(_unit_block(unit) or {}))
            )
    except (Unreadable, TypeError, AttributeError):
        return kept
    out = []
    for x in kept:
        if "field" not in x:
            out.append(x)
            continue
        path = tuple(x["field"].split("."))
        differ = [
            plain(b.get(path, _ABSENT))
            for b in held.get(x["unit"], [])
            if not _equal(plain(b.get(path, _ABSENT)), x["settings"])
        ]
        if differ:
            out.append({**x, "campus": differ[0]})
    return out
