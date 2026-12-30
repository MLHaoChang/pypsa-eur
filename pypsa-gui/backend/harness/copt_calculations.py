"""Bounded COPT screening adequacy for checked answers (checked-results S4b).

The classical two-state convolution, rebuilt in plain numpy over integer
1 MW steps, independent of `services/adequacy/copt.py`'s table and helpers. The
engine's fleet split (which units are two-state and which are must-take) is
taken as the declared input; the residual load is recomputed here from the
network and must equal the engine's. Conventions are the engine's: LOLP(t) =
P[available < r(t)] with the grid index ceil(r/1 - 1e-12), EUE(t) =
sum over k < that index of p_k (r - k), hours with r <= 0 add nothing, and
LOLE and EUE are generator-weighted horizon totals. Fleets the plain table does
not describe (a profiled unit, a period-varying capacity, a folded static
availability, a capacity off the 1 MW grid) are refused, named, and so is a
table whose convolution would outgrow COPT_WORK_BUDGET. Each hour is then O(1)
from prefix sums of the table.
"""

import logging
import math

import numpy as np

from harness import profile_common as common
from services import figure_words as FW

logger = logging.getLogger(__name__)

PROFILE = "copt-screening/1"
# /2 carries the ruled figure name for the screening shortfall (AA 28); /1 stays as it was (AA-V1-CHANGE-1).
PROFILE_V2 = "copt-screening/2"
PROFILES = (PROFILE, PROFILE_V2)
DELTA_MW = 1.0
SNAP = 1e-12  # the engine's grid snap
REL_TOLERANCE = 1e-9
REFUSALS = frozenset({
    "network_scope_required", "no_copt_fleet", "unusable_outage_rate", "unusable_outage_basis",
    "copt_conventions_not_reproduced", "unsupported_snapshot_scope", "copt_inputs_not_finite",
    "copt_table_too_large", "copt_grid_sampled",
})
# Table points x units: the convolution's work, about 1 s at this size.
COPT_WORK_BUDGET = 1_000_000_000
GRID_TOLERANCE = 1e-12  # the engine splits any larger fraction across two grid points
METRICS = {
    "screening_lole": {
        "formula_id": "copt-screening-lole/1",
        "unit": "h",
        "label": "Screening LOLE over the modelled horizon (COPT)",
    },
    "screening_eue": {
        "formula_id": "copt-screening-eue/1",
        "unit": "MWh",
        "label": "Screening EUE over the modelled horizon (COPT)",
    },
    "screening_lolp_max": {
        "formula_id": "copt-screening-lolp-max/1",
        "unit": "probability",
        "label": "Highest hourly loss-of-load probability (COPT)",
    },
}
METRICS_V2 = {
    **METRICS,
    "screening_lole": {**METRICS["screening_lole"], "label": FW.name("screening_shortfall")},
    "screening_eue": {**METRICS["screening_eue"], "label": FW.name("screening_eue")},
    # The card prints the unit as is: display words, within answerAssurance.ts's 16 characters (UX (32)).
    "screening_lolp_max": {**METRICS["screening_lolp_max"], "unit": "(scale 0 to 1)"},
}


def metrics_for(profile):
    return METRICS_V2 if profile == PROFILE_V2 else METRICS
DISCLOSURE = (
    "COPT screening by convolution: two-state units only. Storage is excluded, the grid counts up to "
    "its marked link, no other line or link limit is modelled, and must-take generation is netted at "
    "its availability. Not comparable to "
    "a statutory standard. The expected shortfall and unserved energy are generator-weighted totals "
    "over the modelled horizon, not per year. Computed from the current network. It needs no "
    "optimisation run."
)


def _residual(n, cfg):
    """Demand on electrical buses less must-take availability, recomputed here; the
    must-take membership is the engine's declared split. Where the engine fills a
    missing value (NaN demand or availability as 0, a non-finite static p_max_pu as
    1), the oracle refuses instead: a shared fill could not be caught by comparing."""

    def known(values):
        values = np.asarray(values, dtype=float)
        if not np.isfinite(values).all():
            raise ValueError("copt_inputs_not_finite")
        return values

    from services.adequacy.copt import must_take_generators, solved_capacity
    from services.adequacy.demand import demand_frame_for
    from services.carrier_kind import electric_loads

    snapshots = n.snapshots
    electrical = set(electric_loads(n))
    frame = demand_frame_for(n, cfg, demand_scaled_in_place=False)
    demand = np.zeros(len(snapshots))
    for load in n.loads.index:
        if str(load) not in electrical:
            continue
        if frame is not None and load in frame.columns:
            demand += known(frame[load].reindex(snapshots).to_numpy(dtype=float))
        else:
            demand += known(float(n.loads.at[load, "p_set"]))
    p_max_pu = n.generators_t.p_max_pu
    take = np.zeros(len(snapshots))
    for g in must_take_generators(n):
        cap = solved_capacity(n.generators.loc[g])
        if g in p_max_pu.columns:
            take += np.maximum(known(p_max_pu[g].reindex(snapshots).to_numpy(dtype=float)), 0.0) * cap
        else:
            take += max(float(known(float(n.generators.at[g, "p_max_pu"]))), 0.0) * cap
    return demand - take


def _weights(n):
    """Generator weights times the period's years, rebuilt from the network."""
    w = n.snapshot_weightings["generators"].reindex(n.snapshots).to_numpy(dtype=float)
    if getattr(n.snapshots, "nlevels", 1) > 1:
        years = n.investment_period_weightings["years"]
        w = w * np.array([float(years.loc[p]) for p in n.snapshots.get_level_values(0)])
    return w


def _must_take_varies(n):
    """True when the walk gives any must-take generator a per-period capacity, or
    one has no open path to a load in some hour, or a grid's demand is not all
    counted (E4-38): the recalculation adds up plain series."""
    from services.adequacy.connected import connected
    from services.adequacy.copt import _membership_walk
    from services.carrier_kind import electric_buses

    seen = connected(n)
    return any(row["source"] == "missing"
               and (series is not None or (seen is not None and seen.at(n.generators.at[g, "bus"]) is not None))
               for g, _cap, series, row in _membership_walk(n, electric_buses(n)))


REFUSED_BASIS_CAP = 20  # entries a refusal forwards; the rest is only counted
REFUSED_FIELD_CHARS = 64  # each asset name and basis is cut to this


def _basis_detail(refused):
    """``{"assets": [{asset, basis}, ...], "more": n}``: at most
    ``REFUSED_BASIS_CAP`` entries, each string cut to ``REFUSED_FIELD_CHARS``,
    and the count of those left out (GK B (98))."""
    return {
        "assets": [{"asset": str(a)[:REFUSED_FIELD_CHARS], "basis": str(b)[:REFUSED_FIELD_CHARS]}
                   for a, b in refused[:REFUSED_BASIS_CAP]],
        "more": max(len(refused) - REFUSED_BASIS_CAP, 0),
    }


def source(ctx, entity, profile=PROFILE):
    if entity != "network":
        raise ValueError("network_scope_required")
    from services import study_solve

    # The solve /copt shows: after a study with no dispatch solve, the study's own (TE2E-30-1).
    return study_solve.read_pair(ctx, lambda pair: _source(pair.network, pair.cfg, entity, profile))


def _source(n, cfg, entity, profile):
    from services.adequacy.copt_endpoint import build_copt_payload, screened_scope
    from services.adequacy.island_config import project_island
    from services.adequacy.link_supply import fleet_side
    from services.adequacy.scope_statements import statement_texts
    from services.adequacy.occurrence import OutageBasisError, OutageRateError
    from services.network_lengths import active_project_dir
    from services.pypsa_service import PyPSAService

    project_dir = active_project_dir()
    try:
        with PyPSAService.get_lock():
            scope, inputs, zonal = screened_scope(n, cfg, project_island(project_dir))
            side = fleet_side(n, scope)
        units = inputs.units
        payload = build_copt_payload(
            n, cfg, get_lock=PyPSAService.get_lock, project_dir=project_dir
        )
    # Order matters (GK B (94), (106)): OutageBasisError is a subclass of
    # OutageRateError, so it must come first or every basis refusal reads as
    # a rate problem. With both causes on one network the basis wins:
    # the fleet walk refuses a basis (refuse_bases) before it raises the
    # rate error, so the basis is the first gate the network fails.
    # Any other ValueError (a shape or data fault, never an outage rate) is
    # not relabelled: it reaches the caller as it is and the assurance check
    # reports "unsupported_or_unavailable_source".
    except OutageBasisError as exc:
        # The assets and bases travel as data in args[1], never in a sentence.
        raise ValueError("unusable_outage_basis", _basis_detail(exc.refused)) from exc
    except OutageRateError as exc:  # an outage rate outside [0, 1)
        raise ValueError("unusable_outage_rate") from exc
    if payload is None:
        raise ValueError("no_copt_fleet")

    def app_figures(why):  # refused, but never without the reason and the app's own figures (E7-02)
        metrics = payload["metrics"]
        return {
            "why": f"{why} The app's own figures are given here unchecked.",
            "app_figures": {"screening_lole_h": metrics["lole_hours"], "screening_eue_mwh": metrics["eue_mwh"],
                            "screening_lolp_max": metrics["lolp_max"]},
            "scope_statements": statement_texts(payload["scope"]),
        }

    if zonal is not None:  # the grid's units are mixed in hour by hour, not in one table (E7-02)
        raise ValueError("copt_grid_sampled", app_figures(
            "The units behind the grid link have outages of their own, which this check does not recalculate."))
    if payload["fleet"]["delta_mw"] != DELTA_MW or any(
        u.shares or u.profile is not None or u.capacity_series is not None
        or (u.folded_constant is not None and u.folded_constant != 1)
        or abs(u.capacity_mw - round(u.capacity_mw)) >= GRID_TOLERANCE
        for u in units
    ) or _must_take_varies(side):
        raise ValueError("copt_conventions_not_reproduced", app_figures(
            "This check recalculates only units of whole MW, one to a plant, with the same size in every hour, and only must-take "
            "output that does not change."))
    points = sum(int(round(u.capacity_mw)) for u in units) + 1
    if points * len(units) > COPT_WORK_BUDGET:
        raise ValueError("copt_table_too_large", app_figures("The outage table is too large for this check."))
    residual, weights_here = _residual(side, cfg), _weights(n)
    if scope.mode == "hub_side":  # links taken as never failing, as the engine declares them
        residual = residual - np.asarray(scope.import_firm_mw, dtype=float)
    engine_residual = np.asarray(inputs.residual, dtype=float)
    engine_weights = np.asarray(inputs.weights, dtype=float)
    if not (np.isfinite(residual).all() and np.isfinite(weights_here).all()
            and np.isfinite(engine_residual).all() and np.isfinite(engine_weights).all()):
        raise ValueError("copt_inputs_not_finite")
    metrics = payload["metrics"]
    return {
        "version": 1,
        "profile": profile,
        "entity_id": entity,
        "index": [str(v) for v in n.snapshots],
        "units": [{"name": u.name, "capacity_mw": int(round(u.capacity_mw)), "q": float(u.q)} for u in units],
        "weights": [float(v) for v in weights_here],
        "engine_weights": [float(v) for v in engine_weights],
        "residual": [float(v) for v in residual],
        "engine_residual": [float(v) for v in engine_residual],
        "engine": {"screening_lole": metrics["lole_hours"], "screening_eue": metrics["eue_mwh"],
                   "screening_lolp_max": metrics["lolp_max"]},
        "fidelity": payload.get("fidelity"),
        "scope_statements": statement_texts(payload["scope"]),
    }


def distribution(units):
    """P[available = k MW] for k = 0..sum of capacities, two states per unit."""
    p = np.ones(1)
    for unit in units:
        c, q = unit["capacity_mw"], unit["q"]
        out = np.zeros(len(p) + c)
        out[: len(p)] += q * p
        out[c:] += (1.0 - q) * p
        p = out
    return p


def hourly(p, residual):
    """(LOLP, EUE) per hour at residual load r on the 1 MW grid, strict.

    From prefix sums P[k] = sum_{j<k} p_j and M[k] = sum_{j<k} j p_j:
    LOLP = P[k0] and EUE = r P[k0] - M[k0], with k0 the strict grid index.
    """
    r = np.asarray(residual, dtype=float)
    prob = np.concatenate(([0.0], np.cumsum(p)))
    moment = np.concatenate(([0.0], np.cumsum(p * (np.arange(len(p)) * DELTA_MW))))
    positive = r > 0
    k0 = np.where(positive, np.minimum(np.ceil(r / DELTA_MW - SNAP), len(p)), 0).astype(int)
    # A probability: summation can land an ulp above 1 when r exceeds the whole fleet.
    lolp = np.clip(prob[k0], 0.0, 1.0)
    eue = np.where(positive, np.maximum(r * prob[k0] - moment[k0], 0.0), 0.0)
    return list(zip(lolp.tolist(), eue.tolist()))


def calculate(raw, scope):
    if raw.get("version") != 1 or raw.get("profile") not in PROFILES or raw["profile"] != scope["profile"] or raw["entity_id"] != scope["entity_id"]:
        raise ValueError("copt_source_identity")
    if "start" in scope:
        raise ValueError("unsupported_snapshot_scope")
    residual, engine_residual = raw["residual"], raw["engine_residual"]
    scale = max([1.0] + [abs(v) for v in engine_residual])
    reasons, available = {}, {}
    if (len(residual) != len(engine_residual) or not common.finite(residual + engine_residual + raw["weights"])
            or any(abs(a - b) > REL_TOLERANCE * scale for a, b in zip(residual, engine_residual))):
        reasons = dict.fromkeys(metrics_for(raw["profile"]), "residual_mismatch")
    elif any(abs(a - b) > REL_TOLERANCE * max(1.0, abs(b)) for a, b in zip(raw["weights"], raw["engine_weights"])):
        reasons = dict.fromkeys(metrics_for(raw["profile"]), "weights_mismatch")
    else:
        p = distribution(raw["units"])
        hours = hourly(p, residual)
        figures = {
            "screening_lole": math.fsum(w * lolp for w, (lolp, _e) in zip(raw["weights"], hours)),
            "screening_eue": math.fsum(w * eue for w, (_l, eue) in zip(raw["weights"], hours)),
            "screening_lolp_max": max((lolp for lolp, _e in hours), default=0.0),
        }
        for metric, value in figures.items():
            engine = raw["engine"][metric]
            if engine is None or abs(value - engine) > REL_TOLERANCE * max(1.0, abs(engine)):
                reasons[metric] = "headline_mismatch"
            else:
                available[metric] = value
    return common.facts_and_slots(scope, metrics_for(raw["profile"]), available, reasons, len(raw["index"]))


# A folder that exists but cannot be checked never reads as "none stored" (GK A (48) G4-2, GK A (59) K3).
UNCHECKED_NOTE = (
    "Stored reliability inputs (common-cause groups, maintenance windows) could not be checked for this note."
)


def stored_notes(ctx):
    """What the project of ``ctx`` stores and this screening does not model,
    worded as /copt's not-modelled assumption rows (DC chain 72b): one line
    each for stored common-cause groups and maintenance windows, [] for
    neither. Read from ``ctx``'s own folder, never the active context's. The
    capture keeps them beside the raw, never in it: a disclosure never enters
    a digest (GK A (55) 1). An unreadable file is disclosed as such by the
    rows; any other failure is logged and says the inputs could not be
    checked, never failing the calculation."""
    # The same private builder /copt calls, so the two can never word it apart (GK A (59) K6).
    from services.adequacy.copt_endpoint import _cc_rows

    try:
        return [str(row["shown"]) for row in _cc_rows(getattr(ctx, "storage_dir", None))]
    except Exception:
        logger.warning("COPT stored inputs could not be read for the note", exc_info=True)
        return [UNCHECKED_NOTE]


def notes(raw, stored=()):
    """The calculation's lines, then the stored-input lines its evidence
    record keeps (``stored_inputs_notes``), as captured."""
    return [
        f"{len(raw['units'])} two-state units convolved on a 1 MW grid. An hour whose available capacity "
        "equals the residual load is not a loss.",
        "Screening by convolution, not a statutory standard. Compare it with the unserved energy of the "
        "optimisation run, not with a reliability target.",
        *raw.get("scope_statements", ()),
        *stored,
    ]
