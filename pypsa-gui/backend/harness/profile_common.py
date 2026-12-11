"""Shared plumbing for the bounded profiles added from checked-results S5 on.

Each profile owns its source capture and its arithmetic; this module only
holds the snapshot-scope check, the exact window and the fact/slot shape the
receipt contract expects, so they are not copied into every profile.
"""

import math

import pandas as pd


def single_period_index(n):
    """The snapshots every bounded profile supports, or a named refusal."""
    from harness.calculations import MAX_SNAPSHOTS

    index = n.snapshots
    if (
        isinstance(index, pd.MultiIndex)
        or not isinstance(index, pd.DatetimeIndex)
        or not index.is_unique
        or not index.is_monotonic_increasing
        or not 1 <= len(index) <= MAX_SNAPSHOTS
        or len(n.investment_periods)
    ):
        raise ValueError("unsupported_snapshot_scope")
    return index


def multi_period_index(n):
    """The snapshots a Store profile supports: single-period, or investment periods.

    Returns (index, periods) where `periods` is None for a single-period network and
    else one label per snapshot. A multi-period MultiIndex is (period, timestep)."""
    from harness.calculations import MAX_SNAPSHOTS

    index = n.snapshots
    if not isinstance(index, pd.MultiIndex) or not len(n.investment_periods):
        return single_period_index(n), None
    steps = index.get_level_values(-1)
    if (
        index.nlevels != 2
        or not isinstance(steps, pd.DatetimeIndex)
        or not index.is_unique
        or not index.is_monotonic_increasing
        or not 1 <= len(index) <= MAX_SNAPSHOTS
        or not set(index.get_level_values(0)) <= set(n.investment_periods)
    ):
        raise ValueError("unsupported_snapshot_scope")
    return index, [str(p) for p in index.get_level_values(0)]


def label(period, stamp):
    """A multi-period snapshot's label: `<period>|<isoformat timestep>`."""
    return stamp if period is None else f"{period}|{stamp}"


def split_label(value):
    """(period or None, timestep string) of a snapshot label."""
    period, bar, stamp = str(value).partition("|")
    return (period, stamp) if bar else (None, period)


def bound_positions(rows, positions, bound):
    """Positions among `positions` that a window bound names. A bound written as a
    label (`<period>|<timestep>`, as an evidence record keeps it) names one snapshot;
    a bare timestamp names every period's snapshot at that instant."""
    period, stamp = split_label(bound)
    want = pd.Timestamp(stamp)
    return [
        i
        for i in positions
        if pd.Timestamp(rows[i][1]) == want and (period is None or rows[i][0] == period)
    ]


def period_window(index, scope):
    """Inclusive positions of the requested window in labelled snapshots.

    `scope["period"]` limits the search to one period; without bounds the window is
    that period (or the whole horizon). A bound that more than one period holds, with
    no period named, is ambiguous."""
    rows = [split_label(v) for v in index]
    period = scope.get("period")
    positions = [i for i, (p, _) in enumerate(rows) if period is None or p == period]
    if not positions:
        raise ValueError("unknown_period")
    if "start" not in scope:
        return positions[0], positions[-1]

    def find(bound):
        hits = bound_positions(rows, positions, bound)
        if len(hits) > 1:
            raise ValueError("ambiguous_snapshot_period")
        if not hits:
            raise ValueError("snapshot_not_in_window_scope")
        return hits[0]

    a, b = find(scope["start"]), find(scope["end"])
    if b < a:
        raise ValueError("reversed_window")
    return a, b


def lp_outputs_live(ctx):
    """The live outputs are the verified LP solve's: no AC power flow has replaced them."""
    from harness.calculations import solve_matches_inputs

    return solve_matches_inputs(ctx)


def window(index, scope):
    """Inclusive positions of the requested exact snapshot bounds."""
    if "start" not in scope:
        return 0, len(index) - 1
    a = index.index(pd.Timestamp(scope["start"]).isoformat())
    b = index.index(pd.Timestamp(scope["end"]).isoformat())
    if b < a:
        raise ValueError("reversed_window")
    return a, b


def finite(values):
    return all(v is not None and math.isfinite(v) for v in values)


def facts_and_slots(scope, definitions, available, reasons, requested_snapshots):
    """Answered slots carry a fact; every other requested metric names its reason."""
    from harness.calculations import requested_metrics

    facts, slots = [], []
    for metric in requested_metrics(scope):
        value = available.get(metric)
        answered = metric in definitions and value is not None and math.isfinite(value)
        slot = {
            "metric": metric,
            "disposition": "answered" if answered else "unavailable",
            "requested_snapshots": requested_snapshots,
        }
        if answered:
            definition = definitions[metric]
            facts.append(
                {
                    "path": "/" + metric,
                    "entity_id": scope["entity_id"],
                    "metric": metric,
                    "value": value,
                    "unit": definition["unit"],
                    "formula_id": definition["formula_id"],
                }
            )
        else:
            slot["reason"] = (
                reasons.get(metric, "unsupported_metric")
                if metric in definitions
                else "unsupported_metric"
            )
        slots.append(slot)
    return facts, slots
