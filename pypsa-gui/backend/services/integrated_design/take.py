# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
"Use this design": the units of the stored design become the project's own.

``of`` makes the offer of the run again on the unchanged project (``candidates.offer``), so a unit goes in exactly as the
search counted it: one row each, with its size, failure data, price, life and series. ``Plan.told`` is the list the user
sees before the click; its ``seen`` covers everything shown and everything written, and ``put`` runs only for the same one.

What the project could still size is no longer open, for it would be bought twice otherwise: it stays at the size the
project builds in any case, and a unit without one goes, as in the search. The app solves no fixed unit of 0 MW.

A setting that names a unit on offer has the same entry for each unit built from it (``swapped``). A place where the app
does not know what that means is refused by its name, never left out. Undo brings all of it back (``taken_back``).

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
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from harness.guards import fingerprint
from services.integrated_design import candidates as offers
from services.integrated_design import contracts as C
from services.integrated_design import inputs, store
from services.integrated_design import words as W

#: The key of the note in the network's ``meta``: it is saved, copied and undone with the network.
NOTE = "integrated_design_taken"
_TABLES = {"Generator": "generators", "StorageUnit": "storage_units", "Link": "links"}
#: Every table with a size the optimisation could choose, as (table, size, unit).
_SIZED = (
    ("generators", "p_nom", "MW"),
    ("storage_units", "p_nom", "MW"),
    ("links", "p_nom", "MW"),
    ("stores", "e_nom", "MWh"),
    ("lines", "s_nom", "MVA"),
    ("transformers", "s_nom", "MVA"),
)
UNDO = "One undo takes all of it back, until you close the project."
CAMPUS = "The campus study keeps its own list of units. Draft it again to have the new ones in it."
_CHANGED = "The project or its design has changed since this list was made. Look at the new list, and start again."


class Refused(Exception):
    """The design cannot go into the project, for a reason in the user's words."""


@dataclasses.dataclass(frozen=True)
class Plan:
    """What taking the design changes. ``rows``: per component the new rows with their series; ``held``: per table each
    size that is no longer open; ``paid``: those of ``held`` that the site has already; ``gone``: the units that leave; ``config``: the solver settings that change; ``island``: the settings for running
    without the grid, None when they stay; ``told``: the list for the user."""

    rows: Mapping[str, Mapping[str, dict]]
    series: Mapping[str, Mapping[str, Mapping[str, Any]]]
    held: Mapping[str, Mapping[str, float]]
    paid: Mapping[str, tuple[str, ...]]
    gone: tuple[str, ...]
    params: Mapping[str, Mapping[str, dict]]
    config: Mapping[str, Any]
    island: dict | None
    note: Mapping[str, Any]
    told: dict

    @property
    def names(self) -> list[str]:
        return [x for rows in self.rows.values() for x in rows]


# ── settings that name a unit ────────────────────────────────────────────────


def _entry_of_each(path: tuple[str, ...]) -> bool:
    """Whether the mapping at ``path`` has one entry for each unit."""
    if (
        path[-1:] == ("value",)
    ):  # a figure as the template set it, beside the project's own (``finance_assumed``)
        path = path[:-1]
    return bool(path) and (path[-1] == "units" or path[-1].endswith("_by_asset"))


_BRIDGES = "ride_through_storage"
_NAME_LISTS = ("asset_ids", _BRIDGES)


def swapped(value: Any, new: Mapping[str, tuple[str, ...]], gone: frozenset[str], where: str) -> Any:  # fmt: skip
    """A copy of the settings ``value`` in which each unit of ``new`` has what its source has, and a source in ``gone``
    has nothing. ``Refused`` for a place that names a source and is not known; ``where`` names the settings in it."""
    named = {**dict.fromkeys(gone, ()), **new}

    def after(name: str) -> tuple[str, ...]:
        return (*(() if name in gone else (name,)), *named[name])

    def go(x: Any, path: tuple[str, ...]) -> Any:
        if isinstance(x, Mapping):
            out = {}
            for k, v in x.items():
                own = go(v, (*path, str(k)))
                if k not in named:
                    out[k] = own
                    continue
                if not _entry_of_each(path):
                    raise _unknown(k, path, where)
                out.update({name: copy.deepcopy(own) for name in after(k)})
            return out
        if isinstance(x, (list, tuple)):
            out = []
            for v in x:
                own = v.get("asset_id") if isinstance(v, Mapping) else None
                if isinstance(v, str) and v in named:
                    if path[-1:] == () or path[-1] not in _NAME_LISTS:
                        raise _unknown(v, path, where)
                    out += after(v)
                elif own in named:
                    go({k: y for k, y in v.items() if k != "asset_id"}, path)
                    out += [copy.deepcopy(dict(v)) | {"asset_id": name} for name in after(own)]  # fmt: skip
                else:
                    out.append(go(v, path))
            return type(x)(out)
        if hasattr(x, "model_dump"):
            raw = x.model_dump()
            done = go(raw, path)
            return x if done == raw else type(x).model_validate(done)
        if isinstance(x, str) and x in named:
            raise _unknown(x, path, where)
        return copy.deepcopy(x)

    return go(value, ())


def _unknown(name: str, path: tuple[str, ...], where: str) -> Refused:
    at = W._clean(" / ".join(path), 100)
    return Refused(
        f"{W._capital(where)} name {W._clean(name)}{f' at “{at}”' if at else ''}, and the app does not know yet what that "
        "means for the new units. Nothing was changed."
    )


def put_back(now: Any, before: Any, new: frozenset[str], gone: frozenset[str]) -> Any:
    """``now`` without anything about the units ``new``, and with what ``before`` had for those that were ``gone``. What
    else was changed since stays."""
    if hasattr(now, "model_dump"):
        was = before.model_dump() if hasattr(before, "model_dump") else before
        return type(now).model_validate(put_back(now.model_dump(), was, new, gone))
    if isinstance(now, Mapping):
        was = before if isinstance(before, Mapping) else {}
        out = {k: put_back(v, was.get(k), new, gone) for k, v in now.items() if k not in new}  # fmt: skip
        back = {k: copy.deepcopy(v) for k, v in was.items() if (k in gone or k == _BRIDGES) and k not in out}  # fmt: skip
        if not back:
            return out
        out |= back
        return {k: out[k] for k in (*(k for k in was if k in out), *(k for k in out if k not in was))}  # fmt: skip
    if isinstance(now, (list, tuple)):
        was = before if isinstance(before, (list, tuple)) else ()
        by_id = {v["id"]: v for v in was if isinstance(v, Mapping) and isinstance(v.get("id"), str)}  # fmt: skip
        out = [
            put_back(v, by_id.get(v.get("id")) if isinstance(v, Mapping) else None, new, gone)
            for v in now
            if _named_by(v) not in new
        ]  # fmt: skip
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


def _documents(project_dir) -> Iterator[tuple[str, Any]]:
    """The other files that a run reads, by the words for them. What cannot be parsed names no unit the app could follow,
    and is refused by the run itself."""
    from services.adequacy import ram_inputs

    for name, text in (
        (ram_inputs.CC_FILE, "the common causes of failures"),
        (ram_inputs.MW_FILE, "the maintenance windows"),
    ):
        data = inputs._bytes(pathlib.Path(project_dir), name)
        if data is None:
            continue
        try:
            yield text, json.loads(data)
        except ValueError as exc:
            raise Refused(
                f"{W._capital(text)} cannot be read. Nothing was changed."
            ) from exc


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
            "The design starts from sizes that the app cannot write into the project yet."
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
    params: dict[str, dict] = {}
    new: dict[str, tuple[str, ...]] = {}
    for c, k in chosen:
        df, source = _TABLES[c.component], _source_of(c.id, c.component, n)
        names = offered.members[c.id][:k]
        taken = [x for x in names if x in getattr(n, df).index]
        if taken:
            raise Refused(
                f"The project already has a unit called {W._and(map(W._clean, taken))}."
            )
        table, by_time = getattr(offered.network, df), getattr(offered.network, f"{df}_t")  # fmt: skip
        known = (n.meta.get("asset_params") or {}).get(c.component) or {}
        for name in names:
            rows.setdefault(c.component, {})[name] = table.loc[name].to_dict()
            series.setdefault(df, {})[name] = {
                attr: frame[name].copy()
                for attr, frame in by_time.items()
                if name in frame.columns
            }
            if source in known:
                params.setdefault(c.component, {})[name] = copy.deepcopy(known[source])
        new[source] = (*new.get(source, ()), *names)

    held = _held(n)
    gone = _gone(held)
    settings = _fields(config)
    for text, document in _documents(project_dir):
        swapped(document, new, gone, text)
    after = swapped(settings, new, gone, "the project's settings")
    island_after = None if island is None else _island_with(island, new, gone)
    plan = Plan(
        rows=rows,
        series=series,
        held={
            df: {x: size for x, (_, size) in sizes.items()}
            for df, sizes in held.items()
        },
        paid=_paid(n, held),
        gone=tuple(sorted(gone)),
        params=params,
        config={k: v for k, v in after.items() if v != settings[k]},
        island=island_after if island_after != island else None,
        note={"stored_at": design.stored_at},
        told={},
    )
    _can_be_solved(n, config, plan)
    told = _told(result, chosen, offered, held, config, project_dir, n)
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
        "config": _json(plan.config),
        "island": plan.island,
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
    data = _island_bytes(project_dir)
    return None if data is None else json.loads(data)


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
            f"The settings for running without the grid do not hold for the new units: {W._sentence(exc)}"
        ) from exc
    return out


def _gone(held: Mapping[str, Mapping[str, tuple[float, float]]]) -> frozenset[str]:
    """The units that leave: open ones of which the project builds none in any case."""
    return frozenset(
        x
        for df in ("generators", "storage_units")
        for x, (_, least) in held.get(df, {}).items()
        if least <= 0
    )


def _paid(n, held) -> dict[str, tuple[str, ...]]:
    """The held rows that stand there today. The investment case tells what is bought by its price, and by the size an
    open row starts from, which a fixed one no longer says (``baseline.plan_baseline``). So these cost nothing more."""
    from services.results.baseline import _first_period

    first, out = _first_period(n), {}
    for df, sizes in held.items():
        for x, (now, least) in sizes.items():
            year = float(getattr(n, df).at[x, "build_year"])
            if least <= 0 or now <= 0 or (first is not None and year > first):
                continue
            if least > now * (1 + 1e-9):
                raise Refused(
                    f"{W._clean(x)} has {W._plain(now)} already and has to grow to {W._plain(least)}. The app cannot write "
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
            raise Refused(f"The project could not be solved with this design in it: {W._clean(name)}: {W._sentence(text)}")  # fmt: skip


def _told(result, chosen, offered, held, config, project_dir, n) -> dict:
    """The list the user sees before the click."""
    money = result.currency
    rows, total, by_year = [], 0.0, {}
    for c, k in chosen:
        table = getattr(offered.network, _TABLES[c.component])
        year = int(table.at[offered.members[c.id][0], "build_year"])
        price = None if c.capex_eur is None else k * c.capex_eur
        total += price or 0.0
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
    units = {df: unit for df, _, unit in _SIZED}
    leave = _gone(held)

    def of_one(df: str, x: str, now: float, least: float) -> str:
        name, unit = W._clean(x), units[df]
        if x in leave:
            return f"{name} leaves the project" + (f", with its {W._plain(now)} {unit}" if now else "")  # fmt: skip
        if math.isclose(now, least, abs_tol=1e-9):
            return f"{name} stays at {W._plain(least)} {unit}"
        return f"{name} goes from {W._plain(now)} to {W._plain(least)} {unit}"

    kept = [W._sentence(of_one(df, x, *of)) for df, sizes in held.items() for x, of in sizes.items()]  # fmt: skip
    notes = [UNDO]
    if _has_campus(project_dir) and chosen:
        notes.append(CAMPUS)
    return {
        "headline": f"The design adds {sum(k for _, k in chosen)} units for {W._money(total, money)}."
        if chosen
        else "The design adds no unit.",
        "adds": W._rows(rows),
        "holds": W._rows(kept),
        "budget": _budget(config, by_year, total, n, money),
        "notes": notes,
        "reached": _reached(result),
    }


def _reached(result: C.Result) -> str:
    """The answer of the design, as the result page has it: one that is not decided can be used too."""
    return W._head(W._Told(result))


def _has_campus(project_dir) -> bool:
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR

    return (
        inputs._bytes(pathlib.Path(project_dir), f"{SUBDIR}/{CAMPUS_FILE}") is not None
    )


def _budget(config, by_year: Mapping[str, float], total: float, n, money: str) -> str:
    """The investment budget holds what the optimisation sizes, and these units are bought already: so this says it."""
    limits = {str(k): v for k, v in (config.capex_budget_per_period or {}).items() if v}
    if len(limits) == 1 and not n.has_investment_periods:
        by_year = dict.fromkeys(limits, total)
    over = [
        f"{W._money(by_year[k], money)}{f' in {W._clean(k)}' if n.has_investment_periods else ''} "
        f"(budget {W._money(v, money)})"
        for k, v in limits.items()
        if by_year.get(k, 0.0) > v
    ]
    return (
        f"The design costs more than the project's budget: {W._and(over)}."
        if over
        else ""
    )


# ── putting it in ────────────────────────────────────────────────────────────


def built(network, plan: Plan):
    """A copy of ``network`` with the design in it."""
    n = network.copy()
    for component, df in _TABLES.items():
        for name in [x for x in plan.gone if x in plan.held.get(df, {})]:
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
            for col in frame.columns:
                if col in ("overnight_cost", "capital_cost"):
                    frame.at[name, col] = 0.0
                elif col.startswith("inv_"):  # a battery's price in parts
                    frame.at[name, col] = math.nan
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
    """What a plan is made from in the open project. None: it cannot be read."""
    from services.provenance_graph import runs

    net = runs.input_fingerprint(ctx, exact=exact)
    own = inputs._of_context(ctx)
    return None if net is None or None in own.values() else (net, own)


def _planned(ctx, project_dir, now: Callable[[], store.Now]) -> tuple[Plan, Any]:
    """The plan for the open project, and the state it was made from."""
    from services.network_read import ctx_read

    config = ctx.solver_state.get("solver_config")
    before = _state_of(ctx)
    design = store.read(project_dir, now())
    plan = ctx_read(ctx, lambda n: of(n, config, project_dir, design))
    return plan, before


def listed(ctx, project_dir, now: Callable[[], store.Now]) -> dict:
    """The list before the click, or why there is none."""
    try:
        plan, _ = _planned(ctx, project_dir, now)
    except Refused as exc:
        return {"ready": False, "reason": str(exc)}
    return {"ready": True, "reason": None, **plan.told}


def put(ctx, project_dir, now: Callable[[], store.Now], seen: str) -> dict:
    """Put the design into the open project ``ctx``, the one of this request. ``seen`` is that of the list the user
    agreed to. All of it or nothing: what can fail comes before the network is exchanged."""
    from services import change_log_service, network_crud, undo_service
    from services.network_undo import push_undo_snapshot
    from services.pypsa_service import PyPSAService

    plan, before = _planned(ctx, project_dir, now)
    if plan.told["seen"] != seen:
        raise Refused(_CHANGED)
    with PyPSAService.get_lock():
        if before is None or _state_of(ctx) != before:
            raise Refused(_CHANGED)
        old = _fields(ctx.solver_state["solver_config"])
        token = push_undo_snapshot(
            taken={
                "new": plan.names,
                "gone": plan.gone,
                "config": {k: copy.deepcopy(old[k]) for k in plan.config},
                "island": _island_bytes(project_dir),
            }
        )
        if token is None:
            raise Refused(
                "The app could not keep the state for an undo, so nothing was changed. Try again."
            )
        try:
            n = built(ctx.network, plan)
            config = dataclasses.replace(ctx.solver_state["solver_config"], **plan.config)  # fmt: skip
            if plan.island is not None:
                _write_island(project_dir, json.dumps(plan.island, indent=2))
        except BaseException:
            undo_service.discard(token)
            raise
        ctx.network = n
        for component, df in _TABLES.items():
            for name in [x for x in plan.gone if x in plan.held.get(df, {})]:
                network_crud.purge_component_side_data(n, component, df, name)
        with PyPSAService.get_solver_state_lock():
            ctx.solver_state["solver_config"] = config
        n.meta[NOTE] = {
            **plan.note,
            "at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
            "inputs": _inputs_of(ctx, project_dir),
        }
    for name in plan.names:
        change_log_service.log("add", "Network", name, f"Added '{name}' from the integrated design")  # fmt: skip
    return {"taken": True, "units": plan.names}


def _island_bytes(project_dir) -> bytes | None:
    from services.adequacy.island_config import SIDECAR_NAME

    return inputs._bytes(pathlib.Path(project_dir), SIDECAR_NAME)


def _write_island(project_dir, text: str) -> None:
    """The settings for running without the grid. The study made with the old ones goes, as after every edit of them
    (``campus_electrical_service._write_island``)."""
    from services import campus_electrical_service as ce
    from services.adequacy.island_config import SIDECAR_NAME
    from services.atomic_io import atomic_write_text

    path = pathlib.Path(project_dir) / SIDECAR_NAME
    with ce._lock(path):
        atomic_write_text(path, text)
        (path.parent / ce.SUBDIR / ce.ISLAND_STUDY_FILE).unlink(missing_ok=True)


def taken_back(ctx, project_dir, taken: Mapping[str, Any]) -> None:
    """The settings of an undone take, after its network is back. What the user changed since stays."""
    from services.pypsa_service import PyPSAService

    new, gone = frozenset(taken["new"]), frozenset(taken["gone"])
    with PyPSAService.get_solver_state_lock():
        config = ctx.solver_state.get("solver_config")
        if config is not None:
            ctx.solver_state["solver_config"] = dataclasses.replace(
                config,
                **{
                    k: put_back(getattr(config, k), before, new, gone)
                    for k, before in taken["config"].items()
                },
            )
    now, stored = _island_settings(project_dir), taken["island"]
    if now is None or stored is None:
        return
    before = json.loads(stored)
    back = put_back(now, before, new, gone)
    if back != now:
        _write_island(project_dir, stored.decode() if back == before else json.dumps(back, indent=2))  # fmt: skip


# ── afterwards ───────────────────────────────────────────────────────────────


def _inputs_of(ctx, project_dir) -> str | None:
    """The inputs of the open project that a design depends on. The note is not in them: it would be about itself."""
    from services.adequacy.island_config import SIDECAR_NAME

    state, island = _state_of(ctx, exact=False), _island_bytes(project_dir)
    text = island and hashlib.sha256(island).hexdigest()
    return None if state is None else fingerprint([*state, {SIDECAR_NAME: text}])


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
