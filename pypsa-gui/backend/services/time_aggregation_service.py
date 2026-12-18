"""
Representative-period aggregation for limited-foresight planning.

Phase 2 of the myopic-foresight rolling planner needs each iteration to look
like this:

    [ current period: 8760 snapshots at full hourly detail ]
    [ each future period: K representative periods × hoursPerPeriod each,
      with weight overrides so one representative stands in for N actual
      periods of operation ]

This module wraps `tsam` (already a transitive PyPSA dependency, verified at
import time) to do the clustering. Results are cached per-(period,
cfg-fingerprint) so repeat iterations of the rolling loop don't re-cluster
the same period.

Public entry-point:
    aggregate_period_snapshots(n, period, cfg) -> AggregationResult

The result carries the representative MultiIndex slice plus the per-snapshot
weight multipliers the LP must apply to ``snapshot_weightings`` for that
slice — the rolling driver writes those into ``n.snapshot_weightings`` and
records the originals in the shared undo list.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class AggregationResult:
    """
    Output of one period's aggregation.

    Attributes
    ----------
    snapshots : pd.MultiIndex
        Slice of n.snapshots — `K × hoursPerPeriod` consecutive snapshots,
        one block per cluster centre. Already in the original (period,
        timestep) MultiIndex shape so it concatenates with the current
        period's slice via `pd.MultiIndex.append`.
    weights : pd.Series
        Per-snapshot multiplier (cluster size). The rolling driver writes
        these into every weighting column of `n.snapshot_weightings`
        (objective, generators, stores) so the LP's cost / energy / store
        terms scale up to represent the full period's operation.
    typical_periods : int
        How many clusters were produced (may differ from cfg.lf_k_periods
        when extreme periods are appended or when the period has fewer
        sub-periods than k).
    """

    snapshots: pd.MultiIndex
    weights: pd.Series
    typical_periods: int
    # `monthly_linked` only (DC-CHAIN-D5): positions in `snapshots` where each
    # representative day starts, in calendar order, and how many actual days
    # each stands for. Empty for the clustered (tsam) mode.
    mode: str = "clustered"
    day_starts: tuple[int, ...] = ()
    day_weights: tuple[float, ...] = ()
    linkage: bool = False


# Cache keyed by (network-identity, period, fingerprint). The network-identity
# token (id(n)) namespaces entries PER NETWORK OBJECT — so two concurrent solves
# (a B4.3 background solve + a foreground /run, each on its OWN ProjectContext's
# network) can't collide on each other's representative-period clusters when they
# share the same (period, cfg_fingerprint). Without it the cache was keyed only
# `(period, fingerprint)` — network-identity-free — and the AggregationResult is
# DERIVED from the network's snapshots/profiles, so a same-period+same-cfg
# collision served the wrong network's clusters (C2 end-to-end QA finding).
# `_cache_lock` guards the dict against concurrent get/set from the two solve
# threads (plain dict ops are GIL-atomic, but the check-then-set in
# aggregate_period_snapshots is not). id(n) is safe as a key because a live
# network object is reachable for the whole solve (the solving ctx holds it);
# stale entries from GC'd networks are dropped by `_clear_swap_caches` on every
# network swap and are bounded by the resident cap regardless.
_cache: dict[tuple, AggregationResult] = {}
_cache_lock = threading.Lock()


def _cfg_fingerprint(cfg) -> tuple:
    """
    Stable hash of the aggregation-relevant cfg fields. New entries here
    when adding more knobs must be reflected in the fingerprint so cached
    entries from the previous cfg get invalidated.
    """
    return (
        int(getattr(cfg, "lf_k_periods", 8)),
        int(getattr(cfg, "lf_period_length_h", 168)),
        str(getattr(cfg, "lf_cluster_method", "hierarchical")),
        bool(getattr(cfg, "lf_include_extreme", True)),
        str(getattr(cfg, "lf_time_base", "clustered")),
        bool(getattr(cfg, "lf_linkage", True)),
        str(getattr(cfg, "lf_day_selection", "medoid")),
    )


def _weights_fingerprint(n, period) -> tuple:
    """(length, sum, digest) of `period`'s objective weights."""
    import hashlib

    try:
        mask = n.snapshots.get_level_values(0) == period
        w = n.snapshot_weightings.loc[n.snapshots[mask], "objective"].to_numpy(dtype=float)
    except Exception:
        return ()
    return (len(w), round(float(w.sum()), 9), hashlib.sha1(w.tobytes()).hexdigest())


def _store(cache_key: tuple, result: AggregationResult) -> AggregationResult:
    """Cache the result under `_cache_lock` and return it, for tail-return use."""
    with _cache_lock:
        _cache[cache_key] = result
    return result


def clear_cache() -> None:
    """
    Drop every cached aggregation. Call after a network mutation that
    invalidates the load / renewable profiles — e.g. a fresh import or
    snapshot reshape. Cheap (just frees the dict).
    """
    with _cache_lock:
        _cache.clear()


def _original_weights(n, period_snapshots) -> pd.Series:
    """The period's own objective weights (hours per snapshot) — the honest
    'no aggregation' weights. Was a hard-coded 1.0, which is 4x too much on a
    15-minute axis (Edge Investment Case WP1.0 review)."""
    try:
        return n.snapshot_weightings.loc[period_snapshots, "objective"].astype(float)
    except Exception:
        return pd.Series(1.0, index=period_snapshots)


def _step_hours(period_snapshots) -> float:
    """Modal snapshot step of the period, in hours (1.0 when unknowable)."""
    try:
        return _step_hours_ts(pd.DatetimeIndex(period_snapshots.get_level_values(1)))
    except Exception:
        return 1.0


def _step_hours_ts(ts: pd.DatetimeIndex) -> float:
    """Modal step of a timestamp axis, in hours (1.0 when unknowable)."""
    try:
        if len(ts) < 2:
            return 1.0
        deltas = pd.Series(ts[1:] - ts[:-1]).dt.total_seconds() / 3600.0
        mode = deltas[deltas > 0].mode()
        return float(mode.iloc[0]) if not mode.empty else 1.0
    except Exception:
        return 1.0


def _features(n, period_snapshots) -> pd.DataFrame:
    """The clustering features of the period: total load and mean renewable
    availability, as columns present only when the network has them."""
    features = pd.DataFrame(index=period_snapshots)
    try:
        if hasattr(n, "loads_t") and not n.loads_t.p_set.empty:
            load_slice = n.loads_t.p_set.loc[period_snapshots]
            if not load_slice.empty:
                features["load_total"] = load_slice.sum(axis=1)
    except Exception:
        pass
    try:
        if hasattr(n, "generators_t"):
            pmax_pu = getattr(n.generators_t, "p_max_pu", None)
            if pmax_pu is not None and not pmax_pu.empty:
                pmax_slice = pmax_pu.loc[
                    pmax_pu.index.intersection(period_snapshots)
                ]
                if not pmax_slice.empty:
                    features["renew_avg"] = pmax_slice.mean(axis=1).reindex(
                        period_snapshots, fill_value=0.0,
                    )
    except Exception:
        pass
    return features


DAY_SELECTIONS = ("medoid", "peak_load")


def _monthly_linked(n, period_snapshots, cfg) -> AggregationResult:
    """One representative day per calendar month (DC-CHAIN-D5), in calendar
    order, weighted by the month it stands for.

    The day is the month's medoid (default): the whole day whose profile of
    the clustering features (z-scored over the period) has the least summed
    Euclidean distance to the month's other days. ``peak_load`` takes the
    month's day with the highest load step instead (the medoid when the
    network has no load). Only whole days are
    candidates; a month without one is refused. Each step's weight
    is its own weight times (the month's total weight / the day's weight), so
    the weights sum to the period's original hours exactly.

    Raises ValueError when the period has no timestamps, a step does not
    divide a day, the selection is unknown, or a month has no whole day.
    """
    selection = str(getattr(cfg, "lf_day_selection", "medoid"))
    if selection not in DAY_SELECTIONS:
        raise ValueError(f"lf_day_selection must be medoid or peak_load, got {selection}")
    try:
        ts = pd.DatetimeIndex(period_snapshots.get_level_values(1))
    except Exception as exc:  # noqa: BLE001 — any non-timestamp axis
        raise ValueError("monthly_linked needs timestamped snapshots") from exc
    feats = _features(n, period_snapshots)
    feats.index = pd.RangeIndex(len(feats))
    z = zscore_features(feats)
    orig_w = _original_weights(n, period_snapshots).to_numpy(dtype=float)

    positions: list[int] = []
    weights: list[float] = []
    starts: list[int] = []
    day_weights: list[float] = []
    for _, month_weight, days in whole_days_by_month(ts, orig_w):
        chosen = days[_pick_day(z, days, selection)]
        day_weight = float(orig_w[chosen].sum())
        count = month_weight / day_weight if day_weight > 0 else 0.0
        starts.append(len(positions))
        day_weights.append(count)
        positions.extend(int(p) for p in chosen)
        weights.extend(float(orig_w[p]) * count for p in chosen)
    snaps = period_snapshots[positions]
    logger.info("monthly_linked: %d representative day(s) = %d snapshots (was %d).",
                len(starts), len(snaps), len(period_snapshots))
    return AggregationResult(
        snapshots=snaps,
        weights=pd.Series(weights, index=snaps),
        typical_periods=len(starts),
        mode="monthly_linked",
        day_starts=tuple(starts),
        day_weights=tuple(day_weights),
        linkage=bool(getattr(cfg, "lf_linkage", True)),
    )


def zscore_features(feats: pd.DataFrame) -> pd.DataFrame:
    """The clustering features z-scored over the period (a flat column is 0)."""
    std = feats.std(ddof=0).replace(0.0, 1.0)
    return ((feats - feats.mean()) / std).fillna(0.0)


def whole_days_by_month(ts: pd.DatetimeIndex, orig_w) -> list[tuple]:
    """The day grid of `monthly_linked` (DC-CHAIN-D5), shared with the stress
    bundle (issue 11): per calendar month in order, (month, its total weight,
    its whole days as arrays of positions in `ts`). A whole day is one
    unbroken run of a day's steps.

    Raises ValueError when a step does not divide a day or a month has no
    whole day."""
    step_h = _step_hours_ts(ts)
    steps_per_day = 24.0 / step_h
    if step_h <= 0 or abs(steps_per_day - round(steps_per_day)) > 1e-9:
        raise ValueError(f"monthly_linked needs a step that divides a day, got {step_h} h")
    steps_per_day = int(round(steps_per_day))
    day = ts.normalize()
    month = ts.to_period("M")
    pos = pd.Series(range(len(ts)))
    out = []
    for m in pd.unique(month):
        in_month = pos[month == m]
        days = [g.to_numpy() for _, g in in_month.groupby(day[in_month.to_numpy()])
                if len(g) == steps_per_day and _consecutive(ts, g.to_numpy(), step_h)]
        if not days:
            # Skipping it would drop its hours and jump the SOC chain across the gap.
            raise ValueError(f"monthly_linked: {m} has no whole day of {steps_per_day} steps to represent it")
        out.append((m, float(orig_w[in_month.to_numpy()].sum()), days))
    return out


def _consecutive(ts, rows, step_h: float) -> bool:
    """True when the rows are one unbroken run of `step_h` steps."""
    d = (ts[rows[1:]] - ts[rows[:-1]]).total_seconds() / 3600.0
    return bool((abs(d - step_h) < 1e-9).all())


def _pick_day(z: pd.DataFrame, days: list, selection: str) -> int:
    """Index into `days` of the representative day (see `_monthly_linked`)."""
    import numpy as np

    if selection == "peak_load" and "load_total" in z.columns:
        return int(np.argmax([z["load_total"].to_numpy()[d].max() for d in days]))
    # No features (or one day): every distance is 0 and the first day is taken.
    x = np.stack([z.to_numpy()[d].ravel() for d in days])
    dist = np.sqrt(((x[:, None, :] - x[None, :, :]) ** 2).sum(axis=2))
    return int(np.argmin(dist.sum(axis=1)))


def aggregate_period_snapshots(
    n,
    period,
    cfg,
) -> AggregationResult:
    """
    Cluster `period`'s hourly snapshots into representative periods.

    Falls back to returning the original (un-aggregated) period when:
      - `tsam` is unavailable,
      - the period is too short for the requested k × hoursPerPeriod,
      - clustering raises (e.g. degenerate features).
    Caller should treat the fallback as a no-op aggregation: full weights
    (1.0 everywhere), full snapshot set returned.
    """
    # Network-identity in the key so concurrent solves on different network
    # objects (background vs foreground) never collide on a shared (period, cfg).
    # The period's objective weights are an input too: `run_simulation` solves
    # the live network, so a weight edit between two solves must miss the
    # cache (WP1.0 re-review C1).
    cache_key = (id(n), period, _cfg_fingerprint(cfg), _weights_fingerprint(n, period))
    with _cache_lock:
        cached = _cache.get(cache_key)
    if cached is not None:
        return cached

    period_mask = n.snapshots.get_level_values(0) == period
    period_snapshots = n.snapshots[period_mask]
    if len(period_snapshots) == 0:
        # Defensive — should never happen for periods in n.investment_periods.
        result = AggregationResult(
            snapshots=period_snapshots,
            weights=pd.Series(dtype=float),
            typical_periods=0,
        )
        return _store(cache_key, result)

    if str(getattr(cfg, "lf_time_base", "clustered")) == "monthly_linked":
        return _store(cache_key, _monthly_linked(n, period_snapshots, cfg))

    k = int(getattr(cfg, "lf_k_periods", 8))
    hours_per_period = int(getattr(cfg, "lf_period_length_h", 168))
    # A period is `hours_per_period` HOURS; on a sub-hourly axis that is more
    # snapshots (Edge Investment Case WP1.0 review: this used to treat
    # snapshots as hours, so a 15-min axis clustered 42-hour "weeks").
    steps_per_period = max(1, int(round(hours_per_period / _step_hours(period_snapshots))))
    cluster_method = str(getattr(cfg, "lf_cluster_method", "hierarchical"))
    include_extreme = bool(getattr(cfg, "lf_include_extreme", True))

    n_periods_in_data = len(period_snapshots) // steps_per_period
    # No-aggregation cases: too few periods to cluster, or k would represent
    # >= 100% of the data so there's no compression. Return the full slice
    # with unit weights so the caller can treat the result uniformly.
    if n_periods_in_data <= k or k <= 0:
        logger.info(
            "limited_foresight: period %s has %d sub-periods of %dh, "
            "k=%d — no aggregation needed.",
            period, n_periods_in_data, hours_per_period, k,
        )
        result = AggregationResult(
            snapshots=period_snapshots,
            weights=_original_weights(n, period_snapshots),
            typical_periods=n_periods_in_data,
        )
        return _store(cache_key, result)

    try:
        from tsam.timeseriesaggregation import TimeSeriesAggregation
    except ImportError:
        logger.warning("limited_foresight: tsam not available — falling back to full period.")
        result = AggregationResult(
            snapshots=period_snapshots,
            weights=_original_weights(n, period_snapshots),
            typical_periods=n_periods_in_data,
        )
        return _store(cache_key, result)

    # Build the feature matrix tsam clusters on. The two signals that
    # actually drive multi-period capacity decisions in PyPSA networks are
    # (a) the aggregated load profile and (b) the renewable availability
    # profile. We include both so a "drought week" with low renewables
    # lands in its own cluster (especially when include_extreme=True picks
    # the renewable-min period).
    features = _features(n, period_snapshots)

    if features.shape[1] == 0:
        logger.warning(
            "limited_foresight: period %s has no clusterable features "
            "(no load, no p_max_pu profiles) — falling back to full period.",
            period,
        )
        result = AggregationResult(
            snapshots=period_snapshots,
            weights=_original_weights(n, period_snapshots),
            typical_periods=n_periods_in_data,
        )
        return _store(cache_key, result)

    # tsam needs either a DatetimeIndex or an explicit `resolution` (hours)
    # to slice the input into periods. Extract the timestep level off the
    # MultiIndex so tsam sees real timestamps — keeps `resolution=` inferred
    # automatically and matches what tsam.aggregate() expects internally.
    try:
        timestep_idx = period_snapshots.get_level_values(1)
    except Exception:
        timestep_idx = pd.RangeIndex(len(period_snapshots))
    features_ri = features.copy()
    features_ri.index = timestep_idx

    # Trim to whole periods — tsam rejects partial-period inputs. PyPSA's
    # snapshots are usually a clean year, but be defensive when the user
    # configured an irregular range.
    usable_len = (len(features_ri) // steps_per_period) * steps_per_period
    features_ri = features_ri.iloc[:usable_len]
    if usable_len == 0:
        result = AggregationResult(
            snapshots=period_snapshots,
            weights=_original_weights(n, period_snapshots),
            typical_periods=n_periods_in_data,
        )
        return _store(cache_key, result)

    # Extreme-period configuration: include the highest-load period and the
    # lowest-renewable period as their own clusters. Without these, the
    # aggregation often under-sizes capacity because the LP only ever sees
    # the "average" peak.
    add_peak_max: list[str] | None = None
    add_peak_min: list[str] | None = None
    extreme_method: str | None = None
    if include_extreme:
        if "load_total" in features_ri.columns:
            add_peak_max = ["load_total"]
        if "renew_avg" in features_ri.columns:
            add_peak_min = ["renew_avg"]
        extreme_method = "append" if (add_peak_max or add_peak_min) else None

    # Build kwargs conditionally — tsam 3.0.0's validation rejects
    # `extremePeriodMethod=None` (only literal 'None' string OR omitted is
    # accepted) and complains when `addPeakMax`/`addPeakMin` are passed as
    # None instead of being absent. Cleaner to filter at the call site.
    tsam_kwargs: dict[str, object] = {
        "timeSeries": features_ri,
        "noTypicalPeriods": k,
        "hoursPerPeriod": hours_per_period,
        "clusterMethod": cluster_method,
        "rescaleClusterPeriods": False,
        "sortValues": False,
    }
    if extreme_method:
        tsam_kwargs["extremePeriodMethod"] = extreme_method
    if add_peak_max:
        tsam_kwargs["addPeakMax"] = add_peak_max
    if add_peak_min:
        tsam_kwargs["addPeakMin"] = add_peak_min
    try:
        agg = TimeSeriesAggregation(**tsam_kwargs)
        agg.createTypicalPeriods()
    except Exception as exc:  # noqa: BLE001 — broad on purpose: tsam raises a zoo of errors
        logger.warning(
            "limited_foresight: tsam clustering failed for period %s (%s) — "
            "falling back to full period.", period, exc,
        )
        result = AggregationResult(
            snapshots=period_snapshots,
            weights=_original_weights(n, period_snapshots),
            typical_periods=n_periods_in_data,
        )
        return _store(cache_key, result)

    # `clusterCenterIndices` are integer period indices in 0..n_periods_in_data−1
    # identifying which ORIGINAL periods serve as the cluster medoids. Each
    # cluster ID matches a position in clusterCenterIndices; the number of
    # occurrences comes from clusterPeriodNoOccur.
    center_indices = list(agg.clusterCenterIndices)
    occur_dict = dict(agg.clusterPeriodNoOccur)

    repr_positions: list[int] = []
    repr_weights: list[float] = []
    for cluster_id, period_idx in enumerate(center_indices):
        start = int(period_idx) * steps_per_period
        end = min(start + steps_per_period, usable_len)
        count = float(occur_dict.get(cluster_id, 1))
        for pos in range(start, end):
            repr_positions.append(pos)
            repr_weights.append(count)

    if not repr_positions:
        logger.warning("limited_foresight: tsam returned 0 representative hours; falling back.")
        result = AggregationResult(
            snapshots=period_snapshots,
            weights=_original_weights(n, period_snapshots),
            typical_periods=n_periods_in_data,
        )
        return _store(cache_key, result)

    # Map positional indices back into the original MultiIndex so the slice
    # composes with the un-aggregated current-period slice via append().
    repr_snapshots = period_snapshots[repr_positions]
    # Each representative step stands for `count` steps of ITS OWN length, so
    # its weight is count × that step's original weight (hours).
    orig_w = _original_weights(n, period_snapshots)
    weights_series = pd.Series(
        [w * float(orig_w.iloc[pos]) for w, pos in zip(repr_weights, repr_positions)],
        index=repr_snapshots)
    # Rescale so the per-period weight sum equals the period's ORIGINAL
    # snapshot count. tsam's clusterPeriodNoOccur sums to
    # `usable_len // hours_per_period`, which excludes any partial trailing
    # period (e.g. 8760 h / 168 h = 52.14 → tsam sees 52 periods, total
    # weight 52×168=8736 ≠ 8760). Without this rescale, `n.nyears` differs
    # between the un-aggregated current period (1.0) and the aggregated
    # future periods (0.997) and PyPSA's `periodized_cost` rejects the
    # combination with "overnight_cost cannot be used when investment
    # periods have different durations".
    # ... to the period's ORIGINAL total weight in HOURS (was: its snapshot
    # count, which equals hours only on an hourly axis).
    weight_sum = float(weights_series.sum())
    if weight_sum > 0:
        scale = float(orig_w.sum()) / weight_sum
        weights_series = weights_series * scale
    result = AggregationResult(
        snapshots=repr_snapshots,
        weights=weights_series,
        typical_periods=len(center_indices),
    )
    _store(cache_key, result)  # locked write (every cache write goes through _store)
    logger.info(
        "limited_foresight: period %s → %d representative period(s) × %d h "
        "= %d snapshots (was %d), avg weight %.2f.",
        period, len(center_indices), hours_per_period,
        len(repr_snapshots), len(period_snapshots),
        float(weights_series.mean()),
    )
    return result
