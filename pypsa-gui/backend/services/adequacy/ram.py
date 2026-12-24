"""
RAM metric set per block and per system over a reliability-block diagram.

Spec: ``.scratch/dc-template-study-chain/issues/43-ram-metric-set-and-agreed-availability-metric.md``.

For every block of an ``rbd`` tree (each component, each series, parallel,
k-of-n and standby block, and the system root) this module gives the time
measures of IEC 60050-192 (mean up time, mean down time, mean cycle time
``1/f``), each meaning the same for a component as for a block:

* **MTBF**: the mean up time, ``A / f`` (for a component ``1/λ``);
* **MTTR**: the inherent mean down time, ``(1 − Ai) / f`` (for a component,
  its repair time as the MC's chain reads it);
* **mean down time** (MDT): the corrective mean down time, ``(1 − Ac) / fc``
  over the tree whose components carry repair plus logistic delay and spares
  wait (for a component, exactly that sum); planned outages are not in it;
* **planned-maintenance downtime**: block down hours per year that the
  planned outages add, ``(Ac − Ao) · 8760``;
* **inherent availability** ``Ai = MTBF / (MTBF + MTTR)``;
* **operational availability** ``Ao`` (Blanchard, *Logistics Engineering and
  Management*, ch. 2): with ``λ = 1/MTBF``, planned outage rate ``f_pm`` and
  mean planned duration ``M_pt``, ``Ao = MTBM / (MTBM + M̄)`` with
  ``MTBM = 1 / (λ + f_pm)`` and ``M̄ = (λ·MDT + f_pm·M_pt) / (λ + f_pm)``,
  which is ``1 / (1 + MDT/MTBF + PM/8760)``. Without planned maintenance it is
  ``MTBF / (MTBF + MDT)``.

**Blocks.** ``A`` is ``rbd``'s closed form; the failure frequency ``f`` is the
Birnbaum sum for independent children (Billinton & Allan, ch. 11 frequency
and duration): ``f = Σᵢ [A(block | i up) − A(block | i down)] · fᵢ``. For a
series block it reduces to ``A · Σ fᵢ / Aᵢ``, for a parallel one to
``U · Σ fᵢ / Uᵢ``. A standby block's ``f`` is its Markov chain's stationary
flow from the up states to the down state.

**Operational tree.** Each component is replaced by the two-state unit with
the same operational availability and outage frequency, and the same
machinery runs on that tree. Planned maintenance thus enters as independent
per-component unavailability through the block algebra, never multiplied onto
the system figure, and a planned outage of one parallel leg is a system event
only through its Birnbaum weight. Planned outages of redundant units are taken
as independent of each other: conservative against a schedule that never
overlaps them. Coordinated maintenance scenarios are issue 15.

A standby block's chain models a cold spare that cannot fail while idle, so
it has no place for planned outages or delays of its members yet: support on
a standby block's primary or spare is refused by name.

``rbd.py`` is not changed here; this module reads its closed-form helpers.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace

from services.adequacy import mc, rbd
from services.adequacy.metrics import HOURS_PER_YEAR


@dataclass(frozen=True)
class Support:
    """What a component's operational availability adds to its repair time:
    the logistic delay and spares wait per forced outage, and its planned
    maintenance as hours per year over a number of planned outages per year.
    """

    logistic_delay_h: float = 0.0
    spares_wait_h: float = 0.0
    planned_hours_per_year: float = 0.0
    planned_events_per_year: float = 0.0


NO_SUPPORT = Support()


class SupportError(ValueError):
    """Support inputs the RAM metrics refuse, naming the component."""


def _check_support(name: str, s: Support) -> None:
    for field_name in (
        "logistic_delay_h",
        "spares_wait_h",
        "planned_hours_per_year",
        "planned_events_per_year",
    ):
        v = getattr(s, field_name)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise SupportError(f"component {name}: {field_name} {v} is not a number")
        if not math.isfinite(v) or v < 0.0:
            raise SupportError(
                f"component {name}: {field_name} {v} must be finite and non-negative"
            )
    if s.planned_hours_per_year >= HOURS_PER_YEAR:
        raise SupportError(
            f"component {name}: planned maintenance {s.planned_hours_per_year} h/yr "
            f"must be under {HOURS_PER_YEAR:.0f} h"
        )
    if (s.planned_hours_per_year > 0.0) != (s.planned_events_per_year > 0.0):
        raise SupportError(
            f"component {name}: planned maintenance needs both hours per year "
            "and outages per year, or neither"
        )


def _support_map(b, support: Mapping[str, Support] | None) -> dict[str, Support]:
    support = dict(support or {})
    names = {c.name for c in rbd.components(b)}
    unknown = sorted(set(support) - names)
    if unknown:
        raise SupportError(
            f"support given for components not in the diagram: {unknown}"
        )
    standby = sorted(
        support.keys() & {c.name for sb in rbd._standbys(b) for c in rbd.components(sb)}
    )
    if standby:
        raise SupportError(
            f"support on standby block members is not modelled yet: {standby}"
        )
    for name, s in support.items():
        if not isinstance(s, Support):
            raise SupportError(f"component {name}: support must be a Support")
        _check_support(name, s)
    return support


# ── Components ────────────────────────────────────────────────────────────


def _component_af(c: rbd.Component) -> tuple[float, float]:
    """(availability, failure frequency per hour) of one component."""
    if float(c.q) >= 1.0:
        return 0.0, 0.0
    lam, _mu = rbd._rates(c)
    a = 1.0 - float(c.q)
    return a, a * lam


def _effective_mttr(c: rbd.Component) -> float:
    """The repair time the MC's chain uses (floored at one hour)."""
    return 1.0 / rbd._rates(c)[1]


def operational_component(c: rbd.Component, s: Support) -> rbd.Component:
    """The two-state unit with ``c``'s operational availability and outage
    frequency: same ``Ao`` and ``f``, so it drops into any block unchanged."""
    no_planned = s.planned_hours_per_year == 0.0
    no_delay = s.logistic_delay_h == 0.0 and s.spares_wait_h == 0.0
    if float(c.q) >= 1.0 or (no_planned and (no_delay or float(c.q) == 0.0)):
        return c  # unchanged, so zero support gives Ao == Ai exactly
    a, f = _operational_af(c, s)
    # rbd's chain floors MTTR at 1 h, keeping q: Ao is exact, but when short
    # planned outages bring (1 − a)/f under 1 h the unit's f is not. Only A is
    # read from the operational walk (block_ram); MDT comes from the
    # corrective walk, whose (1 − a)/f is the MDT ≥ the floored MTTR.
    return replace(c, q=1.0 - a, mttr_hours=(1.0 - a) / f)


def _operational_af(c: rbd.Component, s: Support) -> tuple[float, float]:
    """(Ao, outage frequency per hour) of a component with ``q < 1``."""
    lam = rbd._rates(c)[0]
    mdt = _effective_mttr(c) + s.logistic_delay_h + s.spares_wait_h
    f_pm = s.planned_events_per_year / HOURS_PER_YEAR
    p = s.planned_hours_per_year / HOURS_PER_YEAR
    ao = 1.0 / (1.0 + lam * mdt + p)
    return ao, ao * (lam + f_pm)


# ── Blocks ────────────────────────────────────────────────────────────────


def _combine(b, avails: list[float]) -> float:
    if isinstance(b, rbd.Series):
        return math.prod(avails)
    if isinstance(b, rbd.Parallel):
        return 1.0 - math.prod(1.0 - a for a in avails)
    w, thr = rbd._weights_threshold(b)
    return rbd._at_least(avails, w, thr)


def _standby_af(b: rbd.Standby) -> tuple[float, float]:
    r = rbd.standby_rates(b)
    pi = mc.ctmc_stationary(r)
    up = rbd.SB_UP_STATES
    a = float(sum(pi[s] for s in up))
    f = float(sum(pi[s] * r[s, rbd.SB_BOTH_DOWN] for s in up))
    return a, f


def _parts_af(b, leaves: dict[str, tuple[float, float]]) -> tuple[float, float]:
    """(A, f) of a block whose children can give part of their MW: each element
    counts by what its own failure takes from the block."""

    def at(name=None, value=0.0) -> float:
        return rbd._availability(
            b, lambda c: value if c.name == name else leaves[c.name][0]
        )

    inside = [c.name for c in _leaves(b)]
    f = sum(
        (at(name, 1.0) - at(name, 0.0)) * leaves[name][1]
        for name in inside
        if leaves[name][1] != 0.0
    )
    return at(), f


def _leaves(b) -> list:
    if isinstance(b, (rbd.Component, rbd.Standby)):
        return [b]
    return [x for c in b.children for x in _leaves(c)]


def _walk(b, out: list) -> tuple[float, float]:
    """Post-order (A, f) for every block; appends (block, A, f) to ``out``."""
    if isinstance(b, rbd.Component):
        a, f = _component_af(b)
    elif isinstance(b, rbd.Standby):
        a, f = _standby_af(b)
        for c in (b.primary, b.spare):
            out.append((c, *_component_af(c)))
    elif rbd.sums_parts(b):
        for c in b.children:
            _walk(c, out)
        a, f = _parts_af(b, {o.name: (a, f) for o, a, f in out})
    else:
        kids = [_walk(c, out) for c in b.children]
        avails = [k[0] for k in kids]
        a = _combine(b, avails)
        f = 0.0
        for i, (_ai, fi) in enumerate(kids):
            if fi == 0.0:
                continue
            hi = _combine(b, avails[:i] + [1.0] + avails[i + 1 :])
            lo = _combine(b, avails[:i] + [0.0] + avails[i + 1 :])
            f += (hi - lo) * fi
    a = min(1.0, max(0.0, a))
    out.append((b, a, f))
    return a, f


def _operational_tree(b, support: dict[str, Support]):
    if isinstance(b, rbd.Component):
        return operational_component(b, support.get(b.name, NO_SUPPORT))
    if isinstance(b, rbd.Standby):
        return replace(
            b,
            primary=_operational_tree(b.primary, support),
            spare=_operational_tree(b.spare, support),
        )
    return replace(b, children=tuple(_operational_tree(c, support) for c in b.children))


def _without_planned(support: dict[str, Support]) -> dict[str, Support]:
    return {
        k: replace(s, planned_hours_per_year=0.0, planned_events_per_year=0.0)
        for k, s in support.items()
    }


@dataclass(frozen=True)
class BlockRAM:
    """One block's RAM figures (module docstring). Hours, and hours per year
    for ``pm_h_per_yr``.
    ``mtbf_h`` is infinite for a block that never fails, ``mttr_h`` and
    ``mdt_h`` are infinite for one that is never up."""

    name: str
    kind: str
    mtbf_h: float
    mttr_h: float
    mdt_h: float
    pm_h_per_yr: float
    inherent: float
    operational: float

    def as_dict(self) -> dict:
        def num(x: float):
            return None if math.isinf(x) else x

        return {
            "block": self.name,
            "kind": self.kind,
            "mtbf_h": num(self.mtbf_h),
            "mttr_h": num(self.mttr_h),
            "mdt_h": num(self.mdt_h),
            "pm_h_per_yr": self.pm_h_per_yr,
            "inherent_availability": self.inherent,
            "operational_availability": self.operational,
        }


def _kind(b) -> str:
    return type(b).__name__.lower().replace("kofn", "k-of-n")


def _mean_up(a: float, f: float) -> float:
    return math.inf if f == 0.0 else a / f


def _mean_down(a: float, f: float) -> float:
    if f == 0.0:
        return math.inf if a == 0.0 else 0.0
    return (1.0 - a) / f


def block_ram(b, support: Mapping[str, Support] | None = None) -> list[BlockRAM]:
    """RAM figures for every block of ``b``, children before parents; the
    last row is ``b`` itself (the system when ``b`` is the root)."""
    rbd.validate(b)
    sup = _support_map(b, support)
    inherent: list = []
    operational: list = []
    corrective: list = []  # repair + logistic delay + spares, no planned outages
    _walk(b, inherent)
    _walk(_operational_tree(b, sup), operational)  # its f is discarded (MTTR floor)
    _walk(_operational_tree(b, _without_planned(sup)), corrective)
    rows = []
    for (blk, ai, fi), (_o, ao, _fo), (_c, ac, fc) in zip(
        inherent, operational, corrective
    ):
        rows.append(
            BlockRAM(
                name=blk.name,
                kind=_kind(blk),
                mtbf_h=_mean_up(ai, fi),
                mttr_h=_mean_down(ai, fi),
                mdt_h=_mean_down(ac, fc),
                pm_h_per_yr=max(0.0, (ac - ao) * HOURS_PER_YEAR),
                inherent=ai,
                operational=ao,
            )
        )
    return rows


def system_ram(b, support: Mapping[str, Support] | None = None) -> BlockRAM:
    """The system row: ``block_ram(b, support)[-1]``."""
    return block_ram(b, support)[-1]


def ram_table(model, support: Mapping[str, Support] | None = None) -> list[dict]:
    """The Expert per-block table for an ``rbd.RBDModel`` (system row last)."""
    return [r.as_dict() for r in block_ram(model.root, support)]
