"""
RAM results handed to planning and dispatch (DC chain 17, spec §2.4).

Turns one reliability-block diagram (``rbd.RBDModel``, issue 13) and one
availability target into the RAM stage's ``constraints_out`` rows:

* **the firm floor**, stored as its N-k cover (``record.FIRM_FLOOR``): the MW
  of firm capacity required on top of the peak so that the loss of the ``k``
  largest units is covered, each unit counted at no more than the blocks
  above it carry. ``k`` is the smallest count with
  ``P(more than k units out) <= 1 - target``, from the exact Poisson-binomial
  over the units' effective unavailabilities (one minus each unit's block
  derate, so its step-up branch and balance-of-plant blocks count) (Billinton & Allan, *Reliability
  Evaluation of Power Systems*, ch. 2, the capacity outage probability table
  in unit counts). A unit without outage data counts as always out (q = 1,
  the diagram's fail-closed rule), so missing data only raises ``k``;
* **block derates** (``record.DERATE``), one per generator in the diagram:
  its own availability times that of every block in series with it on its
  path up to the diagram's top level (a step-up branch, balance-of-plant
  blocks). The feeders to the site are left out: the network models them as
  branches of their own;
* **the availability check**: the diagram's system availability against the
  target, in the agreed metric (``study_chain/availability.py``). The firm
  floor is its lever.

Every row cites the RAM run that produced it (``source`` and ``run``).

How planning reads the floor (``coupling.with_ram_floor``): through the
existing planning reserve margin, ``m = max over periods of cover / peak``,
so ``(1 + m) * peak >= peak + cover`` in every period. That standard credits
DERATED capacity against a NAMEPLATE N-k floor, so it is conservative twice
over, and more so in periods with a higher peak. It is not the firm-capacity
rule (the largest-unit trip covered by the rest plus BESS): that is issue 20.

A plan built in stages has one diagram per period (``rbd_stages.judged``,
E4-57): its load and the units standing then. The floor row carries every
period's cover and ``k`` in ``by_period``; its own ``value`` and ``k`` are the
highest, for a reader of one number. A generator's derate is its lowest of any
period, so it holds in all of them.

How dispatch reads a derate (``apply_derates``): ``p_max_pu`` times the
derate, once per network. Nothing in the product's dispatch calls it yet
(issues 22 and 26 wire it).

This module is pure: no pypsa import, no lock, no storage.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Iterable, Mapping

import numpy as np

from services.adequacy import rbd, rbd_stages
from services.study_chain import availability as AV
from services.study_chain import record as R

#: Where ``apply_derates`` notes on ``n.meta`` that it ran, so a second
#: application (or one on a copy of a derated network) is refused rather than
#: compounded.
META_KEY = "ram_derates"

#: The basis line every record of a held floor carries (GK A ruling (a)); the
#: firm-capacity rule itself is DC chain issue 20.
BASIS_NOTE = (
    "The firm floor is held through the planning reserve margin, which credits "
    "derated capacity against an N-k nameplate floor, so it is conservative "
    "twice over, and more so in periods with a higher peak. It is not the "
    "firm-capacity rule (the largest-unit trip covered by the rest plus BESS), "
    "which planning does not apply yet."
)

FLEET_ALL_OUT = (
    "every unit in the diagram would have to be assumed out to meet the "
    "target, so no firm floor follows from it"
)


class RamExchangeError(ValueError):
    """A RAM result that cannot be handed on, with the cause in words."""


def run_source(run_id: str) -> str:
    return f"RAM run {run_id}"


def _target(target_availability) -> float:
    try:
        a = float(target_availability)
    except (TypeError, ValueError):
        raise RamExchangeError(
            f"availability target must be a number, got {target_availability}"
        ) from None
    if not (math.isfinite(a) and 0.0 < a < 1.0):
        raise RamExchangeError(
            f"availability target must be a fraction in (0, 1), got {a:g}"
        )
    return a


def _root(model):
    return model.root if isinstance(model, rbd.RBDModel) else model


def generator_units(model, generators: Iterable[str]) -> list[rbd.Component]:
    """The diagram's leaves that are network generators, largest first (ties
    by name, so the order is stable). Each counts at most the capacity of
    every block above it: a unit behind a grid interface or a step-up branch
    can lose no more than that block carries (a 500 MW grid source behind a
    40 MW import is a 40 MW contingency)."""
    names = set(map(str, generators))
    units: list[rbd.Component] = []

    def walk(b, cap: float) -> None:
        if isinstance(b, rbd.Component):
            mw = min(float(b.capacity_mw), cap)
            if b.name in names and mw > 0.0:
                units.append(dataclasses.replace(b, capacity_mw=mw))
            return
        own = getattr(b, "capacity_mw", None)
        below = cap if own is None else min(cap, float(own))
        for c in rbd._children(b):
            walk(c, below)

    walk(_root(model), math.inf)
    return sorted(units, key=lambda c: (-float(c.capacity_mw), c.name))


def _q(c: rbd.Component) -> float:
    q = float(c.q)
    # Fail closed: no usable outage data reads as always out (rbd._component).
    return q if math.isfinite(q) and 0.0 <= q <= 1.0 else 1.0


def outage_count_pmf(qs: Iterable[float]) -> np.ndarray:
    """``pmf[j]`` = P(exactly ``j`` units out), the exact Poisson-binomial of
    independent units with forced unavailabilities ``qs``."""
    pmf = np.array([1.0])
    for q in qs:
        pmf = np.append(pmf * (1.0 - q), 0.0) + np.append(0.0, pmf * q)
    return pmf


def _all_out(missing: Iterable[str]) -> str:
    names = ", ".join(missing)
    return FLEET_ALL_OUT + (f" (no outage data for {names})" if names else "")


def firm_floor(model, generators: Iterable[str], target_availability) -> dict:
    """The N-k floor the target asks for (module docstring).

    ``{"k", "cover_mw", "floor_mw", "critical_peak_mw", "p_exceed",
    "units", "refused"}``. ``cover_mw`` is the sum of the ``k`` largest
    units; ``floor_mw`` adds the diagram's critical peak. ``refused`` is
    None, or the cause when the floor cannot be handed on (every unit would
    have to count as out), and then ``cover_mw`` is None."""
    a = _target(target_availability)
    root = _root(model)
    peak = (
        float(model.assumptions.get("critical_peak_mw") or 0.0)
        if isinstance(model, rbd.RBDModel)
        else float(rbd.capacity_mw(root) or 0.0)
    )
    gens = list(generators)
    units = generator_units(model, gens)
    # A unit is out when anything on its own path is out (its step-up branch,
    # its balance-of-plant blocks): q_eff = 1 - its block derate (GK A 5).
    path = _path_derates(model, gens)
    q_eff = {c.name: 1.0 - path.get(c.name, 1.0 - _q(c)) for c in units}
    pmf = outage_count_pmf(q_eff[c.name] for c in units)
    # tail[k] = P(more than k out) = 1 - cdf[k].
    tail = np.clip(1.0 - np.cumsum(pmf), 0.0, 1.0)
    allowed = 1.0 - a
    k = next(i for i, t in enumerate(tail) if t <= allowed + 1e-15)
    out = {
        "k": int(k),
        "n_units": len(units),
        "p_exceed": float(tail[k]),
        "critical_peak_mw": peak,
        "units": [
            {"name": c.name, "capacity_mw": float(c.capacity_mw), "q": q_eff[c.name]}
            for c in units
        ],
        "cover_mw": None,
        "floor_mw": None,
        "refused": None,
    }
    if units and k == len(units):
        out["refused"] = _all_out(c.name for c in units if q_eff[c.name] >= 1.0)
        return out
    cover = float(sum(float(c.capacity_mw) for c in units[:k]))
    out["cover_mw"] = cover
    out["floor_mw"] = peak + cover
    return out


def _floor_by_period(periods, generators, target_availability) -> dict:
    """``firm_floor`` of the period with the highest cover, named in ``period``,
    with every period's own in ``by_period``. A period whose floor cannot be handed
    on refuses the whole (``refused_in`` names each): a floor that leaves a period out
    would read as holding it."""
    rows = [
        {"period": p, **firm_floor(m, generators, target_availability)}
        for p, m in periods
    ]
    refused = [r for r in rows if r["refused"]]
    if refused:
        # A unit with q = 1 is one with no outage data; each is named once.
        missing = dict.fromkeys(
            u["name"] for r in refused for u in r["units"] if u["q"] >= 1.0
        )
        return {
            **refused[0],
            "refused": _all_out(missing),
            "refused_in": [r["period"] for r in refused],
            "by_period": rows,
        }
    return {**max(rows, key=lambda r: r["cover_mw"]), "by_period": rows}


def refused_periods(floor: Mapping) -> str:
    """The periods of a staged plan that no floor holds in, "2030 and 2035"; "" otherwise."""
    names = [str(p) for p in floor.get("refused_in") or ()]
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)


def _path_derates(model, generators: Iterable[str]) -> dict[str, float]:
    """``block_derates`` without validating the diagram first, so
    ``firm_floor`` reads a unit's own q fail-closed (``_q``) even on a
    diagram nobody validated."""
    names = set(map(str, generators))
    out: dict[str, float] = {}

    def walk(b, factor: float) -> None:
        if isinstance(b, rbd.Component):
            if b.name in names:
                out[b.name] = factor * (1.0 - _q(b))
            return
        kids = rbd._children(b)
        if isinstance(b, rbd.Series):
            avail = [
                1.0 - _q(c) if isinstance(c, rbd.Component) else rbd.availability(c)
                for c in kids
            ]
            for i, c in enumerate(kids):
                others = float(np.prod([x for j, x in enumerate(avail) if j != i]))
                walk(c, factor * others)
        else:
            for c in kids:
                walk(c, factor)

    # The top level's series siblings (the feeders, other supply blocks) are
    # not on a unit's own path: start each top-level block afresh.
    for c in rbd._children(_root(model)):
        walk(c, 1.0)
    return {g: min(1.0, max(0.0, v)) for g, v in sorted(out.items())}


def block_derates(model, generators: Iterable[str]) -> dict[str, float]:
    """``{generator: derate}`` (module docstring). Missing data gives 0.0,
    never 1.0."""
    rbd.validate(_root(model))
    return _path_derates(model, generators)


def availability_check(model, target_availability, judged=None) -> dict:
    """The diagram's system availability against the target: the agreed
    metric itself (``availability.system_metric``), with the firm floor named
    as its lever."""
    of = judged or rbd_stages.Judged(model)
    out = AV.system_metric(
        of.model, target=_target(target_availability), undecided=of.undecided
    )
    out["period"] = of.period
    out["lever"] = R.FIRM_FLOOR
    return out


def constraints_out(
    model,
    generators: Iterable[str],
    target_availability,
    run_id: str,
    judged=None,
) -> dict:
    """The RAM stage's exchange: ``{"rows", "floor", "check", "derates"}``.
    ``judged`` (``rbd_stages.judged``): the diagram the check is held against, when it
    is not ``model``, and each period's, which the floor and the derates come from.

    ``rows`` are ``constraints_out`` rows the stage record accepts, each
    citing ``run_id``. A refused floor adds no floor row; its cause is in
    ``floor["refused"]``."""
    run = str(run_id)
    if not run:
        raise RamExchangeError("a RAM exchange needs the id of its run")
    gens = list(generators)
    periods = judged.periods if judged else ()
    if periods:
        floor = _floor_by_period(periods, gens, target_availability)
        derates: dict[str, float] = {}
        for _, m in periods:
            for g, d in block_derates(m, gens).items():
                derates[g] = min(d, derates.get(g, d))
    else:
        floor = firm_floor(model, gens, target_availability)
        derates = block_derates(model, gens)
    src = run_source(run)
    rows: list[dict] = []
    if floor["cover_mw"] is not None:
        rows.append(
            {
                "key": R.FIRM_FLOOR,
                "direction": R.FIRM_FLOOR_DIRECTION,
                "value": floor["cover_mw"],
                "k": floor["k"],
                "source": src,
                "run": run,
            }
        )
        if periods:
            rows[0]["k"] = max(r["k"] for r in floor["by_period"])
            rows[0]["by_period"] = [
                {"period": r["period"], "value": r["cover_mw"], "k": r["k"]}
                for r in floor["by_period"]
            ]
    for g, d in derates.items():
        rows.append(
            {
                "key": R.DERATE,
                "direction": "derate",
                "target": g,
                "value": d,
                "source": src,
                "run": run,
            }
        )
    for row in rows:
        R._constraint(row)  # the record's own schema, before anything ships
    return {
        "rows": rows,
        "floor": floor,
        "check": availability_check(model, target_availability, judged),
        "derates": derates,
    }


def floor_row(rows: Iterable[Mapping]) -> Mapping | None:
    """The one firm-floor row of an exchange, or None."""
    found = [r for r in rows if r.get("key") == R.FIRM_FLOOR]
    if len(found) > 1:
        raise RamExchangeError("a RAM exchange holds one firm floor, not several")
    return found[0] if found else None


def apply_derates(n, rows: Iterable[Mapping]) -> list[dict]:
    """Multiply each derated generator's ``p_max_pu`` (its series column when
    it has one, else the static value) by its derate, on the network the
    caller passes (a copy it owns). Returns one entry per change.

    Refuses an unknown target, and a network that already carries derates
    (``n.meta[META_KEY]``, which survives ``n.copy()``), so a derate never
    compounds."""
    rows = [r for r in rows if r.get("key") == R.DERATE]
    if not rows:
        return []
    meta = getattr(n, "meta", None)
    if meta is None:
        n.meta = meta = {}
    if META_KEY in meta:
        raise RamExchangeError(
            "this network already carries RAM derates "
            f"({', '.join(sorted(meta[META_KEY]))}); applying them again "
            "would compound them"
        )
    # Every row is checked before anything changes, so a refused call leaves
    # the network as it was (GK A 3).
    gens = n.generators
    targets = [str(r.get("target")) for r in rows]
    dup = sorted({g for g in targets if targets.count(g) > 1})
    if dup:
        raise RamExchangeError(f"more than one derate for {', '.join(dup)}")
    unknown = sorted(set(targets) - set(map(str, gens.index)))
    if unknown:
        raise RamExchangeError(
            f"derate target(s) not generators of this network: {', '.join(unknown)}"
        )
    for g, r in zip(targets, rows):
        try:
            d = float(r["value"])
        except (KeyError, TypeError, ValueError):
            d = math.nan
        if not (math.isfinite(d) and 0.0 <= d <= 1.0):
            raise RamExchangeError(
                f"derate for {g} must be in [0, 1], got {r.get('value')}"
            )
    series = n.generators_t.p_max_pu
    changed: list[dict] = []
    for g, r in zip(targets, rows):
        d = float(r["value"])
        if g in series.columns:
            before = float(series[g].max())
            series[g] = series[g].astype(float) * d
            after = float(series[g].max())
            where = "series"
        else:
            before = float(gens.at[g, "p_max_pu"])
            after = before * d
            gens.at[g, "p_max_pu"] = after
            where = "static"
        changed.append(
            {
                "generator": g,
                "derate": d,
                "where": where,
                "p_max_pu_before": before,
                "p_max_pu_after": after,
                "run": r.get("run"),
            }
        )
    meta[META_KEY] = {c["generator"]: c["run"] for c in changed}
    return changed
