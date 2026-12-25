"""
Reliability-block diagram (RBD): steady-state availability of a supply
system built from series, parallel, k-of-n and standby blocks.

Spec: ``.scratch/dc-template-study-chain/spec.md`` §2.1 stage 4 (RAM), issue
13; owner decision DC-CHAIN-D2 (series, parallel, k-of-n and standby blocks,
the closed form cross-checked by sequential Monte Carlo).

The model is the textbook one (Billinton & Allan, *Reliability Evaluation of
Engineering Systems*, ch. 9 and 11):

* every **component** is a two-state repairable unit given by its forced
  unavailability ``q`` and mean time to repair, the same pair the adequacy
  engines read through ``occurrence.resolve_outage_params``;
* components fail and are repaired **independently** (one repair crew each).
  common-cause groups (beta factor) and maintenance windows are issue 15's
  ``common_cause`` and ``maintenance`` modules, which condition this closed
  form on the shared events and feed ``component_paths`` their ``shocks``;
* a **series** block is up when every child is up, a **parallel** block when
  any child is, a **k-of-n** block when at least ``k`` children are up, or,
  in its capacity form, when the up children's MW reach a threshold (the
  generalised k-of-n a fleet of unequal units needs);
* a **standby** block is one running primary and one cold spare (the spare
  cannot fail while idle) behind a changeover that fails on demand with
  probability ``p``. It is the one block whose members are NOT independent,
  so its closed form is the stationary solution of its four-state Markov
  chain, not a product of availabilities.

The closed form needs each component to appear ONCE in the tree (a repeated
component would be counted as two independent ones); ``validate`` refuses a
repeated name.

**The cross-check** (``cross_check``) simulates the same tree with the
sequential MC's own machinery: ``mc.sample_unit_states`` runs every
independent component on exactly the two-state chain ``mc.sample_capacity``
uses, and ``mc.sample_ctmc_states`` runs each standby block's chain. Both
start stationary, so each hour's marginal is the closed form's and the
per-draw time-average is unbiased; the band is ``mc._mean_ci``'s 95 % normal
interval across independent draws.

``template_rbd`` builds the diagram from the network's tags alone, with no
user input; ``rbd_table`` is the Expert RBD table.
"""

from __future__ import annotations

import math
import operator
from dataclasses import dataclass, field, replace
from typing import NamedTuple

import numpy as np
import pandas as pd

from services.adequacy import mc
from services.adequacy.metrics import HOURS_PER_YEAR

# Capacity sums are compared to the threshold with this slack so that float
# dust (10 × 3.8 MW vs 38 MW) cannot fail a block that is exactly sufficient.
MW_TOL = 1e-9

# Standby chain states. "Running" names which unit carries the load.
SB_BOTH_OK = 0  # primary running, spare idle and healthy
SB_SPARE_RUNNING = 1  # primary under repair, spare running
SB_BOTH_DOWN = 2  # nothing running: system down
SB_SPARE_DOWN = 3  # primary running, spare under repair
SB_UP_STATES = (SB_BOTH_OK, SB_SPARE_RUNNING, SB_SPARE_DOWN)


# ── Blocks ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Component:
    """One repairable two-state unit (a leaf of the diagram).

    ``q`` is the forced unavailability in [0, 1) and ``mttr_hours`` the mean
    time to repair; ``capacity_mw`` weighs it in a capacity k-of-n block.
    ``source`` and ``note`` carry the provenance to the RBD table."""

    name: str
    q: float
    mttr_hours: float
    capacity_mw: float = 0.0
    source: str = ""
    note: str = ""
    #: The network's element this is one unit of; "" where it is the element itself.
    asset: str = ""


def asset_of(c: Component) -> str:
    """The network's name for what ``c`` is, or is one unit of."""
    return c.asset or c.name


def units_of(b) -> dict[str, tuple[Component, ...]]:
    """``{the network's name: its units}`` of every generator that ``b`` splits."""
    out: dict[str, tuple] = {}
    for c in components(b):
        if c.asset:
            out[c.asset] = (*out.get(c.asset, ()), c)
    return out


@dataclass(frozen=True)
class Series:
    name: str
    children: tuple
    capacity_mw: float | None = None


@dataclass(frozen=True)
class Parallel:
    name: str
    children: tuple
    capacity_mw: float | None = None


@dataclass(frozen=True)
class KofN:
    """Up when ``k`` children are up, or (capacity form) when the capacity of
    the up children reaches ``threshold_mw``. Exactly one of the two is set.
    ``partial`` (``shared_path``): inside another capacity form the block gives
    the MW of its up children, at most ``capacity_mw``, not all or nothing. Its
    own availability is still that of its threshold. ``first_mw`` is what they
    feed before the block gives anything."""

    name: str
    children: tuple
    k: int | None = None
    threshold_mw: float | None = None
    capacity_mw: float | None = None
    partial: bool = False
    first_mw: float = 0.0


def shared_path(name: str, units, most_mw: float, first_mw: float = 0.0) -> KofN:
    """Units behind one step-up transformer, fuel line or link (in series with
    it): what runs is supplied, less ``first_mw`` that is needed on their side
    of the path, at most ``most_mw`` (E6-23)."""
    return KofN(
        name,
        tuple(units),
        threshold_mw=most_mw + first_mw,
        capacity_mw=most_mw,
        partial=True,
        first_mw=first_mw,
    )


def given_mw(b, mw):
    """What a block that ``gives_part`` hands on of its children's ``mw`` (a number or an array)."""
    return np.clip(mw - getattr(b, "first_mw", 0.0), 0.0, capacity_mw(b))


@dataclass(frozen=True)
class Standby:
    """A running ``primary`` and a cold ``spare``: the changeover to the spare
    fails with probability ``switch_failure_prob`` on each demand, and the
    spare then waits for its own repair (a failed start). When the primary is
    repaired it takes the load back and the spare returns to idle."""

    name: str
    primary: Component
    spare: Component
    switch_failure_prob: float = 0.0
    capacity_mw: float | None = None


Block = Component | Series | Parallel | KofN | Standby


def _children(b) -> tuple:
    if isinstance(b, Component):
        return ()
    if isinstance(b, Standby):
        return (b.primary, b.spare)
    return tuple(b.children)


def components(b) -> list[Component]:
    """Every component of the tree, depth first."""
    if isinstance(b, Component):
        return [b]
    out: list[Component] = []
    for c in _children(b):
        out.extend(components(c))
    return out


def capacity_mw(b) -> float:
    """A block's capacity: its own when set, else a component's nameplate, a
    series block's smallest child (the bottleneck) or a standby block's
    smaller unit. Parallel and k-of-n blocks have no implied capacity; give
    one when such a block sits inside a capacity k-of-n."""
    own = getattr(b, "capacity_mw", None)
    if own is not None:
        return float(own)
    if isinstance(b, Series) and b.children:
        return min(capacity_mw(c) for c in b.children)
    if isinstance(b, Standby):
        return min(capacity_mw(b.primary), capacity_mw(b.spare))
    raise ValueError(f"block {b.name} has no capacity: set capacity_mw")


def _finite(x) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def validate(b) -> None:
    """Refuse a tree the closed form would silently misread."""
    _validate(b)
    names = [c.name for c in components(b)]
    seen, dup = set(), set()
    for nm in names:
        (dup if nm in seen else seen).add(nm)
    if dup:
        raise ValueError(
            f"component(s) {sorted(dup)} appear more than once; "
            "the closed form assumes each failure is independent"
        )


def _validate(b) -> None:
    if isinstance(b, Component):
        if not _finite(b.q) or not 0.0 <= float(b.q) <= 1.0:
            raise ValueError(
                f"component {b.name}: unavailability {b.q} must be in [0, 1]"
            )
        # q = 1 is a unit of UNKNOWN reliability taken as failed (fails
        # closed); it has no repair process, so no MTTR is asked of it.
        if float(b.q) < 1.0 and (
            not _finite(b.mttr_hours) or float(b.mttr_hours) <= 0.0
        ):
            raise ValueError(
                f"component {b.name}: MTTR {b.mttr_hours} h must be positive"
            )
        if not _finite(b.capacity_mw) or float(b.capacity_mw) < 0.0:
            raise ValueError(
                f"component {b.name}: capacity {b.capacity_mw} MW must be non-negative"
            )
        return
    if isinstance(b, Standby):
        p = b.switch_failure_prob
        if not _finite(p) or not 0.0 <= float(p) <= 1.0:
            raise ValueError(
                f"standby {b.name}: switch failure probability {p} must be in [0, 1]"
            )
        if not (isinstance(b.primary, Component) and isinstance(b.spare, Component)):
            raise ValueError(f"standby {b.name}: primary and spare must be components")
        for c in (b.primary, b.spare):
            if _finite(c.q) and float(c.q) >= 1.0:
                raise ValueError(
                    f"standby {b.name}: {c.name} has unknown "
                    "reliability (q = 1); a standby pair needs "
                    "both units' rates"
                )
    elif not isinstance(b, (Series, Parallel, KofN)):
        raise TypeError(f"not an RBD block: {b}")
    elif not b.children:
        raise ValueError(f"block {b.name} has no children")
    own = b.capacity_mw
    if own is not None and (not _finite(own) or float(own) < 0.0):
        raise ValueError(f"block {b.name}: capacity {own} MW must be non-negative")
    if isinstance(b, KofN):
        if (b.k is None) == (b.threshold_mw is None):
            raise ValueError(f"k-of-n {b.name}: set exactly one of k and threshold_mw")
        if b.k is not None and not (
            isinstance(b.k, (int, np.integer)) and 1 <= b.k <= len(b.children)
        ):
            raise ValueError(
                f"k-of-n {b.name}: k={b.k} must be an integer in 1..{len(b.children)}"
            )
        if b.partial and (b.threshold_mw is None or b.capacity_mw is None):
            raise ValueError(
                f"k-of-n {b.name}: a partial block needs a threshold and a capacity"
            )
        if b.threshold_mw is not None:
            if not _finite(b.threshold_mw) or float(b.threshold_mw) <= 0.0:
                raise ValueError(
                    f"k-of-n {b.name}: threshold {b.threshold_mw} MW must be positive"
                )
            for c in b.children:
                capacity_mw(c)  # raises when a child has none
    for c in _children(b):
        _validate(c)


# ── Closed form ───────────────────────────────────────────────────────────


def _rates(c: Component) -> tuple[float, float]:
    """(failure rate λ, repair rate μ) per hour, from (q, MTTR) exactly as the
    MC's chain reads them (MTTR floored at one hour, MTTF = MTTR(1−q)/q)."""
    t = mc.transition_probs(c.q, c.mttr_hours, name=c.name)
    lam = 0.0 if math.isinf(t.mttf_hours) else 1.0 / t.mttf_hours
    return lam, 1.0 / t.mttr_hours


def standby_rates(b: Standby) -> np.ndarray:
    """The standby block's CTMC rate matrix (states ``SB_*``)."""
    l1, m1 = _rates(b.primary)
    l2, m2 = _rates(b.spare)
    p = float(b.switch_failure_prob)
    r = np.zeros((4, 4))
    r[SB_BOTH_OK, SB_SPARE_RUNNING] = l1 * (1.0 - p)
    r[SB_BOTH_OK, SB_BOTH_DOWN] = l1 * p
    r[SB_SPARE_RUNNING, SB_BOTH_OK] = m1
    r[SB_SPARE_RUNNING, SB_BOTH_DOWN] = l2
    r[SB_BOTH_DOWN, SB_SPARE_DOWN] = m1
    r[SB_BOTH_DOWN, SB_SPARE_RUNNING] = m2
    r[SB_SPARE_DOWN, SB_BOTH_OK] = m2
    r[SB_SPARE_DOWN, SB_BOTH_DOWN] = l1
    return r


def _at_least(avails, weights, threshold: float) -> float:
    """P(Σ weightᵢ·upᵢ ≥ threshold) for independent children, exact: the
    distribution of the up capacity is built one child at a time."""
    dist = {0.0: 1.0}
    for a, w in zip(avails, weights):
        nxt: dict[float, float] = {}
        for cap, p in dist.items():
            up = round(cap + w, 9)
            nxt[up] = nxt.get(up, 0.0) + p * a
            nxt[cap] = nxt.get(cap, 0.0) + p * (1.0 - a)
        dist = nxt
    return sum(p for cap, p in dist.items() if cap >= threshold - MW_TOL)


def _weights_threshold(b: KofN) -> tuple[list[float], float]:
    if b.k is not None:
        return [1.0] * len(b.children), float(b.k)
    return [capacity_mw(c) for c in b.children], float(b.threshold_mw)


def gives_part(b) -> bool:
    """Whether the block can supply part of its MW: a ``partial`` k-of-n, or one
    in series with its path."""
    if isinstance(b, Series):
        return any(gives_part(c) for c in b.children)
    return isinstance(b, KofN) and b.partial


def sums_parts(b) -> bool:
    """Whether ``b`` is a capacity form over a block that ``gives_part``."""
    return (
        isinstance(b, KofN) and b.k is None and any(gives_part(c) for c in b.children)
    )


def _joined(spreads, how) -> dict[float, float]:
    """The spread of ``how`` (sum or min) over independent spreads of MW."""
    first, *rest = spreads
    dist = dict(first)
    for one in rest:
        nxt: dict[float, float] = {}
        for cap, p in dist.items():
            for mw, q in one.items():
                to = round(how(cap, mw), 9)
                nxt[to] = nxt.get(to, 0.0) + p * q
        dist = nxt
    return dist


def _spread(b, leaf=None) -> dict[float, float]:
    """``{MW the block gives: probability}``, exact."""
    if not gives_part(b):
        a = _availability(b, leaf)
        return {capacity_mw(b): a, 0.0: 1.0 - a} if capacity_mw(b) else {0.0: 1.0}
    how = operator.add if isinstance(b, KofN) else min
    if isinstance(b, KofN):
        kids = [_spread(c, leaf) for c in b.children]
    else:  # up or down as a whole, except the part that gives what it can
        kids = [
            _spread(c, leaf)
            if gives_part(c)
            else {math.inf: _availability(c, leaf), 0.0: 1.0 - _availability(c, leaf)}
            for c in b.children
        ]
    out: dict[float, float] = {}
    for mw, p in _joined(kids, how).items():
        to = float(given_mw(b, mw))
        out[to] = out.get(to, 0.0) + p
    return out


def _leaf(b) -> float:
    if isinstance(b, Component):
        return 1.0 - float(b.q)
    pi = mc.ctmc_stationary(standby_rates(b))
    return float(sum(pi[s] for s in SB_UP_STATES))


def _availability(b, leaf=None) -> float:
    """``leaf``: another availability for each component and standby block."""
    if isinstance(b, (Component, Standby)):
        return (leaf or _leaf)(b)
    if isinstance(b, Series):
        return math.prod(_availability(c, leaf) for c in b.children)
    if isinstance(b, Parallel):
        return 1.0 - math.prod(1.0 - _availability(c, leaf) for c in b.children)
    if sums_parts(b):
        given = _joined([_spread(c, leaf) for c in b.children], operator.add)
        return sum(p for mw, p in given.items() if mw >= b.threshold_mw - MW_TOL)
    w, thr = _weights_threshold(b)
    return _at_least([_availability(c, leaf) for c in b.children], w, thr)


def availability(b) -> float:
    """Steady-state availability of block ``b`` (closed form)."""
    validate(b)
    return min(1.0, max(0.0, _availability(b)))


# ── Monte Carlo cross-check ───────────────────────────────────────────────


@dataclass(frozen=True)
class CrossCheck:
    closed_form: float
    mc_mean: float
    mc_ci: tuple[float, float]
    mc_sem: float
    draws: int
    hours: int
    seed: object

    @property
    def agrees(self) -> bool:
        """The closed form lies inside the MC's 95 % band."""
        lo, hi = self.mc_ci
        return lo <= self.closed_form <= hi


def _standbys(b) -> list[Standby]:
    if isinstance(b, Component):
        return []
    if isinstance(b, Standby):
        return [b]
    out: list[Standby] = []
    for c in b.children:
        out.extend(_standbys(c))
    return out


def _independent(b) -> list[Component]:
    if isinstance(b, Component):
        return [b]
    if isinstance(b, Standby):
        return []
    out: list[Component] = []
    for c in b.children:
        out.extend(_independent(c))
    return out


def _up_paths(b, comp_up: dict, sb_up: dict) -> np.ndarray:
    if isinstance(b, Component):
        return comp_up[b.name]
    if isinstance(b, Standby):
        return sb_up[b.name]
    paths = [_up_paths(c, comp_up, sb_up) for c in b.children]
    if isinstance(b, Series):
        return np.logical_and.reduce(paths)
    if isinstance(b, Parallel):
        return np.logical_or.reduce(paths)
    if sums_parts(b):
        given = sum(_mw_paths(c, comp_up, sb_up) for c in b.children)
        return given >= b.threshold_mw - MW_TOL
    w, thr = _weights_threshold(b)
    total = np.zeros(paths[0].shape)
    for wi, p in zip(w, paths):
        total += wi * p
    return total >= thr - MW_TOL


def _mw_paths(b, comp_up: dict, sb_up: dict) -> np.ndarray:
    """The MW the block gives in every hour of every draw (``_spread``)."""
    if not gives_part(b):
        return capacity_mw(b) * _up_paths(b, comp_up, sb_up)
    if isinstance(b, KofN):
        given = sum(_mw_paths(c, comp_up, sb_up) for c in b.children)
    else:
        given = np.minimum.reduce(
            [
                _mw_paths(c, comp_up, sb_up)
                if gives_part(c)
                else np.where(_up_paths(c, comp_up, sb_up), np.inf, 0.0)
                for c in b.children
            ]
        )
    return given_mw(b, given)


def component_paths(
    b,
    *,
    hours: int = int(HOURS_PER_YEAR),
    draws: int = 200,
    seed=0,
    shocks=(),
) -> tuple[dict, dict]:
    """Each component's and each standby block's up path, ``(draws, hours)``
    bool (True = up), as ``({component: path}, {standby block: path})``.

    ``shocks`` are shared outage events (issue 15's common-cause groups):
    each has ``name``, ``q``, ``mttr_hours`` and ``members`` (component
    names) and runs the same two-state chain as a component, on a third
    stream spawned after the unit and standby streams, so a tree without
    shocks draws exactly what it drew before. A member is up when its own
    chain AND every shock it belongs to are up.
    """
    validate(b)
    hours, draws = int(hours), int(draws)
    if hours <= 0 or draws <= 0:
        raise ValueError("hours and draws must be positive")
    root_seed = np.random.SeedSequence(seed)
    unit_seed, standby_seed = root_seed.spawn(2)
    comps = [c for c in _independent(b) if float(c.q) < 1.0]
    states = mc.sample_unit_states(comps, hours, draws, unit_seed)
    comp_up = {c.name: states[i] for i, c in enumerate(comps)}
    dead = np.zeros((draws, hours), dtype=bool)
    comp_up.update({c.name: dead for c in _independent(b) if float(c.q) >= 1.0})
    shocks = tuple(shocks)
    unknown = sorted({nm for sh in shocks for nm in sh.members} - comp_up.keys())
    if unknown:
        raise ValueError(
            f"{unknown} are not components outside a standby block of {b.name}"
        )
    if shocks:
        (shock_seed,) = root_seed.spawn(1)
        shock_up = mc.sample_unit_states(shocks, hours, draws, shock_seed)
        for j, sh in enumerate(shocks):
            for name in sh.members:
                comp_up[name] = comp_up[name] & shock_up[j]
    sbs = _standbys(b)
    streams = np.random.default_rng(standby_seed).spawn(len(sbs)) if sbs else []
    sb_up = {
        s.name: np.isin(
            mc.sample_ctmc_states(standby_rates(s), hours, draws, streams[j]),
            SB_UP_STATES,
        )
        for j, s in enumerate(sbs)
    }
    return comp_up, sb_up


def system_paths(
    b,
    *,
    hours: int = int(HOURS_PER_YEAR),
    draws: int = 200,
    seed=0,
    shocks=(),
) -> np.ndarray:
    """System up path, ``(draws, hours)`` bool (True = up), from
    ``component_paths``."""
    comp_up, sb_up = component_paths(
        b, hours=hours, draws=draws, seed=seed, shocks=shocks
    )
    return _up_paths(b, comp_up, sb_up)


def simulate(
    b, *, hours: int = int(HOURS_PER_YEAR), draws: int = 200, seed=0
) -> np.ndarray:
    """Per-draw availability (time-average over ``hours``), ``(draws,)``."""
    return system_paths(b, hours=hours, draws=draws, seed=seed).mean(axis=1)


def cross_check(
    b, *, hours: int = int(HOURS_PER_YEAR), draws: int = 200, seed=0
) -> CrossCheck:
    """Closed form against the sequential MC on the same tree."""
    per_draw = simulate(b, hours=hours, draws=draws, seed=seed)
    m, ci, sem = mc._mean_ci(per_draw)
    return CrossCheck(
        closed_form=availability(b),
        mc_mean=m,
        mc_ci=ci,
        mc_sem=sem,
        draws=int(draws),
        hours=int(hours),
        seed=seed,
    )


# ── The template RBD, from network tags ───────────────────────────────────


@dataclass(frozen=True)
class RBDModel:
    """A diagram built from a network, with what it left out and why."""

    root: Series
    not_credited: tuple = ()
    assumptions: dict = field(default_factory=dict)


class NoDiagram(ValueError):
    """The network has no reliability diagram. ``plain``: why, and what to do, in the
    app's words."""

    def __init__(self, message: str, plain: str) -> None:
        super().__init__(message)
        self.plain = plain


def plain_refusal(exc: Exception) -> str:
    return getattr(exc, "plain", None) or str(exc)


#: ``RBDModel.assumptions`` key marking a diagram of a staged network's whole
#: asset table: a catalogue of names and rates, never an availability
#: (``refuse_all_periods``).
ALL_PERIODS = "all_periods"


class NoCriticalLoad(NoDiagram):
    """The critical bus carries no load: there is nothing to supply."""


class PeriodDiagramError(NoDiagram):
    """Periods with critical load that have no diagram, each with its cause in
    ``causes``. ``models`` holds the other periods, as ``period_rbds`` does."""

    def __init__(self, causes: dict, models: dict):
        self.causes = {p: str(why) for p, why in causes.items()}
        self.models = dict(models)
        super().__init__(
            ", and ".join(f"in {p}, {why}" for p, why in self.causes.items()),
            " ".join(f"In {p}: {plain_refusal(why)}" for p, why in causes.items()),
        )


def refuse_all_periods(model) -> None:
    """Refuse a staged network's all-periods diagram as a figure: it counts
    retired and future assets and the highest peak of the horizon."""
    if (getattr(model, "assumptions", None) or {}).get(ALL_PERIODS):
        raise ValueError(
            "this diagram holds the assets of every investment period: "
            "availability is read per period (rbd.period_rbds)"
        )


class _PeriodView:
    """``n`` as one period block of the snapshot axis sees it, read-only and
    without a copy (a solved network refuses one): the rows in service
    (``activity``'s rule, vintages included), each branch or unit at that
    period's capacity, a connection at no more than its energized MW, and the
    period's own snapshots. Anything else is ``n``'s own. ``every_row`` keeps
    the rows out of service too."""

    #: Component frame -> (PyPSA class, capacity attribute, None for a load).
    _FRAMES = {
        "generators": ("Generator", "p_nom"),
        "storage_units": ("StorageUnit", "p_nom"),
        "links": ("Link", "p_nom"),
        "lines": ("Line", "s_nom"),
        "transformers": ("Transformer", "s_nom"),
        "loads": ("Load", None),
    }

    def __init__(self, n, block: tuple, every_row: bool = False):
        label, start, end = block
        self._n = n
        self._every_row = every_row
        self.snapshots = n.snapshots[start:end]
        for comp, (cls, attr) in self._FRAMES.items():
            setattr(self, comp, self._in_service(comp, cls, attr, label))

    def __getattr__(self, name):
        return getattr(self._n, name)

    def _in_service(self, comp: str, cls: str, attr: str | None, label):
        from services.adequacy.activity import active_mask, period_capacities

        df = getattr(self._n, comp)
        if df.empty:
            return df
        keep = active_mask(self._n, comp, label).reindex(df.index).fillna(False)
        keep = keep.astype(bool) | self._every_row
        staged = isinstance(label, int)
        if attr is None or not (staged or comp == "links"):
            return df[keep]
        # One period: every size is its row's own, and only a schedule caps it.
        caps = period_capacities(self._n, comp, cls, attr, label) if staged else {}
        # A vintage outlives its parent row, so a built one keeps the row.
        for name, mw in caps.items():
            keep[name] = keep[name] or mw > 0.0
        df = df[keep].copy()
        # After the rows are settled: a schedule caps a link, never revives it.
        if comp == "links":
            caps = self._energized(df, caps, label if staged else "all")
        for name, mw in caps.items():
            if name in df.index:
                # Read back as given by ``solved_capacity`` and the branch rule.
                df.loc[name, f"{attr}_opt"] = mw
                df.loc[name, f"{attr}_extendable"] = True
        return df

    def _energized(self, df, caps: dict, label: int | str) -> dict:
        """``caps`` with each scheduled link of ``df`` at no more than the
        least MW its connection is energized for in the period (``"all"``:
        a network with one period)."""
        from services.adequacy.copt import solved_capacity
        from services.adequacy.energization import (
            energized_links,
            energized_mw_by_period,
        )

        out = dict(caps)
        for link in df.index.intersection(energized_links(self._n)):
            mw = (energized_mw_by_period(self._n, link) or {}).get(str(label))
            cap = out.get(link, solved_capacity(df.loc[link]))
            if mw is not None and mw < cap:
                out[link] = max(mw, 0.0)
        return out

    def get_switchable_as_dense(self, component: str, attr: str):
        return self._n.get_switchable_as_dense(component, attr, self.snapshots)


def _critical_peak(n, critical: set) -> float:
    from services.adequacy import critical_load

    at = [x for x, b in n.loads["bus"].items() if b in critical]
    return float(critical_load.load_mw(n, at).max(initial=0.0))


class _WayIn(NamedTuple):
    """A grid import link into the source bus, from the bus ``far``."""

    name: str
    far: str
    nominal_mw: float
    lowest_pu: float
    efficiency: float

    @property
    def full_mw(self) -> float:
        return self.nominal_mw * self.efficiency

    @property
    def carries_mw(self) -> float:
        """MW it can bring in every hour it is in service."""
        return self.full_mw * self.lowest_pu


def _worst(n, link: str, attr: str, worst, default: float) -> float:
    """The link's ``attr`` in its worst hour of the periods it is in service."""
    from services.adequacy.activity import active_mask, period_blocks
    from services.solver.adequacy import _link_value

    snaps = n.snapshots
    if isinstance(snaps, pd.MultiIndex):
        there = [
            b[0]
            for b in period_blocks(snaps)
            if active_mask(n, "links", b[0]).get(link, False)
        ]
        snaps = snaps[snaps.get_level_values(0).isin(there)]
    return _link_value(n, link, attr, snaps, worst, default)[0]


def _way_in(n, link: str, src: str) -> _WayIn | None:
    """How ``link`` brings power to ``src``, or None when it ends elsewhere."""
    from services.adequacy.copt import solved_capacity

    row = n.links.loc[link]
    if src not in (row.bus0, row.bus1) or not row.get("active", True):
        return None
    forward = row.bus1 == src
    pu = (
        _worst(n, link, "p_max_pu", min, 1.0)
        if forward
        else -_worst(n, link, "p_min_pu", max, 0.0)
    )
    if not forward and pu <= 0.0:
        return None  # it can't run that way in every hour
    return _WayIn(
        name=link,
        far=str(row.bus0 if forward else row.bus1),
        nominal_mw=solved_capacity(row),
        lowest_pu=min(1.0, max(0.0, pu)),
        efficiency=_worst(n, link, "efficiency", min, 1.0),
    )


def _needed_at(n, bus: str, links_in) -> tuple[float, float]:
    """MW that the units on ``bus`` serve before the site: the bus's own load at
    its peak, and what its other branches can carry away. The site is not told
    how the units are shared, so both count in full, which is the lower figure."""
    from services.adequacy import critical_load
    from services.adequacy.copt import solved_capacity

    loads = critical_load.load_mw(n, n.loads.index[n.loads["bus"] == bus])
    away = 0.0
    for name, row in n.links[n.links[["bus0", "bus1"]].eq(bus).any(axis=1)].iterrows():
        if name in links_in or not row.get("active", True):
            continue
        out = _worst(n, name, "p_min_pu", min, 0.0) < 0.0
        if row.bus0 == bus or out:
            away += solved_capacity(row)
    for comp in ("lines", "transformers"):
        for _, row in getattr(n, comp).iterrows():
            if bus in (row.bus0, row.bus1) and row.get("active", True):
                away += float(row.s_nom_opt if row.s_nom_extendable else row.s_nom)
    return max(0.0, float(loads.max(initial=0.0))), away


def _not_credited(name, component: str, cap: float, note: str) -> dict:
    return {"name": name, "component": component, "capacity_mw": cap, "note": note}


def _component(name: str, params: pd.DataFrame, cap: float) -> Component:
    from services.adequacy.occurrence import basis_refusal

    row = params.loc[name]
    source = str(row["source"])
    if source == "missing":
        # GK A standing ruling (#1729 R2): unknown reliability on a supply
        # path fails closed. Never "assumed always up".
        return Component(
            name,
            1.0,
            float("nan"),
            cap,
            source,
            "assumed failed: no outage data (fails closed)",
        )
    if (why := basis_refusal(row)) is not None:
        # LG-13b: a basis outside FOR/EFORd is no usable data — it fails
        # closed exactly as missing data does, and the note names it.
        return Component(
            name,
            1.0,
            float("nan"),
            cap,
            source,
            f"assumed failed: outage-rate {why} is not FOR or EFORd "
            "(refused; fails closed)",
        )
    return Component(name, float(row["rate"]), float(row["mttr_hours"]), cap, source)


def _step_up_branches(n, src, crit, skip: set) -> tuple[dict, dict]:
    """Buses that reach the source bus through one explicit step-up branch,
    and why each other bus does not.

    Returns ``(step_ups, refused)``: ``step_ups`` is ``{bus: (component,
    name, MW delivered)}`` for each bus outside the site, the source and
    ``skip``, below the source bus's voltage, whose only branch is a rated
    transformer or line to the source bus, or a rated link from it into the
    source bus (issue 14, GK C1: that branch is the unit's step-up, so no
    library block is added for it); ``refused`` is ``{bus: reason}`` for
    every other bus outside the site, the source and ``skip``. A branch is
    rated at ``s_nom × min s_max_pu`` (a link at ``p_nom × min p_max_pu ×
    efficiency``, in its own direction), the least it delivers in any hour.
    Topology and voltage only, never names."""
    from services.adequacy.copt import solved_capacity

    def min_pu(comp: str, attr: str, name) -> float:
        dense = n.get_switchable_as_dense(comp, attr)
        return float(dense[name].min()) if name in dense.columns else 1.0

    touching: dict = {}
    for name, row in n.links.iterrows():
        cap = (
            solved_capacity(row)
            * min_pu("Link", "p_max_pu", name)
            * float(row.get("efficiency", 1.0))
        )
        for b in {row.bus0, row.bus1}:
            if row.bus0 == b and row.bus1 == src:
                way = "into"
            elif row.bus1 == b and row.bus0 == src:
                way = "reversed"
            else:
                way = "elsewhere"
            touching.setdefault(b, []).append(("links", name, way, cap))
    for comp, cls in (("lines", "Line"), ("transformers", "Transformer")):
        for name, row in getattr(n, comp).iterrows():
            nom = row.s_nom_opt if row.s_nom_extendable else row.s_nom
            cap = float(nom) * min_pu(cls, "s_max_pu", name)
            for b, far in ((row.bus0, row.bus1), (row.bus1, row.bus0)):
                way = "into" if far == src else "elsewhere"
                touching.setdefault(b, []).append((comp, name, way, cap))
    v = n.buses.v_nom.astype(float)
    out: dict = {}
    refused: dict = {}
    for b in n.buses.index:
        if b in skip or b in (src, crit):
            continue
        branches = touching.get(b, [])
        if not branches:
            refused[b] = "its bus has no branch to the source bus"
        elif len(branches) > 1:
            refused[b] = (
                "its bus has several branches (parallel or onward): "
                "not one step-up into the source bus"
            )
        # A step-UP: the unit's bus is below the source bus's voltage.
        elif not v[b] < v[src]:
            refused[b] = "its bus is not below the source bus's voltage: not a step-up"
        else:
            comp, name, way, cap = branches[0]
            if way == "reversed":
                refused[b] = f"its link {name} runs out of the source bus (reversed)"
            elif way != "into":
                refused[b] = (
                    f"its branch {name} does not reach the source bus "
                    "(a chain of branches)"
                )
            elif not cap > 0.0:
                refused[b] = f"its step-up branch {name} has no rating"
            else:
                out[b] = (comp, name, cap)
    return out, refused


def template_rbd(
    n, *, balance_of_plant: bool = True, units=None, period=None
) -> RBDModel:
    """The site's RBD from its tags and topology, with no user input; no
    component is picked by its name.

    * **The site** is the bus tagged ``eh_critical`` (``eh_study.
      critical_buses``, the firm-capacity cap's site rule); the success
      criterion is its peak load (non-critical load is shed in an outage),
      read from the network's ``p_set`` as stored: a solver-side load
      scaling (a run's demand multiplier) is not applied here.
      This version takes one such bus and refuses none or several. A load marked
      critical itself on the source bus adds to what the supply must deliver, not to
      what the feeders carry; one on any other bus is refused.
    * **The feeders** are the rated branches between the site and one other
      bus, the **source bus**: links whose ``bus1`` is the site, and lines and
      transformers with an end there. Together they must carry the peak (a
      capacity k-of-n), each with its own outage data.
    * **The supply** at the source bus is a capacity k-of-n over each **grid
      interface** (a ``grid_import`` link, selected as the adequacy margin
      selects it, in series with the generators on its upstream bus, so grid
      supply is capped by its link) and the dispatchable generators on the
      source bus. It must deliver the peak grossed up by the feeder losses.
    * A branch or unit counts only with a capacity above 0
      (``copt.solved_capacity``: an unsized extendable is 0 MW); a static
      ``p_max_pu`` is folded into a generator's capacity exactly as COPT and
      the MC fold it (``copt.static_fold_factor``). Variable
      generation (a ``p_max_pu`` series), units whose ``p_max_pu`` already
      holds their outages (``p_max_pu_includes_outages``: their rate is
      zeroed, so a two-state block has nothing to use), storage (energy-limited: a UPS
      rides through, it does not cover a repair time) and unsized units are
      listed as not credited, each with its reason.

    Outage data come from ``occurrence.resolve_outage_params``. A credited
    unit without any is taken as FAILED (q = 1) and flagged: unknown
    reliability on a supply path fails closed (GK A standing ruling).

    ``units`` (``unit_sizes.UnitSources``) draws a generator of a known unit size as
    that many units, each with the generator's own outage data and its name in
    ``asset`` (E6-23); one of no known size stays one unit, and
    ``assumptions["unit_sizes"]`` says so. Without it every generator is one unit.

    With ``balance_of_plant`` (the default) the step-up transformers, fuel
    supply, MV switchgear, cooling, controls and protection blocks of issue
    14 are added (``bop.with_balance_of_plant``); without it the diagram is
    the network's own branches and units only.

    ``period`` is a label of ``activity.period_blocks`` (an investment period,
    or ``"ALL"`` on a flat axis): the diagram then holds only what is in
    service in it, at its own peak and its connection's energized MW
    (``_PeriodView``). Without it the diagram holds every asset of the table, on
    a flat axis with the connection at its energized MW as well.
    On a staged network that is a catalogue of names and rates, marked
    ``ALL_PERIODS`` and refused as a figure; ``period_rbds`` gives the
    diagrams a figure is read from.
    """
    from services.adequacy import critical_load
    from services.adequacy.activity import period_blocks
    from services.adequacy.copt import solved_capacity, static_fold_factor
    from services.adequacy.demand import loads_off, refuse_no_load
    from services.adequacy.eh_study import critical_buses
    from services.carrier_kind import electric_buses
    from services.adequacy.occurrence import resolve_outage_params
    from services.adequacy.slack import slack_generator_mask
    from services.solver.adequacy import _grid_imports

    whole = n  # a period's view leaves out the loads that are switched off
    blocks = {b[0]: b for b in period_blocks(n.snapshots)}
    if period is not None:
        n = _PeriodView(n, blocks[period])
    elif "ALL" in blocks:
        # A flat network's whole table is read as a figure too (the FMECA).
        n = _PeriodView(n, blocks["ALL"], every_row=True)
    critical = critical_buses(n)
    if len(critical) != 1:
        raise NoDiagram(
            "template RBD needs exactly one bus tagged "
            f"eh_critical, found {sorted(critical)}",
            f"Several buses are marked as critical: {critical_load.quoted(sorted(critical))}. "
            "Keep the mark on one."
            if critical
            else "No bus is marked as critical. Select the bus on the map and tick "
            "“Critical bus” in its properties.",
        )
    crit = critical[0]
    peak = _critical_peak(n, {crit})
    here = whole.loads.index[whole.loads.bus == crit]
    refuse_no_load(whole, here, f"load on the critical bus {crit}")
    off = [x for x in loads_off(whole) if x in here]
    # A marked load on another bus can run while this one has none: that is a load to
    # supply without a diagram, not a period without one.
    beside = sorted(critical_load.loads_beside(n))
    if peak <= 0.0:
        none = not critical_load.load_mw(n, beside).any()
        raise (NoCriticalLoad if none else NoDiagram)(
            f"critical bus {crit} carries no load",
            f"The critical bus “{crit}” has no load. Mark the bus of the load that must "
            "stay on.",
        )

    params = {
        c: resolve_outage_params(n, c)
        for c in ("generators", "links", "lines", "transformers")
        if not getattr(n, c).empty
    }

    # Feeders: (component, name, far bus, delivered MW, efficiency).
    feeders: list[tuple] = []
    for name, row in n.links[n.links.bus1 == crit].iterrows():
        eff = float(row.get("efficiency", 1.0))
        feeders.append(("links", name, row.bus0, solved_capacity(row) * eff, eff))
    for comp in ("lines", "transformers"):
        df = getattr(n, comp)
        for name, row in df[(df.bus0 == crit) | (df.bus1 == crit)].iterrows():
            far = row.bus1 if row.bus0 == crit else row.bus0
            # An unsized extendable branch is 0 MW, as copt.solved_capacity
            # reads an unsized extendable generator.
            nom = row.s_nom_opt if row.s_nom_extendable else row.s_nom
            feeders.append((comp, name, far, float(nom), 1.0))
    not_credited: list[dict] = [
        _not_credited(name, comp, cap, "zero rating: carries no power")
        for comp, name, far, cap, _eff in feeders
        if cap <= 0.0 and far != crit
    ]
    feeders = [f for f in feeders if f[3] > 0.0 and f[2] != crit]
    if not feeders:
        raise NoDiagram(
            f"no rated branch feeds the critical bus {crit}",
            f"Nothing with a capacity feeds the critical bus “{crit}”. Check the ratings of "
            "the lines and transformers to it.",
        )
    sources = {f[2] for f in feeders}
    if len(sources) != 1:
        raise NoDiagram(
            "template RBD supports one source bus feeding the "
            f"critical bus, found {sorted(sources)}",
            f"The critical bus “{crit}” is fed from several buses: "
            f"{critical_load.quoted(sorted(sources))}. The diagram can only show a site fed from one.",
        )
    src = next(iter(sources))
    feeder_block = KofN(
        f"Feeders to {crit}",
        tuple(
            _component(name, params[comp], cap)
            for comp, name, _far, cap, _eff in feeders
        ),
        threshold_mw=peak,
    )
    # A marked load on the source bus (a data centre's cooling) is no part of what the
    # feeders carry, but the supply must deliver it in the same hour (E4-54).
    if far := [x for x in beside if str(n.loads.at[x, "bus"]) != src]:
        one = len(far) == 1
        raise NoDiagram(
            "template RBD takes a critical load on the critical bus or on the source "
            f"bus {src}: {', '.join(far)} is on neither",
            f"The critical load{'' if one else 's'} {critical_load.quoted(far)} "
            f"{'is' if one else 'are'} neither on the critical bus nor on the bus that "
            f"supplies it, so the diagram cannot count {'it' if one else 'them'}. "
            f"Move {'it' if one else 'them'} to one of these buses, or remove the mark.",
        )
    off += sorted(set(loads_off(whole)) & critical_load.loads_beside(whole))
    site_mw = critical_load.load_mw(n, here)
    beside_mw = critical_load.load_mw(n, beside)
    source_demand = float((site_mw / min(f[4] for f in feeders) + beside_mw).max())
    critical_peak = float((site_mw + beside_mw).max())

    gp = params.get("generators")
    # A slack row is a modelling device, not an asset (GK A (25), #1461 S1).
    gens = n.generators[~slack_generator_mask(n.generators)]
    p_max_pu_t = n.generators_t.p_max_pu
    variable = set(p_max_pu_t.columns)
    supply: list = []

    sizes: dict = {}
    if units is not None:
        from services.adequacy.unit_sizes import unit_sizes

        sizes = unit_sizes(
            n,
            "Generator",
            gens.index,
            {g: solved_capacity(row) for g, row in gens.iterrows()},
            units.cfg,
            units.island,
        )
    counted: dict[str, str] = {}

    def firm_units(g, row) -> list[Component]:
        """Generator ``g`` as its credited units, together at the capacity COPT and
        the MC give it (a static ``p_max_pu`` folded in), or none after
        listing it as not credited with its reason."""
        built = cap = solved_capacity(row)
        reason = None
        if g in variable:
            reason = "variable output: no firm credit"
        elif bool(gp.at[g, "outages_in_availability"]):
            # Its rate is zeroed because p_max_pu already holds its outages;
            # a two-state block would read it as never failing.
            reason = (
                "availability already includes forced outages "
                "(p_max_pu_includes_outages): no two-state rate to use"
            )
        else:
            cf = static_fold_factor(gens, p_max_pu_t, g)
            if cf is not None:
                cap *= cf
            if cap <= 0.0:
                reason = "no capacity (unsized extendable, or a static p_max_pu of 0)"
        if reason is not None:
            not_credited.append(
                _not_credited(g, "Generator", solved_capacity(row), reason)
            )
            return []
        one = _component(g, gp, cap)
        if g not in sizes:
            return [one]
        split = sizes[g]
        counted[str(g)] = split.source
        k = len(split.sizes_mw)
        if k < 2:
            return [one]
        return [
            replace(
                one,
                name=f"{g}, unit {i}",
                capacity_mw=mw * cap / built,
                asset=str(g),
            )
            for i, mw in enumerate(split.sizes_mw, start=1)
        ]

    elec = electric_buses(n)
    # The links into the source bus by the bus they come from: links from one
    # bus share its units, so no MW is counted twice.
    ways_in: dict[str, list[_WayIn]] = {}
    for name in _grid_imports(n, elec) or []:
        way = _way_in(n, name, src)
        if way is not None:
            ways_in.setdefault(way.far, []).append(way)
    for far, links_in in ways_in.items():
        names = [w.name for w in links_in]
        upstream = [
            u for g, gr in gens[gens.bus == far].iterrows() for u in firm_units(g, gr)
        ]
        if not upstream:
            continue  # nothing firm behind the import: no supply through it
        # The interface gives what the firm units behind it can, at most the
        # links' MW and less what their bus needs first: in series with the
        # links, never all upstream units in series.
        eff = min(w.efficiency for w in links_in)
        own, elsewhere = _needed_at(n, far, names)
        first = (own + elsewhere) * eff
        left = sum(c.capacity_mw for c in upstream) * eff - first
        if first > 0.0:
            not_credited.append(
                _not_credited(
                    far,
                    "Bus",
                    own + elsewhere,
                    f"the units behind {', '.join(names)} serve this first: {own:g} MW of load on their bus, "
                    f"{elsewhere:g} MW that can leave by other branches (the lower figure for the site)",
                )
            )
        most = min(sum(w.carries_mw for w in links_in), left)
        if min(sum(w.full_mw for w in links_in), left) > most:
            for w in links_in:
                if w.carries_mw < w.full_mw:
                    not_credited.append(
                        _not_credited(
                            w.name,
                            "Link",
                            w.nominal_mw * (1.0 - w.lowest_pu),
                            f"its lowest hourly limit decides, not its size: {w.lowest_pu * w.nominal_mw:g} of "
                            f"{w.nominal_mw:g} MW",
                        )
                    )
        if most <= 0.0:
            continue
        label = ", ".join(names)
        if len(upstream) == 1 and not first:
            pool = upstream[0]
        else:
            sent = [replace(u, capacity_mw=u.capacity_mw * eff) for u in upstream]
            pool = shared_path(f"Upstream of {label}", sent, most, first)
        across = [
            _component(w.name, params["links"], w.carries_mw)
            for w in links_in
            if w.carries_mw > 0.0
        ]
        path = (
            across[0]
            if len(across) == 1
            else shared_path(f"Links from {far}", across, most)
        )
        supply.append(
            Series(f"Grid interface ({label})", (pool, path), capacity_mw=most)
        )

    for g, row in gens[gens.bus == src].iterrows():
        supply += firm_units(g, row)
    # Units behind their own explicit step-up branch (issue 14, GK C1): the
    # branch is in series with them, as the grid interface's link is.
    explicit_step_ups: list[str] = []
    imports_upstream = {
        n.links.at[g, "bus1" if n.links.at[g, "bus0"] == src else "bus0"]
        for g in (_grid_imports(n, elec) or [])
    }
    step_ups, refused = _step_up_branches(n, src, crit, imports_upstream)
    for g, row in gens[gens.bus.isin(set(refused))].iterrows():
        not_credited.append(
            _not_credited(
                g,
                "Generator",
                solved_capacity(row),
                f"{refused[row.bus]}: not in this diagram (conservative)",
            )
        )
    for bus, (comp, bname, cap) in step_ups.items():
        behind = [
            u for g, gr in gens[gens.bus == bus].iterrows() for u in firm_units(g, gr)
        ]
        if not behind:
            continue
        mw = min(cap, sum(u.capacity_mw for u in behind))
        pool = (
            behind[0]
            if len(behind) == 1
            else shared_path(f"Units on {bus}", behind, mw)
        )
        block = f"{bus} via {bname}"
        explicit_step_ups.append(block)
        supply.append(
            Series(block, (pool, _component(bname, params[comp], cap)), capacity_mw=mw)
        )
    for g, row in gens[gens.bus == crit].iterrows():
        not_credited.append(
            _not_credited(
                g,
                "Generator",
                solved_capacity(row),
                "on the critical bus: not in this diagram (conservative)",
            )
        )
    su = n.storage_units
    for s, row in su[su.bus.isin({src, crit})].iterrows():
        cap = solved_capacity(row)
        note = (
            "energy-limited: rides through, does not cover a repair time"
            if cap > 0.0
            else "no capacity (extendable, not yet sized)"
        )
        not_credited.append(_not_credited(s, "StorageUnit", cap, note))
    if not supply:
        raise NoDiagram(
            f"nothing supplies the source bus {src}",
            f"Nothing supplies “{src}”, the bus that feeds the critical bus.",
        )

    root = Series(
        "System",
        (
            KofN(f"Supply at {src}", tuple(supply), threshold_mw=source_demand),
            feeder_block,
        ),
    )
    validate(root)
    model = RBDModel(
        root=root,
        not_credited=tuple(not_credited),
        assumptions={
            "critical_bus": crit,
            "critical_peak_mw": critical_peak,
            "source_bus": src,
            "source_demand_mw": source_demand,
            # Components taken as failed for want of outage data (C1).
            "assumed_failed": [
                c.name for c in components(root) if c.source == "missing"
            ],
            # Supply blocks behind an explicit step-up branch (issue 14).
            "explicit_step_ups": explicit_step_ups,
            # Where each generator's unit size comes from (E6-23).
            **({"unit_sizes": counted} if units is not None else {}),
            **({ALL_PERIODS: True} if period is None and "ALL" not in blocks else {}),
            **({"loads_off": off} if off else {}),
        },
    )
    if not balance_of_plant:
        return model
    from services.adequacy.bop import with_balance_of_plant

    return with_balance_of_plant(model, n)


def period_rbds(n, *, balance_of_plant: bool = True, units=None) -> dict:
    """``{period: diagram}`` in axis order, the diagrams a figure is read
    from: one per investment period, or the one ``"ALL"`` on a flat axis.

    A period without critical load maps to None: there is nothing to supply,
    so it has no availability. A period WITH critical load and no diagram
    refuses them all, naming every such period (``PeriodDiagramError``), so a
    figure never comes from the remaining ones. A flat network's refusal is
    ``template_rbd``'s own. ``units``: as ``template_rbd`` takes them; a size
    that cannot be used holds in every period, so it is refused on its own."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.unit_sizes import UnitSizeError

    draw = {"balance_of_plant": balance_of_plant, "units": units}
    labels = [b[0] for b in period_blocks(n.snapshots)]
    if labels == ["ALL"]:
        return {"ALL": template_rbd(n, period="ALL", **draw)}
    out: dict = {}
    causes: dict = {}
    for p in labels:
        try:
            out[p] = template_rbd(n, period=p, **draw)
        except NoCriticalLoad:
            out[p] = None
        except UnitSizeError:
            raise
        except ValueError as exc:
            causes[p] = exc
    if causes:
        raise PeriodDiagramError(causes, out)
    if all(m is None for m in out.values()):
        raise NoCriticalLoad(
            "the critical bus carries no load in any period",
            "The critical bus has no load in any period. Mark the bus of the load that "
            "must stay on.",
        )
    return out


def one_unit_rbds(n, models: dict) -> dict | None:
    """``period_rbds`` of the same site with every generator as one unit, where
    ``models`` split any (``availability.system_metric``'s ``as_one``); None otherwise."""
    split = any(
        c.asset for m in models.values() if m is not None for c in components(m.root)
    )
    return period_rbds(n) if split else None


def undrawn_generators(n, models: dict) -> list[str]:
    """The firm generators in service only in periods ``models`` (a
    ``period_rbds``) has no diagram for, so no diagram can derate them. One
    with a ``p_max_pu`` series is left out: its output is not its nameplate."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.copt import solved_capacity
    from services.adequacy.slack import slack_generator_mask

    drawn: set = set()
    undrawn: list[str] = []
    for block in period_blocks(n.snapshots):
        gens = _PeriodView(n, block).generators
        gens = gens[~slack_generator_mask(gens)]
        names = [str(g) for g, row in gens.iterrows() if solved_capacity(row) > 0.0]
        if models.get(block[0]) is None:
            undrawn += names
        else:
            drawn |= set(names)
    variable = set(n.generators_t.p_max_pu.columns)
    return sorted(set(undrawn) - drawn - variable)


# ── The Expert RBD table ──────────────────────────────────────────────────


def _kind_rule(b) -> tuple[str, str]:
    if isinstance(b, Component):
        return "component", ""
    if isinstance(b, Series):
        return "series", "all up"
    if isinstance(b, Parallel):
        return "parallel", "any up"
    if isinstance(b, KofN):
        if b.k is not None:
            return "k-of-n", f"{b.k} of {len(b.children)}"
        if b.partial:
            after = f" after {b.first_mw:.6g} MW on their side" if b.first_mw else ""
            return "k-of-n", f"gives what its running units can{after}"
        return "k-of-n", f"≥ {b.threshold_mw:.6g} MW of {len(b.children)}"
    return "standby", (
        f"1 + 1 cold standby, changeover fails {b.switch_failure_prob:.6g} per demand"
    )


def rbd_table(model) -> list[dict]:
    """One row per block and component, depth first, then the not-credited
    units. ``model`` is an ``RBDModel`` or a bare block."""
    root = model.root if isinstance(model, RBDModel) else model
    validate(root)
    rows: list[dict] = []

    def walk(b, path: str, depth: int) -> None:
        a = _availability(b)
        kind, rule = _kind_rule(b)
        try:
            cap = capacity_mw(b)
        except ValueError:
            cap = None
        leaf = isinstance(b, Component)
        rows.append(
            {
                "path": path,
                "depth": depth,
                "name": b.name,
                "kind": kind,
                "rule": rule,
                "capacity_mw": cap,
                "availability": a,
                "unavailability": 1.0 - a,
                "downtime_h_per_year": (1.0 - a) * HOURS_PER_YEAR,
                "mttr_hours": (
                    float(b.mttr_hours) if leaf and _finite(b.mttr_hours) else None
                ),
                "source": b.source if leaf else "",
                "note": b.note if leaf else "",
            }
        )
        for c in _children(b):
            walk(c, f"{path} / {c.name}", depth + 1)

    walk(root, root.name, 0)
    if isinstance(model, RBDModel):
        failed = model.assumptions.get("assumed_failed") or []
        if failed:
            rows[0]["note"] = "assumed failed for want of outage data: " + ", ".join(
                failed
            )
        if model.assumptions.get("balance_of_plant"):
            bop_note = (
                "balance-of-plant and protection values are assumed "
                "(library defaults, issue 14)"
            )
            placed = model.assumptions["balance_of_plant"]
            fuel = [
                *(placed.get("fuel_notes") or []),
            ]
            bop_note = "; ".join(
                [bop_note] + [f"{f['name']}: {f['reason']}" for f in fuel]
            )
            rows[0]["note"] = "; ".join(x for x in (rows[0]["note"], bop_note) if x)
        for nc in model.not_credited:
            rows.append(
                {
                    "path": nc["name"],
                    "depth": 0,
                    "name": nc["name"],
                    "kind": "not credited",
                    "rule": "",
                    "capacity_mw": nc["capacity_mw"],
                    "availability": None,
                    "unavailability": None,
                    "downtime_h_per_year": None,
                    "mttr_hours": None,
                    "source": "",
                    "note": nc["note"],
                }
            )
    return rows
