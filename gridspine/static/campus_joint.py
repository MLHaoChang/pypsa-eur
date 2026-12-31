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
hour of the set fails again. Then the least-cost choice, itself judged at
every hour, stands. So the purchase returned holds at every hour, and is the
cheapest found for the hours in the set only.
"""

import dataclasses
import math
import time

import pandas as pd

from gridspine.ingest.campus import build_campus
from gridspine.static import parallel
from gridspine.static.campus_bays import worst_currents
from gridspine.static.campus_flow import SizingCriteria, size_transformers
from gridspine.static.campus_invest import (
    COST_TOL,
    NOT_JUDGED,
    CableAssumptions,
    HourRun,
    ParallelRules,
    _compliance,
    _dispatch_table,
    _failures,
    _hour_context,
    _investment,
    _pcc_table,
    _study_hour,
    leave_open,
    operator_limits,
    ranked_annual,
    reactive_scope,
    select_assets,
    study_from,
    study_open_limits,
    unsolved_hours,
    with_measures,
)
from gridspine.static.campus_milp import (
    GAP_ASIDE,
    HISTORY_COLUMNS,
    SET_ASIDE,
    select_assets_milp,
)
from gridspine.static.campus_taps import tap_table
from gridspine.static.every_hour import HOURS_RULE, judge_hours

#: The checks a purchase can fail, as the page names them.
CHECK_WORDS = {
    "transformer_loading": "transformer loading",
    "cable_loading": "cable loading",
    "cable_rule": "the size of a chosen cable",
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
    """One round's purchase, judged at every hour."""

    needs: list
    added: dict
    spec: dict
    study: object
    compliance: pd.DataFrame
    fails: list
    joint: bool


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
        needs = [*needs, *(n for n in state.needs if n.kind == NOT_JUDGED)]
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
    fails = _failures(
        study,
        compliance,
        needs,
        req,
        criteria,
        state.not_judged,
        state.lib_by_id,
        state.cables,
    )
    return _Candidate(needs, added, spec, study, compliance, fails, best is not None)


def _worst_hours(cand: _Candidate) -> list:
    """
    The worst hour of each failing check: ``[((period, hour), check)]``.
    Switchgear, and a cable that only its fault level fails, have none: the
    fault levels are of a period, not of an hour.
    """
    study, out = cand.study, []

    def peak(table, column):
        r = table.loc[table[column].astype(float).idxmax()]
        return int(r["period"]), int(r["hour"])

    for key, check, _, extra in cand.fails:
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
        elif check == "cable_rule" and extra:
            rows = study.line[study.line["cable"] == key.split(" ", 1)[1]]
            out.append((peak(rows, "i_ka"), check))
        elif check == "pcc_reactive":
            q = study.q.assign(size=study.q["q_final_mvar"].abs())
            out.append((peak(q, "size"), check))
        elif check == "campus_voltage":
            r = cand.compliance.set_index("check").loc[check]
            out.append(((int(r["worst_period"]), int(r["worst_hour"])), check))
    return out


#: Why a search that ended by itself does not confirm its cost: it counted fewer bays than every hour needs.
UNSEARCHED = (
    "a feeder's largest current lies outside the hours the search used, so the switchgear bays cost more "
    "than the search counted, and a cheaper purchase may exist"
)


def _bay_hours(full: dict, chosen: list) -> list:
    """
    The hours of a feeder's largest current, where the least-cost board has
    more bays for it over every hour than over ``chosen`` (``campus_bays``).
    The search prices the bays of its own hours, so it must have these.
    """
    state, campus = full["state"], full["spec"]["campus"]
    flows = state.study.flows
    here = worst_currents({h: flows[h] for h in chosen})
    per_hour, out = {}, []
    for need in state.needs:
        if need.kind != "switchgear" or need.choice is None:
            continue
        bus = need.target["bus"]
        ((_, lid, _),) = need.choice.items
        entry = state.lib_by_id[lid]
        every = state.bays.per_feeder(campus, bus, entry, state.study.currents)
        some = state.bays.per_feeder(campus, bus, entry, here)
        for feeder in (f for f in every if every[f] > some[f]):
            if not per_hour:
                per_hour.update((h, worst_currents({h: flows[h]})) for h in flows)
            out.append(max(per_hour, key=lambda h: per_hour[h].get((bus, feeder), 0.0)))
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
    """Per need, the least-cost choice over every hour against the purchase returned."""

    def side(choices, inv):
        inv = inv[inv["action"] != "renew"]  # plan C14: not ranked
        costs = inv.groupby("need")["annualised_eur_per_a"].sum()
        labels = {
            n.key: n.choice.label
            if n.choice is not None and n.pos >= 0
            else "as described"
            for n in choices
            if n.kind != NOT_JUDGED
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
    not_judged=None,
    cables: CableAssumptions = CableAssumptions(),
) -> dict:
    """
    The joint choice from the hours ``start``, holding at every hour of
    ``hours`` (module docstring). Both are ``[(period, hour)]``.

    Returns ``campus_milp.select_assets_milp``'s shapes for the purchase that
    stands, every table over every hour. ``milp_history`` has the round and the
    number of hours it chose for; ``summary`` adds ``hours``,
    ``hours_in_set``, ``rounds``, ``seconds``, ``limit_rounds``,
    ``limit_seconds`` and ``plant_from`` (``joint`` or ``least_cost``).
    ``stop`` is that of the last round's loop, or ``limit``, ``cancelled`` or
    ``not_held``. A stop before the least-cost choice is there raises
    ``parallel.Stopped``; a later one returns the least-cost choice.
    """

    def table(some):
        return pd.DataFrame(some, columns=["period", "hour"])

    common = dict(
        pcc_switchgear=pcc_switchgear,
        parallel=parallel_rules,
        pcc_tap_control=pcc_tap_control,
        period_years=period_years,
        not_judged=not_judged,
        cables=cables,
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
    chosen += [h for h in dict.fromkeys(_bay_hours(full, chosen)) if h not in chosen]

    t0 = time.monotonic()

    def cancelled():
        return run.should_stop is not None and run.should_stop()

    def ends():
        return cancelled() or time.monotonic() - t0 > limit.seconds

    capped = dataclasses.replace(run, should_stop=ends)
    history, why, stop, held, rounds, in_set = [], "", "", None, 0, len(chosen)
    searched = None  # the last round's own cost, with the bays of its hours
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
            searched = out["summary"].get("milp_cost")
            if stop == "cancelled":
                stop = "cancelled" if cancelled() else "limit"
                break
            cand = _recheck(
                out, c8, hours, state.rows_of, req, criteria, pcc_tap_control, capped
            )
        except parallel.Stopped:
            stop = "cancelled" if cancelled() else "limit"
            break
        if not cand.fails:
            held = cand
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
    keep, aside, gap_aside, mine = full, math.inf, math.inf, None
    if held is not None:
        inv, costs, horizon = _investment(
            held.needs,
            held.added,
            held.spec,
            held.study,
            library,
            state.lib_by_id,
            state.periods,
            state.bays,
            criteria,
            cables,
            *state.horizon,
        )
        mine = ranked_annual(inv)
        left_open = study_open_limits(held.study, req, state.profile)
        aside = min(
            out.get("set_aside_cost", math.inf),
            mine if operator_limits(left_open) else math.inf,
        )
        unjudged = len(left_open) > len(operator_limits(left_open))
        gap_aside = min(
            out.get("gap_aside_cost", math.inf), mine if unjudged else math.inf
        )
        if state.stands_against(frozenset(left_open), mine, cost):
            why = (
                SET_ASIDE
                if aside < cost - COST_TOL
                else "no purchase that holds at every hour is cheaper than the least-cost choice "
                f"(EUR {cost:,.0f} per year)"
            )
            held = None
        else:
            keep = {
                "investment": inv.drop(columns=["lifetime_a"]),
                "cost": costs,
                "compliance": with_measures(state.as_is, held.compliance),
                "dispatch": _dispatch_table(held.study),
                "spec": held.spec,
                "history": full["history"],
                "unresolved": [
                    {"need": n.key, "reason": n.unresolved}
                    for n in held.needs
                    if n.kind == NOT_JUDGED
                ],
                "pcc": _pcc_table(held.study),
                "short_circuit": held.study.short_circuit,
                "taps": held.study.taps,
                "scope": {
                    **full["scope"],
                    "horizon": horizon,
                    **reactive_scope(held.study, req, state.profile),
                },
            }
            keep = leave_open(keep, left_open)
    needs = state.needs if held is None else held.needs
    stands = cost if held is None else mine
    set_aside = aside < stands - COST_TOL
    gap_set_aside = (
        gap_aside < stands - COST_TOL
    )  # cheaper, but a cable of it was not judged
    if gap_set_aside and held is None:
        why = GAP_ASIDE
    # a feeder's largest current may lie outside the search's hours: its bays then cost more at every hour
    # than the search counted, and a purchase between the two costs was never looked for
    unsearched = searched is not None and searched < stands - COST_TOL
    # said only where that is the cause: the search's own purchase costs more at every hour than it counted
    undercounted = (
        unsearched
        and stop in ("converged", "delta_floor")
        and mine is not None
        and searched < mine - COST_TOL
    )
    if undercounted and held is None:
        why = f"{why}; {UNSEARCHED}"
    not_confirmed = [
        text
        for text, applies in (
            (SET_ASIDE, set_aside),
            (GAP_ASIDE, gap_set_aside and held is not None),
            (UNSEARCHED, undercounted and held is not None),
        )
        if applies
    ]
    columns = [*HISTORY_COLUMNS, "round", "hours"]
    summary = {
        "method": "milp",
        "hours_rule": HOURS_RULE,
        "fallback": held is None,
        "reason": why if held is None else GAP_ASIDE if gap_set_aside else "",
        "stop": stop,
        # only a search that found nothing better, for a purchase with no open need, confirms the cost; else it
        # stays preliminary. A cheaper purchase set aside for a limit the search does not know is something better.
        "finished": stop in ("converged", "delta_floor")
        and not keep["unresolved"]
        and not set_aside
        and not gap_set_aside
        and not unsearched,
        **({"set_aside": "; ".join(not_confirmed)} if not_confirmed else {}),
        "c8_cost": cost,
        "milp_cost": stands,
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
