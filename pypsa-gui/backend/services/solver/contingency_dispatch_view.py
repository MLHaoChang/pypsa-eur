"""The results view of normal and emergency co-optimisation (DC study chain 26 PR3).

`read(n)` turns the record the solve keeps on ``n.meta["contingency_dispatch"]``
(`services/solver/contingency_dispatch.finish`) into the payload of ``GET /api/results/contingency_dispatch``:
per event, its weight, cost, expected shortfall and whether it was covered, the normal and emergency cost split,
the availability, the resolved inputs and every scope disclosure in full. It reads only; it never solves.

Rules:
- A network without the record (the rule was off, or the run predates DC 26) reads ``on: False``, never zeros.
- Figures are copied as stored, never recomputed, so the split adds up exactly as the solve stored it.
- A stored figure that is not a finite number reads None, never 0.
- A record that is present but not readable reads ``on: True, readable: False`` with the reason, never off.
"""

from __future__ import annotations

import math
from typing import Any

from services.solver.contingency_dispatch import META_KEY

TITLE = "Normal and emergency events"
OFF = (
    "This run planned for normal operation only. Add events under Normal and emergency events in Solver settings, "
    "Network tab, Reliability, then run again."
)
UNREADABLE = "This run's event record cannot be read. Run again to rebuild it."
# One plain label per event kind; any other kind reads as a plain "Event", never its code.
KIND = {
    "grid_loss": "Grid loss",
    "unit_trip": "Unit trip",
    "fuel_interruption": "Fuel interruption",
    "common_cause": "Common-cause group",
}
OTHER_KIND = "Event"
# One plain noun per outaged component, as the SCUC card names them.
ASSET = {"Generator": "Unit", "StorageUnit": "Battery", "Link": "Grid link"}
OTHER_ASSET = "Asset"


def _num(x: Any) -> float | None:
    """A finite number, else None (a missing or unreadable figure is unknown, never 0). A bool is not a number."""
    if isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _flag(x: Any) -> bool | None:
    """A stored bool, else None."""
    return x if isinstance(x, bool) else None


def _outaged(items: Any) -> list[dict[str, str]]:
    out = []
    for it in items or []:
        if isinstance(it, (list, tuple)) and len(it) == 2:
            out.append({"kind": ASSET.get(str(it[0]), OTHER_ASSET), "name": str(it[1])})
    return out


def _list(x: Any) -> list:
    """A stored list, else [] (a string is not read letter by letter, nor a mapping by its keys)."""
    return list(x) if isinstance(x, (list, tuple)) else []


def _event(spec: dict, res: Any) -> dict[str, Any]:
    res = res if isinstance(res, dict) else {}
    kind = str(spec.get("kind"))
    return {
        "name": str(spec.get("name")),
        "kind": kind,
        "kind_label": KIND.get(kind, OTHER_KIND),
        "frequency_per_year": _num(spec.get("frequency_per_year")),
        "duration_h": _num(spec.get("duration_h")),
        "outaged": _outaged(spec.get("outaged")),
        "weight": _num(res.get("weight")),
        "cost": _num(res.get("cost")),
        "covered": _flag(res.get("covered")),
        "served_share": _num(res.get("served_share")),
        "expected_shortfall_mwh_per_yr": _num(res.get("expected_shortfall_mwh_per_yr")),
    }


def read(n) -> dict[str, Any]:
    """The normal and emergency result of the network's last solve. ``on`` is False when that solve had no events."""
    meta = getattr(n, "meta", None)
    rec = meta.get(META_KEY) if isinstance(meta, dict) else None
    if rec is None:
        return {"title": TITLE, "on": False, "message": OFF}
    inputs = rec.get("inputs") if isinstance(rec, dict) else None
    result = rec.get("result") if isinstance(rec, dict) else None
    if not isinstance(inputs, dict) or not isinstance(result, dict):
        return {"title": TITLE, "on": True, "readable": False, "message": UNREADABLE}
    cost = result.get("cost") if isinstance(result.get("cost"), dict) else {}
    per = result.get("scenarios") if isinstance(result.get("scenarios"), dict) else {}
    scope = result.get("scope") if isinstance(result.get("scope"), dict) else {}
    return {
        "title": TITLE,
        "on": True,
        "readable": True,
        "total": _num(result.get("total")),
        "objective": _num(result.get("objective")),
        "normal_cost": _num(cost.get("normal")),
        "emergency_cost": _num(cost.get("emergency")),
        "expected_shortfall_mwh_per_yr": _num(
            result.get("expected_shortfall_mwh_per_yr")
        ),
        "critical_energy_mwh_per_yr": _num(result.get("critical_energy_mwh_per_yr")),
        "time_base_h": _num(result.get("time_base_h")),
        "availability": _num(result.get("availability")),
        "events": [
            _event(s, per.get(s["name"]) if isinstance(s.get("name"), str) else None)
            for s in inputs.get("scenarios") or []
            if isinstance(s, dict)
        ],
        "critical_loads": [str(x) for x in _list(inputs.get("critical_loads"))],
        "voll": _num(inputs.get("voll")),
        "common_cause": _list(inputs.get("common_cause")),
        # Every disclosure in full (GK A (63) D7): no summary, no count.
        "scope": scope,
    }
