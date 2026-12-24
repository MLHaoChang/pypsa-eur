"""
The firm-power rule and the availability target as planning rows (DC study chain 20), and the per-asset cost
split of a solved plan.

THE RULE, one row per active investment period P::

    Σ_g c_g · P_g  +  Σ_s β_s · P_s   ≥   peak_P + loss_P

* ``g``: the on-site dispatchable generators (CCGT, fuel cell, gas turbine, gensets: any generator with no
  ``p_max_pu`` time series), ``c_g`` = its static ``p_max_pu``, at NAMEPLATE. No outage derate: the trip is
  the outage. Extendable ⇒ the ``Generator-p_nom`` variable, fixed ⇒ a constant.
* ``s``: the StorageUnits that move energy between hours (``bess_roles.hourly_credit``), each credited for
  the duration ``D`` it must carry the load: ``β_s = min(p_max_pu, max_hours · efficiency_dispatch / D)``.
  The unit is assumed to START FULL when the trip happens; the facts say so.
* ``peak_P``: the unweighted MW maximum of the electrical demand in P, the same series and peak the
  planning reserve margin reads (``adequacy.firm_scope``).
* ``loss_P``: the k largest unit ratings among the generators ACTIVE in P (a later vintage does not trip in
  an earlier period). An extendable type contributes up to ``k`` units (never more than it can build), a
  fixed fleet its ``p_nom / rating`` units. The loss is a CONSTANT: an unbuilt candidate is still counted as
  able to trip. That is conservative (the exact "loss only if built" needs binaries); the post-solve facts
  give the built fleet's actual loss and the MW the unbuilt candidates forced (GK A (60) Q2, F5).

Membership, classification, period masks and the peak come from the SAME walk the reserve-margin row
uses (``adequacy.firm_walk``, ``adequacy.active_mask``; GK A (60) F1). Only the coefficient differs.

NOT CREDITED, each listed by name with its reason: a generator with a ``p_max_pu`` time series (variable
output), a load-side battery (sub-hourly ride-through only), an energy-limited (inflow) unit, a ``Store``
(no power rating), anything that reaches the site only through a ``grid_import`` Link (firm power is the
on-site supply), and the slack generators (both tiers). Storage is not in the trip set.

THE AVAILABILITY TARGET is the agreed metric of the study chain (``services/study_chain/availability.py``,
``AGREED_METRIC``), never a second definition. Per period, k is the larger of the set ``firm_power_k`` and
the smallest k with P(more than k units out) ≤ 1 − A, an exact Poisson-binomial over the period's unit
fleet (``ram_exchange.outage_count_pmf``), each extendable type counted at the most units it can build
(``p_nom_max / rating``: more units, a larger k, conservative). A unit's q is its forced-outage rate from
the occurrence chain the COPT and the margin read; a unit without one is refused by name (GK A (60) F3).

THE COST SPLIT (``cost_split``): per asset, the CAPEX the LP paid (``(capital_cost + fom_cost) ×`` solved
nominal, extendables only) and the OPEX (``n.statistics.opex`` by name), so CCGT, fuel cell and gensets on
the one "gas" carrier stay apart, plus a carrier roll-up and an explicit residual against ``n.objective``.

Opt-in: with ``firm_power_k`` and ``firm_power_availability_target`` both unset the wrapper returns the
caller's function unchanged and writes nothing.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from services.solver import adequacy as _adequacy
from services.solver.runtime import _safe_log

META_KEY = "firm_power"

BASIS = (
    "firm power: on-site dispatchable units at nameplate x static p_max_pu, plus each hourly battery "
    "at min(p_max_pu, max_hours x efficiency_dispatch / D) assuming it starts full, must cover the "
    "period's peak after the k largest active units trip. Unbuilt candidates are counted as able to trip "
    "(conservative); storage is not in the trip set."
)

NO_CREDIT = {
    "profile": "variable output (p_max_pu time series): not firm",
    "load_side": "load-side battery: sub-hourly ride-through only, no hourly credit",
    "energy_limited": "energy-limited unit (inflow): not firm for a duration",
    "store": "Store: no power rating, so no firm-power credit",
    "cut_off": "is cut off from the site in at least one hour: a connection on its way is shut, rated 0 or missing",
    "over_other": "reaches the site only over another carrier, such as hydrogen, and then through a grid import",
    "behind_import": "reaches the site only through a grid_import Link: firm power is on-site supply",
}


BUILT_UNITS_BASIS = (
    "built units = ceil(p_nom_opt / rating): a part-built unit counts as a whole unit, so the built loss is "
    "conservative where a firm_power_unit_mw override rates a non-modular extendable"
)


class FirmPowerRefusal(ValueError):
    """An input or a network the firm-power rule refuses, by name."""


# ── settings ──────────────────────────────────────────────────────────────────────────────────────


def _positive(name: str, v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise FirmPowerRefusal(f"{name} must be a number, got {v}")
    f = float(v)
    if not (math.isfinite(f) and f > 0.0):
        raise FirmPowerRefusal(f"{name} must be a finite number above 0, got {v}")
    return f


def settings(cfg) -> dict | None:
    """The rule's validated settings, or None when it is off.

    ``{"k", "k_by_period", "target", "duration_h", "unit_mw"}``. ``k`` is the set N-k (0 when only the target is
    set), ``k_by_period`` its count per period where the RAM floor of a plan built in stages set one
    (``coupling.with_ram_k``),
    ``target`` the availability target as a fraction, ``duration_h`` the battery duration D (None when unset;
    refused later only if a battery is credited), ``unit_mw`` the per-asset unit-rating overrides."""
    k = getattr(cfg, "firm_power_k", None)
    target = getattr(cfg, "firm_power_availability_target", None)
    if (k is None or k == 0) and target is None:
        return None
    by_period = {str(P): v for P, v in k.items()} if isinstance(k, dict) else {}
    if by_period:
        k = max(by_period.values())
    if k is None:
        k = 0
    for x in (k, *by_period.values()):
        if isinstance(x, bool) or not isinstance(x, (int, np.integer)) or x < 0:
            raise FirmPowerRefusal(
                f"firm_power_k must be a whole number of units >= 0, got {x}"
            )
    if target is not None:
        from services.study_chain import availability as _av

        try:
            _av.lole_hours(target)  # the agreed metric's own input check
        except _av.MetricInputError as exc:
            raise FirmPowerRefusal(f"firm_power_availability_target: {exc}") from None
        target = float(target)
        if not 0.0 < target < 1.0:
            raise FirmPowerRefusal(
                f"firm_power_availability_target must be a fraction in (0, 1), got {target:g}"
            )
    duration = getattr(cfg, "firm_power_bess_duration_h", None)
    if duration is not None:
        duration = _positive("firm_power_bess_duration_h", duration)
    raw_units = getattr(cfg, "firm_power_unit_mw", None)
    if raw_units is None:
        raw_units = {}
    if not isinstance(raw_units, dict):
        raise FirmPowerRefusal(
            f"firm_power_unit_mw must map asset names to MW, got {raw_units}"
        )
    unit_mw = {
        str(a): _positive(f"firm_power_unit_mw[{a}]", v) for a, v in raw_units.items()
    }
    return {
        "k": int(k),
        "k_by_period": by_period,
        "target": target,
        "duration_h": duration,
        "unit_mw": unit_mw,
    }


def enabled(cfg) -> bool:
    return (
        getattr(cfg, "firm_power_k", None) not in (None, 0)
        or getattr(cfg, "firm_power_availability_target", None) is not None
    )


# ── the facts: everything the row knows before an LP exists ───────────────────────────────────────


def _rating(raw: dict, unit_mw: dict) -> float | None:
    """The unit rating: the settings' override, else ``p_nom_mod``, else (fixed only) the whole p_nom."""
    if raw["name"] in unit_mw:
        return unit_mw[raw["name"]]
    if raw["p_nom_mod"] > 0.0:
        return raw["p_nom_mod"]
    if not raw["extendable"]:
        return raw["p_nom"] if raw["p_nom"] > 0.0 else None
    return None


def _count(name: str, mw: float, rating: float, what: str) -> int:
    units = mw / rating
    whole = round(units)
    if abs(units - whole) > 1e-9 * max(1.0, units):
        raise FirmPowerRefusal(
            f"{name}: {what} {mw:g} MW is not a whole number of {rating:g} MW units ({units:g}); set "
            "firm_power_unit_mw for it"
        )
    return int(whole)


def _k_for_target(
    target: float, fleet: list[tuple[str, float, float]]
) -> tuple[int, float]:
    """The smallest k with P(more than k units out) <= 1 - target over ``fleet`` [(name, rating, q)],
    and that probability. Refused when every unit would have to count as out."""
    from services.adequacy.ram_exchange import FLEET_ALL_OUT, outage_count_pmf

    if not fleet:
        return 0, 0.0  # no generator in the period: nothing can trip
    pmf = outage_count_pmf(q for _n, _r, q in fleet)
    tail = np.clip(1.0 - np.cumsum(pmf), 0.0, 1.0)
    k = next(i for i, t in enumerate(tail) if t <= (1.0 - target) + 1e-15)
    if k >= len(fleet):
        raise FirmPowerRefusal(FLEET_ALL_OUT)
    return int(k), float(tail[k])


def _active(n, comp: str, P) -> pd.Series:
    """The period's activity mask from ``activity.active_mask`` (the engines' own call). Unlike the
    reserve margin's guard, a mask that cannot be read is refused by name, never read as all active:
    that would credit a later vintage, and let it trip, in an earlier period (GK A (60) A1)."""
    from services.adequacy import activity as _activity

    try:
        return _activity.active_mask(n, comp, P)
    except (ValueError, KeyError, AttributeError, TypeError) as exc:
        raise FirmPowerRefusal(
            f"period {P}: the active units in period {P} cannot be read ({comp}: {exc})"
        ) from None


def facts(
    n, cfg, snapshots=None, *, demand_scaled_in_place: bool = False
) -> dict | None:
    """The rule's numbers per period, read from the config and the network alone (no ``n.model``).

    None when the rule is off. Refuses (``FirmPowerRefusal``) a credited extendable with no unit rating, a
    fixed fleet that is not a whole number of units, a credited battery without a duration, an extendable
    with no ``p_nom_max`` or a unit with no outage rate while the target is on, a period with no credited
    unit, and a period whose fleet cannot reach its requirement."""
    st = settings(cfg)
    if st is None:
        return None
    from services.adequacy.demand import off_words

    scope = _adequacy.firm_scope(
        n, cfg, snapshots, demand_scaled_in_place=demand_scaled_in_place
    )
    if scope is None:
        raise FirmPowerRefusal(
            "firm power needs the network's buses and loads; none were found"
        )
    if scope["all_off"]:
        raise FirmPowerRefusal(
            f"firm power: every load is switched off ({off_words(scope['off'])}), so there is "
            "nothing to supply. Switch one on, or turn the firm-power rule off."
        )
    snaps, elec = scope["snapshots"], scope["elec_buses"]
    walk = _adequacy.firm_walk(n, elec)
    imports = _adequacy._grid_imports(n, elec)

    not_credited: list[dict] = []
    credited: list[dict] = []
    for raw in walk:
        reason = None
        if raw["kind"] == "generator" and raw["profile"] is not None:
            reason = "profile"
        elif raw["kind"] == "storage" and not raw["hourly_credit"]:
            reason = "load_side"
        elif raw["energy_limited"]:
            reason = "energy_limited"
        if reason is not None:
            not_credited.append({"name": raw["name"], "reason": NO_CREDIT[reason]})
            continue
        credited.append(raw)
    stores = getattr(n, "stores", None)
    if stores is not None and not stores.empty:
        for s in stores.index:
            if str(stores.at[s, "bus"]) in elec:
                not_credited.append({"name": str(s), "reason": NO_CREDIT["store"]})

    duration = st["duration_h"]
    if duration is None and any(r["kind"] == "storage" for r in credited):
        names = ", ".join(r["name"] for r in credited if r["kind"] == "storage")
        raise FirmPowerRefusal(
            f"firm power credits battery {names} for a duration: set firm_power_bess_duration_h"
        )

    # Which units each period counts: active in the period (A1: an unreadable mask is refused by name)
    # and not behind a grid_import Link in any of its hours. Only a counted unit is held to the rating, whole-unit and
    # outage-rate rules (GK A (60) A2): a unit the rows never count is not refused.
    # Nor one that the site's own network does not reach in every hour (E1-31), as a unit with an hourly
    # profile earns nothing.
    for P in scope["periods"]:
        for comp in ("lines", "transformers", "links"):
            _active(n, comp, P)
    paths = _adequacy.supply_paths(n, imports)
    scoped: list[tuple] = []
    for P in scope["periods"]:
        in_p = (scope["period_of"] == P).to_numpy()
        active = {c: _active(n, c, P) for c in ("generators", "storage_units")}
        hours = n.snapshots.get_indexer(snaps[in_p])
        behind: set[str] = set()
        if imports is not None:
            elec_ways = _adequacy._electrical_ways(paths, elec)
            for group in _adequacy._states([when for _way, when in elec_ways], hours):
                topo = _adequacy._import_topology(
                    n,
                    elec,
                    imports,
                    {way for way, when in elec_ways if when[group[0]]},
                    lambda comp, P=P: _active(n, comp, P),
                )
                behind |= {
                    r["name"]
                    for r in credited
                    if topo["stage_of"].get(r["bus"]) is not None
                }
        over = {
            r["name"]
            for r in credited
            if r["name"] not in behind
            and r["bus"] in paths["over_other"]
            and paths["over_other"][r["bus"]][hours].any()
        }
        cut = {
            r["name"]
            for r in credited
            if r["name"] not in behind | over
            and not paths["local"][r["bus"]][hours].all()
        }
        here = [
            r
            for r in credited
            if bool(active[r["comp"]].get(r["name"], False))
            and r["name"] not in behind | over | cut
        ]
        scoped.append((P, in_p, behind, over, cut, here))
    counted = {r["name"] for *_x, here in scoped for r in here}

    for raw in credited:
        if raw["kind"] == "generator":
            raw["coef"] = raw["p_max_pu_static"]
            raw["rating"] = _rating(raw, st["unit_mw"])
            raw["fixed_units"] = 0
            raw["max_units"] = None
            if raw["name"] not in counted:
                continue
            if raw["extendable"] and raw["rating"] is None:
                raise FirmPowerRefusal(
                    f"{raw['name']}: an extendable unit needs a unit rating to trip (p_nom_mod or "
                    "firm_power_unit_mw)"
                )
            if not raw["extendable"] and raw["rating"] is not None:
                raw["fixed_units"] = _count(
                    raw["name"], raw["p_nom"], raw["rating"], "p_nom"
                )
            if raw["extendable"]:
                if math.isfinite(raw["p_nom_max"]):
                    raw["max_units"] = _count(
                        raw["name"], raw["p_nom_max"], raw["rating"], "p_nom_max"
                    )
        else:
            beta = raw["max_hours"] * raw["efficiency_dispatch"] / duration
            raw["coef"] = max(0.0, min(raw["p_max_pu_static"], beta))
        if (
            st["target"] is not None
            and raw["kind"] == "generator"
            and raw["name"] in counted
        ):
            q = raw["rate"]
            if raw["source"] == "missing" or math.isnan(q) or not 0.0 <= q < 1.0:
                raise FirmPowerRefusal(
                    f"{raw['name']}: no usable outage rate (source {raw['source']}), so the availability "
                    "target cannot count it; set its outage_rate_value"
                )
            if raw["extendable"] and raw["max_units"] is None:
                raise FirmPowerRefusal(
                    f"{raw['name']}: an extendable unit with no p_nom_max has no largest fleet, so the "
                    "availability target cannot count its units; set p_nom_max"
                )

    out_periods: dict[str, dict] = {}
    for P, in_p, behind, over, cut, here in scoped:
        demand_p = scope["demand"][in_p]
        peak = float(demand_p.max()) if len(demand_p) else 0.0
        if not here:
            raise FirmPowerRefusal(
                f"period {P}: no on-site unit is credited for firm power, so the rule cannot be met"
            )
        k = st["k_by_period"].get(str(P), st["k"])
        p_exceed = None
        if st["target"] is not None:
            fleet = []
            for r in here:
                if r["kind"] != "generator":
                    continue
                count = r["max_units"] if r["extendable"] else r["fixed_units"]
                fleet += [(r["name"], r["rating"], r["rate"])] * count
            k_t, p_exceed = _k_for_target(st["target"], fleet)
            k = max(k, k_t)
        units: list[tuple[float, str]] = []
        for r in here:
            if r["kind"] != "generator" or r["rating"] is None:
                continue
            count = (
                (min(k, r["max_units"]) if r["max_units"] is not None else k)
                if r["extendable"]
                else r["fixed_units"]
            )
            units += [(r["rating"], r["name"])] * count
        units.sort(key=lambda u: (-u[0], u[1]))
        trips = units[:k]
        loss = float(sum(mw for mw, _ in trips))
        fixed = float(sum(r["coef"] * r["p_nom"] for r in here if not r["extendable"]))
        terms = [
            {"name": r["name"], "var": r["var"], "coef": float(r["coef"])}
            for r in here
            if r["extendable"] and r["coef"] > 0.0
        ]
        reach = fixed + sum(
            t["coef"] * next(r["p_nom_max"] for r in here if r["name"] == t["name"])
            for t in terms
        )
        required = peak + loss
        if reach + 1e-9 < required:
            raise FirmPowerRefusal(
                f"period {P}: firm power needs {required:,.1f} MW (peak {peak:,.1f} + loss of the {k} largest "
                f"unit(s) {loss:,.1f}) but the credited fleet tops out at {reach:,.1f} MW"
            )
        out_periods[str(P)] = {
            "peak_mw": peak,
            "k": int(k),
            "p_exceed": p_exceed,
            "trip_units": [{"name": nm, "rating_mw": mw} for mw, nm in trips],
            "loss_assumed_mw": loss,
            "required_mw": required,
            "fixed_credit_mw": fixed,
            "terms": terms,
            "behind_import": sorted(behind),
            "over_other": sorted(over),
            "cut_off": sorted(cut),
            "fleet": [
                r["name"]
                for r in here
                if r["kind"] == "generator" and r["rating"] is not None
            ],
        }
    for why in ("behind_import", "over_other", "cut_off"):
        for name in sorted({b for per in out_periods.values() for b in per[why]}):
            not_credited.append({"name": name, "reason": NO_CREDIT[why]})

    from services.study_chain.availability import metric_ref

    return {
        "basis": BASIS,
        "k_setting": st["k"],
        "availability_target": st["target"],
        "metric": metric_ref() if st["target"] is not None else None,
        "bess_duration_h": duration,
        "starts_full": True,
        "credited": [
            {
                "name": r["name"],
                "kind": r["kind"],
                "coef": float(r["coef"]),
                "rating_mw": r.get("rating"),
                "extendable": bool(r["extendable"]),
            }
            for r in credited
        ],
        "not_credited": not_credited,
        "periods": out_periods,
    }


# ── the LP row ────────────────────────────────────────────────────────────────────────────────────


def _wrap_with_firm_power(network, user_fn, cfg, log_queue=None):
    """Chain the firm-power rows after ``user_fn``; ``user_fn`` itself when the rule is off (and any stale
    record from an earlier run is dropped)."""
    if not enabled(cfg):
        if isinstance(network.meta, dict):
            network.meta.pop(META_KEY, None)
        return user_fn
    settings(cfg)  # refuse a bad setting before any build
    strategy = str(getattr(cfg, "solve_strategy", "full") or "full")
    if strategy in (
        "rolling",
        "myopic",
    ):  # also for callers that skip preflight (GK A (60) A5)
        raise FirmPowerRefusal(
            f"firm power is not supported with the '{strategy}' solve strategy: each LP window would get "
            "its own peak and trip instead of one per investment period"
        )

    def wrapped(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        add_rows(n, cfg, snapshots, log_queue=log_queue)

    return wrapped


def add_rows(n, cfg, snapshots, log_queue=None) -> dict:
    """Add one ``firm_power_<P>`` row per period and record the facts on ``n.meta``; returns the facts."""
    f = facts(n, cfg, snapshots, demand_scaled_in_place=True)
    m = n.model
    for P, per in f["periods"].items():
        lhs = []
        for t in per["terms"]:
            if t["var"] not in m.variables:
                continue
            var = m.variables[t["var"]]
            # Coord membership before `.sel`: an inactive extendable is in the frame, not in the coords.
            if t["name"] not in var.indexes["name"]:
                continue
            lhs.append(t["coef"] * var.sel(name=t["name"]))
        rhs = per["required_mw"] - per["fixed_credit_mw"]
        per["row"] = None
        if not lhs:
            # The facts already refused an unreachable period, so the fixed fleet meets it: no row.
            _safe_log(
                log_queue,
                f"[firm power] period {P}: met by the fixed fleet, no row needed",
            )
            continue
        name = f"firm_power_{P}"
        m.add_constraints(sum(lhs) >= rhs, name=name)
        per["row"] = name
        _safe_log(
            log_queue,
            f"[firm power] period {P}: {per['required_mw']:,.1f} MW required after the "
            f"{per['k']} largest unit(s) trip ({per['loss_assumed_mw']:,.1f} MW)",
        )
    if isinstance(n.meta, dict):
        n.meta[META_KEY] = f
    return f


# ── after the solve ───────────────────────────────────────────────────────────────────────────────


def finish(n) -> dict | None:
    """After a solve: per period, the solved firm capacity, the BUILT fleet's actual k-largest loss, the MW
    the unbuilt candidates forced (assumed − actual, when above 0) and the margin left after the actual
    trip. None when the rule was off.

    A built unit count is ``ceil(p_nom_opt / rating)``: a part-built module counts as a whole unit. With a
    ``firm_power_unit_mw`` override on a non-modular extendable (no ``p_nom_mod`` in the LP), the solve can
    build a fraction of a unit, so the built loss is conservative (the fraction trips as a whole unit);
    each period's facts say so in ``built_units_basis`` (GK A (60) A8)."""
    rec = n.meta.get(META_KEY) if isinstance(n.meta, dict) else None
    if not isinstance(rec, dict):
        return None
    by_name = {c["name"]: c for c in rec["credited"]}

    def solved(comp: str, name: str) -> float:
        df = getattr(n, comp)
        col = "p_nom_opt" if "p_nom_opt" in df.columns else "p_nom"
        v = float(df.at[name, col])
        return v if math.isfinite(v) else 0.0

    for per in rec["periods"].values():
        firm = per["fixed_credit_mw"]
        for t in per["terms"]:
            comp = (
                "generators"
                if by_name[t["name"]]["kind"] == "generator"
                else "storage_units"
            )
            firm += t["coef"] * solved(comp, t["name"])
        built: list[float] = []
        for name in per["fleet"]:
            rating = by_name[name]["rating_mw"]
            built += [rating] * int(
                math.ceil(solved("generators", name) / rating - 1e-6)
            )
        built.sort(reverse=True)
        actual = float(sum(built[: per["k"]]))
        per["solved_firm_mw"] = firm
        per["loss_built_mw"] = actual
        per["forced_by_unbuilt_mw"] = max(0.0, per["loss_assumed_mw"] - actual)
        per["margin_after_trip_mw"] = firm - actual - per["peak_mw"]
        per["built_units_basis"] = BUILT_UNITS_BASIS
    return rec


# ── the per-asset cost split ──────────────────────────────────────────────────────────────────────

_NOMINAL = {
    "Generator": ("generators", "p_nom"),
    "StorageUnit": ("storage_units", "p_nom"),
    "Link": ("links", "p_nom"),
    "Store": ("stores", "e_nom"),
    "Line": ("lines", "s_nom"),
    "Transformer": ("transformers", "s_nom"),
}


def cost_split(n, cfg) -> dict:
    """CAPEX, OPEX and total per asset of a solved single-period network, a carrier roll-up, and the
    residual that closes the sum on ``n.objective``.

    ``capex_eur`` is what the LP paid: the coefficient the objective multiplies the capacity by
    (``periodized_costs.periodized_capital_costs``' ``fixed_cost``: annuitised investment plus fixed O&M on
    the modelled horizon's basis) × the solved nominal, extendables only.
    A fixed asset's fixed cost is outside the objective; it is reported as ``capex_fixed_eur`` and is not in
    ``total_eur``. ``opex_eur`` is ``n.statistics.opex`` by asset. ``residual`` holds ``objective_constant``
    (PyPSA's ``-n.objective_constant``: the cost of an extendable's starting capacity, which the rows count
    and the objective does not), ``battery_wear`` where the sizing charged it (`battery_wear`; no payment) and
    ``unexplained`` (custom LP terms; 0 on a plain solve), so
    ``Σ total_eur + objective_constant + battery_wear + unexplained == n.objective`` exactly."""
    if isinstance(n.snapshots, pd.MultiIndex):
        raise FirmPowerRefusal(
            "the cost split reads single-period networks; this one has investment periods"
        )
    objective = getattr(n, "objective", None)
    if objective is None or not math.isfinite(float(objective)):
        raise FirmPowerRefusal("the cost split needs a solved network (no objective)")
    from services.period_utils import in_the_run
    from services.solver.battery_wear import charged, unreadable
    from services.solver.periodized_costs import (
        periodized_capital_costs,
        statistics_view,
    )

    fixed_cost = periodized_capital_costs(n, cfg)
    opex = statistics_view(n).statistics.opex(groupby=["name"])
    opex_of = {
        (str(c), str(a)): float(v)
        for (c, a), v in opex.items()
        if math.isfinite(float(v))
    }
    rows: list[dict[str, Any]] = []
    for comp, (attr, nom) in _NOMINAL.items():
        df = in_the_run(getattr(n, attr))
        if df.empty:
            continue
        ext_col = f"{nom}_extendable"
        costs = fixed_cost.get(attr, {})
        for a in df.index:
            raw_rate = costs.get(str(a), {}).get("fixed_cost", 0.0)
            rate = 0.0 if raw_rate is None else float(raw_rate)
            if not math.isfinite(rate):
                raise FirmPowerRefusal(
                    f"{comp} {a}: its fixed cost is not a finite number ({rate}), so the split cannot price it"
                )
            ext = bool(df.at[a, ext_col]) if ext_col in df.columns else False
            size = float(df.at[a, f"{nom}_opt"]) if ext else float(df.at[a, nom])
            capex = rate * size if ext else 0.0
            ox = opex_of.get((comp, str(a)), 0.0)
            rows.append(
                {
                    "component": comp,
                    "name": str(a),
                    "carrier": str(df.at[a, "carrier"])
                    if "carrier" in df.columns
                    else "",
                    "extendable": ext,
                    "capacity": size,
                    "capex_eur": capex,
                    "opex_eur": ox,
                    "total_eur": capex + ox,
                    "capex_fixed_eur": 0.0 if ext else rate * size,
                }
            )
    by_carrier: dict[str, dict[str, float]] = {}
    for r in rows:
        acc = by_carrier.setdefault(
            r["carrier"], {"capex_eur": 0.0, "opex_eur": 0.0, "total_eur": 0.0}
        )
        for key in acc:
            acc[key] += r[key]
    constant = -float(getattr(n, "objective_constant", 0.0) or 0.0)
    total = float(sum(r["total_eur"] for r in rows))
    wear = float(sum(w["objective_eur"] for w in charged(n)))
    unexplained = float(objective) - total - constant - wear
    return {
        "rows": rows,
        "by_carrier": by_carrier,
        "total_eur": total,
        "residual": {
            "objective_constant": constant,
            **({"battery_wear": wear} if wear else {}),
            **({"battery_wear_unreadable": True} if unreadable(n) else {}),
            "unexplained": unexplained,
        },
        "objective": float(objective),
    }
