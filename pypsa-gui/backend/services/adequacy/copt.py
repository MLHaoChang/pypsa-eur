"""
Capacity Outage Probability Table — the analytic screening adequacy engine.

Design: spec §§3.1, 3.3, 5.3; plan 2026-08-28-fmea-phase2-copt.md. This is
the classical Billinton–Allan construction with the review's corrections
baked in:

* **Thermal-only, storage-excluded, network-free.** StorageUnits, Stores,
  Links and imports never enter — a SCREENING number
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
  ``2^k`` outage states (``hourly_adequacy``), up to ``K_EXACT`` of them;
  any beyond are netted at expected output and disclosed. Netting at the
  expectation was measured to understate LOLE 3× and a unit's criticality
  14× (LOLP is convex in the shortfall), which is why the mixture is the
  rule and netting the disclosed exception. The series is attached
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
* **Unit sizes** (E4-01): a fleet in whole MW is one table on a 1 MW grid
  (``delta_mw``). Any other fleet is a table of the totals its sizes add up
  to (``SumTable``), exactly. Past ``MAX_SUMS`` totals the sizes are rounded
  to one step, down in one table and up in another, and every figure is a
  range between the two (``FleetTables``). A caller that names a
  ``delta_mw`` still gets the grid with each size apportioned to its two
  nearest points: the mean is exact, the shortfall is not.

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
from functools import cached_property

import numpy as np
import pandas as pd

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


#: Exact per-hour mixture for up to this many profiled units (``2^K`` states
#: per hour, vectorised over H); beyond it the smallest-mean units are netted
#: at expected output and the payload says which (plan 12c-pre v2 §1.2).
K_EXACT = 8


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


class CapacityDistribution:
    """P[available capacity = k·Δ] as a dense array over k = 0..K."""

    def __init__(self, probs: np.ndarray, delta_mw: float):
        self.probs = probs
        self.delta_mw = float(delta_mw)
        # Survival S[k] = P[available ≥ k·Δ]; S[0] = 1.
        self._surv = np.concatenate(
            [np.cumsum(probs[::-1])[::-1], [0.0]])
        # Prefix tables for the vectorised expected shortfall:
        #   ES(x) = Σ_{k<j} p_k·(x − kΔ) = x·F[j] − Δ·G[j],  j = #states below x
        # with F[j] = Σ_{k<j} p_k and G[j] = Σ_{k<j} k·p_k (F[0] = G[0] = 0).
        p = np.asarray(probs, dtype=np.float64)
        self._F = np.concatenate([[0.0], np.cumsum(p)])
        self._G = np.concatenate([[0.0], np.cumsum(p * np.arange(len(p)))])

    @property
    def total_probability(self) -> float:
        return float(self.probs.sum())

    def probability_of(self, capacity_mw: float) -> float:
        k = int(round(capacity_mw / self.delta_mw))
        if k < 0 or k >= len(self.probs):
            return 0.0
        return float(self.probs[k])

    def mean(self) -> float:
        return float((self.probs * np.arange(len(self.probs))).sum() * self.delta_mw)

    def survival(self, x_mw: float) -> float:
        """P[available ≥ x]. x ≤ 0 → 1."""
        if x_mw <= 0:
            return 1.0
        k = int(math.ceil(x_mw / self.delta_mw - 1e-12))
        if k >= len(self._surv):
            return 0.0
        return float(self._surv[k])

    def expected_shortfall(self, load_mw: float) -> float:
        """E[max(load − available, 0)] in MWh per hour of exposure.
        = Σ_{k·Δ < load} p_k · (load − k·Δ)."""
        if load_mw <= 0:
            return 0.0
        k_max = int(math.ceil(load_mw / self.delta_mw - 1e-12))
        ks = np.arange(min(k_max, len(self.probs)))
        return float((self.probs[ks] * (load_mw - ks * self.delta_mw)).sum())

    # ── vectorised twins (Phase 12c-pre, plan v2.1 C4) ─────────────────
    # The same grid rule as the scalar methods — ``ceil(x/Δ − 1e-12)``,
    # ``x ≤ 0 → S = 1 / ES = 0``, beyond the table → ``S = 0`` — over an
    # ``(H,)`` array. Pinned equal to the scalar pair to 1e-12 on grid
    # points, negatives and beyond-table loads (test A12).

    def _grid_index(self, x: np.ndarray) -> np.ndarray:
        k = np.ceil(x / self.delta_mw - 1e-12)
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
        es = x * self._F[j] - self.delta_mw * self._G[j]
        return np.where(x <= 0.0, 0.0, es)


def _unit_states(capacity_mw: float, q: float, delta_mw: float) -> list[tuple[int, float]]:
    """Two-state unit → [(state_index, prob)], the up-state apportioned
    between the adjacent grid points so the mean is exact."""
    lo = int(math.floor(capacity_mw / delta_mw))
    frac = capacity_mw / delta_mw - lo
    p_up = 1.0 - q
    states = [(0, q)]
    if frac < 1e-12:
        states.append((lo, p_up))
    else:
        states.append((lo, p_up * (1.0 - frac)))
        states.append((lo + 1, p_up * frac))
    return states


def build_copt(units: list[CoptUnit], delta_mw: float = 1.0) -> CapacityDistribution:
    """Convolve two-state units into the table. A unit carrying a profile is
    REFUSED rather than convolved at its nameplate: that silent flattening
    was the Phase 12a defect, and ``split_fleet`` is the one way in."""
    _refuse_table_units(units)
    total_k = 1 + sum(int(math.ceil(u.capacity_mw / delta_mw)) + 1 for u in units)
    probs = np.zeros(max(total_k, 1))
    probs[0] = 1.0
    size = 1
    for u in units:
        nxt = np.zeros_like(probs)
        for k, p in _unit_states(u.capacity_mw, u.q, delta_mw):
            if p <= 0:
                continue
            nxt[k:k + size] += p * probs[:size]
        probs = nxt
        size = min(len(probs), size + int(math.ceil(u.capacity_mw / delta_mw)) + 1)
    return CapacityDistribution(probs[:size], delta_mw)


# ── E4-01: a fleet whose sizes are not whole MW ────────────────────────────

#: A load this close above a sum of capacities (MW) is covered, as in the Monte
#: Carlo (``mc.SHORTFALL_TOL``).
COVERED_TOL_MW = 1e-6
#: Sums of capacities within this of each other (MW) are one: rounding, or sizes
#: that a solve wrote a hair apart. Tighter than the above, as merges add up.
MERGE_TOL_MW = 1e-9
#: The most sums one screening's tables hold together (``FleetTables``): 18 units
#: of different sizes stay exact. At the cap 40 such units over 8,760 h took 2.5 s
#: and 180 MB, 100 units 8 s and 190 MB (``.scratch/engine-check-2026-12-22/repro/e4/table_cap.py``).
MAX_SUMS = 500_000
#: The step of the rounded tables past ``MAX_SUMS``, at least (MW).
ROUNDED_STEP_MW = 1e-3


class SumTable:
    """``P[available = value]`` over the sums of capacity the fleet can reach,
    ascending: no grid, so no unit is split over two points (E4-01).
    ``delta_mw`` is None, or the step the units were rounded to."""

    def __init__(self, values: np.ndarray, probs: np.ndarray, delta_mw=None):
        self.values = values
        self.probs = probs
        self.delta_mw = delta_mw
        self._surv = np.concatenate([np.cumsum(probs[::-1])[::-1], [0.0]])
        self._F = np.concatenate([[0.0], np.cumsum(probs)])
        self._G = np.concatenate([[0.0], np.cumsum(probs * values)])

    def _below(self, x) -> np.ndarray:
        """How many sums leave a load of ``x`` MW short."""
        return np.searchsorted(self.values, np.asarray(x) - COVERED_TOL_MW, "left")

    def mean(self) -> float:
        return float((self.probs * self.values).sum())

    def survival_vec(self, x_mw) -> np.ndarray:
        x = np.asarray(x_mw, dtype=np.float64)
        return np.where(x <= 0.0, 1.0, self._surv[self._below(x)])

    def expected_shortfall_vec(self, load_mw) -> np.ndarray:
        x = np.asarray(load_mw, dtype=np.float64)
        j = self._below(x)
        return np.where(x <= 0.0, 0.0, x * self._F[j] - self._G[j])


class _TooManySums(Exception):
    pass


def _merged(values: np.ndarray, probs: np.ndarray) -> tuple:
    """Ascending ``values`` with those within ``MERGE_TOL_MW`` made one, at
    their mean: no group is wider than that, however close its neighbours."""
    first = np.concatenate([[True], np.diff(values) > MERGE_TOL_MW])
    start = np.flatnonzero(first)
    end = np.concatenate([start[1:], [len(values)]])
    for a, b in zip(*(x[values[end - 1] - values[start] > MERGE_TOL_MW]
                      for x in (start, end))):
        while values[b - 1] - values[a] > MERGE_TOL_MW:
            a += int(np.searchsorted(values[a:b], values[a] + MERGE_TOL_MW, "right"))
            first[a] = True
    start = np.flatnonzero(first)
    if len(start) == len(values):
        return values, probs
    mass = np.add.reduceat(probs, start)
    mean = np.add.reduceat(probs * values, start)
    alone = np.diff(np.concatenate([start, [len(values)]])) == 1
    return np.where(alone | (mass <= 0.0), values[start],
                    np.divide(mean, mass, out=np.zeros_like(mean), where=mass > 0.0)), mass


def _add_unit(table: tuple, u: CoptUnit, max_sums: float) -> tuple:
    """``(values, probs)`` with the two-state unit ``u`` convolved in."""
    values, probs = table
    if u.q <= 0.0:
        return values + u.capacity_mw, probs
    v = np.concatenate([values, values + u.capacity_mw])
    p = np.concatenate([probs * u.q, probs * (1.0 - u.q)])
    order = np.argsort(v, kind="stable")
    out = _merged(v[order], p[order])
    if len(out[0]) > max_sums:
        raise _TooManySums
    return out


def _leave_one_out(units, table, add):
    """``(i, table of every unit but i)``, by halves: n·log n additions."""
    def halves(idx, table):
        if len(idx) == 1:
            yield idx[0], table
            return
        half = len(idx) // 2
        for part, rest in ((idx[:half], idx[half:]), (idx[half:], idx[:half])):
            t = table
            for i in rest:
                t = add(t, units[i])
            yield from halves(part, t)
    if units:
        yield from halves(list(range(len(units))), table)


def _whole_mw(units) -> bool:
    return all(abs(u.capacity_mw - round(u.capacity_mw)) < 1e-12 for u in units)


def _refuse_table_units(units) -> None:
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


class FleetTables:
    """The capacity table of a fleet of two-state units, and the same fleet's
    with one unit never failing (E4-01).

    ``low`` and ``high`` are one table, exact, as long as the fleet reaches at
    most ``max_sums`` sums: a whole-MW fleet keeps the 1 MW table. Past that,
    every unit is rounded down in ``low`` and up in ``high``, to ``step_mw``.
    A shortfall only falls with more capacity, so the true LOLE and EENS lie
    between the two, and ``low`` is the unfavourable one. No probability is
    left out of either."""

    def __init__(self, units, max_sums: int = MAX_SUMS):
        self.units = list(units)
        self.max_sums = int(max_sums)
        self.step_mw = None
        _refuse_table_units(self.units)
        if _whole_mw(self.units):
            self.low = build_copt(self.units, delta_mw=1.0)
            return
        table = _NO_UNITS
        try:
            for u in self.units:
                table = _add_unit(table, u, self.max_sums)
            self.low = SumTable(*table)
        except _TooManySums:
            total = math.fsum(u.capacity_mw for u in self.units)
            points = max(self.max_sums - len(self.units) - 1, 1)
            self.step_mw = max(ROUNDED_STEP_MW, total / points)
            self.low = self._rounded(0)

    @property
    def exact(self) -> bool:
        return self.step_mw is None

    @cached_property
    def high(self):
        return self.low if self.exact else self._rounded(1)

    def _steps(self, u: CoptUnit, up: int) -> int:
        k = u.capacity_mw / self.step_mw
        return math.ceil(k - 1e-9) if up else math.floor(k + 1e-9)

    def _add_steps(self, up: int):
        def add(probs, u):
            k = self._steps(u, up)
            out = np.zeros(len(probs) + k)
            out[k:] = (1.0 - u.q) * probs
            out[:len(probs)] += u.q * probs
            return out
        return add

    def _on_steps(self, probs, up: int, shift: int = 0) -> SumTable:
        # The rounding's own slack (1e-9 of a step) stays on its table's side.
        slack = len(self.units) * 1e-9 * self.step_mw * (1 if up else -1)
        values = (np.arange(len(probs)) + shift) * self.step_mw + slack
        return SumTable(values, probs, self.step_mw)

    def _rounded(self, up: int) -> SumTable:
        add = self._add_steps(up)
        probs = np.ones(1)
        for u in self.units:
            probs = add(probs, u)
        return self._on_steps(probs, up)

    def never_failing(self):
        """``(i, low, high)`` per unit: the fleet with unit ``i`` always up."""
        if self.exact:
            def add(t, u):
                # A smaller fleet reaches no more sums (but for merges).
                return _add_unit(t, u, math.inf)
            for i, (v, p) in _leave_one_out(self.units, _NO_UNITS, add):
                t = SumTable(v + self.units[i].capacity_mw, p)
                yield i, t, t
            return
        pairs = (_leave_one_out(self.units, np.ones(1), self._add_steps(up))
                 for up in (0, 1))
        for (i, low), (_i, high) in zip(*pairs):
            u = self.units[i]
            yield (i, self._on_steps(low, 0, self._steps(u, 0)),
                   self._on_steps(high, 1, self._steps(u, 1)))


_NO_UNITS = (np.zeros(1), np.ones(1))


class _Cells:
    """The mixture's cells sorted by load, so that the expected shortfall of
    any ``SumTable`` against them is one sum over its values (E4-01):
    ``Σ_k p_k · Σ_{x > v_k} w·(x − v_k)``."""

    def __init__(self, residual, mixed, weights, *, fixed_up=frozenset()):
        r = np.asarray(residual, dtype=np.float64)
        w = np.asarray(weights, dtype=np.float64)
        xs, ws = [], []
        for prob, x in _mixture_states(r, tuple(mixed), fixed_up):
            keep = (x > 0.0) & (w != 0.0)
            xs.append(x[keep])
            ws.append(w[keep] * prob)
        x = np.concatenate(xs) if xs else np.zeros(0)
        order = np.argsort(x)
        self.x = x[order]
        w = np.concatenate(ws)[order] if ws else np.zeros(0)
        self.w = np.concatenate([np.cumsum(w[::-1])[::-1], [0.0]])
        self.wx = np.concatenate([np.cumsum((w * self.x)[::-1])[::-1], [0.0]])

    def eue(self, table: SumTable) -> float:
        j = np.searchsorted(self.x, table.values + COVERED_TOL_MW, "right")
        return float((table.probs * (self.wx[j] - table.values * self.w[j])).sum())


def _mixture_states(r, mixed, fixed_up):
    """``(probability, load left for the table)`` per state of ``mixed``."""
    if not mixed:
        yield 1.0, r
        return
    avail = [_availability_mw(u, r.shape[0]) for u in mixed]
    free = [i for i in range(len(mixed)) if i not in fixed_up]
    for bits in itertools.product((0, 1), repeat=len(free)):
        up = dict(zip(free, bits))
        prob = math.prod((1.0 - mixed[i].q) if b else mixed[i].q for i, b in up.items())
        if prob > 0.0:
            yield prob, r - sum((avail[i] for i in range(len(mixed)) if up.get(i, 1)),
                                start=np.zeros_like(r))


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
    avail = np.stack([_availability_mw(u, H) for u in mixed])   # (k, H)
    qs = np.array([float(u.q) for u in mixed], dtype=np.float64)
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
    for bits in itertools.product((0, 1), repeat=len(free)):
        s = np.ones(len(mixed), dtype=np.float64)
        prob = 1.0
        for i, b in zip(free, bits):
            s[i] = float(b)
            prob *= (1.0 - qs[i]) if b else qs[i]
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
    from services.adequacy.metrics import electrical_columns

    buses = getattr(n, "buses", None)
    if buses is None:
        return []
    elec_buses = set(electrical_columns(n, list(buses.index)))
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
    from services.adequacy.metrics import electrical_columns

    buses = getattr(n, "buses", None)
    if buses is None:
        return []
    elec_buses = set(electrical_columns(n, list(buses.index)))
    return [(str(g), cap, row) for g, cap, _series, row in _membership_walk(n, elec_buses)
            if row["source"] != "missing"]


@dataclass(frozen=True)
class FleetSplit:
    """How ``split_fleet`` partitions a fleet for the COPT surface."""
    table: tuple          # two-state units, convolved into the table
    mixed: tuple          # profiled units mixed exactly per hour (≤ K_EXACT)
    netted: tuple         # profiled units beyond the cap, netted at expectation
    # Phase 12h: profiled units whose outage rate is ZERO — their
    # availability series is declared to already include outages
    # (``p_max_pu_includes_outages``), so there is no random state to mix.
    # ``_screen_block`` nets them at their FULL ``a_{i,h}``, which is exact
    # (one state), and they never count against ``k_exact``. Defaulted so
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


def split_fleet(units, *, k_exact: int = K_EXACT) -> FleetSplit:
    """
    Partition: units without a profile go into the table; profiled units are
    mixed exactly, largest ``mean(a_{i,h})`` first, up to ``k_exact`` of
    them; the remainder are netted at expected output. The order among the
    profiled units is stable (mean descending, then name) so which units
    are netted is a property of the data, not of frame order.

    Phase 12h: a profiled unit whose rate is zero carries no random state,
    so it goes to ``deterministic`` instead — netted at full availability by
    ``_screen_block``, exactly, and never burning a ``k_exact`` slot that a
    unit with real outages needs. (Measured on nine units at load 300:
    leaving one in the mixture displaces a real unit into the netted
    approximation, 96.828 h against the exact 98.379 h.)
    """
    table = tuple(u for u in units if u.profile is None)
    profiled = [u for u in units if u.profile is not None]
    deterministic = tuple(u for u in profiled if rate_is_zero(u))
    profiled = [u for u in profiled if not rate_is_zero(u)]
    profiled.sort(key=lambda u: (
        -float(np.nanmean(np.asarray(u.profile, dtype=np.float64))) * float(u.capacity_mw),
        u.name))
    k = max(int(k_exact), 0)
    return FleetSplit(table=table, mixed=tuple(profiled[:k]),
                      netted=tuple(profiled[k:]),
                      deterministic=deterministic)


def netted_expectation(netted, H: int) -> np.ndarray:  # noqa: N803
    """``Σ_j (1 − q_j)·a_{j,h}`` over the netted units — what is subtracted
    from the residual for the units beyond the exact cap. Zero when none."""
    out = np.zeros(int(H), dtype=np.float64)
    for u in netted:
        out += (1.0 - float(u.q)) * _availability_mw(u, H)
    return out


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


def fleet_and_residual(n, *, keep_zero_capacity: bool = False, cfg=None,
                       demand_scaled_in_place: bool = False,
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
    """
    from services.adequacy.metrics import electrical_columns

    gens = n.generators
    buses = n.buses
    loads = n.loads
    snapshots = n.snapshots
    w = fleet_weights(n)

    elec_buses = set(electrical_columns(n, list(buses.index)))

    p_max_pu_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)

    units: list[CoptUnit] = []
    must_take = pd.Series(0.0, index=snapshots)
    unusable: list[str] = []
    refused: list[str] = []
    for g, cap, series, row in _membership_walk(
            n, elec_buses, keep_zero_capacity=keep_zero_capacity):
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
            units.append(CoptUnit(
                name=str(g),
                capacity_mw=cap if cf is None else cap * cf,
                q=float(row["rate"]),
                basis=str(row["basis"]), mttr_hours=float(row["mttr_hours"]),
                source=str(row["source"]),
                library_citation=cite,
                profile=_occurrence_profile(p_max_pu_t, g, snapshots),
                capacity_series=(series if cf is None or series is None
                                 else series * cf),
                folded_constant=cf,
                outages_in_availability=bool(row.get("outages_in_availability", False)),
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
            must_take = must_take.add(avail, fill_value=0.0)

    refuse_bases(refused, "generator(s)")
    if unusable:
        raise OutageRateError(
            "outage rate outside [0, 1) on "
            f"{len(unusable)} generator(s): {', '.join(unusable[:10])}"
            f"{' …' if len(unusable) > 10 else ''}. An outage rate is a "
            "probability-like unavailability; fix the value (or clear it so "
            "the per-carrier default applies) before running an adequacy "
            "engine on this network.")
    demand = pd.Series(0.0, index=snapshots)
    if loads is not None and not loads.empty and "bus" in loads.columns:
        from services.adequacy.demand import demand_frame_for
        p_set_t = demand_frame_for(
            n, cfg, demand_scaled_in_place=demand_scaled_in_place)
        for l in loads.index:
            if str(loads.at[l, "bus"]) not in elec_buses:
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
    states = _unit_states(capacity_mw, 0.0, dist.delta_mw)
    size = len(dist.probs) + max(k for k, _ in states) + 1
    out = np.zeros(size)
    for k, p in states:
        if p > 0:
            out[k:k + len(dist.probs)] += p * dist.probs
    return CapacityDistribution(out, dist.delta_mw)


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


NETTED_ROW_NOTE = (
    "beyond the exact-mixture cap: netted at expected output, so this row "
    "understates the unit's outages (netting was measured to understate a "
    "profiled unit's criticality up to 14x)")


#: On a row whose order the table does not settle: against one row, or several.
ORDER_ROW_NOTES = (
    "Nearly equal to another row: the order of the two is not certain.",
    "Nearly equal to other rows: their order is not certain.",
)


def note_uncertain_order(rows) -> None:
    """``order_note`` on every row whose ``delta_eue_range_mwh`` overlaps
    another row's, and on no other."""
    spans = [r.get("delta_eue_range_mwh") for r in rows]
    for i, (row, a) in enumerate(zip(rows, spans)):
        near = sum(
            a is not None and b is not None and i != j and a[0] < b[1] and b[0] < a[1]
            for j, b in enumerate(spans))
        row.pop("order_note", None)
        if near:
            row["order_note"] = ORDER_ROW_NOTES[near > 1]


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


def _eue_cells(residual, mixed, weights, delta_mw, *, fixed_up=frozenset()):
    """``(A, B)``: the ``2^k`` mixture's cells binned onto the table grid.

    ``expected_shortfall_vec`` is a pure grid lookup,
    ``ES_d(x) = x·F_d[j] − Δ·G_d[j]`` with
    ``j = clip(ceil(x/Δ − 1e-12), 0, n_d)`` — and the ``x`` values depend only
    on the residual and the mixed units, NOT on the distribution. So the cells
    can be binned ONCE and every counterfactual becomes a dot product over the
    grid (``_eue_binned``), instead of ``2^k`` passes over ``H`` per unit.

        A[j] = Σ_{cells at j, x>0} P[s]·w_h·x     B[j] = Σ P[s]·w_h

    Exact, not an approximation: same grid rule, same ``x ≤ 0`` behaviour
    (``F[0] = G[0] = 0``, so a non-positive ``x`` lands on ``j = 0`` and
    contributes nothing either way). Cells beyond a shorter table are folded
    into its last index by ``_eue_binned``, exactly as ``clip`` does.
    """
    r = np.asarray(residual, dtype=np.float64)
    H = r.shape[0]
    w = np.asarray(weights, dtype=np.float64)
    mixed = tuple(mixed)
    if mixed:
        avail = np.stack([_availability_mw(u, H) for u in mixed])
        qs = np.array([float(u.q) for u in mixed], dtype=np.float64)
    else:
        avail = np.zeros((0, H))
        qs = np.zeros(0)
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
    n_max = int(np.ceil(
        max(x_max, float(r.max(initial=0.0)), 0.0) / delta_mw)) + 2
    A = np.zeros(n_max + 1, dtype=np.float64)
    B = np.zeros(n_max + 1, dtype=np.float64)
    for bits in itertools.product((0, 1), repeat=len(free)):
        s = np.ones(len(mixed), dtype=np.float64)
        prob = 1.0
        for i, b in zip(free, bits):
            s[i] = float(b)
            prob *= (1.0 - qs[i]) if b else qs[i]
        if prob <= 0.0:
            continue
        x = r - (s[:, None] * avail).sum(axis=0) if len(mixed) else r
        pos = x > 0.0
        if not pos.any():
            continue
        xv = x[pos]
        wv = w[pos] * prob
        j = np.clip(np.ceil(xv / delta_mw - 1e-12), 0, n_max).astype(np.int64)
        np.add.at(A, j, wv * xv)
        np.add.at(B, j, wv)
    return A, B


def _eue_binned(dist: CapacityDistribution, cells) -> float:
    """``Σ_j (A[j]·F[j] − Δ·B[j]·G[j])`` — one counterfactual, as a dot product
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
                 - dist.delta_mw * (Bc * dist._G[:n + 1]).sum())


def attribute_criticality(units: list[CoptUnit], dist: CapacityDistribution,
                          residual_load: pd.Series, *, weights: pd.Series,
                          voll: float, mixed=(), netted=(),
                          deterministic=(),
                          horizon_hours: float | None = None,
                          tables: FleetTables | None = None) -> list[dict]:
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
    them); ``mixed`` are the profiled units mixed per hour and ``netted``
    those beyond the cap, exactly as ``split_fleet`` returned them and as
    ``hourly_adequacy`` saw them. A table unit's counterfactual is the
    deconvolve-and-shift table under the SAME mixture; a mixed unit's is the
    mixture with its state fixed UP (``ΔEUE_i = EUE(mixture) −
    EUE(s_i ≡ 1)``); a netted unit's is the residual with its full
    ``a_{j,h}`` netted instead of ``(1−q_j)·a_{j,h}`` — and its row carries
    ``note`` saying the netting understates it.

    Phase 12h: ``deterministic`` are the rate-zero profiled units, already
    netted at full availability in the residual. Their counterfactual IS the
    base case, so ΔEUE is zero BY CONSTRUCTION — the row exists only so the
    unit is not silently absent from the FMECA worksheet, and it says so in
    its ``note``.

    E4-01: ``tables`` is the fleet's ``FleetTables`` when it is not on the
    1 MW grid (``dist`` is then its unfavourable table). Past its cap a ΔEUE is
    a difference of two bounded figures, so its row takes the worst pairing —
    the highest EUE as is, the lowest with the unit always up — and carries
    ``delta_eue_range_mwh``; a row whose range overlaps another row's says
    that their order is not certain.
    """
    mixed = tuple(mixed)
    netted = tuple(netted)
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
    sums = tables is not None and isinstance(dist, SumTable)
    binned = not sums and len(mixed) >= BIN_MIN_MIXED
    cells = _eue_cells(r, mixed, w, dist.delta_mw) if binned else None

    base_eue = _eue_binned(dist, cells) if binned else _eue(dist, r)
    rows: list[dict] = []
    todo: list[tuple[CoptUnit, float, str | None]] = []
    least: dict[str, float] = {}  # past the cap: the smallest ΔEUE per unit
    if sums:
        exact = tables.exact
        high = tables.high
        base = _Cells(r, mixed, w)
        base_eue = base.eue(dist)
        base_low = base.eue(high)

        def _bounded(u, cell, low_t, high_t, note):
            if float(u.q) <= 0.0 or float(u.capacity_mw) <= 0.0:
                # Always up, or nothing to lose: no outage to price, however
                # the sizes were rounded.
                todo.append((u, base_eue, note))
                least[u.name] = 0.0
                return
            worst = cell.eue(high_t)
            todo.append((u, worst, note))
            if not exact:
                least[u.name] = max(base_low - cell.eue(low_t), 0.0)

        for i, low_t, high_t in tables.never_failing():
            u = units[i]
            _bounded(u, base, low_t, high_t,
                     deterministic_row_note(u) if rate_is_zero(u) else None)
        for i, u in enumerate(mixed):
            _bounded(u, _Cells(r, mixed, w, fixed_up=frozenset({i})),
                     dist, high, None)
        for u in netted:
            _bounded(u, _Cells(r - float(u.q) * _availability_mw(u, r.shape[0]),
                               mixed, w), dist, high, NETTED_ROW_NOTE)
    for u in () if sums else units:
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
        without = build_copt([v for v in units if v.name != u.name],
                             delta_mw=dist.delta_mw)
        perfect = _shift_deterministic(without, u.capacity_mw)
        # A table unit at q = 0 has no outages to price either — say why
        # (M5: the flagged static-fold case carried no note).
        note = deterministic_row_note(u) if rate_is_zero(u) else None
        todo.append((u, _eue_binned(perfect, cells) if binned
                     else _eue(perfect, r), note))
    for i, u in () if sums else enumerate(mixed):
        # A mixed unit's counterfactual FIXES its state up, which changes the
        # cells — so it needs its own binning pass (k of them, not n).
        if binned:
            todo.append((u, _eue_binned(dist, _eue_cells(
                r, mixed, w, dist.delta_mw, fixed_up=frozenset({i}))), None))
        else:
            todo.append((u, _eue(dist, r, fixed_up=frozenset({i})), None))
    for u in () if sums else netted:
        # Base residual already nets (1−q)·a; perfect availability nets a.
        #
        # These keep the DIRECT path even on a binned call: the counterfactual
        # shifts the residual itself, so it changes every cell and would need
        # its own `_eue_cells` pass — no cheaper than the mixture pass it would
        # replace. That makes a netted row's ΔEUE asymmetric, `base_binned −
        # perfect_direct`, which is sound only because the binning is exact
        # rather than an approximation (F2; measured worst rel 6.2e-13). If
        # binning ever became approximate, this subtraction would carry the
        # approximation error with nothing to cancel it, and these rows would
        # have to move to a binned counterfactual too (shipped-code review,
        # finding 8; pinned by F2i).
        todo.append((u, _eue(dist, r - float(u.q) * _availability_mw(u, r.shape[0])),
                     NETTED_ROW_NOTE))
    for u in deterministic:
        # No outages to price: the residual already nets this unit at its
        # full ``a_{i,h}``, so "perfectly available" is the fleet as-is.
        todo.append((u, base_eue, deterministic_row_note(u)))
    for u, eue_perfect, note in todo:
        delta_eue = max(base_eue - eue_perfect, 0.0)
        crit_eur = delta_eue * max(float(voll), 0.0) * scale
        occ = (8760.0 * u.q / u.mttr_hours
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
        if u.name in least:
            row["delta_eue_range_mwh"] = [least[u.name], delta_eue]
        rows.append(row)
    # Phase 12e: the name breaks EXACT ties, so a payload built twice orders
    # identically. It does not make near-ties deterministic — two distinct
    # units whose ΔEUE differ by less than the binning error can still swap,
    # and after the deconvolve deletion two identical units may differ at
    # ~1e-12 (each rebuild convolves a different subset in a different order)
    # and are then not tied at all.
    rows.sort(key=lambda r: (-r["delta_eue_mwh"], r["name"]))
    note_uncertain_order(rows)
    return rows


def fidelity_note(split: FleetSplit, *, k_exact: int = K_EXACT) -> str | None:
    """The one sentence the ``/copt`` payload says about profiled units;
    None when the fleet has none."""
    if not split.mixed and not split.netted:
        return None
    names = ", ".join(u.name for u in split.mixed)
    text = (f"{len(split.mixed)} unit(s) carry both an availability series "
            f"and outage data ({names}): outages are sampled on the series "
            "and the COPT mixes them exactly per hour over their outage "
            "states.")
    if split.netted:
        more = ", ".join(u.name for u in split.netted)
        text += (f" {len(split.netted)} more beyond the exact cap of "
                 f"{k_exact} ({more}) are netted at expected output; their "
                 "criticality rows understate their outages.")
    return text


def screening_analysis(units, residual_load: pd.Series, *, weights: pd.Series,
                       voll: float, delta_mw: float | None = None,
                       k_exact: int = K_EXACT,
                       max_sums: int = MAX_SUMS) -> dict:
    """
    The whole COPT surface for one fleet, in one call: split, net the
    remainder, build the table over the two-state units, mix the profiled
    ones per hour, attribute. Returns ``metrics``, ``rows``, ``split``,
    ``dist``, ``residual`` (as evaluated) and ``fidelity_note``.

    **Phase 12d.** When any unit carries a ``capacity_series`` the fleet is
    evaluated PER PERIOD BLOCK: within a block every unit's capacity is one
    constant ``c_{i,P}`` (asserted), so the block's fleet is the units with
    ``c_{i,P} > 0`` at THAT scalar capacity (profile sliced to the block) and
    the single-block pipeline above runs unchanged on the block's residual
    and weights — EXACT for piecewise-constant capacity, where folding the
    series into ``profile`` would have pushed every asset with a build year
    into the ``2^k`` mixture and the netted approximation beyond ``K_EXACT``.
    Merge: ``lole``/``eue`` summed, ``lolp_max`` the max, ``by_period`` the
    union, criticality rows merged BY NAME (``ΔEUE`` and the € summed,
    severity recomputed, a ``note`` kept if any block set one), the split
    reported once per unit — ``netted`` if netted in any block, else
    ``mixed`` — and ``dist`` / ``residual`` as dicts keyed by block label.
    When no unit carries a series this is the single-block path, byte for
    byte (plan v1 review, finding 8).

    E4-01: without a ``delta_mw`` the table follows from the fleet
    (``FleetTables``), the blocks' tables sharing ``max_sums``. Where that is
    too few, ``metrics`` are the unfavourable ends, ``metrics["range"]`` holds
    both, and ``step_mw`` is the step; it is None on exact tables.
    ``delta_mw`` is the table's grid: 1.0 for a whole-MW fleet, the step, or
    None without one.
    """
    units = list(units)
    if not any(getattr(u, "capacity_series", None) is not None for u in units):
        return _screen_block(units, residual_load, weights=weights, voll=voll,
                             delta_mw=delta_mw, k_exact=k_exact,
                             max_sums=max_sums)

    from services.adequacy.activity import block_capacity, period_blocks

    blocks = period_blocks(residual_load.index)
    w_full = weights.reindex(residual_load.index).fillna(0.0)
    # LC-30: every block annualises over the WHOLE horizon, so the by-name
    # merge below sums to ΣΔEUE_b · VoLL / nyears, not one year per block.
    horizon_hours = float(w_full.sum())
    per: dict = {}
    for label, start, end in blocks:
        block_units: list[CoptUnit] = []
        for u in units:
            cap = block_capacity(u.capacity_mw, u.capacity_series, start, end)
            if cap <= 0.0:
                continue
            prof = None if u.profile is None else np.asarray(
                u.profile, dtype=np.float64)[start:end]
            block_units.append(replace(u, capacity_mw=cap, profile=prof,
                                       capacity_series=None))
        per[label] = _screen_block(
            block_units, residual_load.iloc[start:end],
            weights=w_full.iloc[start:end], voll=voll, delta_mw=delta_mw,
            k_exact=k_exact, horizon_hours=horizon_hours,
            max_sums=max_sums // max(len(blocks), 1))

    lole = sum(a["metrics"]["lole_hours"] for a in per.values())
    eue = sum(a["metrics"]["eue_mwh"] for a in per.values())
    lolp_max = max((a["metrics"]["lolp_max"] for a in per.values()), default=0.0)
    by_period: dict = {}
    for a in per.values():
        by_period.update(a["metrics"]["by_period"])
    metrics = {"lole_hours": float(lole), "eue_mwh": float(eue),
               "lolp_max": float(lolp_max), "by_period": by_period}
    step_mw = max((a["step_mw"] for a in per.values() if a["step_mw"]), default=None)
    if step_mw:
        ends = [range_of(a["metrics"])
                for a in per.values()]
        metrics["range"] = {
            key: [float(join(e[key][i] for e in ends)) for i in (0, 1)]
            for key, join in (("lole_hours", sum), ("eue_mwh", sum), ("lolp_max", max))}

    merged: dict[str, dict] = {}
    for a in per.values():
        for r in a["rows"]:
            if step_mw:
                r.setdefault("delta_eue_range_mwh", [r["delta_eue_mwh"]] * 2)
            m = merged.get(r["name"])
            if m is None:
                merged[r["name"]] = {**r, "failure_mode": dict(r["failure_mode"])}
                continue
            m["delta_eue_mwh"] += r["delta_eue_mwh"]
            m["criticality_eur_per_year"] += r["criticality_eur_per_year"]
            if "note" in r and "note" not in m:
                m["note"] = r["note"]
            if step_mw:
                m["delta_eue_range_mwh"] = [
                    x + y for x, y in zip(m["delta_eue_range_mwh"],
                                          r["delta_eue_range_mwh"])]
    for m in merged.values():
        reprice(m, voll=voll)
    rows = sorted(merged.values(), key=lambda r: (-r["delta_eue_mwh"], r["name"]))
    note_uncertain_order(rows)

    # The merged split describes the fleet that was actually EVALUATED: a
    # unit with zero capacity in every block entered no table and gets no
    # criticality row, so reporting it in `split.table` would describe a
    # fleet the numbers do not come from (shipped-code review, finding 7).
    # A unit netted in ANY block is reported netted — that is the disclosure
    # the fidelity note exists to make.
    # Phase 12h: `deterministic` is rebuilt here as ONE FIELD alongside the
    # other three — not as a merge-only extra — because a field the merge
    # alone sets is empty on every single-block network, which is the
    # ordinary case (plan v6 §H2b; v4 review). The bucket is disjoint from
    # the other three by construction: `q` and `profile is None` are unit
    # properties that `replace` carries into every block unchanged.
    netted_names = {u.name for a in per.values() for u in a["split"].netted}
    det_names = {u.name for a in per.values() for u in a["split"].deterministic}
    mixed_names = {u.name for a in per.values() for u in a["split"].mixed} - netted_names
    table_names = {u.name for a in per.values() for u in a["split"].table} \
        - mixed_names - netted_names
    split = FleetSplit(
        table=tuple(u for u in units if u.name in table_names),
        mixed=tuple(u for u in units if u.name in mixed_names),
        netted=tuple(u for u in units if u.name in netted_names),
        deterministic=tuple(u for u in units if u.name in det_names))
    return {"metrics": metrics, "rows": rows, "split": split,
            "dist": {label: a["dist"] for label, a in per.items()},
            "residual": {label: a["residual"] for label, a in per.items()},
            "step_mw": step_mw,
            "delta_mw": (1.0 if all(a["delta_mw"] == 1.0 for a in per.values())
                         else step_mw),
            "fidelity_note": fidelity_note(split, k_exact=k_exact)}


def reprice(row, *, voll: float) -> None:
    """Severity and the reason for a €0 of ``row``'s failure mode, from the
    row's own criticality and ΔEUE (P29, B3): for a row merged from others."""
    fm = row["failure_mode"]
    crit = row["criticality_eur_per_year"]
    occ = float(fm.get("occurrence_per_year") or 0.0)
    fm["criticality_eur_per_year"] = crit
    fm["severity_eur"] = crit / occ if occ > 0 else 0.0
    fm["zero_reason"] = zero_reason(
        severity_eur=fm["severity_eur"], delta_eue_mwh=row["delta_eue_mwh"],
        occurrence_per_year=occ,
        in_metric_scope=bool(fm.get("in_metric_scope", True)), voll=voll)


def rounding_note(metrics) -> str | None:
    """What a reader without the app is told when the unit sizes were rounded
    (E4-01); None on exact tables. The app writes it from the same fields."""
    if "range" not in metrics:
        return None
    parts = []
    for key, name, unit in (("lole_hours", "LOLE", "h"), ("eue_mwh", "EUE", "MWh")):
        lo, hi = (f"{x:,.1f}" for x in metrics["range"][key])
        if lo != hi:
            parts.append(f"the {name}{' is' if not parts else ''} between {lo} and {hi} {unit}")
    said = (" and ".join(parts) + "; the") if parts else "the"
    end = f"{said} higher figures are shown."
    text = "The unit sizes are rounded for this table, because they add up to too many different totals"
    return f"{text}. {end[0].upper()}{end[1:]}" if parts else f"{text}; {end}"


def with_better_import(worse: dict, better: dict, *, voll: float, scale: float) -> dict:
    """``worse`` with the favourable ends of ``better``: one fleet screened with
    the least and with the most its import can bring (E4-01, a grid whose own
    sizes were rounded). A ΔEUE is a difference, so its ends cross over. ``scale``:
    ``metrics.criticality_scale``'s."""
    a, b = (range_of(x["metrics"])
            for x in (worse, better))
    out = {**worse, "metrics": {
        **worse["metrics"], "range": {k: [b[k][0], a[k][1]] for k in a}}}
    others = {r["name"]: r for r in better["rows"]}
    out["rows"] = rows = []
    for row in worse["rows"]:
        other = others.get(row["name"], {"delta_eue_mwh": 0.0})
        (lo_a, _hi), (_lo, hi_b) = (
            r.get("delta_eue_range_mwh") or [r["delta_eue_mwh"]] * 2 for r in (row, other))
        # EUE with the unit always up: at most this in ``worse``, at least that.
        most, least = a["eue_mwh"][0] - lo_a, b["eue_mwh"][1] - hi_b
        lo, hi = max(b["eue_mwh"][0] - most, 0.0), max(a["eue_mwh"][1] - least, 0.0)
        # A unit of the site is worth less the more the import brings, so 0 at
        # the least import is 0 throughout; a unit that never fails is 0 too.
        if row.get("note") in (DETERMINISTIC_ROW_NOTE, RATE_ZERO_ROW_NOTE) or (
                row["delta_eue_mwh"] == 0.0
                and not row["name"].startswith(("link:", "common_mode:"))):
            lo = hi = 0.0
        rows.append({
            **row, "delta_eue_mwh": hi, "delta_eue_range_mwh": [lo, hi],
            "criticality_eur_per_year": hi * max(float(voll), 0.0) * scale,
            "failure_mode": dict(row["failure_mode"])})
        reprice(rows[-1], voll=voll)
    rows.sort(key=lambda r: (-r["delta_eue_mwh"], r["name"]))
    note_uncertain_order(rows)
    return out


def range_of(metrics) -> dict:
    """The ends of each figure: its range, or twice the figure itself."""
    return metrics.get("range") or {
        k: [metrics[k]] * 2 for k in ("lole_hours", "eue_mwh", "lolp_max")}


def _screen_block(units, residual_load: pd.Series, *, weights: pd.Series,
                  voll: float, delta_mw: float | None, k_exact: int,
                  horizon_hours: float | None = None,
                  max_sums: int = MAX_SUMS) -> dict:
    """One fleet at constant capacities over one residual series — the
    12c-pre pipeline, unchanged (``screening_analysis`` before Phase 12d)."""
    split = split_fleet(units, k_exact=k_exact)
    H = len(residual_load)
    res = residual_load
    if split.netted or split.deterministic:
        res = residual_load - pd.Series(
            netted_expectation(split.netted, H)
            + deterministic_output(split.deterministic, H),
            index=residual_load.index)
    tables = (FleetTables(split.table, max_sums) if delta_mw is None else None)
    dist = (tables.low if tables is not None
            else build_copt(list(split.table), delta_mw=delta_mw))
    metrics = hourly_adequacy(dist, res, weights=weights, mixed=split.mixed)
    if tables is not None and not tables.exact:
        best = hourly_adequacy(tables.high, res, weights=weights, mixed=split.mixed)
        metrics["range"] = {k: [best[k], metrics[k]]
                            for k in ("lole_hours", "eue_mwh", "lolp_max")}
    rows = attribute_criticality(list(split.table), dist, res, weights=weights,
                                 voll=voll, mixed=split.mixed,
                                 netted=split.netted,
                                 deterministic=split.deterministic,
                                 horizon_hours=horizon_hours, tables=tables)
    return {"metrics": metrics, "rows": rows, "split": split, "dist": dist,
            "residual": res,
            "step_mw": tables.step_mw if tables is not None else None,
            "delta_mw": dist.delta_mw,
            "fidelity_note": fidelity_note(split, k_exact=k_exact)}
