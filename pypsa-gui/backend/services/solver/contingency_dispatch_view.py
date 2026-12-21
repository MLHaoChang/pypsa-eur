"""The results view of normal and emergency co-optimisation (DC study chain 26 PR3).

`read(n)` turns the record the solve keeps on ``n.meta["contingency_dispatch"]``
(`services/solver/contingency_dispatch.finish`) into the payload of ``GET /api/results/contingency_dispatch``:
per event, its weight, cost, expected shortfall and whether it was covered, the normal and emergency cost split,
the availability, the resolved inputs and every scope disclosure in full. It reads only; it never solves.

Rules:
- A network without the record (the rule was off, or the run predates DC 26) reads ``on: False``, never zeros.
- Figures are copied as stored, never recomputed, so the split adds up exactly as the solve stored it.
- A record read back from a saved network is file content (GK B (109) D2): only the known keys go out, each
  type-checked. A figure that is not a finite number reads None, never 0; a text that is not text reads None;
  texts and lists are capped; unknown keys are dropped. A list cut at its cap sets ``truncated``.
- A record that is present but not readable reads ``on: True, readable: False`` with the reason, never off.
- The stored disclosures go out as stored (``scope``) and, for people, as plain sentences (``disclosures``, the
  not-modelled ``not_modelled`` lists), one per known key, each served only while its stored text is there
  (UX (57), DC 26 PR4). A list that can be cut also serves its stored length, so a page can say "the first N of M".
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
# One plain label per event kind; any other kind reads as a plain "Event" and kind None, never its code.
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
# The stored disclosures (`contingency_dispatch.result()["scope"]`): the texts, and the per-component lists.
SCOPE_TEXTS = ("coverage", "normal_stage", "network", "time_base")
NOT_MODELLED = "not_modelled_not_credited"
NOT_MODELLED_COMPONENTS = ("Store", "Link")
# The plain sentence for each stored disclosure text (DC 26 PR4): the page shows these, never the engine's words.
SENTENCES = {
    "coverage": (
        "An event counts as covered only when building enough backup costs less than the lost load it avoids, "
        "at this run's value of lost load."
    ),
    "normal_stage": "Normal operation is costed for the whole year; each event's cost is added on top.",
    "network": "Network flows are not modelled during an event; the site is treated as one node.",
    "time_base": "Energy figures are over the run's {hours}modelled hours; they are per year only when that is 8,760 h.",
}
# What each not-modelled list holds, in plain words (batteries are dispatched in events; these are not).
NOT_MODELLED_LABELS = {
    "Store": "Energy stores not modelled during events and given no credit",
    "Link": "Connections other than grid imports not modelled during events and given no credit",
}
# Caps: a name as the schema's (80), a disclosure text, the events as the schema's list (20), any other list.
NAME_CAP = 80
TEXT_CAP = 2000
MAX_EVENTS = 20
LIST_CAP = 500


def _num(x: Any) -> float | None:
    """A finite stored number, else None (missing or unreadable is unknown, never 0). A bool or text is not one."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    try:
        v = float(x)
    except OverflowError:  # an int beyond float range, as json.loads gives for 10**400
        return None
    return v if math.isfinite(v) else None


def _flag(x: Any) -> bool | None:
    """A stored bool, else None."""
    return x if isinstance(x, bool) else None


def _text(x: Any, cap: int = NAME_CAP) -> str | None:
    """Stored text cut to ``cap``, else None."""
    return x[:cap] if isinstance(x, str) else None


class _Cut:
    """Lists cut to their cap, remembered so the payload can say so."""

    def __init__(self) -> None:
        self.truncated = False

    def items(self, x: Any, cap: int = LIST_CAP) -> list:
        """A stored list (a string is not read letter by letter, nor a mapping by its keys), cut to ``cap``."""
        if not isinstance(x, (list, tuple)):
            return []
        if len(x) > cap:
            self.truncated = True
        return list(x[:cap])

    def names(self, x: Any) -> list[str]:
        return [t for t in (_text(v) for v in self.items(x)) if t is not None]


def _total(x: Any) -> int:
    """The stored length of a list, before any cap: 0 for anything that is not a list."""
    return len(x) if isinstance(x, (list, tuple)) else 0


def _outaged(items: list) -> list[dict[str, str]]:
    out = []
    for it in items:
        if isinstance(it, (list, tuple)) and len(it) == 2 and isinstance(it[1], str):
            kind = (
                ASSET.get(it[0], OTHER_ASSET) if isinstance(it[0], str) else OTHER_ASSET
            )
            out.append({"kind": kind, "name": it[1][:NAME_CAP]})
    return out


def _event(spec: dict, res: Any, cut: _Cut) -> dict[str, Any]:
    res = res if isinstance(res, dict) else {}
    raw = spec.get("kind")
    kind = raw if isinstance(raw, str) and raw in KIND else None
    return {
        "name": _text(spec.get("name")),
        "kind": kind,
        "kind_label": KIND.get(kind, OTHER_KIND),
        "frequency_per_year": _num(spec.get("frequency_per_year")),
        "duration_h": _num(spec.get("duration_h")),
        "outaged": _outaged(cut.items(spec.get("outaged"))),
        "outaged_total": _total(spec.get("outaged")),
        "weight": _num(res.get("weight")),
        "cost": _num(res.get("cost")),
        "covered": _flag(res.get("covered")),
        "served_share": _num(res.get("served_share")),
        "expected_shortfall_mwh_per_yr": _num(res.get("expected_shortfall_mwh_per_yr")),
    }


def _source(src: Any, cut: _Cut) -> dict[str, Any] | None:
    """One common-cause source (`contingency_dispatch.resolve`): the group, its beta, and each member's f and D."""
    if not isinstance(src, dict):
        return None
    members = src.get("members") if isinstance(src.get("members"), dict) else {}
    named = [k for k in members if isinstance(k, str)]
    keys = cut.items(named)
    return {
        "group": _text(src.get("group")),
        "beta": _num(src.get("beta")),
        "members": {
            k[:NAME_CAP]: [_num(v) for v in members[k][:2]]
            if isinstance(members[k], (list, tuple))
            else []
            for k in keys
        },
        "members_total": len(named),
    }


def _scope(scope: Any, cut: _Cut) -> dict[str, Any]:
    """The disclosures in full: each known text, and the not-modelled lists by component."""
    scope = scope if isinstance(scope, dict) else {}
    out: dict[str, Any] = {k: _text(scope.get(k), TEXT_CAP) for k in SCOPE_TEXTS}
    nm = scope.get(NOT_MODELLED) if isinstance(scope.get(NOT_MODELLED), dict) else {}
    out[NOT_MODELLED] = {c: cut.names(nm.get(c)) for c in NOT_MODELLED_COMPONENTS}
    return out


def _disclosures(scope: dict[str, Any], time_base_h: float | None) -> dict[str, str | None]:
    """The plain sentence for each stored disclosure that is there; None for one that is not."""
    hours = f"{time_base_h:,.0f} " if time_base_h is not None else ""
    return {
        k: SENTENCES[k].format(hours=hours) if scope.get(k) else None
        for k in SCOPE_TEXTS
    }


def _not_modelled(scope: Any) -> list[dict[str, Any]]:
    """Each not-modelled list with its plain label, its names (capped) and its stored length."""
    scope = scope if isinstance(scope, dict) else {}
    nm = scope.get(NOT_MODELLED) if isinstance(scope.get(NOT_MODELLED), dict) else {}
    cut = _Cut()
    return [
        {
            "component": c,
            "label": NOT_MODELLED_LABELS[c],
            "names": cut.names(nm.get(c)),
            "total": _total(nm.get(c)),
        }
        for c in NOT_MODELLED_COMPONENTS
    ]


def read(n) -> dict[str, Any]:
    """The normal and emergency result of the network's last solve. ``on`` is False when that solve had no events."""
    meta = getattr(n, "meta", None)
    rec = meta.get(META_KEY) if isinstance(meta, dict) else None
    if rec is None:
        return {"title": TITLE, "on": False, "message": OFF}
    inputs = rec.get("inputs") if isinstance(rec, dict) else None
    result = rec.get("result") if isinstance(rec, dict) else None
    specs = inputs.get("scenarios") if isinstance(inputs, dict) else None
    if (
        not isinstance(inputs, dict)
        or not isinstance(result, dict)
        or (specs is not None and not isinstance(specs, (list, tuple)))
        or (isinstance(specs, (list, tuple)) and len(specs) > MAX_EVENTS)
    ):
        return {"title": TITLE, "on": True, "readable": False, "message": UNREADABLE}
    cost = result.get("cost") if isinstance(result.get("cost"), dict) else {}
    per = result.get("scenarios") if isinstance(result.get("scenarios"), dict) else {}
    cut = _Cut()
    events = [
        _event(s, per.get(s["name"]) if isinstance(s.get("name"), str) else None, cut)
        for s in cut.items(specs)
        if isinstance(s, dict)
    ]
    sources = [
        x
        for x in (_source(s, cut) for s in cut.items(inputs.get("common_cause")))
        if x is not None
    ]
    out = {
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
        "events": events,
        "critical_loads": cut.names(inputs.get("critical_loads")),
        "critical_loads_total": _total(inputs.get("critical_loads")),
        "voll": _num(inputs.get("voll")),
        "common_cause": sources,
        "common_cause_total": _total(inputs.get("common_cause")),
        # Every disclosure in full (GK A (63) D7): no summary, no count.
        "scope": _scope(result.get("scope"), cut),
        "not_modelled": _not_modelled(result.get("scope")),
    }
    out["disclosures"] = _disclosures(out["scope"], out["time_base_h"])
    out["truncated"] = cut.truncated
    return out
