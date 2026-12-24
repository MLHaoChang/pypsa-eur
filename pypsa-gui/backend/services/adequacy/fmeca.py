"""
FMECA worksheet rows from a reliability-block diagram (issue 16).

Spec: ``.scratch/dc-template-study-chain/spec.md`` stage 4 (RAM): "the RBD
and FMECA tables", the SPOF list and redundancy findings. Generic method
(IEC 60812 FMECA; Billinton & Allan, *Reliability Evaluation of Engineering
Systems*, ch. 5 and 9):

* **Minimal cut sets** (``minimal_cut_sets``) of the ``rbd`` tree, by the
  top-down (MOCUS) expansion: a series block fails when any child fails (the
  union of the children's cut sets), a parallel block when all children fail,
  a k-of-n block when n−k+1 children fail, its capacity form when the failed
  children leave less than ``threshold_mw``, and a standby block when both
  units fail, or when the primary fails and the changeover fails on demand
  (the changeover is the pseudo-element ``changeover_name``, so it is never
  a SPOF on its own). A cut set of order 1 is a **single point of failure**
  (SPOF). Sets above ``MAX_ORDER`` are left out and the table says so
  (``truncated``; a row with no set within the order reads ``">N"``); the
  SPOF flag and the ranking do not depend on the cap.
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
from collections.abc import Mapping

from services.adequacy import common_cause, rbd
from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.rbd import Component, Parallel, Series, Standby

# Cut sets above this order are not enumerated: a SPOF is order 1 and the
# worksheet reports the lowest order each element is in, so a cap keeps a
# large fleet's combinations bounded without changing either.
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


# ── Minimal cut sets ─────────────────────────────────────────────────────


class _Truncation:
    """Set when a cut set above ``max_order`` was left out (GK A F2)."""

    def __init__(self) -> None:
        self.hit = False
        # Blocks whose walk stopped at ``MAX_COMBINATIONS``: a cut set within
        # the order may be among the combinations not visited (GK A NOT OK 1),
        # so their elements' lowest order is not established.
        self.capped: set[str] = set()


def _minimise(sets) -> list[frozenset]:
    """Drop duplicates and every set that holds another one."""
    out: list[frozenset] = []
    for s in sorted(set(sets), key=lambda x: (len(x), sorted(x))):
        if not any(o <= s for o in out):
            out.append(s)
    return out


def _product(
    groups: list[list[frozenset]], max_order: int, t: _Truncation
) -> list[frozenset]:
    """Every union of one cut set per group, up to ``max_order`` elements."""
    acc = [frozenset()]
    for g in groups:
        nxt = []
        for a in acc:
            for s in g:
                u = a | s
                if len(u) <= max_order:
                    nxt.append(u)
                else:
                    t.hit = True
        acc = nxt
        if not acc:
            break
    return acc


# With shared shocks a large set of failing children can still give a small
# cut set (the shock repeats), so their combinations are walked, this many at
# most per block; past it the walk stops and the truncation is disclosed.
MAX_COMBINATIONS = 20_000
# A row's ``lowest_cut_order`` when a capped walk may have missed a set.
NOT_ESTABLISHED = "not established"
# A capacity k-of-n this wide or narrower is walked at every size (2^12
# subsets at most), so its truncation flag is exact: it is set only when a
# minimal shortfall really needs more than ``max_order`` elements.
EXACT_WIDTH = 12


def _failing_children(b, max_order: int, t: _Truncation, deep: bool) -> list[tuple]:
    """The minimal sets of child indices whose failure fails ``b``. Without
    shocks (``deep`` False) every element name is distinct, so more than
    ``max_order`` failing children cannot give a cut set within the order: a
    k-of-n needing them is not walked, and a capacity k-of-n wider than
    ``EXACT_WIDTH`` is walked only to ``max_order``. With shocks, every size
    is walked up to ``MAX_COMBINATIONS`` (``_single_shocks`` keeps the SPOFs
    exact past it). Every skipped walk sets the truncation flag."""
    n = len(b.children)
    if isinstance(b, Parallel) or b.k is not None:
        need = n if isinstance(b, Parallel) else n - b.k + 1
        if need > max_order and not deep:
            t.hit = True
            return []
        if math.comb(n, need) > MAX_COMBINATIONS:
            t.hit = True
            t.capped.add(b.name)
            return []
        return list(itertools.combinations(range(n), need))
    caps = [rbd.capacity_mw(c) for c in b.children]
    total = sum(caps)
    found: list[tuple] = []
    walked = 0
    limit = n if (deep or n <= EXACT_WIDTH) else max_order
    for size in range(1, limit + 1):
        for combo in itertools.combinations(range(n), size):
            walked += 1
            if walked > MAX_COMBINATIONS:
                t.hit = True
                t.capped.add(b.name)
                return found
            if any(set(f) <= set(combo) for f in found):
                continue
            if total - sum(caps[i] for i in combo) < b.threshold_mw - rbd.MW_TOL:
                found.append(combo)
    if limit < n:
        # Sets larger than the order were not looked at: disclose, never
        # claim there are none.
        t.hit = True
    return found


def _cuts(b, max_order: int, t: _Truncation, deep: bool = False) -> list[frozenset]:
    if isinstance(b, Component):
        return [frozenset({b.name})]
    if isinstance(b, Series):
        return _minimise(s for c in b.children for s in _cuts(c, max_order, t, deep))
    if isinstance(b, Standby):
        # The changeover matters only with the primary down: {primary,
        # changeover}, never a SPOF on its own (GK A F1).
        primary = _cuts(b.primary, max_order, t, deep)
        out = _product([primary, _cuts(b.spare, max_order, t, deep)], max_order, t)
        if b.switch_failure_prob > 0:
            out += _product([primary, [frozenset({changeover_name(b)})]], max_order, t)
        return _minimise(out)
    if rbd.sums_parts(b):
        return _part_cuts(b, max_order, t)
    child = [_cuts(c, max_order, t, deep) for c in b.children]
    out: list[frozenset] = []
    for combo in _failing_children(b, max_order, t, deep):
        out += _product([child[i] for i in combo], max_order, t)
    if deep:
        out += _single_shocks(b, child)
    return _minimise(out)


def _elements(b) -> list[str]:
    if isinstance(b, Component):
        return [b.name]
    own = (
        [changeover_name(b)]
        if isinstance(b, Standby) and b.switch_failure_prob > 0
        else []
    )
    return own + [x for c in rbd._children(b) for x in _elements(c)]


def _up_without(b, down: frozenset) -> bool:
    """Is the block up with exactly the elements ``down`` failed?"""
    if isinstance(b, Component):
        return b.name not in down
    if isinstance(b, Standby):
        return b.primary.name not in down or not (
            b.spare.name in down or changeover_name(b) in down
        )
    if rbd.sums_parts(b):
        given = sum(_mw_without(c, down) for c in b.children)
        return given >= b.threshold_mw - rbd.MW_TOL
    up = [_up_without(c, down) for c in b.children]
    if isinstance(b, Series):
        return all(up)
    return not _fails(b, {i for i, x in enumerate(up) if not x})


def _mw_without(b, down: frozenset) -> float:
    if not rbd.gives_part(b):
        return rbd.capacity_mw(b) if _up_without(b, down) else 0.0
    if isinstance(b, Series):
        if not all(_up_without(c, down) for c in b.children if not rbd.gives_part(c)):
            return 0.0
        given = min(_mw_without(c, down) for c in b.children if rbd.gives_part(c))
    else:
        given = sum(_mw_without(c, down) for c in b.children)
    return min(given, rbd.capacity_mw(b))


def _part_cuts(b, max_order: int, t: _Truncation) -> list[frozenset]:
    """The cut sets of a block whose children can give part of their MW, found on
    the elements themselves (a shared shock is one element), smallest first."""
    names = sorted(set(_elements(b)))
    exact = len(names) <= EXACT_WIDTH
    found: list[frozenset] = []
    walked = 0
    for size in range(1, (len(names) if exact else max_order) + 1):
        for combo in itertools.combinations(names, size):
            walked += 1
            if walked > MAX_COMBINATIONS:
                t.hit = True
                t.capped.add(b.name)
                return found
            down = frozenset(combo)
            if any(o <= down for o in found) or _up_without(b, down):
                continue
            if size > max_order:
                t.hit = True
                return found
            found.append(down)
    if not exact and max_order < len(names):
        t.hit = True
    return found


def _fails(b, down: set) -> bool:
    """Is a parallel or k-of-n block down with the children ``down`` down?"""
    n = len(b.children)
    if isinstance(b, Parallel):
        return len(down) == n
    if b.k is not None:
        return n - len(down) < b.k
    up = sum(rbd.capacity_mw(c) for i, c in enumerate(b.children) if i not in down)
    return up < b.threshold_mw - rbd.MW_TOL


def _single_shocks(b, child: list[list[frozenset]]) -> list[frozenset]:
    """The order-1 cut sets a shared shock gives a block by taking down
    enough of its children, found directly so that no combination cap can
    hide one (GK A F2: SPOF stays exact; F3)."""
    legs: dict[str, set] = {}
    for i, sets in enumerate(child):
        for st in sets:
            if len(st) == 1:
                legs.setdefault(next(iter(st)), set()).add(i)
    return [frozenset({x}) for x, down in legs.items() if _fails(b, down)]


def _shock_tree(b, shocks: Mapping[str, tuple]):
    """``b`` with each common-cause member ``c`` read as Series(c, its
    shocks): it is down when it fails on its own OR a shock happens. A shock
    then appears under several blocks, which the expansion handles by name
    (a parallel block of one group's members yields the shock alone)."""
    if not shocks:
        return b
    if isinstance(b, Component):
        if b.name not in shocks:
            return b
        legs = (b, *(Component(x, 0.0, 1.0) for x in shocks[b.name]))
        return Series(b.name, legs, capacity_mw=b.capacity_mw)
    if isinstance(b, Standby):
        return b  # common_cause refuses standby members
    return dataclasses.replace(
        b, children=tuple(_shock_tree(c, shocks) for c in b.children)
    )


def cut_sets(
    b, max_order: int = MAX_ORDER, *, shocks: Mapping[str, tuple] | None = None
) -> tuple[list[frozenset], bool]:
    """``(minimal cut sets up to max_order elements, lowest order first;
    whether any set above the order was left out)``. Elements are component
    names, each standby's ``changeover_name`` when its changeover can fail,
    and the shock names ``shocks`` maps members to."""
    if max_order < 1:
        raise ValueError("max_order must be at least 1")
    sets, t = _walk(b, max_order, shocks)
    return sets, t.hit


def _walk(b, max_order: int, shocks: Mapping[str, tuple] | None):
    rbd.validate(b)
    t = _Truncation()
    sets = _cuts(_shock_tree(b, shocks or {}), int(max_order), t, deep=bool(shocks))
    return sets, t


def _names_under(b, capped: set[str], inside: bool, out: set[str]) -> None:
    """Every element name (components, changeovers) under a block in ``capped``."""
    inside = inside or (not isinstance(b, Component) and b.name in capped)
    if isinstance(b, Component):
        if inside:
            out.add(b.name)
        return
    if inside and isinstance(b, Standby):
        out.add(changeover_name(b))
    for c in rbd._children(b):
        _names_under(c, capped, inside, out)


def minimal_cut_sets(b, max_order: int = MAX_ORDER) -> list[frozenset]:
    """The minimal cut sets of block ``b`` up to ``max_order`` elements,
    lowest order first (``cut_sets`` also says whether any was left out)."""
    return cut_sets(b, max_order)[0]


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
    sets, t = _walk(root, max_order, shocks)
    truncated = t.hit
    # Elements under a capped walk: an order-1 set is still exact (every
    # single failure is walked before any cap), any other order is not.
    unsure: set[str] = set()
    _names_under(root, t.capped, False, unsure)
    unsure |= {s for m, ss in shocks.items() if m in unsure for s in ss}
    lowest: dict[str, int] = {}
    for st in sets:
        for x in st:
            lowest[x] = min(lowest.get(x, len(st)), len(st))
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
        open_order = name in unsure and order != 1
        if open_order:
            order = None
        spof = order == 1
        ip = improvement_potential(tree, name, events)
        crit = ip * eur_per_avail if priced else None
        block = _plain(parent or root.name)
        if spof:
            effect = "Loss of supply to the critical load."
        elif open_order:
            effect = (
                f"Loss of redundancy in {block}: its smallest cut was not "
                f"established. The search stopped at {MAX_COMBINATIONS:,} "
                "combinations."
            )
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
                    order
                    if order is not None
                    else (
                        NOT_ESTABLISHED
                        if open_order
                        else (f">{max_order}" if truncated else None)
                    )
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
        "capped": bool(t.capped),
    }
