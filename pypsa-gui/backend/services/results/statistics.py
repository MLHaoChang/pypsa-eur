"""
Lifted from `routers.results` (get_statistics).

The handler keeps the network lookup, the `_dispatch_ready` gate and every
`_state` read; this module gets the arithmetic and returns the payload, or
`None` where the endpoint answers 204. Result frames arrive through the
injected `result_df` callable where one is needed, so this runs on any
network with no router state — see `tests/test_results_seam.py`.

pandas / numpy / math are imported locally inside each function, the pattern
the router already used, so they are intentionally absent from this header.
"""
from __future__ import annotations

import logging

from services.serialization import df_to_json
from services.solver.periodized_costs import periodized_cost_view

# The SAME logger the router uses, not a child of it: `logger.exception(...)`
# text inside the lifted bodies must produce byte-identical log records.
logger = logging.getLogger("pypsa_gui.results")



def _with_fixed_om(n, stats):
    """
    Append PyPSA's `n.statistics.fom()` to the statistics table as a
    "Fixed O&M" column (one per period on a multi-period network).

    PyPSA's "Capital Expenditure" column is investment-only — `statistics.capex`
    multiplies capacity by `comp.capital_cost`, the accessor that passes
    `fom_cost=None` — while the LP objective charged `capital_cost + fom_cost`.
    This surface is a raw pass-through and keeps PyPSA's column as PyPSA
    defines it, so the fixed cost the objective paid is
    `Capital Expenditure + Fixed O&M`; without the second column that number
    could not be recovered from this endpoint at all. Zero where PyPSA reports
    NaN (no FOM). Leaves the table untouched if the accessor is unavailable or
    the two shapes cannot be aligned — the raw table is never worse than before.
    """
    import pandas as pd

    try:
        fom = n.statistics.fom()
    except Exception:  # noqa: BLE001 — optional upstream accessor
        return stats
    try:
        if isinstance(fom, pd.DataFrame):
            if not isinstance(stats.columns, pd.MultiIndex):
                return stats
            fom = fom.copy()
            fom.columns = pd.MultiIndex.from_tuples(
                [("Fixed O&M", c) for c in fom.columns], names=stats.columns.names,
            )
        elif isinstance(fom, pd.Series):
            if isinstance(stats.columns, pd.MultiIndex):
                return stats
            fom = fom.rename("Fixed O&M").to_frame()
        else:
            return stats
        fom = fom.reindex(stats.index).fillna(0.0)
        return pd.concat([stats, fom], axis=1)
    except Exception:  # noqa: BLE001 — never let the breakout break the table
        logger.exception("could not append Fixed O&M to /results/statistics; raw table returned")
        return stats


def _with_standing_curtailment(n, stats):
    """The table with the generators' "Curtailment" of a staged network counted only for plant that
    stands: PyPSA's own column counts it before it is built and after it retires (E1-03)."""
    import pandas as pd
    from pypsa.statistics import groupers

    from services.results.curtailment import unused_output_frame

    if not isinstance(stats.columns, pd.MultiIndex) or "Curtailment" not in stats.columns.get_level_values(0):
        return stats
    frame = unused_output_frame(n)
    if frame is None:
        return stats
    per_period = frame.mul(n.snapshot_weightings["generators"], axis=0).groupby(level=0).sum().T
    carrier = groupers.carrier(n, "Generator").reindex(per_period.index).fillna("-").astype(str)
    # No figure for a carrier with a plant of unlimited size.
    per_period = per_period.groupby(carrier).sum().replace(float("inf"), float("nan"))
    stats = stats.copy()
    for component, name in stats.index:
        if component == "Generator" and name in per_period.index:
            for period in per_period.columns:
                stats.loc[(component, name), ("Curtailment", period)] = per_period.at[name, period]
    _leave_out_idle_storage(n, stats)
    return stats


def _leave_out_idle_storage(n, stats) -> None:
    """Take the switched-off storage units out of the "Curtailment" column of a staged network, in
    place: PyPSA leaves them out on a network of one stage only."""
    from pypsa.statistics import groupers

    from services.period_utils import in_the_run

    units = n.storage_units
    off = units.index.difference(in_the_run(units).index)
    if off.empty:
        return
    idle = n.get_switchable_as_dense("StorageUnit", "p_max_pu")[off] * units.loc[off, "p_nom_opt"]
    per_period = idle.mul(n.snapshot_weightings["generators"], axis=0).groupby(level=0).sum().T
    carrier = groupers.carrier(n, "StorageUnit").reindex(off).fillna("-").astype(str)
    for name, row in per_period.groupby(carrier).sum().iterrows():
        if ("StorageUnit", name) in stats.index:
            for period, mwh in row.items():
                stats.loc[("StorageUnit", name), ("Curtailment", period)] -= mwh


def compute_statistics(n, cfg):
    """
    PyPSA `n.statistics()` under the periodized cost fill.

    Lifted from `routers.results.get_statistics`, which keeps the network
    lookup, the `_dispatch_ready` gate and the `_state` reads. Returns the
    payload dict, or `None` where the handler returns 204.
    """
    try:
        with periodized_cost_view(n, cfg) as view:
            stats = _with_standing_curtailment(view, _with_fixed_om(view, view.statistics()))
            # `df_to_json` runs `reset_index` internally + applies `_clean`
            # to coerce NaN/Inf → None. The previous code called
            # `stats.reset_index()` BEFORE handing off, producing a DOUBLE
            # reset_index that left a stray `level_0` / `index` column on
            # the records — AND the fallback `else` branch skipped `_clean`
            # entirely, so a single NaN in `n.statistics()` (common for
            # missing metrics) would crash Starlette's `JSONResponse.render`
            # at `json.dumps(allow_nan=False)` with a 500 plain-text error.
            # Same class of bug as `/results/storage` 500s `_safe_values`
            # was added to fix. Single code path; pass `stats` straight in.
            return df_to_json(stats)
    except Exception:
        logger.exception("results endpoint failed; returning 204 (see traceback)")
        return None
