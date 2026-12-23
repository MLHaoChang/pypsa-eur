"""
The worst fault level for a harmonic filter, over a whole range of short-circuit
levels (engine checks E6-02 and E6-06).

A filter of impedance Z_f at a bus shares each order's current with the grid
behind it, Z_s = Z_tr + j h U^2 / S (the harmonic screen's grid, in series with
the transformers). With x = 1 / S, k = h U^2 and Z_f + Z_tr = a + j b, everything
a filter is judged on is a sum over orders of terms in one variable:

    share of the grid    |Z_f| / |a + j (b + k x)|              one peak, at x = -b / k
    voltage at the PoC   100 h x share                          one peak, at x = -(a^2 + b^2) / (b k), b < 0
    share of the filter  |Z_tr + j k x| / |a + j (b + k x)|     at most two turning points, a quadratic's roots
    background current   1 / |a + j (b + k x)|                  one peak, at x = -b / k

So the largest value of each term on an interval of x is exact: it lies at an end
or at a turning point inside. A total that never falls when a term rises (a root
sum of squares, a capacitor's duty) is then bounded on the interval by the total
of the terms' largest values. ``worst`` halves the intervals whose bound is above
the largest value found, until none is left: the result is proven, not searched.

Pure numpy; no engine import.
"""

from __future__ import annotations

import dataclasses

import numpy as np

#: The largest value is known to this share of itself, or better.
RTOL = 1e-3
#: Halvings before the range is given up as not judged (2^-40 of it).
MAX_ROUNDS = 40
#: Intervals kept at once; more than this is given up as not judged too.
MAX_INTERVALS = 20000


class Terms:
    """The per-order terms of one filter set (arrays over the orders), each scaled by the caller."""

    def __init__(self, z_f, z_tr, hs, vn_kv: float):
        """``hs``: the orders as the impedances see them (h f / f0); ``z_tr`` the transformers' per order, ohm."""
        self.hs = np.asarray(hs, dtype=float)
        self.z_f = np.asarray(z_f, dtype=complex)
        self.z_tr = np.broadcast_to(np.asarray(z_tr, dtype=complex), self.z_f.shape)
        self.k = self.hs * vn_kv**2
        d = self.z_f + self.z_tr
        self.a, self.b = d.real, d.imag

    def _total(self, x):
        x = np.atleast_1d(np.asarray(x, dtype=float))
        return np.abs(self.a[:, None] + 1j * (self.b[:, None] + self.k[:, None] * x))

    def share(self, x):
        """``|I_grid / I_h|`` per order and x."""
        return np.abs(self.z_f)[:, None] / self._total(x)

    def voltage(self, x):
        """U_h at the PoC in % per MVA of I_h, per order and x."""
        return 100.0 * self.hs[:, None] * np.atleast_1d(x) * self.share(x)

    def filter_share(self, x):
        """``|I_set / I_h|`` per order and x."""
        x = np.atleast_1d(np.asarray(x, dtype=float))
        z_s = self.z_tr[:, None] + 1j * self.k[:, None] * x
        return np.abs(z_s) / self._total(x)

    def admittance(self, x):
        """``1 / |Z_f + Z_s|`` per order and x (1/ohm)."""
        return 1.0 / self._total(x)

    def _turns(self, term: str) -> np.ndarray:
        """The x of the term's turning points, per order (NaN where there is none)."""
        a, b, k = self.a, self.b, self.k
        with np.errstate(divide="ignore", invalid="ignore"):
            if term in ("share", "admittance"):
                return (-b / k)[None, :]
            if term == "voltage":
                return np.where(b < 0, -(a**2 + b**2) / (b * k), np.nan)[None, :]
            r, t = self.z_tr.real, self.z_tr.imag
            qa = b - t
            qb = (b - t) * (b + t) + a**2 - r**2
            qc = (b - t) * b * t + a**2 * t - r**2 * b
            root = np.sqrt(np.maximum(qb**2 - 4 * qa * qc, 0.0))
            # the stable pair of roots; a vanishing qa leaves the linear one in the second
            q = -0.5 * (qb + np.where(qb >= 0, root, -root))
            return np.array([q / qa, qc / q]) / k

    def largest(self, term: str, lo, hi) -> np.ndarray:
        """The term's largest value on each interval ``[lo, hi]`` of x, per order."""
        lo, hi = np.atleast_1d(lo), np.atleast_1d(hi)
        f = getattr(self, term)
        out = np.maximum(f(lo), f(hi))
        for turn in self._turns(term):
            inside = (turn[:, None] > lo) & (turn[:, None] < hi)
            i, j = np.nonzero(inside)
            if len(i):
                at = f(turn[i])[i, np.arange(len(i))]
                out[i, j] = np.maximum(out[i, j], at)
        return out


@dataclasses.dataclass(frozen=True)
class Worst:
    """The largest value found, the level (MVA) it was found at, and the bound no level exceeds."""

    value: float
    sk_mva: float
    upper: float

    def verdict(self, limit: float, tolerance: float = 0.0) -> str:
        if self.value > limit + tolerance:
            return "fail"
        return "pass" if self.upper <= limit + tolerance else "unknown"


def worst(
    total,
    terms,
    sk_min: float,
    sk_max: float,
    limit: float | None = None,
    tolerance: float = 0.0,
    rtol: float = RTOL,
) -> Worst:
    """
    The largest ``total`` of ``terms`` at any fault level from ``sk_min`` to ``sk_max`` (MVA).

    ``terms``: ``[(Terms, name of the term, scale per order)]``. ``total`` takes the scaled arrays (orders by
    points, in that order) and returns one value per point; it must never fall when an entry rises. With a
    ``limit`` the halving goes on until the range is on one side of it, or gives up (``verdict`` "unknown"). ``rtol``: how close the largest value is found.
    """
    if not 0 < sk_min <= sk_max:
        raise ValueError(
            f"the fault levels must be 0 < min <= max, got {sk_min} and {sk_max}"
        )

    def summed(values):
        # an exact resonance without losses is infinite: nothing times it is nothing, and what is left
        # undefined counts as infinite, never as a pass
        with np.errstate(divide="ignore", invalid="ignore"):
            out = []
            for t, name, s in terms:
                s = np.asarray(s, dtype=float)[:, None]
                out.append(np.where(s == 0, 0.0, s * values(t, name)))
            u = total(*out)
        return np.where(np.isnan(u), np.inf, u)

    def at(x):
        return summed(lambda t, name: getattr(t, name)(x))

    def bound(lo, hi):
        return summed(lambda t, name: t.largest(name, lo, hi))

    ends = np.array([1.0 / sk_max, 1.0 / sk_min])
    values = at(ends)
    i = int(np.argmax(values))
    best, best_x, upper = float(values[i]), float(ends[i]), float(np.max(values))
    lo, hi = ends[:1], ends[1:]
    if sk_min == sk_max:
        return Worst(best, sk_max, best)
    for _ in range(MAX_ROUNDS):
        ub = bound(lo, hi)
        open_ = ub > best * (1.0 + rtol)
        if limit is not None and best <= limit + tolerance:
            open_ |= ub > limit + tolerance
        upper = max(upper, float(np.max(ub[~open_], initial=-np.inf)))
        lo, hi, ub = lo[open_], hi[open_], ub[open_]
        if not len(lo):
            break
        mid = 0.5 * (lo + hi)
        values = at(mid)
        i = int(np.argmax(values))
        if values[i] > best:
            best, best_x = float(values[i]), float(mid[i])
        if 2 * len(lo) > MAX_INTERVALS:
            upper = max(upper, float(np.max(ub)))
            break
        lo, hi = np.concatenate([lo, mid]), np.concatenate([mid, hi])
    else:
        upper = max(upper, float(np.max(bound(lo, hi))))
    return Worst(best, 1.0 / best_x, max(upper, best))


def root_sum_square(*parts) -> np.ndarray:
    """``sqrt(sum over orders)`` of one array of terms: a TDD or a THD."""
    (v,) = parts
    return np.sqrt((v**2).sum(axis=0))
