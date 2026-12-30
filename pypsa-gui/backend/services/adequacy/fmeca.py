"""
FMECA worksheet rows from a reliability-block diagram (issue 16).

Spec: ``.scratch/dc-template-study-chain/spec.md`` stage 4 (RAM): "the RBD
and FMECA tables", the SPOF list and redundancy findings. Generic method
(IEC 60812 FMECA; Billinton & Allan, *Reliability Evaluation of Engineering
Systems*, ch. 5 and 9):

* **Lowest cut-set order** (``lowest_orders``) of every element: the size of
  the smallest minimal cut set of the ``rbd`` tree that holds it. A series
  block fails when any child fails, a parallel block when all fail, a k-of-n
  block when n−k+1 fail, its capacity form when the failed children leave less
  than ``threshold_mw``, and a standby block when both units fail, or when the
  primary fails and the changeover fails on demand (the changeover is the
  pseudo-element ``changeover_name``, so it is never a SPOF on its own). The
  orders are exact however wide a block is: the sets themselves are not
  listed. (A capacity block that is short with every unit up reads as a
  series of its units, wherever it stands; ``template_rbd`` builds such a
  block only on the main path.) An element of order 1 is a **single point of failure** (SPOF).
  Orders above ``MAX_ORDER`` are not told apart (a row then reads ``">N"``)
  and ``truncated`` says that such sets were left out; the SPOF flag and the
  ranking do not depend on it.
* **Common-cause groups** (``common_cause``, beta factor): each group's shock
  is a basic event of its own row. A member is down when it fails on its own
  (at (1−β)λ) or its shock happens, so a shock over every leg of a block is
  an order-1 cut set. Availability sums the shocks out exactly as
  ``common_cause.availability`` does: never ranked as if independent.
* **Criticality, € per year** (POLISH-PW-2 label), an annualised upper
  bound (the full critical peak is lost for the expected outage hours), is
  the expected unserved energy cost the failure mode adds: the system availability gained if the
  element never failed, ``A(element perfect) − A``, times the hours of a
  year, the critical peak and the VoLL. For an independent component that is
  the textbook ``I_B·q`` (Birnbaum importance times unavailability, since
  ``A = q·A(down) + (1−q)·A(up)``), on the same per-year basis as the
  ``copt`` and ``sweep`` rows (``severity_eur = criticality / occurrence``).
  With no VoLL the € figures are None, never €0 (GK B Q1).
* **Occurrence** per year is the failure rate the MC chain reads
  (``rbd._rates``); the changeover's is the primary's demand rate times its
  failure-on-demand probability.
* **Detection** is a generic 1 (certain) to 10 (undetectable) rating by the
  element's role (``DETECTION``): a running unit's trip announces itself, a
  cold spare's or a changeover's failure stays hidden until the demand.

The module is pure: the caller passes each component's role
(``ROLE_*``) and the redundancy step comes from ``redundancy.py``'s scenario
kinds (``RECOMMENDATION_KIND``).
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import re
from collections import Counter
from collections.abc import Mapping
from functools import partial
from operator import le, lt

import numpy as np

from services.adequacy import common_cause, rbd
from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.rbd import Component, KofN, Parallel, Series, Standby

# The worksheet tells orders apart up to this one. It is also the highest that
# ``lowest_orders`` can: see ``_reach``.
MAX_ORDER = 3

ROLE_GENERATION = "generation"
ROLE_STORAGE = "storage"
ROLE_CONVERSION = "conversion"
ROLE_BRANCH = "branch"
ROLE_BALANCE_OF_PLANT = "balance of plant"
ROLE_PROTECTION = "protection"
ROLE_STANDBY_SPARE = "standby spare"
ROLE_CHANGEOVER = "changeover"
ROLE_COMMON_CAUSE = "common cause"

# Generic detection ratings on the IEC 60812 style 1 to 10 scale: 1 = certain
# to be detected before it matters, 10 = cannot be detected before the demand
# finds it. Generic engineering judgement by how the failure shows itself
# (self-announcing trip, alarmed symptom, or hidden until a demand or proof
# test), not survey data.
DETECTION: dict[str, int] = {
    ROLE_GENERATION: 2,  # a running unit's trip is alarmed at once
    ROLE_STORAGE: 2,
    ROLE_CONVERSION: 2,
    ROLE_BRANCH: 2,  # a branch trip is seen by protection and SCADA
    ROLE_BALANCE_OF_PLANT: 4,  # auxiliaries: alarmed, but often as a symptom
    ROLE_STANDBY_SPARE: 7,  # an idle spare's fault is found at the start
    ROLE_CHANGEOVER: 7,  # found on demand, or at a periodic transfer test
    ROLE_PROTECTION: 8,  # a fail-to-trip is hidden until a fault or proof test
    ROLE_COMMON_CAUSE: 3,  # the shock announces itself, its cause may not
}
DETECTION_DEFAULT = 5

# The redundancy.py scenario kind that adds an N+1 for a SPOF of this role.
RECOMMENDATION_KIND: dict[str, str] = {
    ROLE_GENERATION: "n1_generation",
    ROLE_STORAGE: "parallel_storage",
    ROLE_CONVERSION: "n1_conversion",
}
_RECOMMENDATION_TEXT: dict[str, str] = {
    "n1_generation": "add an N+1 generating unit",
    "parallel_storage": "add a parallel storage train",
    "n1_conversion": "add an N+1 conversion unit",
}
_COMMON_CAUSE_RECOMMENDATION = (
    "separate the shared cause (a diverse supply, segregated switchgear or cooling) "
    "so one event cannot take down every leg"
)
_GENERIC_RECOMMENDATION = (
    "add a parallel path (N+1) so this element is no longer a single point of failure"
)


# The worksheet's columns, in order: the UI grid and the xlsx both read this.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("name", "Element"),
    ("role", "Role"),
    ("failure_mode", "Failure mode"),
    ("effect", "Effect"),
    ("spof", "Single point of failure"),
    ("lowest_cut_order", "Lowest cut-set order"),
    ("occurrence_per_year", "Occurrence (per year)"),
    ("severity_eur", "Severity (€)"),
    ("detection", "Detection (1 to 10)"),
    ("criticality_eur_per_year", "Criticality €/yr"),
    (
        "sweep_criticality_eur_per_year",
        "Criticality from the contingency sweep (€ per year)",
    ),
    ("sweep_criticality_basis", "Contingency sweep basis"),
    ("recommendation", "Recommendation"),
)


# GK A F4: what the € figure claims, said with it.
CRITICALITY_BASIS = "annualised_upper_bound"
CRITICALITY_BASIS_TEXT = (
    "annualised upper bound: full critical peak lost for the expected outage hours"
)


CRITICALITY_FORMULA_TEXT = (
    "(availability with the element never failing − availability) × "
    f"{HOURS_PER_YEAR:g} h × the critical peak × VoLL"
)


def worksheet_cells(row: Mapping) -> list:
    """One row's cells under ``COLUMNS``, as the UI shows them: a flag reads
    Yes or No; None stays None (the writer marks it not established)."""
    out = []
    for key, _label in COLUMNS:
        v = row.get(key)
        out.append(("Yes" if v else "No") if isinstance(v, bool) else v)
    return out


def shock_name(group: str) -> str:
    return f"{group} (common-cause shock)"


def changeover_name(b: Standby) -> str:
    return f"{b.name} changeover"


# ── Lowest cut-set orders ────────────────────────────────────────────────
#
# A cut set that holds an element, and needs it, is a set of failures with which
# the supply is down with the element failed and up without it. The smallest one
# is minimal: dropping what it does not need would make it smaller. So the order
# is one plus the fewest OTHER failures that bring the diagram into that state,
# and a block's fewest follow from its children's.
#
# What a block is, with the other failures: up either way, down only with the
# element failed, or down either way.
UP, WITH_IT, DOWN = 0, 1, 2
# More failures than any order asked for: the state is out of reach.
_NEVER = 1_000


def _view(b, shocks: Mapping[str, tuple]) -> tuple:
    """``b`` as nested tuples: ``("leaf", name, its shocks)``, or ``(kind,
    limit, ((child, weight), ...))``, down when the weights of the children
    that are down reach the limit (``"count"``) or exceed it (``"capacity"``)."""
    if isinstance(b, Component):
        return ("leaf", b.name, frozenset(shocks.get(b.name, ())))
    if isinstance(b, Standby):
        # The changeover matters only with the primary down: {primary,
        # changeover}, never a SPOF on its own (GK A F1). common_cause refuses
        # standby members.
        spare = ("leaf", b.spare.name, frozenset())
        if b.switch_failure_prob > 0:
            changeover = ("leaf", changeover_name(b), frozenset())
            spare = ("count", 1, ((spare, 1), (changeover, 1)))
        return ("count", 2, ((("leaf", b.primary.name, frozenset()), 1), (spare, 1)))
    children = tuple(_view(c, shocks) for c in b.children)
    need = _failures_needed(b)
    if need is not None:
        return ("count", need, tuple((c, 1) for c in children))
    caps = [rbd.capacity_mw(c) for c in b.children]
    return ("capacity", _to_spare(b), tuple(zip(children, caps)))


def _to_spare(b) -> float:
    """The capacity a capacity k-of-n can lose and still be up."""
    return sum(rbd.capacity_mw(c) for c in b.children) - b.threshold_mw + rbd.MW_TOL


def _failures_needed(b) -> int | None:
    """How many failing children fail ``b``; None when it depends on which."""
    if isinstance(b, Series):
        return 1
    if isinstance(b, Parallel):
        return len(b.children)
    if b.k is not None:
        return len(b.children) - b.k + 1
    # Short with every unit up: each unit reads as a single point of failure.
    return 1 if _to_spare(b) < 0 else None


def _leaves(view: tuple) -> list[str]:
    if view[0] == "leaf":
        return [view[1]]
    return [name for child, _w in view[2] for name in _leaves(child)]


def _around(view: tuple, element: str) -> tuple:
    """``view`` as ``element`` sees it: every other name dropped and equal
    children counted once, so that alike elements give equal views."""
    if view[0] == "leaf":
        return ("leaf", view[1] == element, view[2])
    kids = Counter((_around(child, element), w) for child, w in view[2])
    return (view[0], view[1], frozenset(kids.items()))


def _reach(view: tuple, element: str, down: frozenset, budget: int) -> tuple:
    """The fewest other failures that bring the block ``UP``, ``WITH_IT`` and
    ``DOWN``, with the shocks ``down`` having happened; ``_NEVER`` past
    ``budget``.

    With no other failure every child is in one state, its resting state, at no
    cost. Moving a child to another state costs at least one failure, so within
    a budget of two at most two children move: trying none, each one and each
    pair covers everything. A larger budget would need larger combinations."""
    if budget > 2:
        raise ValueError(f"a budget of {budget} failures needs more than pairs")
    if view[0] == "leaf":
        _kind, itself, shocks = view
        if shocks & down:
            out = (_NEVER, _NEVER, 0)
        elif itself or element in shocks:
            # A member of the shock can fail on its own too, but that only
            # brings the supply closer to being down either way: never needed.
            out = (_NEVER, 0, _NEVER)
        else:
            out = (0, _NEVER, 1)
        return out
    kind, limit, children = view
    fails = partial(le if kind == "count" else lt, limit)
    # What is lost without the element failed, and with it.
    without = with_it = 0.0
    moves: list[tuple] = []  # (more lost without, more lost with, cost, child)
    first = 0
    for (child, w), count in children:
        cost = _reach(child, element, down, budget)
        lost = {UP: (0.0, 0.0), WITH_IT: (0.0, w), DOWN: (w, w)}
        rest = cost.index(0)
        without += count * lost[rest][0]
        with_it += count * lost[rest][1]
        for state in (UP, WITH_IT, DOWN):
            if state != rest and cost[state] <= budget:
                more = [lost[state][i] - lost[rest][i] for i in (0, 1)]
                # Of equal children no more than two can move.
                for i in range(min(count, 2)):
                    moves.append((*more, cost[state], first + i))
        first += count
    fewest = [_NEVER] * 3

    def note(lost_without, lost_with, costs) -> None:
        is_down = fails(lost_without)
        only_with = fails(lost_with) & ~is_down
        for state, there in (
            (UP, ~(is_down | only_with)),
            (WITH_IT, only_with),
            (DOWN, is_down),
        ):
            if there.any():
                fewest[state] = min(fewest[state], int(costs[there].min()))

    note(np.array([without]), np.array([with_it]), np.array([0]))
    if moves:
        x, y, cost, child = (np.array(c) for c in zip(*moves))
        note(without + x, with_it + y, cost)
        if budget == 2 and _NEVER in fewest:  # a pair costs two, never less
            single = cost == 1
            x, y, child = x[single], y[single], child[single]
            for i in range(len(x)):
                other = child[i + 1 :] != child[i]
                xs, ys = x[i + 1 :][other], y[i + 1 :][other]
                note(without + x[i] + xs, with_it + y[i] + ys, np.full(len(xs), 2))
                if _NEVER not in fewest:
                    break
    return tuple(fewest)


def lowest_orders(
    b, max_order: int = MAX_ORDER, *, shocks: Mapping[str, tuple] | None = None
) -> dict[str, int]:
    """``{element: the size of the smallest minimal cut set that holds it}``,
    exact, for every element with one of at most ``max_order``. Elements are
    component names, each standby's ``changeover_name`` when its changeover can
    fail, and the shock names ``shocks`` maps members to: a member is down when
    it fails on its own or one of its shocks happens."""
    if not 1 <= max_order <= MAX_ORDER:
        raise ValueError(f"max_order must be 1 to {MAX_ORDER}, not {max_order}")
    rbd.validate(b)
    view = _view(b, shocks or {})
    events = sorted({s for own in (shocks or {}).values() for s in own})
    out: dict[str, int] = {}
    known: dict = {}  # alike elements have equal orders
    for name in [*_leaves(view), *events]:
        around = _around(view, name)
        key = (around, name if name in events else None)
        if key not in known:
            others = [s for s in events if s != name]
            known[key] = min(
                1
                + size
                + _reach(around, name, frozenset(some), max_order - 1 - size)[WITH_IT]
                for size in range(max_order)
                for some in itertools.combinations(others, size)
            )
        if known[key] <= max_order:
            out[name] = known[key]
    return out


# A capacity k-of-n up to this wide has every combination of its units looked
# at (2^12 at most) to tell whether a minimal shortfall needs more than
# ``max_order`` elements; a wider one reads as if one did. With shared shocks
# the width is 14.
EXACT_WIDTH = 12
EXACT_WIDTH_SHARED = 14


def _largest_cut(b, max_order: int, width: int) -> float:
    """The size of the largest minimal cut set of ``b``, shocks aside (one never
    makes a set larger); ``math.inf`` once ``b`` or a block in it has one above
    ``max_order``, or may have."""
    if isinstance(b, Component):
        return 1
    sizes = [_largest_cut(c, max_order, width) for c in rbd._children(b)]
    by_capacity = isinstance(b, KofN) and b.k is None
    if math.inf in sizes or (by_capacity and len(sizes) > width):
        return math.inf
    need = len(sizes) if isinstance(b, Standby) else _failures_needed(b)
    if need is not None:
        largest = sum(sorted(sizes)[-need:])
    else:
        caps = [rbd.capacity_mw(c) for c in b.children]
        spare = _to_spare(b)
        largest = 0
        for n in range(1, len(sizes) + 1):
            for some in itertools.combinations(range(len(sizes)), n):
                lost = [caps[i] for i in some]
                if sum(lost) > spare >= sum(lost) - min(lost):  # short, and minimal
                    largest = max(largest, sum(sizes[i] for i in some))
    return largest if largest <= max_order else math.inf


# ── Criticality ──────────────────────────────────────────────────────────


def _perfect(b, element: str):
    """``b`` with ``element`` (a component or a changeover) never failing."""
    if isinstance(b, Component):
        if b.name != element:
            return b
        # A fail-closed unit (q = 1) has no MTTR; a perfect one needs none,
        # but the closed form's validation asks a q < 1 unit for one.
        mttr = b.mttr_hours if math.isfinite(b.mttr_hours) else 1.0
        return dataclasses.replace(b, q=0.0, mttr_hours=mttr)
    if isinstance(b, Standby):
        return dataclasses.replace(
            b,
            primary=_perfect(b.primary, element),
            spare=_perfect(b.spare, element),
            switch_failure_prob=(
                0.0 if changeover_name(b) == element else b.switch_failure_prob
            ),
        )
    return dataclasses.replace(
        b, children=tuple(_perfect(c, element) for c in b.children)
    )


def _avail(tree, events) -> float:
    """The closed form with the shared events summed out (``common_cause``);
    with no events it is ``rbd.availability``."""
    a = common_cause.conditional_availability(tree, tuple(events), frozenset())
    return min(1.0, max(0.0, a))


def improvement_potential(b, element: str, events=()) -> float:
    """``A(element perfect) − A``: the availability the element costs. With
    ``events`` (``common_cause.split_tree``'s), ``b`` is the split tree and
    an element may be an event, made perfect by dropping it."""
    base = _avail(b, events)
    if any(e.name == element for e in events):
        better = _avail(b, [e for e in events if e.name != element])
    else:
        better = _avail(_perfect(b, element), events)
    return max(0.0, better - base)


# ── Worksheet rows ───────────────────────────────────────────────────────


def _parents(b, parent: str | None, out: dict) -> None:
    if isinstance(b, Component):
        out[b.name] = parent
        return
    for c in rbd._children(b):
        _parents(c, b.name, out)


def _standby_members(b, out: dict) -> None:
    if isinstance(b, Standby):
        out[b.spare.name] = b
        out[changeover_name(b)] = b
    for c in rbd._children(b):
        _standby_members(c, out)


def _plain(block: str) -> str:
    """A block's name without the trailing ``(source id)`` that bop.py adds,
    with underscores read as spaces (as the app's asset labels do)."""
    return (re.sub(r"\s*\([^()]*\)$", "", block) or block).replace("_", " ")


def _occurrence(c: Component) -> float | None:
    """Failures per year; None for a unit with no outage data (q = 1)."""
    if c.q >= 1.0 or not math.isfinite(c.mttr_hours):
        return None
    lam, _mu = rbd._rates(c)
    return lam * HOURS_PER_YEAR


def fmeca_rows(
    model,
    *,
    critical_peak_mw: float,
    voll_eur_per_mwh: float | None,
    roles: Mapping[str, str] | None = None,
    groups=(),
    max_order: int = MAX_ORDER,
) -> list[dict]:
    """One FMECA row per failure mode of the diagram (each component, each
    standby changeover that can fail, and each common-cause group's shock),
    ranked by criticality (€ per year), highest first, then by name.
    ``model`` is an ``rbd.RBDModel`` or a block; ``roles`` maps a component
    name to a ``ROLE_*``; ``groups`` are ``common_cause.CommonCauseGroup``s,
    whose members then fail on their own at (1−β)λ; ``voll_eur_per_mwh``
    None or ≤ 0 leaves every € figure None. ``fmeca_table`` adds whether a
    cut set was left out above ``max_order``."""
    return fmeca_table(
        model,
        critical_peak_mw=critical_peak_mw,
        voll_eur_per_mwh=voll_eur_per_mwh,
        roles=roles,
        groups=groups,
        max_order=max_order,
    )["rows"]


def fmeca_table(
    model,
    *,
    critical_peak_mw: float,
    voll_eur_per_mwh: float | None,
    roles: Mapping[str, str] | None = None,
    groups=(),
    max_order: int = MAX_ORDER,
) -> dict:
    """``{"rows", "truncated", "max_order"}``: ``fmeca_rows``' rows, and
    whether any cut set above ``max_order`` was left out (a row with no cut
    set within the order then reads ``lowest_cut_order`` ``">N"``)."""
    root = model.root if isinstance(model, rbd.RBDModel) else model
    rbd.validate(root)
    tree, events = common_cause.split_tree(root, groups)
    shocks: dict[str, tuple] = {}
    for e in events:
        for m in e.members:
            shocks[m] = (*shocks.get(m, ()), shock_name(e.name))
    events = tuple(dataclasses.replace(e, name=shock_name(e.name)) for e in events)
    lowest = lowest_orders(root, max_order, shocks=shocks)
    width = EXACT_WIDTH_SHARED if shocks else EXACT_WIDTH
    truncated = _largest_cut(root, max_order, width) > max_order
    parents: dict = {}
    _parents(root, None, parents)
    standby: dict = {}
    _standby_members(root, standby)
    roles = dict(roles or {})
    priced = voll_eur_per_mwh is not None and float(voll_eur_per_mwh) > 0
    eur_per_avail = (
        HOURS_PER_YEAR * float(critical_peak_mw) * float(voll_eur_per_mwh)
        if priced
        else None
    )

    # name, role, mode, occurrence per year, parent block
    elements: list[tuple[str, str, str, float | None, str | None]] = []
    for c in rbd.components(tree):
        if c.name in standby:
            role, mode = ROLE_STANDBY_SPARE, "fails to start or run on demand"
        else:
            role, mode = (
                roles.get(c.name, ROLE_BALANCE_OF_PLANT),
                "forced outage in service",
            )
        elements.append((c.name, role, mode, _occurrence(c), parents.get(c.name)))
        if c.name in standby and standby[c.name].switch_failure_prob > 0:
            sb = standby[c.name]
            lam1 = _occurrence(sb.primary)
            elements.append(
                (
                    changeover_name(sb),
                    ROLE_CHANGEOVER,
                    "changeover fails on demand",
                    None if lam1 is None else lam1 * float(sb.switch_failure_prob),
                    sb.name,
                )
            )
    for e in events:
        lam, _mttr = common_cause._rates(e)
        elements.append(
            (
                e.name,
                ROLE_COMMON_CAUSE,
                "common-cause shock",
                lam * HOURS_PER_YEAR,
                None,
            )
        )

    rows: list[dict] = []
    for name, role, mode, occ, parent in elements:
        order = lowest.get(name)
        spof = order == 1
        ip = improvement_potential(tree, name, events)
        crit = ip * eur_per_avail if priced else None
        block = _plain(parent or root.name)
        if spof:
            effect = "Loss of supply to the critical load."
        elif order is None:
            effect = (
                f"Loss of redundancy in {block}: no cut of {max_order} failures "
                "or fewer. Larger ones were not checked."
                if truncated
                else "No effect on supply at peak load: in no minimal cut set."
            )
        else:
            more = (
                "one more failure cuts"
                if order == 2
                else f"{order - 1} more failures cut"
            )
            effect = f"Loss of redundancy in {block}: {more} supply."
        kind = RECOMMENDATION_KIND.get(role) if spof else None
        if not spof:
            recommendation = None
        elif kind:
            recommendation = _RECOMMENDATION_TEXT[kind]
        elif role == ROLE_COMMON_CAUSE:
            recommendation = _COMMON_CAUSE_RECOMMENDATION
        else:
            recommendation = _GENERIC_RECOMMENDATION
        rows.append(
            {
                "mode_id": f"rbd:{name}:{mode}",
                "name": name,
                "role": role,
                "failure_mode": mode,
                "effect": effect,
                "parent_block": parent,
                "lowest_cut_order": (
                    f">{max_order}" if order is None and truncated else order
                ),
                "spof": spof,
                "occurrence_per_year": occ,
                "severity_eur": crit / occ if crit is not None and occ else None,
                "detection": DETECTION.get(role, DETECTION_DEFAULT),
                "unavailability_contribution": ip,
                "criticality_eur_per_year": crit,
                "criticality_basis": CRITICALITY_BASIS,
                "redundancy_scenario": kind,
                "recommendation": recommendation,
            }
        )
    rows.sort(key=lambda r: (-(r["unavailability_contribution"]), r["name"]))
    return {
        "rows": rows,
        "truncated": truncated,
        "max_order": int(max_order),
        # The search is exact, so nothing caps it; the readers' key stays.
        "capped": False,
    }
