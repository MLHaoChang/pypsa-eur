# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The one way a site's outages are simulated and held against a goal (E4-13).

The energy hub study, the Monte Carlo run on the Reliability tab and both sizing loops read the same site
(``eh_stages.read_plan``): its own fleet, the grid behind the import link with that grid's outages, and the feeders of
loads that must stay on. Before, only the study did, and the others called a goal met that the plan misses: a load
whose only feeder is out loses supply whatever the fleet does.
"""

from __future__ import annotations

import dataclasses
import hashlib
import math

import numpy as np

from services.adequacy import critical_feeders as cf
from services.adequacy.joint_ends import sides

#: ``out_of_reach``'s ``error_kind``: feeders take more hours than the goal, they do so in the bad case of their assumed
#: failure data but not in the good one, or it is not known how many they take.
OUT_OF_REACH = "goal_out_of_reach"
GOAL_UNDECIDED = "goal_undecided"
FEEDER_UNKNOWN = "feeder_hours_unknown"


def _hub(frozen):
    """The hub's fleet with the feeders whose outages are drawn (DC COH 28)."""
    from services.adequacy.mc import with_pockets

    return with_pockets(frozen.mc_inputs, tuple(frozen.mc_pockets or ()))


def _areas(frozen) -> tuple:
    return tuple(getattr(frozen.zonal_inputs, "areas", None) or ())


def draw(frozen, goal_h: float | None, *, rows=None, **sampling) -> dict:
    """``enough_draws.draw_plan`` for the site ``frozen`` (``eh_stages.FixedPlanSnapshot``): its result with the feeders
    in it. ``goal_h`` over the horizon. ``rows``: ``critical_feeders``' rows, which get how each was counted; copies,
    if the caller keeps ``frozen``. ``sampling``: ``draw_plan``'s options. Raises ``critical_feeders.PeriodMismatch``,
    ``mc.BatchStopped`` and ``battery_relief.BatteryOrderUnknown``."""
    from services.adequacy import mc, mc_zonal
    from services.adequacy.enough_draws import draw_plan
    from services.adequacy.rare_outages import (
        expected_pocket_outages,
        expected_state_outages,
        lines_of_pockets,
    )

    hub, zonal, areas = _hub(frozen), frozen.zonal_inputs, _areas(frozen)
    pockets = list(frozen.critical_pockets or [])

    def simulate(fleet, sides, *, stop_event, **kw):
        if zonal is None:
            return mc.mc_adequacy(fleet, stop_event=stop_event, **kw)
        site = dataclasses.replace(zonal, hub=fleet, areas=sides)
        return mc_zonal.zonal_mc_adequacy(site, stop_event=stop_event, **kw)

    def missed(res, rows=()):
        """DC COH 29b: a sampled feeder whose draws held no outage, or few, carries its closed-form figure on the
        upper end, not a bare [0, 0]."""
        n = int(res.get("n_samples") or 0)
        return cf.bound_undrawn(
            res,
            pockets,
            rows,
            weights=hub.weights,
            periods=hub.periods,
            years=float(hub.nyears),
            expected=expected_pocket_outages(hub, n),
            # E4-06: the same per combination of feeders out, where their MW are known.
            expected_states=expected_state_outages(
                hub, res.get("pocket_states_drawn") or {}, n
            ),
            # E4-37: outages with a line of their own (``rare_outages``).
            lines=lines_of_pockets(hub, n, areas=areas),
        )

    res = draw_plan(
        simulate,
        hub,
        goal_h,
        areas=areas,
        closed=[p for p in pockets if not p.bound and not p.sampled],
        bound=missed if frozen.mc_pockets else None,
        margin=_margin(frozen, pockets, hub),
        **sampling,
    )
    if rows:
        missed(res, rows)
    return res


def for_credits(frozen) -> tuple:
    """What the capacity credits (``elcc``, ``portfolio``) compare plans on, the site as ``draw`` simulates it:
    ``(inputs, areas, cut_off)``. Feeders counted in closed form cut a load off whatever the fleet does, so the fleet's
    shortfall counts only for the share of each hour in which they are in; ``cut_off`` is the rest, hours per snapshot
    (None without such feeders). Feeders whose hours have only an upper limit are in no credit (``counted_text``)."""
    hub = _hub(frozen)
    closed = [p for p in frozen.critical_pockets if not p.bound and not p.sampled]
    if not closed:
        return hub, _areas(frozen), None
    weights = np.asarray(hub.weights, dtype=float)
    share, _energy = cf.cut_share(closed, weights)
    return (
        dataclasses.replace(hub, weights=weights * (1.0 - share)),
        _areas(frozen),
        weights * share,
    )


def _margin(frozen, pockets, inputs) -> list[float] | None:
    """Per period the hours that ``withheld`` adds to a plan's range; None without any, or where something else
    withholds the pass whatever is drawn."""
    bounded = [p for p in pockets if p.bound]
    if not bounded or not float(inputs.nyears) > 0:
        return None
    weights = np.asarray(inputs.weights, dtype=float)
    text, _why = _bounded(frozen, 0.0, math.inf, weights, float(inputs.nyears))
    if text:
        return None
    return [cf.pocket_terms(bounded, weights, slice(s, e))[0] for _lab, s, e in inputs.periods]  # fmt: skip


# ── reading a site ──────────────────────────────────────────────────────────


def read_loop(n, cfg, island, outages=None) -> tuple:
    """What a sizing loop simulates, for ``ready``. Units without capacity are kept, so every plan of a search has the
    same units and draws. ``outages``: ``fleet -> fleet`` with the project's common-cause groups and maintenance
    windows (E4-22). Call under the PyPSAService lock."""
    from services.adequacy.eh_stages import read_plan
    from services.adequacy.link_supply import loop_scope

    scope = loop_scope(n, keep_zero_capacity=True)
    frozen, hub = read_plan(n, scope, cfg=cfg, island=island, keep_zero_capacity=True)
    frozen.scope = scope.as_payload()
    if outages is not None:
        frozen = with_fleet(frozen, outages(frozen.mc_inputs))
    return frozen, hub, scope


def ready(frozen, hub, scope, *, stop_event=None):
    """The site of ``read_loop`` or ``eh_stages.read_plan``, with the parts of the hub that can be short. It can take
    minutes, so call it without the lock. ``stop_event``: set, it raises ``mc.BatchStopped``."""
    from services.adequacy.eh_stages import add_parts

    return add_parts(frozen, hub, scope, stop_event=stop_event)


def nothing_fails(frozen) -> str | None:
    """The refusal of a run on this site when no outage can be drawn on it, in its own fleet or in the grid's."""
    from services.adequacy.eh_stages import something_fails
    from services.adequacy.link_supply import nothing_to_sample

    if something_fails(frozen.zonal_inputs):
        return None
    return nothing_to_sample(frozen.mc_inputs)


def sampled_rates(frozen) -> list[tuple[str, float, float]]:
    """``(name, q, mttr)`` of everything whose outages are drawn."""
    units = [(u.name, u.q, u.mttr_hours) for side in sides(frozen) for u in side.units]
    return units + [
        (str(f[0]), float(f[1]), float(f[2]))
        for p in frozen.mc_pockets or ()
        for f in p.feeders
    ]


def with_fleet(frozen, inputs):
    """``frozen`` with its own fleet replaced by ``inputs``: the same units, with the project's common-cause groups and
    maintenance windows on them."""
    zonal = frozen.zonal_inputs
    if zonal is not None:
        zonal = dataclasses.replace(zonal, hub=inputs)
    return dataclasses.replace(frozen, mc_inputs=inputs, zonal_inputs=zonal)


def fingerprint(frozen) -> str:
    """sha256 over what a plan's sizes change in ``frozen``: within one loop, an equal one gives the same ``draw`` for
    the same seed."""
    from services.adequacy.coupling import snapshot_hash

    out = hashlib.sha256()
    for side in sides(frozen):
        out.update(snapshot_hash(side).encode())
    for area in _areas(frozen):
        out.update(np.asarray(area.firm_import_mw, dtype=float).tobytes())
        out.update(np.asarray(area.delivery_ratio, dtype=float).tobytes())
        out.update(_bytes(area.aside))
    for p in (*frozen.critical_pockets, *frozen.mc_pockets):
        for x in dataclasses.astuple(p):
            out.update(_bytes(x))
    for part in ("critical_parts", "critical_feeders"):
        out.update(repr((frozen.scope or {}).get(part)).encode())
    return out.hexdigest()


def _bytes(x) -> bytes:
    """``x`` in full: ``repr`` shortens long arrays."""
    if isinstance(x, np.ndarray):
        return repr(x.dtype).encode() + x.tobytes()
    if isinstance(x, dict):
        return (
            b"{" + b"".join(repr(k).encode() + _bytes(v) for k, v in x.items()) + b"}"
        )
    if isinstance(x, (list, tuple)):
        return b"[" + b"".join(map(_bytes, x)) + b"]"
    return repr(x).encode() + b";"


# ── against the goal ────────────────────────────────────────────────────────


def _bounded(frozen, hi: float, goal_h: float, weights, years: float, *, search=False) -> tuple:  # fmt: skip
    """``(text, why)`` where feeders that can't be simulated keep a goal from being met, else ``(None, None)``: the
    rule of the energy hub study (``critical_feeders.bounded_verdict``)."""
    scope = frozen.scope or {}
    pockets = list(frozen.critical_pockets or [])
    _, text, why = cf.bounded_verdict(
        "pass",
        None,
        hi=hi,
        pockets=pockets,
        rows=scope.get("critical_feeders") or [],
        weights=weights,
        target_h=goal_h,
        years=years,
        short=cf.parts_in(scope.get("critical_parts"), pockets, weights, years),
        search=search,
    )
    return text, why


def withheld(frozen, res: dict, goal_h: float | None) -> dict:
    """``res`` of ``draw`` with its goal undecided where something that can fail is not simulated and could break it.
    Each stage is judged by itself where the goal holds in every one (E4-11)."""
    goal = res.get("goal")
    if goal_h is None or not goal:
        return res
    res = _held_open(frozen, res, goal, goal_h)
    return {**res, "goal": noted(frozen, res["goal"])}


def noted(frozen, goal: dict) -> dict:
    """``goal`` with what stands beside its verdict on branches without a second way (``critical_feeders.feeds_note``);
    again after anything that changes the verdict."""
    scope = frozen.scope or {}
    note = cf.feeds_note(
        scope.get("single_feeds"),
        goal["verdict"],
        (scope.get("critical_parts") or {}).get("never_out"),
    )
    goal = {k: v for k, v in goal.items() if k != "feeds_note"}
    return {**goal, "feeds_note": note} if note else goal


def _held_open(frozen, res: dict, goal: dict, goal_h: float) -> dict:
    from services.adequacy.lole_verdict import worst_stage

    inputs = frozen.mc_inputs
    weights, total = np.asarray(inputs.weights, dtype=float), float(inputs.nyears)

    def judged(block, hi, target, w, years):
        if block["verdict"] != "pass":
            return block
        text, _why = _bounded(frozen, hi, target, w, years)
        return {**block, **_held(text)} if text else block

    if not goal.get("stages"):
        out = judged(goal, goal["range_h"][1], goal_h, weights, total)
        return {**res, "goal": out}
    spans = {str(lab): slice(s, e) for lab, s, e in inputs.periods}
    stages = []
    for s in goal["stages"]:
        w = np.zeros_like(weights)
        w[spans[s["period"]]] = weights[spans[s["period"]]]
        years = float(s["years"])
        hi = s["lole_ci_h_per_year"][1]
        stages.append(judged(s, hi and hi * years, goal_h / total * years, w, years))
    worst = worst_stage(stages)
    held = _held(worst["feeder_text"]) if "feeder_text" in worst else {}
    out = {**goal, **held, "stages": stages, "worst_stage": worst}
    return {**res, "goal": out}


def _held(text: str) -> dict:
    return {
        "verdict": "not_confident",
        "confident": False,
        "settle_draws": None,
        "settle_reason": "outages that this run can't simulate can take more hours than the goal leaves",
        "feeder_text": text,
    }


def _may_build(n, buses) -> bool:
    """Whether a solve may build supply at ``buses``, or a further connection to them."""
    at = set(buses)
    for comp, size in (("generators", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom")):  # fmt: skip
        df = getattr(n, comp)
        if (
            len(df)
            and (df["bus"].isin(at) & df[f"{size}_extendable"].astype(bool)).any()
        ):
            return True
    for comp, size in (("links", "p_nom"), ("lines", "s_nom"), ("transformers", "s_nom")):  # fmt: skip
        df = getattr(n, comp)
        if not len(df):
            continue
        ends = [c for c in df.columns if c.startswith("bus") and c[3:].isdigit()]
        near = np.logical_or.reduce([df[c].isin(at).to_numpy() for c in ends])
        new = df[f"{size}_extendable"].astype(bool).to_numpy() & (df[size] <= 0).to_numpy()  # fmt: skip
        if (near & new).any():
            return True
    return False


def _ends(n) -> dict[tuple[str, str], tuple[set[str], bool]]:
    """(table, name) of each branch -> its buses, and whether a solve chooses its size."""
    ends = {}
    for comp in ("links", "lines", "transformers"):
        df = getattr(n, comp)
        for name, row in df.iterrows() if len(df) else ():
            size = "p_nom" if comp == "links" else "s_nom"
            ends[comp, str(name)] = ({str(b) for c, b in row.items() if c.startswith("bus") and c[3:].isdigit() and b},
                                     bool(row[f"{size}_extendable"]))  # fmt: skip
    return ends


def _may_replace(n, ends, branch) -> bool:
    """Whether a solve may build or enlarge anything on the loads' side of ``branch`` (a ``single_feeds`` pocket), as
    the site hangs together without it. ``ends``: ``_ends(n)``."""
    ends = {k: v for k, v in ends.items() if k != (branch.branch, branch.feeders[0])}
    seen, grown = set(branch.buses), True
    while grown:
        more = set().union(*(e for e, _ in ends.values() if e & seen)) - seen
        seen, grown = seen | more, bool(more)
    if any(chosen for e, chosen in ends.values() if e & seen):
        return True
    return any(
        (df["bus"].astype(str).isin(seen) & df[f"{size}_extendable"].astype(bool)).any()
        for df, size in (
            (n.generators, "p_nom"),
            (n.storage_units, "p_nom"),
            (n.stores, "e_nom"),
        )
        if len(df)
    )


def _way_to_supply(n, buses) -> set[str]:
    """``buses`` and those that power crosses from the nearest supply that is there already."""
    supplied = set()
    for comp, size in (("generators", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom")):  # fmt: skip
        df = getattr(n, comp)
        if len(df):
            there = df[[size, f"{size}_opt"]].max(axis=1) > 0
            supplied |= set(df["bus"][there])
    ways = [
        {
            str(b)
            for c, b in row.items()
            if c.startswith("bus") and c[3:].isdigit() and b
        }
        for comp in ("links", "lines", "transformers")
        for row in getattr(n, comp).to_dict("records")
    ]
    seen, new = set(), {str(b) for b in buses}
    while new:
        seen |= new
        near = [w for w in ways if w & (new - supplied)]
        new = set().union(*near) - seen
    return seen


def _all_sizes(n, pocket):
    """``pocket`` with its feeders at any size where a solve may enlarge one of them: what no size saves."""
    grows = n.links["p_nom_extendable"].astype(bool)
    if any(bool(grows.get(f, False)) for f in pocket.feeders):
        return _without_sizes(pocket)
    return pocket


def _without_sizes(pocket):
    return dataclasses.replace(pocket, q={}, feeder_mw={})


def no_search(n, frozen, goal_h: float, lock, stop_event) -> dict | None:
    """What a sizing loop ends with, before its first solve, where a branch without a second way (``single_feeds``)
    keeps the goal out of reach whatever it builds; None when it may search. The check can take minutes: call it in the
    worker, without the lock."""
    from services.adequacy.mc import BatchStopped

    try:
        branches = frozen.feeds.pockets(stop_event)
    except BatchStopped:
        return {"status": "aborted"}
    if not branches:
        return None
    with lock:
        refusal = out_of_reach(n, frozen, goal_h, branches)
    if refusal is None:
        return None
    text = refusal["message"]
    if frozen.feeds.unfinished:
        text = f"{text.rstrip('.')}. {cf.UNFINISHED}"
    return {"status": "not_confident", "not_decided": text}


def out_of_reach(n, frozen, goal_h: float, branches=()) -> dict | None:
    """The refusal of a sizing loop that can't meet the goal of ``goal_h`` over the horizon whatever it builds: feeders
    alone take more hours, or can't be shown not to. None when a solve may build something there. ``n`` is only read;
    call under the lock, before ``ready``. ``branches``: the pockets of ``single_feeds``, which ``no_search`` adds."""
    inputs, scope = frozen.mc_inputs, frozen.scope or {}
    years = float(inputs.nyears)
    if not years > 0:
        return None
    weights = np.asarray(inputs.weights, dtype=float)
    fixed = [
        _all_sizes(n, p)
        for p in frozen.critical_pockets
        # The parts of the hub depend on Links the search sizes.
        if p.unmet is None and not p.sampled and not _may_build(n, p.pocket_buses)
    ]
    ends = _ends(n) if branches else {}
    fixed += [p for p in branches if not _may_replace(n, ends, p)]
    counted = [p for p in fixed if not p.bound]
    hours, _ = cf.pocket_terms(counted, weights)
    kind = OUT_OF_REACH
    if hours > goal_h:
        good, assumed = _at_good_ends(n, counted)
        least, _ = cf.pocket_terms(good, weights)
        if assumed and (least <= goal_h or np.isclose(least, goal_h, rtol=1e-9)):
            kind = GOAL_UNDECIDED
            text = _undecided_text(counted, assumed, least, weights, goal_h, years)
        else:
            text = feeders_bar_text(counted, weights, goal_h, years)
            text += _bad_case_text(assumed)
    else:
        rows = [
            r
            for r in scope.get("critical_feeders") or []
            if not _may_build(
                n,
                _way_to_supply(n, r.get("pocket_buses") or ())
                if r.get("chained")
                else r.get("pocket_buses") or (),
            )
        ]
        only = dataclasses.replace(
            frozen, critical_pockets=fixed, scope={"critical_feeders": rows}
        )
        text, _why = _bounded(only, hours, goal_h, weights, years, search=True)
        kind = FEEDER_UNKNOWN
    if not text:
        return None
    undecided = kind == GOAL_UNDECIDED
    start = "The search did not start" + (". " if undecided else ": ")
    return {
        "error_kind": kind,
        "message": start + (text if undecided else cf.after_colon(text)),
    }


def counted_text(frozen, *, credits: bool = False) -> str:
    """What a run on this site counts besides its own fleet, for its warning, with a leading space; "" for neither.
    ``credits``: the run also gives capacity credits, which leave out what only has an upper limit."""
    from services.adequacy.eh_stages import something_fails
    from services.adequacy.scope_statements import quoted

    names = list(
        dict.fromkeys(
            f
            for p in frozen.critical_pockets
            # Not one with a bound only, nor a part of the hub.
            if not p.bound and p.unmet is None
            for f in p.feeders
        )
    )
    said = (
        f" Outages of {quoted(names)} are counted: loads that must stay on hang on "
        f"{'it' if len(names) == 1 else 'them'}."
        if names
        else ""
    )
    if something_fails(frozen.zonal_inputs):
        said += " The grid behind the import link is counted with its own outages."
    bounded = [f for p in frozen.critical_pockets if p.bound for f in p.feeders]
    if credits and bounded:
        said += (
            f" The capacity credits leave out the outages of {quoted(list(dict.fromkeys(bounded)))}: only an upper "
            "limit of their hours is known."
        )
    return said


def _by_hours(pockets, weights, years) -> list[tuple[float, object]]:
    found = [(cf.pocket_terms([p], weights)[0] / years, p) for p in pockets]
    return sorted((x for x in found if x[0] > 0.0), key=lambda x: -x[0])


def _with_hours(found) -> str:
    from services.adequacy.scope_statements import quoted

    said = [f"{quoted(p.feeders)} ({h:.3g} h/yr)" for h, p in found[:3]]
    if len(found) > 3:
        said.append(f"{len(found) - 3} more")
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"


def feeders_bar_text(pockets, weights, goal_h: float, years: float) -> str:
    """Why no plan reaches the goal, what to do, and what a second feeder would bring."""
    found = _by_hours(pockets, weights, years)
    return (
        f"outages of {_with_hours(found)} cut off loads that must stay on, so no plan can reach the goal of "
        f"{goal_h / years:g} h/yr. Add a second supply path or supply on the load's own side, use equipment with fewer "
        f"outages, or allow more hours in the goal.{_second_feeder_text(found, weights, years)}"
    )


def _second_feeder_text(found, weights, years: float) -> str:
    # A second one helps by the product only where each carries the whole load.
    alone = [
        p
        for h, p in found
        if len(p.feeders) == 1
        and np.isclose(h, _by_hours([_without_sizes(p)], weights, years)[0][0])
    ]
    if len(alone) != len(found):
        return ""
    twice = sum(h * float(p.u) for h, p in found)
    return (
        f" With a second {'feeder of the same kind' if len(found) == 1 else 'one of the same kind beside each'}, "
        f"outages of both at once would take {f'{twice:.2g}' if twice >= 0.01 else 'less than 0.01'} h/yr, assuming "
        "that the two fail independently."
    )


def _at_good_ends(n, pockets) -> tuple[list, list[str]]:
    """``pockets`` with their feeders at the good end of their assumed failure data, and the names of those that have a
    worse end too, which is the one ``pockets`` count."""
    from services.adequacy.range_certificate import ranged_units

    ends = {
        name: (r.good.out if r.good else 0.0, r.bad.out)
        for (comp, name), (r, _key) in ranged_units(n).items()
        if comp == "links" and r.bad is not None and r.bad.out > 0.0
    }
    out = []
    for p in pockets:
        there = {f: ends[f] for f in p.feeders if f in ends}
        u = float(p.u)
        for good, bad in there.values():
            u *= good / bad
        q = {f: there[f][0] if f in there else x for f, x in p.q.items()}
        out.append(dataclasses.replace(p, u=u, q=q))
    return out, [f for f in ends if any(f in p.feeders for p in pockets)]


def _undecided_text(pockets, assumed, least: float, weights, goal_h: float, years: float) -> str:  # fmt: skip
    """Why no plan can be shown to reach the goal, though the good case of the assumed failure data allows it."""
    from services.adequacy.scope_statements import quoted

    found = _by_hours(pockets, weights, years)
    return (
        "Reliability goal not decided, whatever is built. In the bad case of the assumed failure data, outages of "
        f"{_with_hours(found)} cut off loads that must stay on for longer than the goal of {goal_h / years:g} h/yr. In "
        f"the good case they take {least / years:.3g} h/yr, so the goal isn't ruled out. Enter the failure data of "
        f"{quoted(assumed)} if you have it, or add a second supply path or supply on the load's own side."
        f"{_second_feeder_text(found, weights, years)}"
    )


def _bad_case_text(names) -> str:
    from services.adequacy.scope_statements import quoted

    return (
        f" This is for the bad case of the assumed failure data of {quoted(names)}: enter their own data if you have "
        "it."
        if names
        else ""
    )


def feeders_share_text(frozen, status: str, goal_h: float) -> str:
    """What the verdict of a loop that did not meet its goal adds, with a leading space: the hours that the feeders
    take whatever is built. "" without any worth a tenth of the goal."""
    if status == "met":
        return ""
    inputs = frozen.mc_inputs
    weights, years = np.asarray(inputs.weights, dtype=float), float(inputs.nyears)
    pockets = [p for p in frozen.critical_pockets if not p.bound and p.unmet is None]
    found = _by_hours([p for p in pockets if not p.sampled], weights, years)
    # Behind these is supply of the load's own, which can bridge an outage.
    bridged = _by_hours(
        [dataclasses.replace(p, sampled=False) for p in pockets if p.sampled],
        weights,
        years,
    )
    least = 0.1 * goal_h / years
    said = ""
    if (hours := sum(h for h, _p in found)) >= least:
        from services.adequacy.scope_statements import quoted

        # One group's hours are the sum that follows.
        which = (
            f"{quoted(found[0][1].feeders)} alone"
            if len(found) == 1
            else f"{_with_hours(found)} together"
        )
        said += f" The goal allows {goal_h / years:g} h/yr, and outages of {which} take {hours:.3g} h/yr."
    if sum(h for h, _p in bridged) >= least:
        said += (
            f" The estimate {'also ' if said else ''}counts outages of {_with_hours(bridged)}, less what supply "
            "behind them bridges."
        )
    if not said:
        return ""
    return (
        f"{said} They cut off loads that must stay on. More capacity on the grid side can only lower the other hours. "
        "Against these outages, add a second supply path or supply on the load's own side, or use equipment with fewer "
        "outages."
    )
