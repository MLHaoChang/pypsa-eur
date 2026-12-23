"""
Adequacy metrics over the lost-load capture.

Design: docs/superpowers/specs/2026-08-27-solution-fmea-adequacy-design.md
§§5.1, 6.3. The capture's per-snapshot frame (``lost_load_t``) is unweighted
MW — a power series. Everything TOTALLED from it must go through the
snapshot weights (``period_utils.snapshot_weights``: "generators" column for
energy quantities, "objective" for cost quantities), or representative-
snapshot runs (tsam) under-report by the weight factor — the "~5× too small"
bug class period_utils exists to prevent.
"""
from __future__ import annotations

import math

import pandas as pd


def lost_load_totals(
    ll: pd.DataFrame,
    *,
    energy_weights: pd.Series,
    cost_weights: pd.Series,
    voll: float,
) -> dict[str, float]:
    """
    Weighted totals over an unweighted per-snapshot shed frame
    (snapshot × bus, MW).

    * ``total_mwh`` — Σ over buses of Σ_t shed[t] × energy_weights[t]
    * ``cost_eur``  — the same integral on ``cost_weights`` × ``voll``,
      so it matches what the LP objective actually charged.

    Negative values are LP numerical dust and are clipped to zero, matching
    the capture's historical behaviour. Missing weights reindex to 0 — a
    snapshot outside the weight index contributes nothing rather than
    poisoning the sum with NaN.
    """
    if ll is None or ll.empty:
        return {"total_mwh": 0.0, "cost_eur": 0.0}
    shed = ll.clip(lower=0.0)
    ew = energy_weights.reindex(ll.index).fillna(0.0)
    cw = cost_weights.reindex(ll.index).fillna(0.0)
    total_mwh = float(shed.mul(ew, axis=0).to_numpy().sum())
    cost_eur = float(shed.mul(cw, axis=0).to_numpy().sum()) * float(voll)
    return {"total_mwh": total_mwh, "cost_eur": cost_eur}


# The canonical shed-hours definition (spec §5.1). Deliberately an argument,
# not a buried constant: LP solutions carry ~1e-9 numerical dust that must
# not count as a loss-of-load hour, but callers with a stricter or looser
# notion of "shedding" (e.g. a regulator's de-minimis) get to say so.
DEFAULT_SHED_THRESHOLD_MW = 1e-3


def shed_hours(
    ll: pd.DataFrame,
    *,
    weights: pd.Series,
    threshold_mw: float = DEFAULT_SHED_THRESHOLD_MW,
) -> dict:
    """
    Weighted count of loss-of-load hours over an unweighted per-snapshot shed
    frame (snapshot × bus, MW): the sum of snapshot weights over snapshots
    where TOTAL shed power (summed across the frame's columns, negatives
    clipped as LP dust) exceeds ``threshold_mw``.

    This is the reported reliability number that stays informative under a
    binding energy cap (spec §5.1): achieved ENS ≈ the cap by construction,
    but the same MWh can land as one long event or many short ones —
    shed-hours tells them apart. Column scope is the CALLER's decision
    (``electrical_columns`` for the electricity-only target scope).

    Returns ``{"total": float, "by_period": {period: float}}`` — the period
    split mirrors the other capture consumers: MultiIndex level 0, or the
    single bucket ``"ALL"`` for a flat index.
    """
    if ll is None or ll.empty:
        return {"total": 0.0, "by_period": {}}
    total_shed = ll.clip(lower=0.0).sum(axis=1)
    w = weights.reindex(ll.index).fillna(0.0)
    counted = w.where(total_shed > threshold_mw, 0.0)
    if isinstance(ll.index, pd.MultiIndex):
        # Keep every period, zeros included — a period with no shed hours is
        # information, not absence.
        by_period = {
            int(p): float(v)
            for p, v in counted.groupby(ll.index.get_level_values(0)).sum().items()
        }
    else:
        by_period = {"ALL": float(counted.sum())}
    return {"total": float(counted.sum()), "by_period": by_period}


def electrical_columns(n, columns) -> list[str]:
    """
    The subset of ``columns`` whose carrier classifies as electrical — the
    electricity-only target scope of spec §4.3.

    Columns may be **Load ids** (P6(b) per-Load capture) or **bus ids** of a
    legacy capture; for names that are buses use ``electrical_buses``. Load
    columns use ``loads.carrier`` when set, otherwise the Load's bus carrier.
    Bus columns use ``buses.carrier``.
    Classifier is ``_canonical_load_carrier_key`` (AC aliases and blank →
    "electrical"), matching the load-scaling machinery.

    A column with NO matching Load or bus is KEPT: the metric must not
    silently drop shed energy it cannot classify.
    """
    # Lazy import — solver_service is a 5,800-line module and pulls the whole
    # solver stack; metrics must stay importable in isolation.
    from services.solver_service import _canonical_load_carrier_key

    buses = getattr(n, "buses", None)
    loads = getattr(n, "loads", None)
    out = []
    for col in columns:
        # Prefer Load identity (P6b capture columns).
        if loads is not None and not loads.empty and col in loads.index:
            raw = None
            if "carrier" in loads.columns:
                raw = loads.at[col, "carrier"]
            if raw is None or (isinstance(raw, float) and pd.isna(raw)) or str(raw).strip() == "":
                bus = str(loads.at[col, "bus"]) if "bus" in loads.columns else None
                if (
                    bus is not None
                    and buses is not None
                    and bus in buses.index
                    and "carrier" in getattr(buses, "columns", [])
                ):
                    raw = buses.at[bus, "carrier"]
            if _canonical_load_carrier_key(raw) == "electrical":
                out.append(col)
            continue
        out += electrical_buses(n, [col])
    return out


def electrical_buses(n, names) -> list[str]:
    """
    The subset of the BUSES ``names`` whose carrier classifies as electrical,
    by the rule of ``electrical_columns``, which is for load columns: a load
    may be called like a bus and says nothing about it (E4-50).

    A name with no matching bus is KEPT, as there.
    """
    from services.solver_service import _canonical_load_carrier_key

    buses = getattr(n, "buses", None)
    if buses is None or "carrier" not in getattr(buses, "columns", []):
        return list(names)
    return [b for b in names
            if b not in buses.index or _canonical_load_carrier_key(buses.at[b, "carrier"]) == "electrical"]


# ── time basis ────────────────────────────────────────────────────────────
#
# LOLE and EUE are per-YEAR quantities by convention, and every reliability
# standard is written that way — GB's 3 h/yr, ACER's 3–8 h/yr. But the LP and
# the COPT both sum over whatever horizon the model actually spans, weighted
# by `snapshot_weightings`. Those two coincide ONLY when the weights sum to a
# year.
#
# `time_basis` used to be the hardcoded string "hours_per_year" at both call
# sites, so an identical label went onto 80.86 (hours per WEEK, a 168 h
# horizon at default weightings) and onto 4216.05 (the same system genuinely
# annualised). The arithmetic was right in both cases — LOLE scales by exactly
# Σ(weights) — but the label asserted a basis the number did not have, and the
# error runs in the dangerous direction: a horizon shorter than a year makes
# the system look FAR more reliable than it is. Read against a 3 h/yr
# standard, 80.86 "h/yr" is 27× too lax when the truth is ~1400×.
#
# Deriving the label does not decide whether the NUMBER should be annualised
# for the user — that is a product question, deliberately left open. It only
# stops the report claiming an annual basis it cannot support.

HOURS_PER_YEAR = 8760.0

# ±2%: a 52.142857-weighted representative week lands on 8760.0 exactly, and
# a 365-day year of hourly snapshots is 8760 on the nose. The tolerance is for
# leap years (8784, +0.27%) and for the rounding a user does by hand when
# setting weights, not for waving through a half-year horizon.
NYEARS_TOLERANCE = 0.02


def horizon_years(n, column: str = "generators", sns=None) -> float:
    """
    How much modelled time the horizon represents, in years: Σ(snapshot
    weights) / 8760. Uses the same weighting basis as every other total
    (`period_utils.snapshot_weights`), including the per-period `years`
    multiplier — omitting that is the "~5× too small" bug class that module
    exists to prevent.

    Returns 0.0 rather than raising when the network has no snapshots: a
    caller assembling a report must still be able to label its (empty)
    numbers.
    """
    from services import period_utils as _period_utils

    try:
        w = _period_utils.snapshot_weights(n, column, sns=sns)
    except Exception:                                         # noqa: BLE001
        return 0.0
    try:
        total = float(w.sum())
    except (TypeError, ValueError):
        return 0.0
    if not (total == total and total not in (float("inf"), float("-inf"))):
        return 0.0
    return total / HOURS_PER_YEAR


def criticality_scale(nyears: float) -> tuple[float, str]:
    """
    The factor that turns a horizon's ΔEUE·VoLL into a per-YEAR criticality,
    and the basis to state beside it (ticket LC-30). Occurrence is annual
    (events per year, ``occurrence.py``), so criticality must be too, or severity = criticality /
    occurrence mixes a per-horizon numerator with a per-year denominator.

    ``1/nyears`` when the horizon has length; an empty or unreadable horizon
    is left unscaled and says ``"per_horizon"`` rather than guessing.
    """
    if nyears > 0 and math.isfinite(nyears):
        return 1.0 / nyears, "annualised"
    return 1.0, "per_horizon"


#: C#14: what a failure mode's ``delta_eue_mwh`` is (its ``delta_eue_basis``).
DELTA_EUE_EXPECTED_PER_YEAR = "expected_per_year"
DELTA_EUE_EXPECTED_PER_HORIZON = "expected_per_horizon"
#: A class-B row saved before C#14: its ΔEUE was the damage of the outage held
#: for the whole horizon, not an expectation.
DELTA_EUE_FULL_HORIZON_LEGACY = "full_horizon_legacy"


def delta_eue_basis(nyears: float, *, annualised: bool) -> str:
    """
    What a failure mode's ``delta_eue_mwh`` is (C#14): the expected unserved
    energy it adds, ``"expected_per_year"`` when the figure was scaled to a
    year (``annualised``) or the horizon is one year long, else
    ``"expected_per_horizon"`` (an unscaled figure over a longer or shorter
    horizon, whose length is the row's ``horizon_years``).
    """
    if annualised or (math.isfinite(nyears) and math.isclose(nyears, 1.0)):
        return DELTA_EUE_EXPECTED_PER_YEAR
    return DELTA_EUE_EXPECTED_PER_HORIZON


def resolve_time_basis(nyears: float) -> str:
    """
    ``"hours_per_year"`` only when the horizon really is a year; otherwise
    ``"hours_per_horizon"``, which is what the number actually is.

    Never guesses in the user's favour: an unknown or zero horizon reports
    per-horizon, because claiming an annual basis is the failure that lets a
    number be compared to a statutory standard it has no relation to.
    """
    if nyears > 0 and abs(nyears - 1.0) <= NYEARS_TOLERANCE:
        return "hours_per_year"
    return "hours_per_horizon"
