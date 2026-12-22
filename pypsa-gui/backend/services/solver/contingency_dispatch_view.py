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
  not-modelled ``not_modelled`` lists; UX (57), DC 26 PR4). A sentence is served only while the stored text is
  exactly the engine's (``ENGINE_TEXTS``): any other text gets None, so the page shows the stored words rather
  than a sentence they may no longer say (GK B (110) P7).
- A list keeps its readable items only (a malformed member is dropped, and not counted), cut to its cap, and
  serves how many readable items it holds, so ``shown <= total`` and a page can say "the first N of M";
  ``truncated`` is True exactly when some list shows fewer than its total (P9).
"""

from __future__ import annotations

import math
from typing import Any

from services.solver import contingency_dispatch as _cd
from services.solver.contingency_dispatch import (
    DISPATCH_KINDS,
    HOURS_PER_YEAR,
    META_KEY,
)

TITLE = "Normal and emergency events"
OFF = (
    "This run planned for normal operation only. Add events under Normal and emergency events in Solver settings, "
    "Network tab, Reliability, then run again."
)
UNREADABLE = "This run's event record cannot be read. Run again to rebuild it."
# Per event, when there is no dispatch to chart (DC 27 PR1). A run stored before the series were recorded has none.
DISPATCH_NOT_RECORDED = (
    "The event's dispatch was not recorded for this run. Run again to record it."
)
DISPATCH_UNREADABLE = (
    "The event's dispatch record cannot be read. Run again to rebuild it."
)
DISPATCH_TOO_LARGE = (
    "The event's dispatch was too large to keep for this run: no hour of it was stored."
)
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
# The engine's stored disclosure texts (`contingency_dispatch.result()["scope"]`), which the sentences below
# restate; `test_contingency_dispatch_view` pins them to what the engine stores, so a change there fails it.
ENGINE_TEXTS = {
    "coverage": (
        "economic: a scenario is covered only while its share of the year × weighted hours × voll "
        "exceeds the avoided capacity and running cost"
    ),
    "normal_stage": "costed for the full year; event hours are costed on top of normal operation",
    "network": "copper plate: no network flows in the corrective dispatch",
    "time_base": "energy figures are over time_base_h; per year only when it is "
    f"{HOURS_PER_YEAR:.0f} h",
}
# The plain sentence for each engine text (DC 26 PR4): the page shows these, never the engine's words.
SENTENCES = {
    "coverage": (
        "An event counts as covered only when building enough backup costs less than the lost load it avoids, "
        "at this run's value of lost load."
    ),
    "normal_stage": "Normal operation is costed for the whole year; each event's cost is added on top.",
    "network": "Network flows are not modelled during an event; the site is treated as one node.",
    # Resolved by `_time_base` against the served time base (UX (57)): per year at 8,760 h, else over N hours.
    "time_base": "Energy figures are over the run's modelled hours; they are per year only when that is 8,760 h.",
}
TIME_BASE_YEAR = "Energy figures are per year ({hours} modelled hours)."
TIME_BASE_OTHER = (
    "Energy figures are over the run's {hours} modelled hours, not a full year."
)
# What each not-modelled list holds, in plain words, after `contingency_dispatch.not_modelled`: every Store, and
# every Link that `participants` leaves out, i.e. any link but an active grid import (batteries are dispatched).
NOT_MODELLED_LABELS = {
    "Store": "Energy stores not modelled during events and given no credit",
    "Link": "Connections other than active grid imports not modelled during events and given no credit",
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

    def take(self, readable: list, cap: int = LIST_CAP) -> tuple[list, int]:
        """Readable items cut to ``cap``, and how many readable items there are."""
        if len(readable) > cap:
            self.truncated = True
        return readable[:cap], len(readable)

    def names_total(self, x: Any) -> tuple[list[str], int]:
        """A stored list of names: its readable texts, cut to the cap, and how many there are."""
        return self.take([t for t in (_text(v) for v in _listed(x)) if t is not None])

    def names(self, x: Any) -> list[str]:
        return self.names_total(x)[0]


def _listed(x: Any) -> list:
    """A stored list, or [] for anything else (a string is not read letter by letter)."""
    return list(x) if isinstance(x, (list, tuple)) else []


def _outaged(items: list) -> list[dict[str, str]]:
    out = []
    for it in items:
        if isinstance(it, (list, tuple)) and len(it) == 2 and isinstance(it[1], str):
            kind = (
                ASSET.get(it[0], OTHER_ASSET) if isinstance(it[0], str) else OTHER_ASSET
            )
            out.append({"kind": kind, "name": it[1][:NAME_CAP]})
    return out


def _checked_dispatch(x: Any) -> dict[str, Any] | None:
    """An event's stored dispatch series (DC 27 PR1), re-checked; None when it cannot be read.

    Sign of ``mw``, per kind: the engine stores every value at or above 0 (generator output, storage discharge,
    import delivered at the site, shed); stage 2 has no charging variable. A negative stored value (storage
    charging, should it be stored) goes out unchanged. An unreadable value is None, never 0.

    ``shown`` is the number of stored snapshots. ``total`` is the stored true count, or None when it is missing,
    not an integer or below ``shown``. ``truncated`` (the window is cut) is true when shown < total, when total is
    unknown, or when the record says so. A malformed series is dropped: ``series_total`` counts every stored series
    and ``series_dropped`` the dropped ones; ``null_values`` counts None values. ``complete`` is true only for an
    uncut window with no dropped series and no None value. No stored series, or none readable, is unreadable; so is
    a block over ``MAX_DISPATCH_POINTS`` points or with more stored snapshots or series than that (never cut again).
    """
    if not isinstance(x, dict):
        return None
    snaps, raw = x.get("snapshots"), x.get("series")
    cap = _cd.MAX_DISPATCH_POINTS
    if not isinstance(snaps, (list, tuple)) or not isinstance(raw, (list, tuple)):
        return None
    if len(snaps) > cap or len(raw) > cap:
        return None
    if not all(isinstance(t, str) for t in snaps):
        return None
    shown = len(snaps)
    series = []
    for s in raw:
        if not isinstance(s, dict):
            continue
        kind, carrier, mw = s.get("kind"), s.get("carrier"), s.get("mw")
        if not isinstance(kind, str) or kind not in DISPATCH_KINDS:
            continue
        if not isinstance(carrier, str):
            continue
        if not isinstance(mw, (list, tuple)) or len(mw) != shown:
            continue
        series.append(
            {"kind": kind, "carrier": carrier[:NAME_CAP], "mw": [_num(v) for v in mw]}
        )
    if not series:
        return None
    if len(series) * shown > cap:
        return None
    stored = x.get("total")
    total = (
        stored
        if isinstance(stored, int) and not isinstance(stored, bool) and stored >= shown
        else None
    )
    truncated = total is None or shown < total or x.get("truncated") is True
    dropped = len(raw) - len(series)
    nulls = sum(v is None for s in series for v in s["mw"])
    return {
        "snapshots": [t[:NAME_CAP] for t in snaps],
        "period": _text(x.get("period")),
        "note": _text(x.get("note"), TEXT_CAP),
        "series": series,
        "total": total,
        "shown": shown,
        "truncated": truncated,
        "series_total": len(raw),
        "series_dropped": dropped,
        "null_values": nulls,
        "complete": not truncated and dropped == 0 and nulls == 0,
    }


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
        **dict(
            zip(
                ("outaged", "outaged_total"),
                cut.take(_outaged(_listed(spec.get("outaged")))),
            )
        ),
        "weight": _num(res.get("weight")),
        "cost": _num(res.get("cost")),
        "covered": _flag(res.get("covered")),
        "served_share": _num(res.get("served_share")),
        "expected_shortfall_mwh_per_yr": _num(res.get("expected_shortfall_mwh_per_yr")),
        **_dispatch_of(res),
    }


def _dispatch_of(res: dict) -> dict[str, Any]:
    """The event's ``dispatch`` and, when there is nothing to draw, the named reason in ``dispatch_message``
    (not recorded, unreadable, too large to keep); the message is None only when hours are served."""
    if "dispatch" not in res:
        return {"dispatch": None, "dispatch_message": DISPATCH_NOT_RECORDED}
    got = _checked_dispatch(res["dispatch"])
    if got is not None and got["shown"] == 0:
        # Nothing to draw: too large to keep only when the run had snapshots; otherwise the record is broken.
        if got["total"] is not None and got["total"] > 0:
            return {"dispatch": got, "dispatch_message": DISPATCH_TOO_LARGE}
        got = None
    if got is None:
        return {"dispatch": None, "dispatch_message": DISPATCH_UNREADABLE}
    return {"dispatch": got, "dispatch_message": None}


def _source(src: Any, cut: _Cut) -> dict[str, Any] | None:
    """One common-cause source (`contingency_dispatch.resolve`): the group, its beta, and each member's f and D."""
    if not isinstance(src, dict):
        return None
    members = src.get("members") if isinstance(src.get("members"), dict) else {}
    keys, named = cut.take([k for k in members if isinstance(k, str)])
    return {
        "group": _text(src.get("group")),
        "beta": _num(src.get("beta")),
        "members": {
            k[:NAME_CAP]: [_num(v) for v in members[k][:2]]
            if isinstance(members[k], (list, tuple))
            else []
            for k in keys
        },
        "members_total": named,
    }


def _scope(scope: Any, cut: _Cut) -> dict[str, Any]:
    """The disclosures in full: each known text, and the not-modelled lists by component."""
    scope = scope if isinstance(scope, dict) else {}
    out: dict[str, Any] = {k: _text(scope.get(k), TEXT_CAP) for k in SCOPE_TEXTS}
    nm = scope.get(NOT_MODELLED) if isinstance(scope.get(NOT_MODELLED), dict) else {}
    out[NOT_MODELLED] = {c: cut.names(nm.get(c)) for c in NOT_MODELLED_COMPONENTS}
    return out


def _time_base(h: float | None) -> str:
    """The time-base sentence resolved against the served base; the unresolved one when the base is unknown."""
    if h is None:
        return SENTENCES["time_base"]
    hours = f"{h:,.0f}" if float(h).is_integer() else f"{h:,.2f}"
    return (TIME_BASE_YEAR if h == HOURS_PER_YEAR else TIME_BASE_OTHER).format(
        hours=hours
    )


def _disclosures(scope: Any, time_base_h: float | None) -> dict[str, str | None]:
    """The plain sentence for each stored text that is exactly the engine's; None for any other (P7)."""
    scope = scope if isinstance(scope, dict) else {}
    out = {
        k: SENTENCES[k] if scope.get(k) == ENGINE_TEXTS[k] else None
        for k in SCOPE_TEXTS
    }
    if out["time_base"] is not None:
        out["time_base"] = _time_base(time_base_h)
    return out


def _not_modelled(scope: Any, cut: _Cut) -> list[dict[str, Any]]:
    """Each not-modelled list with its plain label, its readable names (capped) and how many there are."""
    scope = scope if isinstance(scope, dict) else {}
    nm = scope.get(NOT_MODELLED) if isinstance(scope.get(NOT_MODELLED), dict) else {}
    out = []
    for c in NOT_MODELLED_COMPONENTS:
        names, total = cut.names_total(nm.get(c))
        out.append(
            {
                "component": c,
                "label": NOT_MODELLED_LABELS[c],
                "names": names,
                "total": total,
            }
        )
    return out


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
    sources, sources_total = cut.take(
        [x for x in _listed(inputs.get("common_cause")) if isinstance(x, dict)]
    )
    sources = [_source(x, cut) for x in sources]
    loads, loads_total = cut.names_total(inputs.get("critical_loads"))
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
        "critical_loads": loads,
        "critical_loads_total": loads_total,
        "voll": _num(inputs.get("voll")),
        "common_cause": sources,
        "common_cause_total": sources_total,
        # Every disclosure in full (GK A (63) D7): no summary, no count.
        "scope": _scope(result.get("scope"), cut),
        "not_modelled": _not_modelled(result.get("scope"), cut),
        "disclosures": _disclosures(
            result.get("scope"), _num(result.get("time_base_h"))
        ),
    }
    out["truncated"] = cut.truncated
    return out
