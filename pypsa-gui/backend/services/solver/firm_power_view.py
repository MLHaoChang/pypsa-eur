"""`read(run)` turns a solved run into the payload of ``GET /api/results/firm_power`` (DC study chain 20,
follow-up (a)): the firm-power facts the solve kept on ``n.meta["firm_power"]`` (`firm_power.add_rows`, then
`firm_power.finish`) per period, and the per-asset cost split (`firm_power.cost_split`).

Read only. `firm_power.finish` writes into the record it reads, so this view never calls it: a solve already
did, and the view only reads what is there. The settings it reports are the ones the solve recorded, never the
project's current settings.

Each period lists the same figures as the sizing loop's result (`sizing_loop_runner.FIRM_POWER_PERIOD_KEYS`)
plus its peak. A figure the record does not hold (a solve that never reached `finish`) is null, and the
period's `unknown` names it.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from services.solver import firm_power as _fp

#: The figures of each period, in the card's column order.
PERIOD_KEYS = (
    "k",
    "peak_mw",
    "solved_firm_mw",
    "loss_assumed_mw",
    "loss_built_mw",
    "forced_by_unbuilt_mw",
    "margin_after_trip_mw",
)


def _periods(rec: dict) -> list[dict[str, Any]]:
    out = []
    for period, per in rec["periods"].items():
        row: dict[str, Any] = {"period": str(period)}
        for key in PERIOD_KEYS:
            row[key] = per.get(key)
        row["unknown"] = [key for key in PERIOD_KEYS if row[key] is None]
        # How `finish` counted the built units, as that solve recorded it (null when it never ran).
        row["built_units_basis"] = per.get("built_units_basis")
        out.append(row)
    return out


def _cost_split(n, cfg) -> dict[str, Any]:
    try:
        return _fp.cost_split(n, cfg)
    except _fp.FirmPowerRefusal as exc:
        # The card words these by code; `refused` keeps the engine's sentence.
        if isinstance(n.snapshots, pd.MultiIndex):
            return {
                "refused": str(exc),
                "code": "cost_split_multi_period",
                "error_kind": "cost_split_multi_period",
            }
        return {
            "refused": str(exc),
            "code": "cost_split_refused",
            "error_kind": "cost_split_refused",
        }


def read(n, cfg) -> dict[str, Any]:
    """The payload for the solved network ``n`` and the config its solve ran with (``ResultsRun.cfg``).

    ``on`` is True when the record is there, False when the solve ran with the rule off, and None when the
    run's config had the rule on but this copy of the network holds no record (``reason`` says so)."""
    meta = getattr(n, "meta", None)
    rec = meta.get(_fp.META_KEY) if isinstance(meta, dict) else None
    out: dict[str, Any] = {"on": False, "reason": None}
    if isinstance(rec, dict):
        out.update(
            on=True,
            basis=rec.get("basis"),
            k_setting=rec.get("k_setting"),
            availability_target=rec.get("availability_target"),
            metric=rec.get("metric"),
            bess_duration_h=rec.get("bess_duration_h"),
            starts_full=rec.get("starts_full"),
            periods=_periods(rec),
        )
    else:
        if _fp.enabled(cfg):
            out.update(on=None, reason="record_missing")
        out["periods"] = None
    out["cost_split"] = _cost_split(n, cfg)
    return out
