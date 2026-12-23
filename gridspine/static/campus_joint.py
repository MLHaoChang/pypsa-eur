# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The joint asset choice held against every hour of a study (E9-01).

The MILP (``campus_milp``) needs seconds per hour and iteration, so it chooses
over a small set of hours. What it chooses is then re-checked by AC load flow
at every hour. The worst failing hour of each check joins the set and the
choice is made again, until the purchase holds at every hour or the search
ends: at ``JointLimit``, at an hour without a load flow solution, or when an
hour of the set fails again. Then the need-by-need choice, itself judged at
every hour, stands. So the purchase returned holds at every hour, and is the
cheapest found for the hours in the set only.

A need the library offers nothing for does not end the search (E8-27). It
keeps what the site has and is named as not met; the purchase holds when no
other check fails, and is not complete. Costs are compared only between
purchases that leave the same needs open.
"""

import dataclasses
import time

import pandas as pd

from gridspine.ingest.campus import build_campus
from gridspine.static import parallel
from gridspine.static.campus_flow import SizingCriteria, size_transformers
from gridspine.static.campus_invest import (
    HourRun,
    ParallelRules,
    _compliance,
    _dispatch_table,
    _failures,
    _hour_context,
    _investment,
    _pcc_table,
    _study_hour,
    left_worse,
    now_met,
    open_misses,
    own_unmet,
    ranked_annual,
    select_assets,
    study_from,
    unsolved_hours,
    with_measures,
)
from gridspine.static.campus_milp import (
    COST_TOL,
    HISTORY_COLUMNS,
    select_assets_milp,
)
from gridspine.static.campus_taps import tap_table
from gridspine.static.every_hour import HOURS_RULE, judge_hours

#: The checks a purchase can fail, as the page names them.
CHECK_WORDS = {
    "transformer_loading": "transformer loading",
    "cable_loading": "cable loading",
    "pcc_reactive": "PCC reactive power",
    "campus_voltage": "a voltage inside the campus",
}


@dataclasses.dataclass(frozen=True)
class JointLimit:
    """How long the joint choice may search: ``rounds`` of choosing and re-checking, and ``seconds`` in all."""

    rounds: int = 5
    seconds: float = 3600.0

    def words(self) -> str:
        n, unit = (
            (self.seconds / 3600, "hour")
            if self.seconds >= 3600
            else (self.seconds / 60, "minute")
        )
        return f"{self.rounds} round{'' if self.rounds == 1 else 's'} or {n:g} {unit}{'' if n == 1 else 's'}"


@dataclasses.dataclass
class _Candidate:
    """One round's purchase, judged at every hour. ``fails`` leaves out the own checks of ``unmet``."""

    needs: list
    added: dict
    spec: dict
    study: object
    compliance: pd.DataFrame
    fails: list
    joint: bool
    unmet: list
    misses: dict = dataclasses.field(default_factory=dict)


def _recheck(
    out, c8, hours, rows_of, req, criteria, pcc_tap_control, run
) -> _Candidate:
    """
    The round's choice at every hour of ``hours``: the joint dispatch at
    the hours it was chosen for, the least-cost dispatch rule at the others
    and for the sizing margin, as in the choice itself.
    """
    prob, best = out.get("chosen") or (None, None)
    state = c8["state"]
    if best is None:
        needs, added, spec, own = state.needs, state.added, c8["spec"], {}
    else:
        needs, spec, added = prob.realise(best.point)
        own = best.study.flows
    campus = build_campus(spec)
    context = (campus, rows_of, req, True, state.profile, pcc_tap_control)
    ran = judge_hours(
        hours,
        _study_hour,
        _hour_context,
        context,
        alike=run.alike,
        n_workers=run.workers,
        should_stop=run.should_stop,
        progress=run.progress,
    )
    tapper = _hour_context(*context)[-1]
    taps, hunted = [], []
    for h in hours:
        if h not in own:
            taps += tapper.rows(h, ran[h][2])
            hunted += [h] if ran[h][3] else []
    if own:
        taps += best.study.taps.to_dict("records")
    study = study_from(
        campus,
        {h: best.study.reactive[h] if h in own else ran[h][0] for h in hours},
        {h: own.get(h, ran[h][1]) for h in hours},
        state.installed,
        req,
        criteria,
        True,
        tap_table(taps).sort_values(
            ["period", "hour"], kind="stable", ignore_index=True
        ),
        tapper,
        hunted,
    )
    study.sizing = size_transformers({h: ran[h][1] for h in hours}, campus, criteria)
    compliance = _compliance(study, req, state.profile, trial=True)
    fails = [
        f
        for f in _failures(study, compliance, needs, req, criteria)
        if f[1] != "switchgear" or f[0].split(" ", 1)[1] not in state.skip_buses
    ]
    needs = now_met(needs, fails, study)
    own = own_unmet(needs, fails)
    return _Candidate(
        needs,
        added,
        spec,
        study,
        compliance,
        [f for f in fails if f[:2] not in own],
        best is not None,
        [{"need": key, "reason": why} for (key, _), why in own.items()],
        open_misses(study, compliance, fails, needs, req, state.lib_by_id),
    )


def _worst_hours(cand: _Candidate) -> list:
    """The worst hour of each failing check: ``[((period, hour), check)]``."""
    study, out = cand.study, []

    def peak(table, column):
        r = table.loc[table[column].astype(float).idxmax()]
        return int(r["period"]), int(r["hour"])

    for key, check, _, _ in cand.fails:
        if check == "transformer_loading":
            need = next(n for n in cand.needs if n.key == key)
            net = study.campus.net
            names = dict(zip(net.bus.index, net.bus["name"].astype(str)))
            pair = (need.target["hv_bus"], need.target["lv_bus"])
            units = {
                str(t.name)
                for t in net.trafo[["name", "hv_bus", "lv_bus"]].itertuples(index=False)
                if (names[int(t.hv_bus)], names[int(t.lv_bus)]) == pair
            }
            rows = study.trafo[study.trafo["trafo"].isin(units)]
            if float(rows["loading_pct"].astype(float).max()) > 100.0 + 1e-9:
                out.append((peak(rows, "loading_pct"), check))
            sized = study.sizing[
                study.sizing["worst_unit"].isin(units)
                & ~study.sizing["adequate"].astype(bool)
            ]
            out += [
                ((int(r.worst_period), int(r.worst_hour)), check)
                for r in sized.itertuples(index=False)
            ]
        elif check == "cable_loading":
            rows = study.line[study.line["cable"] == key.split(" ", 1)[1]]
            out.append((peak(rows, "loading_pct"), check))
        elif check == "pcc_reactive":
            q = study.q.assign(size=study.q["q_final_mvar"].abs())
            out.append((peak(q, "size"), check))
        elif check == "campus_voltage":
            r = cand.compliance.set_index("check").loc[check]
            out.append(((int(r["worst_period"]), int(r["worst_hour"])), check))
    return out


def _joins(cand: _Candidate, chosen: list, before: set) -> tuple:
    """
    ``(hours to add, "")`` after a round that does not hold, or ``([], why
    the search ends)``. ``before`` holds the ``((period, hour), check)`` that
    failed in the round before, and gets this round's.
    """
    lost = [f[2] for f in cand.fails if f[1] == "load_flow"]
    if lost:
        return [], f"the purchase has no load flow solution at every hour: {lost[0]}"
    worst = _worst_hours(cand)
    new = list(dict.fromkeys(h for h, _ in worst if h not in chosen))
    again = [w for w in worst if w[0] in chosen and w in before]
    before.clear()
    before.update(worst)
    if new and not again:
        return new, ""
    if worst:
        (period, hour), check = (again or worst)[0]
        return [], (
            f"{CHECK_WORDS[check]} fails at period {period}, hour {hour}, though the choice was made for that hour, "
            "so another round would not help"
        )
    return [], cand.fails[0][2]


def _comparison(c8, needs, investment) -> pd.DataFrame:
    """Per need, the need-by-need choice over every hour against the purchase returned."""

    def side(choices, inv):
        inv = inv[inv["action"] != "renew"]  # plan C14: not ranked
        costs = inv.groupby("need")["annualised_eur_per_a"].sum()
        labels = {
            n.key: n.choice.label
            if n.choice is not None and n.pos >= 0
            else "as described"
            for n in choices
        }
        return labels, costs

    (a, a_cost), (b, b_cost) = (
        side(c8["state"].needs, c8["investment"]),
        side(needs, investment),
    )
    return pd.DataFrame(
        [
            {
                "need": k,
                "c8_choice": a.get(k, "none"),
                "milp_choice": b.get(k, "none"),
                "c8_annualised_eur_per_a": float(a_cost.get(k, 0.0)),
                "milp_annualised_eur_per_a": float(b_cost.get(k, 0.0)),
            }
            for k in dict.fromkeys([*a, *b])
        ]
    )


#: Goes with the cost of a joint purchase whose search did not end by itself.
STOPPED_EARLY = "stopped early, not proven cheapest"


def select_joint(
    campus_spec,
    hourly,
    hours,
    start,
    library,
    req,
    profile,
    criteria: SizingCriteria = SizingCriteria(),
    pcc_switchgear: bool = True,
    parallel_rules: ParallelRules = ParallelRules(),
    pcc_tap_control: str = "campus",
    period_years=None,
    run: HourRun = HourRun(),
    limit: JointLimit = JointLimit(),
    progress=None,
) -> dict:
    """
    The joint choice from the hours ``start``, holding at every hour of
    ``hours`` (module docstring). Both are ``[(period, hour)]``.

    Returns ``campus_milp.select_assets_milp``'s shapes for the purchase that
    stands, every table over every hour. ``milp_history`` has the round and the
    number of hours it chose for; ``summary`` adds ``hours``,
    ``hours_in_set``, ``rounds``, ``seconds``, ``limit_rounds``,
    ``limit_seconds``, ``plant_from`` (``joint`` or ``least_cost``),
    ``finished`` (the search ended by itself with a purchase that holds),
    ``complete`` (no need is left open), ``unmet``, ``[{need, reason}]``, and
    ``comparable`` (the need-by-need choice passes every other check and leaves
    the same needs open, so the two costs can be set side by side).
    ``reason`` says why the need-by-need choice stands, or ``STOPPED_EARLY``
    for a joint purchase of a search that did not finish.
    ``stop`` is that of the last round's loop, or ``limit``, ``cancelled`` or
    ``not_held``. A stop before the need-by-need choice is there raises
    ``parallel.Stopped``; a later one returns the need-by-need choice.
    """

    def table(some):
        return pd.DataFrame(some, columns=["period", "hour"])

    common = dict(
        pcc_switchgear=pcc_switchgear,
        parallel=parallel_rules,
        pcc_tap_control=pcc_tap_control,
        period_years=period_years,
    )
    args = (library, req, profile, criteria)
    full = select_assets(campus_spec, hourly, table(hours), *args, run=run, **common)
    state = full["state"]
    cost = ranked_annual(full["investment"])
    chosen = list(dict.fromkeys(start))
    for sized in (
        state.study.sizing,
        state.study.compensation,
    ):  # the hours that size the plant
        for p, h in (
            sized[["worst_period", "worst_hour"]].dropna().itertuples(index=False)
        ):
            chosen.append((int(p), int(h)))
    chosen = [h for h in dict.fromkeys(chosen) if h in state.rows_of]

    t0 = time.monotonic()

    def cancelled():
        return run.should_stop is not None and run.should_stop()

    def ends():
        return cancelled() or time.monotonic() - t0 > limit.seconds

    capped = dataclasses.replace(run, should_stop=ends)
    history, why, stop, held, rounds, in_set = [], "", "", None, 0, len(chosen)
    before = set()
    pcc = full["compliance"].set_index("check").loc["pcc_voltage"]
    if pcc["status_with_measures"] == "fail":
        why, stop = (
            f"no purchase changes the voltage at the grid connection: {pcc['detail_with_measures']}",
            "not_held",
        )
    while not why and held is None:
        if rounds == limit.rounds or ends():
            stop = "cancelled" if cancelled() else "limit"
            break
        rounds += 1
        in_set = len(chosen)
        try:
            one = HourRun(should_stop=ends)
            c8 = select_assets(
                campus_spec, hourly, table(chosen), *args, run=one, **common
            )
            told = (
                None
                if progress is None
                else (
                    lambda i, n, s, r=rounds: progress(
                        i, n, {**s, "c8_cost": cost, "round": r, "hours": in_set}
                    )
                )
            )
            out = select_assets_milp(
                campus_spec,
                hourly,
                table(chosen),
                *args,
                c8=c8,
                progress=told,
                should_stop=ends,
                **common,
            )
            history.append(out["milp_history"].assign(round=rounds, hours=in_set))
            stop = out["summary"]["stop"]
            if stop == "cancelled":
                stop = "cancelled" if cancelled() else "limit"
                if stop == "cancelled" or out["chosen"][1] is None:
                    break
            # the limit stops the choice, not the check of what it found
            cand = _recheck(
                out,
                c8,
                hours,
                state.rows_of,
                req,
                criteria,
                pcc_tap_control,
                run if stop == "limit" else capped,
            )
        except parallel.Stopped:
            stop = "cancelled" if cancelled() else "limit"
            break
        if not cand.fails:
            held = cand
            break
        if stop == "limit":
            break
        new, why = _joins(cand, chosen, before)
        chosen += new
        if why:
            stop = "not_held"
    seconds = time.monotonic() - t0
    if stop == "cancelled":
        why = f"cancelled in round {rounds}, before a purchase held at every hour"
    elif stop == "limit":
        why = (
            f"the search limit ({limit.words()}) was reached before a purchase held "
            "at every hour"
        )
    keep = full
    finished = held is not None and stop in ("converged", "delta_floor")
    unmet, comparable = full["unresolved"], state.holds
    if held is not None:
        inv, costs, horizon = _investment(
            held.needs,
            held.added,
            held.spec,
            held.study,
            library,
            state.lib_by_id,
            state.periods,
            *state.horizon,
        )
        mine = ranked_annual(inv)
        open_needs = {u["need"] for u in held.unmet}
        if state.holds and open_needs == state.unmet and mine >= cost - COST_TOL:
            why = f"no purchase that holds at every hour is cheaper than the need-by-need choice ({cost:,.0f} EUR per year)"
            why = why if finished else f"stopped early: up to then {why}"
            held = None
        elif state.holds and len(open_needs) > len(state.unmet):
            why = "the need-by-need choice leaves fewer needs open"
            held = None
        elif state.holds and (worse := left_worse(held.misses, state.misses)):
            why = f"the need-by-need choice comes closer to what {worse} needs, which nothing in the library meets"
            held = None
        else:
            unmet = held.unmet
            comparable = state.holds and open_needs == state.unmet
            keep = {
                "investment": inv.drop(columns=["lifetime_a"]),
                "cost": costs,
                "compliance": with_measures(state.as_is, held.compliance),
                "dispatch": _dispatch_table(held.study),
                "spec": held.spec,
                "history": full["history"],
                "unresolved": unmet,
                "pcc": _pcc_table(held.study),
                "short_circuit": held.study.short_circuit,
                "taps": held.study.taps,
                "scope": {**full["scope"], "horizon": horizon},
            }
    needs = state.needs if held is None else held.needs
    columns = [*HISTORY_COLUMNS, "round", "hours"]
    summary = {
        "method": "milp",
        "hours_rule": HOURS_RULE,
        "fallback": held is None,
        "reason": why if held is None else "" if finished else STOPPED_EARLY,
        "finished": finished,
        "complete": bool(state.feasible) if held is None else not unmet,
        "unmet": unmet,
        "comparable": comparable,
        "stop": stop,
        "c8_cost": cost,
        "milp_cost": cost if held is None else mine,
        "c8_feasible": bool(state.feasible),
        "iterations": sum(int(h["iteration"].max()) for h in history if len(h)),
        "hours_total": len(hours),
        "hours_judged": len(hours) - len(unsolved_hours((held or state).study)),
        "hours_in_set": in_set,
        "rounds": rounds,
        "seconds": round(seconds, 1),
        "limit_rounds": limit.rounds,
        "limit_seconds": limit.seconds,
        "plant_from": "joint" if held is not None and held.joint else "least_cost",
    }
    return {
        **{k: v for k, v in keep.items() if k != "state"},
        "milp_history": pd.concat(history, ignore_index=True)[columns]
        if history
        else pd.DataFrame(columns=columns),
        "comparison": _comparison(full, needs, keep["investment"]),
        "fallback": why if held is None else None,
        "summary": summary,
    }
