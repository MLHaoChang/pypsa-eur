"""
The adequacy STANDARDS the solver enforces and reports — the energy cap
(``ens_cap_permyriad`` / zone ceiling) and the firm-capacity planning reserve
margin — as linopy extra-functionality wrappers, plus the margin's own facts
payload.

Carved out of ``services/solver_service.py`` in the same spirit as the
backend decomposition (spec `2026-09-04-backend-god-file-decomposition-design`):
this is solver-layer code, it is imported back into ``solver_service`` as a
re-export so every existing caller and test keeps its import path, and it
never imports back from there. Which buses and loads are electric comes from
``services/carrier_kind.py``, as for the certification.

These four are the FMEA/adequacy phases' contribution to the solver layer:

* ``_prm_margin`` — the config's margin as a number, with "no standard"
  spelled one way;
* ``_wrap_with_reserve_margin`` — the firm-capacity constraint, per active
  investment period;
* ``_wrap_with_ens_cap`` — the energy-not-served ceiling, system-wide and
  per zone;
* ``reserve_margin_facts`` — what the standard required and what met it,
  read from the config and the network alone, because the LP cannot answer
  it.
"""
from __future__ import annotations

import logging
import math
import re
import time

import numpy as np
import pandas as pd
import pypsa  # noqa: F401  (string annotations below)

from services import period_utils as _period_utils
from services.adequacy.window import snapshot_label as _snapshot_label
from services.carrier_kind import demand_buses, electric_buses, electric_loads
from services.solver.runtime import _safe_log

logger = logging.getLogger(__name__)

#: Every electrical load is switched off: there is no demand to hold a standard against.
NO_LOAD_IN_SERVICE = "Every load is switched off ({names}), so {so}."


def _prm_margin(cfg) -> float | None:
    """The configured reserve margin, or None when no standard is asked for.

    ``<= 0``/non-finite reads as "no margin" in exactly one place so the
    wrapper, the preflight (§3) and the report (§4) can never disagree about
    whether a standard is in force.
    """
    try:
        margin = getattr(cfg, "reserve_margin", None)
        if isinstance(margin, dict):  # each period's own (``coupling.with_ram_floor``)
            margin = max(map(float, margin.values()), default=None)
        margin = float(margin) if margin is not None else None
    except (TypeError, ValueError):
        return None
    if margin is None or not math.isfinite(margin) or margin <= 0:
        return None
    return margin


def _margin_in(cfg, P) -> float:
    """The margin of period ``P``, 0 where none is asked for; a period that a plan built in
    stages doesn't name takes the highest."""
    own = getattr(cfg, "reserve_margin", None)
    if isinstance(own, dict) and str(P) in own:
        return max(0.0, float(own[str(P)]))
    return _prm_margin(cfg) or 0.0


def _wrap_with_reserve_margin(network: "pypsa.Network", user_fn, cfg, log_queue=None):
    """
    Compose the extra_functionality callback with the FIRM-CAPACITY standard
    (planning reserve margin — Phase 8 spec §2).

    Per active investment period P, ONE constraint:

        Σ d_g·P_g (extendable ⇒ the LP variable)
      + Σ d_g·p_nom_g (fixed ⇒ a constant)
      + storage terms                    ≥   (1 + m) · peak_P

    where `m = cfg.reserve_margin` (a fraction; 0.15 == 15 %) and `d` is the
    derating factor built from the SAME occurrence chain the COPT and the MC
    read. Returns ``user_fn`` unchanged when no margin is set, so the LP stays
    untouched for runs that don't need it.

    Five details in here are load-bearing, each because getting it wrong is
    silent and changes the built plan:

    1. **Classification comes from the walk; capacity never does.**
       ``copt._membership_walk(..., keep_zero_capacity=True)`` decides scope,
       ``source`` and ``basis``. Its capacity number is ``solved_capacity``,
       which reads ``p_nom_opt`` — and this wrapper runs at LP *build* time,
       where every extendable's ``p_nom_opt`` is 0.0. Taking capacity from
       there would drop the unbuilt peaker: the exact asset the margin exists
       to force into being. Extendable ⇒ the ``*-p_nom`` variable; fixed ⇒
       ``p_nom``. ``keep_zero_capacity=True`` is what keeps the peaker in the
       walk at all.

    2. **``Generator-p_nom`` is ONE horizon-wide variable** with coords
       ``(name,)`` — there is no period dimension. The variable for a
       ``build_year=2040`` extendable EXISTS while the 2030 constraint is
       built, so both sides are masked with
       ``n.components.<comp>.get_active_assets(P)``; otherwise a 2040 vintage
       satisfies a 2030 standard. When the active EXTENDABLE set is identical
       in every period the per-period constraints share one variable and the
       system degenerates to a single horizon-wide standard at
       ``max_P peak_P`` — recorded as ``horizon_wide`` so the panel can say
       so instead of claiming a per-period standard the LP cannot express.

    3. **Coord membership before ``.sel``.** ``v.sel(name=X)`` raises
       ``KeyError`` when X is absent from the variable's coords, and PyPSA
       builds the nominal variable on ``extendables ∩ active_assets`` — so an
       ``active=False`` extendable is in the frame and not in the coords.
       ``_wrap_with_capex_budget`` and the curtailment wrapper check the same.

    4. **Nothing in ``d`` may default to 1.0.** ``resolve_outage_params``
       returns ``source="missing"`` for any carrier outside the 10-entry
       defaults library. Such a unit splits by EVIDENCE, never by absence: it
       is must-take when it has a ``p_max_pu`` time series (credited at its
       peak-coincidence mean, §2.3) and EXCLUDED from the LHS otherwise —
       because a ``p_max_pu``-shaped fallback would credit a unit the tool
       knows nothing about at 1.0, above a gas unit on a class average
       (0.95). §3's preflight (a later wave) errors on the excluded ones.

    5. **The peak is an UNWEIGHTED MW maximum.** The ENS cap's denominator is
       a weighted ENERGY sum; copying that shape would report a 50× peak on a
       representative-week run with weight 50 and force 50× the capacity. A
       margin is a power standard.

    Slack exclusion uses ``slack.slack_generator_mask`` — BOTH tiers, never
    the ENS cap's ``involuntary_slack_mask``, which excludes only the VoLL
    tier by design: a ``__dsr_`` slack's ``p_nom`` is ``share × bus peak
    load`` and could satisfy any margin by itself.

    The margin is a CONSTRAINT, never a price (plan §1.6): a standard the LP
    can buy its way out of is not a standard.
    """
    if _prm_margin(cfg) is None:
        return user_fn

    def _emit(msg: str) -> None:
        _safe_log(log_queue, f"[PRM] {msg}")

    def reserve_margin_fn(n, snapshots):
        # Every number below comes from `reserve_margin_facts`, which knows
        # nothing about the LP — the same function §3's preflight calls, so
        # the standard it blocks on and the standard this installs cannot
        # drift apart. All this loop adds is the LP terms.
        # Phase 12c-0: inside the wrapper the load transforms are already
        # applied IN PLACE, so the facts read the frame as it stands; the
        # explicit switch is what keeps the LP-basis helper from scaling a
        # scaled frame twice (v3 review, finding 6).
        facts = reserve_margin_facts(n, cfg, snapshots, emit=_emit,
                                     demand_scaled_in_place=True)
        if facts is None:
            return
        # Option (y): an extendable behind a grid import is refused here as
        # in the preflight, never silently left out of the standard.
        if facts.get("import_group_extendable"):
            msg = import_group_extendable_message(facts["import_group_extendable"])
            _emit(msg)
            raise ValueError(msg)
        # GK A on #1998 (4): an extendable grid import, refused the same way.
        if facts.get("import_link_extendable"):
            msg = import_link_extendable_message(facts["import_link_extendable"])
            _emit(msg)
            raise ValueError(msg)
        stash = facts["stash"]
        # Solve-time truth for §4's report and §3's diagnoser: restore reverts
        # the load-scaling transforms, so a post-solve recomputation of these
        # peaks would drift. Cleaned up by run_simulation, like
        # `_ens_cap_targets`.
        n._reserve_margin_targets = stash

        if facts["longer_solve"]:
            _emit(facts["longer_solve"])
        for P, per in stash["periods"].items():
            margin = _margin_in(cfg, P)
            if not margin:
                _emit(f"Period {P}: no reserve margin is asked for.")
                continue
            peak = per["peak_mw"]
            required = per["required_mw"]
            firm_fixed = per["firm_fixed_mw"]
            max_achievable = per["max_achievable_mw"]

            flow = per["flow"]
            if flow is not None and not flow.simple and required > 0:
                from services.solver.margin_flow import add_to_model
                added = add_to_model(n, flow, 1.0 + margin, f"reserve_margin_{P}",
                                     {f'{m["kind"]}:{m["name"]}': m for m, _d in facts["terms"].get(P, ())})
                _emit(
                    f"Period {P}: reserve margin {margin:.1%} — {required:,.1f} MW of derated firm "
                    f"capacity required against a {peak:,.1f} MW peak, delivered to every load "
                    f"through its connections; {firm_fixed:,.1f} MW are there already"
                    + ("." if added else ", and nothing can be built: no constraint added."))
                continue

            terms: list = []
            for mem, d in facts["terms"].get(P, ()):
                vname = mem["var"]
                if vname not in n.model.variables:
                    continue
                var = n.model.variables[vname]
                # Coord membership BEFORE `.sel` — an inactive extendable
                # is in the frame and not in the variable's coords.
                if mem["name"] not in var.indexes["name"]:
                    continue
                terms.append(d * var.sel(name=mem["name"]))

            if not terms:
                # Linopy raises TypeError on a constant constraint, and the
                # nominal variable does not exist at all when nothing
                # extendable is active — a live path (myopic's dispatch-only
                # branch still passes extra_fn). So there is nothing to add:
                # say which way it fell and let §3's preflight own the error.
                if firm_fixed + 1e-9 >= required:
                    _emit(
                        f"Period {P}: reserve margin {margin:.1%} "
                        f"({required:,.1f} MW) already met by {firm_fixed:,.1f} MW "
                        "of derated fixed capacity — no LP constraint needed."
                    )
                else:
                    _emit(
                        f"Period {P}: reserve margin {margin:.1%} needs "
                        f"{required:,.1f} MW of derated capacity but the fleet "
                        f"tops out at {max_achievable:,.1f} MW and nothing "
                        "extendable is active — no constraint added (an "
                        "unreachable margin is a preflight error, not an "
                        "infeasible LP)."
                    )
                continue

            expr = sum(terms)
            cname = f"reserve_margin_{P}"
            try:
                n.model.add_constraints(expr >= required - firm_fixed, name=cname)
                _emit(
                    f"Period {P}: reserve margin {margin:.1%} — "
                    f"{required:,.1f} MW of derated firm capacity required "
                    f"against a {peak:,.1f} MW peak "
                    f"(over {per['n_peak_hours']} peak snapshot(s)); "
                    f"{firm_fixed:,.1f} MW fixed, {len(terms)} extendable "
                    f"term(s) must supply the remaining "
                    f"{max(0.0, required - firm_fixed):,.1f} MW."
                )
            except Exception as exc:
                _emit(
                    f"Period {P}: failed to add the reserve-margin constraint: "
                    f"{exc}. Skipping this period's margin."
                )

    def wrapper(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        reserve_margin_fn(n, snapshots)

    return wrapper


def _wrap_with_ens_cap(network: "pypsa.Network", user_fn, cfg, log_queue=None):
    """
    Compose the extra_functionality callback with the reliability target:
    a per-investment-period cap on unserved ELECTRICAL energy (adequacy
    spec §5.1), plus optional per-zone ceilings (zone = bus `country`).

    For each period P (and, with `ens_zone_cap_multiple` set, each zone z):

        Σ_{t∈P} w_gen[t] · Σ_{slack b ∈ scope} p_shed[b,t]
            ≤ (ens_cap_permyriad / 1e4) [· multiple] × D_{P[,z]}

    where D is the period's (zone's) weighted electrical demand, computed
    INSIDE the callback from n.loads / n.loads_t.p_set at optimize time —
    after the modelling-assumption transforms, so load scalers are already
    applied and the cap is a fraction of the demand the LP actually serves.
    Slack membership via services/adequacy/slack (never name literals);
    "electrical" via ``carrier_kind``, as the certification and the Results
    tab read it, so they can never disagree on scope.

    The cap sums the INVOLUNTARY tier only (spec §4.4): demand response is a
    resource, not unserved energy — the DSR tests assert it stays
    unconstrained by the cap.

    Period restriction is done by ZERO-MASKING the weight vector rather than
    selecting snapshot subsets — sidesteps the MultiIndex .sel pitfalls the
    curtailment wrapper documents. Returns user_fn unchanged when no target
    is set. Rolling/myopic strategies are blocked at preflight (each LP
    window would need its own demand denominator).
    """
    try:
        permyriad = cfg.ens_cap_permyriad
        permyriad = float(permyriad) if permyriad is not None else None
    except (TypeError, ValueError):
        permyriad = None
    if permyriad is None or not math.isfinite(permyriad) or permyriad <= 0:
        return user_fn

    zone_multiple = None
    try:
        zm = cfg.ens_zone_cap_multiple
        if zm is not None and math.isfinite(float(zm)) and float(zm) > 0:
            zone_multiple = float(zm)
    except (TypeError, ValueError):
        zone_multiple = None

    def _emit(msg: str) -> None:
        _safe_log(log_queue, f"[ENS] {msg}")

    def ens_cap_fn(n, snapshots):
        import xarray as xr

        from services.adequacy.slack import involuntary_slack_mask

        gens = getattr(n, "generators", None)
        buses = getattr(n, "buses", None)
        loads = getattr(n, "loads", None)
        if gens is None or gens.empty or buses is None or loads is None:
            return

        elec_buses = demand_buses(n)

        mask = involuntary_slack_mask(gens)
        slack_names = [
            str(g) for g in gens.index[mask]
            if str(gens.at[g, "bus"]) in elec_buses
        ]
        if not slack_names:
            _emit(
                f"Target {permyriad:g}‱ set but no electrical slack "
                "generators exist (voll off?) — cap skipped."
            )
            return
        if "Generator-p" not in n.model.variables:
            _emit("Generator-p variable absent — cap skipped.")
            return
        p_var = n.model.variables["Generator-p"]

        # Energy weights over the LP's snapshots.
        w = _period_utils.snapshot_weights(n, "generators", sns=snapshots)

        # Electrical demand per snapshot: static p_set overridden per-column
        # by loads_t.p_set where present. A load that counts only because the
        # app doesn't know its bus must be served, but buys no allowance.
        from services.adequacy.demand import loads_in_service, off_words, with_loads_off
        wired = electric_loads(n, certain=True)
        on = set(map(str, loads_in_service(n)))
        elec_loads = [l for l in wired if l in on]
        if wired and not elec_loads:
            # The limit stays, at 0 MWh as without these loads: a converter
            # could else run on unserved supply.
            _emit(NO_LOAD_IN_SERVICE.format(names=off_words(wired), so="no shortfall is allowed"))
        elif len(elec_loads) < len(wired):
            _emit(with_loads_off(None, [l for l in wired if l not in on]))
        demand = pd.Series(0.0, index=snapshots)
        p_set_t = getattr(getattr(n, "loads_t", None), "p_set", None)
        for l in elec_loads:
            if p_set_t is not None and l in getattr(p_set_t, "columns", []):
                demand = demand.add(
                    p_set_t[l].reindex(snapshots).fillna(0.0), fill_value=0.0)
            else:
                try:
                    demand = demand + float(loads.at[l, "p_set"] or 0.0)
                except (TypeError, ValueError):
                    continue

        # Period buckets: MultiIndex level 0, or one "ALL" bucket.
        if isinstance(snapshots, pd.MultiIndex):
            period_of = pd.Series(snapshots.get_level_values(0), index=snapshots)
            periods = sorted(set(period_of))
        else:
            period_of = pd.Series("ALL", index=snapshots)
            periods = ["ALL"]

        # Zone of each slack: its bus's country (Task 2). None ⇒ system-only.
        zone_of_slack: dict[str, str] = {}
        if zone_multiple is not None and "country" in buses.columns:
            for g in slack_names:
                b = str(gens.at[g, "bus"])
                zone_of_slack[g] = str(buses.at[b, "country"] or "") if b in buses.index else ""
            zones = sorted(set(zone_of_slack.values()))
            if zones == [""]:
                _emit(
                    "Per-zone ceiling requested but every electrical bus has "
                    "a blank `country` — the ceiling collapses into a second "
                    "system cap (one unnamed zone). Populate bus.country to "
                    "make zones real."
                )
        else:
            zones = []

        snap_coord = p_var.coords["snapshot"]

        # Solve-time truth for the post-solve report (services/adequacy/
        # report.py): restore reverts the load-scaling transforms, so a
        # post-solve recomputation of these denominators would drift.
        # Cleaned up by run_simulation after the report is built.
        stash = {
            "permyriad": permyriad,
            "zone_multiple": zone_multiple,
            "zone_of_bus": {
                str(gens.at[g, "bus"]): z for g, z in zone_of_slack.items()
            },
            "periods": {},
        }
        n._ens_cap_targets = stash

        def _add_cap(name: str, names: list[str], w_masked: pd.Series,
                     cap_mwh: float, label: str) -> None:
            w_xr = xr.DataArray(
                w_masked.values, dims=["snapshot"],
                coords={"snapshot": snap_coord},
            )
            expr = sum((p_var.sel(name=g) * w_xr).sum() for g in names)
            n.model.add_constraints(expr <= cap_mwh, name=name)
            _emit(label)

        for P in periods:
            in_p = (period_of == P)
            w_p = w.where(in_p, 0.0)
            demand_p = float((demand * w_p).sum())
            cap_p = permyriad / 1e4 * demand_p
            stash["periods"][P] = {
                "cap_mwh": cap_p, "demand_mwh": demand_p, "zones": {},
            }
            _add_cap(
                f"ens_cap_{P}", slack_names, w_p, cap_p,
                f"Period {P}: ENS cap {cap_p:,.1f} MWh "
                f"({permyriad:g}‱ of {demand_p:,.0f} MWh electrical demand) "
                f"on {len(slack_names)} slack(s).",
            )
            for z in zones:
                z_names = [g for g in slack_names if zone_of_slack.get(g, "") == z]
                if not z_names:
                    continue
                z_buses = {str(gens.at[g, "bus"]) for g in z_names}
                z_loads = [l for l in elec_loads if str(loads.at[l, "bus"]) in z_buses]
                z_demand = pd.Series(0.0, index=snapshots)
                for l in z_loads:
                    if p_set_t is not None and l in getattr(p_set_t, "columns", []):
                        z_demand = z_demand.add(
                            p_set_t[l].reindex(snapshots).fillna(0.0), fill_value=0.0)
                    else:
                        try:
                            z_demand = z_demand + float(loads.at[l, "p_set"] or 0.0)
                        except (TypeError, ValueError):
                            continue
                z_demand_p = float((z_demand * w_p).sum())
                z_cap = zone_multiple * permyriad / 1e4 * z_demand_p
                stash["periods"][P]["zones"][z] = z_cap
                zlabel = z or "<blank>"
                _add_cap(
                    f"ens_zone_{zlabel}_{P}", z_names, w_p, z_cap,
                    f"Period {P}, zone {zlabel}: ceiling {z_cap:,.1f} MWh "
                    f"({zone_multiple:g}× the target on its own "
                    f"{z_demand_p:,.0f} MWh) on {len(z_names)} slack(s).",
                )

    def wrapper(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        ens_cap_fn(n, snapshots)

    return wrapper


def _wrap_with_import_energy_cap(network: "pypsa.Network", user_fn, cfg,
                                 log_queue=None):
    """
    Compose extra_functionality with the Energy Hub energy import cap (EH
    spec §6, P17 amendment). For each investment period P:

        Σ_{t∈P} w[t] · Σ_{l ∈ metered} η_l[t] · p0[l,t]  ≤  E × Σ_{t∈P} w[t] / 8760

    ``w`` is the ``generators`` snapshot weighting WITHOUT the period's
    ``years`` multiplier — the cap is per YEAR of each period, not per
    period. ``metered`` = ``cfg.import_energy_links``, already oriented
    grid → hub by the pack patch (so η·p0 is the energy delivered to the
    hub); bidirectional Links and rolling/myopic are refused at preflight.
    Added through extra_functionality, not as a PyPSA GlobalConstraint row.
    """
    try:
        cap = cfg.import_energy_cap_mwh_per_year
        cap = float(cap) if cap is not None else None
    except (TypeError, ValueError, AttributeError):
        cap = None
    links = [str(x) for x in (getattr(cfg, "import_energy_links", None) or [])]
    if cap is None or not math.isfinite(cap) or cap < 0 or not links:
        return user_fn

    def _emit(msg: str) -> None:
        _safe_log(log_queue, f"[IMPORT] {msg}")

    def import_cap_fn(n, snapshots):
        import xarray as xr

        present = [l for l in links if l in n.links.index]
        missing = sorted(set(links) - set(present))
        if missing:
            _emit(f"Metered import Link(s) {missing} not on the network — "
                  "left out of the energy cap.")
        if not present:
            _emit("No metered import Link on the network — cap skipped.")
            return
        if "Link-p" not in n.model.variables:
            _emit("Link-p variable absent — cap skipped.")
            return
        p_var = n.model.variables["Link-p"]
        snap_coord = p_var.coords["snapshot"]
        sw = n.snapshot_weightings
        col = "generators" if "generators" in sw.columns else sw.columns[0]
        w = sw.loc[snapshots, col].astype(float)
        if isinstance(snapshots, pd.MultiIndex):
            period_of = pd.Series(snapshots.get_level_values(0), index=snapshots)
            periods = sorted(set(period_of))
        else:
            period_of = pd.Series("ALL", index=snapshots)
            periods = ["ALL"]
        eff_t = getattr(getattr(n, "links_t", None), "efficiency", None)

        def _eff(l) -> pd.Series:
            if eff_t is not None and l in getattr(eff_t, "columns", []):
                return eff_t[l].reindex(snapshots).astype(float)
            return pd.Series(float(n.links.at[l, "efficiency"]), index=snapshots)

        for P in periods:
            w_p = w.where(period_of == P, 0.0)
            budget = cap * float(w_p.sum()) / 8760.0
            expr = None
            for l in present:
                coef = xr.DataArray((w_p * _eff(l)).values, dims=["snapshot"],
                                    coords={"snapshot": snap_coord})
                term = (p_var.sel(name=l) * coef).sum()
                expr = term if expr is None else expr + term
            n.model.add_constraints(expr <= budget, name=f"import_energy_cap_{P}")
            _emit(f"Period {P}: hub import ≤ {budget:,.1f} MWh "
                  f"({cap:,.0f} MWh/yr × {float(w_p.sum()):g} h / 8760) on "
                  f"{', '.join(present)}.")

    def wrapper(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        import_cap_fn(n, snapshots)

    return wrapper


def _grid_imports(n, elec_buses: set[str]) -> list[str] | None:
    """The ``eh_role == "grid_import"`` Links with both ends electrical, or
    None when there is none (the margin is then untouched)."""
    links = getattr(n, "links", None)
    if links is None or links.empty or "eh_role" not in links.columns:
        return None
    imports = [
        str(lk) for lk in links.index
        if str(links.at[lk, "eh_role"]).strip() == "grid_import"
        and str(links.at[lk, "bus0"]) in elec_buses
        and str(links.at[lk, "bus1"]) in elec_buses
    ]
    return imports or None


def _link_value(n, lk: str, attr: str, snaps, worst, default: float,
                comp: str = "links") -> tuple[float, bool]:
    """A Link's (or another ``comp`` branch's) ``attr`` (p_max_pu, p_min_pu,
    efficiency, s_max_pu) over ``snaps``: the time series' ``worst`` (min or
    max) over those snapshots when it has one, else the static column.
    Returns ``(value, from_series)``. A value that is not a finite number
    reads ``default``."""
    ts = getattr(getattr(n, f"{comp}_t", None), attr, None)
    if ts is not None and lk in getattr(ts, "columns", []):
        vals = pd.to_numeric(ts[lk].reindex(snaps), errors="coerce").dropna()
        if len(vals):
            return float(worst(vals)), True
    try:
        v = float(getattr(n, comp).at[lk, attr])
    except (KeyError, TypeError, ValueError):
        return default, False
    return (v if math.isfinite(v) else default), False


def _branch_rated(n, comp: str, name, nom: str) -> bool:
    """Whether a plain branch has a rating to carry power at all (GK A (38)
    (2)): its ``nom`` (s_nom, p_nom) above 0. An EXTENDABLE branch counts at
    its ``*_nom_max`` instead, the most the solve may build: one with
    ``*_nom_max > 0`` is a path, as the LP can size it to carry the flow;
    one capped at 0 is not. (A path only removes the cap, it is never
    credited itself, so this does not touch the extendable refusals.)"""
    df = getattr(n, comp)
    col = nom
    if f"{nom}_extendable" in df.columns and bool(df.at[name, f"{nom}_extendable"]):
        col = f"{nom}_max"
    try:
        v = float(df.at[name, col])
    except (KeyError, TypeError, ValueError):
        return False
    return not math.isnan(v) and v > 0


def _reach(start: set[str], adj: dict[str, set[str]]) -> set[str]:
    seen = set(start)
    stack = list(start)
    while stack:
        for w in adj.get(stack.pop(), ()):
            if w not in seen:
                seen.add(w)
                stack.append(w)
    return seen


def _sccs(nodes: set[str], fwd: dict[str, set[str]]) -> dict[str, int]:
    """Strongly connected components of ``fwd`` restricted to ``nodes``
    (Kosaraju, iterative): ``{bus: component id}``."""
    order: list[str] = []
    seen: set[str] = set()
    for s in sorted(nodes):
        if s in seen:
            continue
        seen.add(s)
        stack = [(s, iter(sorted(fwd[s] & nodes)))]
        while stack:
            v, it = stack[-1]
            for w in it:
                if w not in seen:
                    seen.add(w)
                    stack.append((w, iter(sorted(fwd[w] & nodes))))
                    break
            else:
                stack.pop()
                order.append(v)
    rev: dict[str, set[str]] = {b: set() for b in nodes}
    for a in nodes:
        for b in fwd[a] & nodes:
            rev[b].add(a)
    comp: dict[str, int] = {}
    cid = -1
    for s in reversed(order):
        if s in comp:
            continue
        cid += 1
        comp[s] = cid
        stack2 = [s]
        while stack2:
            for w in rev[stack2.pop()]:
                if w not in comp:
                    comp[w] = cid
                    stack2.append(w)
    return comp


def _import_topology(n, elec_buses: set[str], imports: list[str], open_ways,
                     active) -> dict:
    """Which buses reach the site only through ``grid_import`` Links in ONE
    period and one state of its branches, and by which hops (E3, G2; GK A on #1998 (1)-(3), (7)).

    ``open_ways`` are the ``(from bus, to bus)`` pairs the ordinary branches
    can carry power over (``supply_reach.open_hours``); the imports are left
    out. ``active(comp)`` is the period's activity mask.

    **The site** (G2, GK A (38)) is every bus flagged ``eh_critical``. With
    no flagged bus, it is the chain ends: each ``grid_import`` Link's
    ``bus1`` (their documented orientation: ``bus0`` upstream) that is not
    the ``bus0`` of another ``grid_import`` active in the period, so an
    unflagged chain is still capped at its tightest Link. A Load never makes a
    site: an upstream bus with its own demand is still upstream. A bus with
    a free path to a site bus is site-side and keeps plain credit.

    **The rest** is split into stages (strongly connected over the free
    paths). A stage's hop is where its power goes next: a free path to
    another stage, or its ``grid_import`` Links (bus0 -> bus1) to one stage
    or to the site. A stage that reaches the site only through hops is
    "behind" the import; one that cannot reach it at all is an island and
    keeps plain credit. A stage with hops to several places is credited only
    through its imports straight into the site (none: nothing), and says so.
    The imports are structural: one not active in the period is a hop rated
    0 MW, not a missing hop.

    Returns ``{"stage_of": {bus: stage}, "next": {stage: (target, links,
    fanout)}}`` for the behind stages, where ``target`` is a stage,
    ``"SITE"`` or None, and ``links`` is empty for a free hop."""
    from services.solver.process_uc import flag_column

    links = n.links
    fwd: dict[str, set[str]] = {b: set() for b in elec_buses}
    for a, b in open_ways:
        if a in fwd and b in fwd and a != b:
            fwd[a].add(b)
    link_act = active("links")

    # GK A (38) (1): the flagged buses only; with no flag, the chain ends:
    # each import's bus1 that is not the bus0 of another import active in
    # this period. A Load never makes a site (a 0 MW one upstream included).
    site = {str(b) for b in n.buses.index[flag_column(n.buses, "eh_critical")]
            } & elec_buses
    if not site:
        feeds = {str(links.at[lk, "bus0"]) for lk in imports
                 if bool(link_act.get(lk, False))}
        site = {str(links.at[lk, "bus1"]) for lk in imports} - feeds

    rev: dict[str, set[str]] = {b: set() for b in fwd}
    for a, outs in fwd.items():
        for b in outs:
            rev[b].add(a)
    free = _reach(site & set(fwd), rev)
    rest = set(fwd) - free
    scc = _sccs(rest, fwd)

    # targets[stage][target] = {"free": bool, "links": set}
    targets: dict[int, dict] = {s: {} for s in set(scc.values())}
    for a in rest:
        for b in fwd[a]:
            if scc[b] != scc[a]:
                targets[scc[a]].setdefault(
                    scc[b], {"free": False, "links": set()})["free"] = True
    for lk in imports:
        t, h = str(links.at[lk, "bus0"]), str(links.at[lk, "bus1"])
        if t in free:
            continue
        hs = "SITE" if h in free else scc[h]
        if hs == scc[t]:
            continue
        targets[scc[t]].setdefault(hs, {"free": False, "links": set()})["links"].add(lk)

    behind = {s for s, tg in targets.items() if "SITE" in tg}
    grew = True
    while grew:
        grew = False
        for s, tg in targets.items():
            if s not in behind and any(t in behind for t in tg):
                behind.add(s)
                grew = True

    nxt: dict[int, tuple] = {}
    for s in behind:
        tg = {t: v for t, v in targets[s].items() if t == "SITE" or t in behind}
        if len(tg) == 1:
            (t, v), = tg.items()
            nxt[s] = (t, () if v["free"] else tuple(sorted(v["links"])), False)
        elif "SITE" in tg:
            nxt[s] = ("SITE", tuple(sorted(tg["SITE"]["links"])), True)
        else:
            nxt[s] = (None, (), True)
    return {"site": site, "stage_of": {b: scc[b] for b in rest if scc[b] in behind},
            "next": nxt}


def _import_paths(topo: dict) -> dict[int, list[tuple]]:
    """Each behind stage's hops to the site (or to a dead end), in order."""
    paths: dict[int, list[tuple]] = {}
    for s in topo["next"]:
        path, cur, seen = [], s, set()
        while cur in topo["next"] and cur not in seen:
            seen.add(cur)
            path.append(topo["next"][cur])
            cur = topo["next"][cur][0]
        paths[s] = path
    return paths


def _import_trees(topo: dict) -> tuple[dict[int, int], dict[int, set[str]]]:
    """Each behind stage's root (the last stage before the site or a dead
    end) and each root's ``grid_import`` Links: one tree is one group."""
    nxt = topo["next"]
    root_of: dict[int, int] = {}
    for s, path in _import_paths(topo).items():
        cur = s
        for t, _l, _f in path:
            if t in nxt:
                cur = t
        root_of[s] = cur
    tree_links: dict[int, set[str]] = {}
    for s in nxt:
        tree_links.setdefault(root_of[s], set()).update(nxt[s][1])
    return root_of, tree_links


def supply_paths(n, imports: list[str] | None) -> dict:
    """What the reserve margin and the firm-power rule read of the network's
    branches, hour by hour (E1-31; ``adequacy.supply_reach``)::

        {"ways":      {(comp, name): open_hours} of the ordinary branches,
         "arrives":   {bus: bool per hour}, the branches as they are,
         "local":     the same without the ``grid_import`` Links,
         "connected": the same with every ``grid_import`` Link taken as open,
         "over_other": {bus: bool per hour}, see ``_only_over_other_carriers``;
                       ``local`` is False in these hours,
         "import_ways", "served"}

    A bus is reached when an open path leads from it, over buses of any
    carrier, to a Load or an ``eh_critical`` bus. ``connected`` says when a
    supply counts at all: what an import lets in is the import cap's to say.
    A network with neither Load nor critical bus has nothing to reach, and
    every bus counts."""
    from services.adequacy.supply_reach import BRANCHES, open_hours, reach_through
    from services.solver.process_uc import flag_column

    served = {str(b) for b in n.loads["bus"]} | {
        str(b) for b in n.buses.index[flag_column(n.buses, "eh_critical")]}
    targets = served or {str(b) for b in n.buses.index}
    imp = set(imports or ())
    ways: dict[tuple, dict] = {}
    import_ways: dict[tuple, dict] = {}
    for comp in BRANCHES:
        for name in getattr(n, comp).index:
            into = import_ways if comp == "links" and str(name) in imp else ways
            into[(comp, name)] = open_hours(n, comp, name, planning=True)
    local = reach_through(n, ways.values(), targets)
    arrives = connected = local
    if imp:
        always = np.ones(len(n.snapshots), dtype=bool)
        taken_open = [{(str(n.links.at[lk, "bus0"]), str(n.links.at[lk, "bus1"])): always}
                      for lk in imports]
        arrives = reach_through(n, [*ways.values(), *import_ways.values()], targets)
        connected = reach_through(
            n, [*ways.values(), *import_ways.values(), *taken_open], targets)
    paths = {"ways": ways, "import_ways": import_ways, "served": targets,
             "arrives": arrives, "local": local, "connected": connected, "over_other": {}}
    if imp:
        over = _only_over_other_carriers(n, imports, paths)
        paths["over_other"] = over
        paths["local"] = {b: when & ~over[b] if b in over else when for b, when in local.items()}
    return paths


def _electrical_ways(paths: dict, elec_buses: set[str]) -> list[tuple[tuple, np.ndarray]]:
    """``[((from, to), bool per hour)]`` of the ordinary branches between
    electrical buses: what ``_import_topology`` follows."""
    return [(way, when) for branch in paths["ways"].values()
            for way, when in branch.items()
            if way[0] in elec_buses and way[1] in elec_buses]


def _only_over_other_carriers(n, imports: list[str], paths: dict) -> dict[str, np.ndarray]:
    """``{electrical bus: bool per hour}``: when a bus reaches a load or a
    critical bus only over another carrier, such as hydrogen, and then a
    ``grid_import`` Link. Its supply counts 0 (GK A on E1-31): what arrives
    depends on the size and losses of the plants on the way, and the import's
    cap follows electrical branches only. Buses for which it never holds are
    left out."""
    from services.adequacy.activity import period_blocks

    elec_buses = electric_buses(n)
    all_ways = [(way, when) for branch in paths["ways"].values() for way, when in branch.items()]
    elec_ways = _electrical_ways(paths, elec_buses)
    if len(elec_ways) == len(all_ways):
        return {}
    out: dict[str, np.ndarray] = {}
    for P, start, end in period_blocks(n.snapshots):
        for h in _states([when for _way, when in all_ways], np.arange(start, end)):
            behind = set(_import_topology(
                n, elec_buses, imports, {way for way, when in elec_ways if when[h[0]]},
                lambda comp, P=P: active_mask(n, comp, P))["stage_of"])
            back: dict[str, set[str]] = {str(b): set() for b in n.buses.index}
            beside: dict[str, set[str]] = {b: set() for b in back}      # past no bus behind it
            for (a, b), when in all_ways:
                if when[h[0]] and a in back and b in back:
                    back[b].add(a)
                    if not {a, b} & behind:
                        beside[b].add(a)
            by_itself = _reach(paths["served"] - behind, beside)
            for bus in (elec_buses & _reach(behind, back)) - behind - by_itself:
                if paths["connected"][bus][h[0]]:
                    out.setdefault(bus, np.zeros(len(n.snapshots), dtype=bool))[h] = True
    return out


def branch_limits_change_the_margin(n, cfg) -> bool:
    """Whether a margin from before issue 07 can differ from today's
    (``solve_rules``): a branch other than a grid import holds something back
    or loses some of it, a grid import loses some, or what the imports let in
    was averaged. With a size to be chosen that the plain sum can't stand in
    for, the two rules can differ at any size between none and the largest, so
    the answer is yes. The same where it takes long to work out."""
    if _prm_margin(cfg) is None:
        return False
    elec_buses = electric_buses(n)
    imports = set(_grid_imports(n, elec_buses) or ())
    from services.solver.margin_flow import only_imports_bind

    facts = reserve_margin_facts(n, cfg, seconds=1.0)
    if facts["too_slow"]:
        return True
    try:
        return any(
            per["flow"] is not None and per["required_mw"] > 0
            and (per["import_averaged"] or per["flow"].open and not per["flow"].simple or not only_imports_bind(
                per["flow"], per["largest"], imports, elec_buses, time.monotonic() + 1.0))
            for per in facts["stash"]["periods"].values())
    except TimeoutError:
        return True


def ring_changes_the_margin(n, cfg) -> bool:
    """Whether a margin from before issue 09 can differ from today's (``solve_rules``): a line or transformer of a
    ring can reach its limit in a peak hour. Where that takes long to work out, the answer is yes."""
    if _prm_margin(cfg) is None:
        return False
    facts = reserve_margin_facts(n, cfg, seconds=1.0)
    return bool(facts["too_slow"]) or any(
        per["flow"] is not None and per["required_mw"] > 0 and any(g.ringed for g in per["flow"].groups)
        for per in facts["stash"]["periods"].values())


def batteries_change_the_margin(n, cfg) -> bool:
    """Whether a margin from before the battery rule can differ from today's (``solve_rules``): it counts a battery
    for less than in full."""
    if _prm_margin(cfg) is None or n.storage_units.empty:
        return False
    facts = reserve_margin_facts(n, cfg, seconds=1.0)
    return facts is not None and any(
        row.get("battery_reason") and (row["extendable"] or row["capacity_mw"] > 0) for row in facts["stash"]["assets"])


def reach_changes_the_margin(n, cfg) -> bool:
    """Whether a margin or firm-power figure from before E1-31 can differ
    from today's (``solve_rules``): a supply that runs in an hour in which it
    reaches no load, or, beside a ``grid_import`` Link, an ordinary branch
    that was read otherwise (open in some hours of its own periods only, on an
    energization schedule, or a Link with a port that is not fed)."""
    from services.solver import firm_power

    if _prm_margin(cfg) is None and not firm_power.enabled(cfg):
        return False
    from services.adequacy.activity import period_blocks
    from services.adequacy.energization import energized_mw_by_period

    elec_buses = electric_buses(n)
    imports = _grid_imports(n, elec_buses)
    paths = supply_paths(n, imports)
    blocks = list(period_blocks(n.snapshots))
    for comp in ("generators", "storage_units"):
        df = getattr(n, comp)
        running = [(active_mask(n, comp, P), start, end) for P, start, end in blocks]
        for name in df.index:
            bus = str(df.at[name, "bus"])
            if bus not in elec_buses or not _branch_rated(n, comp, name, "p_nom"):
                continue
            over = paths["over_other"].get(bus, np.zeros(len(n.snapshots), dtype=bool))
            counted = paths["connected"][bus] & ~over
            if any(bool(on.get(name, False)) and not counted[a:b].all()
                   for on, a, b in running):
                return True
    if imports is None:
        return False
    for (comp, name), ways in paths["ways"].items():
        df = getattr(n, comp)
        ends = [str(df.at[name, c]) for c in df.columns if c.startswith("bus") and c[3:].isdigit()]
        if sum(b in elec_buses for b in ends) < 2:
            continue
        here = [(start, end) for P, start, end in blocks
                if bool(active_mask(n, comp, P).get(name, False))]
        if any(not when[a:b].all() for when in ways.values() for a, b in here):
            return True
        if comp == "links" and _branch_rated(n, comp, name, "p_nom") and (
                energized_mw_by_period(n, str(name)) is not None
                or ways and any((ends[0], b) not in ways for b in ends[1:] if b in elec_buses)):
            return True
    return False


def _states(rows: list[np.ndarray], hours: np.ndarray) -> list[np.ndarray]:
    """``hours`` (positions) split into groups in which every row of booleans
    keeps its value, in order of first appearance."""
    varying = [r[hours] for r in rows if r[hours].any() and not r[hours].all()]
    if not varying:
        return [hours]
    _u, first, state = np.unique(
        np.vstack(varying), axis=1, return_index=True, return_inverse=True)
    state = np.ravel(state)
    return [hours[state == k] for k in np.argsort(first)]


def _shut_branches(n, bus: str, paths: dict, hours: np.ndarray) -> list[str]:
    """The branches that keep the supply at ``bus`` from every load in
    ``hours``: each starts where its power can still go, carries none in one
    of the hours, and leads on toward a load. Empty when none is there."""
    def _ends(comp, name):
        df = getattr(n, comp)
        b0 = str(df.at[name, "bus0"])
        if comp != "links":
            b1 = str(df.at[name, "bus1"])
            return [(b0, b1), (b1, b0)]
        return [(b0, str(df.at[name, c])) for c in df.columns
                if c.startswith("bus") and c[3:].isdigit() and c != "bus0"]

    ways = {**paths["ways"], **paths["import_ways"]}
    ends = {key: _ends(*key) for key in ways}
    back: dict[str, set[str]] = {}
    for pairs in ends.values():
        for a, b in pairs:
            back.setdefault(b, set()).add(a)
    toward = _reach(set(paths["served"]), back)
    shut: set[str] = set()
    for group in _states([w for branch in ways.values() for w in branch.values()], hours):
        fwd: dict[str, set[str]] = {}
        for branch in ways.values():
            for (a, b), when in branch.items():
                if when[group[0]]:
                    fwd.setdefault(a, set()).add(b)
        here = _reach({bus}, fwd)
        shut |= {str(name) for (_c, name), pairs in ends.items()
                 if any(a in here and b not in here and b in toward for a, b in pairs)}
    return sorted(shut)


def _rated_zero(n, names) -> set[str]:
    """Those of the named branches that are rated 0 MW (or MVA)."""
    return {name for comp, nom in (("lines", "s_nom"), ("transformers", "s_nom"), ("links", "p_nom"))
            for name in names
            if name in getattr(n, comp).index and not _branch_rated(n, comp, name, nom)}


def not_counted_message(not_counted: dict[str, list[str]], *, has_data: bool = False,
                        rated_zero=(), imports=None) -> str:
    """The ONE text for the supplies the margin leaves out because no open
    path leads to a load, shared by the preflight and the solve log. Five
    names at most, of supplies and of the shut branches of each. ``has_data``:
    these supplies have outage data and are shut off in every peak hour; the
    others are shut off in every hour, so they need none. ``imports``: the
    ``grid_import`` Links (None: every branch is one)."""
    def first(names: list[str]) -> str:
        more = f" and {len(names) - 5} more" if len(names) > 5 else ""
        return ", ".join(names[:5]) + more

    def branch(name: str) -> str:
        return f"“{name}”" + (", rated 0" if name in rated_zero else "")

    supplies = first([
        f"“{name}” " + (f"(behind {first([branch(b) for b in shut])})" if shut
                        else "(no connection leads from it to a load)")
        for name, shut in sorted(not_counted.items())])
    branches = {b for shut in not_counted.values() for b in shut}
    one_supply, one_branch = len(not_counted) == 1, len(branches) == 1
    noun = "grid import" if imports is None or branches <= set(imports) else "connection"
    supply, needs, it = (("supply", "needs", "it") if one_supply
                         else ("supplies", "need", "they"))
    this, carries, the_branch = (
        (f"This {noun}", "carries", f"the {noun.split()[-1]}") if one_branch
        else (f"These {noun}s", "carry", f"the {noun.split()[-1]}s"))
    out = f"The reserve margin leaves out supply that cannot reach the site: {supplies}."
    when = "peak hour" if has_data else f"hour when the {supply} could run"
    if branches:
        out += f" {this} {carries} no power in any {when}"
        out += "." if has_data else f", so the {supply} {needs} no outage data."
        no_rating = branches & set(rated_zero)
        if no_rating == branches:
            fix = f"give {the_branch} a rating above 0"
        elif no_rating:
            fix = f"open {the_branch} in those hours and give those rated 0 a rating"
        else:
            fix = f"let {the_branch} carry power in those hours"
    else:
        fix = f"connect the {supply} to a load"
    if not has_data:
        fix += f" and enter outage data for the {supply}"
    return f"{out} If {it} should count, {fix}."


def _uncounted_feeding(n, buses: list[str], paths: dict, hours: np.ndarray, counted: set, active) -> list[str]:
    """What feeds these buses in some peak hour although the margin counts nothing of it: a Store, a unit
    without a credit, one at a bus that is not electrical."""
    from services.adequacy.slack import slack_generator_mask
    from services.adequacy.supply_reach import reach_through

    near = reach_through(n, [*paths["ways"].values(), *paths["import_ways"].values()], set(buses))
    slack = slack_generator_mask(n.generators) if len(n.generators) else {}
    out = []
    for comp, kind in (("stores", "store"), ("generators", "generator"), ("storage_units", "storage")):
        on = active(comp) if len(getattr(n, comp)) else {}
        for name, bus in getattr(n, comp)["bus"].items():
            if (kind, str(name)) in counted or (kind == "generator" and bool(slack.get(name, False))):
                continue
            if bool(on.get(name, False)) and str(bus) in near and near[str(bus)][hours].any():
                out.append(str(name))
    return sorted(out)


def unreachable_text(n, margin: float, where: str, per: dict) -> str:
    """The check's text for a margin that no plan can reach: what is missing, the peak hour that decides and why, and
    what helps. ``per``: the period's entry in the stash."""
    from services.solver.margin_flow import in_the_hours, quoted

    deciding = per.get("deciding") or {}
    shut, full = deciding.get("shut") or [], deciding.get("at_limit") or []
    out = [
        f"The {margin:.1%} reserve margin{where} can't be reached: it needs {per['required_mw']:,.1f} MW of firm "
        f"capacity for a peak of {per['peak_mw']:,.1f} MW, and with everything at its largest size there are "
        f"{per['max_achievable_mw']:,.1f} MW."]
    dark = False
    if deciding:
        buses = deciding["buses"]
        one = len(buses) < 2
        load = f"the load{'' if one else 's'}" + (f" at {quoted(buses)}" if buses else "")
        when = re.sub(r"(\d\d:\d\d):00$", r"\1", _snapshot_label(n.snapshots[deciding["at"]]))
        causes = [f"{quoted(shut)} {'is' if len(shut) == 1 else 'are'} shut"] if shut else []
        dark = deciding["reaches_mw"] <= 0
        if dark and deciding["uncounted"]:
            out.append(
                f"The peak hour {when} decides: only supply that the margin doesn't count feeds {load}, "
                f"{quoted(deciding['uncounted'])}{', because ' + causes[0] if causes else ''}. The margin counts "
                "generators and storage units at electrical buses, with outage data or a profile, and no stores. So "
                f"it can't be shown for {'this load' if one else 'these loads'}, though "
                f"{'it is' if one else 'they are'} supplied.")
        elif dark:
            out.append(f"The peak hour {when} decides: nothing feeds {load}"
                       f"{', because ' + causes[0] if causes else ''}.")
        else:
            if full:
                causes.append(f"{quoted(full)} {'is at its limit' if len(full) == 1 else 'are at their limits'}")
            if by := deciding["split_by"]:
                single = len(by) == 1
                it = ("it" if single else "they") if by == full else quoted(by)
                causes[-1] += (f", where {it} {'holds' if single else 'hold'} back the connections beside "
                               f"{'it' if single else 'them'}. In a ring, power splits by impedance and can't choose "
                               "its way")
            out.append(
                f"The peak hour {when} decides: {deciding['reaches_mw']:,.1f} MW can reach {load}, and with the "
                f"margin {'it needs' if one else 'they need'} {deciding['needs_mw']:,.1f} MW"
                f"{', because ' + ' and '.join(causes) if causes else ''}.")
        out.append(f"There is too little in {in_the_hours(deciding['hours_short'], per['n_peak_hours'])}.")
    first = f"open {quoted(shut)} in that hour, " if shut else ""
    supply = "allow a larger connection or more supply" if full and not dark else (
        "connect supply that the margin counts" if dark else "allow more supply")
    helps = f"{first}{supply}{' to it' if dark else ''}{'' if dark else ', or lower the margin'}."
    if dark:
        helps = helps.replace("hour, connect", "hour, or connect")
    out.append(helps[0].upper() + helps[1:])
    return " ".join(out)


def left_out_messages(facts: dict) -> list[str]:
    """The texts for ``facts``' ``not_counted`` and ``cut_off``."""
    return [not_counted_message(facts[key], has_data=has_data,
                                rated_zero=facts["rated_zero"], imports=facts["imports"])
            for key, has_data in (("not_counted", False), ("cut_off", True)) if facts.get(key)]


def _import_link_caps(n, P, topo: dict, snaps, links_active, link_q: dict,
                      energized: dict, notes: dict) -> dict[str, tuple]:
    """``{link: (C_l, eff_l, a_l)}`` for every hop Link of the period: ``C_l``
    the MW it can SEND = ``p_nom`` x its p_max_pu (the lowest in the period
    for a time series), at most its energization schedule's minimum in P
    (``energization.energized_mw_by_period``); ``eff_l`` its efficiency (the
    lowest in the period), so that it delivers ``C_l x eff_l`` at most (GK A
    on #1998 (3), (5)). 0 when it is not active in P or its outage rate is
    unusable. ``a_l = 1 - q_l``.
    Records the Links read off a time series in ``notes``."""
    ekey = "all" if P == "ALL" else str(P)
    notes["pu_varies"], notes["eff_varies"] = [], []
    caps: dict[str, tuple] = {}
    for hop in topo["next"].values():
        for lk in hop[1]:
            if lk in caps:
                continue
            if lk not in link_q or not bool(links_active.get(lk, False)):
                caps[lk] = (0.0, 0.0, 0.0)
                continue
            try:
                p_nom = float(n.links.at[lk, "p_nom"])
            except (TypeError, ValueError):
                p_nom = 0.0
            pu, pu_ts = _link_value(n, lk, "p_max_pu", snaps, min, 0.0)
            eff, eff_ts = _link_value(n, lk, "efficiency", snaps, min, 0.0)
            mw = max(0.0, p_nom) * max(0.0, pu) if math.isfinite(p_nom) else 0.0
            e = (energized.get(lk) or {}).get(ekey)
            if e is not None and math.isfinite(e):
                mw = min(mw, max(0.0, e))
            caps[lk] = (mw, max(0.0, eff), 1.0 - link_q[lk])
            if pu_ts:
                notes["pu_varies"].append(lk)
            if eff_ts:
                notes["eff_varies"].append(lk)
    return caps


def import_group_extendable_message(groups: list[dict]) -> str:
    """The ONE sentence for option (y), shared by the preflight and the LP
    wrapper so the two refusals cannot drift."""
    parts = "; ".join(
        f"{', '.join(g['members'])} behind grid_import {', '.join(g['links'])}"
        for g in groups)
    return (
        "The reserve margin cannot credit extendable capacity that reaches "
        f"the site only through a grid import: {parts}. Its delivery is capped "
        "by the connection, which the margin's per-asset LP terms cannot "
        "express. Make the asset fixed, connect it on the site side, or unset "
        "the margin."
    )


def import_link_extendable_message(links: list[str]) -> str:
    """The ONE sentence for an extendable ``grid_import`` Link (GK A on
    #1998 (4)), shared by the preflight and the LP wrapper."""
    return (
        "The reserve margin cannot credit supply behind an extendable grid "
        f"import: {', '.join(links)}. The margin would read the Link's static "
        "p_nom, which the solve ignores for an extendable Link and may build "
        "smaller. Make the grid import fixed (set its p_nom) or unset the "
        "margin."
    )


def _finite(v, default=float("nan")) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def firm_scope(n, cfg, snapshots=None, *, demand_scaled_in_place: bool = False) -> dict | None:
    """The scope both firm-capacity rows read (the reserve margin and the DC
    chain 20 firm-power rule): the electrical buses, the demand series on
    them and the period buckets. None when the network has no buses or
    loads frame.

    ``{"snapshots", "elec_buses", "demand", "period_of", "periods"}``."""
    buses = getattr(n, "buses", None)
    loads = getattr(n, "loads", None)
    if buses is None or loads is None:
        return None
    if snapshots is None:
        snapshots = n.snapshots

    # The supply side: the buses whose units the margin may credit.
    elec_buses = electric_buses(n)

    # ── the demand series, built as _wrap_with_ens_cap builds it
    #    (loads_t.p_set overriding the static value per column), with the
    #    loads on a bus the app doesn't know: the margin must cover them.
    from services.adequacy.demand import demand_frame_for, loads_in_service
    on = set(map(str, loads_in_service(n)))
    wired = electric_loads(n)
    elec_loads = [l for l in wired if l in on]
    demand = pd.Series(0.0, index=snapshots)
    # Phase 12c-0: the LP's demand basis. From a route (preflight, the
    # margin loop, the payload comparison) the frame is scaled through the
    # shared helper; inside the solve wrapper it is already scaled in place
    # and the caller says so.
    p_set_t = demand_frame_for(
        n, cfg, demand_scaled_in_place=demand_scaled_in_place)
    for l in elec_loads:
        if p_set_t is not None and l in getattr(p_set_t, "columns", []):
            demand = demand.add(
                p_set_t[l].reindex(snapshots).fillna(0.0), fill_value=0.0)
        else:
            try:
                demand = demand + float(loads.at[l, "p_set"] or 0.0)
            except (TypeError, ValueError):
                continue

    # Period buckets: MultiIndex level 0, or one "ALL" bucket — the ENS
    # cap's convention, so the two stashes key alike.
    if isinstance(snapshots, pd.MultiIndex):
        period_of = pd.Series(snapshots.get_level_values(0), index=snapshots)
        periods = sorted(set(period_of))
    else:
        period_of = pd.Series("ALL", index=snapshots)
        periods = ["ALL"]
    return {"snapshots": snapshots, "elec_buses": elec_buses, "demand": demand,
            "period_of": period_of, "periods": periods,
            "off": [l for l in wired if l not in on], "all_off": bool(wired) and not elec_loads}


def _load_by_bus(n, cfg, scope: dict, *, demand_scaled_in_place: bool) -> dict[str, np.ndarray]:
    """``firm_scope``'s demand per electrical bus, in MW per hour of the network."""
    from services.adequacy.demand import demand_frame_for

    frame = demand_frame_for(n, cfg, demand_scaled_in_place=demand_scaled_in_place)
    out: dict[str, np.ndarray] = {}
    for load in n.loads.index:
        bus = str(n.loads.at[load, "bus"])
        if bus not in scope["elec_buses"]:
            continue
        if frame is not None and load in getattr(frame, "columns", []):
            mw = frame[load].reindex(n.snapshots).fillna(0.0).to_numpy(dtype=float)
        else:
            mw = np.full(len(n.snapshots), _finite(n.loads.at[load, "p_set"], 0.0))
        out[bus] = out.get(bus, 0.0) + mw
    return out


class ReserveMarginError(ValueError):
    """An input the reserve margin cannot read, refused by name (DC 20 follow-up b). A ``ValueError``,
    so every caller that already shows the margin's ValueError by name shows this one too."""


def active_mask(n, comp: str, P) -> pd.Series:
    """Activity mask for one component frame in period P. Masks BOTH
    sides: a fixed asset not yet built is not a constant either.
    Phase 12d: the mask itself is ``services.adequacy.activity.
    active_mask`` — the SAME call the engines make — so the margin and
    the engines agree by construction (E12 pins the delegation; the import
    is deliberately lazy).

    One case is absorbed, checked up front rather than caught: a known
    PyPSA component the network has no frame for has no assets, so its mask
    is empty. A name PyPSA does not know, and a frame without an ``active``
    column, are refused by name up front. What the engine and PyPSA raise for
    an unknown period or a label that is not a period (``ValueError``,
    ``TypeError``, ``KeyError``) is refused as ``ReserveMarginError``
    naming the component and the period, never an all-True mask that would
    credit a later vintage in an earlier period (DC 20 follow-up b, applying
    GK A (60) A1). Any other exception is a bug and propagates as raised."""
    from pypsa.components.types import component_types_df

    if comp not in set(component_types_df["list_name"]):
        raise ReserveMarginError(
            f"reserve margin: {comp} is not a PyPSA component, so which are "
            f"active in period {P} cannot be read")
    df = getattr(n, comp, None)
    if df is None:
        return pd.Series(dtype=bool)
    if "active" not in df.columns:
        raise ReserveMarginError(
            f"reserve margin: cannot read which {comp} are active in period "
            f"{P}: the {comp} table has no 'active' column")
    from services.adequacy import activity as _activity
    try:
        return _activity.active_mask(n, comp, P)
    except (ValueError, TypeError, KeyError) as exc:
        raise ReserveMarginError(
            f"reserve margin: cannot read which {comp} are active in period "
            f"{P}: {exc}") from exc


def firm_walk(n, elec_buses: set[str]) -> list[dict]:
    """Every candidate firm-capacity member on the electrical buses, classified
    once for both firm-capacity rows (GK A (60) F1). Each row carries the
    evidence; the caller applies its own rule (the margin's derate, or the
    firm-power rule's nameplate) and its own exclusions.

    Generators come from ``copt._membership_walk(keep_zero_capacity=True)``
    with both slack tiers dropped (``slack_generator_mask``); storage is the
    StorageUnits (a ``Store`` has no power rating, so no firm-power credit).

    Row keys: ``name, kind ("generator" | "storage"), comp, bus, var,
    extendable, p_nom, p_nom_max, p_nom_mod, source, basis, rate`` (NaN when
    the source has none) ``, profile`` (the p_max_pu series, or None)
    ``, p_max_pu_static`` (clipped to [0, 1]) ``, energy_limited``, and for
    storage ``hourly_credit`` (``bess_roles``), ``max_hours`` and
    ``efficiency_dispatch``."""
    from services.adequacy.copt import _membership_walk
    from services.adequacy.occurrence import resolve_outage_params
    from services.adequacy.slack import slack_generator_mask
    from services.solver import bess_roles

    rows: list[dict] = []
    gens = getattr(n, "generators", None)
    p_max_pu_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
    profile_cols = set(map(str, list(getattr(p_max_pu_t, "columns", []))))

    if gens is not None and not gens.empty:
        slack = slack_generator_mask(gens)
        has_ext = "p_nom_extendable" in gens.columns
        has_pmp = "p_max_pu" in gens.columns
        has_pmax = "p_nom_max" in gens.columns
        has_mod = "p_nom_mod" in gens.columns
        for g, _cap_unused, _series_unused, occ in _membership_walk(
                n, elec_buses, keep_zero_capacity=True):
            # The walk already applies `slack_generator_mask`; re-stating
            # it here is deliberate. This is the one exclusion whose
            # WRONG version (`involuntary_slack_mask`, which keeps the
            # DSR tier) is a live, plausible mistake — the ENS cap next
            # door uses exactly that one — and a DSR slack sized at
            # `share × bus peak load` can satisfy a margin by itself.
            if bool(slack.get(g, False)):
                continue
            name = str(g)
            rows.append({
                "name": name,
                "kind": "generator",
                "comp": "generators",
                "bus": str(gens.at[g, "bus"]),
                "var": "Generator-p_nom",
                "extendable": bool(gens.at[g, "p_nom_extendable"]) if has_ext else False,
                "p_nom": _finite(gens.at[g, "p_nom"], 0.0),
                "p_nom_max": _finite(
                    gens.at[g, "p_nom_max"], float("inf")) if has_pmax else float("inf"),
                "p_nom_mod": _finite(gens.at[g, "p_nom_mod"], 0.0) if has_mod else 0.0,
                "source": str(occ["source"]),
                "basis": str(occ["basis"] or ""),
                "rate": _finite(occ["rate"]),
                "profile": p_max_pu_t[name] if name in profile_cols else None,
                "p_max_pu_static": max(0.0, min(1.0, _finite(
                    gens.at[g, "p_max_pu"], 1.0) if has_pmp else 1.0)),
                "energy_limited": False,
            })

    sus = getattr(n, "storage_units", None)
    if sus is not None and not sus.empty:
        sparams = resolve_outage_params(n, "storage_units")
        inflow_t = getattr(getattr(n, "storage_units_t", None), "inflow", None)
        inflow_cols = set(map(str, list(getattr(inflow_t, "columns", []))))
        has_ext = "p_nom_extendable" in sus.columns
        has_pmax = "p_nom_max" in sus.columns
        has_mod = "p_nom_mod" in sus.columns
        for s in sus.index:
            name = str(s)
            if str(sus.at[s, "bus"]) not in elec_buses:
                continue
            # DC chain 04 (GK A): the LP's and the MC's role rule. A load-side
            # battery's ride-through is sub-hourly, so it holds no firm capacity
            # (`bess_roles.hourly_credit`). A stale role value is credited as
            # unset here; the solve refuses it by name.
            try:
                role = bess_roles.role_of(sus, s)
            except ValueError:
                role = ""
            row = sparams.loc[s]
            energy_limited = False
            if name in inflow_cols:
                try:
                    energy_limited = bool(
                        float(inflow_t[name].abs().max()) > 0.0)
                except (TypeError, ValueError):
                    energy_limited = False
            if not energy_limited and "inflow" in sus.columns:
                energy_limited = _finite(sus.at[s, "inflow"], 0.0) != 0.0
            rows.append({
                "name": name,
                "kind": "storage",
                "comp": "storage_units",
                "bus": str(sus.at[s, "bus"]),
                "var": "StorageUnit-p_nom",
                "extendable": bool(sus.at[s, "p_nom_extendable"]) if has_ext else False,
                "p_nom": _finite(sus.at[s, "p_nom"], 0.0),
                "p_nom_max": _finite(
                    sus.at[s, "p_nom_max"], float("inf")) if has_pmax else float("inf"),
                "p_nom_mod": _finite(sus.at[s, "p_nom_mod"], 0.0) if has_mod else 0.0,
                "source": str(row["source"]),
                "basis": str(row["basis"] or ""),
                "rate": _finite(row["rate"]),
                "profile": None,
                "p_max_pu_static": max(0.0, min(1.0, _finite(sus.at[s, "p_max_pu"], 1.0)
                                                if "p_max_pu" in sus.columns else 1.0)),
                "energy_limited": energy_limited,
                "hourly_credit": bess_roles.hourly_credit(role),
                "max_hours": _finite(sus.at[s, "max_hours"], 0.0)
                if "max_hours" in sus.columns else 0.0,
                "efficiency_dispatch": _finite(sus.at[s, "efficiency_dispatch"], 1.0)
                if "efficiency_dispatch" in sus.columns else 1.0,
            })
    return rows


def unpriceable_names(unpriceable: list[str], refused_basis: dict[str, str],
                      limit: int = 20) -> str:
    """The first ``limit`` unpriceable assets, sorted, each refused basis
    named beside its asset (LG-13b) — shared by the margin's emitted line
    and the preflight issue."""
    names = [f"{u} ({refused_basis[u]})" if u in refused_basis else u
             for u in sorted(unpriceable)[:limit]]
    return ", ".join(names) + (" …" if len(unpriceable) > limit else "")


def unpriceable_reason(unpriceable: list[str],
                       refused_basis: dict[str, str]) -> str:
    """Why the unpriceable assets are unpriceable, naming only the reasons
    present: a refused basis is never read as "no data" or as the rate
    range (GK A (62) E1, E5)."""
    parts = []
    if any(u not in refused_basis for u in unpriceable):
        parts.append("no outage data, or an outage rate outside [0, 1), and "
                     "no availability profile")
    if refused_basis:
        parts.append("an outage-rate basis other than FOR or EFORd (refused; "
                     "named beside the asset)")
    return "; or ".join(parts)


def reserve_margin_facts(n, cfg, snapshots=None, emit=None, *,
                         demand_scaled_in_place: bool = False,
                         seconds: float | None = None) -> dict | None:
    """
    Everything the firm-capacity standard knows BEFORE an LP exists (§2, §3).

    Returns ``None`` when no margin is set. Otherwise::

        {"stash":   <the §2.6 stash, exactly the four contract keys>,
         "terms":   {period: [(member, derate), …]},   # active extendables
         "unpriceable":     [names excluded for lack of evidence],
         "not_counted":     {name: [branches]},  # no outage data, no way in
         "cut_off":         {name: [branches]},  # outage data, no way in at peak
         "rated_zero":      {branches of the two that are rated 0},
        "deciding":        {period: ``margin_flow.deciding_hour`` at the largest sizes},
        "imports_without_data": [grid imports taken as always available],
        "longer_solve":    how much longer the solve takes, from a minute on, or None,
        "too_slow":        [periods whose figure took longer than ``seconds``],
         "imports":         [grid_import Links],
         "carrier_default": [names credited off a carrier class average],
         "import_group_extendable": [{"members": [...], "links": [...]}],
         "import_link_extendable":  [grid_import Links that are extendable]}

    **Grid imports.** What reaches the site only through ``grid_import``
    Links (``eh_role``, ``_import_topology``) never counts for more than they
    deliver, times their availability. An extendable member behind such a
    Link is not credited and is listed in ``import_group_extendable``; an
    extendable ``grid_import`` Link with something behind it is listed in
    ``import_link_extendable``. The preflight and the LP wrapper refuse both.

    **Only what reaches the site counts, by the hour (E1-31).** A member is
    credited in the peak hours in which an open path leads from its bus to a
    Load or a critical bus (``supply_paths``). The peak hours are split into
    groups in which every branch and every load's part stay the same. ``peak_hours_reached`` on
    its row says how many. A fixed member without outage data that no path
    lets in in any hour is not unpriceable: it keeps a row at derate 0 and is
    named in ``not_counted``; one with data that is shut off in every peak
    hour is named in ``cut_off``.

    **Only what the branches let through counts (issue 07).** The credit is
    what the supplies can deliver to every load at once, each branch at its
    limit (``deliverable``, ``margin_flow``). ``stash["periods"][P]["flow"]``
    holds the equations; where no branch can bind the plain sum stands.

    This is deliberately ONE function rather than two, because §3's preflight
    must answer "can any plan built from this candidate set reach the margin?"
    from the config and the network alone — the LP cannot answer it (linopy
    raises ``TypeError`` on a constant constraint, and ``Generator-p_nom``
    does not exist when nothing extendable is active). Two implementations of
    the derating chain would be two standards: the one the preflight blocks
    on and the one the LP enforces, drifting silently apart on the first
    change to either. The wrapper adds the LP terms; every NUMBER comes from
    here.

    Nothing in this function touches ``n.model``, so it is callable at
    preflight time. It does not write the stash either — the wrapper owns
    that, because the stash is solve-time truth and its lifetime is the
    solve's.
    """
    from services.adequacy.demand import off_words, with_loads_off
    from services.adequacy.occurrence import basis_refusal, resolve_outage_params
    from services.adequacy.supply_reach import reach_through
    from services.solver import margin_flow
    from services.solver.margin_batteries import drawn_as_stores, factor, margin_batteries, not_counted_text

    margin = _prm_margin(cfg)
    if margin is None:
        return None
    until = None if seconds is None else time.monotonic() + seconds

    # Reference duration for the storage haircut. Bounded on the schema; the
    # dataclass validates nothing, so a nonsense value falls back rather than
    # dividing by zero inside the LP build.
    try:
        duration_ref = float(getattr(cfg, "prm_storage_duration_h", 4.0))
    except (TypeError, ValueError):
        duration_ref = 4.0
    if not math.isfinite(duration_ref) or duration_ref <= 0:
        duration_ref = 4.0

    try:
        peak_hours_override = getattr(cfg, "prm_peak_hours", None)
        peak_hours_override = (
            int(peak_hours_override) if peak_hours_override is not None else None)
        if peak_hours_override is not None and peak_hours_override < 1:
            peak_hours_override = None
    except (TypeError, ValueError):
        peak_hours_override = None

    scope = firm_scope(n, cfg, snapshots,
                       demand_scaled_in_place=demand_scaled_in_place)
    if scope is None:
        return None
    if scope["all_off"]:
        if emit is not None:
            emit(NO_LOAD_IN_SERVICE.format(
                so="the reserve margin is skipped", names=off_words(scope["off"])))
        return None
    if scope["off"] and emit is not None:
        emit(with_loads_off(None, scope["off"]))
    snapshots = scope["snapshots"]
    elec_buses = scope["elec_buses"]
    demand = scope["demand"]
    period_of = scope["period_of"]
    periods = scope["periods"]

    # ── membership + classification: the shared walk (`firm_walk`, also read
    #    by the DC chain 20 firm-power row); only the PRM's own rules below ──
    members: list[dict] = []
    unpriceable: list[str] = []
    # LG-13b: assets whose outage-rate basis is refused -> "basis 'X'".
    refused_basis: dict[str, str] = {}
    # No outage data at all: unpriceable unless no import lets it in (below).
    no_data: set[tuple[str, str]] = set()

    p_max_pu_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
    profile_cols = set(map(str, list(getattr(p_max_pu_t, "columns", []))))

    for raw in firm_walk(n, elec_buses):
        name = raw["name"]
        if raw["kind"] == "generator":
            if raw["source"] == "missing":
                # Split by EVIDENCE, not by absence (§2.2).
                if raw["profile"] is None:
                    no_data.add((raw["kind"], name))
                    q = float("nan")
                else:
                    q = 0.0      # no outage data — the profile is all we know
            elif (why := basis_refusal(raw)) is not None:
                unpriceable.append(name)
                refused_basis[name] = why
                continue
            else:
                q = raw["rate"]
                # Whole-branch review S1: a rate outside [0, 1) is as
                # unpriceable as no rate — (1 − q) is not a derate then.
                if math.isnan(q) or not (0.0 <= q < 1.0):
                    unpriceable.append(name)
                    continue
            # Availability: the profile when the unit has one (PyPSA caps
            # dispatch at p_max_pu × p_nom, and a time series overrides
            # the static column), else the static column. NEVER an
            # unconditional 1.0.
            avail_static = raw["p_max_pu_static"]
        else:
            # DC chain 04 (GK A): a load-side battery holds no firm capacity.
            if not raw["hourly_credit"]:
                continue
            if raw["source"] == "missing":
                # Same rule as a generator with no evidence: a storage
                # unit has no availability profile to fall back on, so
                # crediting it would mean defaulting its derate to 1.0.
                no_data.add((raw["kind"], name))
                q = float("nan")
            elif (why := basis_refusal(raw)) is not None:
                unpriceable.append(name)
                refused_basis[name] = why
                continue
            else:
                q = raw["rate"]
                if math.isnan(q) or not (0.0 <= q < 1.0):
                    unpriceable.append(name)
                    continue
            max_hours = raw["max_hours"]
            avail_static = min(1.0, max_hours / duration_ref) if max_hours > 0 else 0.0
        members.append({
            "name": name,
            "kind": raw["kind"],
            "comp": raw["comp"],
            "bus": raw["bus"],
            "var": raw["var"],
            "extendable": raw["extendable"],
            "p_nom": raw["p_nom"],
            "p_nom_max": raw["p_nom_max"],
            "q": q,
            "basis": raw["basis"],
            "source": raw["source"],
            "profile": raw["profile"],
            "avail_static": avail_static,
            "energy_limited": raw["energy_limited"],
        })

    def _active(comp: str, P) -> pd.Series:
        return active_mask(n, comp, P)

    from services.adequacy.window import peak_window

    imports = _grid_imports(n, elec_buses)
    for comp in ("generators", "storage_units", "lines", "transformers", "links"):
        for P in periods:
            _active(comp, P)             # refuses a mask it cannot read, by name
    paths = supply_paths(n, imports)
    # Peak-coincidence window (§2.3): ONE rule, shared with the net-load
    # window the payload selects post-solve (Phase 12b), so the two can
    # only differ by their series. Every snapshot tied with the
    # Nth-highest demand is included.
    peak_idx_of = {P: peak_window(demand[period_of == P], n_override=peak_hours_override)
                   for P in periods}
    hours_of = {P: n.snapshots.get_indexer(snapshots[(period_of == P).to_numpy()])
                for P in periods}

    # ── the grid imports: which members lie behind them, per period from
    #    that period's active branches. No such Link: nothing below runs.
    link_q: dict[str, float] = {}
    link_nodata: list[str] = []
    used: set[str] = set()                       # imports with a supply behind them
    imports_taken: set[str] = set()              # those the figure rests on
    link_bad: list[str] = []
    energized: dict[str, dict | None] = {}
    import_group_extendable: list[dict] = []
    import_link_extendable: list[str] = []
    not_counted: dict[str, list[str]] = {}
    if no_data:
        shut_out: set[tuple[str, str]] = set()
        for m in members:
            key = (m["kind"], m["name"])
            if key not in no_data or m["extendable"]:
                continue
            runs = [hours_of[P] for P in periods
                    if bool(_active(m["comp"], P).get(m["name"], False))]
            if runs and not any(paths["arrives"][m["bus"]][h].any() for h in runs):
                shut_out.add(key)
                not_counted[m["name"]] = sorted({
                    *not_counted.get(m["name"], ()),
                    *_shut_branches(n, m["bus"], paths, np.concatenate(runs))})
        no_data -= shut_out
        unpriceable.extend(sorted(name for _kind, name in no_data))
        members = [m for m in members if (m["kind"], m["name"]) not in no_data]
    # Per period: [(topology or None, the group's hours)], see the docstring.
    groups_of: dict = {}
    solve_flows: list[tuple[int, int]] = []   # per period: how many, for how many different hours
    rows_seen = [paths["connected"][b] for b in sorted({m["bus"] for m in members})]
    ways = margin_flow.ordinary_ways(n, set(imports or ()))
    lines = margin_flow.impedances(n, ways)
    load_mw = _load_by_bus(n, cfg, scope, demand_scaled_in_place=demand_scaled_in_place)
    most = sum(m["p_nom_max"] if m["extendable"] else m["p_nom"] for m in members)
    if imports is not None:
        elec_ways = _electrical_ways(paths, elec_buses)
        rows_seen += [when for _way, when in elec_ways]
    for P in periods:
        at_peak = n.snapshots.get_indexer(peak_idx_of[P])
        at_peak = at_peak if len(at_peak) else hours_of[P]
        rows_here = [*rows_seen, *margin_flow.seen(ways, load_mw, at_peak, most)]
        groups_of[P] = [(None, h) for h in margin_flow.states(rows_here, at_peak)]
    if imports is not None:
        used: set[str] = set()
        ext_groups: dict[tuple, set[str]] = {}
        ext_links: set[str] = set()
        for P in periods:
            topo_of: dict[frozenset, dict] = {}   # many groups have the same branches open
            for g, (_none, h) in enumerate(groups_of[P]):
                open_now = frozenset(way for way, when in elec_ways if when[h[0]])
                if open_now not in topo_of:
                    topo_of[open_now] = _import_topology(
                        n, elec_buses, imports, set(open_now), lambda comp, P=P: _active(comp, P))
                groups_of[P][g] = (topo_of[open_now], h)
            for topo, h in groups_of[P]:
                root_of, tree_links = _import_trees(topo)
                for s_links in tree_links.values():
                    used |= s_links
                held: dict[int, list[dict]] = {}
                for mem in members:
                    st = topo["stage_of"].get(mem["bus"])
                    if st is not None and paths["connected"][mem["bus"]][h[0]]:
                        held.setdefault(root_of[st], []).append(mem)
                for r, mems in held.items():
                    ls = tuple(sorted(tree_links[r]))
                    ext_links |= {lk for lk in ls if bool(n.links.at[lk, "p_nom_extendable"])}
                    ext = {m["name"] for m in mems if m["extendable"]}
                    if ext:
                        ext_groups.setdefault(ls, set()).update(ext)
        by_import = reach_through(
            n, paths["ways"].values(), {str(n.links.at[lk, "bus0"]) for lk in imports})
        if any(by_import[m["bus"]].any() for m in members):
            back = {lk: reach_through(n, paths["ways"].values(), {str(n.links.at[lk, "bus0"])})
                    for lk in imports if lk not in used}
            used |= {lk for lk, near in back.items() if any(near[m["bus"]].any() for m in members)}
        import_group_extendable = [
            {"members": sorted(ms), "links": list(ls)}
            for ls, ms in sorted(ext_groups.items())]
        import_link_extendable = sorted(ext_links)
        from services.adequacy.energization import energized_mw_by_period
        lparams = resolve_outage_params(n, "links")
        for lk in sorted(used):
            row = lparams.loc[lk]
            if str(row["source"]) == "missing":
                # G1: no evidence on the Link itself; its availability is
                # taken as 1 and the facts say so.
                link_q[lk] = 0.0
                link_nodata.append(lk)
            elif (why := basis_refusal(row)) is not None:
                unpriceable.append(lk)
                link_bad.append(lk)
                refused_basis[lk] = why
                continue
            else:
                q = _finite(row["rate"])
                if math.isnan(q) or not (0.0 <= q < 1.0):
                    # Unusable rate: as unpriceable as a generator's, and
                    # the Link carries nothing until it is fixed.
                    unpriceable.append(lk)
                    link_bad.append(lk)
                    continue
                link_q[lk] = q
            energized[lk] = energized_mw_by_period(n, lk)

    if unpriceable and emit is not None:
        emit(
            f"Reserve margin cannot price {len(unpriceable)} asset(s) — "
            f"{unpriceable_reason(unpriceable, refused_basis)}: "
            f"{unpriceable_names(unpriceable, refused_basis)}. They are "
            "EXCLUDED from the firm-capacity total (never credited at 1.0)."
        )

    stash: dict = {
        "margin": margin,
        "horizon_wide": True,
        "periods": {},
        "assets": [],
    }
    batteries = margin_batteries(n, [m["name"] for m in members if m["kind"] == "storage"], periods)
    if batteries is not None and (block := batteries.field())["uses"]:
        stash["batteries"] = block
    if stores := drawn_as_stores(n, periods):
        stash["store_batteries"] = stores
    terms: dict[str, list] = {}
    carrier_default: list[str] = []

    ext_sets: list[frozenset] = []
    # Which members reach the site in some peak hour, and which in none.
    ever_reached: set[tuple[str, str]] = set()
    never_reached: dict[tuple[str, str], dict] = {}
    peaks_missed: dict[tuple[str, str], list[np.ndarray]] = {}

    for P in periods:
        in_p = (period_of == P)
        demand_p = demand[in_p]
        peak = float(demand_p.max()) if len(demand_p) else 0.0
        own = _margin_in(cfg, P)
        needed = 1.0 + own if own else 0.0  # times the load; nothing where no margin is asked for
        required = needed * peak

        peak_idx = peak_idx_of[P]

        active = {c: _active(c, P) for c in ("generators", "storage_units")}
        # Per group of peak hours: its topology and what each member can feed
        # in (all masked for THIS period).
        groups_p = [{"topo": t, "hours": h} for t, h in groups_of[P]]
        window = n.snapshots[np.concatenate([h for _t, h in groups_of[P]])]
        feeds: list[list[tuple]] = [[] for _g in groups_p]
        fixed_rows: dict[str, dict] = {}
        behind_at: set[float] = set()            # availabilities behind an import
        profile_behind = False
        # Phase 12b: the profile frame restricted to this period, ONCE, so the
        # per-member classification below is a column take rather than a
        # per-member reindex of the full column (the shipped-code review
        # measured the latter at +109 % on a 300-member, 3-period network).
        # Under copy-on-write a same-index reindex shares the buffer.
        pmp_period = (p_max_pu_t.reindex(demand_p.index)
                      if p_max_pu_t is not None and len(profile_cols) else None)

        firm_fixed = 0.0
        max_achievable = 0.0
        ext_here: list = []

        for mem in members:
            if not bool(active[mem["comp"]].get(mem["name"], False)):
                continue
            connected = paths["connected"][mem["bus"]]
            is_battery = mem["kind"] == "storage"
            # A battery counts as in the reliability simulation after a failure.
            kept = factor(batteries.use(mem["name"], P)) if is_battery else 1.0
            avail_static = mem["avail_static"] * kept
            # Its credit: the average over all the peak hours, also in the hour
            # that decides (MARGIN-HOUR-1). A single calm hour takes no credit
            # from wind.
            avail = (_finite(mem["profile"].reindex(window).mean(), 0.0)
                     if mem["profile"] is not None and len(peak_idx) else avail_static)
            d = (1.0 - mem["q"]) * avail
            d = max(0.0, min(1.0, d if math.isfinite(d) else 0.0))
            behind_import = False
            reached = 0
            for g, grp in enumerate(groups_p):
                if not connected[grp["hours"][0]]:
                    continue
                reached += len(grp["hours"])
                behind = bool(grp["topo"]) and mem["bus"] in grp["topo"]["stage_of"]
                behind_import |= behind
                if behind and not mem["extendable"] and mem["p_nom"] > 0:
                    behind_at.add(round(d, 9))
                    profile_behind |= mem["profile"] is not None
                if not (behind and mem["extendable"]):       # refused (option y)
                    feeds[g].append((f'{mem["kind"]}:{mem["name"]}', mem["bus"],
                                     None if mem["extendable"] else mem["p_nom"], d))
            if not reached:
                d = 0.0
            if reached:
                ever_reached.add((mem["kind"], mem["name"]))
            elif mem["extendable"] or mem["p_nom"] > 0:
                never_reached[(mem["kind"], mem["name"])] = mem
                peaks_missed.setdefault((mem["kind"], mem["name"]), []).extend(
                    grp["hours"] for grp in groups_p)

            # The plain sums; the flow replaces them after this loop where a
            # branch can bind. An extendable behind a grid_import Link is
            # refused (option y), never credited.
            capacity_mw = None if mem["extendable"] else mem["p_nom"]
            if mem["extendable"]:
                if not behind_import:
                    if d > 0:
                        ext_here.append((mem, d))
                    max_achievable += d * mem["p_nom_max"]
            else:
                firm_fixed += d * mem["p_nom"]
                max_achievable += d * mem["p_nom"]

            # Phase 12h: a rate-zero unit's derate uses NO class average —
            # `(1 - 0) x avail` is the availability alone — so listing it
            # here would make preflight's "derates N assets using carrier
            # class averages" false of it. Its `source` still reads
            # `carrier_default`, which is where the (now unused) rate came
            # from; this list is about what the derate actually used.
            if mem["source"] == "carrier_default" \
                    and _finite(mem["q"], 0.0) > 0.0 \
                    and mem["name"] not in carrier_default:
                carrier_default.append(mem["name"])
            # Phase 12b: the profile leg is STASHED here, restricted to this
            # period, because it is the object the derate above was computed
            # from and it does not survive the restore — the vintage
            # expansion clones `p_max_pu` onto `wind@2030` and the restore
            # drops the column before the payload runs. Only a VARYING
            # profile is kept: a constant one shifts every hour equally and
            # cannot move a window, so stashing it would spend memory on a
            # row that is never netted (plan v4 §2.2, v5.1 §6).
            profile_kind = "none"
            profile_p = None
            avail_flat = avail_static
            if mem["profile"] is not None:
                import numpy as _np
                candidate = (pmp_period[mem["name"]] if pmp_period is not None
                             and mem["name"] in pmp_period.columns
                             else mem["profile"].reindex(demand_p.index))
                vals = candidate.to_numpy(dtype=float)
                fin = vals[_np.isfinite(vals)]
                if fin.size and (fin.max() - fin.min()) > 1e-9:
                    profile_kind = "varying"
                    profile_p = candidate
                else:
                    profile_kind = "constant"
                    avail_flat = float(fin[0]) if fin.size else 0.0
            asset_row = {
                "name": mem["name"],
                "period": str(P),
                "kind": mem["kind"],
                "capacity_mw": capacity_mw,
                "derate": d,
                "q": float(mem["q"]),
                "basis": mem["basis"],
                "source": mem["source"],
                "extendable": bool(mem["extendable"]),
                "energy_limited": bool(mem["energy_limited"]),
                "profile_kind": profile_kind,
                "nettable": profile_kind == "varying",
                "profile": profile_p,
                "peak_hours_reached": reached,
            }
            if is_battery and (why := batteries.reason(mem["name"], P)):
                asset_row |= {"battery_reason": why, "battery_factor": kept,
                              "battery": batteries.original.get(mem["name"], mem["name"])}
            if not connected[hours_of[P]].all():
                # For the net-load window: the hours of the period in which it
                # reaches the site, and its availability without a profile.
                asset_row["reaches"] = pd.Series(connected[hours_of[P]], index=demand_p.index)
                asset_row["avail"] = avail_flat
            stash["assets"].append(asset_row)
            if not mem["extendable"]:
                fixed_rows[f'{mem["kind"]}:{mem["name"]}'] = asset_row
        flow, deciding, largest = None, None, {}
        # Without a load the figure is what can arrive at the site, over its
        # imports; without an import, the plain sum.
        site = set() if peak > 0 else {
            b for grp in groups_p if grp["topo"] for b in grp["topo"]["site"]}
        if peak > 0 or site:
            caps = {}
            if imports is not None:
                caps = _import_link_caps(
                    n, P, {"next": {0: (None, tuple(imports), False)}}, snapshots[in_p.to_numpy()],
                    _active("links", P), link_q, energized, {})
            largest = {f'{m["kind"]}:{m["name"]}': m["p_nom_max"] if m["extendable"] else m["p_nom"]
                       for m in members}
            for comp, nom in (("lines", "s_nom"), ("transformers", "s_nom"), ("links", "p_nom")):
                for name, bound in getattr(n, comp).get(f"{nom}_max", pd.Series(dtype=float)).items():
                    largest[comp, str(name)] = _finite(bound, math.inf)
            flow = margin_flow.period_flow(
                [(grp["hours"], feed) for grp, feed in zip(groups_p, feeds)],
                [*ways, *margin_flow.import_ways(n, caps), *margin_flow.site_ways(site, len(n.snapshots))],
                {margin_flow.SITE: np.ones(len(n.snapshots))} if site else load_mw,
                1.0 if site else peak,
                sum(largest[key] for key in {k for feed in feeds for k, *_r in feed}), lines)
            if flow.whole:
                flow = None
        late = False
        try:
            built = at_most = flow.firm({}, until) if flow is not None else None
            if flow is not None and flow.open:
                # At most: a branch that the solve sizes can hold nothing back, since it needn't be built.
                at_most = margin_flow.unringed(flow).firm(largest, until)
        except TimeoutError:
            late, flow, max_achievable = True, None, math.inf
        if flow is not None and flow.open and not flow.simple:
            if at_most["flows"] > margin_flow.MOST_IN_SOLVE:
                raise ReserveMarginError(margin_flow.too_large_message(at_most["flows"], len(flow.groups)))
            solve_flows.append((at_most["flows"], len(flow.groups)))
        carries = [one["carries"] for got in (built, at_most) for one in got["groups"]] if flow is not None else []
        # Not worked out: every import that a supply can reach.
        imports_taken |= (used if late or None in carries else
                          {name for one in carries for comp, name in one if comp == "links"})
        if flow is not None:
            firm_fixed = built["firm_mw"]
            for key, row in fixed_rows.items():
                row["credit_mw"] = built["by_supply"].get(key, 0.0)
            if flow.simple:
                max_achievable = firm_fixed + sum(d * m["p_nom_max"] for m, d in ext_here)
            else:
                max_achievable = at_most["firm_mw"]
            deciding = margin_flow.deciding_hour(flow, at_most, needed)
            if deciding["reaches_mw"] <= 0:
                deciding["uncounted"] = _uncounted_feeding(
                    n, deciding["buses"], paths, np.concatenate([g["hours"] for g in groups_p]),
                    {(m["kind"], m["name"]) for m in members}, lambda comp, P=P: _active(comp, P))
        terms[str(P)] = ext_here
        ext_sets.append(frozenset(m["name"] for m, _d in ext_here))
        stash["periods"][str(P)] = {
            "peak_mw": peak,
            "peak_snapshots": [_snapshot_label(s) for s in peak_idx],
            "n_peak_hours": int(len(peak_idx)),
            "required_mw": required,
            "firm_fixed_mw": firm_fixed,
            "max_achievable_mw": max_achievable,
            "flow": flow,                       # issue 07; None: the plain sum
            "largest": largest,                 # sizes the solve can reach at most
            "deciding": deciding,               # at the largest sizes; None: the hour with the peak
            "too_slow": late,                   # only with ``seconds``
            "import_averaged": len(behind_at) > 1 or bool(behind_at) and len(imports) > 1
            or profile_behind and len(groups_p) > 1,
            # Phase 12b: the scaled demand series itself, so the payload can
            # select a net-load window on the SAME demand the constraint was
            # built on. Restore reverts the load scaling; a post-solve re-read
            # would be a different system. In memory only, never serialised.
            "demand_mw": demand_p,
            "peak_hours_override": peak_hours_override,
        }

    # One horizon-wide variable set ⇒ one horizon-wide standard at the
    # maximum peak, NOT a per-period one. Say which it is (§2.1).
    stash["horizon_wide"] = len(set(ext_sets)) <= 1
    stash["imports_without_data"] = sorted(set(link_nodata) & imports_taken)

    cut_off = {
        mem["name"]: _shut_branches(n, mem["bus"], paths, np.concatenate(peaks_missed[key]))
        for key, mem in never_reached.items()
        if key not in ever_reached and mem["name"] not in not_counted}
    left_out = {
        "not_counted": not_counted,
        "cut_off": cut_off,
        "rated_zero": _rated_zero(n, sorted({b for d in (not_counted, cut_off)
                                             for bs in d.values() for b in bs})),
        "imports": list(imports or []),
    }
    if emit is not None:
        for text in left_out_messages(left_out):
            emit(text)
        if text := not_counted_text(stash):
            emit(text)

    return {
        **left_out,
        "stash": stash,
        "terms": terms,
        "deciding": {P: per["deciding"] for P, per in stash["periods"].items() if per["deciding"]},
        "imports_without_data": stash["imports_without_data"],
        "longer_solve": margin_flow.longer_solve_text(
            [flows for flows, _g in solve_flows], sum(g for _f, g in solve_flows),
            rings=any(g.ringed for per in stash["periods"].values() if per["flow"] is not None
                      for g in per["flow"].groups)),
        "too_slow": [P for P, per in stash["periods"].items() if per["too_slow"]],
        "unpriceable": unpriceable,
        "refused_basis": refused_basis,
        "carrier_default": carrier_default,
        "import_group_extendable": import_group_extendable,
        "import_link_extendable": import_link_extendable,
    }
