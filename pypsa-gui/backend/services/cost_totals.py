"""
True horizon system cost, computed from an EXPLICIT (network, solver config).

Why this is a service and not just a call into
`routers/results.py::get_cost_breakdown`:

  * `get_cost_breakdown` resolves BOTH its inputs from ambient state —
    `PyPSAService.get_network()` and the foreground `_state["solver_config"]`.
  * The solve-queue dispatcher (`services/solve_queue.py`) prices a solved
    project whose network is NOT the resident one, using the QUEUE's config,
    and it does so OUTSIDE the `solving_context(ctx)` block. Calling the
    endpoint there would silently price the foreground project instead.

So the reporting path needs a function that takes what it should price.

The cost basis deliberately matches `/results/cost_breakdown`: PyPSA's
`n.statistics()` capital + operational expenditure per (component, carrier,
period), each cell scaled by `investment_period_weightings.years` for that
period. `tests/test_cost_totals_contract.py` asserts this function equals
`get_cost_breakdown()["total"]` on flat, multi-period and myopic networks so
the two implementations cannot drift apart unnoticed.

WHY THE LP OBJECTIVE IS NOT USABLE HERE (myopic): each myopic period is its
own LP. Capacity frozen by an earlier period is `p_nom_extendable=False`, and
PyPSA charges CAPEX only for extendables — the non-extendable capex is meant
to arrive via `n.objective_constant`, which is IDENTICALLY ZERO under
`multi_investment_periods=True` (its `define_objective` builds the multi-invest
constant but only appends it to `terms` in the single-period branch). Summing
the per-period LP objectives therefore counts each asset's CAPEX once, in its
build period, and never for the rest of its service life — measured at -42.9%
against this function on a 3-period system, and +22.2% the other way with
`lf_aggregate_future=True` (the lookahead window's future-period OPEX is
counted once in the lookahead and again when that period is solved).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from services.period_utils import (
    is_period_only,
    period_years_map,
    years_for_period,
)
from services.serialization import safe_float


def _detect_metric_period_levels(midx: pd.MultiIndex) -> tuple[int, int]:
    """
    Return ``(metric_level, period_level)`` for a statistics MultiIndex: the
    metric level holds strings like 'Capital Expenditure', the period level
    holds year ints. Mirrors the same helper in ``routers/results.py``.
    """
    metric_l: int | None = None
    period_l: int | None = None
    for i in range(midx.nlevels):
        vals = midx.get_level_values(i)
        if len(vals) == 0:
            continue
        if isinstance(vals[0], str):
            if metric_l is None:
                metric_l = i
        elif period_l is None:
            period_l = i
    if metric_l is None:
        metric_l = 0
    if period_l is None:
        period_l = 1 if metric_l == 0 else 0
    return metric_l, period_l


def _row_period(idx: Any, idx_is_multi: bool) -> int | None:
    """Year carried by the OUTERMOST row-index level, when there is one."""
    if not (idx_is_multi and isinstance(idx, tuple) and len(idx) >= 1):
        return None
    try:
        p = int(idx[0])
    except (TypeError, ValueError):
        return None
    return p if 1900 <= p <= 2200 else None


def horizon_system_cost(n, cfg) -> float | None:
    """
    Total system cost over the whole horizon: CAPEX + OPEX, years-weighted.

    Returns ``None`` when the network carries no usable statistics (unsolved,
    or PyPSA returned an empty frame) so callers can fall back rather than
    report a confident zero.

    Safe to call on any solve strategy — for full-horizon runs it agrees with
    the LP objective, which is why the perfect-foresight case needs no special
    handling in the callers.

    The cells are the lifecycle-cost definition's (DC chain 44,
    `services.study_chain.lifecycle_cost.from_network` reads the same
    `horizon_cost_cells`); this function folds them in the order and
    grouping `/results/cost_breakdown` sums them — each cell's parts, then ×
    its years, then into the running total — so the figure is bit-identical
    to the breakdown's and to earlier builds'. The lifecycle total is the same
    sum taken exactly (`math.fsum`), equal to this one to rounding.
    """
    cells = horizon_cost_cells(n, cfg)
    if cells is None:
        return None
    total = 0.0
    for c in cells:
        v = 0.0
        for _term, part in c.parts:
            v += part
        total += v * c.years
    return total


def _base_year(n) -> int:
    """The horizon's first year: the first investment period, else the first
    snapshot's year (a flat network)."""
    periods = list(getattr(n, "investment_periods", []))
    if periods:
        return int(periods[0])
    try:
        return int(pd.Timestamp(n.snapshots[0]).year)
    except Exception:
        return 0


@dataclass(frozen=True)
class CostCell:
    """One cell of the horizon cost: a (component, carrier) in one period,
    its parts as (lifecycle-cost term, value per year) in the order the
    total adds them, and the period's years (the weight)."""

    technology: str
    year: int
    years: float
    parts: tuple[tuple[str, float], ...]
    flags: tuple[str, ...] = ()


def _unserved_carriers(n) -> tuple[frozenset[str], frozenset[str]]:
    """(carriers whose generators are all involuntary VOLL slacks, carriers
    shared by a slack and a real generator). Slacks are found by
    `involuntary_slack_mask` (carrier OR name prefix), never by a carrier
    list alone; demand response and DC curtailment are resources, not
    unserved energy (`services.adequacy.slack`)."""
    from services.adequacy.slack import involuntary_slack_mask

    g = getattr(n, "generators", None)
    if g is None or g.empty or "carrier" not in g.columns:
        return frozenset(), frozenset()
    mask = involuntary_slack_mask(g)
    slack = set(g.loc[mask, "carrier"].astype(str))
    real = set(g.loc[~mask, "carrier"].astype(str))
    return frozenset(slack - real), frozenset(slack & real)


def horizon_cost_cells(n, cfg) -> list[CostCell] | None:
    """The horizon cost as cells, per (component, carrier, period): PyPSA's
    capital expenditure (already annualised by the LP) as ``capex`` and its
    fixed O&M as ``fixed_opex``; its operational expenditure as
    ``variable_opex``, or ``unserved_energy`` on an involuntary VOLL slack's
    carrier (a carrier a slack shares with a real generator stays
    ``variable_opex`` and is flagged ``unserved_energy_not_separated``);
    the Edge commercial terms; and the cost of a CO2 price as
    ``variable_opex``. None when the network has no usable
    statistics, or its CO2 price can't be read."""
    # Local import: services.solver_service imports plenty of this package, and
    # routers.results imports solver_service — keep this module leaf-ish.
    from services.economics import statistics_fom_lookup
    from services.solver.periodized_costs import periodized_cost_view

    try:
        with periodized_cost_view(n, cfg) as view:
            stats = view.statistics()
            # "Capital Expenditure" is investment-only; the objective also paid
            # fixed O&M. Add it back per (component, carrier, period) so this
            # total reconciles with the LP — see `statistics_fom_lookup`.
            fom_lookup = statistics_fom_lookup(view)
    except Exception:
        return None
    if stats is None or stats.empty:
        return None

    period_years = period_years_map(n)

    def years(p: Any) -> float:
        return years_for_period(period_years, p)

    cols_are_multi = isinstance(stats.columns, pd.MultiIndex)
    idx_is_multi = isinstance(stats.index, pd.MultiIndex)

    capex_col = opex_col = None
    col_metric_level = col_period_level = 0
    if cols_are_multi:
        col_metric_level, col_period_level = _detect_metric_period_levels(stats.columns)
    else:
        capex_col = next(
            (c for c in stats.columns if isinstance(c, str) and "capital" in c.lower()),
            None,
        )
        opex_col = next(
            (c for c in stats.columns
             if isinstance(c, str) and "operational" in c.lower()),
            None,
        )
        if capex_col is None or opex_col is None:
            return None

    from services.study_chain import lifecycle_cost as lc

    base = _base_year(n)
    unserved, mixed = _unserved_carriers(n)
    cells: list[CostCell] = []

    def cell(tech: str, carrier: str, period: Any, parts) -> None:
        try:
            year = int(period) if period is not None else base
        except (TypeError, ValueError):
            year = base
        flags = (f"{lc.UNSERVED_NOT_SEPARATED}:{carrier}",) if carrier in mixed else ()
        cells.append(CostCell(tech, year, years(period) if period is not None else 1.0,
                              tuple(parts), flags))

    def op_term(comp: str, carrier: str) -> str:
        if comp == "Generator" and carrier in unserved:
            return lc.UNSERVED_ENERGY
        return lc.VARIABLE_OPEX

    for idx, row in stats.iterrows():
        row_period = _row_period(idx, idx_is_multi)
        if isinstance(idx, tuple):
            levels = idx[1:] if row_period is not None else idx
            comp = str(levels[0]) if len(levels) >= 1 else ""
            carrier = str(levels[1]) if len(levels) >= 2 else ""
        else:
            comp = str(idx)
            carrier = ""
        # PyPSA emits bare-year "period total" rows alongside the real ones;
        # counting those would double the horizon.
        if not comp or is_period_only(comp):
            continue
        tech = f"{comp}:{carrier}" if carrier else comp

        def fom(period) -> float:
            try:
                key_period = int(period) if period is not None else None
            except (TypeError, ValueError):
                key_period = period
            return fom_lookup.get((comp, carrier, key_period), 0.0)

        if cols_are_multi:
            for col, val in row.items():
                if not isinstance(col, tuple) or len(col) < 2:
                    continue
                metric = col[col_metric_level]
                if not isinstance(metric, str):
                    continue
                ml = metric.lower()
                if "capital" not in ml and "operational" not in ml:
                    continue
                period = col[col_period_level] if row_period is None else row_period
                v = safe_float(val) or 0.0
                if "capital" in ml:
                    cell(tech, carrier, period, [(lc.CAPEX, v), (lc.FIXED_OPEX, fom(period))])
                else:
                    cell(tech, carrier, period, [(op_term(comp, carrier), v)])
        else:
            # Flat columns: PyPSA already aggregated across periods. A row that
            # still carries a period gets that period's years; otherwise the
            # value is a horizon total already.
            cell(tech, carrier, row_period, [
                (lc.CAPEX, safe_float(row[capex_col]) or 0.0),
                (lc.FIXED_OPEX, fom(row_period)),
                (op_term(comp, carrier), safe_float(row[opex_col]) or 0.0),
            ])

    # Edge Investment Case: the commercial terms the solve charged are not in
    # `n.statistics()` (applied for the solve and undone). Same items and
    # weighting as `/results/cost_breakdown`, so the two totals keep agreeing.
    from services.commercial.cost_rows import commercial_cost_terms
    commercial = commercial_cost_terms(n, getattr(cfg, "commercial", None))
    if "demand_record_unreadable" in (commercial.get("flags") or ()):
        # The stored demand charge can't be read: no total rather than one without it. Nothing beside this figure
        # could say that it is incomplete (the solve queue, the status bar, the lifecycle cost).
        return None
    for label, period, cx, ox in commercial["items"]:
        cell(f"commercial:{label}", "", period, [(lc.CAPEX, cx), (lc.VARIABLE_OPEX, ox)])

    # The CO2 price, taken off the network after the solve like the commercial terms
    # (owner decision CO2-TOTAL-1). The penalty for unserved energy stays outside.
    from services.co2_override import co2_cost_items, co2_removal_items
    co2_items = co2_cost_items(n, cfg)
    if co2_items is None:  # its kept price can't be read: no total rather than one without it
        return None
    for carrier, period, v in co2_items:
        cell(f"co2:{carrier}", "", period, [(lc.VARIABLE_OPEX, v)])
    # What the price pays for removed CO2, below 0 (CO2-REMOVAL-1).
    for carrier, period, v in co2_removal_items(n, cfg):
        cell(f"co2_removed:{carrier}", "", period, [(lc.VARIABLE_OPEX, v)])

    return cells
