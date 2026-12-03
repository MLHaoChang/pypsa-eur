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

from services.adequacy.stress import StressValidationError, _multipliers

METHODS = ("quantile", "sample_average")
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
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw != int(raw):
        raise StressValidationError(f"bundle {key} must be a whole number, got {raw!r}")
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
    cfg = {**copy.deepcopy(DEFAULT_BUNDLE), **raw}
    cfg["seed"] = _int(cfg["seed"], "seed", 0, 2**32 - 1)
    cfg["samples"] = _int(cfg["samples"], "samples", 3, MAX_SAMPLES)
    cfg["event_days"] = _int(cfg["event_days"], "event_days", 1, 28)
    if cfg["method"] not in METHODS:
        raise StressValidationError(f"bundle method must be one of {METHODS}")
    q = _three(cfg["quantiles"], "quantiles")
    if not (0 < q[0] < q[1] < q[2] < 1):
        raise StressValidationError("bundle quantiles must rise strictly inside (0, 1)")
    p = _three(cfg["probabilities"], "probabilities")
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
    order, its label, the days it has (its weight / a day's weight), the
    candidate days as step positions, and the index of its medoid day (the
    clustered year of issue 10)."""

    timestamps: pd.DatetimeIndex
    load: np.ndarray
    renew: np.ndarray
    weight: np.ndarray
    months: tuple[tuple[str, float, tuple[np.ndarray, ...], int], ...]


def _modal_step_hours(ts: pd.DatetimeIndex) -> float:
    if len(ts) < 2:
        return 1.0
    d = pd.Series(ts[1:] - ts[:-1]).dt.total_seconds() / 3600.0
    d = d[d > 0]
    return float(d.mode().iloc[0]) if not d.empty else 1.0


def _profile_borne_available(n, snaps, elec: set) -> np.ndarray:
    """Σ capacity × p_max_pu over the profile-borne electrical generators:
    the generators the class-C availability multiplier scales."""
    from services.adequacy.occurrence import resolve_outage_params

    gens = n.generators
    out = np.zeros(len(snaps))
    if gens is None or gens.empty:
        return out
    params = resolve_outage_params(n, "generators")
    pmp_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
    for g in gens.index:
        if params.loc[g, "source"] != "missing" or str(gens.at[g, "bus"]) not in elec:
            continue
        opt = float(gens.at[g, "p_nom_opt"]) if "p_nom_opt" in gens.columns else 0.0
        cap = opt if opt > 0 else float(gens.at[g, "p_nom"])
        if pmp_t is not None and g in getattr(pmp_t, "columns", []):
            pu = pmp_t[g].reindex(snaps).to_numpy(dtype=float)
        else:
            pu = np.full(len(snaps), float(gens.at[g, "p_max_pu"]))
        out += cap * np.nan_to_num(pu)
    return out


def year_from_network(n) -> BundleYear:
    """The bundle's year from a single-period network with timestamps.

    Raises ValueError on a multi-period network, a step that does not
    divide a day, or a month with no whole day (as issue 10 refuses it)."""
    from services.adequacy.metrics import electrical_columns
    from services.time_aggregation_service import _consecutive, _features, _pick_day

    snaps = n.snapshots
    if isinstance(snaps, pd.MultiIndex):
        if len(snaps.get_level_values(0).unique()) != 1:
            raise ValueError("the stress bundle needs a single-period network")
        ts = pd.DatetimeIndex(snaps.get_level_values(-1))
    else:
        try:
            ts = pd.DatetimeIndex(snaps)
        except Exception as exc:  # noqa: BLE001 - any non-timestamp axis
            raise ValueError("the stress bundle needs timestamped snapshots") from exc
    step_h = _modal_step_hours(ts)
    steps = 24.0 / step_h
    if abs(steps - round(steps)) > 1e-9:
        raise ValueError(
            f"the stress bundle needs a step that divides a day, got {step_h} h"
        )
    steps = int(round(steps))

    elec = set(electrical_columns(n, list(n.buses.index)))
    load = np.zeros(len(snaps))
    loads = n.loads
    p_set_t = getattr(getattr(n, "loads_t", None), "p_set", None)
    for name in loads.index:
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
    z = ((feats - feats.mean()) / feats.std(ddof=0).replace(0.0, 1.0)).fillna(0.0)

    pos = pd.Series(range(len(ts)))
    day, month = ts.normalize(), ts.to_period("M")
    months = []
    for m in pd.unique(month):
        in_month = pos[month == m].to_numpy()
        days = tuple(
            g.to_numpy()
            for _, g in pd.Series(in_month).groupby(day[in_month])
            if len(g) == steps and _consecutive(ts, g.to_numpy(), step_h)
        )
        if not days:
            raise ValueError(f"stress bundle: {m} has no whole day of {steps} steps")
        day_weight = float(weight[days[0]].sum())
        month_days = (
            float(weight[in_month].sum()) / day_weight if day_weight > 0 else 0.0
        )
        months.append((str(m), month_days, days, _pick_day(z, list(days), "medoid")))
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


def draw_sample(
    year: BundleYear, scenarios: list[dict], config: dict, sample: int
) -> dict:
    """Sample ``sample`` of the bundle: its time base and net-load figures.
    The same (year, scenarios, seed, event_days, sample) gives the same result."""
    cfg = validate_bundle_config(config)
    events = _parametric(scenarios)
    rng = np.random.default_rng([cfg["seed"], int(sample)])
    parts: list[dict] = []
    for mi, (_, month_days, days, _) in enumerate(year.months):
        d = int(rng.integers(len(days)))
        draws = rng.random(len(events))
        hit = next(
            (
                e
                for e, u in zip(events, draws)
                if u < 1.0 - math.exp(-e[1] * month_days / 365.0)
            ),
            None,
        )
        if hit is None:
            parts.append(
                {
                    "_m": mi,
                    "_d": d,
                    "_count": month_days,
                    "stress_id": None,
                    "load_multiplier": 1.0,
                    "availability_multiplier": 1.0,
                }
            )
            continue
        stressed = min(float(cfg["event_days"]), month_days)
        if month_days - stressed > 0:
            parts.append(
                {
                    "_m": mi,
                    "_d": d,
                    "_count": month_days - stressed,
                    "stress_id": None,
                    "load_multiplier": 1.0,
                    "availability_multiplier": 1.0,
                }
            )
        parts.append(
            {
                "_m": mi,
                "_d": d,
                "_count": stressed,
                "stress_id": hit[0],
                "load_multiplier": hit[2],
                "availability_multiplier": hit[3],
            }
        )
    return {
        "seed": [cfg["seed"], int(sample)],
        "sample": int(sample),
        **_evaluate(year, parts),
        "time_base": _public(year, parts),
    }


def clustered_year(year: BundleYear) -> dict:
    """Issue 10's clustered year (monthly medoid days, unstressed)."""
    parts = [
        {
            "_m": mi,
            "_d": medoid,
            "_count": md,
            "stress_id": None,
            "load_multiplier": 1.0,
            "availability_multiplier": 1.0,
        }
        for mi, (_, md, _, medoid) in enumerate(year.months)
    ]
    return {**_evaluate(year, parts), "time_base": _public(year, parts)}


def _pick(severities: np.ndarray, cfg: dict) -> list[tuple[int, float]]:
    """(sample, probability) for best, average, worst."""
    order = np.argsort(severities, kind="stable")
    s = len(order)
    if cfg["method"] == "quantile":
        ranks = [int(round(q * (s - 1))) for q in cfg["quantiles"]]
        return [(int(order[r]), p) for r, p in zip(ranks, cfg["probabilities"])]
    p = cfg["probabilities"]
    e1 = min(max(int(round(p[0] * s)), 1), s - 2)
    e2 = min(max(int(round((p[0] + p[1]) * s)), e1 + 1), s - 1)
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


def bundle_for_project(n, project_dir) -> dict:
    """The bundle from a project's stress sidecar and its network."""
    from services.adequacy.stress import load_bundle_config, load_scenarios

    return build_bundle(
        year_from_network(n),
        load_scenarios(project_dir),
        load_bundle_config(project_dir),
    )
