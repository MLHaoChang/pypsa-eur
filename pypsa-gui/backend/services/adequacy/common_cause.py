"""
Common-cause failure groups (beta factor) over a reliability-block diagram
and the adequacy MC's fleet.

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

**The site's fuel store.** ``with_fuel_store`` adds one event that takes out
every unit running on fuel stored on site (``bop.fuel_kind``), at the failure
rate and repair time of the reliability diagram's own row. It is a part of its
own, not a share of the units' failures, so they keep their full rate. A unit
can be in an entered group and on the store: it is down while either is.

Maintenance windows coupled to these failures are ``maintenance.py``.

Members of a standby block are refused by name: its chain models a cold
spare and has no place for a shared event yet (as in ``ram.py``).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from dataclasses import dataclass, replace


from services.adequacy import mc, rbd
from services.adequacy.metrics import HOURS_PER_YEAR

KINDS = ("gas_supply", "shared_switchgear", "shared_cooling")

#: The event ``with_fuel_store`` adds: its row in ``bop.BOP_LIBRARY``.
FUEL_STORE = "fuel_storage_onsite"

# 2^g closed-form terms; a site has a handful of shared causes.
MAX_GROUPS = 10


class CommonCauseError(ValueError):
    """Groups or windows the module refuses, naming what is wrong; ``kind``
    is the literal ``error_kind`` a route answers with (DC chain 72)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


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
    kind: str = ""  # one of ``KINDS``, or ``FUEL_STORE``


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
            "cc_too_many_groups",
            f"Groups: {len(groups)} given, at most {MAX_GROUPS}.",
        )
    names: dict = {}
    owner: dict = {}
    for g in groups:
        if not isinstance(g, CommonCauseGroup):
            raise CommonCauseError(
                "cc_body_invalid", "Groups: an entry is not a group."
            )
        # "Gas" and "gas" are one name to a reader (GK B (98)).
        key = g.name.casefold() if isinstance(g.name, str) else g.name
        if key in names:
            raise CommonCauseError(
                "cc_name_repeated",
                f"Name: “{names[key]}” and “{g.name}” are one name "
                "(case is ignored). Give each group its own name.",
            )
        names[key] = g.name
        if g.kind not in KINDS:
            raise CommonCauseError(
                "cc_kind_unknown",
                f"Kind: group “{g.name}” has “{g.kind}”, which is not "
                f"one of {', '.join(k.replace('_', ' ') for k in KINDS)}.",
            )
        b = g.beta
        if (
            isinstance(b, bool)
            or not isinstance(b, (int, float))
            or not (math.isfinite(b) and 0.0 <= b < 1.0)
        ):
            raise CommonCauseError(
                "cc_beta_out_of_range",
                f"Beta: group “{g.name}” has {b}. It must be from 0 to below 1.",
            )
        members = tuple(g.members)
        twice = sorted({m for m in members if members.count(m) > 1})
        if twice:
            raise CommonCauseError(
                "cc_member_repeated",
                f"Members: group “{g.name}” names "
                f"{', '.join(f'“{m}”' for m in twice)} twice.",
            )
        if len(members) < 2:
            raise CommonCauseError(
                "cc_too_few_members",
                f"Members: group “{g.name}” needs two or more different elements.",
            )
        for m in members:
            if m in refused:
                raise CommonCauseError(
                    "cc_member_refused",
                    f"Members: “{m}” in group “{g.name}” {refused[m]}.",
                )
            if m not in units_by_name:
                raise CommonCauseError(
                    "cc_member_not_in_diagram",
                    f"Members: “{m}” in group “{g.name}” is not in the diagram.",
                )
            if float(units_by_name[m].q) >= 1.0:
                raise CommonCauseError(
                    "cc_member_unknown_reliability",
                    f"Members: “{m}” in group “{g.name}” has no failure data, "
                    "so its reliability is unknown.",
                )
            if m in owner:
                raise CommonCauseError(
                    "cc_member_in_two_groups",
                    f"Members: “{m}” is in groups “{owner[m]}” and “{g.name}”. "
                    "An element belongs to one group only.",
                )
            owner[m] = g.name
    return groups


def _split(g: CommonCauseGroup, units_by_name: Mapping, member_ids) -> tuple:
    """``({member: q at (1−β)λ}, the group's SharedEvent)``."""
    rates = {m: _rates(units_by_name[m]) for m in g.members}
    scaled = {m: _q((1.0 - g.beta) * lam, r) for m, (lam, r) in rates.items()}
    lam_cc = g.beta * sum(lam for lam, _ in rates.values()) / len(rates)
    mttr_cc = sum(r for _, r in rates.values()) / len(rates)
    return scaled, SharedEvent(
        g.name, _q(lam_cc, mttr_cc), mttr_cc, tuple(member_ids), g.kind
    )


def _split_all(groups, units_by_name: Mapping, member_ids) -> tuple:
    """``({member: scaled q}, events)`` over all groups; ``member_ids(g)``
    gives how a group's event names its members (names or unit indices)."""
    scaled: dict = {}
    events = []
    for g in groups:
        s, ev = _split(g, units_by_name, member_ids(g))
        scaled.update(s)
        events.append(ev)
    return scaled, tuple(events)


# ── RBD ────────────────────────────────────────────────────────────────────


def diagram_root(b) -> tuple:
    """``(tree, {not-credited name: why it is refused})`` of a tree or an
    ``rbd.RBDModel``."""
    if isinstance(b, rbd.RBDModel):
        return b.root, {
            str(r["name"]): f"is not credited in the model ({r['note']})"
            for r in b.not_credited
        }
    return b, {}


def standby_members(root) -> dict:
    return {
        c.name: "is in a standby block, which cannot model a shared failure "
        "or a planned outage yet"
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


def with_q(b, q_by_name: Mapping):
    return _map(
        b, lambda c: replace(c, q=q_by_name[c.name]) if c.name in q_by_name else c
    )


def split_tree(b, groups) -> tuple:
    """``(tree with members at (1−β)λ, the groups' events)`` after validating
    the diagram (a tree or an ``RBDModel``) and ``groups``."""
    root, not_credited = diagram_root(b)
    rbd.validate(root)
    comps = {c.name: c for c in rbd.components(root)}
    # A saved group names the generator; where the diagram splits it, that is all its units (E6-23).
    units = rbd.units_of(root)
    named = {**{g: us[0] for g, us in units.items()}, **comps}
    groups = _check_groups(groups, named, {**not_credited, **standby_members(root)})
    groups = tuple(
        replace(
            g,
            members=tuple(
                x
                for m in g.members
                for x in ([u.name for u in units[m]] if m in units else [m])
            ),
        )
        for g in groups
    )
    scaled, events = _split_all(groups, comps, lambda g: g.members)
    return with_q(root, scaled), events


def event_states(events):
    """``(probability, names held down)`` for each of the 2^g event states."""
    for state in itertools.product((True, False), repeat=len(events)):
        p = math.prod(1.0 - e.q if up else e.q for e, up in zip(events, state))
        if p > 0.0:
            down = {m for e, up in zip(events, state) if not up for m in e.members}
            yield p, down


def conditional_availability(tree, events, out: frozenset) -> float:
    """P(up) of ``tree`` with the events summed out and the components in
    ``out`` held failed."""
    return sum(
        p * rbd.availability(with_q(tree, dict.fromkeys(down | out, 1.0)))
        for p, down in event_states(events)
    )


def availability(b, groups=()) -> float:
    """Steady-state availability of a diagram with its common-cause groups."""
    tree, events = split_tree(b, groups)
    return min(1.0, max(0.0, conditional_availability(tree, events, frozenset())))


def cross_check(
    b, groups=(), *, hours: int = int(HOURS_PER_YEAR), draws: int = 200, seed=0
) -> rbd.CrossCheck:
    """Closed form with groups against ``rbd``'s sequential MC."""
    tree, events = split_tree(b, groups)
    up = rbd.system_paths(tree, hours=hours, draws=draws, seed=seed, shocks=events)
    m, ci, sem = mc._mean_ci(up.mean(axis=1))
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
    if inputs.common_cause:
        # A second application would scale the members' λ by (1 − β) again
        # and add a second event: an optimistic q.
        raise CommonCauseError(
            "cc_already_applied",
            "these inputs already carry common-cause events; apply the "
            "groups once, to the inputs without them",
        )
    units = tuple(inputs.units)
    by_name: dict = {}
    for u in units:
        if u.name in by_name:
            raise CommonCauseError(
                "cc_unit_name_repeated",
                f"unit name {u.name} is not unique in the fleet",
            )
        by_name[u.name] = u
    refused = {
        u.name: "has its outages in its availability profile, so it has no failure chain to share"
        for u in units
        if getattr(u, "outages_in_availability", False)
    }
    groups = _check_groups(groups, by_name, refused)
    index = {u.name: i for i, u in enumerate(units)}
    scaled, events = _split_all(
        groups, by_name, lambda g: [index[m] for m in g.members]
    )
    new_units = tuple(
        replace(u, q=scaled[u.name]) if u.name in scaled else u for u in units
    )
    return replace(inputs, units=new_units, common_cause=events)


def with_fuel_store(inputs: mc.MCInputs, carriers: Mapping) -> tuple:
    """``(inputs, notes)``: the fleet with the site's fuel store as one more
    event, and what a reader has to know about it. ``carriers`` gives the
    carrier of every unit by name; a unit runs on the store where
    ``bop.fuel_kind`` says so. No such unit: ``inputs`` as given. A carrier the
    diagram's library does not know is taken as not on the store, and named.

    The store fails on its own, so its units keep their own failure rate, and
    one alone is a member too. The event comes last: the entered groups keep
    their draws. Entered groups go in first (``mc_inputs`` refuses a fleet that
    already has events).

    The store fails so seldom that few draws hold it. Who raises its rate for a
    sharper figure divides the difference by the ratio of the two events'
    ``q``, not of their rates: ``q`` grows less than the rate."""
    from services.adequacy import bop

    if any(e.kind == FUEL_STORE for e in inputs.common_cause):
        raise CommonCauseError(
            "cc_already_applied",
            "these inputs already carry the site's fuel store; add it once",
        )
    stated = {
        u.name: str(c).strip()
        for u in inputs.units
        if not ((c := carriers.get(u.name)) is None or c != c)
    }
    missing = [u.name for u in inputs.units if not stated.get(u.name)]
    if missing:
        raise CommonCauseError(
            "cc_unit_without_carrier",
            f"No carrier given for {', '.join(map(str, missing))}: whether it runs "
            "on the site's fuel store is unknown.",
        )
    fuels = {
        i: stated[u.name]
        for i, u in enumerate(inputs.units)
        if bop.fuel_kind(stated[u.name]) == FUEL_STORE
    }
    notes = [
        f"{u.name}: whether a unit with the carrier “{stated[u.name]}” needs fuel "
        "stored on site is not known, so it is taken as not on the store."
        for u in inputs.units
        if bop.fuel_kind(stated[u.name]) is None
        and stated[u.name].lower() not in bop.NO_FUEL_CARRIERS
    ]
    if not fuels:
        return inputs, tuple(notes)
    row = bop.bop_component(FUEL_STORE, bop.BOP_LIBRARY[FUEL_STORE].label)
    event = SharedEvent(row.name, row.q, row.mttr_hours, tuple(fuels), FUEL_STORE)

    def names(members) -> str:
        return ", ".join(str(inputs.units[int(i)].name) for i in members)

    notes.insert(
        0,
        f"One fuel store on site is counted for {names(fuels)}: while it is out, "
        f"all of them are. {row.name}: "
        f"{bop.BOP_LIBRARY[FUEL_STORE].failure_rate_per_year:g} failures a year, "
        f"{row.mttr_hours:g} h each (assumed).",
    )
    kinds = sorted({f.lower() for f in fuels.values()})
    if len(kinds) > 1:
        notes.append(
            f"The units run on different fuels ({', '.join(kinds)}). One store is "
            "assumed for all of them."
        )
    for e in inputs.common_cause:
        both = [i for i in map(int, e.members) if i in fuels]
        if e.kind == "gas_supply" and both:
            notes.append(
                f"{names(both)}: the entered group “{e.name}” and the fuel store are "
                "both counted. If they are the same cause, the shortfall is "
                "counted too high."
            )
    return replace(inputs, common_cause=(*inputs.common_cause, event)), tuple(notes)
