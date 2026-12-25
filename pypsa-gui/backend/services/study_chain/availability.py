"""
The agreed system availability metric of the data-centre study chain, defined
once (DC chain issue 43).

The metric is the **critical-load operational availability**: the fraction of
the year the critical load is supplied, from the RBD's operational form
(repair plus logistic delay and spares wait, plus planned maintenance; see
``services/adequacy/ram.py``). It is quoted in percent, with downtime minutes
per year beside it.

It maps to the adequacy indices on the RBD's own semantics: when the system
block is down the whole critical load is lost, so

* ``LOLE [h/yr] = (1 − A) · 8760``;
* ``EUE [MWh/yr] = LOLE · L``, with ``L`` the critical load in MW (the
  template uses the critical peak). This is the RBD's whole-critical-load-lost
  semantics, a conservative upper bound, not an adequacy-engine EUE.

Owner decision DC43-METRIC-1 chose this metric (percent, downtime minutes
beside it). The LOLE side reads "Expected shortfall (h/yr)" in UI text
(owner decision GR04 on the shortfall wording).

Issues 17, 20 and 21 (and the study-basis record, issue 40, through
``metric_ref``) read this module; none defines its own metric
(``tests/test_study_chain_availability.py`` checks).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass

from services.adequacy import ram, rbd
from services.adequacy.metrics import HOURS_PER_YEAR

MINUTES_PER_YEAR = HOURS_PER_YEAR * 60.0

LOLE_LABEL = "Expected shortfall (h/yr)"
EUE_BASIS = (
    "whole critical load lost while the system block is down "
    "(conservative upper bound, not an adequacy-engine EUE)"
)
NO_SUPPORT_NOTE = "no maintenance inputs: operational equals inherent"


class MetricInputError(ValueError):
    """An input the availability conversions refuse."""


@dataclass(frozen=True)
class AvailabilityMetric:
    key: str
    label: str
    unit: str
    basis: str
    definition: str
    pass_rule: str
    derived: tuple[str, ...]


METRIC_KEY = "critical_load_availability"

AGREED_METRIC = AvailabilityMetric(
    key=METRIC_KEY,
    label="Critical-load availability",
    unit="%",
    basis="operational",
    definition=(
        "Fraction of the year the critical load is supplied, from the "
        "reliability-block diagram's operational availability (repair, "
        "logistic delay, spares wait and planned maintenance)."
    ),
    pass_rule="availability >= target",
    derived=(
        "downtime_minutes_per_year",
        "lole_hours_per_year",
        "eue_mwh_per_year",
    ),
)


def metric_ref() -> dict:
    """The metric as a plain dict, for a record that names it."""
    d = asdict(AGREED_METRIC)
    d["derived"] = list(d["derived"])
    return d


# ── Conversions ───────────────────────────────────────────────────────────


def _number(name: str, v: object) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise MetricInputError(f"{name} {v} is not a number")
    v = float(v)
    if not math.isfinite(v):
        raise MetricInputError(f"{name} {v} is not finite")
    return v


def _availability(a: object) -> float:
    a = _number("availability", a)
    if not 0.0 <= a <= 1.0:
        raise MetricInputError(f"availability {a} must be in [0, 1]")
    return a


def _load(load_mw: object) -> float:
    load = _number("critical load", load_mw)
    if load <= 0.0:
        raise MetricInputError(f"critical load {load} MW must be positive")
    return load


def percent(availability: float) -> float:
    return 100.0 * _availability(availability)


def downtime_minutes(availability: float) -> float:
    """Downtime minutes per year."""
    return (1.0 - _availability(availability)) * MINUTES_PER_YEAR


def lole_hours(availability: float) -> float:
    """LOLE in hours per year."""
    return (1.0 - _availability(availability)) * HOURS_PER_YEAR


def availability_from_lole(lole_h: float) -> float:
    lole = _number("LOLE", lole_h)
    if not 0.0 <= lole <= HOURS_PER_YEAR:
        raise MetricInputError(f"LOLE {lole} h/yr must be in [0, {HOURS_PER_YEAR:.0f}]")
    return 1.0 - lole / HOURS_PER_YEAR


def eue_mwh(availability: float, critical_load_mw: float) -> float:
    """EUE in MWh per year: the whole critical load lost while down."""
    return lole_hours(availability) * _load(critical_load_mw)


def availability_from_eue(eue: float, critical_load_mw: float) -> float:
    e = _number("EUE", eue)
    load = _load(critical_load_mw)
    if not 0.0 <= e <= HOURS_PER_YEAR * load:
        raise MetricInputError(
            f"EUE {e} MWh/yr must be in [0, {HOURS_PER_YEAR * load:g}] "
            f"for a {load:g} MW critical load"
        )
    return availability_from_lole(e / load)


# ── The system figure ─────────────────────────────────────────────────────


def _no_support(support: Mapping[str, ram.Support] | None) -> bool:
    """True when no component carries a non-zero maintenance input."""
    return all(s == ram.NO_SUPPORT for s in (support or {}).values())


#: Why a goal that only one of the two ways of counting reaches isn't decided (GK A2 on E6-23).
JOINT_FAILURES = (
    "The result depends on how often several units of one generator fail together, "
    "and that isn't counted yet."
)


def system_metric(
    model,
    support: Mapping[str, ram.Support] | None = None,
    *,
    target: float | None = None,
    as_one=None,
) -> dict:
    """The agreed metric for an ``rbd.RBDModel``: one headline value with the
    target beside it (Guided) and its LOLE and EUE. The load is the model's
    ``critical_peak_mw``; a model without one is refused, and so is a staged
    network's all-periods diagram (``period_metric`` reads its periods).

    ``as_one`` (``rbd.one_unit_rbds``): the same site with every generator as one
    unit. Several units of one generator can fail together, which ``model`` leaves
    out, so a verdict stands only when both agree; otherwise ``undecided`` says why
    there is none. Neither is a strict bound: with three of four units out as the
    loss, partly joint failures reach up to 4/3 of the one unit's rate; at the
    measured shares, a few per cent, the truth lies between."""
    try:
        rbd.refuse_all_periods(model)
    except ValueError as exc:
        raise MetricInputError(str(exc)) from exc
    if target is not None:
        target = _availability(target)
    load = _load(model.assumptions.get("critical_peak_mw"))
    sys_row = ram.system_ram(model.root, support)
    a = sys_row.operational
    meets, why = None if target is None else a >= target, None
    if meets is not None and as_one is not None:
        single = ram.system_ram(as_one.root, support).operational
        if (single >= target) != meets:
            meets, why = None, JOINT_FAILURES
    return {
        "metric": METRIC_KEY,
        "label": AGREED_METRIC.label,
        "unit": AGREED_METRIC.unit,
        "availability": a,
        "value_pct": percent(a),
        "target": target,
        "target_pct": None if target is None else percent(target),
        "meets_target": meets,
        "undecided": why,
        "downtime_minutes_per_year": downtime_minutes(a),
        "lole_hours_per_year": lole_hours(a),
        "lole_label": LOLE_LABEL,
        "eue_mwh_per_year": eue_mwh(a, load),
        "eue_basis": EUE_BASIS,
        "critical_load_mw": load,
        "inherent_availability": sys_row.inherent,
        "note": NO_SUPPORT_NOTE if _no_support(support) else None,
    }


NO_LOAD_REASON = "no critical load in this period"
NO_DIAGRAM_REASON = "no reliability diagram for this period"
_PERIOD_KEYS = (
    "availability",
    "lole_hours_per_year",
    "eue_mwh_per_year",
    "critical_load_mw",
    "meets_target",
)


def worst_period(availability: Mapping) -> object:
    """The period with the lowest availability of ``{period: availability}``,
    the earliest on a tie; a period without one (None) is not ranked. Owner
    decision STAGED-OUTAGE-1: it is the headline."""
    ranked = [(a, p) for p, a in availability.items() if a is not None]
    if not ranked:
        raise MetricInputError("no period has an availability")
    return min(ranked)[1]


def _metrics(
    models: Mapping, target: float | None, as_one: Mapping | None = None
) -> dict:
    return {
        p: None
        if m is None
        else system_metric(m, target=target, as_one=(as_one or {}).get(p))
        for p, m in models.items()
    }


def _period_rows(metrics: Mapping, reasons: Mapping | None = None) -> list[dict]:
    """One row per period of ``{period: system_metric or None}``; a period
    without one says why, ``NO_LOAD_REASON`` unless ``reasons`` names it."""
    return [
        {
            "period": p,
            **{k: None if m is None else m[k] for k in _PERIOD_KEYS},
            **({"undecided": m["undecided"]} if m and m["undecided"] else {}),
            **({"reason": (reasons or {}).get(p, NO_LOAD_REASON)} if m is None else {}),
        }
        for p, m in metrics.items()
    ]


def undrawn_periods(
    labels, models: Mapping, no_diagram, *, target: float | None = None
) -> dict:
    """What a staged network refused by ``rbd.period_rbds`` still knows of
    each period in ``labels``: the availability of those in ``models``, and
    why the others have none. No worst period: one that was refused could be
    worse."""
    got = _metrics({p: models.get(p) for p in labels}, target)
    return {"periods": _period_rows(got, dict.fromkeys(no_diagram, NO_DIAGRAM_REASON))}


def period_metric(
    models: Mapping, *, target: float | None = None, as_one: Mapping | None = None
) -> dict:
    """The agreed metric of a network's ``rbd.period_rbds``: on a flat network
    exactly ``system_metric``; on a staged one the worst period's, with
    ``period`` naming it and ``periods`` listing every one. The goal is reached
    only when every period reaches it (STAGE-GOAL-1): one that misses it decides,
    and one that ``as_one`` leaves open keeps the rest from passing."""
    got = _metrics(models, target, as_one)
    if list(got) == ["ALL"]:
        return got["ALL"]
    worst = worst_period(
        {p: None if m is None else m["availability"] for p, m in got.items()}
    )
    held = {p: m for p, m in got.items() if m is not None}
    verdict = {"meets_target": got[worst]["meets_target"]}
    if any(m["meets_target"] is False for m in held.values()):
        verdict = {"meets_target": False, "undecided": None}
    elif open_ := [p for p, m in held.items() if m["undecided"]]:
        from services.reports.evidence import _and

        years = _and([str(p) for p in open_])
        verdict = {"meets_target": None, "undecided": f"In {years}: {JOINT_FAILURES}"}
    return {
        **got[worst],
        **verdict,
        "period": worst,
        "periods": _period_rows(got),
    }
