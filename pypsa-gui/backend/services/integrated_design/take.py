# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
"Use this design": the units of the stored design become the project's own.

``of`` makes the offer of the run again on the unchanged project (``candidates.offer``), so a unit goes in exactly as the
search counted it: one row each, with its size, failure data, price, life and series. ``Plan.told`` is the list the user
sees before the click; its ``seen`` covers everything shown and everything written, and ``put`` runs only for the same one.

What the project could still size is no longer open, for it would be bought twice otherwise: it stays at the size the
project builds in any case. A generator, storage, link or store without one leaves: the search had none of it, and the
app's own check refuses a fixed unit of 0 MW. (A line of size 0 is not the same as none, so it is not removed.)

A setting that names a unit on offer has the same entry for each unit built from it (``swapped``). A place where the app
does not know what that means is refused by its name, never left out. Undo brings all of it back (``Undoing``), except
the study without the grid, which every edit of its settings deletes, and places in the 3D view, which the list tells.

Afterwards the network carries a note (``NOTE``) of the design it holds, for as long as its inputs are the same.
"""

from __future__ import annotations

import copy
import dataclasses
import datetime as _dt
import hashlib
import json
import math
import pathlib
import uuid
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from harness.guards import fingerprint
from services.adequacy import unit_size_entry
from services.asset_schema.schema import CLASS_ATTR
from services.integrated_design import candidates as offers
from services.integrated_design import contracts as C
from services.integrated_design import inputs, store
from services.integrated_design import words as W

#: The key of the note in the network's ``meta``: it is saved, copied and undone with the network.
NOTE = "integrated_design_taken"
_TABLES = {"Generator": "generators", "StorageUnit": "storage_units", "Link": "links"}
#: What can leave: a row of size 0 of these does what no row does.
_LEAVES = {**_TABLES, "Store": "stores"}
#: Every table with a size the optimisation could choose, as (table, size, unit).
_SIZED = (
    ("generators", "p_nom", "MW"),
    ("storage_units", "p_nom", "MW"),
    ("links", "p_nom", "MW"),
    ("stores", "e_nom", "MWh"),
    ("lines", "s_nom", "MVA"),
    ("transformers", "s_nom", "MVA"),
)
UNDO = "The app saves the project right after this. One undo takes all of it back until you save again or close the project. The app also keeps one stored undo of it, usable while nothing else has changed."  # fmt: skip
NOTHING_OPEN = "After this, the project has no units left to size: a new run or optimisation cannot choose others."
CAMPUS = "The campus study keeps its own list of units. Draft it again to have the new ones in it."
#: Every unit has to be on the list the user agrees to: more kinds than this are refused.
MOST_ROWS = 500
NO_BRIDGE = "The settings for running without the grid name no battery any more, for the design has none."
_CHANGED = "The project or its design has changed since this list was made. Look at the new list, and start again."


class Refused(Exception):
    """The design cannot go into the project, for a reason in the user's words."""


@dataclasses.dataclass(frozen=True)
class Plan:
    """What taking the design changes. ``rows``: per component the new rows with their series; ``copies``: per table the
    row each new unit is a copy of; ``held``: per table each
    size that is no longer open; ``paid``: those of ``held`` that the site has already; ``gone``: per table the units that
    leave; ``params``: where the figures of the new rows come from; ``config``: the solver settings that change;
    ``island``: the settings for running without the grid, None when they stay; ``told``: the list for the user."""

    rows: Mapping[str, Mapping[str, dict]]
    series: Mapping[str, Mapping[str, Mapping[str, Any]]]
    copies: Mapping[str, Mapping[str, str]]
    held: Mapping[str, Mapping[str, float]]
    paid: Mapping[str, tuple[str, ...]]
    gone: Mapping[str, tuple[str, ...]]
    params: Mapping[str, Mapping[str, dict]]
    config: Mapping[str, Any]
    island: dict | None
    note: Mapping[str, Any]
    told: dict

    @property
    def names(self) -> list[str]:
        return [x for rows in self.rows.values() for x in rows]

    @property
    def leaves(self) -> frozenset[str]:
        return frozenset(x for names in self.gone.values() for x in names)


# ── settings that name a unit ────────────────────────────────────────────────


def _entry_of_each(path: tuple[str, ...]) -> bool:
    """Whether the mapping at ``path`` has one entry for each unit."""
    if (
        path[-1:] == ("value",)
    ):  # a figure as the template set it, beside the project's own (``finance_assumed``)
        path = path[:-1]
    return bool(path) and (
        path[-1] in ("units", unit_size_entry.FIELD) or path[-1].endswith("_by_asset")
    )


_ISLAND = "the settings for running without the grid"
_BRIDGES = "ride_through_storage"
_NAME_LISTS = ("asset_ids", _BRIDGES)
#: What a unit bought beside one that stands there does not take from it: the date it was built, and its contracts.
_OF_ITS_OWN = ("cod_by_asset", "asset_ids")


_SETTINGS = "the project's settings"
#: The project's settings by the words of the page they are on.
_PLACES = {
    "commercial": "the contracts and the grid connection",
    "finance": "the inputs of the investment case",
    "finance_assumed": "the inputs of the investment case",
    "business_case": "the inputs of the business case",
}


def _name_of(entry: Any) -> str:
    """What the user calls an entry of the settings."""
    if not isinstance(entry, Mapping):
        return ""
    return next((x for k in ("name", "label", "title", "id") if isinstance(x := entry.get(k), str) and x), "")  # fmt: skip


def _place(where: str, path: tuple[str, ...], entry: str) -> str:
    """The place in the user's words: which page, and which entry there."""
    if where == _SETTINGS and path:
        where = _PLACES.get(path[0], where)
    return f"{where}{f', in “{W._clean(entry)}”' if entry else ''}"


def swapped(
    value: Any,
    new: Mapping[str, tuple[str, ...]],
    gone: frozenset[str],
    where: str,
    beside: frozenset[str] = frozenset(),
) -> Any:
    """A copy of the settings ``value`` in which each unit of ``new`` has what its source has, and a source in ``gone``
    has nothing. ``Refused`` for a place that names a source and is not known; ``where`` names the settings in it.
    ``beside``: the sources that were never on offer themselves (``_OF_ITS_OWN``)."""
    named = {**dict.fromkeys(gone, ()), **new}

    def after(name: str, path: tuple[str, ...]) -> tuple[str, ...]:
        if name in beside and set(_OF_ITS_OWN) & set(path[-2:]):
            return (name,)
        return (*(() if name in gone else (name,)), *named[name])

    def go(x: Any, path: tuple[str, ...], entry: str = "") -> Any:
        if isinstance(x, Mapping):
            entry = _name_of(x) or entry
            out = {}
            for k, v in x.items():
                own = go(v, (*path, str(k)), entry)
                if k not in named:
                    out[k] = own
                    continue
                if not _entry_of_each(path):
                    raise _unknown(k, path, where, entry)
                out.update({name: copy.deepcopy(own) for name in after(k, path)})
            return out
        if isinstance(x, (list, tuple)):
            out = []
            for v in x:
                own = v.get("asset_id") if isinstance(v, Mapping) else None
                if isinstance(v, str) and v in named:
                    if path[-1:] == () or path[-1] not in _NAME_LISTS:
                        raise _unknown(v, path, where, entry)
                    out += after(v, path)
                elif own in named:
                    go({k: y for k, y in v.items() if k != "asset_id"}, path, entry)
                    out += [copy.deepcopy(dict(v)) | {"asset_id": name} for name in after(own, path)]  # fmt: skip
                else:
                    out.append(go(v, path, entry))
            return type(x)(out)
        if hasattr(x, "model_dump"):
            raw = x.model_dump()
            entry = _name_of(raw) or entry
            done = go(raw, path, entry)
            return x if done == raw else _valid(type(x), done, path, where, entry)
        # A unit can be called "bess", as its kind is.
        if isinstance(x, str) and x in named and path[-1:] != ("kind",):
            raise _unknown(x, path, where, entry)
        return copy.deepcopy(x)

    return go(value, ())


def _valid(model, value: dict, path: tuple[str, ...], where: str, entry: str):
    from pydantic import ValidationError

    try:
        return model.model_validate(value)
    except ValidationError as exc:
        raise Refused(
            f"{W._capital(_place(where, path, entry))}: this would not hold without the units that leave. Change it there "
            "first, and run the integrated design again."
        ) from exc


def _unknown(name: str, path: tuple[str, ...], where: str, entry: str) -> Refused:
    # The entry can be about the unit and have no name but the unit's.
    place = _place(where, path, "" if entry == name else entry)
    return Refused(
        f"“{W._clean(name)}” is also named in {place}. The app cannot carry that over to the new units yet. Take it out "
        "there and run the integrated design again, or enter the new units by hand."
    )


def put_back(now: Any, before: Any, new: frozenset[str], gone: frozenset[str], lost: list[str] | None = None) -> Any:  # fmt: skip
    """``now`` without anything about the units ``new``, and with what ``before`` had for those that were ``gone``. What
    else was changed since stays. An entry that was about new units alone goes, and its name is added to ``lost``."""
    lost = [] if lost is None else lost
    if hasattr(now, "model_dump"):
        was = before.model_dump() if hasattr(before, "model_dump") else before
        return type(now).model_validate(put_back(now.model_dump(), was, new, gone, lost))  # fmt: skip
    if isinstance(now, Mapping):
        was = before if isinstance(before, Mapping) else {}
        out = {k: put_back(v, was.get(k), new, gone, lost) for k, v in now.items() if k not in new}  # fmt: skip
        for k in _NAME_LISTS:
            if now.get(k) and not out[k]:  # it named new units alone
                if was.get(k):
                    out[k] = copy.deepcopy(was[k])
                elif k == _BRIDGES:
                    del out[k]
                    lost.append(_BRIDGES)
        back = {k: copy.deepcopy(v) for k, v in was.items() if (k in gone or k == _BRIDGES) and k not in out}  # fmt: skip
        if not back:
            return out
        out |= back
        return {k: out[k] for k in (*(k for k in was if k in out), *(k for k in out if k not in was))}  # fmt: skip
    if isinstance(now, (list, tuple)):
        was = before if isinstance(before, (list, tuple)) else ()
        by_id = {v["id"]: v for v in was if isinstance(v, Mapping) and isinstance(v.get("id"), str)}  # fmt: skip
        out = []
        for v in now:
            if _named_by(v) in new:
                continue
            is_entry = isinstance(v, Mapping)
            own = put_back(v, by_id.get(v.get("id")) if is_entry else None, new, gone, lost)  # fmt: skip
            # An agreement on loads holds without a unit.
            if is_entry and v.get("asset_ids") and not own["asset_ids"] and not own.get("load_ids"):  # fmt: skip
                lost.append(str(v.get("id") or v.get("name") or "an entry without a name"))  # fmt: skip
                continue
            out.append(own)
        there = {_named_by(v) for v in out}
        for at, v in enumerate(was):
            if _named_by(v) in gone and _named_by(v) not in there:
                out.insert(at, copy.deepcopy(v))
        return type(now)(out)
    return copy.deepcopy(now)


def _named_by(entry: Any) -> str | None:
    """The unit an entry of a list is about."""
    name = entry.get("asset_id") if isinstance(entry, Mapping) else entry
    return name if isinstance(name, str) else None


def _document_names() -> dict[str, str]:
    from services.adequacy import asset_health, ram_inputs, stress, worksheet
    from services.solver.island import CUTS_FILE

    return {
        ram_inputs.CC_FILE: "the common causes of failures",
        ram_inputs.MW_FILE: "the maintenance windows",
        asset_health.SIDECAR_NAME: "the notes on where outage rates come from",
        worksheet.SIDECAR_NAME: "the reliability worksheet",
        stress.SIDECAR_NAME: "the stress scenarios",
        CUTS_FILE: "the frequency limits you applied",
    }


def _start_dates(n, after: dict, before: Mapping, chosen, offered, new, beside) -> list[str]:  # fmt: skip
    """A unit bought beside one that stands there starts when the other new units do, if they all start on one day. The
    names of those left without a date, though the investment case has dates (``finance_case._asset_cods``)."""
    fin, was = after.get("finance") or {}, (before.get("finance") or {}).get("cod_by_asset") or {}  # fmt: skip
    dates = fin.get("cod_by_asset")
    if not dates:
        return []
    out = []
    names = {x for source in beside for x in new[source]}
    for c, k in chosen:
        for x in offered.members[c.id][:k]:
            row = getattr(offered.network, _TABLES[c.component]).loc[x]
            if x not in names or float(row["build_year"] or 0) > 0:
                continue
            others = {str(v) for y, v in dates.items() if y in {z for zs in new.values() for z in zs}}  # fmt: skip
            # The design has none but this one: then the units that were on offer say when the project buys.
            others = others or {str(was[y]) for y in offered.members if y in was}
            if len(others) != 1:
                out.append(x)
                continue
            (day,) = others
            assumed = ((after.get("finance_assumed") or {}).get("cod_by_asset") or {}).get("value")  # fmt: skip
            for table in (dates, assumed):
                if isinstance(table, dict):
                    table[x] = day
    return out


def _documents(project_dir) -> Iterator[tuple[str, Any]]:
    """The other files that can name a unit, by the words for them. Undo does not hold them, so one that does is
    refused, and so is one that cannot be parsed."""
    for name, text in _document_names().items():
        data = _read(project_dir, name, text)
        if data is None:
            continue
        try:
            yield text, json.loads(data)
        except (ValueError, RecursionError) as exc:
            raise _unreadable(text) from exc


def _unreadable(text: str) -> Refused:
    return Refused(f"{W._capital(text)} cannot be read.")


def _read(project_dir, name: str, text: str) -> bytes | None:
    """The bytes of one file, None when it is not there. ``text``: the words for it."""
    try:
        return inputs._bytes(pathlib.Path(project_dir), name)
    except OSError as exc:
        raise _unreadable(text) from exc


# ── the plan ─────────────────────────────────────────────────────────────────


def _source_of(cid: str, component: str, n) -> str:
    """The project's row a unit is a copy of: the one on offer, or the transformer a second one stands beside."""
    index = getattr(n, _TABLES[component]).index
    if cid in index:
        return cid
    return cid.removesuffix(" (2)")


def _chosen(design: store.Design) -> tuple[C.Result, C.UnitSet]:
    if design.state != store.CURRENT:
        because = W._because(design.because)
        text = {
            store.NONE: "There is no design yet. Run the integrated design first.",
            store.OUT_OF_DATE: "The project has changed since this design was made. Run the integrated design again.",
        }.get(design.state, "The app cannot tell whether this design still fits the project. Run it again.")  # fmt: skip
        raise Refused(f"{text}{f' Changed: {W._and(because)}.' if because else ''}")
    up = design.result.upgrade
    return design.result, up.simulated[up.chosen].units


def of(n, config, project_dir, design: store.Design) -> Plan:
    """What it takes to put ``design`` into the project with the network ``n``, which stays as it is."""
    result, units = _chosen(design)
    if result.baseline.dimensioned:
        raise Refused(
            "The design starts from sizes that the app cannot write into the project yet. Enter its units by hand."
        )
    island = _island_settings(project_dir)
    offered = offers.offer(n, config, island)
    if C.fingerprint([dataclasses.asdict(c) for c in offered.candidates]) != (
        C.fingerprint([dataclasses.asdict(c) for c in result.candidates])
    ):
        raise Refused(
            "The units on offer are no longer those of the design, for example after an update of the app. Run the "
            "integrated design again."
        )
    chosen = [(c, units.counts[c.id]) for c in result.candidates if c.id in units.counts]  # fmt: skip
    rows: dict[str, dict] = {}
    series: dict[str, dict] = {}
    copies: dict[str, dict[str, str]] = {}
    params: dict[str, dict] = {}
    new: dict[str, tuple[str, ...]] = {}
    beside = set()
    for c, k in chosen:
        df, source = _TABLES[c.component], _source_of(c.id, c.component, n)
        names = offered.members[c.id][:k]
        taken = [x for x in names if x in getattr(n, df).index]
        if taken:
            raise Refused(
                f"The project already has {'a unit' if len(taken) == 1 else 'units'} called {W._quoted(map(W._clean, taken))}. "
                f"Rename {'it' if len(taken) == 1 else 'them'}, and run the integrated design again."
            )
        table, by_time = getattr(offered.network, df), getattr(offered.network, f"{df}_t")  # fmt: skip
        known = (n.meta.get("asset_params") or {}).get(c.component) or {}
        for name in names:
            rows.setdefault(c.component, {})[name] = table.loc[name].to_dict()
            copies.setdefault(df, {})[name] = source
            series.setdefault(df, {})[name] = {
                attr: frame[name].copy()
                for attr, frame in by_time.items()
                if name in frame.columns
            }
            if source in known:
                own = copy.deepcopy(known[source])
                if (
                    source != c.id
                ):  # its price is the library's, not the one of the transformer it stands beside
                    own = {k: v for k, v in own.items() if k not in offers.PRICE_FIELDS}
                params.setdefault(c.component, {})[name] = own
        if source != c.id:
            beside.add(source)
        new[source] = (*new.get(source, ()), *names)

    held = _held(n)
    leaves = _gone(held)
    gone = frozenset(x for names in leaves.values() for x in names)
    _one_unit_each(n, gone | {*new}, leaves)
    settings = _fields(config)
    for text, document in _documents(project_dir):
        try:
            swapped(document, new, gone, text)
        except RecursionError as exc:
            raise _unreadable(text) from exc
    after = swapped(settings, new, gone, _SETTINGS, frozenset(beside))
    undated = _start_dates(n, after, settings, chosen, offered, new, beside)
    island_after = None if island is None else _island_with(island, new, gone)
    plan = Plan(
        rows=rows,
        series=series,
        copies=copies,
        held={
            df: {x: size for x, (_, size) in sizes.items()}
            for df, sizes in held.items()
        },
        paid=_paid(n, held),
        gone=leaves,
        params=params,
        config={k: v for k, v in after.items() if v != settings[k]},
        island=island_after if island_after != island else None,
        note={"stored_at": design.stored_at},
        told={},
    )
    if len(chosen) > MOST_ROWS or sum(map(len, held.values())) > MOST_ROWS:
        raise Refused(f"The list would have more than {MOST_ROWS} rows, which nobody can check in one look.")  # fmt: skip
    _can_be_solved(n, config, plan)
    told = _told(result, chosen, offered, held, config, project_dir, n, plan)
    if (
        island_after
        and _BRIDGES in (island.get("requirements") or {})
        and _BRIDGES not in island_after["requirements"]
    ):
        told["notes"].append(NO_BRIDGE)
    if undated:
        told["notes"].append(f"{W._has([W._clean(x) for x in undated])} no start date yet. The investment case needs one: enter it there under COD.")  # fmt: skip
    written = {
        "rows": _json(rows),
        "series": {
            df: {
                x: {a: fingerprint(_json(s.tolist())) for a, s in by.items()}
                for x, by in found.items()
            }
            for df, found in series.items()
        },
        "held": plan.held,
        "paid": plan.paid,
        "gone": plan.gone,
        "params": _json(params),
        "config": _json(plan.config),
        "island": plan.island,
        "project": str(project_dir),
        "note": plan.note,
    }
    return dataclasses.replace(
        plan, told=told | {"seen": fingerprint({"told": told, "written": written})}
    )


def _fields(config) -> dict:
    return {f.name: getattr(config, f.name) for f in dataclasses.fields(config)}


def _json(value: Any) -> Any:
    """``value`` for a digest: numbers as texts, for a row holds infinities and blanks."""
    if isinstance(value, Mapping):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    if hasattr(value, "model_dump"):
        return _json(value.model_dump())
    return repr(value.item() if hasattr(value, "item") else value)


def _island_settings(project_dir) -> dict | None:
    from services.adequacy.island_config import SIDECAR_NAME

    from services.adequacy.island_config import ContractError, validate

    data = _read(project_dir, SIDECAR_NAME, _ISLAND)
    if data is None:
        return None
    try:
        found = json.loads(data)
        validate(copy.deepcopy(found))
    except ContractError as exc:
        raise Refused(
            "The settings for running without the grid are not valid. Fix them in the Island block of Grid study (Expert), "
            "then use this design."
        ) from exc
    except Exception as exc:  # whatever is in the file, it is not these settings
        raise _unreadable(_ISLAND) from exc
    return found


def _held(n) -> dict[str, dict[str, tuple[float, float]]]:
    """Per table each row the optimisation could still size: the size it has now, and the one it keeps, which is what
    the project builds in any case (``candidates._settle``)."""
    out: dict[str, dict] = {}
    for df, size, _ in _SIZED:
        frame = getattr(n, df)
        for name in frame.index[frame[f"{size}_extendable"].astype(bool)]:
            now, least = float(frame.at[name, size]), float(frame.at[name, f"{size}_min"])  # fmt: skip
            out.setdefault(df, {})[str(name)] = (now, max(0.0, least))
    return out


def _island_with(island: dict, new, gone: frozenset[str]) -> dict:
    """The settings for running without the grid with the new units, checked as at every edit."""
    from services.adequacy.island_config import ContractError, validate

    out = swapped(island, new, gone, "the settings for running without the grid")
    needs = out.get("requirements") or {}
    left = {x.get("kind") for x in (out.get("units") or {}).values()}
    if needs.get(_BRIDGES) == [] and "bess" not in left:
        # The list cannot be empty. Without it the app takes every battery, and there is none.
        del needs[_BRIDGES]
    try:
        validate(copy.deepcopy(out))
    except ContractError as exc:
        raise Refused(
            "The settings for running without the grid would not hold for the new units. Change them in the Island block "
            "of Grid study (Expert), and run the integrated design again."
        ) from exc
    return out


def _gone(held: Mapping[str, Mapping[str, tuple[float, float]]]) -> dict[str, tuple[str, ...]]:  # fmt: skip
    """Per table the units that leave: open ones of which the project builds none in any case."""
    out = {
        df: tuple(sorted(x for x, (_, least) in held.get(df, {}).items() if least <= 0))
        for df in _LEAVES.values()
    }
    return {df: names for df, names in out.items() if names}


def _one_unit_each(n, names, leaves: Mapping[str, tuple[str, ...]]) -> None:
    """A setting names a unit by its name alone, so two of one name cannot be told apart in it."""
    for x in sorted(names):
        there = [df for df, _, _ in _SIZED if x in getattr(n, df).index]
        if len(there) > 1 and not all(x in leaves.get(df, ()) for df in there):
            raise Refused(
                f"The project has {len(there)} units called “{W._clean(x)}”. Give each its own name first."
            )


def _paid(n, held) -> dict[str, tuple[str, ...]]:
    """The held rows that stand there today. The investment case tells what is bought by its price, and by the size an
    open row starts from, which a fixed one no longer says (``baseline.plan_baseline``). So these cost nothing more."""
    from services.results.baseline import _first_period

    first, out = _first_period(n), {}
    units = {df: unit for df, _, unit in _SIZED}
    for df, sizes in held.items():
        for x, (now, least) in sizes.items():
            unit = units[df]
            year = float(getattr(n, df).at[x, "build_year"])
            if now <= 0 or (first is not None and year > first):
                continue
            if least < now * (1 - 1e-9):
                raise Refused(
                    f"“{W._clean(x)}” has {W._plain(now)} {unit} today, but the design counts on only {W._plain(least)} {unit}, "
                    f"its smallest size. Set its smallest size to {W._plain(now)} {unit}, and run the integrated design "
                    "again."
                )
            if least > now * (1 + 1e-9):
                raise Refused(
                    f"“{W._clean(x)}” has {W._plain(now)} {unit} already and has to grow to {W._plain(least)} {unit}. The app cannot write "
                    "that as one unit yet. Enter the two parts as two units, and run the integrated design again."
                )
            out[df] = (*out.get(df, ()), x)
    return out


def _can_be_solved(n, config, plan: Plan) -> None:
    """``Refused`` when the app would not solve the project with the design in it, though it solves it now."""
    from services.validation_service import validate_for_run

    def errors(network, cfg) -> dict:
        found = validate_for_run(network, cfg)
        return {(x.code, x.name): x.message for x in found if x.severity == "error"}

    before = errors(n, config)
    after = errors(built(n, plan), dataclasses.replace(config, **plan.config))
    for (_, name), text in after.items():
        if (_, name) not in before:
            raise Refused(f"The project could not be solved with this design in it: {f'“{W._clean(name)}”: ' if name else ''}{W._sentence(text)} Correct that, and run the integrated design again.")  # fmt: skip


def _told(result, chosen, offered, held, config, project_dir, n, plan: Plan) -> dict:
    """The list the user sees before the click."""
    money = result.currency
    rows, total, by_year, unpriced = [], 0.0, {}, []
    for c, k in chosen:
        table = getattr(offered.network, _TABLES[c.component])
        year = int(table.at[offered.members[c.id][0], "build_year"])
        price = None if c.capex_eur is None else k * c.capex_eur
        total += price or 0.0
        if price is None:
            unpriced.append(W._clean(c.label))
        if c.stage is not None:
            by_year[c.stage] = by_year.get(c.stage, 0.0) + (price or 0.0)
        rows.append(
            {
                "name": W._clean(c.label),
                "units": k,
                "size": f"{W._plain(c.unit_size)} {W._clean(c.unit, 20)}",
                "together": f"{W._plain(k * c.unit_size)} {W._clean(c.unit, 20)}",
                "year": str(year) if year else "",
                "price": "no price"
                if price is None
                else f"{W._money(price, money)}"
                + (" (assumed)" if c.sources["capex_eur"].kind == C.ASSUMED else ""),
            }
        )
    count = sum(k for _, k in chosen)
    units = {df: unit for df, _, unit in _SIZED}
    units_of = {(_TABLES[c.component], c.id): k for c, k in chosen}

    def of_one(df: str, x: str, now: float, least: float) -> str:
        name, unit = W._clean(x), units[df]
        if x in plan.gone.get(df, ()):
            k = units_of.get((df, x), 0)
            if k:
                return f"{name}: {'the unit above takes' if k == 1 else f'the {k} units above take'} its place"  # fmt: skip
            left = f", with its {W._plain(now)} {unit}" if now else ""
            return f"{name} leaves the project{left}: the design has none of it"
        if math.isclose(now, least, abs_tol=1e-9):
            priced = x in plan.paid.get(df, ()) and _priced(n, df, x)
            return f"{name} stays at {W._plain(least)} {unit}" + (
                ". The site has it already, so its price is taken out" if priced else ""
            )
        return f"{name} goes from {W._plain(now)} to {W._plain(least)} {unit}"

    kept = [W._sentence(of_one(df, x, *size)) for df, sizes in held.items() for x, size in sizes.items()]  # fmt: skip
    placed = _in_3d(project_dir, plan)
    lost = f" Only the place of {W._quoted(map(W._clean, placed))} in the 3D view does not come back." if placed else ""  # fmt: skip
    notes = [*([NOTHING_OPEN] if kept else []), UNDO + lost]
    if _has_campus(project_dir) and chosen:
        notes.append(CAMPUS)
    return {
        "headline": _headline(count, total, unpriced, money),
        "adds": W._rows(rows, MOST_ROWS),
        "holds": W._rows(kept, MOST_ROWS),
        "budget": _budget(config, by_year, total, n, money, held, plan, unpriced),
        "notes": notes,
        "reached": _reached(result),
    }


def _price_columns(frame) -> list[str]:
    return [x for x in frame.columns if x in ("overnight_cost", "capital_cost") or x.startswith("inv_")]  # fmt: skip


def _priced(n, df: str, name: str) -> bool:
    frame = getattr(n, df)
    return any((frame.at[name, col] or 0) > 0 for col in _price_columns(frame))


def _in_3d(project_dir, plan: Plan) -> list[str]:
    """The units that leave and have a place or a size in the 3D view."""
    from services import site_service
    from services.site_scene import store as scenes

    folder = pathlib.Path(project_dir)
    try:
        doc = site_service.read_sites(folder)
        shown = [doc, *doc.get("sites", [])]
        for site in scenes.enabled_site_ids(folder):
            scene = scenes.read_scene(folder, site)
            shown += [scene, scene.get("site") or {}]
        keys = {k for x in shown for part in ("asset_footprints", "placements") for k in x.get(part) or {}}  # fmt: skip
    except (
        OSError,
        ValueError,
        RecursionError,
        AttributeError,
        TypeError,
    ):  # it cannot be read, so nothing in it is removed either
        return []
    return [x for c, df in _LEAVES.items() for x in plan.gone.get(df, ()) if f"{c}:{x}" in keys]  # fmt: skip


def _reached(result: C.Result) -> str:
    """The answer of the design, as the result page has it: one that is not decided can be used too."""
    return W._head(W._Told(result))


def _has_campus(project_dir) -> bool:
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR

    return (
        inputs._bytes(pathlib.Path(project_dir), f"{SUBDIR}/{CAMPUS_FILE}") is not None
    )


def _headline(count: int, total: float, unpriced: list[str], money: str) -> str:
    if not count:
        return "The design adds no unit."
    units = f"The design adds {count} {'unit' if count == 1 else 'units'}"
    if not unpriced:
        return f"{units} for {W._money(total, money)}."
    known = f" for {W._money(total, money)}" if total else ""
    rest = f", so {W._money(total, money)} is not the whole sum" if total else ""
    return f"{units}{known}. {W._has(unpriced)} no price yet{rest}."


def _in_any_case(n, config, held, plan: Plan) -> tuple[dict[str, float], list[str]]:
    """What the project builds whatever the design is, and has not got yet: its price by year ("" without periods), and
    the names of what has none. The budget of the optimisation counts it too (``capex_budget``)."""
    from services.asset_schema.access import upfront_parts
    from services.solver.periodized_costs import rates_on

    component = {v: k for k, v in CLASS_ATTR.items()}
    out, unpriced, rates = {}, [], rates_on(n, config)
    for df, sizes in held.items():
        for x, (_, least) in sizes.items():
            if least <= 0 or x in plan.paid.get(df, ()):
                continue
            parts = upfront_parts(n, component[df], x, discount_rate=rates)
            price = sum(p.upfront_per_unit for p in parts or ()) * least
            if not price > 0:
                unpriced.append(W._clean(x))
                continue
            stage, _ = offers._stage(n, getattr(n, df).at[x, "build_year"])
            out[stage or ""] = out.get(stage or "", 0.0) + price
    return out, unpriced


def _budget(config, by_year: Mapping[str, float], total: float, n, money: str, held, plan: Plan, unpriced) -> str:  # fmt: skip
    """The investment budget holds what the optimisation sizes, and these units are bought already: so this says it."""
    limits = {str(k): v for k, v in (config.capex_budget_per_period or {}).items() if v}
    if not limits:
        return ""
    fixed, no_price = _in_any_case(n, config, held, plan)
    if len(limits) == 1 and not n.has_investment_periods:
        by_year = dict.fromkeys(limits, total)
        fixed = dict.fromkeys(limits, sum(fixed.values()))
    by_year = {k: by_year.get(k, 0.0) + fixed.get(k, 0.0) for k in limits}
    over = [
        f"{W._money(by_year[k], money)}{f' in {W._clean(k)}' if n.has_investment_periods else ''} "
        f"(budget {W._money(v, money)})"
        for k, v in limits.items()
        if by_year[k] > v
    ]
    if over:
        part = sum(fixed.get(k, 0.0) for k, v in limits.items() if by_year[k] > v)
        more = f" That includes {W._money(part, money)} for what the project builds in any case." if part else ""  # fmt: skip
        return f"The design costs more than the project's budget: {W._and(over)}.{more}"  # fmt: skip
    names = list(dict.fromkeys([*unpriced, *no_price]))
    return f"{W._has(names)} no price yet, so it is not known whether the design keeps to the project's budget." if names else ""  # fmt: skip


# ── putting it in ────────────────────────────────────────────────────────────


def built(network, plan: Plan):
    """A copy of ``network`` with the design in it."""
    n = network.copy()
    for component, df in _LEAVES.items():
        for name in plan.gone.get(df, ()):
            n.remove(component, name)
    for df, size, _ in _SIZED:
        frame = getattr(n, df)
        for name, least in plan.held.get(df, {}).items():
            if name not in frame.index:
                continue
            frame.loc[
                name, [size, f"{size}_opt", f"{size}_extendable"]
            ] = [least, least, False]  # fmt: skip
        for name in plan.paid.get(df, ()):
            for col in _price_columns(frame):  # a battery's price can be in parts
                frame.at[name, col] = math.nan if col.startswith("inv_") else 0.0
        frame[f"{size}_extendable"] = frame[f"{size}_extendable"].astype(bool)
    for component, rows in plan.rows.items():
        df = _TABLES[component]
        for name, row in rows.items():
            n.add(component, name, **row)
            by_time = getattr(n, f"{df}_t")
            for attr, values in plan.series[df][name].items():
                by_time[attr][name] = values
        found = plan.params.get(component)
        if found:
            n.meta.setdefault("asset_params", {}).setdefault(component, {}).update(copy.deepcopy(dict(found)))  # fmt: skip
    return n


def _state_of(ctx, exact: bool = True) -> tuple | None:
    """The open project as a design depends on it. None: it cannot be read."""
    from services.provenance_graph import runs

    net = runs.input_fingerprint(ctx, exact=exact)
    own = inputs._of_context(ctx)
    return None if net is None or None in own.values() else (net, own)


def _files_of(project_dir) -> dict[str, str | None]:
    """Every file that a plan reads, by its digest."""
    from services.adequacy.island_config import SIDECAR_NAME

    folder = pathlib.Path(project_dir)
    out = dict(inputs.files(folder))
    for name, text in {SIDECAR_NAME: _ISLAND, **_document_names()}.items():
        data = _read(folder, name, text)
        out[name] = inputs.ABSENT if data is None else hashlib.sha256(data).hexdigest()
    return out


def _planned(ctx, project_dir, now: Callable[[], store.Now]) -> tuple[Plan, Any, dict]:
    """The plan for the open project, and the project and the files it was made from."""
    from services.network_read import ctx_read

    config = ctx.solver_state.get("solver_config")
    before, files = _state_of(ctx), _files_of(project_dir)
    design = store.read(project_dir, now())
    plan = ctx_read(ctx, lambda n: of(n, config, project_dir, design))
    return plan, before, files


def listed(ctx, project_dir, now: Callable[[], store.Now]) -> dict:
    """The list before the click, or why there is none."""
    try:
        plan, _, _ = _planned(ctx, project_dir, now)
    except Refused as exc:
        return {"ready": False, "reason": str(exc)}
    return {"ready": True, "reason": None, **plan.told}


def put(ctx, project_dir, now: Callable[[], store.Now], seen: str, idle: Callable[[], None]) -> dict:  # fmt: skip
    """Put the design into the open project ``ctx``, the one of this request. ``seen`` is that of the list the user
    agreed to; ``idle`` raises while a run works on the project. All of it goes in, or nothing changes."""
    from services import change_log_service, undo_service
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService

    from services.integrated_design import taken

    plan, before, files = _planned(ctx, project_dir, now)
    if plan.told["seen"] != seen:
        raise Refused(_CHANGED)
    # A run that starts later waits for this lock, and reads the project with the design in it.
    with PyPSAService.get_lock():
        idle()
        if before is None or _state_of(ctx) != before:
            raise Refused(_CHANGED)
        old = _fields(ctx.solver_state["solver_config"])
        note_id = (
            uuid.uuid4().hex
        )  # the in-memory step, the stored one and the project's note
        token = push_undo_snapshot(
            taken={
                "new": plan.names,
                "gone": sorted(plan.leaves),
                "id": note_id,
                "config": {k: copy.deepcopy(old[k]) for k in plan.config},
                "island": _island_bytes(project_dir),
            }
        )
        if token is None:
            raise Refused(
                "The app could not keep the state for an undo, so nothing was changed. Try again."
            )
        plan.note.update(id=note_id, units=list(plan.names), left=sorted(plan.leaves), settings=sorted(plan.config))  # fmt: skip
        try:
            _exchange(ctx, project_dir, plan, files)
        except BaseException:
            undo_service.discard(token)
            raise
        kept = taken.write(ctx, project_dir, token, plan.note["stored_at"])
    for name in plan.names:
        change_log_service.log("add", "Network", name, f"Added '{name}' from the integrated design")  # fmt: skip
    return {"taken": True, "units": plan.names, "stored_undo": kept}


def _exchange(ctx, project_dir, plan: Plan, files: Mapping[str, str | None]) -> None:
    """The network, the settings and the file of ``plan``; as they were when one of them fails."""
    from services import network_crud
    from services.pypsa_service import PyPSAService
    from services.user_timeseries import _user_ts_lock

    network, config = ctx.network, ctx.solver_state["solver_config"]
    with _user_ts_lock:
        series = [(x, dict(x)) for x in (ctx.user_ts, ctx.user_ts_meta)]
    n = built(network, plan)
    with _island_lock(project_dir):
        if _files_of(project_dir) != files:
            raise Refused(_CHANGED)
        island = _island_bytes(project_dir)
        if plan.island is not None:
            _write_island(project_dir, json.dumps(plan.island, indent=2).encode())
        try:
            ctx.network = n
            with PyPSAService.get_solver_state_lock():
                ctx.solver_state["solver_config"] = dataclasses.replace(config, **plan.config)  # fmt: skip
            n.meta[NOTE] = {
                **plan.note,
                "at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
            }
            with _user_ts_lock:
                _copy_uploads(ctx, plan)
            for component, df in _LEAVES.items():
                for name in plan.gone.get(df, ()):
                    network_crud.purge_component_side_data(n, component, df, name)
            n.meta[NOTE]["inputs"] = _inputs_of(ctx, project_dir)
        except BaseException:
            ctx.network = network
            with PyPSAService.get_solver_state_lock():
                ctx.solver_state["solver_config"] = config
            with _user_ts_lock:
                for now, was in series:
                    now.clear()
                    now.update(was)
            if plan.island is not None:
                _write_island(project_dir, island)
            raise


def _copy_uploads(ctx, plan: Plan) -> None:
    """Each new unit has the uploaded series of its source, and where it is from. The network holds only the part inside
    today's time span."""
    for store_ in (ctx.user_ts, ctx.user_ts_meta):
        for (df, attr, x), value in list(store_.items()):
            for name, source in plan.copies.get(df, {}).items():
                if source == x:
                    store_[(df, attr, name)] = copy.deepcopy(value)


def _island_bytes(project_dir) -> bytes | None:
    from services.adequacy.island_config import SIDECAR_NAME

    return inputs._bytes(pathlib.Path(project_dir), SIDECAR_NAME)


def _island_lock(project_dir):
    from services import campus_electrical_service as ce
    from services.adequacy.island_config import SIDECAR_NAME

    return ce._lock(pathlib.Path(project_dir) / SIDECAR_NAME)


def _write_island(project_dir, data: bytes) -> None:
    """The settings for running without the grid, under ``_island_lock``. The study made with the old ones goes. Unlike an
    edit on the campus page (``campus_electrical_service._write_island``) this leaves the campus file alone: that lists
    the units of the last solve, so the new ones are not in it before it is drafted again (``CAMPUS``)."""
    from services import campus_electrical_service as ce
    from services.adequacy.island_config import SIDECAR_NAME
    from services.atomic_io import atomic_write_text

    path = pathlib.Path(project_dir) / SIDECAR_NAME
    atomic_write_text(path, data.decode())
    (path.parent / ce.SUBDIR / ce.ISLAND_STUDY_FILE).unlink(missing_ok=True)


class Undoing:
    """The settings of an undone take. What goes back is checked first, and then the file is written, since only these
    can fail: then nothing is undone yet (``Refused``, ``OSError``). What the user changed since stays, but for what was
    about the new units alone (``notes``)."""

    def __init__(self, ctx, taken: Mapping[str, Any]):
        self.project_dir, self.taken = ctx.storage_dir, taken
        self.new, self.gone = frozenset(taken["new"]), frozenset(taken["gone"])
        self.lost: list[str] = []
        config = ctx.solver_state.get("solver_config")
        if config is not None:
            _check_settings(self._config_back(config, self.lost), config)
        with _island_lock(self.project_dir):
            self.replaced = self._file_back()

    def _config_back(self, config, lost: list[str]) -> dict[str, Any]:
        """Every setting that changes: one that named no unit before can name a new one by now."""
        now, before = _fields(config), self.taken["config"]
        back = {k: put_back(v, before.get(k), self.new, self.gone, lost) for k, v in now.items()}  # fmt: skip
        return {k: v for k, v in back.items() if v != now[k]}

    @property
    def notes(self) -> list[str]:
        """What went with the new units, in words."""
        names = list(dict.fromkeys(W._clean(x) for x in self.lost if x != _BRIDGES))
        out = [f"Undo also removed {W._quoted(names)} from the settings, because {'it was' if len(names) == 1 else 'they were'} only about units of the design."] if names else []  # fmt: skip
        if _BRIDGES in self.lost:
            out.append("The list of batteries that carry the load until the generators run named units of the design alone. It is gone, so every battery counts again.")  # fmt: skip
        return out

    def _file_back(self) -> bytes | None:
        now, stored = _island_bytes(self.project_dir), self.taken["island"]
        if now is None:
            return None
        before, there = json.loads(stored or b"{}"), json.loads(now)
        back = put_back(there, before, self.new, self.gone, self.lost)
        if back == there:
            return None
        if back != before:
            _check_island(back, there)
        _write_island(self.project_dir, stored if back == before else json.dumps(back, indent=2).encode())  # fmt: skip
        return now

    def rollback(self) -> None:
        if self.replaced is not None:
            with _island_lock(self.project_dir):
                _write_island(self.project_dir, self.replaced)

    def finish(self, ctx) -> None:
        """After the network is back."""
        from services.pypsa_service import PyPSAService

        with PyPSAService.get_solver_state_lock():
            config = ctx.solver_state.get("solver_config")
            if config is None:
                return
            ctx.solver_state["solver_config"] = dataclasses.replace(
                config, **self._config_back(config, [])
            )


def _check_settings(back: Mapping[str, Any], config) -> None:
    """``Refused`` when the settings page could not save what goes back. Settings that it could not save before either do
    not hold up an undo."""
    from fastapi import HTTPException
    from pydantic import ValidationError

    from models.finance import FinanceInputs
    from models.schemas import SolverConfigSchema

    def fault(values: Mapping[str, Any]) -> str | None:
        try:
            SolverConfigSchema.model_validate(dict(values))
            if values.get("finance"):
                FinanceInputs.model_validate(values["finance"])
        except ValidationError as exc:
            path = tuple(map(str, exc.errors()[0]["loc"]))
            entry, at = "", values
            for k in exc.errors()[0]["loc"]:  # down to the entry that does not hold
                try:
                    at = at[k]
                except (KeyError, IndexError, TypeError):
                    continue
                entry = _name_of(at) or entry
            return _place(_SETTINGS, path, entry)
        except HTTPException as exc:  # some fields refuse with their own answer
            said = exc.detail if isinstance(exc.detail, Mapping) else {}
            return f"{_SETTINGS} ({str(said.get('code') or 'one of them').replace('_', ' ')})"
        return None

    at = fault(back)
    if at is not None and fault({k: getattr(config, k) for k in back}) is None:
        raise Refused(
            f"{W._capital(at)}: this would not hold without the units of the design. Change it there first. Nothing was "
            "undone."
        )


def _check_island(back: dict, there: dict) -> None:
    """The same for the settings for running without the grid."""
    from services.adequacy.island_config import ContractError, validate

    def fault(values: dict) -> str | None:
        try:
            validate(copy.deepcopy(values))
        except ContractError as exc:
            return W._sentence(exc)
        return None

    says = fault(back)
    if says is not None and fault(there) is None:
        raise Refused(
            f"The settings for running without the grid do not hold without the units of the design: {says} Change them "
            "there first. Nothing was undone."
        )


# ── afterwards ───────────────────────────────────────────────────────────────


def _inputs_of(ctx, project_dir) -> str | None:
    """The inputs of the open project that a design depends on. The note is not in them: it would be about itself."""
    state = _state_of(ctx, exact=False)
    return None if state is None else fingerprint([*state, inputs.files(project_dir)])


def note_of(ctx, project_dir, design: store.Design) -> str | None:
    """Since when the project holds exactly the stored ``design``. None when it does not, or nobody knows."""
    if ctx is None or design.result is None:
        return None
    note = (getattr(ctx.network, "meta", None) or {}).get(NOTE)
    if not isinstance(note, Mapping) or note.get("stored_at") != design.stored_at:
        return None
    if note.get("inputs") is None or note["inputs"] != _inputs_of(ctx, project_dir):
        return None
    at = note.get("at")
    return at if isinstance(at, str) else None
