"""
Import-cap + storage-duration scenario levers (Phase 3c).

Discrete planning options at a fixed ENS target — especially for off_grid /
weak_flexible packs. Spec decisions 6–7; plan Phase 3c.

Honesty pins:
* import = planning limit only (not certified interconnector adequacy)
* annual ENS/LOLE ≠ multi-day autonomy; autonomy scenarios are reported
  explicitly via storage_duration hours
"""
from __future__ import annotations

import copy
import logging
import math
import queue
import threading
from collections.abc import Callable, Iterable
from typing import Any

from models.energy_hub import (
    EH_IMPORT_ROLES,
    AvailabilityTarget,
    ImportOverlaySpec,
)
from services.adequacy.solve_basis import reason_text
from services.solver.real_starts import reached_gap, too_close

IMPORT_ROLES = EH_IMPORT_ROLES

logger = logging.getLogger("pypsa_gui.levers")

DEFAULT_LEVER_KINDS: tuple[str, ...] = (
    "import_cap", "storage_duration", "import_energy")
# P17: energy budgets as fractions of what the metered import Links can
# deliver in a year (an absolute MWh ladder cannot fit every network's
# scale; whole-network demand would include grid-side Loads — P17 gate).
DEFAULT_IMPORT_ENERGY_FRACTIONS: tuple[float, ...] = (0.0, 0.25, 0.5)
DEFAULT_IMPORT_CAPS_MW: tuple[float, ...] = (0.0, 25.0, 50.0)
DEFAULT_STORAGE_HOURS: tuple[float, ...] = (4.0, 24.0, 72.0)

HONESTY_NOTES: tuple[str, ...] = (
    "import_is_planning_limit_only",
    "annual_ens_is_not_multi_day_autonomy",
)


class LeverScenarioError(ValueError):
    pass


class LeverNotApplicable(LeverScenarioError):
    """The network has no asset the lever acts on (no import Links, no storage). A study soft-skips the kind;
    every other `LeverScenarioError` is a config error and fails closed."""


class LeverCapRefused(LeverScenarioError):
    """One import cap that a Link's own size rules exclude: the row says so and the other caps still compare."""


def _import_link_ids(n) -> list[str]:
    """Return identifiable import Links only — never guess ``index[0]``.

    Assessor P3c-B2: a missing import identity must raise at apply time,
    not mutate a conversion / random AC Link.
    """
    if n.links is None or n.links.empty:
        return []
    try:
        from services.adequacy.archetypes import select_import_links
        hits = select_import_links(n, ImportOverlaySpec())
        if hits:
            return list(hits)
    except Exception:
        logger.debug("select_import_links failed; falling back to role", exc_info=True)
    if "eh_role" in n.links.columns:
        return [
            str(i) for i in n.links.index
            if str(n.links.at[i, "eh_role"]) in IMPORT_ROLES
        ]
    return []


def _import_links_flow_blocked(n, link_ids: list[str]) -> bool:
    """True when every applied import Link is Class-B islanded (p_*_pu ≈ 0)."""
    if not link_ids or n.links is None or n.links.empty:
        return False
    for name in link_ids:
        if name not in n.links.index:
            continue
        for col in ("p_max_pu", "p_min_pu"):
            if col not in n.links.columns:
                continue
            try:
                v = float(n.links.at[name, col])
            except (TypeError, ValueError):
                continue
            if abs(v) > 1e-12:
                return False
        # Missing pu columns → assume flow allowed (nameplate path).
        if "p_max_pu" not in n.links.columns and "p_min_pu" not in n.links.columns:
            return False
    # All inspected links either missing or pu-clamped to ~0.
    present = [name for name in link_ids if name in n.links.index]
    if not present:
        return False
    for name in present:
        max_pu = float(n.links.at[name, "p_max_pu"]) if "p_max_pu" in n.links.columns else 1.0
        if abs(max_pu) > 1e-12:
            return False
    return True


def annual_electrical_demand_mwh(n) -> float:
    """Σ electrical demand, weighted and annualised per year of horizon."""
    from services.adequacy.demand import loads_in_service
    from services.adequacy.metrics import electrical_columns

    if n.loads is None or n.loads.empty:
        return 0.0
    w = n.snapshot_weightings
    w = w["generators"] if "generators" in w.columns else w.iloc[:, 0]
    hours = float(w.sum())
    if hours <= 0:
        return 0.0
    loads = electrical_columns(n, [str(i) for i in loads_in_service(n)])
    p_set_t = getattr(getattr(n, "loads_t", None), "p_set", None)
    total = 0.0
    for l in loads:
        if p_set_t is not None and l in getattr(p_set_t, "columns", []):
            total += float((p_set_t[l].fillna(0.0) * w).sum())
        else:
            total += float(n.loads.at[l, "p_set"] or 0.0) * hours
    return total * 8760.0 / hours


def import_energy_capability_mwh(n, links: list[str]) -> float:
    """MWh/yr the metered Links could deliver to the hub at full power."""
    import math

    total = 0.0
    for l in links:
        if l not in n.links.index:
            continue
        p_nom = float(n.links.at[l, "p_nom"])
        eff = float(n.links.at[l, "efficiency"]) if "efficiency" in n.links.columns else 1.0
        pu = 1.0
        if "p_max_pu" in n.links.columns:
            v = float(n.links.at[l, "p_max_pu"])
            pu = min(max(v, 0.0), 1.0) if math.isfinite(v) else 1.0
        total += max(p_nom, 0.0) * pu * max(eff, 0.0) * 8760.0
    return total


def default_import_energy_values(n, cfg=None) -> tuple[float, ...]:
    links = [str(x) for x in (getattr(cfg, "import_energy_links", None) or [])]
    base = (import_energy_capability_mwh(n, links) if links
            else annual_electrical_demand_mwh(n))
    return tuple(round(f * base, 3) for f in DEFAULT_IMPORT_ENERGY_FRACTIONS)


def _sized(n, link: str) -> bool:
    """Whether the solve sizes ``link``: extendable, or with size bounds per period."""
    from services.adequacy.energization import built_in_steps

    return ("p_nom_extendable" in n.links.columns and bool(n.links.at[link, "p_nom_extendable"])
            or built_in_steps(n, link))


def _refuse_cap_by_name(n, link: str, cap: float) -> None:
    """LeverCapRefused where ``link``'s own size rules leave no size within ``cap``."""
    from services.adequacy.energization import built_in_steps

    if built_in_steps(n, link):
        raise LeverCapRefused(f"“{link}” has a size limit for each investment period, "
                              "and one import cap can't replace them")
    for column, words in (("p_nom_min", "minimum size"), ("p_nom_set", "set capacity")):
        size = float(n.links.at[link, column]) if column in n.links.columns else math.nan
        if size > cap * (1 + 1e-9):
            raise LeverCapRefused(f"the {words} of “{link}” is {size:g} MW, above this cap")


def _solved_sizes_mw(n, links: list[str], cap: float) -> dict[str, float] | None:
    """The size the solve gave each of ``links``, where one is smaller than it may be under the cap, or has a size
    though a cap of 0 closes it; None else."""
    built = {x: float(n.links.at[x, "p_nom_opt"]) for x in links}
    if cap <= 0:
        return built if any(mw > 1e-3 for mw in built.values()) else None
    if any(mw < min(cap, float(n.links.at[x, "p_nom_max"])) * (1 - 1e-6) for x, mw in built.items()):
        return built
    return None


def _cap_without_effect_mw(largest: dict[str, float], fixed: list[str], cap: float) -> dict[str, float] | None:
    """The ``largest`` size of each Link the solve sizes, where the cap is above them all; None else. No plan
    exceeds them, so such a cap changes nothing, unless a ``fixed`` Link takes it as its size."""
    if cap > 0 and largest and not fixed and all(mw < cap * (1 - 1e-9) for mw in largest.values()):
        return dict(largest)
    return None


def _margin_refusal(n, cfg, links: list[str]) -> str | None:
    """Why the reserve margin refuses the extendable import ``links``, or None."""
    from services.solver.adequacy import reserve_margin_facts

    facts = (reserve_margin_facts(n, cfg, n.snapshots) or {}) if links else {}
    named = facts.get("import_link_extendable")
    if not named:
        return None
    return (f"the reserve margin needs a grid import of a fixed size, and the solve sizes "
            f"{', '.join(f'“{x}”' for x in named)}. Give {'it' if len(named) == 1 else 'them'} a fixed size, "
            "or turn the reserve margin off")


def _pays_for_its_hours(unit) -> bool:
    """Whether the solve prices a StorageUnit's energy: a part scaled by
    `max_hours` with a price above zero (`derive_composite`)."""
    from services.asset_schema.derive import number
    from services.asset_schema.schema import composite_parts

    return any((number(unit.get(p.column("overnight"))) or 0.0) > 0.0
               for p in composite_parts("StorageUnit") if p.scale_by == "max_hours")


def apply_lever_scenario(
    n, kind: str, *, value: float, cfg=None,
) -> tuple[Callable[[], None], dict[str, Any]]:
    """Mutate ``n`` for one lever setting; return ``(undo, mutation)``.

    ``import_energy`` (P17) mutates no network: its ``mutation["cfg_patch"]``
    is applied to the per-option solver config by the caller.
    """
    if kind == "import_energy":
        links = [str(x) for x in (getattr(cfg, "import_energy_links", None) or [])]
        links = [l for l in links if l in n.links.index]
        if not links:
            raise LeverNotApplicable(
                "no metered import Links for import_energy (the weak_flexible "
                "pack orients them)")
        cap = float(value)
        if cap < 0:
            raise LeverScenarioError("import_energy must be >= 0")
        return (lambda: None), {
            "kind": kind,
            "value": cap,
            "unit": "MWh/yr",
            "applied_links": links,
            "cfg_patch": {"import_energy_cap_mwh_per_year": cap,
                          "import_energy_links": links},
            "firmness": "planning_limit_only",
            "autonomy_note": None,
        }
    if kind == "import_cap":
        links = _import_link_ids(n)
        if not links:
            raise LeverNotApplicable("no import Links to apply import_cap")
        cap = float(value)
        # A rung is a limit, not a size (E8-11): a Link the solve sizes stays extendable up to the cap, so its
        # annual cost is in every rung as in the base design. Its entered p_nom stays as it is: PyPSA takes the cost
        # of that part off the objective of every rung and of the base alike, whether it is there already or only a
        # start value, so no difference between them depends on which it is.
        sized = [name for name in links if _sized(n, name)]
        # A cap of 0 closes the Link and keeps its size (below), so no size rule stands against it.
        for name in sized if cap > 0 else ():
            _refuse_cap_by_name(n, name, cap)
        snap = n.links.copy(deep=True)
        ts_snap: dict[str, object] = {}
        for name in links:
            if cap <= 0:
                # E2E review M2: p_nom = 0 is refused by preflight
                # (link_p_nom_invalid). A "no import" rung closes the Link
                # the off_grid way — p_*_pu → 0, p_nom kept.
                n.links.at[name, "p_max_pu"] = 0.0
                n.links.at[name, "p_min_pu"] = 0.0
                for attr in ("p_max_pu", "p_min_pu"):
                    ts = getattr(getattr(n, "links_t", None), attr, None)
                    if ts is not None and name in getattr(ts, "columns", []):
                        ts_snap[(attr, name)] = ts[name].copy()
                        ts[name] = 0.0
            elif name in sized:
                n.links.at[name, "p_nom_max"] = min(float(n.links.at[name, "p_nom_max"]), cap)
            else:
                if "p_nom_max" in n.links.columns:
                    n.links.at[name, "p_nom_max"] = cap
                if "p_nom" in n.links.columns:
                    n.links.at[name, "p_nom"] = cap
            if "p_nom_extendable" in n.links.columns and name not in sized:
                n.links.at[name, "p_nom_extendable"] = False
        # Edge Investment Case: a connection agreement re-applied inside the
        # solve must not lift this planning limit (WP1.4 round 3 #3). A closed
        # Link the solve sizes has no limit on its size: the agreement would
        # write 0 MW as its largest, below a minimum size.
        prior_limits = getattr(n, "_ic_link_limits", None)
        n._ic_link_limits = {**(prior_limits or {}),
                              **{name: cap for name in links if cap > 0 or name not in sized}}
        def undo() -> None:
            n.links = snap
            if prior_limits is None:
                if hasattr(n, "_ic_link_limits"):
                    del n._ic_link_limits
            else:
                n._ic_link_limits = prior_limits
            for (attr, name), series in ts_snap.items():
                getattr(n.links_t, attr)[name] = series
        return undo, {
            "kind": kind,
            "value": cap,
            "unit": "MW",
            "applied_links": links,
            "sized_links": sized,
            "firmness": "planning_limit_only",
            "autonomy_note": None,
        }

    if kind == "storage_duration":
        from services.solver.storage_inventory import SPLIT, list_storages
        # template-e2e 22 S3 (GK A ruling A): the duration lever re-specifies
        # only storage the solve sizes — extendable StorageUnits and split
        # storages whose Store is e_nom_extendable. Fixed storage (an existing
        # UPS) keeps its own max_hours: lengthening it adds uncosted energy and
        # is why the lever rows used not to reconcile with the base design.
        has_su = n.storage_units is not None and not n.storage_units.empty
        su_all = [str(i) for i in n.storage_units.index] if has_su else []
        su_cand = [i for i in su_all
                   if bool(n.storage_units.at[i, "p_nom_extendable"])]
        split_all = [e for e in list_storages(n) if e.layout == SPLIT]
        split = [e for e in split_all
                 if bool(n.stores.at[e.name, "e_nom_extendable"])]
        kept = ([i for i in su_all if i not in su_cand]
                + [e.name for e in split_all if e not in split])
        if not su_cand and not split:
            if kept:
                raise LeverNotApplicable(
                    "no extendable storage to apply storage_duration; fixed "
                    "storage keeps its own duration: " + ", ".join(kept))
            raise LeverNotApplicable("no StorageUnits or split storages (Store + Links) to apply storage_duration")
        hours = float(value)
        if hours <= 0:
            raise LeverScenarioError("storage_duration must be > 0")
        # GK A (AS-11 slice 2): the checks `add_split_storage` applies, from the
        # same helper; an infeasible duration is refused by name, never written
        # to the tag. A tag without a known technology or a c_rate_max skips
        # that check, as before.
        from services.solver.split_storage import STORAGE_TECHNOLOGIES, duration_problem
        bad = []
        for e in split:
            st = n.stores.loc[e.name]
            try:
                c = float(st.get("c_rate_max"))
            except (TypeError, ValueError):
                c = math.inf
            problem = duration_problem(e.name, STORAGE_TECHNOLOGIES.get(str(st.get("storage_technology"))),
                                       hours, hours, c if math.isfinite(c) else math.inf)
            if problem is not None:
                bad.append(problem)
        if bad:
            raise LeverScenarioError(f"storage_duration {hours:g} h is infeasible for split storage "
                                     + "; ".join(bad))
        su_snap = n.storage_units.copy(deep=True) if su_cand else None
        st_snap = n.stores.copy(deep=True) if split else None
        for name in su_cand:
            n.storage_units.at[name, "max_hours"] = hours
        # AS-11: a split storage takes the same duration as the equal
        # StorageUnit: E = hours x P (min_hours = max_hours = hours); the
        # solve sizes the extendable Store.
        for e in split:
            n.stores.at[e.name, "min_hours"] = hours
            n.stores.at[e.name, "max_hours"] = hours
        def undo() -> None:
            if su_snap is not None:
                n.storage_units = su_snap
            if st_snap is not None:
                n.stores = st_snap
        # GK A C1: a StorageUnit priced per MW buys its extra hours for nothing;
        # one with a priced energy part, and a split Store, pay for them.
        uncosted = [i for i in su_cand
                    if not _pays_for_its_hours(n.storage_units.loc[i])]
        note = f"{hours:g} h nameplate autonomy (not a multi-day ENS claim)"
        if uncosted:
            note += ("; extra hours are not costed on a battery without an energy "
                     "price: " + ", ".join(f"“{name}”" for name in uncosted[:5])
                     + (f" and {len(uncosted) - 5} more" if len(uncosted) > 5 else ""))
        return undo, {
            "kind": kind,
            "value": hours,
            "unit": "h",
            "applied_storage": su_cand + [e.name for e in split],
            "kept_storage": kept,
            "energy_costed": not uncosted,
            "firmness": "planning_limit_only",
            "autonomy_note": note,
        }

    raise LeverScenarioError(f"unknown lever kind {kind!r}")


def _refused_option(kind: str, value: float, reason: str) -> dict[str, Any]:
    """The table row of a rung that was not solved, with its reason."""
    return {"kind": kind, "value": value, "unit": "MW", "refusal": reason, "solved_sizes_mw": None,
            "cap_without_effect_mw": None,
            "exceeds_pack_cap": None, "status": "refused", "condition": "refused", "cost_at_target_eur": None,
            "achieved_ens_mwh": None, "cap_mwh": None, "binding_metric": "ens", "meets_target": None,
            "firmness": "planning_limit_only", "autonomy_note": None, "applied": None, "ineffective": False,
            "ineffective_reason": None, "effective_voll": None}


def _detach_solver_model(network) -> None:
    model = getattr(network, "model", None)
    if model is not None and getattr(model, "solver_model", None) is not None:
        model.solver_model = None


def compare_lever_scenarios(
    network,
    cfg,
    *,
    lock,
    stop_event: threading.Event,
    log_queue: queue.Queue | None = None,
    kind: str = "storage_duration",
    values: Iterable[float] | None = None,
    availability: AvailabilityTarget | None = None,
    store: dict | None = None,
    pack_hash: str | None = None,
    assumptions_hash: str | None = None,
    max_solves: int | None = None,
) -> dict[str, Any]:
    """Solve each lever value at a fixed ENS target; return comparison table.

    ``max_solves`` caps the LPs attempted (EH study budget); the loop stops
    before exceeding it and flags ``budget_exhausted``.
    """
    from services.solver.held_reserves import state
    from services.solver_service import SolverConfig, run_simulation

    if kind not in DEFAULT_LEVER_KINDS:
        raise LeverScenarioError(f"unknown lever kind {kind!r}")
    if values is None:
        values = (
            DEFAULT_STORAGE_HOURS if kind == "storage_duration"
            else default_import_energy_values(network, cfg)
            if kind == "import_energy"
            else DEFAULT_IMPORT_CAPS_MW
        )
    values = tuple(float(v) for v in values)
    if len(values) < 1:
        raise LeverScenarioError("need at least one lever value")
    log_queue = log_queue or queue.SimpleQueue()

    ens_cap = None
    if availability is not None:
        ens_cap = availability.ens_cap_permyriad
    if ens_cap is None:
        ens_cap = getattr(cfg, "ens_cap_permyriad", None)
    if ens_cap is None or float(ens_cap) <= 0:
        raise LeverScenarioError(
            "lever compare requires ens_cap_permyriad > 0")

    # import_cap rungs above what the Links are rated for NOW (the pack's cap
    # / the physical connection) are plans the pack does not permit.
    # A Link the solve sizes stays within its largest size whatever the rung, so
    # there a rung above it is permitted and only has no effect (E8-11).
    fixed, largest = [], {}
    if kind == "import_cap":
        links_now = [l for l in _import_link_ids(network)
                     if l in network.links.index]
        fixed = [l for l in links_now if not _sized(network, l)]
        largest = {l: float(network.links.at[l, "p_nom_max"]) for l in links_now if l not in fixed}
    options: list[dict[str, Any]] = []
    solves_attempted = 0
    aborted = False
    budget_exhausted = False
    for val in values:
        if stop_event.is_set():
            aborted = True
            break
        if max_solves is not None and solves_attempted >= max_solves:
            budget_exhausted = True
            break
        _detach_solver_model(network)
        nn = network.copy()
        try:
            undo, mutation = apply_lever_scenario(nn, kind, value=val, cfg=cfg)
        except LeverCapRefused as exc:  # this rung only: the others still compare
            options.append(_refused_option(kind, val, str(exc)))
            continue
        sink: dict = {}
        try:
            cfg_i = copy.copy(cfg) if cfg is not None else SolverConfig()
            for key, v in (mutation.get("cfg_patch") or {}).items():
                setattr(cfg_i, key, v)
            try:
                cfg_i.ens_cap_permyriad = float(ens_cap)
            except Exception:
                pass
            if float(getattr(cfg_i, "voll", 0.0) or 0.0) <= 0:
                cfg_i.voll = 150.0
            status, condition = run_simulation(
                cfg_i, nn, lock, stop_event, log_queue,
                state_update=lambda **kw: sink.update(kw),
                uc_check=False,
            )
            # A preflight refusal builds no LP: not a solve (E2E review M2).
            if condition != "validation_failed":
                solves_attempted += 1
            rep = sink.get("adequacy_report") if isinstance(
                sink.get("adequacy_report"), dict) else {}
            tgt = (rep or {}).get("target") or {}
            system = tgt.get("system") or {}
            cost = (rep or {}).get("cost") or {}
            achieved = system.get("achieved_ens_mwh")
            cap = system.get("cap_mwh")
            meets: bool | None
            if achieved is not None and cap is not None and float(cap) > 0:
                meets = float(achieved) <= float(cap) * (1.0 + 1e-4)
            else:
                meets = None
            ineffective = False
            ineffective_reason = None
            if kind in ("import_cap", "import_energy"):
                applied_links = list(mutation.get("applied_links") or [])
                # Blocked BEFORE the lever (Class-B islanding) — a 0 MW rung
                # blocks the Links itself and is a real option.
                if _import_links_flow_blocked(network, applied_links):
                    ineffective = True
                    ineffective_reason = (
                        f"{kind} no-op under Class-B islanding "
                        "(applied Links have p_max_pu≈0)"
                    )
            exceeds_pack_cap = None
            autonomy_note = mutation.get("autonomy_note")
            if kind == "import_cap" and (fixed or largest):
                # A rung writes its value on each connection, so each is compared with its own size.
                over = [l for l in fixed
                        if float(val) > float(network.links.at[l, "p_nom"]) + 1e-9]
                exceeds_pack_cap = bool(over)
                if over:
                    size = float(network.links.at[over[0], "p_nom"])
                    above = (
                        f"above the connection's current {size:g} MW rating"
                        if len(fixed) == 1 else
                        f"above the current {size:g} MW rating of “{over[0]}” "
                        f"({float(val):g} MW on each of {len(fixed)} connections)")
                    autonomy_note = f"{above}: the pack does not permit this plan"
            if kind == "import_energy":
                pack_cap = getattr(cfg, "import_energy_cap_mwh_per_year", None)
                exceeds_pack_cap = (pack_cap is not None
                                    and float(val) > float(pack_cap) + 1e-9)
                if exceeds_pack_cap:
                    autonomy_note = (
                        f"looser than the pack's own cap of {float(pack_cap):,.0f} "
                        "MWh/yr: the pack does not permit this plan")
            sized = list(mutation.get("sized_links") or [])
            ok = status in ("ok", "optimal")
            options.append({
                "kind": kind,
                "value": val,
                "unit": mutation["unit"],
                "refusal": None if ok else _margin_refusal(nn, cfg_i, sized),
                "solved_sizes_mw": _solved_sizes_mw(nn, sized, val) if ok else None,
                "cap_without_effect_mw": _cap_without_effect_mw(largest, fixed, val) if ok else None,
                "exceeds_pack_cap": exceeds_pack_cap,
                "status": status,
                "condition": condition,
                "island_reserves": state(nn) if ok else None,
                "cost_at_target_eur": cost.get("total_system_cost_eur"),
                "cost_reason": reason_text(cost.get("total_system_cost_reason")),
                **({"reached_gap": gap} if (gap := reached_gap(nn)) is not None else {}),
                "achieved_ens_mwh": achieved,
                "cap_mwh": cap,
                "binding_metric": "ens",
                "meets_target": (
                    bool(meets) and status in ("ok", "optimal")
                    if meets is not None else None),
                "firmness": mutation["firmness"],
                "autonomy_note": autonomy_note,
                "applied": mutation,
                "ineffective": ineffective,
                "ineffective_reason": ineffective_reason,
                "effective_voll": float(cfg_i.voll),
            })
        finally:
            try:
                undo()
            except Exception:
                logger.exception("lever scenario undo failed for %s=%s", kind, val)
            _detach_solver_model(nn)

    solved = [
        o for o in options
        if o.get("status") in ("ok", "optimal") and not o.get("ineffective")
    ]
    costs = _distinct_costs(solved)
    out = {
        "kind": kind,
        "certify_method": "ens",
        "ens_cap_permyriad": float(ens_cap),
        "import_firmness": "planning_limit_only",
        "honesty_notes": list(HONESTY_NOTES),
        "pack_hash": pack_hash,
        "assumptions_hash": assumptions_hash,
        "options": options,
        "reserves_note": reserves_note(options),
        "solves_attempted": solves_attempted,
        "aborted": aborted,
        "budget_exhausted": budget_exhausted,
        "comparable_solved": len(solved),
        "distinct_costs": len(costs),
    }
    if store is not None:
        store["eh_lever_comparison"] = out
    return out


def _distinct_costs(solved: Iterable[dict[str, Any]]) -> list[float]:
    """The options' costs, each once: two that differ only by the solver's rounding, or by less than their plans'
    gaps, are one cost, not a choice."""
    distinct: list[dict[str, Any]] = []
    priced = [o for o in solved if o.get("cost_at_target_eur") is not None]
    for o in sorted(priced, key=lambda o: float(o["cost_at_target_eur"])):
        cost = float(o["cost_at_target_eur"])
        if not distinct or not (math.isclose(cost, float(distinct[-1]["cost_at_target_eur"]), rel_tol=1e-9)
                                or too_close(o, distinct[-1])):
            distinct.append(o)
    return [float(o["cost_at_target_eur"]) for o in distinct]


#: As the page heads these rows.
_KIND_WORDS = {"storage_duration": "Battery duration", "import_cap": "Import capacity",
               "import_energy": "Import energy"}


def reserves_note(options: list[dict[str, Any]], base: Iterable[tuple[str, str | None]] = ()) -> str | None:
    """Where only some of the solved options, or of the ``base`` plans beside them, keep the reserves for running
    without the grid."""
    from services.adequacy.lever_text import format_lever_value
    from services.solver.held_reserves import said_of_costs

    return said_of_costs([*base, *(
        (f"{_KIND_WORDS.get(o['kind'], o['kind'])} {format_lever_value(o['value'])} {o['unit']}", o.get("island_reserves"))
        for o in options if o.get("status") in ("ok", "optimal"))])


def levers_section_status(table: dict[str, Any]) -> tuple[str, str | None]:
    """Honest gate: ≥2 effective solved options with distinct costs@target.

    Assessor P3c-B1: Class-B-islanded import_cap no-ops (identical cost /
    p_max_pu≈0) must not yield ``ok``.
    """
    if table.get("aborted"):
        return "not_established", "lever compare aborted mid-loop"
    if table.get("budget_exhausted"):
        return ("not_established",
                "budget_solves exhausted mid-compare; options are partial")
    solved = [
        o for o in (table.get("options") or [])
        if o.get("status") in ("ok", "optimal") and not o.get("ineffective")
    ]
    if len(solved) < 1:
        return "not_established", "no effective lever option solved"
    if len(solved) < 2:
        return "not_established", "fewer than two comparable solved lever options"
    costs = _distinct_costs(solved)
    if not costs and (why := reason_text(solved[0].get("cost_reason"))):
        return "not_established", f"Cost not established: {why}"
    if len(costs) < 2:
        return (
            "not_established",
            "lever options did not differentiate cost_at_target_eur",
        )
    return "ok", None
