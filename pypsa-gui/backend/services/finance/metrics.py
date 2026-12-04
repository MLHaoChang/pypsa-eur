"""
Returns arithmetic (IC P4 plan C9). WP4.1 lands the core — `npv` and `irr`;
WP4.5 adds the rest (payback, DSCR / LLCR / PLCR, LCOE, solve-for-PPA).

Conventions (SAM, verified): end-of-year discounting with index 0 (the
financial-close year) undiscounted.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import brentq


def powers(base, exponents) -> np.ndarray:
    """`base ** exponents` for whole, non-negative exponents, built by repeated
    IEEE multiplication so the bits are the same on every CPU (numpy's array `**`
    takes a SIMD routine on AVX-512 hosts and libm elsewhere, and the two differ
    in the last bits: .scratch/finance-engine/03). `base` is a scalar or 1-D;
    `exponents` is 1-D, in any order (gaps and repeats allowed). The result has
    shape `base.shape + exponents.shape`. A fractional or negative exponent is
    refused, never rounded."""
    e = np.asarray(exponents)
    if e.ndim != 1:
        raise ValueError("powers: exponents must be 1-D")
    if e.dtype.kind not in "iu":
        raise TypeError(f"powers: exponents must be whole numbers, got dtype {e.dtype}")
    if e.size and int(e.min()) < 0:
        raise ValueError("powers: exponents must be non-negative")
    b = np.asarray(base, dtype=float)
    if b.ndim > 1:
        raise ValueError("powers: base must be a scalar or 1-D")
    top = int(e.max()) if e.size else 0
    table = np.repeat(b[..., None], top + 1, axis=-1)
    table[..., 0] = 1.0
    np.multiply.accumulate(table, axis=-1, out=table)
    return table[..., e]


def _discounted_sum(c: np.ndarray, base) -> np.ndarray | float:
    """Σ c[t] / base**t, summed strictly in year order, for a scalar base or one
    row per base. `npv` and the IRR scan share it so the scan's value at a grid
    rate is exactly `npv` there: brentq re-evaluates the bracket ends with
    `npv` and refuses a bracket whose signs differ from the scan's (a root on
    a grid point, NPV ±1e-11, did when the two summed in different orders)."""
    if c.shape[-1] == 0:
        return np.zeros(np.shape(base))  # no cash: an NPV of 0, as np.sum gave
    return np.cumsum(c / powers(base, np.arange(c.shape[-1])), axis=-1)[..., -1]


def npv(rate: float | None, cash) -> float | None:
    """NPV at `rate`, end-of-year discounting, index 0 undiscounted (SAM). None
    for an unknown rate, a rate ≤ −100 % or unknown cash."""
    if rate is None or rate <= -1.0:
        return None
    c = np.asarray(cash, dtype=float)
    if np.isnan(c).any():
        return None
    return float(_discounted_sum(c, 1.0 + rate))


def _sign_changes(c: np.ndarray) -> int:
    s = np.sign(c[np.abs(c) > 1e-12])
    return int(np.sum(s[1:] != s[:-1])) if len(s) > 1 else 0


_GRID = np.concatenate([np.linspace(-0.99, -0.1, 90), np.linspace(-0.1, 1.0, 1101),
                        np.linspace(1.0, 10.0, 901)[1:]])


def irr(cash) -> tuple[float | None, list[str]]:
    """The IRR of a cash series (plan C9): NPV scanned over r ∈ [−0.99, 10]
    (vectorised), each sign change refined by `brentq`, the root closest to 0
    returned (the conventional IRR). Flags: `irr_not_established:no_sign_change`
    when the cash never changes sign (an all-zero series included — never a
    0 IRR, WP4.1 review #1); `irr_not_established:no_root_in_scan` when it does
    but no root lies in the scan range; `irr_multiple_sign_changes` when the
    cash changes sign more than once (solved, flagged)."""
    c = np.asarray(cash, dtype=float)
    if np.isnan(c).any():
        return None, ["irr_not_established:unknown_cash"]
    changes = _sign_changes(c)
    if changes == 0:
        return None, ["irr_not_established:no_sign_change"]
    flags = ["irr_multiple_sign_changes"] if changes > 1 else []
    vals = _discounted_sum(c, 1.0 + _GRID)  # each row the same bits as npv(r, c)
    roots = []
    for i in range(len(_GRID) - 1):
        a, b = vals[i], vals[i + 1]
        if a == 0.0:
            roots.append(_GRID[i])
        elif a * b < 0:
            roots.append(brentq(lambda r: npv(r, c), _GRID[i], _GRID[i + 1], xtol=1e-14,
                                rtol=1e-14, maxiter=200))
    if vals[-1] == 0.0:
        roots.append(_GRID[-1])
    if not roots:
        return None, flags + ["irr_not_established:no_root_in_scan"]
    return float(min(roots, key=abs)), flags
