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
  (the changeover is the pseudo-element ``changeover_name``). A cut set of
  order 1 is a **single point of failure** (SPOF).
* **Criticality, € per year** (POLISH-PW-2 label) is the expected unserved
  energy cost the failure mode adds: the system availability gained if the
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
from collections.abc import Mapping

from services.adequacy import rbd
from services.adequacy.metrics import HOURS_PER_YEAR
from services.adequacy.rbd import Component, KofN, Parallel, Series, Standby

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

# Generic detection ratings, 1 = certain to be detected before it matters,
# 10 = cannot be detected before the demand finds it.
DETECTION: dict[str, int] = {
    ROLE_GENERATION: 2,  # a running unit's trip is alarmed at once
    ROLE_STORAGE: 2,
    ROLE_CONVERSION: 2,
    ROLE_BRANCH: 2,  # a branch trip is seen by protection and SCADA
    ROLE_BALANCE_OF_PLANT: 4,  # auxiliaries: alarmed, but often as a symptom
    ROLE_STANDBY_SPARE: 7,  # an idle spare's fault is found at the start
    ROLE_CHANGEOVER: 7,  # found on demand, or at a periodic transfer test
    ROLE_PROTECTION: 8,  # a fail-to-trip is hidden until a fault or proof test
}
DETECTION_DEFAULT = 5

# The redundancy.py scenario kind that adds an N+1 for a SPOF of this role.
RECOMMENDATION_KIND: dict[str, str] = {
    ROLE_GENERATION: "n1_generation",
    ROLE_STORAGE: "parallel_storage",
    ROLE_CONVERSION: "n1_conversion",
}
_RECOMMENDATION_TEXT: dict[str, str] = {
    "n1_generation": "add an N+1 generating unit (redundancy scenario n1_generation)",
    "parallel_storage": "add a parallel storage train (redundancy scenario parallel_storage)",
    "n1_conversion": "add an N+1 conversion unit (redundancy scenario n1_conversion)",
}
_GENERIC_RECOMMENDATION = "add a parallel path (N+1) so this element is no longer a single point of failure"


# The worksheet's columns, in order: the UI grid and the xlsx both read this.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("name", "Element"),
    ("role", "Role"),
    ("failure_mode", "Failure mode"),
    ("effect", "Effect"),
    ("spof", "SPOF"),
    ("lowest_cut_order", "Lowest cut-set order"),
    ("occurrence_per_year", "Occurrence (/yr)"),
    ("severity_eur", "Severity (€)"),
    ("detection", "Detection (1–10)"),
    ("criticality_eur_per_year", "Criticality €/yr"),
    ("sweep_criticality_eur_per_year", "Contingency sweep criticality €/yr"),
    ("recommendation", "Recommendation"),
)


def changeover_name(b: Standby) -> str:
    return f"{b.name} changeover"


# ── Minimal cut sets ─────────────────────────────────────────────────────


def _minimise(sets) -> list[frozenset]:
    """Drop duplicates and every set that holds another one."""
    out: list[frozenset] = []
    for s in sorted(set(sets), key=lambda x: (len(x), sorted(x))):
        if not any(o <= s for o in out):
            out.append(s)
    return out


def _product(groups: list[list[frozenset]], max_order: int) -> list[frozenset]:
    """Every union of one cut set per group, up to ``max_order`` elements."""
    acc = [frozenset()]
    for g in groups:
        acc = [a | s for a in acc for s in g if len(a | s) <= max_order]
        if not acc:
            break
    return acc


def _failing_children(b) -> list[tuple]:
    """The minimal sets of child indices whose failure fails ``b``."""
    n = len(b.children)
    if isinstance(b, Parallel):
        return [tuple(range(n))]
    if b.k is not None:
        return list(itertools.combinations(range(n), n - b.k + 1))
    caps = [rbd.capacity_mw(c) for c in b.children]
    total = sum(caps)
    found: list[tuple] = []
    for size in range(1, n + 1):
        for combo in itertools.combinations(range(n), size):
            if any(set(f) <= set(combo) for f in found):
                continue
            if total - sum(caps[i] for i in combo) < b.threshold_mw - rbd.MW_TOL:
                found.append(combo)
    return found


def _cuts(b, max_order: int) -> list[frozenset]:
    if isinstance(b, Component):
        return [frozenset({b.name})]
    if isinstance(b, Series):
        return _minimise(s for c in b.children for s in _cuts(c, max_order))
    if isinstance(b, Standby):
        primary = _cuts(b.primary, max_order)
        out = _product([primary, _cuts(b.spare, max_order)], max_order)
        if b.switch_failure_prob > 0:
            out += _product([primary, [frozenset({changeover_name(b)})]], max_order)
        return _minimise(out)
    child = [_cuts(c, max_order) for c in b.children]
    out: list[frozenset] = []
    for combo in _failing_children(b):
        if len(combo) > max_order:
            continue
        out += _product([child[i] for i in combo], max_order)
    return _minimise(out)


def minimal_cut_sets(b, max_order: int = MAX_ORDER) -> list[frozenset]:
    """The minimal cut sets of block ``b`` up to ``max_order`` elements,
    lowest order first. Elements are component names, plus each standby's
    ``changeover_name`` when its changeover can fail."""
    if max_order < 1:
        raise ValueError("max_order must be at least 1")
    rbd.validate(b)
    return _cuts(b, int(max_order))


# ── Criticality ──────────────────────────────────────────────────────────


def _perfect(b, element: str):
    """``b`` with ``element`` (a component or a changeover) never failing."""
    if isinstance(b, Component):
        return dataclasses.replace(b, q=0.0) if b.name == element else b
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


def improvement_potential(b, element: str) -> float:
    """``A(element perfect) − A``: the availability the element costs."""
    base = rbd.availability(b)
    return max(0.0, rbd.availability(_perfect(b, element)) - base)


# ── Worksheet rows ───────────────────────────────────────────────────────


def _parents(b, parent: str | None, out: dict) -> None:
    if isinstance(b, Component):
        out[b.name] = parent
        return
    if isinstance(b, Standby):
        out[changeover_name(b)] = b.name
    for c in rbd._children(b):
        _parents(c, b.name, out)


def _standby_members(b, out: dict) -> None:
    if isinstance(b, Standby):
        out[b.spare.name] = b
        out[changeover_name(b)] = b
    for c in rbd._children(b):
        _standby_members(c, out)


def _occurrence(c: Component) -> float:
    if not (math.isfinite(c.q) and math.isfinite(c.mttr_hours)):
        return math.nan
    lam, _mu = rbd._rates(c)
    return lam * HOURS_PER_YEAR


def fmeca_rows(
    model,
    *,
    critical_peak_mw: float,
    voll_eur_per_mwh: float | None,
    roles: Mapping[str, str] | None = None,
    max_order: int = MAX_ORDER,
) -> list[dict]:
    """One FMECA row per failure mode of the diagram (each component, and each
    standby changeover that can fail), ranked by criticality (€ per year),
    highest first, then by name. ``model`` is an ``rbd.RBDModel`` or a block;
    ``roles`` maps a component name to a ``ROLE_*``; ``voll_eur_per_mwh``
    None or ≤ 0 leaves every € figure None."""
    root = model.root if isinstance(model, rbd.RBDModel) else model
    cuts = minimal_cut_sets(root, max_order)
    lowest: dict[str, int] = {}
    for s in cuts:
        for e in s:
            lowest[e] = min(lowest.get(e, len(s)), len(s))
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

    elements: list[tuple[str, str, str, float]] = []  # name, role, mode, occurrence
    for c in rbd.components(root):
        if c.name in standby:
            role, mode = ROLE_STANDBY_SPARE, "fails to start or run on demand"
        else:
            role, mode = roles.get(c.name, ROLE_BALANCE_OF_PLANT), "forced outage in service"
        elements.append((c.name, role, mode, _occurrence(c)))
        if c.name in standby and standby[c.name].switch_failure_prob > 0:
            sb = standby[c.name]
            lam1 = _occurrence(sb.primary)
            elements.append(
                (
                    changeover_name(sb),
                    ROLE_CHANGEOVER,
                    "changeover fails on demand",
                    lam1 * float(sb.switch_failure_prob),
                )
            )

    rows: list[dict] = []
    for name, role, mode, occ in elements:
        order = lowest.get(name)
        spof = order == 1
        ip = improvement_potential(root, name)
        crit = ip * eur_per_avail if priced else None
        if spof:
            effect = "loss of supply to the critical load"
        else:
            effect = f"loss of redundancy in {parents.get(name) or root.name}"
            if order is not None:
                effect += f" (fails it with {order - 1} more failure{'s' if order > 2 else ''})"
        kind = RECOMMENDATION_KIND.get(role) if spof else None
        rows.append(
            {
                "mode_id": f"rbd:{name}:{mode}",
                "name": name,
                "role": role,
                "failure_mode": mode,
                "effect": effect,
                "parent_block": parents.get(name),
                "lowest_cut_order": order,
                "spof": spof,
                "occurrence_per_year": occ,
                "severity_eur": (
                    crit / occ if crit is not None and occ and math.isfinite(occ) else None
                ),
                "detection": DETECTION.get(role, DETECTION_DEFAULT),
                "unavailability_contribution": ip,
                "criticality_eur_per_year": crit,
                "criticality_basis": "annualised",
                "redundancy_scenario": kind,
                "recommendation": (
                    (_RECOMMENDATION_TEXT[kind] if kind else _GENERIC_RECOMMENDATION)
                    if spof
                    else None
                ),
            }
        )
    rows.sort(key=lambda r: (-(r["unavailability_contribution"]), r["name"]))
    return rows
