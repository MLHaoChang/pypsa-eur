# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The simulations that judge a plan with units on an assumed range (ASSUMED-RANGE-1): once at all bad ends, once at all
good ends, and once for each unit's turn (``assumed_ranges.bracket``).

``certify``: the reference-design study's ``mc_certify`` stage. Every case is the whole stage on its own copy of the
solved plan, so feeders, common causes and rare outages are read at that case's values. ``check``: the reliability
check on its own fleet. Without a unit on a range both run once, exactly as before.
"""

from __future__ import annotations

import copy
from dataclasses import fields, replace

import numpy as np

from services.adequacy import assumed_ranges as ranges
from services.adequacy import feeder_pairs, gas_line, range_text

#: Kinds of units turned alone at most; each costs two certificates. Past it no unit is named.
MAX_TURNED = 12

COMPONENTS = ("generators", "links", "storage_units", "stores")

#: What an undecided case says about its own cause, taken from the case that is not decided.
_REASONS = (
    "rare_outages",
    "rare_outages_held",
    "feeder_bound",
    "below_floor",
    "min_draws",
    "resolution_floor_h",
)


def ranged_units(n) -> dict[tuple[str, str], tuple[ranges.Range, str]]:
    """``{(component, name): (range, class key)}`` of the units that take their outage data from a range."""
    from services.adequacy.occurrence import (
        FLAG_COL,
        flag_is_set,
        resolve_outage_params,
    )

    out = {}
    for component in COMPONENTS:
        df = getattr(n, component, None)
        if df is None or df.empty or ranges.CLASS_COL not in df.columns:
            continue
        params = resolve_outage_params(n, component)
        for name in params.index[params["source"] == ranges.SOURCE]:
            # Its output over time already holds its outages, so no engine gives it a rate.
            if FLAG_COL in df.columns and flag_is_set(df.at[name, FLAG_COL]):
                continue
            found = params.at[name, "range"]
            if found is not None:
                key = str(df.at[name, ranges.CLASS_COL]).strip()
                out[component, str(name)] = (found, key)
    return out


def network_at(n, ends: dict[tuple[str, str], ranges.End | None]):
    """A copy of ``n`` whose units in ``ends`` have that end typed in as their outage rate and repair time."""
    out = n.copy()
    for (component, name), end in ends.items():
        if (component, name) == gas_line.UNIT:
            gas_line.type_in(out, end)
            continue
        df = getattr(out, component)
        machine_mw = ranges.machine_mw_of(df.loc[name])
        never = end is None or end.out <= 0.0
        for col, value in (
            ("outage_rate_value", 0.0 if never else end.out),
            ("outage_rate_basis", "FOR"),
            ("mttr_hours", 1.0 if never else end.hours_to_repair),
            # What a typed rate would lose: that the asset is a park.
            (ranges.MACHINE_COL, float("nan") if machine_mw is None else machine_mw),
        ):
            if col not in df.columns:
                df[col] = None if col == "outage_rate_basis" else float("nan")
            df.at[name, col] = value
    return out


def _drawn(frozen) -> set[str]:
    """The names the certificate's simulation reads: units, stores, import Links and feeders."""
    names: set[str] = set()
    inputs = [frozen.mc_inputs]
    areas = tuple(getattr(frozen.zonal_inputs, "areas", None) or ())
    inputs += [a.grid for a in areas]
    for side in inputs:
        if side is not None:
            names |= {str(u.name).removeprefix("link:") for u in side.units}
            names |= {str(s.name) for s in side.storage}
    for p in (*frozen.mc_pockets, *frozen.critical_pockets):
        names |= {str(f[0] if isinstance(f, tuple) else f) for f in p.feeders}
    return names


#: What tells two units of a fleet apart without changing what the simulation makes of them.
_NOT_SHAPE = {
    "name",
    "q",
    "mttr_hours",
    "basis",
    "source",
    "library_citation",
}


def _shape(x) -> tuple:
    """What a simulation reads of a unit or store but its outages: size, energy, efficiencies, output over time."""
    return tuple(
        v.tobytes() if isinstance(v, np.ndarray) else v
        for f in fields(x)
        if f.name not in _NOT_SHAPE
        for v in [getattr(x, f.name)]
    )


def _alike(n, units, sides):
    """``assumed_ranges.bracket``'s key: units of one range and place that the simulation cannot tell apart answer the
    same turn. ``sides``: the fleets it draws; what is in none of them (a feeder) is alike to nothing."""
    shapes = {}
    for k, side in enumerate(sides):
        for u in side.units:
            name = str(u.name)
            of = "links" if name.startswith("link:") else "generators"
            shapes[of, name.removeprefix("link:")] = (k, _shape(u))
        for s in side.storage:
            shapes["storage", str(s.name)] = (k, _shape(s))

    def key(unit):
        component, name = unit
        of = "storage" if component in ("storage_units", "stores") else component
        if (of, name) not in shapes:
            return unit
        df = getattr(n, component)
        buses = tuple(
            str(df.at[name, c]) for c in ("bus", "bus0", "bus1") if c in df.columns
        )
        return component, units[unit], shapes[of, name], buses

    return {u: key(u) for u in units}.__getitem__


def _machines(sides) -> dict[str, int]:
    """``{name: machines}`` of the parks in ``sides``."""
    return {
        str(u.name): u.machines for side in sides for u in side.units if u.machines > 1
    }


def fleet_ranges(n, inputs) -> tuple[dict, dict]:
    """``(units, alike)`` of the units and stores of ``inputs`` that are on a range; read under the network's lock."""
    names = {str(u.name).removeprefix("link:") for u in inputs.units}
    names |= {str(s.name) for s in inputs.storage}
    units = {k: v for k, v in ranged_units(n).items() if k[1] in names}
    units |= gas_line.ranged(inputs)
    key = _alike(n, units, [inputs])
    return units, {u: key(u) for u in units}


def fleet_at(inputs, ends: dict[tuple[str, str], ranges.End | None]):
    """``inputs`` with the units and stores of ``ends`` at those ends. For a fleet before its common causes and
    maintenance windows, which are read from the rate and the repair time."""
    stores = {
        name: e for (c, name), e in ends.items() if c in ("storage_units", "stores")
    }
    if gas_line.UNIT in ends:
        inputs = gas_line.at_end(inputs, ends[gas_line.UNIT])
    units = {
        f"link:{name}" if c == "links" else name: e
        for (c, name), e in ends.items()
        if c in ("generators", "links")
    }

    def share(end) -> float:
        return 0.0 if end is None else end.out

    return replace(
        inputs,
        units=tuple(
            replace(
                u,
                q=share(e),
                mttr_hours=e.hours_to_repair
                if e and e.hours_to_repair
                else u.mttr_hours,
            )
            if (e := units.get(str(u.name), _KEEP)) is not _KEEP
            else u
            for u in inputs.units
        ),
        storage=tuple(
            replace(s, q=share(e))
            if (e := stores.get(str(s.name), _KEEP)) is not _KEEP
            else s
            for s in inputs.storage
        ),
    )


_KEEP = object()


def check(bad: dict, run, units: dict, *, alike: dict, goal_of, inputs, stop_event):
    """``(metrics, goal, said)`` of the reliability check. ``bad``: its metrics with every unit at the bad end;
    ``run(ends)`` the same at other ends; ``goal_of(metrics)`` the project's goal block, None without a goal."""
    from services.adequacy.rare_outages import _stores_alike

    turns = iter(range(2 * MAX_TURNED))
    first = [bad]

    def judge(m):
        goal = goal_of(m)
        said = goal and goal["verdict"]
        return {"pass": ranges.PASS, "miss": ranges.FAIL, None: "none"}.get(
            said, ranges.INCONCLUSIVE
        )

    found = ranges.bracket(
        lambda ends: first.pop() if first else run(ends),
        {k: r for k, (r, _key) in units.items()},
        judge=judge,
        failing_helps=dict.fromkeys(units, False),
        alike=alike.__getitem__,
        turn_all=not _stores_alike(inputs.storage),
        time_left=lambda: not stop_event.is_set() and next(turns, None) is not None,
    )
    good = found.good
    at_bad, at_good = goal_of(bad), goal_of(good)
    if at_bad is None:
        goal = None
    elif found.verdict == ranges.PASS:
        goal = at_bad
    elif found.verdict == ranges.FAIL:
        goal = at_good
    elif found.cause == "draws":
        goal = at_bad if at_bad["verdict"] == "not_confident" else at_good
    else:
        goal = {k: v for k, v in at_bad.items() if k != "held_by"}
        goal.update(
            verdict="not_confident",
            confident=False,
            settle_draws=None,
            settle_reason="it depends on assumed failure data",
        )
    years = float(inputs.nyears) or 1.0
    said = _said(
        found,
        units,
        _figures(good["lole_hours"], good["lole_ci"], years),
        _figures(bad["lole_hours"], bad["lole_ci"], years),
        verdict={"pass": "pass", "miss": "fail"}.get(goal["verdict"], "inconclusive")
        if goal
        else None,
        shared=bool(inputs.common_cause),
        parks=_machines([inputs]),
    )
    return found.result, goal, said


def certify(st, once, fixed_plan) -> None:
    """The certificate at every case (``_certify``); a pass that counts supply without failure data as never failing is
    not decided (ASSUMED-RANGE-1)."""
    _certify(st, once, fixed_plan)
    status, payload, _note = st.sections.get("certification") or (None, None, None)
    if status != "ok":
        return
    stated = feeder_pairs.stated_apart(
        st.network, payload.get("critical_feeders") or []
    )
    if stated:
        notes = (payload.get("critical_feeder_note"), stated)
        payload["critical_feeder_note"] = " ".join(x for x in notes if x)
    if payload["verdict"] != "pass":
        return
    missing = payload.get("no_failure_data")
    if missing:
        why = {**missing, "text": range_text.hold_text(missing["names"]), "holds": True}
    else:
        why = _only_with_gas(st, once, fixed_plan, payload)
        if not why and not st.aborted:
            why = _only_apart(st, once, fixed_plan, payload)
    if not why:
        return
    note = why["text"]
    payload.update(verdict="inconclusive", confident=False, no_failure_data=why)
    if "assumed_ranges" in payload:
        payload["assumed_ranges"] = _undecided(payload["assumed_ranges"])
    st.certified = False
    st.sections["certification"] = ("ok", payload, note)
    st.mark("mc_certify", "run", solves_charged=0, note="verdict inconclusive")


def _only_with_gas(st, once, fixed_plan, payload) -> dict | None:
    """Why the reached goal of ``payload`` is not decided: the plan reaches it only while the gas flows, and the supplier
    may cut the gas or nobody has said. The same stage on the plan without those machines, at the same ends."""
    boundary, frozen = fixed_plan(st)
    side = boundary["hub_buses"]
    doubt = gas_line.in_doubt(st.network, _hub(frozen), side)
    if not doubt:
        return None
    case = copy.copy(st)
    case.sections = {}
    case.network, case.fixed_plan = gas_line.without_gas(st.network, side), None
    once(case)
    st.aborted = case.aborted
    status, dry, _note = case.sections["certification"]
    reached = status == "ok" and dry["verdict"] == "pass"
    payload["not_counted"] = gas_line.answered(
        payload.get("not_counted") or [], reached
    )
    if reached:
        return None
    years = payload["horizon_years"]
    return gas_line.held(
        doubt,
        payload["lole_h_per_horizon"] / years,
        dry["lole_h_per_horizon"] / years if status == "ok" else None,
    )


def _only_apart(st, once, fixed_plan, payload) -> dict | None:
    """Why the reached goal of ``payload`` is not decided: feeders of the same loads may fail together
    (``feeder_pairs``). Judged without the gas the supplier may cut, so that both together are covered."""
    doubt = feeder_pairs.in_doubt(st.network, payload.get("critical_feeders") or [])
    if not doubt:
        return None
    boundary, _frozen = fixed_plan(st)
    firm = gas_line.without_gas(st.network, boundary["hub_buses"])
    years = payload["horizon_years"]
    network = feeder_pairs.as_one(firm, doubt)
    if network is None:
        return feeder_pairs.held(doubt, payload["lole_h_per_horizon"] / years, None)
    case = copy.copy(st)
    case.sections = {}
    case.network, case.fixed_plan = network, None
    once(case)
    st.aborted = case.aborted
    status, one, _note = case.sections["certification"]
    if status == "ok" and one["verdict"] == "pass":
        return None
    return feeder_pairs.held(
        doubt,
        payload["lole_h_per_horizon"] / years,
        one["lole_h_per_horizon"] / years if status == "ok" else None,
    )


def check_without_gas(
    goal, said, missing, doubt: dict, run, left_out: list[str], lole_h: float
):
    """``(goal, said, missing, notes)`` of the reliability check by the same rule. ``run()`` gives ``(hours a year, goal)`` of
    the fleet without the machines ``doubt`` names, ``lole_h`` the hours a year with them."""
    if not doubt or not goal or goal["verdict"] != "pass":
        return goal, said, missing, left_out
    dry, judged = run()
    reached = judged["verdict"] == "pass"
    left_out = gas_line.answered(left_out, reached)
    if reached:
        return goal, said, missing, left_out
    why = gas_line.held(doubt, lole_h, dry)
    goal = {
        **goal,
        "verdict": "not_confident",
        "confident": False,
        "settle_draws": None,
        "settle_reason": "the goal is reached only while the gas flows",
    }
    return goal, said and _undecided(said), why, left_out


def _undecided(said: dict) -> dict:
    """``said`` of a pass that missing failure data holds back: both cases, and no verdict of its own."""
    return {
        **said,
        "text": None,
        "figure": range_text.figure(None, said),
        "notes": range_text.notes(None, said, shared=False),
    }


def hold_check(goal: dict | None, said: dict | None, missing: dict | None):
    """``(goal, said, missing)`` of the reliability check, by the same rule."""
    if not missing or not goal or goal["verdict"] != "pass":
        return goal, said, missing
    goal = {
        **goal,
        "verdict": "not_confident",
        "confident": False,
        "settle_draws": None,
        "settle_reason": "some supply has no failure data",
    }
    text = range_text.hold_text(missing["names"])
    return goal, said and _undecided(said), {**missing, "text": text, "holds": True}


def hold_feeders(goal: dict | None, said: dict | None, names: list[str]):
    """``(goal, said)`` of the reliability check, whose simulation leaves out the feeders ``names`` of must-stay-on buses: a
    "pass" is not decided, since only the reliability study counts their hours (E4-49)."""
    if not names or not goal or goal["verdict"] != "pass":
        return goal, said
    goal = {
        **goal,
        "verdict": "not_confident",
        "confident": False,
        "settle_draws": None,
        "settle_reason": "the outages of a feeder are not in this figure",
        "feeders_left_out": list(names),
    }
    return goal, said and _undecided(said)


def _certify(st, once, fixed_plan) -> None:
    """``once(st)`` when no simulated unit is on a range; else every case, and one section from them all.
    ``fixed_plan(st)`` gives the hub's boundary and its frozen inputs."""
    units = ranged_units(st.network)
    if units or gas_line.on_gas(st.network):
        try:
            _boundary, frozen = fixed_plan(st)
        except Exception:  # noqa: BLE001 — the stage itself reports it
            units = {}
        else:
            drawn = _drawn(frozen)
            units = {k: v for k, v in units.items() if k[1] in drawn}
            units |= gas_line.ranged(_hub(frozen))
    if not units:
        return once(st)

    from services.adequacy.rare_outages import _stores, _stores_alike

    hub = _hub(frozen)
    areas = tuple(getattr(frozen.zonal_inputs, "areas", None) or ())
    sides = [hub, *(a.grid for a in areas if a.grid is not None)]
    halted: list = []

    def run(ends) -> dict:
        case = copy.copy(st)
        case.sections = {}
        case.network, case.fixed_plan = network_at(st.network, ends), None
        once(case)
        status, payload, note = case.sections["certification"]
        if status != "ok":
            halted.append((case, status, payload, note))
            raise _NoFigure
        return {**payload, "_note": note}

    turns = iter(range(2 * MAX_TURNED))
    try:
        found = ranges.bracket(
            run,
            {k: r for k, (r, _key) in units.items()},
            judge=lambda payload: payload["verdict"] or "none",
            # Everything this simulation lets fail is supply, a feeder or a store.
            failing_helps=dict.fromkeys(units, False),
            alike=_alike(st.network, units, sides),
            turn_all=not _stores_alike(_stores(hub, areas)),
            time_left=lambda: next(turns, None) is not None,
        )
    except _NoFigure:
        case, *section = halted[-1]
        st.aborted = case.aborted
        st.sections["certification"] = tuple(section)
        return None

    payload, good = found.result, found.good
    verdict = found.verdict if payload["verdict"] is not None else None
    note = payload.pop("_note")
    if verdict == "inconclusive" and found.cause == "draws":
        case = payload if payload["verdict"] == "inconclusive" else good
        payload.update({k: case[k] for k in _REASONS if k in case})
        note = note if case is payload else good["_note"]
    elif verdict == "inconclusive":
        for key in _REASONS[:3]:
            payload.pop(key, None)
        payload.update(feeder_bound=None, below_floor=False, min_draws=None)
        note = None
    years = payload["horizon_years"]
    payload.update(
        verdict=verdict,
        confident=payload["confident"]
        if verdict == "pass"
        else (None if verdict is None else False),
        assumed_ranges=_said(
            found,
            units,
            _figures(good["lole_h_per_horizon"], good["lole_ci"], years),
            _figures(
                payload["lole_h_per_horizon"], found.bad_ci or payload["lole_ci"], years
            ),
            verdict=verdict,
            # The certificate counts no stored common-cause group; an import's own event is not one of machines.
            shared=False,
            parks=_machines(sides),
        ),
    )
    st.mc_lole_h = payload["mc_lole_h"]
    st.certified = (verdict == "pass") if verdict is not None else None
    st.sections["certification"] = ("ok", payload, note)
    st.mark(
        "mc_certify",
        "run",
        solves_charged=0,
        note=f"verdict {verdict}" if verdict else note,
    )
    return None


def _hub(frozen):
    """The site's own fleet of the certificate's simulation."""
    zonal = frozen.zonal_inputs
    return frozen.mc_inputs if zonal is None else zonal.hub


class _NoFigure(Exception):
    """A case gave no figures; its own section says why."""


def _figures(lole: float, ci, years: float) -> dict:
    return {
        "lole_h_per_year": lole / years,
        "lole_ci_h_per_year": [x / years for x in ci],
    }


def _said(
    found: ranges.Bracket,
    units: dict,
    good: dict,
    bad: dict,
    *,
    verdict,
    shared: bool,
    parks: dict,
) -> dict:
    """What a result says of its assumed ranges, beside the verdict."""
    said = {
        "units": [
            _unit(name, comp, r, key)
            | ({"machines": parks[name]} if name in parks else {})
            for (comp, name), (r, key) in units.items()
        ],
        "good_case": good,
        "bad_case": bad,
        "cause": found.cause,
        "deciding": [[name for _c, name in group] for group in found.deciding],
        "every_mix": found.proven,
        "settles": found.settles,
        "matter_too": [name for _c, name in found.matter_too],
    }
    return {
        **said,
        "text": range_text.verdict_text(verdict, said),
        "figure": range_text.figure(verdict, said),
        "notes": range_text.notes(verdict, said, shared=shared),
    }


def _unit(name: str, component: str, found: ranges.Range, key: str) -> dict:
    if key == gas_line.KEY:
        return {
            "name": name,
            "component": component,
            "class": key,
            "label": "Gas supply line",
            "published": True,
            "good": ranges.end_row(found.good, gas_line.GOOD_SOURCE),
            "bad": ranges.end_row(found.bad, gas_line.bad_source(found.bad)),
        }
    cls = ranges.CLASSES.get(key)

    own = "Your values"
    return {
        "name": name,
        "component": component,
        "class": key,
        "label": cls.label if cls else None,
        "published": bool(cls and cls.published),
        "good": ranges.end_row(found.good, cls.good_source if cls else own),
        "bad": ranges.end_row(found.bad, cls.bad_source_of(found) if cls else own),
        **({"no_length": True} if cls and cls.no_length(found) else {}),
    }
