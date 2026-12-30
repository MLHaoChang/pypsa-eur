# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Does the site carry its critical load for ``sustained_h`` without the grid,
from each hour of the stored dispatch? (integrated design, issue 50)

The plan holds this with its ride-through row (``Island-deficit``,
``Island-power``, ``Island-energy``), and only where it holds reserves. This
reads the stored dispatch and asks it again, hour by hour, for the scenarios
that open the tie of a live site: ``seamless`` and ``planned``. The dead-bus
start (``ups_bridged``) is E4's, in ``frequency.py``.

The plan's writer states, per hour of I3a's tables:

* ``outage_lacks_mw``: the critical load and the island's losses beyond the
  gensets in service with ``genset_redundancy_n`` of the largest units out;
* ``outage_bridge_mwh``: what grid-forming batteries give while the gensets
  start, ``max(ΔP⁺, 0)·(start_s + sync_s)/3600`` (``seamless`` only), and each
  such battery's share of it (``outage_bridge_share``);
* per ride-through battery, ``outage_mwh``: what it can deliver from e(t−1)
  above its lowest level, and ``outage_mw``: its rating in the hour.

The plan's row counts the batteries together; here each one gives only what its
own energy and rating allow. So a plan can hold the row and fail here, and the
result says so (``cause``).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

#: The rule the results are made under; a run made under another is out of date.
RULE = "outage-1"
#: The scenarios this check judges.
SCENARIOS = ("seamless", "planned")
#: Tolerance on a shortfall, MW and MWh.
TOL = 1e-6

PASS, FAIL, NOT_JUDGED, DOES_NOT_APPLY = "pass", "fail", "not judged", "does not apply"
#: ``cause`` of a failure that the batteries counted together would not show.
ONE_BATTERY = (
    "one battery runs empty or is at its rating while the others still hold energy"
)

COLUMNS = (
    "period",
    "hour",
    "scenario",
    "verdict",
    "mw_short",
    "mwh_short",
    "start_mwh",
    "window_h",
    "cause",
    "why",
)


def give(energy, power, need: float, dt: float):
    """
    What each battery gives (MWh) of ``need`` MWh in one step of ``dt`` h:
    battery i gives ``clip(e_i − z·p_i, 0, min(p_i·dt, e_i))``, with one level
    z (hours) for all such that the sum is the need, or all they can. The ones
    that would last longest at their rating give first, which leaves the most
    batteries able to give in the steps after.
    """
    energy, power = np.asarray(energy, float), np.asarray(power, float)
    most = np.clip(np.minimum(power * dt, energy), 0.0, None)
    if need <= 0.0:
        return np.zeros(len(energy))
    if most.sum() <= need:
        return most
    live = power > 0
    levels = np.unique(
        np.concatenate(
            [energy[live] / power[live], (energy[live] - most[live]) / power[live]]
        )
    )

    def at(z):
        return np.clip(energy - z * power, 0.0, most)

    # The sum falls as z rises and is linear between two levels.
    total = np.array([at(z).sum() for z in levels])
    i = int(
        np.searchsorted(-total, -need, side="right")
    )  # the first level that gives less than the need
    lo, hi = levels[i - 1], levels[i]
    share = (total[i - 1] - need) / (total[i - 1] - total[i])
    return at(lo + share * (hi - lo))


def _window(need, power, energy, bridge, shares, dt):
    """
    ``(mw_short, mwh_short)`` of one window: ``need`` MW per step, ``power``
    MW per step and battery, ``energy`` MWh per battery at its start, of which
    the start takes ``bridge`` MWh by ``shares``.
    """
    energy = np.array(energy, float)
    taken = np.minimum(shares * bridge, energy)
    energy = energy - taken
    mwh = float(bridge - taken.sum())
    mw = 0.0
    for d, p in zip(need, power):
        mw = max(mw, float(d - p.sum()))
        out = give(energy, p, float(d) * dt, dt)
        energy = energy - out
        mwh += float(d) * dt - float(out.sum())
    return (mw if mw > TOL else 0.0), (mwh if mwh > TOL else 0.0)


def _one(need, power, energy, bridge, shares, dt) -> dict:
    """
    The verdict of one window. An unknown value (NaN) is first given its
    kindest reading: a failure that stands even so is a failure; without one,
    the hour is not judged, unless the window needs nothing at all.
    """
    unknown = [
        np.isnan(x).any() for x in (need, power, energy, np.array([bridge]), shares)
    ]
    if not unknown[0] and not unknown[3] and not need.any() and bridge <= 0.0:
        return {"verdict": PASS, "mw_short": 0.0, "mwh_short": 0.0}
    n = len(energy)
    d = np.nan_to_num(need, nan=0.0)
    b = 0.0 if math.isnan(bridge) else bridge
    plenty = 1e6 * (1.0 + float(d.sum()) * dt + b)
    p = np.where(np.isnan(power), plenty, power)
    e = np.where(np.isnan(energy), plenty, energy)
    if np.isnan(shares).any():
        shares, b = np.zeros(n), 0.0
    mw, mwh = _window(d, p, e, b, shares, dt)
    if not n:  # no battery: all that is needed is missing
        mw, mwh = float(max(d.max(), 0.0)), float(d.sum() * dt + b)
    if mw > TOL or mwh > TOL:
        cause = None
        together = (
            d.max() <= p.sum(axis=1).min() + TOL and d.sum() * dt + b <= e.sum() + TOL
        )
        if n > 1 and together:
            cause = ONE_BATTERY
        return {"verdict": FAIL, "mw_short": mw, "mwh_short": mwh, "cause": cause}
    if any(unknown):
        names = (
            "the load beyond the gensets",
            "a battery's rating",
            "a battery's stored energy",
            "the energy for the start",
            "a battery's share of the start",
        )
        return {
            "verdict": NOT_JUDGED,
            "why": " and ".join(t for t, u in zip(names, unknown) if u)
            + " is not known",
        }
    return {"verdict": PASS, "mw_short": 0.0, "mwh_short": 0.0}


def outage_check(
    island_hourly, island_unit_hourly, *, sustained_h: float, tie_open=frozenset()
) -> pd.DataFrame:
    """
    ``COLUMNS``, one row per (period, hour, scenario) of the hourly table
    whose scenario is ``seamless`` or ``planned``. Every hour is judged itself:
    nothing is taken from a chosen or an alike hour.

    A window runs ``sustained_h`` from the hour, over the period's end to its
    start where every ride-through battery is cyclic (``outage_wraps``), else
    it stops there and ``window_h`` says how long it was. An hour with the tie
    open already runs without the grid in the plan: it does not apply.
    """
    rows = []
    batteries = island_unit_hourly[
        island_unit_hourly["outage_mw"].notna()
        | island_unit_hourly["outage_mwh"].notna()
        | island_unit_hourly["outage_bridge_share"].notna()
    ]
    ih = island_hourly[island_hourly["scenario"].isin(SCENARIOS)]
    for (period, scenario), table in ih.groupby(["period", "scenario"], sort=True):
        table = table.sort_values("hour")
        hours = [int(h) for h in table["hour"]]
        lacks = table["outage_lacks_mw"].to_numpy(float)
        bridge = table["outage_bridge_mwh"].to_numpy(float)
        dt = float(table["outage_step_h"].iloc[0])
        wraps = table["outage_wraps"].iloc[0]
        rows_of = batteries[batteries["period"] == period]
        ids = sorted(rows_of["unit_id"].unique())

        def per_hour(column, rows_of=rows_of, ids=ids, hours=hours):
            wide = rows_of.pivot(index="hour", columns="unit_id", values=column)
            return wide.reindex(index=hours, columns=ids).to_numpy(float)

        energy, power, share = (
            per_hour("outage_mwh"),
            per_hour("outage_mw"),
            per_hour("outage_bridge_share"),
        )
        share = np.where(np.isnan(share) & ~np.isnan(power), 0.0, share)
        steps = sustained_h / dt if dt > 0 else math.nan
        whole = (
            math.isfinite(steps)
            and abs(steps - round(steps)) < 1e-9
            and 0 < round(steps) <= len(hours)
        )
        for t, hour in enumerate(hours):
            base = {"period": int(period), "hour": hour, "scenario": scenario}
            if (int(period), hour) in tie_open:
                rows.append(
                    {**base, "verdict": DOES_NOT_APPLY, "why": "the connection is open"}
                )
                continue
            if not whole or math.isnan(float(wraps)):
                rows.append(
                    {
                        **base,
                        "verdict": NOT_JUDGED,
                        "why": "the time asked is not a whole number of the plan's steps within the period",
                    }
                )
                continue
            idx = np.arange(t, t + round(steps))
            idx = idx % len(hours) if float(wraps) else idx[idx < len(hours)]
            b = float(bridge[t])
            row = _one(lacks[idx], power[idx], energy[t], b, share[t], dt)
            rows.append({**base, **row, "start_mwh": b, "window_h": len(idx) * dt})
    return pd.DataFrame(rows, columns=list(COLUMNS))


def by_hour(results) -> dict:
    """
    ``{(period, hour): result}``: of the scenarios of an hour, the failing
    one with the most missing, else one not judged, else the first.
    """
    rank = {FAIL: 3, NOT_JUDGED: 2, PASS: 1, DOES_NOT_APPLY: 0}
    out = {}
    for r in results.to_dict("records"):
        key = int(r["period"]), int(r["hour"])
        score = (rank[r["verdict"]], _num(r["mwh_short"]), _num(r["mw_short"]))
        if key not in out or score > out[key][0]:
            out[key] = (score, r)
    return {key: r for key, (_, r) in out.items()}


def _num(v) -> float:
    return 0.0 if v is None or v != v else float(v)
