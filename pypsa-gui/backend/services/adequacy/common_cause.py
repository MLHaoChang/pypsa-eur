"""
Common-cause failure groups (beta factor) and maintenance windows coupled to
failures, over a reliability-block diagram and the adequacy MC's fleet.

Spec: ``.scratch/dc-template-study-chain/issues/15-common-mode-failures-and-maintenance-scenarios.md``;
owner decision DC-CHAIN-D2.

**Beta-factor shock model, as built** (IEC 61508-6 Annex D; Billinton &
Allan, *Reliability Evaluation of Engineering Systems*, ch. 11). A group is
a set of components that share a cause of failure: the gas supply of a set
of engines, a switchboard several feeders hang from, a cooling plant several
rooms share. With ``λᵢ`` and ``MTTRᵢ`` each member's failure rate and
repair time as the MC's chain reads them (``mc.transition_probs``):

* each member keeps its repair time and fails on its own at ``(1 − β)·λᵢ``;
* one group event fails at ``λ_cc = β·mean(λᵢ)``, is repaired in the mean
  member MTTR, and while it lasts EVERY member is down.

For identical members this is the textbook split ``λ = λ_ind + λ_cc`` with
``λ_cc = β·λ``; for unequal members ``β·mean(λᵢ)`` is a convention of this
module, not a standard's. For a 1-of-2 (N+1) pair the unavailability is
``1 − A_cc·(1 − q′²) ≈ q′² + β·q``: the ``β·q`` term is why a common cause
dominates a redundant pair. Groups are opt-in by name; there is no default β.

**Closed form.** Exact for any tree by pivotal decomposition on the group
events: given which events are down, the members of the down groups are down
(q = 1) and everything else is independent, so ``rbd.availability`` applies.
``A = Σₛ P(s) · A(tree | s)`` over the ``2^g`` event states.

**Monte Carlo.** ``rbd.component_paths`` runs each group event on the same
two-state chain as a component and ANDs it into its members' paths;
``mc.sample_capacity`` does the same for the adequacy fleet
(``MCInputs.common_cause``, built by ``mc_inputs`` from the same groups,
resolved by unit name). Both spawn the events' streams after every unit's,
so each unit keeps its own random stream and no groups means bit-identical.

**Maintenance.** A window takes a component out for whole hours
``[start, end)`` of the horizon; a window across the year end is entered as
two windows, ``(start, hours)`` and ``(0, end)``. Forced outages stay
stationary and independent of the calendar. ``calendar_availability`` is
the time-weighted closed form over the spans in which a fixed set of
components is out. ``maintenance_overlap`` COUNTS the failure-during-
maintenance case: hours in which a component is in its window while a
forced or group outage takes down a component of its redundant set that is
not itself out on a window, and the shortfall hours among them (system
down). A component's redundant set comes
from the tree: the components of the other children of its nearest parallel
or k-of-n ancestor. ``place_maintenance`` puts each window where the stress
is lowest, never overlapping two members of one group or redundant set.

Members of a standby block are refused by name: its chain models a cold
spare and has no place for a shared event or a planned outage yet (as in
``ram.py``).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

import numpy as np

from services.adequacy import mc, rbd
from services.adequacy.metrics import HOURS_PER_YEAR

KINDS = ("gas_supply", "shared_switchgear", "shared_cooling")

# 2^g closed-form terms; a site has a handful of shared causes.
MAX_GROUPS = 10


class CommonCauseError(ValueError):
    """Groups or windows the module refuses, naming what is wrong."""


@dataclass(frozen=True)
class CommonCauseGroup:
    name: str
    kind: str
    members: tuple
    beta: float


@dataclass(frozen=True)
class SharedEvent:
    """A group's event as the two-state chain ``mc`` runs. ``members`` are
    component names (RBD) or unit indices (fleet)."""

    name: str
    q: float
    mttr_hours: float
    members: tuple


def _rates(u) -> tuple[float, float]:
    """(λ per hour, MTTR as used), as the MC's chain reads (q, MTTR)."""
    t = mc.transition_probs(u.q, u.mttr_hours, name=u.name)
    lam = 0.0 if math.isinf(t.mttf_hours) else 1.0 / t.mttf_hours
    return lam, t.mttr_hours


def _q(lam: float, mttr: float) -> float:
    return lam * mttr / (1.0 + lam * mttr)


def _check_groups(groups, units_by_name: Mapping, refused: Mapping) -> tuple:
    """Validate ``groups`` against the components or units they name;
    ``refused`` maps a name to why it cannot be a member."""
    groups = tuple(groups)
    if len(groups) > MAX_GROUPS:
        raise CommonCauseError(
            f"{len(groups)} common-cause groups; at most {MAX_GROUPS}"
        )
    names: set = set()
    owner: dict = {}
    for g in groups:
        if not isinstance(g, CommonCauseGroup):
            raise CommonCauseError(f"not a CommonCauseGroup: {g!r}")
        if g.name in names:
            raise CommonCauseError(f"group {g.name}: name used twice")
        names.add(g.name)
        if g.kind not in KINDS:
            raise CommonCauseError(
                f"group {g.name}: kind {g.kind!r} is not one of {KINDS}"
            )
        b = g.beta
        if (
            isinstance(b, bool)
            or not isinstance(b, (int, float))
            or not (math.isfinite(b) and 0.0 <= b < 1.0)
        ):
            raise CommonCauseError(f"group {g.name}: beta {b!r} must be in [0, 1)")
        members = tuple(g.members)
        if len(set(members)) != len(members) or len(members) < 2:
            raise CommonCauseError(
                f"group {g.name}: needs two or more distinct members"
            )
        for m in members:
            if m in refused:
                raise CommonCauseError(f"group {g.name}: {m} {refused[m]}")
            if m not in units_by_name:
                raise CommonCauseError(f"group {g.name}: {m} is not in the diagram")
            if float(units_by_name[m].q) >= 1.0:
                raise CommonCauseError(
                    f"group {g.name}: {m} has unknown reliability (q = 1)"
                )
            if m in owner:
                raise CommonCauseError(
                    f"{m} is in groups {owner[m]} and {g.name}; groups must be disjoint"
                )
            owner[m] = g.name
    return groups


def _split(g: CommonCauseGroup, units_by_name: Mapping, member_ids) -> tuple:
    """``({member: q at (1−β)λ}, the group's SharedEvent)``."""
    rates = {m: _rates(units_by_name[m]) for m in g.members}
    scaled = {m: _q((1.0 - g.beta) * lam, r) for m, (lam, r) in rates.items()}
    lam_cc = g.beta * sum(lam for lam, _ in rates.values()) / len(rates)
    mttr_cc = sum(r for _, r in rates.values()) / len(rates)
    return scaled, SharedEvent(g.name, _q(lam_cc, mttr_cc), mttr_cc, tuple(member_ids))


# ── RBD ────────────────────────────────────────────────────────────────────


def _root(b) -> tuple:
    """``(tree, {not-credited name: why it is refused})`` of a tree or an
    ``rbd.RBDModel``."""
    if isinstance(b, rbd.RBDModel):
        return b.root, {
            str(r["name"]): f"is not credited in the model ({r['note']})"
            for r in b.not_credited
        }
    return b, {}


def _standby_members(root) -> dict:
    return {
        c.name: "is in a standby block, whose chain has no place for a "
        "shared event or a planned outage yet"
        for sb in rbd._standbys(root)
        for c in rbd.components(sb)
    }


def _map(b, f):
    """The tree with ``f`` applied to every component."""
    if isinstance(b, rbd.Component):
        return f(b)
    if isinstance(b, rbd.Standby):
        return replace(b, primary=f(b.primary), spare=f(b.spare))
    return replace(b, children=tuple(_map(c, f) for c in b.children))


def _with_q(b, q_by_name: Mapping):
    return _map(
        b, lambda c: replace(c, q=q_by_name[c.name]) if c.name in q_by_name else c
    )


def split_tree(b, groups) -> tuple:
    """``(tree with members at (1−β)λ, the groups' events)`` after validating
    the diagram (a tree or an ``RBDModel``) and ``groups``."""
    root, not_credited = _root(b)
    rbd.validate(root)
    comps = {c.name: c for c in rbd.components(root)}
    groups = _check_groups(groups, comps, {**not_credited, **_standby_members(root)})
    scaled: dict = {}
    events = []
    for g in groups:
        s, ev = _split(g, comps, g.members)
        scaled.update(s)
        events.append(ev)
    return _with_q(root, scaled), tuple(events)


def _event_states(events):
    """``(probability, names held down)`` for each of the 2^g event states."""
    for state in itertools.product((True, False), repeat=len(events)):
        p = math.prod(1.0 - e.q if up else e.q for e, up in zip(events, state))
        if p > 0.0:
            down = {m for e, up in zip(events, state) if not up for m in e.members}
            yield p, down


def _conditional(tree, events, out: frozenset) -> float:
    """P(up) of ``tree`` with the events summed out and the components in
    ``out`` held failed."""
    return sum(
        p * rbd.availability(_with_q(tree, dict.fromkeys(down | out, 1.0)))
        for p, down in _event_states(events)
    )


def availability(b, groups=()) -> float:
    """Steady-state availability of a diagram with its common-cause groups."""
    tree, events = split_tree(b, groups)
    return min(1.0, max(0.0, _conditional(tree, events, frozenset())))


def cross_check(
    b, groups=(), *, hours: int = int(HOURS_PER_YEAR), draws: int = 200, seed=0
) -> rbd.CrossCheck:
    """Closed form with groups against ``rbd``'s sequential MC."""
    tree, events = split_tree(b, groups)
    comp_up, sb_up = rbd.component_paths(
        tree, hours=hours, draws=draws, seed=seed, shocks=events
    )
    m, ci, sem = mc._mean_ci(rbd._up_paths(tree, comp_up, sb_up).mean(axis=1))
    return rbd.CrossCheck(
        closed_form=availability(b, groups),
        mc_mean=m,
        mc_ci=ci,
        mc_sem=sem,
        draws=int(draws),
        hours=int(hours),
        seed=seed,
    )


# ── Adequacy MC fleet ──────────────────────────────────────────────────────


def mc_inputs(inputs: mc.MCInputs, groups) -> mc.MCInputs:
    """``inputs`` with its members at (1−β)λ and the groups' events, members
    resolved by unit name, for ``mc.simulate`` / ``mc.mc_adequacy``."""
    units = tuple(inputs.units)
    by_name: dict = {}
    for u in units:
        if u.name in by_name:
            raise CommonCauseError(f"unit name {u.name} is not unique in the fleet")
        by_name[u.name] = u
    refused = {
        u.name: "has its outages inside p_max_pu: no two-state chain to share"
        for u in units
        if getattr(u, "outages_in_availability", False)
    }
    groups = _check_groups(groups, by_name, refused)
    index = {u.name: i for i, u in enumerate(units)}
    scaled: dict = {}
    events = []
    for g in groups:
        s, ev = _split(g, by_name, [index[m] for m in g.members])
        scaled.update(s)
        events.append(ev)
    new_units = tuple(
        replace(u, q=scaled[u.name]) if u.name in scaled else u for u in units
    )
    return replace(inputs, units=new_units, common_cause=tuple(events))


# ── Maintenance windows ────────────────────────────────────────────────────


def redundant_sets(b) -> dict:
    """``{component: the components of the other children of its nearest
    parallel or k-of-n ancestor}``; empty for a component with none."""
    root, _ = _root(b)
    out: dict = {c.name: frozenset() for c in rbd.components(root)}

    def walk(node):
        if isinstance(node, (rbd.Component, rbd.Standby)):
            return
        for child in node.children:
            walk(child)
        if isinstance(node, (rbd.Parallel, rbd.KofN)):
            legs = [{c.name for c in rbd.components(ch)} for ch in node.children]
            for i, leg in enumerate(legs):
                others = frozenset().union(*(x for j, x in enumerate(legs) if j != i))
                for name in leg:
                    if not out[name]:  # the nearest ancestor was set first
                        out[name] = others

    walk(root)
    return out


def _masks(root, windows: Mapping, hours: int, refused: Mapping, support) -> dict:
    """``{component: (hours,) bool}`` of planned outage hours, validated."""
    comps = {c.name for c in rbd.components(root)}
    support = dict(support or {})
    out = {}
    for name, spans in windows.items():
        if name in refused:
            raise CommonCauseError(f"maintenance of {name}: {name} {refused[name]}")
        if name not in comps:
            raise CommonCauseError(f"maintenance window for {name}, not in the diagram")
        s = support.get(name)
        if s is not None and s.planned_hours_per_year > 0.0:
            raise CommonCauseError(
                f"maintenance of {name}: it has dated windows AND "
                f"{s.planned_hours_per_year} h/yr planned maintenance in its "
                "RAM support; give one, not both"
            )
        mask = np.zeros(hours, dtype=bool)
        for start, end in spans:
            if not (
                isinstance(start, (int, np.integer))
                and isinstance(end, (int, np.integer))
                and not isinstance(start, bool)
                and not isinstance(end, bool)
                and 0 <= start < end <= hours
            ):
                raise CommonCauseError(
                    f"maintenance of {name}: window ({start}, {end}) must be "
                    f"whole hours with 0 <= start < end <= {hours}; a window "
                    "across the year end is two windows"
                )
            if mask[start:end].any():
                raise CommonCauseError(
                    f"maintenance of {name}: window ({start}, {end}) overlaps "
                    "another of its windows"
                )
            mask[start:end] = True
        out[name] = mask
    return out


def _all_up(tree, events, names) -> float:
    """P(every component in ``names`` is up on its forced and group chains)."""
    q = {c.name: float(c.q) for c in rbd.components(tree)}
    total = 0.0
    for p, down in _event_states(events):
        if not down & names:
            total += p * math.prod(1.0 - q[n] for n in names)
    return total


@dataclass(frozen=True)
class Overlap:
    """The failure-during-maintenance case of a calendar.

    ``overlap_h``: hours per horizon in which a component is in its window
    while a forced or group outage has a component of its redundant set
    down; ``shortfall_h``: those of them in which the system is down. The
    closed form gives ``availability`` and ``overlap_h``; the MC gives every
    count per draw, with its 95 % band."""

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


def _calendar(b, windows, groups, hours, support):
    root, not_credited = _root(b)
    tree, events = split_tree(b, groups)
    standby = _standby_members(root)
    masks = _masks(root, windows, hours, {**not_credited, **standby}, support)
    red = redundant_sets(root)
    for m in masks:
        hidden = sorted(red[m] & standby.keys())
        if hidden:
            raise CommonCauseError(
                f"maintenance of {m}: its redundant set holds standby block "
                f"members {hidden}, whose outages the overlap count cannot "
                "read yet"
            )
    return tree, events, masks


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


def calendar_availability(
    b,
    windows: Mapping,
    groups=(),
    *,
    hours: int = int(HOURS_PER_YEAR),
    support: Mapping | None = None,
) -> tuple[float, float]:
    """``(availability, overlap hours)`` over a calendar of planned outages,
    closed form. ``support`` (``ram.Support`` by component) is read only to
    refuse a component given both windows and planned hours per year."""
    hours = int(hours)
    tree, events, masks = _calendar(b, windows, groups, hours, support)
    red = redundant_sets(tree)
    avail = overlap = 0.0
    for out, n_h in _spans(masks, hours):
        avail += _conditional(tree, events, out) * n_h
        # A unit already out for maintenance adds nothing by also failing.
        exposed = (
            frozenset().union(*(red[m] for m in out)) - out if out else frozenset()
        )
        if exposed:
            overlap += (1.0 - _all_up(tree, events, exposed)) * n_h
    return float(avail / hours), float(overlap)


def maintenance_overlap(
    b,
    windows: Mapping,
    groups=(),
    *,
    hours: int = int(HOURS_PER_YEAR),
    draws: int = 200,
    seed=0,
    support: Mapping | None = None,
) -> Overlap:
    """Count the failure-during-maintenance case: closed form and the MC's
    per-draw counts with their 95 % bands."""
    hours = int(hours)
    tree, events, masks = _calendar(b, windows, groups, hours, support)
    comp_up, sb_up = rbd.component_paths(
        tree, hours=hours, draws=draws, seed=seed, shocks=events
    )
    up = rbd._up_paths(tree, rbd.with_planned_down(comp_up, masks), sb_up)
    red = redundant_sets(tree)
    overlap = np.zeros(up.shape, dtype=bool)
    any_out = np.zeros(hours, dtype=bool)
    for m, mask in masks.items():
        any_out |= mask
        for o in red[m]:
            # o failed (own or group outage) while not itself out on a window.
            o_out = masks.get(o, np.zeros(hours, dtype=bool))
            overlap |= mask & ~o_out & ~comp_up[o]
    m_h, ci_h, _ = mc._mean_ci(overlap.sum(axis=1).astype(float))
    m_s, ci_s, _ = mc._mean_ci((overlap & ~up).sum(axis=1).astype(float))
    a, ov = calendar_availability(b, windows, groups, hours=hours, support=support)
    return Overlap(
        availability=a,
        overlap_h=ov,
        mc_availability=float(up.mean()),
        mc_overlap_h=m_h,
        mc_overlap_ci=ci_h,
        mc_shortfall_h=m_s,
        mc_shortfall_ci=ci_s,
        maintenance_h=int(any_out.sum()),
        hours=hours,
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
    are in one group or one is in the other's redundant set (from the tree).
    Returns ``{component: (start, end)}``; a window that cannot be placed
    clear of its rivals is refused by name, never overlapped.
    """
    root, _ = _root(b)
    red = redundant_sets(root)
    groups = _check_groups(
        groups, {c.name: c for c in rbd.components(root)}, _standby_members(root)
    )
    stress = np.asarray(stress, dtype=float)
    if stress.ndim != 1 or not stress.size or not np.isfinite(stress).all():
        raise CommonCauseError("stress must be a finite, non-empty hourly series")
    if (
        isinstance(step_h, bool)
        or not isinstance(step_h, (int, np.integer))
        or step_h < 1
    ):
        raise CommonCauseError(f"step {step_h!r} h must be a positive whole number")
    hours = stress.size
    csum = np.concatenate(([0.0], np.cumsum(stress)))
    placed: dict = {}
    for name, d in sorted(durations_h.items(), key=lambda kv: (-kv[1], str(kv[0]))):
        if name not in red:
            raise CommonCauseError(f"maintenance of {name}: not in the diagram")
        if (
            isinstance(d, bool)
            or not isinstance(d, (int, np.integer))
            or not 0 < d <= hours
        ):
            raise CommonCauseError(
                f"maintenance of {name}: duration {d!r} h must be whole hours "
                f"in 1..{hours}"
            )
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
            raise CommonCauseError(
                f"maintenance of {name}: no {d} h window clear of "
                f"{sorted(o for o in rivals if o in placed)}"
            )
        placed[name] = (best[1], best[2])
    return placed
