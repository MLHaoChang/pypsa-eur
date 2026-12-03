"""
Time-base fidelity (DC study chain issue 12, PR A): how well the linked representative days stand in for the
year, read from the stress-bundle services (issues 10 and 11) and never recomputed by the GUI.

Read only. The linked side is `stress_bundle.clustered_year` (the monthly medoid days, unstressed); the full side
is `stress_bundle.full_year_metrics` (the same formula over every step of the year at its own weight). The three
metrics are the net-load ones the bundle already measures: severity (energy the net load takes from firm supply),
peak net load and renewable yield. Cost and storage throughput need an LP solve per time base and are not judged
here (`NOT_EVALUATED_NOTE`).

The score (GK A ruling): round(100 - the worst metric's absolute error in %), floored at 0. The band reads the
worst error against `TOLERANCE_PCT` (good) and `FAIR_PCT` (fair), else poor. A metric whose full value is zero or
not finite has `error_pct` None and a reason; then the score and band are None and the reasons are joined.
"""

from __future__ import annotations

import math
import pathlib

import numpy as np

from services.adequacy import stress_bundle as sb

TOLERANCE_PCT = 3.0
FAIR_PCT = 10.0
BASIS = "worst metric error"
NOT_EVALUATED_NOTE = "Cost and storage throughput are not evaluated in this view. The score judges the net-load figures only."
SWAPPED_SERIES_NOTE = (
    "A stress scenario that swaps whole series is not applied to the stress cases."
)
METRICS = (
    ("severity", "severity_mwh", "Energy short of firm supply"),
    ("peak_net_load", "peak_net_load_mw", "Peak net load"),
    ("renewable_yield", "renewable_yield_mwh", "Renewable yield"),
)


def _round(a, nd: int = 3) -> list[float]:
    return [round(float(v), nd) for v in a]


def _error_row(mid: str, key: str, label: str, full: dict, linked: dict) -> dict:
    f, k = float(full[key]), float(linked[key])
    row = {
        "id": mid,
        "label": label,
        "full": f,
        "linked": k,
        "error_pct": None,
        "reason": None,
    }
    if not (math.isfinite(f) and math.isfinite(k)):
        row["reason"] = (
            f"{label}: a figure could not be worked out, so no error is shown."
        )
    elif f == 0.0:
        row["reason"] = (
            f"{label}: the full year's figure is zero, so no error can be worked out."
        )
    else:
        row["error_pct"] = (k - f) / f * 100.0
    return row


def score_from(rows: list[dict]) -> dict:
    """The score block: value and band None, with the joined reasons, when any metric has no error."""
    missing = [r["reason"] for r in rows if r["error_pct"] is None]
    if missing:
        return {
            "value": None,
            "band": None,
            "basis": BASIS,
            "worst_metric": None,
            "worst_error_pct": None,
            "tolerance_pct": TOLERANCE_PCT,
            "fair_pct": FAIR_PCT,
            "reason": " ".join(missing),
        }
    worst = max(rows, key=lambda r: abs(r["error_pct"]))
    err = abs(worst["error_pct"])
    band = "good" if err <= TOLERANCE_PCT else "fair" if err <= FAIR_PCT else "poor"
    return {
        "value": max(0, round(100.0 - err)),
        "band": band,
        "basis": BASIS,
        "worst_metric": worst["id"],
        "worst_error_pct": err,
        "tolerance_pct": TOLERANCE_PCT,
        "fair_pct": FAIR_PCT,
        "reason": None,
    }


def _linked_rows(year: sb.BundleYear) -> tuple[np.ndarray, np.ndarray]:
    """The medoid days' step positions and each step's weight in hours (its own weight times the days the day
    stands for)."""
    rows, weights = [], []
    for mi, (_, _, days, medoid) in enumerate(year.months):
        r = days[medoid]
        rows.append(r)
        weights.append(year.weight[r] * sb._days(year, mi, medoid))
    return np.concatenate(rows), np.concatenate(weights)


def _curve(net: np.ndarray, hours: np.ndarray) -> dict:
    order = np.argsort(-net, kind="stable")
    return {
        "hours": _round(np.cumsum(hours[order])),
        "net_load_mw": _round(net[order]),
        "total_hours": float(hours.sum()),
    }


def duration_curves(year: sb.BundleYear) -> dict:
    net = year.load - year.renew
    rows, w = _linked_rows(year)
    return {"full": _curve(net, year.weight), "linked": _curve(net[rows], w)}


def _trace(year: sb.BundleYear, member: dict) -> dict:
    starts = {}
    for mi, (_, _, days, _) in enumerate(year.months):
        for d in days:
            starts[year.timestamps[d[0]].isoformat()] = d
    stamps, net = [], []
    for e in member["time_base"]:
        rows = starts[e["start"]]
        stamps += [year.timestamps[i].isoformat() for i in rows]
        net += list(
            year.load[rows] * e["load_multiplier"]
            - year.renew[rows] * e["availability_multiplier"]
        )
    return {
        "id": member["id"],
        "name": member["name"],
        "timestamps": stamps,
        "net_load_mw": _round(net),
    }


def build(n, project_dir: pathlib.Path) -> dict:
    """The fidelity payload for network `n`. Raises ValueError (or StressValidationError) naming the cause."""
    from services.adequacy.stress import load_bundle_config, load_scenarios

    year = sb.year_from_network(n)
    bundle = sb.build_bundle(
        year, load_scenarios(project_dir), load_bundle_config(project_dir)
    )
    full, linked = sb.full_year_metrics(year), bundle["clustered_year"]
    rows = [_error_row(m, k, label, full, linked) for m, k, label in METRICS]
    return {
        "n_days": len(year.months),
        "steps_linked": int(
            sum(
                len(year.months[mi][2][md])
                for mi, (_, _, _, md) in enumerate(year.months)
            )
        ),
        "steps_full": int(len(year.timestamps)),
        "total_hours": float(year.weight.sum()),
        "metrics": rows,
        "score": score_from(rows),
        "stress_cases": [
            {
                "id": m["id"],
                "name": m["name"],
                "probability": m["probability"],
                "severity_mwh": m["severity_mwh"],
                "peak_net_load_mw": m["peak_net_load_mw"],
                "renewable_yield_mwh": m["renewable_yield_mwh"],
                "days": m["time_base"],
            }
            for m in bundle["members"]
        ],
        "duration_curves": duration_curves(year),
        "member_traces": [_trace(year, m) for m in bundle["members"]],
        "notes": [
            NOT_EVALUATED_NOTE,
            *([SWAPPED_SERIES_NOTE] if bundle["notes"] else []),
        ],
    }


#: The bundle's named refusals in plain words, first match wins.
_REFUSALS = (
    ("single-period", "The time base needs a single-period project."),
    ("timestamped", "The time base needs snapshots with calendar dates."),
    (
        "partial month",
        "The year is not a whole calendar year: a month is missing days.",
    ),
    (
        "zero snapshot weight",
        "A day in the year has no weight, so the time base cannot be judged.",
    ),
    (
        "divides a day",
        "The time steps do not divide a day, so the time base cannot be judged.",
    ),
    ("whole day", "Every month needs at least one whole day of snapshots."),
)


def plain_refusal(exc: Exception) -> str:
    """One plain sentence for a refusal of the bundle's year or settings (no engine wording)."""
    text = str(exc)
    for needle, words in _REFUSALS:
        if needle in text:
            return words
    if type(exc).__name__ == "StressValidationError":
        return "The stress settings of this project cannot be used, so the stress cases cannot be built."
    return "The time base could not be read from the network of this project."
