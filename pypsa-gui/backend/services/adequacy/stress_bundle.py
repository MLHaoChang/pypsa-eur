"""
Stress bundle: three named members, best, average and worst (DC study chain
issue 11; owner decision DC-CHAIN-D7).

A member is one plausible year on the linked-day time base of issue 10: one
whole day per calendar month, weighted by the days that month has. Sampling
draws S such years from a fixed seed. Draw ``s`` uses its own generator,
``numpy.random.default_rng([seed, s])``, so any member is rebuilt from
``(seed, s)`` alone (``draw_sample``). In each month the draw:

1. picks one whole day of that month, uniformly;
2. tests each parametric class-C scenario (``stress.py``) in registry order:
   an event of frequency ``f`` per year hits the month with probability
   ``1 - exp(-f * month_days / 365)``, a Poisson arrival. The first hit wins.
   A hit splits the month: the drawn day under the scenario's multipliers
   stands for ``min(event_days, month_days)`` days, and the plain day stands
   for the rest.

Severity is the year's positive net-load energy, the energy that firm plant
and storage must cover: ``sum(w * max(L * lm - R * rm, 0))`` in MWh per year.
``L`` is the electrical load and ``R`` the available power of the
profile-borne generators, the same scope rule as the class-C multipliers.
The members are picked from the samples sorted by severity:

- ``quantile`` (default) takes the samples at the configured quantiles
  (P10, P50, P90) with the configured probabilities (0.3, 0.4, 0.3, Swanson's
  three-point rule);
- ``sample_average`` cuts the sorted samples into three bins at the
  cumulative probabilities and takes, in each bin, the sample nearest the
  bin's mean severity. A member's probability is its bin's share of the
  samples.

Either way the members are ordered best, average, worst by severity, and
their probabilities sum to 1. The clustered year of issue 10 (the monthly
medoid days, no stress) is reported beside them with its severity rank.

Profiles-kind scenarios swap whole series rather than scale them, so they
are not sampled; the result names them in ``notes``.
"""

from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from services.adequacy.demand import loads_in_service
from services.adequacy.stress import StressValidationError, _multipliers

METHODS = ("quantile", "sample_average")
#: Samples per bundle: 1 to this cap (sample_average needs 3, one per bin).
MAX_SAMPLES = 5000
_ID_RE = re.compile(r"^[a-z0-9_\-]{1,64}$")

#: What a template's ``adequacy_stress_scenarios.json`` carries as ``bundle``.
DEFAULT_BUNDLE: dict = {
    "seed": 20261203,
    "samples": 200,
    "method": "quantile",
    "quantiles": [0.1, 0.5, 0.9],
    "probabilities": [0.3, 0.4, 0.3],
    "event_days": 7,
    "members": [
        {"id": "best", "name": "Best"},
        {"id": "average", "name": "Average"},
        {"id": "worst", "name": "Worst"},
    ],
}


def _int(raw, key: str, lo: int, hi: int) -> int:
    if (
        isinstance(raw, bool)
        or not isinstance(raw, (int, float))
        or not math.isfinite(raw)
        or raw != int(raw)
    ):
        raise StressValidationError(f"bundle {key} must be a whole number, got {raw}")
    if not lo <= int(raw) <= hi:
        raise StressValidationError(f"bundle {key} {int(raw)} outside [{lo}, {hi}]")
    return int(raw)


def _three(raw, key: str) -> list[float]:
    if not isinstance(raw, list) or len(raw) != 3:
        raise StressValidationError(f"bundle {key} must be a list of three numbers")
    out = []
    for x in raw:
        if (
            isinstance(x, bool)
            or not isinstance(x, (int, float))
            or not math.isfinite(x)
        ):
            raise StressValidationError(f"bundle {key} must be a list of three numbers")
        out.append(float(x))
    return out


def validate_bundle_config(raw) -> dict:
    """The bundle settings with defaults filled; raises StressValidationError."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise StressValidationError("bundle must be an object")
    unknown = sorted(set(raw) - set(DEFAULT_BUNDLE))
    if unknown:
        raise StressValidationError(f"bundle has unknown settings {unknown}")
    cfg = {**copy.deepcopy(DEFAULT_BUNDLE), **raw}
    cfg["seed"] = _int(cfg["seed"], "seed", 0, 2**32 - 1)
    cfg["samples"] = _int(cfg["samples"], "samples", 1, MAX_SAMPLES)
    cfg["event_days"] = _int(cfg["event_days"], "event_days", 1, 28)
    if cfg["method"] not in METHODS:
        raise StressValidationError(f"bundle method must be one of {METHODS}")
    if cfg["method"] == "sample_average" and cfg["samples"] < 3:
        raise StressValidationError(
            "bundle samples must be at least 3 for sample_average (one per bin)"
        )
    q = _three(cfg["quantiles"], "quantiles")
    if not (0 < q[0] < q[1] < q[2] < 1):
        raise StressValidationError("bundle quantiles must rise strictly inside (0, 1)")
    p = _three(cfg["probabilities"], "probabilities")
    # Zero is refused with the negatives: a member of probability 0 is no member.
    if min(p) <= 0 or abs(sum(p) - 1.0) > 1e-9:
        raise StressValidationError(
            "bundle probabilities must be positive and sum to 1"
        )
    members = cfg["members"]
    if not isinstance(members, list) or len(members) != 3:
        raise StressValidationError("bundle members must be three {id, name} objects")
    ids = []
    for m in members:
        if (
            not isinstance(m, dict)
            or not isinstance(m.get("id"), str)
            or not _ID_RE.fullmatch(m["id"])
            or not isinstance(m.get("name"), str)
            or not m["name"].strip()
            or len(m["name"]) > 80
        ):
            raise StressValidationError(
                "bundle members must be {id: [a-z0-9_-]{1,64}, name: 1-80 characters}"
            )
        ids.append(m["id"])
    if len(set(ids)) != 3:
        raise StressValidationError("bundle member ids must differ")
    cfg["quantiles"], cfg["probabilities"] = q, p
    cfg["members"] = [{"id": m["id"], "name": m["name"]} for m in members]
    return {k: cfg[k] for k in DEFAULT_BUNDLE}


# ── the year ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BundleYear:
    """The year's whole days, by calendar month, with its net-load inputs.

    ``load`` and ``renew`` are per step (MW); ``weight`` is each step's
    objective weight in hours. ``months`` holds, per calendar month in
    order, its label, its total weight (hours), its whole days as step
    positions, and the index of its medoid day (the clustered year of
    issue 10)."""

    timestamps: pd.DatetimeIndex
    load: np.ndarray
    renew: np.ndarray
    weight: np.ndarray
    months: tuple[tuple[str, float, tuple[np.ndarray, ...], int], ...]


def _profile_borne_available(n, snaps, elec: set) -> np.ndarray:
    """Σ capacity × p_max_pu over ``stress.profile_borne_generators``: the
    generators the class-C availability multiplier scales."""
    from services.adequacy.copt import solved_capacity
    from services.adequacy.stress import profile_borne_generators

    gens = n.generators
    out = np.zeros(len(snaps))
    pmp_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
    for g in profile_borne_generators(n, elec):
        cap = solved_capacity(gens.loc[g])  # a declined extendable unit is 0 MW
        if pmp_t is not None and g in getattr(pmp_t, "columns", []):
            pu = pmp_t[g].reindex(snaps).to_numpy(dtype=float)
        else:
            pu = np.full(len(snaps), float(gens.at[g, "p_max_pu"]))
        out += cap * np.nan_to_num(pu)
    return out


def periods_of(n) -> list:
    """The network's investment periods, in order; ``[None]`` for a
    single-period network (one year, no period level)."""
    snaps = n.snapshots
    if not isinstance(snaps, pd.MultiIndex):
        return [None]
    return list(snaps.get_level_values(0).unique())


def year_from_network(n, period=None) -> BundleYear:
    """The bundle's year from a network with timestamps.

    A multi-period network gives one year per investment period: ``period``
    names it, and the year is read from that period's own snapshots and
    weights (DC coherence C#01; GK A C1-1). Without ``period``, the network
    must have a single period.

    The day grid is issue 10's (``whole_days_by_month``). Raises ValueError,
    naming the cause, on a multi-period network without ``period``, a period
    the network does not have, an axis without timestamps, a step that does
    not divide a day, a month with no whole day, and a partial month (fewer
    whole days than the calendar month has). A period's refusal names the
    period."""
    try:
        return _year(n, period)
    except ValueError as exc:
        if period is None:
            raise
        raise ValueError(f"period {period}: {exc}") from exc


def _year(n, period) -> BundleYear:
    from services.adequacy.metrics import electrical_columns
    from services.time_aggregation_service import (
        _features,
        _pick_day,
        whole_days_by_month,
        zscore_features,
    )

    snaps = n.snapshots
    if isinstance(snaps, pd.MultiIndex):
        level = snaps.get_level_values(0)
        if period is not None:
            if period not in set(level):
                raise ValueError("the network has no such investment period")
            snaps = snaps[level == period]
        elif len(level.unique()) != 1:
            raise ValueError("the stress bundle needs a single-period network")
        raw_ts = snaps.get_level_values(-1)
    elif period is not None:
        raise ValueError("the network has no investment periods")
    else:
        raw_ts = snaps
    if not pd.api.types.is_datetime64_any_dtype(raw_ts):
        raise ValueError("the stress bundle needs timestamped snapshots")
    ts = pd.DatetimeIndex(raw_ts)

    elec = set(electrical_columns(n, list(n.buses.index)))
    load = np.zeros(len(snaps))
    loads = n.loads
    p_set_t = getattr(getattr(n, "loads_t", None), "p_set", None)
    for name in loads_in_service(n):
        if str(loads.at[name, "bus"]) not in elec:
            continue
        if p_set_t is not None and name in getattr(p_set_t, "columns", []):
            load += np.nan_to_num(p_set_t[name].reindex(snaps).to_numpy(dtype=float))
        else:
            load += float(loads.at[name, "p_set"])
    renew = _profile_borne_available(n, snaps, elec)
    weight = n.snapshot_weightings["objective"].reindex(snaps).to_numpy(dtype=float)

    feats = _features(n, snaps)
    feats.index = pd.RangeIndex(len(feats))
    z = zscore_features(feats)
    months = []
    for m, month_weight, days in whole_days_by_month(ts, weight):
        if len(days) != m.days_in_month:
            raise ValueError(
                f"stress bundle: {m} is a partial month "
                f"({len(days)} of {m.days_in_month} whole days)"
            )
        for d in days:
            if not float(weight[d].sum()) > 0:
                # Its month would drop out of the severity: fail closed.
                raise ValueError(
                    f"stress bundle: {ts[d[0]].date()} has zero snapshot weight"
                )
        months.append((str(m), month_weight, tuple(days), _pick_day(z, days, "medoid")))
    return BundleYear(ts, load, renew, weight, tuple(months))


# ── samples ───────────────────────────────────────────────────────────────


def _parametric(scenarios: list[dict]) -> list[tuple[str, float, float, float]]:
    out = []
    for sc in scenarios or []:
        if sc.get("kind") == "parametric":
            lm, rm = _multipliers(sc)
            out.append((str(sc["id"]), float(sc["frequency_per_year"]), lm, rm))
    return out


def _evaluate(year: BundleYear, parts: list[dict]) -> dict:
    """Severity, peak net load and renewable yield of a time base."""
    severity = peak = yield_ = 0.0
    for p in parts:
        rows = year.months[p["_m"]][2][p["_d"]]
        net = (
            year.load[rows] * p["load_multiplier"]
            - year.renew[rows] * p["availability_multiplier"]
        )
        w = year.weight[rows] * p["_count"]
        severity += float((w * np.maximum(net, 0.0)).sum())
        yield_ += float((w * year.renew[rows] * p["availability_multiplier"]).sum())
        peak = max(peak, float(net.max()))
    return {
        "severity_mwh": severity,
        "peak_net_load_mw": peak,
        "renewable_yield_mwh": yield_,
    }


def full_year_metrics(year: BundleYear) -> dict:
    """The same three metrics over every step of the year (each day once, each
    step at its own weight): the figures the clustered year is judged against."""
    parts = [
        _part(mi, d, 1.0)
        for mi, (_, _, days, _) in enumerate(year.months)
        for d in range(len(days))
    ]
    return _evaluate(year, parts)


def _public(year: BundleYear, parts: list[dict]) -> list[dict]:
    out = []
    for p in parts:
        label, _, days, _ = year.months[p["_m"]]
        start = year.timestamps[days[p["_d"]][0]]
        out.append(
            {
                "month": label,
                "date": str(start.date()),
                "start": start.isoformat(),
                "weight_days": p["_count"],
                "stress_id": p["stress_id"],
                "load_multiplier": p["load_multiplier"],
                "availability_multiplier": p["availability_multiplier"],
            }
        )
    return out


def _days(year: BundleYear, mi: int, d: int) -> float:
    """The days that month ``mi`` has, in units of its day ``d``: the
    month's weight over that day's weight (issue 10's day weight)."""
    _, month_weight, days, _ = year.months[mi]
    return month_weight / float(
        year.weight[days[d]].sum()
    )  # > 0, see year_from_network


def _part(mi: int, d: int, count: float, event=None) -> dict:
    """One time-base entry; only a stressed entry carries the multipliers."""
    return {
        "_m": mi,
        "_d": d,
        "_count": count,
        "stress_id": event[0] if event else None,
        "load_multiplier": event[2] if event else 1.0,
        "availability_multiplier": event[3] if event else 1.0,
    }


def draw_sample(
    year: BundleYear, scenarios: list[dict], config: dict, sample: int
) -> dict:
    """Sample ``sample`` of the bundle: its time base and net-load figures.
    The same (year, scenarios, seed, event_days, sample) gives the same result.

    Event rules: an event of frequency ``f`` per year hits a month of
    ``month_days`` days with probability ``1 - exp(-f * month_days / 365)``
    (the frequency convention: ``f`` counts events per 365-day year). When
    several scenarios hit the same month, the first in registry order wins.
    The stressed day stands for ``min(event_days, month_days)`` days, so an
    event as long as the month stresses all of it and leaves no plain day."""
    cfg = validate_bundle_config(config)
    events = _parametric(scenarios)
    rng = np.random.default_rng([cfg["seed"], int(sample)])
    parts: list[dict] = []
    for mi, (_, _, days, _) in enumerate(year.months):
        d = int(rng.integers(len(days)))
        draws = rng.random(len(events))
        month_days = _days(year, mi, d)
        hit = next(
            (
                e
                for e, u in zip(events, draws)
                if u < 1.0 - math.exp(-e[1] * month_days / 365.0)
            ),
            None,
        )
        if hit is None:
            parts.append(_part(mi, d, month_days))
            continue
        stressed = min(float(cfg["event_days"]), month_days)
        if month_days - stressed > 0:
            parts.append(_part(mi, d, month_days - stressed))
        parts.append(_part(mi, d, stressed, hit))
    return {
        "seed": [cfg["seed"], int(sample)],
        "sample": int(sample),
        **_evaluate(year, parts),
        "time_base": _public(year, parts),
    }


def clustered_year(year: BundleYear) -> dict:
    """Issue 10's clustered year (monthly medoid days, unstressed)."""
    parts = [
        _part(mi, medoid, _days(year, mi, medoid))
        for mi, (_, _, _, medoid) in enumerate(year.months)
    ]
    return {**_evaluate(year, parts), "time_base": _public(year, parts)}


def _pick(severities: np.ndarray, cfg: dict) -> list[tuple[int, float]]:
    """(sample, probability) for best, average, worst."""
    order = np.argsort(severities, kind="stable")
    s = len(order)
    if cfg["method"] == "quantile":
        # Nearest rank, half up; ties in severity keep sample order (stable sort).
        ranks = [int(math.floor(q * (s - 1) + 0.5)) for q in cfg["quantiles"]]
        return [(int(order[r]), p) for r, p in zip(ranks, cfg["probabilities"])]
    # Bin edges at the cumulative probabilities (half up), each bin non-empty;
    # in a bin, the sample nearest its mean, the first in sorted order on a tie.
    p = cfg["probabilities"]
    e1 = min(max(int(math.floor(p[0] * s + 0.5)), 1), s - 2)
    e2 = min(max(int(math.floor((p[0] + p[1]) * s + 0.5)), e1 + 1), s - 1)
    out = []
    for lo, hi in ((0, e1), (e1, e2), (e2, s)):
        b = order[lo:hi]
        mean = float(severities[b].mean())
        out.append((int(b[np.argmin(np.abs(severities[b] - mean))]), (hi - lo) / s))
    return out


def build_bundle(year: BundleYear, scenarios: list[dict], config: dict | None) -> dict:
    """The three members, ordered best to worst by severity, with the
    clustered year beside them."""
    cfg = validate_bundle_config(config)
    samples = [draw_sample(year, scenarios, cfg, s) for s in range(cfg["samples"])]
    sev = np.array([x["severity_mwh"] for x in samples])
    members = []
    for spec, (s, prob) in zip(cfg["members"], _pick(sev, cfg)):
        members.append(
            {"id": spec["id"], "name": spec["name"], "probability": prob, **samples[s]}
        )
    total = sum(m["probability"] for m in members)
    if abs(total - 1.0) > 1e-9:  # validated config; bins cover every sample
        raise AssertionError(f"bundle probabilities sum to {total}")
    ref = clustered_year(year)
    ref["severity_rank"] = float((sev <= ref["severity_mwh"]).mean())
    notes = [
        f"profiles scenario '{sc.get('id')}' is not sampled (it swaps whole series)"
        for sc in scenarios or []
        if sc.get("kind") == "profiles"
    ]
    return {
        "method": cfg["method"],
        "seed": cfg["seed"],
        "samples": cfg["samples"],
        "event_days": cfg["event_days"],
        "members": members,
        "clustered_year": ref,
        "notes": notes,
    }


def bundle_for_project(n, project_dir, period=None) -> dict:
    """The bundle from a project's stress sidecar and its network (for one
    investment period of a multi-period network, ``year_from_network``)."""
    from services.adequacy.stress import load_bundle_config, load_scenarios

    return build_bundle(
        year_from_network(n, period),
        load_scenarios(project_dir),
        load_bundle_config(project_dir),
    )


def bundles_by_period(n, project_dir) -> dict:
    """``{period: bundle}`` for every investment period of ``n`` (one entry,
    keyed None, for a single-period network). Each period's members are
    drawn from that period's own year with the stated seed, so they are
    reproducible and ranked by that period's own net load (GK A C1-1).
    Raises the first period's refusal (ValueError naming the period)."""
    from services.adequacy.stress import load_bundle_config, load_scenarios

    scenarios = load_scenarios(project_dir)
    config = load_bundle_config(project_dir)
    return {
        p: build_bundle(year_from_network(n, p), scenarios, config)
        for p in periods_of(n)
    }
