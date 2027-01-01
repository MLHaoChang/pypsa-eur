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
from dataclasses import fields

import numpy as np

from services.adequacy import assumed_ranges as ranges
from services.adequacy import joint_ends, range_text
from services.adequacy.joint_ends import PLANTS
from services.adequacy.occurrence import RANGE_SOURCE
from services.adequacy.start_failures import REPAIR_COL, CaseHours, repair_of
from services.adequacy.start_range import in_bad_case
from services.adequacy.lole_verdict import (
    CASE_MISSING,
    span,
    stages_at_both_ends,
    undecided_stages,
)

#: Kinds of units turned alone at most; each costs two certificates. Past it no unit is named.
MAX_TURNED = 12

#: The most draws of a case, as many as a study without assumed data makes (``enough_draws.MAX_LOOP_DRAWS``). A case
#: stops as soon as its goal is decided; with sets that may fail to start together the good one often needs more than
#: 64,000, and while it is open no unit can be named as the one that decides.
CASE_DRAWS = 256_000

#: The same for one plan of a search (``loop_limit``), which judges many plans. Never more than a case's.
LOOP_DRAWS = 64_000

#: The same for a case that only says which unit decides: the bad case misses the goal and the good one reaches it, so
#: the verdict is open whatever it finds. A machine that decides shows in few draws, as a goal missed or reached by far;
#: with too few of them the text says less, never something else.
SIDE_DRAWS = 4_000

#: The same once a period misses the goal: the case is settled. Its other periods may stay "not decided" where only many
#: more draws would tell.
MISS_DRAWS = 4_000

COMPONENTS = ("generators", "links", "storage_units", "stores")

#: What an undecided case says about its own cause, taken from the case that is not decided.
_OWN_REASONS = (
    "rare_outages",
    "rare_outages_held",
    "undecided_by_start",
    "feeder_bound",
    "undecided",
)
_REASONS = (
    *_OWN_REASONS,
    "goal",
    "limit_draws",
    "stopped",
    "resolution_floor_h",
    "undecided_by_battery",
    "store_order",
)

_CASE_MISSING_TEXT = (
    f"Reliability goal not decided: {CASE_MISSING}. Run the study again to the end."
)


#: What of a certificate the ends decide, whichever case's hours it shows.
_JUDGED = (
    "verdict",
    "confident",
    "assumed_ranges",
    "stages",
    "worst_stage",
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
        if component == PLANTS:
            continue  # not a network field: ``joint_ends`` sets it on the fleet
        df = getattr(out, component)
        machine_mw = ranges.machine_mw_of(df.loc[name])
        never = end is None or end.out <= 0.0
        for col, value in (
            ("outage_rate_value", 0.0 if never else end.out),
            ("outage_rate_basis", "FOR"),
            ("mttr_hours", 1.0 if never else end.hours_to_repair),
            # What a typed rate would lose: that the asset is a park.
            (ranges.MACHINE_COL, float("nan") if machine_mw is None else machine_mw),
            *(
                [
                    (
                        REPAIR_COL,
                        CaseHours(
                            0.0
                            if never
                            else repair_of(
                                df.loc[name], end.hours_to_repair, RANGE_SOURCE
                            )
                        ),
                    )
                ]
                if component == "generators"
                else []
            ),
        ):
            if col not in df.columns:
                df[col] = (
                    None if col in ("outage_rate_basis", REPAIR_COL) else float("nan")
                )
            elif col == REPAIR_COL:
                df[col] = df[col].astype(object)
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
    "size_source",
    "size_assumed",
}


def _shape(x) -> tuple:
    """What a simulation reads of a unit or store but its outages: size, energy, efficiencies, output over time."""

    def plain(v):
        if isinstance(v, np.ndarray):
            return v.tobytes()
        return tuple(map(plain, v)) if isinstance(v, tuple) else v

    return tuple(
        plain(getattr(x, f.name)) for f in fields(x) if f.name not in _NOT_SHAPE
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


def site_ranges(n, frozen) -> tuple[dict, dict]:
    """``(units, alike)`` of everything the simulation of the site ``frozen`` draws on a range; read under the network's
    lock. ``with_plants`` adds the plants of several units."""
    drawn = _drawn(frozen)
    units = {k: v for k, v in ranged_units(n).items() if k[1] in drawn}
    key = _alike(n, units, joint_ends.sides(frozen))
    return units, {u: key(u) for u in units}


def fleet_ranges(n, inputs) -> tuple[dict, dict]:
    """The same for one fleet alone, without the grid behind it and without feeders."""
    names = {str(u.name).removeprefix("link:") for u in inputs.units}
    names |= {str(s.name) for s in inputs.storage}
    units = {k: v for k, v in ranged_units(n).items() if k[1] in names}
    key = _alike(n, units, [inputs])
    return units, {u: key(u) for u in units}


def with_plants(units: dict, alike: dict, frozen) -> tuple[dict, dict]:
    """``site_ranges`` with the plants of several units, each alike to nothing. It needs no network and can take a while
    for large plants, so call it without the lock."""
    plants = joint_ends.ranged_plants(joint_ends.sides(frozen))
    return units | plants, alike | {p: p for p in plants}


def _widened(shown: dict, found: dict) -> dict:
    """``shown`` with its ranges widened to those over every case."""
    out = dict(shown)
    for key in ("lole_ci", "eue_ci"):
        both = [x[key] for x in (shown, found) if x.get(key)]
        if both:
            out[key] = both[0] if len(both) == 1 else span(*both)
    return out


def _hours_of(judged: dict | None, shown: dict | None) -> dict | None:
    """``judged`` with the hours of each period taken from ``shown``: the ends decide, the average is shown."""
    rows = {s["period"]: s for s in (shown or {}).get("stages") or ()}
    if not judged or not judged.get("stages") or not rows:
        return judged

    def at(s):
        mine = rows[s["period"]]
        cis = s["lole_ci_h_per_year"], mine["lole_ci_h_per_year"]
        return {
            **s,
            "lole_h_per_year": mine["lole_h_per_year"],
            "lole_ci_h_per_year": span(*cis),
        }

    return {
        **judged,
        "stages": [at(s) for s in judged["stages"]],
        "worst_stage": at(judged["worst_stage"]),
    }


def check(
    bad: dict,
    run,
    units: dict,
    *,
    alike: dict,
    goal_of,
    frozen,
    stop_event,
    shown: dict | None = None,
):
    """``(metrics, goal, said)`` of the reliability check. ``bad``: its metrics with every unit at the bad end;
    ``run(ends)`` the same at other ends; ``goal_of(metrics)`` the project's goal block, None without a goal.
    ``shown``: the metrics whose hours are shown when they are not the bad end's, those at the average of the joint
    failures of a plant's units (E4-56)."""
    from services.adequacy.rare_outages import _stores, _stores_alike

    inputs = frozen.mc_inputs
    areas = tuple(getattr(frozen.zonal_inputs, "areas", None) or ())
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
        turn_all=getattr(inputs, "stores_differ", False)
        or not _stores_alike(_stores(inputs, areas)),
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
        goal = _open(at_bad, "it depends on assumed failure data")
    if goal:
        goal = {
            **goal,
            **_stages(found, at_bad, at_good, goal, "not_confident"),
        }
    years = float(inputs.nyears) or 1.0
    said = _said(
        found,
        units,
        _figures(
            good["lole_hours"],
            good["lole_ci"],
            years,
            at_good,
            _good_period(at_good, goal),
        ),
        _figures(bad["lole_hours"], bad["lole_ci"], years, at_bad, _period(goal)),
        average=shown
        and _figures(
            shown["lole_hours"],
            shown["lole_ci"],
            years,
            goal_of(shown),
            _period(goal),
        ),
        period=_period(goal),
        good_period=_good_period(at_good, goal),
        verdict={"pass": "pass", "miss": "fail"}.get(goal["verdict"], "inconclusive")
        if goal
        else None,
        shared=bool(inputs.common_cause),
        parks=_machines(joint_ends.sides(frozen)),
        store_order=(at_good or {}).get("store_order"),
        feeders=_cut_off(
            frozen,
            good.get("critical_pocket_lole_hours"),
            good["lole_hours"],
            years,
        )
        if at_good and at_good["verdict"] == "not_confident"
        else None,
    )
    if shown is None:
        return in_bad_case(found.result), goal, said
    return _widened(shown, found.result), _hours_of(goal, goal_of(shown)), said


def _open(goal: dict, why: str) -> dict:
    """``goal`` when ``why`` keeps it from being decided, not its draws."""
    gone = (
        "held_by",
        "held_by_also",
        "held_apart",
        "held_starts",
        "top_starts",
        "store_order",
        "undecided",
        "undecided_by_start",
        "feeder_text",
    )
    return {
        **{k: v for k, v in goal.items() if k not in gone},
        "verdict": "not_confident",
        "confident": False,
        "settle_draws": None,
        "settle_reason": why,
    }


def stopped_short(bad: dict, shown: dict | None, goal_of):
    """``(metrics, goal)`` of the reliability check when a stop kept a case from being ready: the figures of ``bad``,
    the case that was, and no verdict."""
    goal = goal_of(bad)
    metrics = bad if shown is None else _widened(shown, bad)
    if goal is None:
        return {**metrics, "stopped": True}, None
    return metrics, _hours_of(_halted(goal), shown and goal_of(shown))


def _halted(goal: dict) -> dict:
    """``goal`` of the case that was ready, not decided; one that the stop itself left undecided says so already."""
    if goal.get("stopped") and goal["verdict"] == "not_confident":
        return goal
    goal = {**_open(goal, CASE_MISSING), "stopped": True}
    return {
        **goal,
        "undecided": _CASE_MISSING_TEXT,
        **undecided_stages(goal, "not_confident"),
    }


def certify(st, once, fixed_plan) -> None:
    """The certificate at every case (``_certify``); a pass that counts supply without failure data as never failing is
    not decided (ASSUMED-RANGE-1)."""
    _certify(st, once, fixed_plan)
    status, payload, _note = st.sections.get("certification") or (None, None, None)
    if status != "ok" or payload["verdict"] != "pass":
        return
    missing = payload.get("no_failure_data")
    if not missing:
        return
    note = range_text.hold_text(missing["names"])
    payload.update(
        verdict="inconclusive",
        confident=False,
        no_failure_data={**missing, "text": note, "holds": True},
    )
    if payload.get("goal"):
        payload["goal"] = _open(payload["goal"], "some supply has no failure data")
    payload.update(undecided_stages(payload, "inconclusive"))
    if "assumed_ranges" in payload:
        payload["assumed_ranges"] = _undecided(payload["assumed_ranges"])
    st.certified = False
    st.sections["certification"] = ("ok", payload, note)
    st.mark("mc_certify", "run", solves_charged=0, note="verdict inconclusive")


def _keep_ready(st, payload: dict, note) -> None:
    """The certificate of a study that was stopped between its cases: the bad case's figures, and no verdict."""
    payload = dict(payload)
    if payload["verdict"] is None:
        note = f"{note}; {CASE_MISSING}"
    elif not (payload.get("stopped") and payload["verdict"] == "inconclusive"):
        for key in _OWN_REASONS:
            payload.pop(key, None)
        note = _CASE_MISSING_TEXT
        payload.update(
            verdict="inconclusive", confident=False, feeder_bound=None, undecided=note
        )
        payload.pop("undecided_by_battery", None)
        if payload.get("goal"):
            payload["goal"] = _halted(payload["goal"])
        payload.update(undecided_stages(payload, "inconclusive"))
    payload["stopped"] = True
    st.mc_lole_h = payload["mc_lole_h"]
    st.certified = None if payload["verdict"] is None else False
    st.sections["certification"] = ("ok", payload, note)
    st.aborted = True
    st.mark("mc_certify", "aborted", note=note)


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
        **_open(goal, "some supply has no failure data"),
        **undecided_stages(goal, "not_confident"),
    }
    text = range_text.hold_text(missing["names"])
    return goal, said and _undecided(said), {**missing, "text": text, "holds": True}


def case_limits(first: int, verdicts: list, side: bool = True) -> dict:
    """``draw_plan``'s ``limit`` and ``miss_limit`` for the next case, after those with ``verdicts``: the bad ends', the
    good ends', then the cases that say which unit decides. ``first``: the draws of a first look. ``side``: False for a
    case whose hours are shown."""
    settled = "pass" in verdicts[:2] and {"fail", "miss"} & set(verdicts[:2])
    return {
        "limit": max(SIDE_DRAWS if side and settled else CASE_DRAWS, first),
        "miss_limit": max(MISS_DRAWS, first),
    }


def loop_limit(n, frozen, first: int) -> int | None:
    """The most draws of one plan in a search on the site ``frozen``: a case's where it has assumed failure data, None
    (``MAX_LOOP_DRAWS``) without any. Read under the network's lock."""
    if site_ranges(n, frozen)[0] or any(
        u.joint for side in joint_ends.sides(frozen) for u in side.units
    ):
        return max(min(LOOP_DRAWS, CASE_DRAWS), first)
    return None


def _certify(st, once, fixed_plan) -> None:
    """``once(st)`` when no simulated unit is on a range; else every case, and one section from them all.
    ``fixed_plan(st)`` gives the hub's boundary and its frozen inputs."""
    try:
        _boundary, frozen = fixed_plan(st)
    except Exception:  # noqa: BLE001 — the stage itself reports it
        return once(st)
    hub = (
        frozen.zonal_inputs.hub if frozen.zonal_inputs is not None else frozen.mc_inputs
    )
    areas = tuple(getattr(frozen.zonal_inputs, "areas", None) or ())
    units, alike = with_plants(*site_ranges(st.network, frozen), frozen)
    if not units:
        return once(st)

    from services.adequacy.rare_outages import _stores, _stores_alike

    halted: list = []
    ready: list = []

    def run(ends, side=True) -> dict:
        case = copy.copy(st)
        case.sections = {}
        most = case_limits(st.mc_draws, [p["verdict"] for p, _note in ready], side)
        case.mc_most_draws, case.mc_miss_limit = most["limit"], most["miss_limit"]
        case.network, case.fixed_plan = network_at(st.network, ends), None
        if any(c == PLANTS for c, _name in ends):
            boundary, plan = fixed_plan(case)
            case.fixed_plan = (boundary, joint_ends.frozen_with(plan, ends))
        once(case)
        status, payload, note = case.sections["certification"]
        if status != "ok":
            halted.append((case, status, payload, note))
            raise _NoFigure
        ready.append((payload, note))
        return {**payload, "_note": note}

    turns = iter(range(2 * MAX_TURNED))
    try:
        found = ranges.bracket(
            run,
            # The feeders first: what hangs on one of them often decides, and the search may end early.
            {k: units[k][0] for k in sorted(units, key=lambda k: k[0] != "links")},
            judge=lambda payload: payload["verdict"] or "none",
            # Everything this simulation lets fail is supply, a feeder or a store.
            failing_helps=dict.fromkeys(units, False),
            alike=alike.__getitem__,
            turn_all=getattr(hub, "stores_differ", False)
            or not _stores_alike(_stores(hub, areas)),
            time_left=lambda: next(turns, None) is not None,
        )
        # The hours shown are those at the average of a plant's joint failures; the ends decide.
        shown = None
        if any(c == PLANTS for c, _name in units):
            shown = run(
                {
                    k: r.bad or r.good
                    for k, (r, _key) in units.items()
                    if k[0] != PLANTS
                },
                side=False,
            )
    except _NoFigure:
        case, *section = halted[-1]
        if case.aborted and ready:
            return _keep_ready(st, *ready[0])
        st.aborted = case.aborted
        st.sections["certification"] = tuple(section)
        return None

    payload, good = in_bad_case(found.result), found.good
    verdict = found.verdict if payload["verdict"] is not None else None
    note = payload.pop("_note")
    case = payload
    by_battery = payload.pop("undecided_by_battery", None)
    if verdict == "inconclusive":
        payload.pop("store_order", None)
    if verdict == "inconclusive" and found.cause == "draws":
        case = payload if payload["verdict"] == "inconclusive" else good
        if case is payload and by_battery:
            payload["undecided_by_battery"] = True
        payload.update({k: case[k] for k in _REASONS if k in case})
        note = note if case is payload else good["_note"]
    elif verdict == "inconclusive":
        for key in _OWN_REASONS:
            payload.pop(key, None)
        payload["feeder_bound"] = None
        if payload.get("goal"):
            payload["goal"] = _open(
                payload["goal"], "it depends on assumed failure data"
            )
        note = None
    years = payload["horizon_years"]
    at_bad = dict(payload)
    judged = {"verdict": verdict, "worst_stage": case.get("worst_stage")}
    judged.update(_stages(found, at_bad, good, judged, "inconclusive"))
    payload.update({k: judged[k] for k in ("stages", "worst_stage") if k in judged})
    good_period = _good_period(good, judged)
    payload.update(
        verdict=verdict,
        confident=payload["confident"]
        if verdict == "pass"
        else (None if verdict is None else False),
        assumed_ranges=_said(
            found,
            units,
            _figures(
                good["lole_h_per_horizon"], good["lole_ci"], years, good, good_period
            ),
            _figures(
                payload["lole_h_per_horizon"],
                found.bad_ci or payload["lole_ci"],
                years,
                at_bad,
                _period(judged),
            ),
            average=shown
            and _figures(
                shown["lole_h_per_horizon"],
                shown["lole_ci"],
                years,
                shown,
                _period(judged),
            ),
            period=_period(judged),
            good_period=good_period,
            verdict=verdict,
            # The certificate counts no stored common-cause group; an import's own event is not one of machines.
            shared=False,
            parks=_machines(joint_ends.sides(frozen)),
            store_order=good.get("store_order"),
            feeders=_cut_off(
                frozen,
                good.get("critical_pocket_lole_h_per_year"),
                good["lole_h_per_horizon"] / years,
                1.0,
            )
            if good["verdict"] == "inconclusive"
            else None,
        ),
    )
    if shown is not None:
        decided = {k: payload[k] for k in (*_JUDGED, *_REASONS) if k in payload}
        hours = {k: v for k, v in shown.items() if k not in ("_note", *_REASONS)}
        payload = _hours_of({**_widened(hours, payload), **decided}, shown)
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


class _NoFigure(Exception):
    """A case gave no figures; its own section says why."""


def _stages(found: ranges.Bracket, bad, good, judged: dict, undecided: str) -> dict:
    """The stages of ``judged``, the plan's verdict over all runs (E4-11)."""
    return stages_at_both_ends(
        bad,
        good,
        judged["verdict"],
        undecided=undecided,
        ends_settle=found.proven and found.cause != "no_bad_end",
    )


def _period(judged: dict | None) -> str | None:
    """The period a staged plan's verdict comes from."""
    return ((judged or {}).get("worst_stage") or {}).get("period")


def _good_period(good, judged: dict | None) -> str | None:
    """The period the good case's hours are for: ``judged``'s own, or the good case's worst where both cases miss
    the goal in different periods, so that a missed goal never shows hours that reach it."""
    period = _period(judged)
    rows = {s["period"]: s["verdict"] for s in (good or {}).get("stages") or ()}
    missed = ("fail", "miss")
    if judged and judged["verdict"] in missed and rows.get(period) not in missed:
        return _period(good)
    return period


def _figures(lole: float, ci, years: float, case=None, period=None) -> dict:
    """The shortfall of one case; of a staged plan, that in ``period``."""
    for s in (case or {}).get("stages") or ():
        if s["period"] == period:
            return {k: s[k] for k in ("lole_h_per_year", "lole_ci_h_per_year")}
    return {
        "lole_h_per_year": lole / years,
        "lole_ci_h_per_year": [None if x is None else x / years for x in ci],
    }


def _cut_off(
    frozen, hours: float | None, all_hours: float, years: float
) -> dict | None:
    """The feeders whose outages alone cut critical loads off, the hours a year of that, worked out exactly, and
    all the hours a year of that case (``of_h_per_year``)."""
    names = {
        str(f)
        for p in frozen.critical_pockets or ()
        if not (p.bound or p.sampled)
        for f in p.feeders
    }
    if not names or not hours:
        return None
    return {
        "names": sorted(names),
        "h_per_year": hours / years,
        "of_h_per_year": all_hours / years,
    }


def _said(
    found: ranges.Bracket,
    units: dict,
    good: dict,
    bad: dict,
    *,
    verdict,
    shared: bool,
    average: dict | None = None,
    period=None,
    good_period=None,
    parks: dict | None = None,
    store_order: str | None = None,
    feeders: dict | None = None,
) -> dict:
    """What a result says of its assumed ranges, beside the verdict. ``store_order``: how a miss used unlike stores.
    ``feeders``: ``_cut_off`` of a good case that is not decided itself."""
    said = {
        "units": [
            _unit(name, comp, r, key)
            | ({"machines": parks[name]} if name in (parks or {}) else {})
            for (comp, name), (r, key) in units.items()
            if comp != PLANTS
        ],
        "plants": [
            {"name": _shown(name), "units": r.units, "good": r.good, "bad": r.bad}
            for (comp, name), (r, _key) in units.items()
            if comp == PLANTS
        ],
        "good_case": good,
        "bad_case": bad,
        **({"average_case": average} if average else {}),
        "cause": found.cause,
        "deciding": [
            [name for c, name in group if c != PLANTS] for group in found.deciding
        ],
        "deciding_plants": [
            _shown(name) for group in found.deciding for c, name in group if c == PLANTS
        ],
        "every_mix": found.proven,
        "settles": found.settles,
        **({"crossed": True} if found.crossed else {}),
        "matter_too": [name for c, name in found.matter_too if c != PLANTS],
        "matter_too_plants": [
            _shown(name) for c, name in found.matter_too if c == PLANTS
        ],
        **({"period": period} if period else {}),
        **({"good_period": good_period} if good_period != period else {}),
        **({"store_order": store_order} if store_order and verdict == "fail" else {}),
        # The hours are the whole plan's, which ``range_text`` says of a staged one.
        **({"feeders": feeders} if feeders and found.cause == "draws" else {}),
    }
    return {
        **said,
        "text": range_text.verdict_text(verdict, said),
        "figure": range_text.figure(verdict, said),
        "notes": range_text.notes(verdict, said, shared=shared),
        **({"stages_note": range_text.stages_note(said)} if period else {}),
    }


def _shown(name: str) -> str:
    return name.removeprefix("link:")


def _unit(name: str, component: str, found: ranges.Range, key: str) -> dict:
    cls = ranges.CLASSES.get(key)

    own = "Your values"
    return {
        "name": name,
        "component": component,
        "class": key,
        "label": cls.label if cls else None,
        "published": bool(cls and cls.published),
        "good": ranges.end_row(found.good, cls.good_source if cls else own),
        "bad": ranges.end_row(found.bad, cls.bad_source if cls else own),
    }
