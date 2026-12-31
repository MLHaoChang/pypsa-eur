"""
Capacity Outage Probability Table — the analytic screening adequacy engine.

Design: spec §§3.1, 3.3, 5.3; plan 2026-08-28-fmea-phase2-copt.md. This is
the classical Billinton–Allan construction with the review's corrections
baked in:

* **Storage-excluded, no line or link limits inside the fleet it is given.**
  StorageUnits and Stores never enter; a grid Link enters as a unit when the
  caller's scope reads it so (``link_supply``) — a SCREENING number
  (fidelity="analytic_convolution"), never comparable to a statutory
  standard. Its divergence from the storage-aware LP proxy is the product:
  a large gap means storage/network carry the adequacy, which is exactly
  when this classical number misleads (spec §5.3).
* **The residual load is exogenous.** It nets ONLY must-take generation at
  its given hourly availability (profiles) — never LP dispatch decisions,
  which was v1's circularity error (spec §3.1).
* **Fleet membership is data-driven:** an electrical, non-slack generator
  with resolvable occurrence params is a two-state COPT unit at its firm
  capacity; one without is must-take, netted at ``p_max_pu × capacity``.
  VRE therefore nets via its hourly profiles — variance captured
  hour-by-hour; its mechanical FOR stays excluded, consistent with
  ``occurrence.py``'s no-VRE-defaults decision.
* **A unit with BOTH an availability series and outage data** (Phase
  12c-pre) carries the series as ``CoptUnit.profile``: UP is the series'
  value that hour, DOWN is zero. The table is built over the units without
  a profile and the profiled units are MIXED exactly per hour over their
  outage states (``hourly_adequacy``); where those are too many
  (``too_many_states``) they are added up hour by hour in fine steps of
  output (``_HourlySum``). None is netted at its expected output: that was
  measured to understate LOLE 3× and a unit's criticality 14× (LOLP is
  convex in the shortfall). The series is attached
  whenever it is INFORMATIVE — not identically 1 — so a constant series
  at 0.8 is honoured at 0.8·cap, exactly as the reserve margin credits it.
  A static ``p_max_pu < 1`` IS applied since Phase 12h — folded into the
  unit's capacity by ``static_fold_factor``, but only when the unit has no
  ``p_max_pu`` COLUMN, because any column supersedes the static cell in
  PyPSA, in the reserve margin and here alike. And a unit whose availability
  is declared to already contain its outages
  (``p_max_pu_includes_outages``) has its rate zeroed at
  ``occurrence.resolve_outage_params``, so it neither mixes nor convolves:
  ``split_fleet`` puts it in ``deterministic`` and it is netted exactly, at
  full availability (see ``validation_service``'s
  ``availability_may_include_outages`` and
  ``outages_folded_into_availability``).
* **Rounding increment Δ** (``delta_mw``): the table is O(N·C/Δ), not 2^N.
  Capacity is apportioned PROBABILISTICALLY to the two adjacent rounded
  states so the distribution's mean is exact — plain rounding drifts the
  table (spec §5.3's rounding-bias note).

The leave-one-out attribution (Task 2) lives here too: deconvolve unit i
out of the table, convolve back a DETERMINISTIC capacity of the same size —
ΔEUE then prices the unit's OUTAGES over the full multi-outage state space
(N-2 and beyond), which is what a single-contingency LP sweep structurally
misses (spec §3.3). Zero LP solves anywhere in this module.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd
from scipy import fft

from services.adequacy.occurrence import (
    OutageRateError,
    _as_float,
    basis_refusal,
    rate_is_usable,
    refuse_bases,
)
from services.adequacy.metrics import (
    HOURS_PER_YEAR,
    criticality_scale,
    delta_eue_basis,
)
from services.adequacy.worksheet import zero_reason


@dataclass(frozen=True)
class CoptUnit:
    name: str
    capacity_mw: float
    q: float                    # unavailability (FOR/EFORd as labelled)
    # Carried through for the FMECA rows; optional for the pure math.
    basis: str = ""
    mttr_hours: float = float("nan")
    source: str = ""
    # P7: citation from CARRIER_DEFAULTS when ``source == "carrier_default"``.
    # Empty for asset overrides / missing — never invent a library line.
    library_citation: str = ""
    #: Where the repair time comes from: "asset", "carrier_default" or "missing" (E4-30).
    mttr_source: str = ""
    # Availability fraction per modelled hour, ``(H,)``, or None for a plain
    # two-state unit. Excluded from equality and hashing: an ndarray has no
    # scalar truth value, and the identity of a unit is its name and numbers.
    profile: np.ndarray | None = field(default=None, compare=False,
                                       hash=False, repr=False)
    # Phase 12d: the capacity in MW per modelled hour, ``(H,)``, when it is
    # not constant at ``capacity_mw`` — an asset inactive in a period by
    # build year / lifetime, or a vintage-expanded parent whose vintages
    # are built over the horizon (``services.adequacy.activity``). None is
    # the scalar path, byte-for-byte.
    capacity_series: np.ndarray | None = field(default=None, compare=False,
                                               hash=False, repr=False)
    # Phase 12h: when a STATIC ``p_max_pu`` was folded into ``capacity_mw``
    # (and into ``capacity_series``), the factor that was folded — payload
    # data for the ``folded_units`` list, never read by the math, which sees
    # only the scaled capacity. Excluded from equality, hashing and repr for
    # the same reason the two series are: the identity of a unit is its name
    # and its numbers, and the scaled capacity already carries the factor.
    folded_constant: float | None = field(default=None, compare=False,
                                          hash=False, repr=False)
    # Phase 12h flag, carried so the disclosures can tell a rate zeroed by
    # `p_max_pu_includes_outages` from a rate the user TYPED as 0 (whole-
    # branch review, M4/M5): the row note and `deterministic_units` claim
    # the flag only when it is set.
    outages_in_availability: bool = field(default=False, compare=False)
    # E4-38: ``(H,)`` MW while it is up in the hours in which it reaches no
    # load and so counts 0: what it can charge a store with (``aside``). None
    # when it reaches one in every hour.
    aside: np.ndarray | None = field(default=None, compare=False,
                                     hash=False, repr=False)
    # E4-56: the asset is a plant of several units. Each unit's part of the
    # capacity (they sum to 1; empty: one unit). ``q`` and ``mttr_hours`` are
    # one unit's. ``joint``: "mean", "low" or "high" for the failures that take
    # out several at once (``joint_unit_failures``), "" for none.
    # ``builds_up``: ``capacity_series`` is the build over the periods, so the
    # units come one after another and are not each built in part.
    shares: tuple[float, ...] = ()
    joint: str = ""
    builds_up: bool = False
    # Where the size of its units comes from, and whether it is only assumed
    # (``unit_sizes.UnitSplit``): for the reader, not for the math.
    size_source: str = field(default="", compare=False)
    size_assumed: bool = field(default=False, compare=False)


#: Exact per-hour mixture for up to this many profiled units (``2^K`` states
#: per hour, vectorised over H); a fleet with more is added up hour by hour
#: instead (``_HourlySum``), so none is taken at its average.
K_EXACT = 8
#: And up to this many states together: a plant of several units has one per number of units down, so eight of them
#: could need minutes a pass. 16,384 take about 2.5 s over a year of hours; eight single machines take 256.
MAX_STATES = 16_384


def _availability_mw(u: CoptUnit, H: int) -> np.ndarray:  # noqa: N803
    """``a_{i,h} = profile_i(h) × c_{i,h}`` as a float64 ``(H,)`` array, with
    ``c_{i,h}`` the unit's ``capacity_series`` (Phase 12d) or its constant
    ``capacity_mw``. A unit without either is available at ``cap`` every
    hour; a unit with a profile and no series takes the 12c-pre expression
    unchanged."""
    H = int(H)
    cs = getattr(u, "capacity_series", None)
    if cs is not None:
        cs = np.asarray(cs, dtype=np.float64)
        if cs.shape != (H,):
            raise ValueError(
                f"unit {u.name!r}: capacity series has shape {cs.shape}, "
                f"expected ({H},)")
    if u.profile is None:
        if cs is None:
            return np.full(H, float(u.capacity_mw), dtype=np.float64)
        return cs.copy()
    prof = np.asarray(u.profile, dtype=np.float64)
    if prof.shape != (H,):
        raise ValueError(
            f"unit {u.name!r}: profile has shape {prof.shape}, expected ({H},)")
    if cs is None:
        return prof * float(u.capacity_mw)
    return prof * cs


def series_is_informative(values) -> bool:
    """True when a ``p_max_pu`` column says something — it is not
    identically 1 over its finite values (``|v − 1| > 1e-9`` anywhere).
    A column of ones is the default on every generator and carries no
    information; a column at a constant 0.8 does, and so does a varying one.
    All-NaN or empty: nothing to attach."""
    try:
        arr = np.asarray(values, dtype=np.float64)
    except (TypeError, ValueError):
        return False
    fin = arr[np.isfinite(arr)]
    if fin.size == 0:
        return False
    return bool((np.abs(fin - 1.0) > 1e-9).any())


#: Round-off: a size within this share of a step is on it.
SIZE_SNAP = 1e-9
#: A load this little above a state is met, in MW: the Monte Carlo's own limit (``mc.SHORTFALL_TOL``).
TIE_MW = 1e-6
#: The most states a table of the units' own states may have (``_exact_states``).
MAX_CELLS = 2_000_000
#: The most steps the exact tables of one fleet may cost (``_exact_work``): about half a minute (measured: 3 s
#: for 100 million on four busy cores), which the page's route spends holding the project's lock. Above it, or
#: above ``MAX_CELLS``, the table takes the finest step its length allows, with its stated bounds: on a million
#: steps those lie a few kW apart.
MAX_WORK = 1_000_000_000
#: The table's steps, in MW: the widest on which every size lies makes the table exact (``grid_step_mw``).
STEPS_MW = (1.0, 0.5, 0.25, 0.2, 0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001)
#: The most steps a table on a step may have.
MAX_TABLE_STEPS = 1_000_000


def _fits(capacity_mw: float, delta_mw: float) -> bool:
    cells = capacity_mw / delta_mw
    return abs(cells - round(cells)) <= SIZE_SNAP


def _level_sizes(units) -> list[float]:
    """Every capacity above 0 that one of ``units`` can have alone, in MW: its size, or each number of a plant's
    units."""
    return [up * float(u.capacity_mw) for u in units for up, _p in unit_levels(u) if up > 0.0]


def grid_step_mw(units) -> float | None:
    """
    The step that makes the table of ``units`` exact, in MW: every size, and
    every number of a plant's units, is a whole multiple of it (E4-44, E4-56).
    None where no such step keeps the table within ``MAX_TABLE_STEPS``. The
    load needs no step: it is compared with the states, never rounded.
    """
    sizes = _level_sizes(units)
    total = sum(float(u.capacity_mw) for u in units)
    for step in STEPS_MW:
        if step < STEPS_MW[0] and total / step > MAX_TABLE_STEPS:
            return None
        if all(_fits(c, step) for c in sizes):
            return step
    return None


def table_step(units) -> float:
    """The step of a table on a grid: the one that fits (``grid_step_mw``), else the finest that the table's
    length allows. A size between two steps is then spread over both (``grid_error_mw``)."""
    step = grid_step_mw(units)
    if step is not None:
        return step
    total = sum(float(u.capacity_mw) for u in units)
    return next((x for x in reversed(STEPS_MW) if total / x <= MAX_TABLE_STEPS), STEPS_MW[0])


def grid_error_mw(units, dist) -> float:
    """
    How far, in MW, a state of ``dist`` can be from the true one: less than a
    step for each size that is not a whole multiple of it, 0 where the
    table is exact. So the true LOLE and unserved energy lie between the
    table's at every load lowered and raised by this much.
    """
    if dist.levels_mw is not None:
        return 0.0
    return dist.delta_mw * sum(
        any(not _fits(up * float(u.capacity_mw), dist.delta_mw) for up, _p in unit_levels(u) if up > 0.0)
        for u in units)


class CapacityDistribution:
    """
    P[available capacity = k·Δ] as a dense array over k = 0..K, or, with
    ``levels_mw``, P[available capacity = levels_mw[k]] (rising): the exact
    states of a fleet whose sizes fit no round step (E4-44).
    """

    def __init__(self, probs: np.ndarray, delta_mw: float | None, levels_mw: np.ndarray | None = None):
        self.probs = probs
        self.delta_mw = None if delta_mw is None else float(delta_mw)
        self.levels_mw = levels_mw
        # Survival S[k] = P[available ≥ k·Δ]; S[0] = 1.
        self._surv = np.concatenate(
            [np.cumsum(probs[::-1])[::-1], [0.0]])
        # Prefix tables for the vectorised expected shortfall:
        #   ES(x) = Σ_{k<j} p_k·(x − c_k) = x·F[j] − G[j],  j = #states below x
        # with F[j] = Σ_{k<j} p_k and G[j] = Σ_{k<j} c_k·p_k (F[0] = G[0] = 0).
        p = np.asarray(probs, dtype=np.float64)
        self._F = np.concatenate([[0.0], np.cumsum(p)])
        self._G = np.concatenate([[0.0], np.cumsum(p * self._levels())])

    def _levels(self) -> np.ndarray:
        """The capacity of every state, in MW."""
        if self.levels_mw is not None:
            return self.levels_mw
        return np.arange(len(self.probs)) * self.delta_mw

    @property
    def total_probability(self) -> float:
        return float(self.probs.sum())

    def probability_of(self, capacity_mw: float) -> float:
        if self.levels_mw is not None:
            return float(self.probs[np.abs(self.levels_mw - capacity_mw) <= TIE_MW].sum())
        k = int(round(capacity_mw / self.delta_mw))
        if k < 0 or k >= len(self.probs):
            return 0.0
        return float(self.probs[k])

    def mean(self) -> float:
        return float((self.probs * self._levels()).sum())

    def survival(self, x_mw: float) -> float:
        """P[available ≥ x]. x ≤ 0 → 1."""
        if x_mw <= 0:
            return 1.0
        return float(self._surv[self._grid_index(np.float64(x_mw))])

    def expected_shortfall(self, load_mw: float) -> float:
        """E[max(load − available, 0)] in MWh per hour of exposure.
        = Σ_{c_k < load} p_k · (load − c_k)."""
        if load_mw <= 0:
            return 0.0
        k = int(self._grid_index(np.float64(load_mw)))
        return float((self.probs[:k] * (load_mw - self._levels()[:k])).sum())

    # ── vectorised twins (Phase 12c-pre, plan v2.1 C4) ─────────────────
    # The same grid rule as the scalar methods — ``ceil((x − TIE_MW)/Δ)``,
    # ``x ≤ 0 → S = 1 / ES = 0``, beyond the table → ``S = 0`` — over an
    # ``(H,)`` array. Pinned equal to the scalar pair to 1e-12 on grid
    # points, negatives and beyond-table loads (test A12).

    def _grid_index(self, x: np.ndarray) -> np.ndarray:
        if self.levels_mw is not None:
            return np.searchsorted(self.levels_mw, x - TIE_MW, side="left")
        k = np.ceil((x - TIE_MW) / self.delta_mw)
        return np.clip(k, 0, len(self.probs)).astype(np.int64)

    def survival_vec(self, x_mw) -> np.ndarray:
        """``P[available ≥ x]`` per element; ``x ≤ 0 → 1``."""
        x = np.asarray(x_mw, dtype=np.float64)
        s = self._surv[self._grid_index(x)]
        return np.where(x <= 0.0, 1.0, s)

    def expected_shortfall_vec(self, load_mw) -> np.ndarray:
        """``E[max(load − available, 0)]`` per element; ``load ≤ 0 → 0``."""
        x = np.asarray(load_mw, dtype=np.float64)
        j = self._grid_index(x)
        es = x * self._F[j] - self._G[j]
        return np.where(x <= 0.0, 0.0, es)


def unit_levels(u) -> list[tuple[float, float]]:
    """``[(part of its capacity that is up, chance), ...]``: down and up, or
    every level of a plant of several units (E4-56)."""
    if not getattr(u, "shares", ()):
        return [(0.0, float(u.q)), (1.0, 1.0 - float(u.q))]
    from services.adequacy import plant_chain

    return list(plant_chain.levels_of(u.shares, plant_chain.unit_law(u)))


def _on_grid(capacity_mw: float, p: float, delta_mw: float) -> list[tuple[int, float]]:
    """``capacity_mw`` with chance ``p`` → [(state_index, prob)], apportioned
    between the adjacent grid points so the mean is exact."""
    if _fits(capacity_mw, delta_mw):
        return [(round(capacity_mw / delta_mw), p)]
    lo = int(math.floor(capacity_mw / delta_mw))
    frac = capacity_mw / delta_mw - lo
    return [(lo, p * (1.0 - frac)), (lo + 1, p * frac)]


def _unit_states(capacity_mw: float, q: float, delta_mw: float) -> list[tuple[int, float]]:
    """Two-state unit → [(state_index, prob)]."""
    return [(0, q), *_on_grid(capacity_mw, 1.0 - q, delta_mw)]


def _exact_states(units) -> CapacityDistribution | None:
    """Every capacity ``units`` can have together, equal ones added up; None above ``MAX_CELLS`` of them."""
    levels, probs = np.zeros(1), np.ones(1)
    for u in units:
        parts = [(up * float(u.capacity_mw), chance) for up, chance in unit_levels(u) if chance > 0.0]
        both = np.round(np.concatenate([levels + mw for mw, _p in parts]), 9)
        levels, at = np.unique(both, return_inverse=True)
        if len(levels) > MAX_CELLS:
            return None
        probs = np.bincount(at, weights=np.concatenate([chance * probs for _mw, chance in parts]))
    return CapacityDistribution(probs, None, levels)


def _kind(u) -> tuple:
    """What a unit adds to the table: its size and its outage rate. Two-state units of one kind are
    interchangeable there, so the table without one of them is the same for each. A plant of several units is
    a kind of its own."""
    kind = round(float(u.capacity_mw), 9), float(u.q)
    return (*kind, u.name) if getattr(u, "shares", ()) else kind


def _exact_work(units, states: int) -> int:
    """The steps the exact tables of a fleet cost: the fleet's own and one without a unit of each kind
    (``attribute_criticality``), each of them every unit against every state. ``MAX_CELLS`` bounds the states
    alone; a fleet of many units of many kinds stays below it and still costs units x kinds x states."""
    return (len({_kind(u) for u in units}) + 1) * len(units) * states


def block_fleet(units, start: int, end: int) -> list[CoptUnit]:
    """The units with capacity in the steps ``start`` to ``end``, over which each unit's capacity is one number: a
    plant built over the years has the whole units that stand by then."""
    from services.adequacy.activity import block_capacity
    from services.adequacy.plant_chain import built_shares

    out = []
    for u in units:
        cap = block_capacity(u.capacity_mw, u.capacity_series, start, end)
        if cap <= 0.0:
            continue
        shares = u.shares
        if u.builds_up and shares:
            shares = built_shares(shares, cap / u.capacity_mw)
        out.append(replace(
            u, capacity_mw=cap, capacity_series=None, shares=shares,
            profile=None if u.profile is None
            else np.asarray(u.profile, dtype=np.float64)[start:end]))
    return out


def build_copt(units: list[CoptUnit], delta_mw: float | None = None, *, on_a_grid: bool = False) -> CapacityDistribution:
    """Convolve the units into the table: on ``delta_mw`` if given, else
    exactly, on the step that fits the sizes (``grid_step_mw``) or over their
    own states. Only a fleet with too many states for that, or one that needs
    a grid (``on_a_grid``: ``_HourlySum``), gets a step that does not fit, the
    finest the table's length allows (``table_step``, ``grid_error_mw``). A unit carrying a profile is
    REFUSED rather than convolved at its nameplate: that silent flattening
    was the Phase 12a defect, and ``split_fleet`` is the one way in."""
    profiled = [u.name for u in units if u.profile is not None]
    if profiled:
        raise ValueError(
            "build_copt: units carry an availability profile and cannot be "
            f"convolved as two-state at nameplate: {profiled[:5]} — split the "
            "fleet with split_fleet() and mix them in hourly_adequacy()")
    # Whole-branch review S1: a q outside [0, 1) (or NaN) is not a two-state
    # unit — NaN poisons every cell and q > 1 gives negative mass — so the
    # table refuses it here too, for callers that build units directly.
    bad_q = [u.name for u in units if not rate_is_usable(u.q)]
    if bad_q:
        raise OutageRateError(
            "build_copt: outage rate outside [0, 1) on "
            f"{bad_q[:5]}{' …' if len(bad_q) > 5 else ''}")
    if delta_mw is None:
        delta_mw = grid_step_mw(units)
    if delta_mw is None and not on_a_grid:
        exact = _exact_states(units)
        if exact is not None and _exact_work(units, len(exact.probs)) <= MAX_WORK:
            return exact
    if delta_mw is None:
        delta_mw = table_step(units)
    total_k = 1 + sum(int(math.ceil(u.capacity_mw / delta_mw)) + 1 for u in units)
    probs = np.zeros(max(total_k, 1))
    probs[0] = 1.0
    size = 1
    for u in units:
        nxt = np.zeros_like(probs)
        for up, chance in unit_levels(u):
            for k, p in _on_grid(up * u.capacity_mw, chance, delta_mw):
                if p <= 0:
                    continue
                nxt[k:k + size] += p * probs[:size]
        probs = nxt
        size = min(len(probs), size + int(math.ceil(u.capacity_mw / delta_mw)) + 1)
    return CapacityDistribution(probs[:size], delta_mw)


def too_many_states(mixed) -> bool:
    """Whether the outage states of these units are too many to go through one by one."""
    states = math.prod(max(len(getattr(u, "shares", ())) + 1, 2) for u in mixed)
    return len(mixed) > K_EXACT or states > MAX_STATES


class _HourlySum:
    """The output of many profiled units together, hour by hour (E4-56): for each hour the chance of every step of
    output, as the convolution of the units' own levels in that hour. A level between two steps is spread over both
    (``_on_grid``). The convolution is a product of Fourier transforms, so its cost hardly depends on how many units a
    plant has. ``dist``: the table of the other units, which it adds in as one more."""

    #: Steps for all units together, and for one unit's row of hours: 8 plants take about 3 s over a year.
    MOST_STEPS, FEWEST_STEPS, WORK = 4096, 1024, 65_536

    def __init__(self, dist: CapacityDistribution, mixed, H: int):  # noqa: N803
        if dist.levels_mw is not None:
            raise ValueError("the hourly sum needs a table on a grid: build_copt(..., on_a_grid=True)")
        self.H = H
        # Clipped upstream (``_occurrence_profile``); a transform would read a negative output as a very large one.
        self.avail = [np.clip(_availability_mw(u, H), 0.0, None) for u in mixed]
        self.levels = [unit_levels(u) for u in mixed]
        table_mw = (len(dist.probs) - 1) * dist.delta_mw
        total = table_mw + float(np.sum(self.avail, axis=0).max(initial=0.0))
        steps = min(max(self.WORK // len(mixed), self.FEWEST_STEPS), self.MOST_STEPS)
        # 1, 2 or 5 times a power of ten of the table's own step, so the table's steps lie on finer ones.
        power = math.floor(math.log10(max(total / steps, 1e-9) / dist.delta_mw))
        self.step = next(
            x for e in (power, power + 1) for d in (1, 2, 5)
            if total / (x := d * 10.0**e * dist.delta_mw) <= steps * (1 + 1e-9)
        )
        self.n = fft.next_fast_len(int(math.ceil(total / self.step)) + len(mixed) + 3, real=True)
        row = np.zeros(self.n)
        for k, p in enumerate(dist.probs):
            for at, chance in _on_grid(k * dist.delta_mw, float(p), self.step):
                row[at] += chance
        self.table = fft.rfft(row)

    def _spectrum(self, i: int, start: int, end: int, levels=None) -> np.ndarray:
        row = np.zeros((end - start, self.n))
        hours = np.arange(end - start)
        for up, chance in levels or self.levels[i]:
            k = up * self.avail[i][start:end] / self.step
            low = np.floor(k + 1e-9).astype(np.int64)
            part = np.maximum(k - low, 0.0)
            np.add.at(row, (hours, low), chance * (1.0 - part))
            np.add.at(row, (hours, low + 1), chance * part)
        return fft.rfft(row, axis=1)

    def _chances(self, wanted, *, with_table: bool):
        """``(start, end, [(hours, steps) chances, ...])`` for each block of hours and each of ``wanted``: None for the
        units as they are, i for unit i always up."""
        count = len(self.levels)
        block = max(2**22 // (self.n * count), 1)
        for start in range(0, self.H, block):
            end = min(start + block, self.H)
            each = [self._spectrum(i, start, end) for i in range(count)]
            before = [np.ones_like(each[0])]
            for one in each:
                before.append(before[-1] * one)
            after = [np.ones_like(each[0])]
            for one in reversed(each if any(i is not None for i in wanted) else ()):
                after.append(after[-1] * one)
            out = []
            for i in wanted:
                product = before[-1] if i is None else (
                    before[i] * after[count - 1 - i] * self._spectrum(i, start, end, [(1.0, 1.0)]))
                out.append(fft.irfft(product * self.table if with_table else product, self.n, axis=1))
            yield start, end, out

    def read(self, xs, wanted=(None,)) -> list:
        """For each of ``wanted``, for each residual load of ``xs``: ``mixture_hourly``'s two answers."""
        out = [[(np.zeros(self.H), np.zeros(self.H)) for _ in xs] for _ in wanted]
        steps = np.arange(self.n)
        for start, end, chances in self._chances(wanted, with_table=True):
            hours = np.arange(end - start)
            for p, answers in zip(chances, out):
                below = np.pad(np.cumsum(p, axis=1), ((0, 0), (1, 0)))
                output = np.pad(np.cumsum(p * steps, axis=1), ((0, 0), (1, 0))) * self.step
                for x, (lolp, eue) in zip(xs, answers):
                    load = np.asarray(x[start:end], dtype=np.float64)
                    k = np.clip(np.ceil(load / self.step - 1e-9), 0, self.n).astype(np.int64)
                    lolp[start:end] = below[hours, k]
                    eue[start:end] = load * below[hours, k] - output[hours, k]
        return out

    def cells(self, residual, weights, delta_mw) -> tuple:
        """``_eue_cells`` for these units."""
        r, w = np.asarray(residual, dtype=np.float64), np.asarray(weights, dtype=np.float64)
        size = int(np.ceil(max(float(r.max(initial=0.0)), 0.0) / delta_mw)) + 3
        A, B = np.zeros(size), np.zeros(size)
        for start, end, (p,) in self._chances((None,), with_table=False):
            x = r[start:end, None] - np.arange(self.n) * self.step
            use = x > 1e-9
            weight = (p * w[start:end, None])[use]
            j = np.ceil(x[use] / delta_mw - 1e-9).astype(np.int64)
            A += np.bincount(j, weight * x[use], minlength=size)
            B += np.bincount(j, weight, minlength=size)
        return A, B


def mixture_surfaces(dist: CapacityDistribution, residuals, mixed=()) -> list:
    """``mixture_hourly`` for several residual loads of one fleet."""
    mixed = tuple(mixed)
    if too_many_states(mixed) and len(residuals):
        return _HourlySum(dist, mixed, len(residuals[0])).read(residuals)[0]
    return [mixture_hourly(dist, x, mixed) for x in residuals]


def mixture_hourly(dist: CapacityDistribution, residual, mixed=(),
                   *, fixed_up=frozenset()) -> tuple[np.ndarray, np.ndarray]:
    """
    Per-hour ``(LOLP_h, EUE_h)`` of the table ``dist`` (built WITHOUT the
    ``mixed`` units) mixed exactly over the ``mixed`` units' independent
    outage states (plan 12c-pre v2 §1.2):

        LOLP_h = Σ_{s ∈ {0,1}^k} P[s] · (1 − S(r_h − Σ_i s_i·a_{i,h}))
        EUE_h  = Σ_{s ∈ {0,1}^k} P[s] · ES(r_h − Σ_i s_i·a_{i,h})

    with ``a_{i,h} = profile_i(h)·cap_i`` and ``P[s] = Π (1−q_i)^{s_i}
    q_i^{1−s_i}``. The law of total probability over the profiled units'
    states, so it is exact — verified equal to an independently built
    per-hour table to 1e-14. ``2^k`` vectorised evaluations over H.

    ``fixed_up``: positions in ``mixed`` whose state is forced UP — the
    attribution counterfactual (unit ``i`` perfectly available). With no
    ``mixed`` units this is one plain vectorised evaluation.

    With ``too_many_states`` the units are added up hour by hour instead
    (``_HourlySum``); then at most one of them can be ``fixed_up``.

    A unit whose availability is zero in every hour is enumerated over ONE
    state rather than two: see the comment at ``silent`` below for why that
    is exact.
    """
    r = np.asarray(residual, dtype=np.float64)
    H = r.shape[0]
    mixed = tuple(mixed)
    lolp = np.zeros(H, dtype=np.float64)
    eue = np.zeros(H, dtype=np.float64)
    if not mixed:
        return 1.0 - dist.survival_vec(r), dist.expected_shortfall_vec(r)
    if too_many_states(mixed):
        (one,) = fixed_up or (None,)
        return _HourlySum(dist, mixed, H).read([r], (one,))[0][0]
    avail = np.stack([_availability_mw(u, H) for u in mixed])   # (k, H)
    levels = [unit_levels(u) for u in mixed]
    # A unit that can supply NOTHING in any hour needs no state of its own.
    # Its two states differ by `s_i · a_{i,h}` = 0, so the pair contributes
    # `(1−q_i)·X + q_i·X = X` to every term — the law of total probability
    # over a variable nothing depends on. Dropping it is therefore EXACT,
    # not an approximation, and it halves the `2^k` evaluations per such
    # unit.
    #
    # Not hypothetical: an all-NaN `p_max_pu` column is read as "unavailable
    # every hour" (M3) and reaches here as a profile of zeros, so the cheap
    # data defect that phase 12f exists for is exactly the case that paid
    # for a doubled mixture. `nan`-free by construction — `_availability_mw`
    # is built from a clamped profile — but a non-finite row is left in the
    # enumeration rather than guessed at.
    # The test is EXACT zero, not `max() <= 0`. A weaker test also matches an
    # availability that is negative in every hour, and that unit is NOT
    # capacity-neutral: freezing it applies its negative contribution with
    # probability 1 instead of `1 − q_i`, which is simply a different (wrong)
    # answer. Negative availabilities should not reach here at all — both
    # branches of `_fleet_units` clip at 0 — but the collapse is only sound
    # under its own premise, so it asserts that premise rather than assuming
    # the upstream clip.
    silent = {i for i in range(len(mixed))
              if np.isfinite(avail[i]).all() and not np.any(avail[i])}
    free = [i for i in range(len(mixed))
            if i not in fixed_up and i not in silent]
    for states in itertools.product(*(levels[i] for i in free)):
        s = np.ones(len(mixed), dtype=np.float64)
        prob = 1.0
        for i, (up, chance) in zip(free, states):
            s[i] = up
            prob *= chance
        if prob <= 0.0:
            continue
        x = r - (s[:, None] * avail).sum(axis=0)
        lolp += prob * (1.0 - dist.survival_vec(x))
        eue += prob * dist.expected_shortfall_vec(x)
    return lolp, eue


def hourly_adequacy(dist: CapacityDistribution, residual_load: pd.Series,
                    *, weights: pd.Series, mixed=()) -> dict:
    """
    Screening LOLP/LOLE/EUE over an EXOGENOUS residual-load series (MW),
    weighted by the snapshot weights. Hours with residual ≤ 0 contribute
    nothing. Per-period split mirrors the other adequacy surfaces
    (MultiIndex level 0, else "ALL"). ``mixed``: profiled units mixed per
    hour on top of the table (``mixture_hourly``); empty for a plain table.
    """
    w = weights.reindex(residual_load.index).fillna(0.0)
    lolp_arr, eue_arr = mixture_hourly(
        dist, residual_load.to_numpy(dtype=np.float64), mixed)
    # Clamped at 0: the survival table's rounding can read −1.8e-15 when
    # capacity exactly covers load (whole-branch review, N1).
    lolp = pd.Series(np.maximum(lolp_arr, 0.0), index=residual_load.index)
    eue_h = pd.Series(np.maximum(eue_arr, 0.0), index=residual_load.index)
    lole_t = lolp * w
    eue_t = eue_h * w
    if isinstance(residual_load.index, pd.MultiIndex):
        lvl = residual_load.index.get_level_values(0)
        by_period = {
            int(p): {"lole_hours": float(lole_t[lvl == p].sum()),
                     "eue_mwh": float(eue_t[lvl == p].sum())}
            for p in sorted(set(lvl))
        }
    else:
        by_period = {"ALL": {"lole_hours": float(lole_t.sum()),
                             "eue_mwh": float(eue_t.sum())}}
    return {
        "lole_hours": float(lole_t.sum()),
        "eue_mwh": float(eue_t.sum()),
        "lolp_max": float(lolp.max()) if len(lolp) else 0.0,
        "by_period": by_period,
    }


def _finite_at(row, col) -> float | None:
    """``row[col]`` as a finite float, or None when it is absent, unparseable
    or NaN/inf. One accessor so the capacity rule below reads as the rule."""
    try:
        v = float(row[col])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _is_extendable(row) -> bool:
    """``p_nom_extendable`` on a component row (the column name is the same on
    ``generators`` and on ``storage_units``). Missing/NaN is NOT extendable —
    ``bool(nan)`` is True, which is exactly the wrong default here."""
    try:
        v = row["p_nom_extendable"]
    except (KeyError, IndexError, TypeError, ValueError):
        return False
    if v is None:
        return False
    if isinstance(v, float) and math.isnan(v):
        return False
    return bool(v)


def solved_capacity(row) -> float:
    """
    THE capacity of one component row for the adequacy engines, in ONE place
    (coupling-loop spec §1.1; plan finding [B2]). Generators and storage share
    it because they shared the bug.

    For an **extendable** row whose frame carries a **finite** ``p_nom_opt``,
    that value is AUTHORITATIVE — **including 0.0**. An extendable asset the
    LP declined to build has zero capacity; the previous rule took the first
    finite value ``> 0`` from ``("p_nom_opt", "p_nom")``, so a declined asset
    fell through to its pre-solve NAMEPLATE and the COPT/MC scored a plan
    containing capacity that does not exist. The bias is optimistic and worst
    for an extendable battery, which was simulated at full power AND full
    energy.

    ``p_nom`` remains the fallback for NON-extendable rows, for frames with no
    ``p_nom_opt`` column, and for non-finite values. On that path the historic
    ``first finite value > 0`` chain is kept VERBATIM: PyPSA writes
    ``p_nom_opt = p_nom`` for a non-extendable row after a solve and leaves it
    at its 0.0 default before one, so the chain and ``p_nom`` already agree
    wherever the data is sane — and keeping it agreeing bit-for-bit is what
    leaves the pinned RTS-79/RBTS anchors untouched.

    Note the consequence, which is intended: on an UNSOLVED network PyPSA's
    ``p_nom_opt`` default is 0.0, so an extendable row reads as 0 MW until a
    solve writes a size. These engines score a solved PLAN; an extendable
    asset that no solve has sized is not capacity anyone can count on.
    """
    if _is_extendable(row):
        v = _finite_at(row, "p_nom_opt")
        if v is not None:
            # Clamp: a negative solved size is data noise, not a claim.
            return max(v, 0.0)
    for col in ("p_nom_opt", "p_nom"):
        v = _finite_at(row, col)
        if v is not None and v > 0:
            return v
    return 0.0


def _firm_capacity(gens: pd.DataFrame, g) -> float:
    """Firm capacity of generator ``g`` — ``solved_capacity``'s rule, applied
    to a row of ``n.generators``."""
    return solved_capacity(gens.loc[g])


def _membership_walk(n, elec_buses, *, keep_zero_capacity: bool = False):
    """
    THE generator-membership decision, in one place (spec §3.1).

    Yields ``(label, capacity_mw, capacity_series, occurrence_row)`` (the
    third element is Phase 12d's, see below) for every generator that
    clears the scope tests — non-slack, at an electrical bus, positive firm
    capacity — in ``n.generators`` order. The branch each caller then takes is
    the SAME one-line test on the resolved occurrence row:
    ``row["source"] != "missing"`` is an occurrence-bearing COPT/MC unit,
    ``== "missing"`` is must-take (netted into the residual at its hourly
    availability).

    Extracted rather than duplicated because two consumers now depend on the
    answer and they must agree BY CONSTRUCTION: ``fleet_and_residual`` decides
    who gets sampled, and the ELCC candidate enumeration decides who the UI may
    ask for a capacity credit. A generator the enumeration called a unit and
    this loop called must-take is not a cosmetic disagreement — it is a 404 on
    a name the picker itself offered.

    ``keep_zero_capacity`` (coupling-loop spec §1.2, plan finding [B1]) is the
    ONE test this walk relaxes: with it, a generator that clears every scope
    test EXCEPT ``cap > 0`` is still yielded, at 0.0 MW. ``sample_capacity``
    keys each unit's RNG substream to its POSITION in the fleet tuple, so a
    unit entering or leaving between two solves shifts every downstream unit's
    entire outage path — and building previously-unbuilt firm capacity is the
    canonical LP response to a tighter cap. Holding the zero-capacity row in
    the fleet keeps membership (the name set AND its order) invariant across
    those solves at no cost: the unit draws its chain, consumes its substream
    and contributes 0 MW, exactly the exclude-but-consume discipline
    ``elcc`` already uses. Default ``False`` — every existing surface (COPT,
    the MC study, ELCC, the pinned benchmark anchors) is unchanged.

    **Phase 12d.** The walk yields ``(label, capacity_mw, capacity_series,
    occurrence_row)``: ``capacity_mw`` is now ``max_P c_P`` over the period
    blocks and ``capacity_series`` the ``(H,)`` MW series when ``c_P`` is not
    constant (``services.adequacy.activity``: PyPSA's own activity mask per
    period, and the persisted vintage breakdown). The ``cap > 0`` test is on
    that maximum, so membership depends on the static ``active`` column and
    on "unbuilt or inactive in every period" — both are ``cap_max = 0`` — and
    on nothing per period. Every consumer (the reserve margin,
    ``fleet_and_residual``, ``must_take_generators``, ``occurrence_units``,
    ``portfolio_population``) reads this ONE walk (plan v1 review, finding 5).
    """
    from services.adequacy.activity import ActivityContext, period_blocks
    from services.adequacy.occurrence import resolve_outage_params
    from services.adequacy.slack import slack_generator_mask

    gens = getattr(n, "generators", None)
    if gens is None or gens.empty:
        return
    slack = slack_generator_mask(gens)
    params = resolve_outage_params(n, "generators")
    ctx = ActivityContext(n, "generators", period_blocks(n.snapshots))
    for g in gens.index:
        if bool(slack.get(g, False)):
            continue
        if str(gens.at[g, "bus"]) not in elec_buses:
            continue
        cap, series = ctx.capacity_series(g, gens.loc[g])
        if cap <= 0 and not keep_zero_capacity:
            continue
        yield g, cap, series, params.loc[g]


def must_take_generators(n) -> list[str]:
    """
    The names of the MUST-TAKE generators — the exact complement of the unit
    branch in ``fleet_and_residual``'s membership loop, taken from the same
    walk rather than re-derived (see ``_membership_walk``).

    These are the ``kind="vre"`` ELCC candidates: their output was netted into
    the residual, so pricing them means un-netting the profile, which is
    exactly what ``elcc._resolve`` does with the profiles
    ``mc.snapshot_inputs(n, vre_assets=…)`` preserves.

    The walk is taken at the DEFAULT ``keep_zero_capacity=False`` on purpose,
    and the candidate list is therefore the same under either value of the
    flag: a zero-capacity row has no profile worth un-netting (``profile × 0``
    is the zero series), and offering it as a VRE candidate would price a
    capacity credit for an asset that does not exist. The superset fleet is a
    SAMPLING-stability device (§1.2); it is not a change to who the UI may ask
    about.
    """
    from services.carrier_kind import electric_buses

    buses = getattr(n, "buses", None)
    if buses is None:
        return []
    elec_buses = electric_buses(n)
    return [str(g) for g, _cap, _series, row in _membership_walk(n, elec_buses)
            if row["source"] == "missing"]


def _occurrence_profile(p_max_pu_t, g, snapshots) -> np.ndarray | None:
    """The availability series an occurrence-bearing unit carries into the
    engines (Phase 12c-pre, plan v2.1 C1): its ``p_max_pu`` column when that
    column is INFORMATIVE (not identically 1), aligned to the snapshots. A
    non-finite hour (NaN or ±inf) is availability 0 — one explicit line, the
    rule the reserve margin's net-load WINDOW nets a NaN hour by (Phase 12b
    rule 1). NOTE the margin's *derate* does not share it: its window mean
    skips NaN (a pandas mean), so on a NaN hour the derate and the engines'
    expectation differ — recorded as an open item by the shipped-code
    review, not papered over here. ±inf is dropped too because
    ``nan_to_num`` would otherwise keep it, the product ``profile × cap``
    would overflow, and the mixture would index the table with NaN (shipped-
    code review, finding 1). The STATIC column is still not read here — it
    never becomes a profile — but since Phase 12h it is no longer ignored:
    ``static_fold_factor`` folds it into the unit's CAPACITY instead, which
    needs no per-hour mixture and costs no ``K_EXACT`` slot."""
    if p_max_pu_t is None or g not in getattr(p_max_pu_t, "columns", []):
        return None
    col = p_max_pu_t[g].reindex(snapshots)
    vals = col.to_numpy(dtype=np.float64)
    finite = np.isfinite(vals)
    if not finite.any():
        # A column with NO finite hour (whole-branch review, M3): by rule 1
        # every hour is unavailable, and the margin's window nets it at 0.
        # `series_is_informative` reads an all-NaN column as "not
        # informative" and the unit was then credited at nameplate.
        return np.zeros_like(vals)
    if not series_is_informative(vals):
        return None
    # Clip at 0, the same rule the must-take branch applies (IEEE 39-bus
    # review, F6). F6 was closed on that branch only, so a negative
    # `p_max_pu` on an OCCURRENCE-bearing unit still reached the mixture as
    # a negative availability — a farm that consumes, subtracting from the
    # residual in the engines while the LP dispatches nothing from it. An
    # availability is a fraction of nameplate; below zero it is not a weaker
    # one, it is meaningless. Informativeness is still judged on the column
    # as given, so clipping cannot turn an ignored column into a read one.
    return np.clip(np.where(finite, vals, 0.0), 0.0, None)


def static_fold_factor(gens, p_max_pu_t, g) -> float | None:
    """Phase 12h (H3): the STATIC ``p_max_pu`` an occurrence-bearing unit's
    capacity is scaled by, or None when there is nothing to fold.

    12c-pre left the static column unread on purpose, because folding it in
    *and* applying an outage rate double-counts the PyPSA-Eur case, whose
    historical capacity factors already contain forced outages. Phase 12h
    gives that case a name — ``p_max_pu_includes_outages`` — so the fold can
    ship: the engines apply the CF the LP applies.

    The gate is the ABSENCE of a ``p_max_pu`` column for this unit, not
    ``series_is_informative``: PyPSA lets ANY column supersede the static
    cell (measured — a static 0.8 beside an all-ones column dispatches at
    1.0), and ``reserve_margin_facts`` reads the column the same way, so a
    fold beside an all-ones column would invent a derate that neither the LP
    nor the margin applies (plan v6 §H3; v5 review, finding 1).
    """
    if p_max_pu_t is not None and g in getattr(p_max_pu_t, "columns", []):
        return None
    if gens is None or "p_max_pu" not in getattr(gens, "columns", []):
        return None
    try:
        cf = float(gens.at[g, "p_max_pu"])
    except (TypeError, ValueError, KeyError):
        return None
    # Only a factor in [0, 1) is folded, and the two exclusions are separate
    # defects the shipped-code review measured (findings 2 and 3):
    #
    #  * cf > 1 -- `reserve_margin_facts` clamps its `avail_static` to [0, 1],
    #    so folding 1.5 credits the engines 142.5 MW firm where the margin
    #    credits 95.0. Before 12h the two AGREED here (both at nameplate),
    #    and this is the very class of divergence 12h exists to close, so
    #    declining to fold IS the clamp to 1 and restores that agreement;
    #  * cf < 0 -- the schema accepts a negative `p_max_pu` (it checks
    #    finiteness, not range), and folding it gives a NEGATIVE capacity,
    #    which `_shift_deterministic` cannot index: `GET /results/copt`
    #    became a 500 on a network that returned 200 before 12h.
    #
    # cf == 0.0 IS folded, to 0 MW: that is the honest reading of "this unit
    # is off for this study", and it was measured to reach the COPT, the MC
    # and `elcc_candidates` without raising.
    if not math.isfinite(cf) or cf >= 1.0:
        return None
    # cf < 0 folds to 0 MW (whole-branch review, M2): the margin clamps its
    # `avail_static` to [0, 1], so a negative cell credits 0 there, and the
    # LP can dispatch nothing from it; crediting the engines at nameplate
    # for the same cell was the divergence 12h exists to close.
    return max(cf, 0.0)


def occurrence_units(n) -> list[tuple[str, float, object]]:
    """``(name, capacity_mw, occurrence_row)`` for every generator the
    membership walk admits to the sampled fleet — the population preflight
    must speak about when it discloses how a profile is modelled. The same
    walk ``fleet_and_residual`` takes, so the two cannot disagree."""
    from services.carrier_kind import electric_buses

    buses = getattr(n, "buses", None)
    if buses is None:
        return []
    elec_buses = electric_buses(n)
    return [(str(g), cap, row) for g, cap, _series, row in _membership_walk(n, elec_buses)
            if row["source"] != "missing"]


@dataclass(frozen=True)
class FleetSplit:
    """How ``split_fleet`` partitions a fleet for the COPT surface."""
    table: tuple          # two-state units, convolved into the table
    mixed: tuple          # profiled units, mixed or added up per hour
    # Phase 12h: profiled units whose outage rate is ZERO — their
    # availability series is declared to already include outages
    # (``p_max_pu_includes_outages``), so there is no random state to mix.
    # ``_screen_block`` nets them at their FULL ``a_{i,h}``, which is exact
    # (one state), and they never count against ``K_EXACT``. Defaulted so
    # every existing ``FleetSplit(...)`` construction stays valid.
    deterministic: tuple = ()


def rate_is_zero(u) -> bool:
    """Phase 12h: whether a unit has NO outages to sample — its availability
    is declared to already include them, so the rate was zeroed at
    ``resolve_outage_params``. Shared with the ``/mc`` payload, which never
    calls ``split_fleet`` and must agree with it about the same fleet.

    Total on a NaN rate — a unit whose rate is not a finite
    number is NOT deterministic, so it stays on the sampled path rather than
    falling out of every bucket."""
    try:
        q = float(u.q)
    except (TypeError, ValueError):
        return False
    return math.isfinite(q) and q <= 0.0


def split_fleet(units) -> FleetSplit:
    """
    Partition: units without a profile go into the table, profiled units are
    mixed per hour (``mixture_hourly``), largest ``mean(a_{i,h})`` first and
    then by name, so their order is a property of the data, not of the frame.

    Phase 12h: a profiled unit whose rate is zero carries no random state,
    so it goes to ``deterministic`` instead — netted at full availability by
    ``_screen_block``, exactly.
    """
    table = tuple(u for u in units if u.profile is None)
    profiled = [u for u in units if u.profile is not None]
    deterministic = tuple(u for u in profiled if rate_is_zero(u))
    mixed = [u for u in profiled if not rate_is_zero(u)]
    mixed.sort(key=lambda u: (
        -float(np.nanmean(np.asarray(u.profile, dtype=np.float64))) * float(u.capacity_mw),
        u.name))
    return FleetSplit(table=table, mixed=tuple(mixed), deterministic=deterministic)


def deterministic_output(deterministic, H: int) -> np.ndarray:  # noqa: N803
    """Phase 12h: ``Σ_j a_{j,h}`` over the rate-zero profiled units — what is
    subtracted from the residual for them. At FULL availability and with no
    ``(1 − q)`` term at all, because their series already carries whatever
    outages they have. Exact: one state. Zero when none."""
    out = np.zeros(int(H), dtype=np.float64)
    for u in deterministic:
        out += _availability_mw(u, H)
    return out


def fleet_weights(n):
    """The per-snapshot weights the MC samples with (``MCInputs.weights``):
    the generators' weighting over every snapshot. One call, so the study
    start's resolution check (template-e2e 21) reads what the MC reads."""
    from services import period_utils as _period_utils

    return _period_utils.snapshot_weights(n, "generators", sns=n.snapshots)


def split_plants(units, n, component: str, mw: dict, cfg, island) -> list[CoptUnit]:
    """``units`` with those that stand for several split into them (E4-56):
    ``mw`` gives each asset's capacity in the MW its unit size is stated in (a
    Link's are those it takes in). A size that cannot be used is refused as a
    rate is."""
    from services.adequacy.occurrence import OutageRateError
    from services.adequacy.unit_sizes import UnitSizeError, unit_sizes

    try:
        sizes = unit_sizes(n, component, list(mw), mw, cfg, island)
    except UnitSizeError as exc:
        raise OutageRateError(str(exc)) from exc
    out = []
    for u in units:
        name = u.name.removeprefix("link:") if component == "Link" else u.name
        split = sizes[name]
        several = len(split.sizes_mw) > 1 and not rate_is_zero(u)
        whole = math.fsum(split.sizes_mw)
        out.append(replace(
            u, shares=tuple(x / whole for x in split.sizes_mw) if several else (),
            joint="mean" if several else "", size_source=split.source,
            size_assumed=split.assumed))
    return out


def fleet_and_residual(n, *, keep_zero_capacity: bool = False, cfg=None,
                       demand_scaled_in_place: bool = False, seen=None,
                       netted_mw: dict | None = None, island=None,
                       ) -> tuple[list[CoptUnit], pd.Series, pd.Series]:
    """
    Apply the membership rule to a network: returns (COPT units, residual
    electrical load MW per snapshot, energy weights).

    Electrical scope and slack exclusion use the same classifiers as the
    ENS cap; occurrence resolution the same fallback chain as preflight —
    the engine and the target can never disagree on who counts.

    ``keep_zero_capacity`` is the superset-fleet flag (spec §1.2): see
    ``_membership_walk``. Default ``False`` changes nothing anywhere; ``True``
    admits occurrence-bearing generators at ``capacity_mw=0.0`` so that
    positional CRN substreams stay stable across networks that differ only in
    what the LP built. It is the coupling loop's flag — the COPT table, the MC
    study endpoint and ELCC all take the default.

    ``cfg`` / ``demand_scaled_in_place`` (Phase 12c-0): the demand is read on
    the LP's basis — ``loads_t.p_set`` with the solver config's load scalers
    applied through ``services.adequacy.demand`` — unless the caller says the
    transforms are already in place. ``cfg=None`` reads the raw frame, which
    is the LP's basis whenever no scaler is configured.

    ``cfg`` and ``island`` (the project's island settings, or None) also name
    the size of a plant's units (``split_plants``).

    E4-38: a supply counts only in the hours in which an open path leads from
    it to a load (``connected``; ``seen`` is its answer when the caller has
    it). A unit keeps its place and its size, and its availability is 0 in the
    other hours, so every unit draws the outages it always drew.

    ``netted_mw``, when given, receives the MW per hour of each must-take
    generator, also in the hours in which it reaches no load.
    """
    from services.adequacy.connected import connected
    from services.carrier_kind import electric_buses, electric_loads

    if seen is None:
        seen = connected(n, cfg, demand_scaled_in_place=demand_scaled_in_place)
    gens = n.generators
    loads = n.loads
    snapshots = n.snapshots
    w = fleet_weights(n)

    elec_buses = electric_buses(n)

    p_max_pu_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)

    units: list[CoptUnit] = []
    must_take = pd.Series(0.0, index=snapshots)
    unusable: list[str] = []
    refused: list[str] = []
    for g, cap, series, row in _membership_walk(
            n, elec_buses, keep_zero_capacity=keep_zero_capacity):
        when = None if seen is None else seen.at(gens.at[g, "bus"])
        if row["source"] != "missing":
            # Whole-branch review S1: a rate outside [0, 1) reaches here from
            # a bundle or netCDF the schemas never saw. Convolving it turns
            # the whole fleet's table into nonsense (LOLE −1.4 h measured
            # for one q = 1.5 unit), so it is REFUSED, named, before any
            # unit is built — the MC and both loops read this same walk.
            # LG-13b: a basis outside FOR/EFORd is refused the same way,
            # ahead of the rate gate and named by its own message.
            if (why := basis_refusal(row)) is not None:
                refused.append(f"{g} ({why})")
                continue
            if not rate_is_usable(row["rate"]):
                unusable.append(f"{g} (rate {_as_float(row['rate']):g})")
                continue
            # Phase 12h: fold a static ``p_max_pu`` into the CAPACITY (and
            # into the per-period capacity series 12d may have given the
            # unit), leaving ``profile`` None — a constant availability
            # needs no per-hour mixture and costs no ``K_EXACT`` slot. On
            # THIS branch only: the must-take branch below applies the
            # static column itself, so folding before the branch would
            # SQUARE it for every must-take farm.
            cf = static_fold_factor(gens, p_max_pu_t, g)
            carrier = ""
            if "carrier" in gens.columns:
                carrier = str(gens.at[g, "carrier"] or "").strip().lower()
            from services.adequacy.occurrence import library_citation as _lib_cite
            cite = ""
            if str(row["source"]) == "carrier_default":
                cite = _lib_cite(carrier) or ""
            profile = _occurrence_profile(p_max_pu_t, g, snapshots)
            size = cap if series is None else series
            aside = None if when is None else (
                np.where(when, 0.0, 1.0 if profile is None else profile)
                * size * (1.0 if cf is None else cf))
            if when is not None:
                profile = when.astype(np.float64) if profile is None else profile * when
            units.append(CoptUnit(
                name=str(g),
                capacity_mw=cap if cf is None else cap * cf,
                q=float(row["rate"]),
                basis=str(row["basis"]), mttr_hours=float(row["mttr_hours"]),
                source=str(row["source"]),
                mttr_source=str(row["mttr_source"]),
                library_citation=cite,
                profile=profile,
                capacity_series=(series if cf is None or series is None
                                 else series * cf),
                builds_up=series is not None,
                folded_constant=cf,
                outages_in_availability=bool(row.get("outages_in_availability", False)),
                aside=aside,
            ))
        else:
            # Must-take: available output at its given hourly availability,
            # times its capacity IN THAT HOUR (Phase 12d: the series in MW
            # when the row is not active, or not fully built, everywhere).
            cap_h = cap if series is None else series
            # IEEE 39-bus review, F6: availability is clipped at 0 on BOTH
            # branches. M2 clamped the fold (the occurrence-bearing branch
            # above); a must-take farm with a negative `p_max_pu` still
            # subtracted from the residual — measured as a residual of 120
            # against a demand of 100, i.e. the farm CONSUMING, while the
            # margin lists the same unit unpriceable and the LP dispatches
            # nothing from it. An availability is a fraction of nameplate;
            # below zero it is not a weaker one, it is meaningless.
            if p_max_pu_t is not None and g in getattr(p_max_pu_t, "columns", []):
                avail = (p_max_pu_t[g].reindex(snapshots).fillna(0.0)
                         .clip(lower=0.0) * cap_h)
            else:
                try:
                    static = float(gens.at[g, "p_max_pu"]) if "p_max_pu" in gens.columns else 1.0
                except (TypeError, ValueError):
                    static = 1.0
                if not math.isfinite(static):
                    static = 1.0
                avail = pd.Series(max(static, 0.0) * cap_h, index=snapshots)
            if netted_mw is not None:
                netted_mw[str(g)] = avail.to_numpy(dtype=np.float64)
            if when is not None:
                avail = avail * when
            must_take = must_take.add(avail, fill_value=0.0)

    refuse_bases(refused, "generator(s)")
    if unusable:
        raise OutageRateError(
            "outage rate outside [0, 1) on "
            f"{len(unusable)} generator(s): {', '.join(unusable[:10])}"
            f"{' …' if len(unusable) > 10 else ''}. An outage rate is a "
            "probability-like unavailability; fix the value (or clear it so "
            "the per-carrier default applies) before running an adequacy "
            "engine on this network.", bad=unusable)
    demand = pd.Series(0.0, index=snapshots)
    if loads is not None and not loads.empty and "bus" in loads.columns:
        from services.adequacy.demand import demand_frame_for, loads_in_service
        p_set_t = demand_frame_for(
            n, cfg, demand_scaled_in_place=demand_scaled_in_place)
        electric = set(electric_loads(n))
        for l in loads_in_service(n):
            if str(l) not in electric:
                continue
            if seen is not None and seen.joined is not None:
                # a grid behind its import Links: what is apart from them neither feeds nor drains them
                apart = ~seen.joined[str(loads.at[l, "bus"])]
                if apart.any():
                    here = (p_set_t[l].reindex(snapshots).fillna(0.0)
                            if p_set_t is not None and l in getattr(p_set_t, "columns", [])
                            else pd.Series(float(loads.at[l, "p_set"] or 0.0), index=snapshots))
                    demand = demand.add(here * ~apart, fill_value=0.0)
                    continue
            if p_set_t is not None and l in getattr(p_set_t, "columns", []):
                demand = demand.add(p_set_t[l].reindex(snapshots).fillna(0.0),
                                    fill_value=0.0)
            else:
                try:
                    demand = demand + float(loads.at[l, "p_set"] or 0.0)
                except (TypeError, ValueError):
                    continue

    residual = demand - must_take
    # The size counts on the asset's own MW, before a constant availability.
    mw = {u.name: u.capacity_mw / (u.folded_constant or 1.0) for u in units}
    units = split_plants(units, n, "Generator", mw, cfg, island)
    return units, residual, w


def deconvolve(dist: CapacityDistribution, *, capacity_mw: float,
               q: float) -> CapacityDistribution:
    """
    Remove one two-state unit from the table: solve f = conv(g, unit) for g
    via the stable forward recursion over the unit's apportioned states
    ordered by index (state 0 = the outage, weight q):

        g(c) = ( f(c) − Σ_{k>0} p_k · g(c − k) ) / p_0-complement structure

    Concretely with states [(0, q), (k1, p1), (k2, p2)] the recursion is
        g(c) = ( f(c) − p1·g(c−k1) − p2·g(c−k2) ) / q        …when q > 0

    which is numerically stable for q < 0.5 (the usual regime — FORs are a
    few percent). When q is 0, ~1, or the recursion loses mass, the caller
    should rebuild without the unit instead (attribute_criticality does).
    Raises ValueError when the recursion is unusable.
    """
    states = _unit_states(capacity_mw, q, dist.delta_mw)
    # Recursion divides by the LOWEST state's probability — for a two-state
    # unit that is the outage state (index 0, prob q).
    base_k, base_p = states[0]
    assert base_k == 0
    if base_p < 1e-9 or base_p > 0.5:
        raise ValueError("deconvolution unstable for this q — rebuild instead")
    others = states[1:]
    f = dist.probs
    g = np.zeros_like(f)
    for c in range(len(f)):
        acc = f[c]
        for k, p in others:
            if c - k >= 0:
                acc -= p * g[c - k]
        g[c] = acc / base_p
    # Trim to the reduced fleet's support and guard against lost mass.
    total = float(g.sum())
    if not (0.999 <= total <= 1.001) or (g < -1e-6).any():
        raise ValueError("deconvolution lost probability mass — rebuild instead")
    g = np.clip(g, 0.0, None)
    return CapacityDistribution(g, dist.delta_mw)


def _shift_deterministic(dist: CapacityDistribution, capacity_mw: float) -> CapacityDistribution:
    """Convolve in a PERFECTLY AVAILABLE unit (q=0) of the given size —
    i.e. shift the distribution up, mean-preserving apportioning included."""
    if dist.levels_mw is not None:
        return CapacityDistribution(dist.probs, None, dist.levels_mw + capacity_mw)
    states = _unit_states(capacity_mw, 0.0, dist.delta_mw)
    size = len(dist.probs) + max(k for k, _ in states) + 1
    out = np.zeros(size)
    for k, p in states:
        if p > 0:
            out[k:k + len(dist.probs)] += p * dist.probs
    return CapacityDistribution(out, dist.delta_mw)


def _on_states_of(dist: CapacityDistribution, base: CapacityDistribution) -> CapacityDistribution:
    """``dist`` on the states of ``base``. A fleet with one unit always up can
    only have capacities the whole fleet can have too, so none is moved."""
    if base.levels_mw is None:
        return dist
    at = np.searchsorted(base.levels_mw, dist.levels_mw - TIE_MW)
    return CapacityDistribution(np.bincount(at, weights=dist.probs, minlength=len(base.probs)), None, base.levels_mw)


DETERMINISTIC_ROW_NOTE = (
    "no sampled outages: this unit's availability already includes them "
    "(p_max_pu_includes_outages), so it is netted at its full availability "
    "and its outage criticality is zero by construction")

RATE_ZERO_ROW_NOTE = (
    "no sampled outages: this unit's outage rate is 0 as entered, so it is "
    "netted at its full availability and its outage criticality is zero by "
    "construction")


def deterministic_row_note(u) -> str:
    """The note for a unit with no outages to sample — which of the two
    reasons applies (whole-branch review, M4)."""
    return (DETERMINISTIC_ROW_NOTE if getattr(u, "outages_in_availability", False)
            else RATE_ZERO_ROW_NOTE)


def is_flag_deterministic(u) -> bool:
    """Whether the Phase 12h flag zeroed this unit's rate — profiled OR
    folded (whole-branch review, M5: a flagged static-fold unit is a table
    unit at q = 0 and was in neither disclosure)."""
    return bool(getattr(u, "outages_in_availability", False)) and rate_is_zero(u)


#: Bin the counterfactual evaluations when at least this many units are mixed
#: (Phase 12e §2). A CONSTANT-FREE rule: the crossover between the binned and
#: the direct path is not a fixed ratio — the direct path costs ``α + β·H`` per
#: state with a large fixed ``α`` (numpy/Python overhead per ``mixture_hourly``
#: call), so the implied crossover measured from ~10 at k=0 to >210 at k=3 on
#: one machine. ``k ≥ 2`` is wrong on two measured points (n=300, k=2,
#: H ≤ 168: direct wins 1.3–1.6×, ≤35 ms) and gives up at most 0.14 s anywhere
#: in a 60-point sweep — against a floor of seconds. A machine-measured
#: constant would drift; this cannot.
BIN_MIN_MIXED = 2


def _eue_cells(residual, mixed, weights, delta_mw, *, fixed_up=frozenset(), exact=None):
    """``(A, B)``: the ``2^k`` mixture's cells binned onto the table grid.

    ``expected_shortfall_vec`` is a pure grid lookup,
    ``ES_d(x) = x·F_d[j] − G_d[j]`` with
    ``j = clip(ceil((x − TIE_MW)/Δ), 0, n_d)`` — and the ``x`` values depend only
    on the residual and the mixed units, NOT on the distribution. So the cells
    can be binned ONCE and every counterfactual becomes a dot product over the
    grid (``_eue_binned``), instead of ``2^k`` passes over ``H`` per unit.

        A[j] = Σ_{cells at j, x>0} P[s]·w_h·x     B[j] = Σ P[s]·w_h

    Exact, not an approximation: same grid rule, same ``x ≤ 0`` behaviour
    (``F[0] = G[0] = 0``, so a non-positive ``x`` lands on ``j = 0`` and
    contributes nothing either way). Cells beyond a shorter table are folded
    into its last index by ``_eue_binned``, exactly as ``clip`` does.

    ``exact``: a table with states of its own (``levels_mw``); the bins are
    then its states, and ``_on_states_of`` puts a counterfactual on them.
    """
    r = np.asarray(residual, dtype=np.float64)
    H = r.shape[0]
    w = np.asarray(weights, dtype=np.float64)
    mixed = tuple(mixed)
    if mixed:
        avail = np.stack([_availability_mw(u, H) for u in mixed])
    else:
        avail = np.zeros((0, H))
    levels = [unit_levels(u) for u in mixed]
    free = [i for i in range(len(mixed)) if i not in fixed_up]
    # One bin per grid index, plus one for everything beyond the longest
    # table. The top bin has to cover the largest `x` the mixture can produce,
    # which is NOT `r.max()` in general: `x = r − Σ s_i·a_i`, so a NEGATIVE
    # availability (a signed profile, or a signed capacity series) makes some
    # state's `x` exceed the residual. Binning on `r.max()` clipped those
    # cells to the top bin, and when the table outruns the residual — a long
    # fleet against a small load — `_eue_binned` then read them at the wrong
    # grid index instead of folding them: measured 70% relative error on a
    # 10-unit table with one hour of negative availability (shipped-code
    # review, finding 7). Bounding the subtracted term below per hour removes
    # the precondition rather than asserting it; for non-negative
    # availabilities `x_max == r.max()` and this is the same `n_max` as before.
    if len(mixed):
        sub_min = np.zeros(H, dtype=np.float64)
        for i in range(len(mixed)):
            sub_min += avail[i] if i in fixed_up else np.minimum(avail[i], 0.0)
        x_max = float((r - sub_min).max(initial=0.0))
    else:
        x_max = float(r.max(initial=0.0))
    n_max = (len(exact.probs) if exact is not None
             else int(np.ceil(max(x_max, float(r.max(initial=0.0)), 0.0) / delta_mw)) + 2)
    A = np.zeros(n_max + 1, dtype=np.float64)
    B = np.zeros(n_max + 1, dtype=np.float64)
    for states in itertools.product(*(levels[i] for i in free)):
        s = np.ones(len(mixed), dtype=np.float64)
        prob = 1.0
        for i, (up, chance) in zip(free, states):
            s[i] = up
            prob *= chance
        if prob <= 0.0:
            continue
        x = r - (s[:, None] * avail).sum(axis=0) if len(mixed) else r
        pos = x > 0.0
        if not pos.any():
            continue
        xv = x[pos]
        wv = w[pos] * prob
        j = (exact._grid_index(xv) if exact is not None
             else np.clip(np.ceil((xv - TIE_MW) / delta_mw), 0, n_max).astype(np.int64))
        np.add.at(A, j, wv * xv)
        np.add.at(B, j, wv)
    return A, B


def _eue_binned(dist: CapacityDistribution, cells) -> float:
    """``Σ_j (A[j]·F[j] − B[j]·G[j])`` — one counterfactual, as a dot product
    over the grid. Cells beyond this table's length fold into its last index,
    which is what ``_grid_index``'s ``clip`` does per cell."""
    A, B = cells
    n = len(dist.probs)
    if n + 1 >= A.shape[0]:
        Ac = np.zeros(n + 1); Bc = np.zeros(n + 1)
        Ac[:A.shape[0]] = A; Bc[:B.shape[0]] = B
    else:
        Ac = A[:n + 1].copy(); Bc = B[:n + 1].copy()
        Ac[n] += A[n + 1:].sum(); Bc[n] += B[n + 1:].sum()
    return float((Ac * dist._F[:n + 1]).sum()
                 - (Bc * dist._G[:n + 1]).sum())


def attribute_criticality(units: list[CoptUnit], dist: CapacityDistribution,
                          residual_load: pd.Series, *, weights: pd.Series,
                          voll: float, mixed=(),
                          deterministic=(),
                          horizon_hours: float | None = None) -> list[dict]:
    """
    Leave-one-out outage attribution (spec §3.3): for each unit i,

        ΔEUE_i = EUE(fleet as-is) − EUE(fleet with unit i PERFECTLY available)

    ``criticality_eur_per_year`` is ΔEUE_i · VoLL scaled to a year by
    ``HOURS_PER_YEAR / horizon_hours`` (LC-30), matching the annual occurrence.
    ``horizon_hours`` defaults to Σ ``weights``; a per-block call passes the
    WHOLE horizon's, so the blocks' criticalities sum to the annual figure.

    computed by deconvolving i out and convolving back a deterministic
    capacity of the same size. This prices the unit's OUTAGES over the full
    multi-outage state space — N-2 and beyond — which a single-contingency
    LP sweep structurally misses (its ΔEUE is zero whenever the rest of the
    fleet covers any single loss). Zero LP solves.

    Returns rows sorted by criticality, each carrying a contract-ready
    ``failure_mode`` dict (FailureModeResult shape: engine="copt",
    fidelity="analytic_convolution", class A). With voll ≤ 0 the € fields
    are 0 and ΔEUE remains the ranking.

    Phase 12c-pre: ``units`` are the TABLE units (``dist`` was built over
    them); ``mixed`` are the profiled units mixed per hour, as
    ``split_fleet`` returned them and as ``hourly_adequacy`` saw them. A
    table unit's counterfactual is the deconvolve-and-shift table under the
    SAME mixture; a mixed unit's is the mixture with its state fixed UP
    (``ΔEUE_i = EUE(mixture) − EUE(s_i ≡ 1)``).

    Phase 12h: ``deterministic`` are the rate-zero profiled units, already
    netted at full availability in the residual. Their counterfactual IS the
    base case, so ΔEUE is zero BY CONSTRUCTION — the row exists only so the
    unit is not silently absent from the FMECA worksheet, and it says so in
    its ``note``.
    """
    mixed = tuple(mixed)
    deterministic = tuple(deterministic)
    r = residual_load.to_numpy(dtype=np.float64)
    w = weights.reindex(residual_load.index).fillna(0.0).to_numpy(dtype=np.float64)
    if horizon_hours is None:
        horizon_hours = float(w.sum())
    nyears = float(horizon_hours) / HOURS_PER_YEAR
    scale, basis = criticality_scale(nyears)
    eue_basis = delta_eue_basis(nyears, annualised=False)

    def _eue(d, res, fixed_up=frozenset()) -> float:
        _lolp, eue_h = mixture_hourly(d, res, mixed, fixed_up=fixed_up)
        return float((eue_h * w).sum())

    # Phase 12e: bin the cells once and evaluate each counterfactual as a dot
    # product over the grid (`_eue_cells` / `_eue_binned`) when the mixture is
    # big enough to pay for it. `k < BIN_MIN_MIXED` keeps the direct path
    # byte-for-byte. The switch is evaluated HERE — once per call, and
    # `screening_analysis` calls this once per period block, so a block with
    # few mixed units is not charged for a histogram it does not need.
    exact = None if dist.levels_mw is None else dist
    # The hourly sum works on a grid: ``_screen_block`` builds such a table for a fleet that needs it.
    added = _HourlySum(dist, mixed, r.shape[0]) if too_many_states(mixed) and exact is None else None
    binned = len(mixed) >= BIN_MIN_MIXED or added is not None
    cells = (added.cells(r, w, dist.delta_mw) if added
             else _eue_cells(r, mixed, w, dist.delta_mw, exact=exact) if binned else None)

    base_eue = _eue_binned(dist, cells) if binned else _eue(dist, r)
    rows: list[dict] = []
    todo: list[tuple[CoptUnit, float, str | None]] = []
    # The table without a unit, and the unserved energy it gives, are those of the unit's kind: built once
    # per kind, not once per unit (441 tables for 440 units of two sizes otherwise).
    without_kind: dict[tuple[float, float], float] = {}
    for u in units:
        # Phase 12e: the rebuild, always. `deconvolve` is a Python loop over
        # the table while `build_copt` is n−1 vectorised convolutions, so on
        # the fleets measured (n = 2…300, q = 0.02…0.499, Δ = 1 MW and
        # MW-scale capacities) the rebuild is 3.3–5× faster — AND it is the
        # accurate side. `deconvolve` accepts any table whose mass lands in
        # 0.999…1.001, and that guard bounds the table's MASS only: no bound
        # on the ΔEUE it implies follows from it. What is known is measured,
        # not derived — the largest relative ΔEUE disagreement seen between
        # the two routes is 3.8e-5, on 45 × 100 MW at q = 0.05 with the
        # residual at full nameplate (pinned by F2e in
        # tests/test_adequacy_copt_cost.py), where the deconvolved table
        # carries 7.2e-4 of surplus mass. `deconvolve` stays for its
        # round-trip test; the attribution no longer calls it.
        # A table unit at q = 0 has no outages to price either — say why
        # (M5: the flagged static-fold case carried no note).
        note = deterministic_row_note(u) if rate_is_zero(u) else None
        if _kind(u) not in without_kind:
            others = [v for v in units if v.name != u.name]
            # exact stays exact: the others alone may fit a step that ``u`` does not
            without = _exact_states(others) if exact is not None else build_copt(others, delta_mw=dist.delta_mw)
            perfect = _shift_deterministic(without, u.capacity_mw)
            without_kind[_kind(u)] = (_eue_binned(_on_states_of(perfect, dist), cells) if binned
                                      else _eue(perfect, r))
        todo.append((u, without_kind[_kind(u)], note))
    if added:
        # Each less than the figure the same sum gives, not the table's reading of it.
        (_, whole), *up = (x[0] for x in added.read([r], (None, *range(len(mixed)))))
        todo += [(u, base_eue - float(((whole - eue_h) * w).sum()), None)
                 for u, (_lolp, eue_h) in zip(mixed, up)]
    for i, u in enumerate(() if added else mixed):
        # A mixed unit's counterfactual FIXES its state up, which changes the
        # cells — so it needs its own binning pass (k of them, not n).
        if binned:
            todo.append((u, _eue_binned(dist, _eue_cells(
                r, mixed, w, dist.delta_mw, exact=exact, fixed_up=frozenset({i}))), None))
        else:
            todo.append((u, _eue(dist, r, fixed_up=frozenset({i})), None))
    for u in deterministic:
        # No outages to price: the residual already nets this unit at its
        # full ``a_{i,h}``, so "perfectly available" is the fleet as-is.
        todo.append((u, base_eue, deterministic_row_note(u)))
    for u, eue_perfect, note in todo:
        delta_eue = max(base_eue - eue_perfect, 0.0)
        crit_eur = delta_eue * max(float(voll), 0.0) * scale
        # A plant's mode is one of its units out, so each unit counts (E4-56).
        occ = (8760.0 * u.q / u.mttr_hours * max(len(u.shares), 1)
               if math.isfinite(u.mttr_hours) and u.mttr_hours > 0 else 0.0)
        severity = crit_eur / occ if occ > 0 else 0.0
        fm = {
            "mode_id": f"generator:{u.name}:forced_outage",
            "component_class": "Generator",
            "name": u.name,
            "failure_class": "A",
            "occurrence_per_year": occ,
            "occurrence_basis": u.basis or "FOR",
            "severity_eur": severity,
            "criticality_eur_per_year": crit_eur,
            "criticality_basis": basis,
            # C#14: ΔEUE is an expectation over the horizon, not scaled.
            "delta_eue_basis": eue_basis,
            "horizon_years": nyears,
            "in_metric_scope": True,
            "engine": "copt",
            "fidelity": "analytic_convolution",
            # P7: library vs override — distinct from folded_units[].source
            # ("static" CF fold), which is not rate provenance.
            "rate_source": u.source or "missing",
        }
        if u.source == "carrier_default" and u.library_citation:
            fm["library_citation"] = u.library_citation
        if u.source == "carrier_default" and u.mttr_source == "asset":
            fm["mttr_source"] = u.mttr_source  # the occurrence rests on it
        # P29 (B3): why a €0 row is €0 — additive, no number changes.
        fm["zero_reason"] = zero_reason(
            severity_eur=severity, delta_eue_mwh=delta_eue,
            occurrence_per_year=occ, in_metric_scope=True, voll=voll)
        row = {
            "name": u.name,
            "delta_eue_mwh": delta_eue,
            "criticality_eur_per_year": crit_eur,
            "failure_mode": fm,
        }
        if note is not None:
            row["note"] = note
        rows.append(row)
    # Phase 12e: the name breaks EXACT ties, so a payload built twice orders
    # identically. It does not make near-ties deterministic — two distinct
    # units whose ΔEUE differ by less than the binning error can still swap,
    # and after the deconvolve deletion two identical units may differ at
    # ~1e-12 (each rebuild convolves a different subset in a different order)
    # and are then not tied at all.
    rows.sort(key=lambda r: (-r["delta_eue_mwh"], r["name"]))
    return rows


def rough_table_note(metrics: dict) -> str | None:
    """The sentence for a table that is not exact, with what that leaves open; None for an exact one."""
    rough = metrics.get("rough_table")
    if not rough:
        return None
    (lole, lole_max), (eue, eue_max) = rough["lole_hours"], rough["eue_mwh"]
    return (f"This fleet has too many different unit sizes for an exact calculation. In steps of {rough['step_mw']:.3g} MW, "
            f"the hours with a shortfall are between {lole:.4g} and {lole_max:.4g} h, and the unserved energy is between "
            f"{eue:.4g} and {eue_max:.4g} MWh.")


def _notes(*notes) -> str | None:
    return " ".join(x for x in notes if x) or None


def merge_rough(parts) -> dict:
    """``{"rough_table": …}`` of the weighted ``(weight, metrics)`` parts, or {} where every table is exact."""
    parts = list(parts)
    steps = [m["rough_table"]["step_mw"] for _p, m in parts if m.get("rough_table")]
    if not steps:
        return {}
    out = {"step_mw": max(steps)}
    for key in ("lole_hours", "eue_mwh"):
        out[key] = [sum(p * (m["rough_table"][key][i] if m.get("rough_table") else m[key]) for p, m in parts) for i in (0, 1)]
    return {"rough_table": out}


def fidelity_note(split: FleetSplit) -> str | None:
    """The one sentence the ``/copt`` payload says about profiled units;
    None when the fleet has none."""
    if not split.mixed:
        return None
    names = ", ".join(u.name for u in split.mixed)
    how = ("adds them up hour by hour, in fine steps of their output."
           if too_many_states(split.mixed)
           else "mixes them exactly per hour over their outage states.")
    return (f"{len(split.mixed)} unit(s) carry both an availability series "
            f"and outage data ({names}): outages are sampled on the series "
            f"and the COPT {how}")


def screening_analysis(units, residual_load: pd.Series, *, weights: pd.Series,
                       voll: float, delta_mw: float | None = None) -> dict:
    """
    The whole COPT surface for one fleet, in one call: split, build the table over the two-state units, mix the profiled
    ones per hour, attribute. Returns ``metrics``, ``rows``, ``split``,
    ``dist``, ``residual`` (as evaluated) and ``fidelity_note``.

    **Phase 12d.** When any unit carries a ``capacity_series`` the fleet is
    evaluated PER PERIOD BLOCK: within a block every unit's capacity is one
    constant ``c_{i,P}`` (asserted), so the block's fleet is the units with
    ``c_{i,P} > 0`` at THAT scalar capacity (profile sliced to the block) and
    the single-block pipeline above runs unchanged on the block's residual
    and weights — EXACT for piecewise-constant capacity, where folding the
    series into ``profile`` would have pushed every asset with a build year
    into the ``2^k`` mixture.
    Merge: ``lole``/``eue`` summed, ``lolp_max`` the max, ``by_period`` the
    union, criticality rows merged BY NAME (``ΔEUE`` and the € summed,
    severity recomputed, a ``note`` kept if any block set one), the split
    reported once per unit, and ``dist`` / ``residual`` as dicts keyed by block label.
    When no unit carries a series this is the single-block path, byte for
    byte (plan v1 review, finding 8).
    """
    units = list(units)
    if not any(getattr(u, "capacity_series", None) is not None for u in units):
        return _screen_block(units, residual_load, weights=weights, voll=voll,
                             delta_mw=delta_mw)

    from services.adequacy.activity import period_blocks

    blocks = period_blocks(residual_load.index)
    w_full = weights.reindex(residual_load.index).fillna(0.0)
    # LC-30: every block annualises over the WHOLE horizon, so the by-name
    # merge below sums to ΣΔEUE_b · VoLL / nyears, not one year per block.
    horizon_hours = float(w_full.sum())
    per: dict = {}
    for label, start, end in blocks:
        per[label] = _screen_block(
            block_fleet(units, start, end), residual_load.iloc[start:end],
            weights=w_full.iloc[start:end], voll=voll, delta_mw=delta_mw,
            horizon_hours=horizon_hours)

    lole = sum(a["metrics"]["lole_hours"] for a in per.values())
    eue = sum(a["metrics"]["eue_mwh"] for a in per.values())
    lolp_max = max((a["metrics"]["lolp_max"] for a in per.values()), default=0.0)
    by_period: dict = {}
    for a in per.values():
        by_period.update(a["metrics"]["by_period"])
    metrics = {"lole_hours": float(lole), "eue_mwh": float(eue),
               "lolp_max": float(lolp_max), "by_period": by_period,
               **merge_rough((1.0, a["metrics"]) for a in per.values())}

    merged: dict[str, dict] = {}
    for a in per.values():
        for r in a["rows"]:
            m = merged.get(r["name"])
            if m is None:
                merged[r["name"]] = {**r, "failure_mode": dict(r["failure_mode"])}
                continue
            m["delta_eue_mwh"] += r["delta_eue_mwh"]
            m["criticality_eur_per_year"] += r["criticality_eur_per_year"]
            if "note" in r and "note" not in m:
                m["note"] = r["note"]
    for m in merged.values():
        fm = m["failure_mode"]
        crit = m["criticality_eur_per_year"]
        occ = float(fm.get("occurrence_per_year") or 0.0)
        fm["criticality_eur_per_year"] = crit
        fm["severity_eur"] = crit / occ if occ > 0 else 0.0
        # P29 (B3): re-derived from the merged numbers.
        fm["zero_reason"] = zero_reason(
            severity_eur=fm["severity_eur"], delta_eue_mwh=m["delta_eue_mwh"],
            occurrence_per_year=occ,
            in_metric_scope=bool(fm.get("in_metric_scope", True)), voll=voll)
    rows = sorted(merged.values(), key=lambda r: (-r["delta_eue_mwh"], r["name"]))

    # The merged split describes the fleet that was actually EVALUATED: a
    # unit with zero capacity in every block entered no table and gets no
    # criticality row, so reporting it in `split.table` would describe a
    # fleet the numbers do not come from (shipped-code review, finding 7).
    # Phase 12h: `deterministic` is rebuilt here as ONE FIELD alongside the
    # other two — not as a merge-only extra — because a field the merge
    # alone sets is empty on every single-block network, which is the
    # ordinary case (plan v6 §H2b; v4 review). The bucket is disjoint from
    # the other two by construction: `q` and `profile is None` are unit
    # properties that `replace` carries into every block unchanged.
    det_names = {u.name for a in per.values() for u in a["split"].deterministic}
    mixed_names = {u.name for a in per.values() for u in a["split"].mixed}
    table_names = {u.name for a in per.values() for u in a["split"].table} - mixed_names
    split = FleetSplit(
        table=tuple(u for u in units if u.name in table_names),
        mixed=tuple(u for u in units if u.name in mixed_names),
        deterministic=tuple(u for u in units if u.name in det_names))
    return {"metrics": metrics, "rows": rows, "split": split,
            "dist": {label: a["dist"] for label, a in per.items()},
            "residual": {label: a["residual"] for label, a in per.items()},
            "fidelity_note": _notes(fidelity_note(split), rough_table_note(metrics))}


def _screen_block(units, residual_load: pd.Series, *, weights: pd.Series,
                  voll: float, delta_mw: float | None,
                  horizon_hours: float | None = None) -> dict:
    """One fleet at constant capacities over one residual series — the
    12c-pre pipeline, unchanged (``screening_analysis`` before Phase 12d)."""
    split = split_fleet(units)
    H = len(residual_load)
    res = residual_load
    if split.deterministic:
        res = residual_load - pd.Series(
            deterministic_output(split.deterministic, H),
            index=residual_load.index)
    # The hourly sum of many profiled plants (``_HourlySum``) reads a table on a grid.
    dist = build_copt(list(split.table), delta_mw=delta_mw, on_a_grid=too_many_states(split.mixed))
    metrics = hourly_adequacy(dist, res, weights=weights, mixed=split.mixed)
    off = grid_error_mw(split.table, dist)
    if off > 0.0:
        ends = [hourly_adequacy(dist, res + by, weights=weights, mixed=split.mixed) for by in (-off, off)]
        metrics["rough_table"] = {"step_mw": dist.delta_mw, **{k: [e[k] for e in ends] for k in ("lole_hours", "eue_mwh")}}
    rows = attribute_criticality(list(split.table), dist, res, weights=weights,
                                 voll=voll, mixed=split.mixed,
                                 deterministic=split.deterministic,
                                 horizon_hours=horizon_hours)
    return {"metrics": metrics, "rows": rows, "split": split, "dist": dist,
            "residual": res,
            "fidelity_note": _notes(fidelity_note(split), rough_table_note(metrics))}
