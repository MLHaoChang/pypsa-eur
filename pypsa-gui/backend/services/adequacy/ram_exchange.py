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


#: Hours a year both transformers of a pair are lost to one cause (GK A2 on
#: E6-22): 0.0194 outages a year of 78.8 h, transformers of 200 to 299 kV in
#: Canada, 2008 to 2014, out together with another element (M. Papic and others,
#: "Research on Common-Mode and Dependent (CMD) Outage Events in Power Systems -
#: A Review", IEEE Transactions on Power Systems). An upper bound: the other
#: element may be a line, and the paper does not give the size of the fleet.
PAIR_LOST_H = 0.0194 * 78.8


#: Said on a floor row whose cover counts single units (GK A2 on E6-23).
_JOINT = "; several units of one generator failing together are not counted yet"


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
            if rbd.asset_of(b) in names and mw > 0.0:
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
    q_eff = {c.name: 1.0 - path.get(rbd.asset_of(c), 1.0 - _q(c)) for c in units}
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


def _floor_by_period(asks, generators) -> dict:
    """``firm_floor`` of the period with the highest cover, named in ``period``,
    with every period's own in ``by_period``. ``asks``: ``(period, diagram, the
    availability its supply needs, None where it needs no cover)``; a period without
    one takes 0 MW, so no reader gives it another period's. A period whose floor
    cannot be handed on refuses the whole (``refused_in`` names each): a floor that
    leaves a period out would read as holding it."""
    rows = []
    for p, m, target in asks:
        # Without an ask the target only sizes the units' list; the period holds 0 MW.
        row = firm_floor(m, generators, 0.5 if target is None else target)
        if target is None:
            row |= {"k": 0, "cover_mw": 0.0, "floor_mw": row["critical_peak_mw"]}
            row |= {"p_exceed": None, "refused": None}
        rows.append({"period": p, **row, "target": target})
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


def _supply_block(root, gens: set[str]):
    """The top-level block that holds the generators, and the others beside it."""
    tops = list(rbd._children(root)) if isinstance(root, rbd.Series) else [root]
    held = [b for b in tops if any(rbd.asset_of(c) in gens for c in rbd.components(b))]
    return held, [b for b in tops if b not in held]


def transformers(n) -> set[str]:
    """The branches that change the voltage: Transformers, and Links between
    two buses of different nominal voltage."""
    kv = n.buses["v_nom"]
    links = n.links[n.links["bus0"].isin(kv.index) & n.links["bus1"].isin(kv.index)]
    changes = links["bus0"].map(kv) != links["bus1"].map(kv)
    return set(map(str, n.transformers.index)) | set(map(str, links.index[changes]))


def _worst(blocks, pairs: Iterable[str] = ()) -> list[dict]:
    """Each block as the reader needs it, the least available first. Of the
    branches in ``pairs`` a joint loss of two is known (``PAIR_LOST_H``)."""
    out = []
    for b in blocks:
        parts = rbd.components(b)
        # A capacity marks a branch of the network: only that can have a second one beside it.
        single = len(parts) == 1 and float(parts[0].capacity_mw) > 0.0
        a = rbd.availability(b)
        feed = None
        if single:
            best = 1.0 - (1.0 - a) ** 2
            joint = (
                AV.availability_from_lole(PAIR_LOST_H)
                if parts[0].name in pairs
                else None
            )
            feed = {"block": best, "one_cause": None if joint is None else best * joint}
        out.append(
            {
                "name": str(b.name),
                "availability": a,
                "parts": [c.name for c in parts],
                "assumed": any("assumed" in str(c.source) for c in parts),
                "no_data": any(_q(c) >= 1.0 for c in parts),
                "second_feed": feed,
            }
        )
    return sorted(out, key=lambda b: (b["availability"], b["name"]))


def supply_need(
    model, generators: Iterable[str], target_availability, pairs: Iterable[str] = ()
) -> dict:
    """What the goal asks of the supply, given everything in series with it
    (GK A2 on E6-22): ``needed`` = goal / product of the other blocks.

    ``{"supply", "others", "needed", "supply_short", "out_of_reach",
    "blocks"}``. At 1 or above (``out_of_reach``) no supply reaches the goal,
    and ``blocks`` names what must change, worst first: as many as it takes
    until the goal would be met, a single branch counted with a second one
    beside it, any other block as if it never failed. ``second_feed`` gives the
    block and the whole site with that second branch: at best, the two failing
    independently, and with both lost to one cause where that is known (the
    transformers in ``pairs``), which is then the one that counts."""
    goal = _target(target_availability)
    root = _root(model)
    rbd.validate(root)
    held, others = _supply_block(root, set(map(str, generators)))
    supply = float(np.prod([rbd.availability(b) for b in held]))
    rest = float(np.prod([rbd.availability(b) for b in others]))
    needed = goal / rest if rest > 0.0 else math.inf
    out = {
        "supply": supply,
        "others": rest,
        "needed": needed,
        # Out of reach, the goal itself is what the supply is held against.
        "supply_short": supply < (goal if needed >= 1.0 else needed) - 1e-15,
        "out_of_reach": needed >= 1.0 - 1e-12,
        "blocks": [],
    }
    if not out["out_of_reach"]:
        return out
    worst = _worst(others, set(pairs))
    for b in worst:
        if (feed := b["second_feed"]) is not None:
            beside = float(np.prod([x["availability"] for x in worst if x is not b]))
            feed["system"] = supply * beside * feed["block"]
            joint = feed["one_cause"]
            feed["system_one_cause"] = (
                None if joint is None else supply * beside * joint
            )
            # The joint loss is an assumed bad end, so it can withhold a pass but not decide a miss (GK A2).
            if feed["system"] < goal:
                feed["verdict"] = "missed"
            elif joint is not None and feed["system_one_cause"] >= goal:
                feed["verdict"] = "reached"
            else:
                feed["verdict"] = "not decided"
            # Missed only because of the supply: what it would have to hold then.
            then = goal / (beside * feed["block"]) if beside > 0.0 else math.inf
            feed["supply_needed"] = (
                then if feed["system"] < goal and then < 1.0 else None
            )
    # A supply that is short is named on its own, so it does not hide a block here.
    now = [1.0 if out["supply_short"] else supply, *(b["availability"] for b in worst)]
    for i, b in enumerate(worst, start=1):
        if float(np.prod(now)) >= goal:
            break
        out["blocks"].append(b)
        feed = b["second_feed"]
        now[i] = 1.0 if feed is None else feed["one_cause"] or feed["block"]
    return out


def _shown(a: float) -> str:
    """An availability to four decimals; one below 1 never reads 100 %."""
    text = f"{100.0 * min(a, 0.999999 if a < 1.0 else 1.0):.4f}".rstrip("0").rstrip(".")
    return f"{text} %"


_ENDS = {
    "reached": ", which reaches the goal.",
    "missed": ", which is still below the goal.",
    "not decided": ", so whether that is enough is not decided.",
}


def _gap(need: Mapping) -> float:
    """How far a site is from the goal: the availability everything beside the supply is short of, or the
    supply's own."""
    if need["out_of_reach"]:
        return need["needed"]
    return need["needed"] - need["supply"]


def need_text(need: Mapping, target_availability) -> str:
    """What the need means, in words: that no more supply is wanted and why, or what more of it is for."""
    goal = _shown(_target(target_availability))
    if not need["out_of_reach"]:
        if need["supply_short"]:
            return (
                f"The supply reaches {_shown(need['supply'])}; the goal needs "
                f"{_shown(need['needed'])} of it."
            )
        return (
            f"More firm capacity is not needed: the supply reaches {_shown(need['supply'])} "
            f"and {_shown(need['needed'])} is enough."
        )
    said = [
        f"More firm capacity cannot reach the goal of {goal}: with a supply that never "
        f"failed the site would reach {_shown(need['others'])}."
    ]
    if need["supply_short"]:
        said.append(
            f"The supply is too weak as well: it reaches {_shown(need['supply'])}."
        )
    for b in need["blocks"]:
        parts = ", ".join(f"“{x}”" for x in b["parts"][:5])
        more = len(b["parts"]) - 5
        parts += f" and {more} more" if more > 0 else ""
        name = parts if len(b["parts"]) == 1 else f"“{b['name']}” ({parts})"
        if b["no_data"]:
            said.append(f"{name} has no outage data, so it counts as always out.")
            continue
        line = f"{name} is available {_shown(b['availability'])} of the time"
        line += " (assumed data)" if b["assumed"] else ""
        if (feed := b["second_feed"]) is None:
            said.append(line + ".")
            continue
        line += f". With a second one beside it the site would reach {_shown(feed['system'])} at best"
        if feed["system_one_cause"] is None:
            line += ", without counting a cause that takes both"
        else:
            line += (
                f", and {_shown(feed['system_one_cause'])} when one cause takes both for "
                f"{PAIR_LOST_H:.1f} h a year (assumed)"
            )
        line += _ENDS[feed["verdict"]]
        if feed["supply_needed"] is not None:
            line += (
                f" The supply, at {_shown(need['supply'])}, would then have to reach "
                f"{_shown(feed['supply_needed'])}."
            )
        said.append(line)
    return " ".join(said)


def _path_derates(model, generators: Iterable[str]) -> dict[str, float]:
    """``block_derates`` without validating the diagram first, so
    ``firm_floor`` reads a unit's own q fail-closed (``_q``) even on a
    diagram nobody validated."""
    names = set(map(str, generators))
    out: dict[str, float] = {}

    def walk(b, factor: float) -> None:
        if isinstance(b, rbd.Component):
            if (g := rbd.asset_of(b)) in names:
                # The units of one generator have one path and one q, so one derate.
                out[g] = min(factor * (1.0 - _q(b)), out.get(g, 1.0))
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
        of.model,
        target=_target(target_availability),
        undecided=of.undecided,
        as_one=of.as_one,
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
    pairs: Iterable[str] = (),
    planned: bool = False,
) -> dict:
    """The RAM stage's exchange: ``{"rows", "floor", "need", "need_text",
    "check", "derates"}``. ``pairs`` as in ``supply_need``. The cover is for
    the value the goal needs of the supply, and none is handed on while no
    supply reaches the goal. ``planned``: the diagram is of the plan itself and
    is checked again after each plan, so a supply that holds that value gets no
    cover either. Without it planning comes after this check and could drop
    what holds it today, so the cover stays. ``judged``
    (``rbd_stages.judged``): the diagram the check is held against, when it is
    not ``model``, and each period's, which the need, the floor and the derates
    come from; ``need`` is then that of the period furthest from the goal.

    ``rows`` are ``constraints_out`` rows the stage record accepts, each
    citing ``run_id``. A refused floor adds no floor row; its cause is in
    ``floor["refused"]``."""
    run = str(run_id)
    if not run:
        raise RamExchangeError("a RAM exchange needs the id of its run")
    gens = list(generators)
    staged = judged.periods if judged else ()
    needs = [
        (p, m, supply_need(m, gens, target_availability, pairs))
        for p, m in staged or ((None, model),)
    ]
    period, _, need = max(needs, key=lambda x: (x[2]["out_of_reach"], _gap(x[2])))
    if staged:
        need = {**need, "period": period}
    asks = [
        (p, m, x["needed"] if x["supply_short"] or not planned else None)
        for p, m, x in needs
    ]
    if need["out_of_reach"] or all(target is None for *_, target in asks):
        # More of it would only cost money.
        floor = {
            **firm_floor(model, gens, target_availability),
            "target": None,
            "cover_mw": None,
            "floor_mw": None,
            "refused": None,
        }
    elif staged:
        floor = _floor_by_period(asks, gens)
    else:
        floor = {**firm_floor(model, gens, need["needed"]), "target": need["needed"]}
    held = not need["supply_short"] and floor["cover_mw"] is not None
    derates: dict[str, float] = {}
    for _, m, _ in needs:
        for g, d in block_derates(m, gens).items():
            derates[g] = min(d, derates.get(g, d))
    src = run_source(run)
    rows: list[dict] = []
    if floor["cover_mw"] is not None:
        rows.append(
            {
                "key": R.FIRM_FLOOR,
                "direction": R.FIRM_FLOOR_DIRECTION,
                "value": floor["cover_mw"],
                "k": floor["k"],
                "source": src
                + (_JOINT if any(rbd.units_of(_root(m)) for _, m, _ in needs) else ""),
                "run": run,
            }
        )
        if staged:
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
        "need": need,
        "need_text": (f"In {period}: " if staged else "")
        + (
            f"The supply reaches {_shown(need['supply'])} and {_shown(need['needed'])} is "
            "enough; the firm cover keeps it there when planning changes the sizes."
            if held
            else need_text(need, target_availability)
        ),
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
