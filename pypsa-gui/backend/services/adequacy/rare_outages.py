"""
Outages a Monte Carlo run draws too rarely to have seen (GK A2 (14), 22 December 2026).

A draw covers the modelled hours once. A unit that fails once in decades is then out in a few draws of
thousands, or in none: its hours short read 0 with a range of [0, 0], which is not a resolved 0. Such a unit's
worst case goes on the upper end of the range as its own line; the estimate stays the simulation's.

* ``touch_probability``: the exact chance that one draw holds an outage, from the unit's own chain (``mc._unit_chain``:
  a stationary start, then one hazard per step).
* A unit is **too rarely drawn** when draws x that chance is below ``MIN_DRAWN`` in a period.
* Its line, per period: without any store every hour stands alone, so it adds at most its unavailability x the
  hours. With a store the hours after an outage can be short too, so the line is the chance x all hours.
* ``with_rare_outages`` replaces such a line by a sharper one, unless the result is a pass with it: one more run in
  which every draw holds an outage of the unit (``mc._certain_outage_chain``). The chance x the upper end of that
  run's hours is an upper bound whatever the stores do. That run is as blind to the other rare units, so their own
  lines go on its upper end first.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np

__all__ = [
    "MIN_DRAWN",
    "RareOutage",
    "against_goal",
    "expected_pocket_outages",
    "raise_upper_end",
    "rare_outages",
    "rare_text",
    "touch_probability",
    "with_rare_outages",
]

#: Expected draws that hold an outage, below which a unit counts as too rarely drawn.
MIN_DRAWN = 10.0


@dataclasses.dataclass(frozen=True)
class RareOutage:
    """One unit or event too rarely drawn. ``chance`` / ``hours`` / ``mwh``: per period, in the order of
    ``MCInputs.periods``. ``place``: where its chain sits in the inputs (``_with_certain``)."""

    name: str
    kind: str
    chance: tuple
    hours: tuple
    mwh: tuple
    draws_needed: int
    place: tuple = ()


def touch_probability(q: float, mttr_hours: float, steps: int, step_h=None) -> float:
    """The chance that a unit is out in at least one of ``steps`` steps: out at the start, or failing on the way.
    ``step_h``: each step's length, None for one hour."""
    from services.adequacy.mc import first_outage_chances

    if float(q) <= 0.0 or steps <= 0:
        return 0.0
    return float(first_outage_chances(q, mttr_hours, steps, step_h=step_h)[-1])


def _stores(inputs, areas) -> list:
    return [
        *inputs.storage,
        *(s for a in areas if a.grid is not None for s in a.grid.storage),
    ]


def _serves(unit, start: int, end: int) -> bool:
    cs = getattr(unit, "capacity_series", None)
    if cs is not None:
        return bool(np.any(np.asarray(cs)[start:end] > 0.0))
    return float(unit.capacity_mw) > 0.0


def _chains(inputs, areas):
    """``(name, kind, chain, place, members)`` of everything the run draws except a pocket's feeders, which keep
    their closed form (``critical_feeders.bound_undrawn``)."""
    for i, u in enumerate(inputs.units):
        yield u.name, "unit", u, ("units", i), [u]
    for i, ev in enumerate(inputs.common_cause):
        yield (
            ev.name,
            "common cause",
            ev,
            ("common_cause", i),
            [inputs.units[int(m)] for m in ev.members],
        )
    for k, a in enumerate(areas):
        if a.grid is not None:
            for j, u in enumerate(a.grid.units):
                yield u.name, "grid unit", u, ("grid", k, j), [u]
        for j, cm in enumerate(a.common_mode):
            behind = [inputs.units[int(m)] for m in a.import_idx]
            yield (
                f"common-mode event of {cm.link}",
                "common mode",
                cm,
                ("common_mode", k, j),
                behind,
            )


def _marked(chains, i: int) -> tuple:
    from services.adequacy.mc import with_certain_outage

    return tuple(with_certain_outage(c) if j == i else c for j, c in enumerate(chains))


def _with_certain(inputs, areas, place: tuple) -> tuple:
    """``(inputs, areas)`` with an outage of the chain at ``place`` in every draw."""
    where, *at = place
    if where in ("units", "common_cause"):
        return dataclasses.replace(
            inputs, **{where: _marked(getattr(inputs, where), at[0])}
        ), areas
    k, j = at
    area = areas[k]
    if where == "grid":
        area = dataclasses.replace(
            area, grid=dataclasses.replace(area.grid, units=_marked(area.grid.units, j))
        )
    else:
        area = dataclasses.replace(area, common_mode=_marked(area.common_mode, j))
    return inputs, tuple(area if i == k else a for i, a in enumerate(areas))


def rare_outages(inputs, n_samples: int, *, areas=()) -> list[RareOutage]:
    """Everything ``n_samples`` draws hold too few outages of."""
    n = int(n_samples or 0)
    if n <= 0:
        return []
    weights = np.asarray(inputs.weights, dtype=float)
    load = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    store = bool(_stores(inputs, areas))
    out = []
    for name, kind, chain, place, members in _chains(inputs, areas):
        q = float(chain.q)
        if q <= 0.0:
            continue
        chance, hours, mwh = [], [], []
        for _label, start, end in inputs.periods:
            if not any(_serves(u, start, end) for u in members):
                p = 0.0
            else:
                step_h = None if inputs.step_h is None else inputs.step_h[start:end]
                p = touch_probability(q, chain.mttr_hours, end - start, step_h)
            rare = 0.0 < n * p < MIN_DRAWN
            per_hour = (p if store else q) if rare else 0.0
            w = weights[start:end]
            chance.append(p if rare else 0.0)
            hours.append(per_hour * float(w.sum()))
            mwh.append(per_hour * float((w * load[start:end]).sum()))
        if any(chance):
            needed = math.ceil(MIN_DRAWN / min(p for p in chance if p > 0.0))
            out.append(
                RareOutage(
                    str(name),
                    kind,
                    tuple(chance),
                    tuple(hours),
                    tuple(mwh),
                    needed,
                    place,
                )
            )
    return out


def raise_upper_end(res: dict, rare: list[RareOutage], inputs) -> dict:
    """``res`` (an MC result) with every line of ``rare`` on the upper end of ``lole_ci`` and ``eue_ci``, per period
    and in total, capped at the period; ``res`` itself when there is none. The lines go out as ``rare_outages``."""
    if not rare:
        return res
    weights = np.asarray(inputs.weights, dtype=float)
    load = np.clip(np.asarray(inputs.residual, dtype=float), 0.0, None)
    blocks = [(lab, slice(s, e)) for lab, s, e in inputs.periods]
    out = dict(res)
    by_period = dict(res.get("by_period") or {})
    paired = all(lab in by_period for lab, _ in blocks)
    for ci, field, cap in (
        ("lole_ci", "hours", weights),
        ("eue_ci", "mwh", weights * load),
    ):
        if res.get(ci) is None:
            continue
        lines = [sum(getattr(r, field)[k] for r in rare) for k in range(len(blocks))]
        if paired:
            # Each period's own upper end first; the total's is their sum, as ``bound_undrawn`` takes it, and never
            # below the simulation's own.
            total = 0.0
            for (lab, sl), line in zip(blocks, lines):
                lo, hi = (float(x) for x in by_period[lab][ci])
                hi = max(hi, min(hi + line, float(cap[sl].sum())))
                by_period[lab] = {**by_period[lab], ci: [lo, hi]}
                total += hi
        lo, hi = (float(x) for x in res[ci])
        simple = max(hi, min(hi + sum(lines), float(cap.sum())))
        out[ci] = [lo, min(simple, max(hi, total)) if paired else simple]
    if paired:
        out["by_period"] = by_period
    years = float(inputs.nyears) or 1.0
    out["rare_outages"] = [
        {
            "name": r.name.removeprefix("link:"),
            "kind": r.kind,
            "expected_draws": min(p for p in r.chance if p > 0.0)
            * int(res["n_samples"]),
            "draws_needed": r.draws_needed,
            "upper_h_per_year": sum(r.hours) / years,
            "upper_h": sum(r.hours),
        }
        for r in rare
    ]
    return out


def _sharper(
    line: RareOutage, others: list[RareOutage], inputs, areas, run, n_samples: int
) -> RareOutage:
    """``line`` with, per period, the chance x the upper end of the hours short when every draw holds its outage."""
    res = run(*_with_certain(inputs, areas, line.place), n_samples)
    res = raise_upper_end(res, others, inputs)
    ends = {
        ci: [float(res["by_period"][lab][ci][1]) for lab, _s, _e in inputs.periods]
        for ci in ("lole_ci", "eue_ci")
    }
    return dataclasses.replace(
        line,
        hours=tuple(
            min(h, p * end)
            for h, p, end in zip(line.hours, line.chance, ends["lole_ci"])
        ),
        mwh=tuple(
            min(m, p * end) for m, p, end in zip(line.mwh, line.chance, ends["eue_ci"])
        ),
    )


def with_rare_outages(res: dict, inputs, *, areas=(), passes=None, run=None) -> dict:
    """``res`` with the lines of the outages it drew too rarely (``raise_upper_end``); ``res`` itself without any.

    ``run(inputs, areas, draws)`` simulates again with an outage of the unit in every draw, largest line first, until
    ``passes(res)`` says that the result is a pass or every line is sharp. A line on its own is a bound that no store
    lowers, so without that run a range could reach over a hundred times too far."""
    # A result without an interval has no upper end; ``lole_verdict`` never passes it by one.
    n = int(res.get("n_samples") or 0) if res.get("lole_ci") else 0
    rare = rare_outages(inputs, n, areas=areas)
    if not rare:
        return res
    out = raise_upper_end(res, rare, inputs)
    if run is None:
        return out
    for i in sorted(range(len(rare)), key=lambda k: -sum(rare[k].hours)):
        if passes is not None and passes(out):
            break
        rare[i] = _sharper(rare[i], [r for j, r in enumerate(rare) if j != i], inputs, areas, run, n)
        out = raise_upper_end(res, rare, inputs)
    return out


def against_goal(metrics: dict, inputs, target_h, *, seed) -> dict:
    """``with_rare_outages`` for the single-area simulation and ``lole_verdict``: what a loop's iterate and the
    project's own goal are judged on. ``target_h`` per horizon, None without a goal. A plan whose expected hours
    miss the goal stays as it is: no upper end changes that, and the loops pass through many such plans."""
    from services.adequacy.lole_verdict import lole_verdict
    from services.adequacy.mc import MAX_DRAWS, mc_adequacy

    if target_h is not None and float(metrics["lole_hours"]) > float(target_h):
        return metrics

    def passes(m):
        goal = lole_verdict(
            m["lole_hours"],
            m["lole_ci"],
            target_h,
            m.get("event_h"),
            m["n_samples"],
            MAX_DRAWS,
            m.get("rare_outages"),
        )
        return goal["verdict"] == "pass"

    def run(hub, _areas, draws):
        return mc_adequacy(hub, draws=draws, seed=seed, max_draws=draws)

    return with_rare_outages(
        metrics, inputs, passes=None if target_h is None else passes, run=run
    )


def expected_pocket_outages(inputs, n_samples: int) -> dict:
    """Per pocket the number of draws, at most, in which all its feeders are out together, in the period with the
    fewest: feeders fail independently, so both being out needs each to be out at some time."""
    out = {}
    for p in inputs.pockets:
        chances = [
            math.prod(
                touch_probability(
                    q,
                    mttr,
                    end - start,
                    None if inputs.step_h is None else inputs.step_h[start:end],
                )
                for _name, q, mttr in p.feeders
            )
            for _label, start, end in inputs.periods
        ]
        out[p.name] = int(n_samples) * min(chances, default=0.0)
    return out


def rare_text(lines: list[dict], n_samples: int, max_draws: int) -> str:
    """Why a pass is withheld, in the user's words: which outages the runs hardly hold, what they may add, and
    whether more runs would settle it."""
    names = " and ".join(f"“{x['name']}”" for x in lines)
    one = len(lines) == 1
    held = " and ".join(f"{x['expected_draws']:.2g}" for x in lines)
    need = max(int(x["draws_needed"]) for x in lines)
    more = (
        f"{need:,} runs would show enough of them."
        if need <= max_draws
        else f"It would take {need:,} runs to show enough of them, more than the limit of {max_draws:,}."
    )
    return (
        f"{'An outage' if one else 'Outages'} of {names} {'is' if one else 'are'} so rare that only about {held} of "
        f"the {n_samples:,} runs {'holds' if one and held == '1' else 'hold'} one. The top of the range therefore "
        f"counts what {'it' if one else 'they'} may add: up to "
        f"{sum(x['upper_h_per_year'] for x in lines):.3g} h/yr. {more}"
    )
