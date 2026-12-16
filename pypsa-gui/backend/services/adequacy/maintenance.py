"""
Maintenance windows coupled to failures over a reliability-block diagram:
a failure during maintenance, and a calendar placed away from stress.

Spec: ``.scratch/dc-template-study-chain/issues/15-common-mode-failures-and-maintenance-scenarios.md``;
owner decision DC-CHAIN-D2. Common-cause groups (``common_cause.py``) apply
here too: every function takes the same ``groups``.

**Windows.** A window takes a component out for whole hours ``[start, end)``
of the horizon; a window across the year end is entered as two windows,
``(start, hours)`` and ``(0, end)``. Forced outages stay stationary and
independent of the calendar. The ``ram.Support`` map is a required
argument (``{}`` asserts that no component has any): a component with dated
windows here and planned hours per year in its support is refused, so
planned outage is never counted twice.

**Redundant set.** Two components are redundant to each other when they sit
in different children of one parallel or k-of-n block: the union, over every
such ancestor of a component, of the components of its other children.
Nearest-only would let A1 and B1 of ``Parallel(Parallel(A1, A2),
Parallel(B1, B2))`` share a window unseen.

**Calendar availability** (closed form) is time-weighted over the spans in
which a fixed set of components is out: in each span those components are
held failed and ``common_cause.conditional_availability`` sums the group
events out.

**Failure during maintenance** (``maintenance_overlap``) COUNTS the hours in
which a component is in its window while a forced or group outage takes down
a component of its redundant set that is not itself out on a window, and the
shortfall hours among them (system down). Closed form for the overlap hours
and availability; MC per-draw counts with 95 % bands for all three.

**Placement** (``place_maintenance``) puts each component's window where an
hourly stress series is lowest, never overlapping two members of one group
or two redundant components.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from services.adequacy import common_cause as cc
from services.adequacy import mc, rbd
from services.adequacy.metrics import HOURS_PER_YEAR


class MaintenanceError(ValueError):
    """Windows or placements the module refuses, naming the component.
    ``kind`` is the literal ``error_kind`` a route answers with (DC chain 72
    PR 2a, GK A (55) E1); the message is ``str(exc)``."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def _whole(x) -> bool:
    return isinstance(x, (int, np.integer)) and not isinstance(x, bool)


def redundant_sets(b) -> dict:
    """``{component: the components redundant to it}`` (symmetric): the
    union over every parallel and k-of-n ancestor; empty for a component
    outside all of them."""
    root, _ = cc.diagram_root(b)
    out: dict = {c.name: set() for c in rbd.components(root)}

    def walk(node):
        if isinstance(node, (rbd.Component, rbd.Standby)):
            return
        for child in node.children:
            walk(child)
        if isinstance(node, (rbd.Parallel, rbd.KofN)):
            legs = [{c.name for c in rbd.components(ch)} for ch in node.children]
            for i, leg in enumerate(legs):
                others = set().union(*(x for j, x in enumerate(legs) if j != i))
                for name in leg:
                    out[name] |= others  # symmetric: each leg sees the rest

    walk(root)
    return {name: frozenset(s) for name, s in out.items()}


def _masks(root, windows: Mapping, hours: int, refused: Mapping, support) -> dict:
    """``{component: (hours,) bool}`` of planned outage hours, validated."""
    comps = {c.name for c in rbd.components(root)}
    if not isinstance(support, Mapping):
        raise MaintenanceError(
            "mw_support_invalid",
            "support must be the ram.Support map by component; pass {} to "
            "assert that no component has planned hours per year",
        )
    out = {}
    for name, spans in windows.items():
        if name in refused:
            raise MaintenanceError(
                "mw_component_refused", f"maintenance of {name}: {name} {refused[name]}"
            )
        if name not in comps:
            raise MaintenanceError(
                "mw_component_not_in_diagram",
                f"maintenance window for {name}, not in the diagram",
            )
        s = support.get(name)
        if s is not None and s.planned_hours_per_year > 0.0:
            raise MaintenanceError(
                "mw_support_both",
                f"maintenance of {name}: it has dated windows AND "
                f"{s.planned_hours_per_year} h/yr planned maintenance in its "
                "RAM support; give one, not both",
            )
        mask = np.zeros(hours, dtype=bool)
        for start, end in spans:
            if not (_whole(start) and _whole(end) and 0 <= start < end <= hours):
                raise MaintenanceError(
                    "mw_window_invalid",
                    f"maintenance of {name}: window ({start}, {end}) must be "
                    f"whole hours with 0 <= start < end <= {hours}; a window "
                    "across the year end is two windows",
                )
            if mask[start:end].any():
                raise MaintenanceError(
                    "mw_window_overlap",
                    f"maintenance of {name}: window ({start}, {end}) overlaps "
                    "another of its windows",
                )
            mask[start:end] = True
        out[name] = mask
    return out


@dataclass(frozen=True)
class _Calendar:
    tree: object
    events: tuple
    masks: dict
    redundant: dict
    hours: int


def _hours(hours) -> int:
    """The horizon as whole hours; a float is taken only when integral."""
    ok = _whole(hours) or (
        isinstance(hours, (float, np.floating)) and float(hours).is_integer()
    )
    if not ok or hours < 1:
        raise MaintenanceError(
            "mw_horizon_invalid", f"horizon {hours} h must be a positive whole number"
        )
    return int(hours)


def _calendar(b, windows, groups, hours, support) -> _Calendar:
    hours = _hours(hours)
    root, not_credited = cc.diagram_root(b)
    tree, events = cc.split_tree(b, groups)
    standby = cc.standby_members(root)
    masks = _masks(root, windows, hours, {**not_credited, **standby}, support)
    red = redundant_sets(root)
    for m in masks:
        hidden = sorted(red[m] & standby.keys())
        if hidden:
            raise MaintenanceError(
                "mw_redundant_standby",
                f"maintenance of {m}: its redundant set holds standby block "
                f"members {hidden}, whose outages the overlap count cannot "
                "read yet",
            )
    return _Calendar(tree, events, masks, red, hours)


def _spans(masks: Mapping, hours: int):
    """``(set of components out, hours)`` for each distinct set."""
    names = sorted(masks)
    if not names:
        return [(frozenset(), hours)]
    keys, counts = np.unique(
        np.stack([masks[n] for n in names]).T, axis=0, return_counts=True
    )
    return [
        (frozenset(n for n, k in zip(names, key) if k), int(c))
        for key, c in zip(keys, counts)
    ]


def _all_up(tree, events, names) -> float:
    """P(every component in ``names`` is up on its forced and group chains)."""
    q = {c.name: float(c.q) for c in rbd.components(tree)}
    return sum(
        p * math.prod(1.0 - q[n] for n in names)
        for p, down in cc.event_states(events)
        if not down & names
    )


def _closed_form(cal: _Calendar) -> tuple[float, float]:
    avail = overlap = 0.0
    for out, n_h in _spans(cal.masks, cal.hours):
        avail += cc.conditional_availability(cal.tree, cal.events, out) * n_h
        # A component already out adds nothing by also failing.
        exposed = frozenset().union(*(cal.redundant[m] for m in out)) - out
        if exposed:
            overlap += (1.0 - _all_up(cal.tree, cal.events, exposed)) * n_h
    return float(avail / cal.hours), float(overlap)


def calendar_availability(
    b,
    windows: Mapping,
    groups=(),
    *,
    hours: int = int(HOURS_PER_YEAR),
    support: Mapping,
) -> tuple[float, float]:
    """``(availability, overlap hours)`` over a calendar of planned outages,
    closed form. ``support`` (``ram.Support`` by component, ``{}`` for none) is
    read only to refuse a component given both windows and planned hours per
    year."""
    return _closed_form(_calendar(b, windows, groups, hours, support))


@dataclass(frozen=True)
class Overlap:
    """The failure-during-maintenance case of a calendar.

    ``overlap_h``: hours per horizon in which a component is in its window
    while a forced or group outage has a component of its redundant set
    down; ``shortfall_h``: those of them in which the system is down."""

    availability: float
    overlap_h: float
    mc_availability: float
    mc_overlap_h: float
    mc_overlap_ci: tuple
    mc_shortfall_h: float
    mc_shortfall_ci: tuple
    maintenance_h: int
    hours: int
    draws: int


def maintenance_overlap(
    b,
    windows: Mapping,
    groups=(),
    *,
    hours: int = int(HOURS_PER_YEAR),
    draws: int = 200,
    seed=0,
    support: Mapping,
) -> Overlap:
    """Count the failure-during-maintenance case: closed form and the MC's
    per-draw counts with their 95 % bands."""
    cal = _calendar(b, windows, groups, hours, support)
    comp_up, sb_up = rbd.component_paths(
        cal.tree, hours=cal.hours, draws=draws, seed=seed, shocks=cal.events
    )
    planned = {
        name: comp_up[name] & ~mask if name in cal.masks else comp_up[name]
        for name, mask in ((n, cal.masks.get(n)) for n in comp_up)
    }
    up = rbd._up_paths(cal.tree, planned, sb_up)
    no_hours = np.zeros(cal.hours, dtype=bool)
    overlap = np.zeros(up.shape, dtype=bool)
    any_out = no_hours.copy()
    for m, mask in cal.masks.items():
        any_out |= mask
        for o in cal.redundant[m]:
            # o failed (own or group outage) while not itself out on a window.
            overlap |= mask & ~cal.masks.get(o, no_hours) & ~comp_up[o]
    m_h, ci_h, _ = mc._mean_ci(overlap.sum(axis=1).astype(float))
    m_s, ci_s, _ = mc._mean_ci((overlap & ~up).sum(axis=1).astype(float))
    a, ov = _closed_form(cal)
    return Overlap(
        availability=a,
        overlap_h=ov,
        mc_availability=float(up.mean()),
        mc_overlap_h=m_h,
        mc_overlap_ci=ci_h,
        mc_shortfall_h=m_s,
        mc_shortfall_ci=ci_s,
        maintenance_h=int(any_out.sum()),
        hours=cal.hours,
        draws=int(draws),
    )


def place_maintenance(
    b, durations_h: Mapping, stress, groups=(), *, step_h: int = 168
) -> dict:
    """Place each component's one window where ``stress`` is lowest.

    ``stress`` is an hourly risk weight over the horizon: the net load of the
    study bundle (load minus must-take output), or the MC's hourly LOLP. A
    window starting at ``s`` costs ``stress[s:s + d].sum()``. Windows start
    on multiples of ``step_h`` (a week by default) and are placed longest
    first, earliest start on a tie. Two components never overlap when they
    are in one group or redundant to each other (from the tree). Returns
    ``{component: (start, end)}``; a window that cannot be placed clear of
    its rivals is refused by name, never overlapped.
    """
    root, not_credited = cc.diagram_root(b)
    red = redundant_sets(root)
    refused = {**not_credited, **cc.standby_members(root)}
    groups = cc._check_groups(
        groups, {c.name: c for c in rbd.components(root)}, cc.standby_members(root)
    )
    stress = np.asarray(stress, dtype=float)
    if stress.ndim != 1 or not stress.size or not np.isfinite(stress).all():
        raise MaintenanceError(
            "mw_stress_invalid", "stress must be a finite, non-empty hourly series"
        )
    if not _whole(step_h) or step_h < 1:
        raise MaintenanceError(
            "mw_step_invalid", f"step {step_h} h must be a positive whole number"
        )
    hours = stress.size
    for name, d in durations_h.items():  # all checked before the sort reads d
        if name in refused:
            raise MaintenanceError(
                "mw_component_refused", f"maintenance of {name}: {name} {refused[name]}"
            )
        if name not in red:
            raise MaintenanceError(
                "mw_component_not_in_diagram",
                f"maintenance of {name}: not in the diagram",
            )
        if not _whole(d) or not 0 < d <= hours:
            raise MaintenanceError(
                "mw_duration_invalid",
                f"maintenance of {name}: duration {d} h must be whole hours "
                f"in 1..{hours}",
            )
    csum = np.concatenate(([0.0], np.cumsum(stress)))
    placed: dict = {}
    for name, d in sorted(durations_h.items(), key=lambda kv: (-kv[1], str(kv[0]))):
        rivals = set(red[name]) | {
            o for g in groups if name in g.members for o in g.members
        }
        rivals.discard(name)
        taken = [placed[o] for o in sorted(rivals) if o in placed]
        best = None
        for start in range(0, hours - d + 1, step_h):
            end = start + d
            if any(start < e and s < end for s, e in taken):
                continue
            cost = csum[end] - csum[start]
            if best is None or cost < best[0]:
                best = (cost, start, end)
        if best is None:
            raise MaintenanceError(
                "mw_placement_impossible",
                f"maintenance of {name}: no {d} h window clear of "
                f"{sorted(o for o in rivals if o in placed)}",
            )
        placed[name] = (best[1], best[2])
    return placed
