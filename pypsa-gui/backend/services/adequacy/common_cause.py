"""
Common-cause failure groups (beta factor) and maintenance windows coupled to
failures, over a reliability-block diagram and the adequacy MC's fleet.

Spec: ``.scratch/dc-template-study-chain/issues/15-common-mode-failures-and-maintenance-scenarios.md``;
owner decision DC-CHAIN-D2.

**Beta-factor model** (IEC 61508-6 Annex D; Billinton & Allan, *Reliability
Evaluation of Engineering Systems*, ch. 11, common-mode shock model). A
group is a set of components that share a cause of failure: the gas supply
of a set of engines, a switchboard several feeders hang from, a cooling
plant several rooms share. A fraction ``β`` of each member's failure rate is
common: each member keeps its repair rate ``μ`` and its own failure rate
becomes ``(1 − β)·λ``, and one shared event with rate ``λ_cc = β·λ̄`` (the
members' mean rate) and the members' mean repair time takes every member
down at once. For identical members this is the textbook split
``λ = λ_ind + λ_cc`` with ``λ_cc = β·λ``, so a member's own availability is
unchanged to first order while the group's members are no longer
independent. For a 1-of-2 (N+1) pair the unavailability becomes
``1 − A_cc·(1 − q′²) ≈ q′² + β·q``: the β·q term is why a common cause
dominates a redundant pair.

**Closed form.** Exact for any tree by pivotal decomposition on the shared
events: given which events are down, the members of the down groups are
down (q = 1) and everything else is independent, so ``rbd``'s closed form
applies. ``A = Σₛ P(s) · A(tree | s)`` over the ``2^g`` event states.

**Monte Carlo.** ``rbd.system_paths`` runs each shared event on the same
two-state chain as a component and ANDs it into its members' paths;
``sample_capacity`` does the same for the adequacy fleet
(``MCInputs.common_cause``, built by ``mc_inputs``). Both keep every unit's
own random stream, so a diagram or fleet without groups is bit-identical.

**Maintenance.** A window takes a component out for a fixed span of hours.
``calendar_availability`` is the time-weighted closed form over the spans in
which a fixed set of members is out (forced outages stay stationary and
independent of the calendar). ``maintenance_overlap`` simulates the calendar
and COUNTS the failure-during-maintenance case: hours in which the system is
down while some member is on planned outage. ``place_maintenance`` puts each
member's window where the stress is lowest, never overlapping two members
of one group.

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
    """A group's common-cause event as the two-state chain ``mc`` runs.
    ``members`` are component names (RBD) or unit indices (fleet)."""

    name: str
    q: float
    mttr_hours: float
    members: tuple


def _rates(u) -> tuple[float, float]:
    """(λ, MTTR as used) per hour, from (q, MTTR) as the MC's chain reads
    them."""
    t = mc.transition_probs(u.q, u.mttr_hours, name=u.name)
    lam = 0.0 if math.isinf(t.mttf_hours) else 1.0 / t.mttf_hours
    return lam, t.mttr_hours


def _q(lam: float, mttr: float) -> float:
    return lam * mttr / (1.0 + lam * mttr)


def _check_groups(groups, units_by_name: Mapping, standby: set) -> tuple:
    groups = tuple(groups)
    if len(groups) > MAX_GROUPS:
        raise CommonCauseError(
            f"{len(groups)} common-cause groups; at most {MAX_GROUPS}"
        )
    seen_names: set = set()
    owner: dict = {}
    for g in groups:
        if not isinstance(g, CommonCauseGroup):
            raise CommonCauseError(f"not a CommonCauseGroup: {g!r}")
        if g.name in seen_names:
            raise CommonCauseError(f"group {g.name}: name used twice")
        seen_names.add(g.name)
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
            if m in standby:
                raise CommonCauseError(
                    f"group {g.name}: {m} is in a standby block, whose chain "
                    "has no place for a shared event yet"
                )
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
    """({member: (1−β)-scaled q}, the group's SharedEvent)."""
    rates = {m: _rates(units_by_name[m]) for m in g.members}
    scaled = {m: _q((1.0 - g.beta) * lam, r) for m, (lam, r) in rates.items()}
    lam_cc = g.beta * sum(lam for lam, _ in rates.values()) / len(rates)
    mttr_cc = sum(r for _, r in rates.values()) / len(rates)
    event = SharedEvent(g.name, _q(lam_cc, mttr_cc), mttr_cc, tuple(member_ids))
    return scaled, event


# ── RBD ────────────────────────────────────────────────────────────────────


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
    """``(tree with members at (1−β)λ, shared events)`` after validating
    ``b`` and ``groups``."""
    rbd.validate(b)
    comps = {c.name: c for c in rbd.components(b)}
    standby = {c.name for sb in rbd._standbys(b) for c in rbd.components(sb)}
    groups = _check_groups(groups, comps, standby)
    scaled: dict = {}
    events = []
    for g in groups:
        s, ev = _split(g, comps, g.members)
        scaled.update(s)
        events.append(ev)
    return _with_q(b, scaled), tuple(events)


def _conditional(tree, events, down: frozenset) -> float:
    """P(up) of ``tree`` with each event's up/down state summed out, and the
    components in ``down`` held failed."""
    total = 0.0
    for state in itertools.product((True, False), repeat=len(events)):
        p = math.prod(1.0 - e.q if up else e.q for e, up in zip(events, state))
        if p == 0.0:
            continue
        failed = set(down)
        for e, up in zip(events, state):
            if not up:
                failed.update(e.members)
        total += p * rbd._availability(_with_q(tree, dict.fromkeys(failed, 1.0)))
    return min(1.0, max(0.0, total))


def availability(b, groups=()) -> float:
    """Steady-state availability of ``b`` with its common-cause groups."""
    tree, events = split_tree(b, groups)
    return _conditional(tree, events, frozenset())


def n_plus_1_unavailability(q: float, mttr_hours: float, beta: float) -> float:
    """The beta-factor formula for a 1-of-2 pair of identical units, exact
    under the shock model: ``1 − A_cc·(1 − q′²)``."""
    lam, r = _rates(rbd.Component("unit", q, mttr_hours))
    q_ind = _q((1.0 - beta) * lam, r)
    q_cc = _q(beta * lam, r)
    return 1.0 - (1.0 - q_cc) * (1.0 - q_ind**2)


def cross_check(
    b, groups=(), *, hours: int = int(HOURS_PER_YEAR), draws: int = 200, seed=0
) -> rbd.CrossCheck:
    """Closed form with groups against ``rbd``'s sequential MC."""
    tree, events = split_tree(b, groups)
    per_draw = rbd.system_paths(
        tree, hours=hours, draws=draws, seed=seed, shocks=events
    ).mean(axis=1)
    m, ci, sem = mc._mean_ci(per_draw)
    return rbd.CrossCheck(
        closed_form=_conditional(tree, events, frozenset()),
        mc_mean=m,
        mc_ci=ci,
        mc_sem=sem,
        draws=int(draws),
        hours=int(hours),
        seed=seed,
    )


# ── Adequacy MC fleet ──────────────────────────────────────────────────────


def mc_inputs(inputs: mc.MCInputs, groups) -> mc.MCInputs:
    """``inputs`` with its fleet's members at (1−β)λ and the groups' shared
    events, for ``mc.simulate`` / ``mc.mc_adequacy``."""
    units = tuple(inputs.units)
    by_name: dict = {}
    for u in units:
        if u.name in by_name:
            raise CommonCauseError(f"unit name {u.name} is not unique in the fleet")
        by_name[u.name] = u
    groups = _check_groups(groups, by_name, set())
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


def _masks(b, windows: Mapping, hours: int) -> dict:
    """``{component: (hours,) bool}`` of planned outage hours."""
    comps = {c.name for c in rbd.components(b)}
    standby = {c.name for sb in rbd._standbys(b) for c in rbd.components(sb)}
    out = {}
    for name, spans in windows.items():
        if name not in comps:
            raise CommonCauseError(f"maintenance window for {name}, not in the diagram")
        if name in standby:
            raise CommonCauseError(
                f"maintenance of {name}: standby block members are not modelled yet"
            )
        mask = np.zeros(hours, dtype=bool)
        for start, end in spans:
            if not (
                isinstance(start, (int, np.integer))
                and isinstance(end, (int, np.integer))
                and 0 <= start < end <= hours
            ):
                raise CommonCauseError(
                    f"maintenance of {name}: window ({start}, {end}) must be "
                    f"whole hours with 0 <= start < end <= {hours}"
                )
            mask[start:end] = True
        out[name] = mask
    return out


@dataclass(frozen=True)
class Overlap:
    """The failure-during-maintenance case of a calendar, closed form and MC.

    ``*_h`` are hours per horizon in which the system is down while at least
    one component is on planned outage."""

    availability: float
    overlap_h: float
    mc_availability: float
    mc_overlap_h: float
    mc_overlap_ci: tuple
    maintenance_h: int
    hours: int
    draws: int


def calendar_availability(
    b, windows: Mapping, groups=(), *, hours: int = int(HOURS_PER_YEAR)
):
    """``(availability, overlap hours)`` of ``b`` over a calendar of planned
    outages, closed form: the horizon splits into spans in which a fixed set
    of components is out; each span's availability is the closed form with
    those components held failed."""
    hours = int(hours)
    tree, events = split_tree(b, groups)
    masks = _masks(b, windows, hours)
    names = sorted(masks)
    if names:
        out = np.stack([masks[n] for n in names])
        keys, counts = np.unique(out.T, axis=0, return_counts=True)
    else:
        keys, counts = np.zeros((1, 0), dtype=bool), np.array([hours])
    avail = 0.0
    overlap = 0.0
    for key, n_h in zip(keys, counts):
        down = frozenset(n for n, k in zip(names, key) if k)
        a = _conditional(tree, events, down)
        avail += a * n_h
        if down:
            overlap += (1.0 - a) * n_h
    return float(avail / hours), float(overlap)


def maintenance_overlap(
    b,
    windows: Mapping,
    groups=(),
    *,
    hours: int = int(HOURS_PER_YEAR),
    draws: int = 200,
    seed=0,
) -> Overlap:
    """Count the failure-during-maintenance case: closed form and the MC's
    per-draw count with its 95 % band."""
    hours = int(hours)
    tree, events = split_tree(b, groups)
    masks = _masks(b, windows, hours)
    any_out = np.zeros(hours, dtype=bool)
    for m in masks.values():
        any_out |= m
    up = rbd.system_paths(
        tree, hours=hours, draws=draws, seed=seed, shocks=events, planned_down=masks
    )
    per_draw = (~up & any_out).sum(axis=1).astype(float)
    m_h, ci, _ = mc._mean_ci(per_draw)
    a, ov = calendar_availability(b, windows, groups, hours=hours)
    return Overlap(
        availability=a,
        overlap_h=ov,
        mc_availability=float(up.mean()),
        mc_overlap_h=m_h,
        mc_overlap_ci=ci,
        maintenance_h=int(any_out.sum()),
        hours=hours,
        draws=int(draws),
    )


def place_maintenance(
    durations_h: Mapping, stress, *, apart=(), step_h: int = 168
) -> dict:
    """Place each component's one window where ``stress`` is lowest.

    ``stress`` is an hourly series (residual load, LOLP or any risk weight);
    a window starting at ``s`` costs ``stress[s:s + d].sum()``. Windows start
    on multiples of ``step_h`` (a week by default) and are placed longest
    first, earliest start on a tie. Components that share a set in ``apart``
    (a group's members, the legs of an N+1 pair) never overlap. Returns
    ``{component: (start, end)}``; raises when a window cannot be placed.
    """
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
    apart = [set(s) for s in apart]
    csum = np.concatenate(([0.0], np.cumsum(stress)))
    placed: dict = {}
    for name, d in sorted(durations_h.items(), key=lambda kv: (-kv[1], str(kv[0]))):
        if (
            isinstance(d, bool)
            or not isinstance(d, (int, np.integer))
            or not 0 < d <= hours
        ):
            raise CommonCauseError(
                f"maintenance of {name}: duration {d!r} h must be whole hours in 1..{hours}"
            )
        rivals = [
            placed[o]
            for s in apart
            if name in s
            for o in s
            if o != name and o in placed
        ]
        best = None
        for start in range(0, hours - d + 1, step_h):
            end = start + d
            if any(start < e and s < end for s, e in rivals):
                continue
            cost = csum[end] - csum[start]
            if best is None or cost < best[0] - 1e-12:
                best = (cost, start, end)
        if best is None:
            raise CommonCauseError(
                f"maintenance of {name}: no {d} h window clear of {sorted(o for s in apart if name in s for o in s if o != name)}"
            )
        placed[name] = (best[1], best[2])
    return placed
