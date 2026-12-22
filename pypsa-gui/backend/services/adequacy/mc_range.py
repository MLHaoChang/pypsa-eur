# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The 95 % range of the Monte Carlo's LOLE and EUE (E4-04).

A normal interval around the draws' mean says 0 to 0 when no draw had a
shortfall, and misses a rare long outage no draw contained. Here ``x`` is a
draw's shortfall and ``z`` the same draw's without any storage. Storage can
only take shortfall away, so ``x <= z`` in every draw, and ``E[z]`` can be
had without the dispatch.

* **Table form** (``table_upper``): the outage table gives ``E[z]``, so
  ``E[x] = E[z] - E[z - x]``, and only the savings ``z - x`` are sampled. What
  no draw shows was not subtracted, so it stays in the figure in full.
* **Split form** (``split_upper``), where no table is valid: up to a limit
  ``c`` the draws themselves, above it far more draws without storage. It
  cannot fall below about ``4.4 * period / draws`` (``split_floor``).

Which one is used depends on ``storeless_table`` alone, never on the figures:
taking the smaller of two would spend the 2.5 % twice.

The ends are Fay and Feuer's (1997) gamma limits. They are proven for
Poisson-weighted counts; for the general values here they are tested, not
proven (``tests/test_adequacy_mc_range.py``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.stats import chi2

__all__ = ["Storeless", "SPLIT_DRAWS", "largest_deficit", "ranges", "gamma_lower", "gamma_upper", "split_floor", "split_upper",
           "storeless_table", "table_mismatch", "table_upper"]

#: Each end of the 95 % range may be wrong this often.
SIDE = 0.025

#: Further draws without storage for the split form: at least this many, and
#: this many for each draw of the run, so more draws do lower its floor.
SPLIT_DRAWS = 100_000
SPLIT_DRAWS_PER_DRAW = 200
#: And this many to choose its limit on, at most this many in one go.
SPLIT_CHOICE = 20_000
SPLIT_BATCH = 2_000
#: Their substreams' keys, far above any batch number the run itself spawns.
_SPLIT_KEY = 2**32 - 101


def _gamma(mean: float, var: float, p: float) -> float:
    """The ``p`` quantile of the gamma variable with ``mean`` and ``var``."""
    if mean <= 0.0 or var <= 0.0:
        return max(mean, 0.0)
    return var / (2.0 * mean) * float(chi2.ppf(p, 2.0 * mean * mean / var))


def gamma_lower(values, alpha: float = SIDE) -> float:
    """Lower end of the mean of non-negative ``values``, on their own spread:
    the same as Fay and Feuer's where few draws have any, and no wider than the
    draws are apart where most do."""
    v = np.asarray(values, dtype=np.float64)
    if v.size < 2:
        return 0.0
    mean = float(v.mean())
    return min(_gamma(mean, float(v.var(ddof=1)) / v.size, alpha), mean)


def gamma_upper(total: float, squares: float, n: int, event: float,
                alpha: float = SIDE) -> float:
    """Upper end of a mean over ``n`` draws from their sum and sum of squares,
    with one more event of ``event`` in one draw."""
    w = event / n
    return _gamma(total / n + w, squares / n**2 + w * w, 1.0 - alpha)


@dataclass(frozen=True)
class Storeless:
    """``E[z]`` from the outage table: per period label the two ends of
    ``(hours, MWh)``, equal on an exact table, and a bound on the standard
    deviation of one draw's ``(hours, MWh)``."""

    ends: dict
    sd: dict


def _persistence(chains, step_h) -> float:
    """The largest correlation a chain's state keeps from one step to the next;
    ``chains``: anything with ``q`` and ``mttr_hours``."""
    from services.adequacy.mc import transition_probs

    steps = [1.0] if step_h is None else np.unique(step_h).tolist()
    keep = 0.0
    for u in chains:
        for h in steps if float(u.q) > 0.0 else ():
            # At least one step, as sampled: no second warning about it.
            t = transition_probs(float(u.q), max(float(u.mttr_hours), h), step_h=h)
            keep = max(keep, abs(1.0 - t.p_fail - t.p_repair))
    return keep


def _spread(w, var, keep: float) -> float:
    """Upper bound on a draw's standard deviation of ``sum(w * v_h)``, ``v_h`` a
    function of the units' states in step ``h`` with variance at most ``var``.

    Independent two-state chains keep a maximal correlation of ``keep ** d``
    over ``d`` steps, that of the slowest unit, so ``|cov(v_g, v_h)| <= keep **
    |g - h| * sqrt(var_g * var_h)``, and ``2ab <= a**2 + b**2`` does the rest."""
    H = len(w)
    ahead = np.empty(H)
    behind = np.empty(H)
    run = 0.0
    for h in range(H):
        run = run * keep + w[h]
        behind[h] = run
    run = 0.0
    for h in range(H - 1, -1, -1):
        run = run * keep + w[h]
        ahead[h] = run
    return math.sqrt(float((w * var * (ahead + behind - w)).sum()))


def storeless_table(inputs, zonal=None) -> Storeless | None:
    """The table's ``E[z]`` for the fleet the draws sample, or None where no
    table is valid: must-stay-on pockets, common-cause events, planned
    outages, or a unit the table only takes at its expected output. ``zonal``
    (``ZonalInputs``, ``inputs`` its hub): the two-area twin."""
    from services.adequacy.mc_zonal import _grid_surfaces, exact_import_hours

    areas = [] if zonal is None else list(zonal.areas)
    sides = [inputs, *(a.grid for a in areas if a.grid is not None)]
    if any(getattr(s, k, ()) for s in sides for k in ("common_cause", "planned_out")):
        return None
    # A pocket is only cut off while every feeder is out.
    if any(all(float(q) > 0.0 for _n, q, _m in p.feeders)
           for s in sides for p in s.pockets):
        return None
    load = np.asarray(inputs.residual, dtype=np.float64)
    netted: list = []
    if areas:
        *low, _info = exact_import_hours(zonal, netted=netted)
        *high, _info = exact_import_hours(zonal, favourable=True)
    else:
        steps: list = []
        (low,) = _grid_surfaces(inputs.units, [load], inputs.periods,
                                steps=steps, netted=netted)
        (high,) = (_grid_surfaces(inputs.units, [load], inputs.periods, high=True)
                   if steps else (low,))
    if netted:
        return None
    w = np.asarray(inputs.weights, dtype=np.float64)
    chains = [u for s in sides for u in s.units]
    chains += [c for a in areas for c in a.common_mode]
    keep = _persistence(chains, inputs.step_h)
    most = largest_deficit(inputs, zonal)
    ends, sd = {}, {}
    for label, a, b in inputs.periods:
        ends[label] = tuple(
            (float((w[a:b] * hi[a:b]).sum()), float((w[a:b] * lo[a:b]).sum()))
            for lo, hi in zip(low, high))
        p, e = (x[a:b] for x in low)
        sd[label] = (_spread(w[a:b], p, keep),
                     _spread(w[a:b], e * most[a:b], keep))
    return Storeless(ends, sd)


def largest_deficit(inputs, zonal=None) -> np.ndarray:
    """``(H,)`` MW no draw can exceed: the load with every unit out, and the
    firm import the residual already counts."""
    firm = sum((np.asarray(a.firm_import_mw, dtype=np.float64)
                for a in getattr(zonal, "areas", ())), 0.0)
    return np.maximum(np.asarray(inputs.residual, dtype=np.float64) + firm, 0.0)


def table_mismatch(ends, sd: float, z) -> bool:
    """Whether the draws' mean without storage lies further from the table's
    ``ends`` than chance explains: 4 standard errors, and on the high side ten
    more draws like the heaviest, since a rare event comes in whole draws."""
    n = len(z)
    mean, room = float(np.mean(z)), 4.0 * sd / math.sqrt(n)
    lo, hi = ends
    slack = 1e-9 * max(hi, 1.0)
    return (mean < lo - room - slack
            or mean > hi + room + 10.0 * float(np.max(z)) / n + slack)


def table_upper(storeless: float, x, z, alpha: float = SIDE) -> float:
    """Upper end of ``E[x]``: ``storeless`` (``E[z]`` from the table, its
    higher end) less the lower end of the mean savings."""
    saved = np.asarray(z, dtype=np.float64) - np.asarray(x, dtype=np.float64)
    worst = float(saved.min(initial=0.0))
    if worst < -1e-6 * max(float(np.max(z, initial=0.0)), 1.0):
        raise RuntimeError(
            f"A draw lost {-worst:g} more with its storage than without, which "
            "cannot be. This is a fault in the program, not in the project.")
    return max(storeless - gamma_lower(np.maximum(saved, 0.0), alpha), 0.0)


def split_floor(period: float, draws: int, alpha: float = SIDE) -> float:
    """The least ``split_upper`` can say with ``draws`` storeless draws."""
    return gamma_upper(0.0, 0.0, draws, period, alpha / 2.0)


def split_upper(x, zx, z, z_choose, period: float, alpha: float = SIDE) -> float:
    """Upper end of ``E[x]`` where no table gives ``E[z]`` (GK A2 (14)).

    ``x`` and ``zx``: the draws with and without storage; ``z``: other draws
    without storage; ``z_choose``: yet others, used only to choose the limit
    ``c``. ``E[x] <= E[x; z <= c] + E[z; z > c]``: the first part cannot exceed
    ``c`` in a draw nor the second ``period``, which are their one more events.
    Each part gets half of ``alpha``."""
    x, zx, z, pick = (np.asarray(v, dtype=np.float64) for v in (x, zx, z, z_choose))
    n, many = len(x), len(z)

    def bound(a, b, c):
        ka, kb = n / len(a), many / len(b)
        return (gamma_upper(a.sum() * ka, (a * a).sum() * ka, n, c, alpha / 2.0)
                + gamma_upper(b.sum() * kb, (b * b).sum() * kb, many, period,
                              alpha / 2.0))

    shares = (0.9, 0.95, 0.97, 0.98, 0.99, 0.995, 0.998, 0.999, 0.9995, 1.0)
    limits = np.unique(np.concatenate([[0.0], np.quantile(pick, shares)]))
    c = min(limits, key=lambda c: bound(pick * (pick <= c), pick * (pick > c), c))
    return bound(x * (zx <= c), z * (z > c), c)


def _more_draws(simulate_bare, labels, count: int, seq) -> dict:
    """``{label: (hours, MWh)}`` of ``count`` more draws without storage."""
    parts: dict = {lab: ([], []) for lab in labels}
    while count > 0:
        size = min(count, SPLIT_BATCH)
        blocks = simulate_bare(size, seq.spawn(1)[0])
        for lab in labels:
            for keep, values in zip(parts[lab], blocks[lab]):
                keep.append(values)
        count -= size
    return {lab: tuple(np.concatenate(v) for v in p) for lab, p in parts.items()}


def ranges(inputs, table, zonal, x: dict, z: dict, simulate_bare, seed) -> dict:
    """The ranges of a run. ``x`` and ``z``: ``{label: (hours, MWh)}`` per draw
    with and without storage; ``table``: ``storeless_table``'s answer;
    ``simulate_bare(draws, seed)`` draws more without storage.

    An upper end is never below the draws' own mean, so no figure lies outside
    its range. ``{"total": ((lo, hi), (lo, hi)), "periods": {label: …}, "basis": …}``.
    ``basis``: ``form`` ("table" / "split"), and for the split ``draws`` and
    ``floor`` (hours, MWh). Where the draws and the table disagree every upper
    end is None and ``mismatch`` holds the two figures without storage."""
    labels = [b[0] for b in inputs.periods]
    n = len(next(iter(x.values()))[0])

    def total(parts):
        return tuple(np.sum([parts[lab][m] for lab in labels], axis=0) for m in (0, 1))

    x = {**x, None: total(x)}
    z = {**z, None: total(z)}
    lower = {k: tuple(gamma_lower(v) for v in pair) for k, pair in x.items()}
    if table is not None:
        ends = {**table.ends, None: tuple(
            tuple(sum(table.ends[lab][m][e] for lab in labels) for e in (0, 1))
            for m in (0, 1))}
        # Standard deviations of parts of one draw add up at most.
        sd = {**table.sd, None: tuple(
            sum(table.sd[lab][m] for lab in labels) for m in (0, 1))}
        basis: dict = {"form": "table"}
        if any(table_mismatch(ends[k][m], sd[k][m], z[k][m])
               for k in z for m in (0, 1)):
            basis["mismatch"] = {
                "draws_lole_h": float(z[None][0].mean()), "table_lole_h": ends[None][0][1],
                "draws_eue_mwh": float(z[None][1].mean()), "table_eue_mwh": ends[None][1][1]}
            upper = {k: (None, None) for k in x}
        else:
            upper = {k: tuple(table_upper(ends[k][m][1], x[k][m], z[k][m])
                              for m in (0, 1)) for k in x}
    else:
        many = max(SPLIT_DRAWS, SPLIT_DRAWS_PER_DRAW * n)
        own, pick = (np.random.SeedSequence(entropy=seed.entropy,
                                            spawn_key=(*seed.spawn_key, key))
                     for key in (_SPLIT_KEY, _SPLIT_KEY - 1))
        more = _more_draws(simulate_bare, labels, many, own)
        choose = _more_draws(simulate_bare, labels, SPLIT_CHOICE, pick)
        more[None], choose[None] = total(more), total(choose)
        w = np.asarray(inputs.weights, dtype=np.float64)
        w = np.where(w > 0.0, w, 0.0)
        most = (w, w * largest_deficit(inputs, zonal))
        top = {lab: tuple(float(v[a:b].sum()) for v in most)
               for lab, a, b in inputs.periods}
        top[None] = tuple(sum(top[lab][m] for lab in labels) for m in (0, 1))
        upper = {k: tuple(split_upper(x[k][m], z[k][m], more[k][m], choose[k][m], top[k][m])
                          for m in (0, 1)) for k in x}
        basis = {"form": "split", "draws": many,
                 "floor": [split_floor(top[None][m], many) for m in (0, 1)]}
    out = {k: tuple(
        (lo, None if hi is None else max(hi, float(v.mean())))
        for lo, hi, v in zip(lower[k], upper[k], x[k])) for k in x}
    return {"total": out.pop(None), "periods": out, "basis": basis}
