"""
Energy Hub readiness preflight (P14) — what a study WOULD do, without solving.

Read-only: works on a pack-applied private copy and reuses the driver's own
selectors, gating order and cost helpers (``eh_study``), so the preview and
the run cannot disagree about which Links are imports, what the hub is, or
which stages fit the budget. Estimates are exact where the driver's cost is
fixed in advance (ENS, frontier, fmea_top) and upper bounds where a loop can
stop early (redundancy, levers, DtC). A budget skip that follows an upper
bound is reported as ``may_skip_budget``: an early stop can leave room.

Predictions: ``run``, ``not_requested``, ``not_established`` (the driver
records a skip with a reason), ``skipped_budget`` / ``may_skip_budget``,
``fails`` (``apply_pack`` refuses the pack — the study raises) and
``not_reached`` (every stage after a failing ``apply_pack``).
"""
from __future__ import annotations

from typing import Any

from models.energy_hub import EH_PIPELINE_STAGES, ArchetypePack, stage_has_row
from services.adequacy import archetypes as arch
from services.adequacy import eh_study as S


class BudgetReason(str):
    """A stage's reason that is the budget, or the sweep's Link limit: the row
    reads as skipped for budget, not as not established."""


def _stage_estimate(stage: str, net, pack: ArchetypePack, ctx: dict) -> tuple[
        int, str, str | None]:
    """(solves, basis, not_established_reason) for one requested stage."""
    from services.adequacy import levers as lev
    from services.adequacy import redundancy as red

    if stage == "ens_solve":
        return 1, "exact", None
    if stage == "mc_certify":
        if not ctx["mc_boundary"]["ok"]:
            return 0, "exact", ctx["mc_boundary"]["error"]
        return 0, "exact", None
    if stage in ("apply_pack", "assemble"):
        return 0, "exact", None
    if stage in ("frontier", "fmea_top") and not ctx["voll_ok"]:
        return 0, "exact", (f"{stage} needs VOLL > 0 (the session VOLL is "
                            f"{ctx['voll']:g})")
    if stage == "frontier":
        if pack.availability.ens_cap_permyriad is None:
            return 0, "exact", "frontier needs the pack's ENS target"
        n = S.frontier_point_count(ctx["remaining"], ctx["budget"])
        if n < 2:
            return 0, "exact", BudgetReason(
                "budget leaves room for fewer than two points")
        return (len(S.frontier_targets(pack.availability.ens_cap_permyriad, n,
                                       ladder=tuple(pack.frontier_ladder))),
                "exact", None)
    if stage == "front":
        # The stage's own rule: the lever read off the pack-applied copy, its
        # base, then frontier_point_count points of the pack ladder, uncapped
        # CO2 column only (no reference solve).
        from services.adequacy import front as fr
        n = S.frontier_point_count(ctx["remaining"], ctx["budget"])
        if n < 2:
            return 0, "exact", BudgetReason(
                "budget leaves room for fewer than two points")
        lever, _why = fr.choose_lever(net, None)
        if lever == "ens_cap" and not ctx["voll_ok"]:
            return 0, "exact", (f"the front's ENS lever needs VOLL > 0 (the "
                                f"session VOLL is {ctx['voll']:g})")
        try:
            # readiness has no session margin: the assumed base stands in, and
            # the point count of a positive base does not depend on its value
            levels = fr.front_levels(
                lever, n_points=n, ladder=pack.frontier_ladder,
                ens_cap=pack.availability.ens_cap_permyriad,
                margin_base=fr.FRONT_MARGIN_BASE)
        except fr.FrontConfigError as exc:
            return 0, "exact", f"front not established: {exc}"
        # the margin lever's preflight and the session margin are read at run
        # time, so its count is a ceiling
        return (len(levels), "exact" if lever == "ens_cap" else "upper_bound",
                None)
    if stage == "fmea_top":
        k = ctx["class_b"]["k"]
        if ctx["class_b"].get("error"):
            return 0, "exact", BudgetReason(ctx["class_b"]["error"])
        # The study sizes the plan before it sweeps, so a link the current
        # plan has no size for may be swept after all.
        unsized = ctx["class_b"].get("unsized", 0)
        if unsized:
            from services.adequacy.sweep import MAX_CLASS_B_LINKS

            if k + unsized > MAX_CLASS_B_LINKS:
                return 0, "upper_bound", BudgetReason(
                    f"up to {k + unsized} links with outage data if the plan "
                    "builds them all, and one sweep takes at most "
                    f"{MAX_CLASS_B_LINKS}")
            return S.fmea_solve_cost(k + unsized), "upper_bound", None
        if not k:
            # LG-13c: the Links are there, but none can be swept.
            from services.adequacy.sweep import NO_LINK_RANKED, not_swept_text

            named = not_swept_text(ctx["class_b"].get("basis_refused"),
                                   ctx["class_b"].get("left_out"))
            if named:
                return 0, "exact", f"{NO_LINK_RANKED} {named}"
            return 0, "exact", "no Class-B-eligible Links (no outage data)"
        return S.fmea_solve_cost(k), "exact", None
    if stage == "redundancy":
        return (len(red.expand_redundancy_domain(red.DEFAULT_SCENARIOS)),
                "upper_bound", None)
    if stage == "levers":
        total = 0
        if pack.levers.storage_duration and ctx["storage_units"]:
            total += len(lev.DEFAULT_STORAGE_HOURS)
        if pack.levers.import_cap and ctx["lever_import_links"]:
            total += len(lev.DEFAULT_IMPORT_CAPS_MW)
        if getattr(pack.levers, "import_energy", False) and ctx["metered_links"]:
            total += len(lev.DEFAULT_IMPORT_ENERGY_FRACTIONS)
        if not pack.levers.storage_duration and not pack.levers.import_cap \
                and ctx["storage_units"]:
            total += len(lev.DEFAULT_STORAGE_HOURS)
        if total == 0:
            return 0, "exact", "no applicable lever (no storage / import Links)"
        return total, "upper_bound", None
    if stage in ("dtc_stress", "dtc_planning"):
        if not ctx["dtc"]["derivable"]:
            return 0, "exact", ctx["dtc"]["reason"]
        if (ctx["dtc"]["attribution"] == "per_load"
                and not ctx["dtc"]["critical_loads"]):
            return 0, "exact", (
                "per_load: no critical Loads on the critical buses — the "
                "DtC stage refuses (tag a bus with Loads eh_critical, or use "
                "bus_aggregate_not_per_load)")
        return len(ctx["dtc"]["islanding_contingencies"]), "upper_bound", None
    return 0, "exact", None


_OUTAGE_CLASSES = (("Generator", "generators"), ("Link", "links"),
                   ("StorageUnit", "storage_units"))
_OUTAGE_MISSING_CAP = 20
# Carriers ``_gen_category`` files under "conventional" that are modelling
# devices (a VOLL slack, a load-shedding sink, a dump / spill), not equipment
# that breaks down: never "missing outage data" (P24-BE gate N4).
_NOT_EQUIPMENT_KW = ("slack", "sink", "dump", "spill")


def _outage_units(net, import_links) -> dict[str, Any]:
    """P24: units with usable outage data, per class, and the thermal-like
    units without it (see ``outage_scan``), the list capped for the card.
    ``by_class["StorageUnit"]`` counts storage in either layout: a split
    storage (AS-11: Store + charger/discharger Links) counts there through
    its Store, and the payload's ``storage_units`` counts both layouts too."""
    by_class, missing, refused = outage_scan(net, import_links)
    # LG-13c: a refused basis is named on its own list, the key only when
    # there is one (GK A (38)), capped like ``missing``.
    return {"count": sum(by_class.values()), "by_class": by_class,
            "missing": missing[:_OUTAGE_MISSING_CAP],
            **({"basis_refused": refused[:_OUTAGE_MISSING_CAP],
                "basis_refused_total": len(refused)} if refused else {})}


def _bess_roles(net) -> dict[str, Any] | None:
    """Each battery's role on an electrical bus (DC chain 04), in either layout (a StorageUnit, or a split
    storage's Store, which carries the role through migration), or None when the network uses no roles (no
    ``eh_bess_role`` column on either: every battery then takes reserve and shifting, as before roles existed).
    Once the column is there (the DC template sets it), a battery with no role is a gap: ``missing`` names it.
    ``flagged`` names a role the engine does not apply as a battery role (`bess_roles.notes`). ``derived``
    (present only when one is) names the split Stores in ``missing`` whose role the engine takes as load side from
    the ``smoothing_tier`` flag (`bess_roles.store_role_source`, read so by the table, the floor rows and the
    adequacy Monte Carlo, issue 73b): still a gap to confirm, but not counted as generation side. ``contradicted``
    (present only when one is, DC chain 73d) names the split Stores in ``missing`` whose explicit role takes no
    smoothing while they are flagged ``smoothing_tier`` (`bess_roles.StoreRoleError`): every engine refuses them by
    name, so they are listed as gaps, never with their explicit role."""
    from services.solver.bess_roles import (
        COLUMN,
        DERIVED,
        StoreRoleError,
        is_battery,
        notes,
        role_of,
        store_role_source,
    )
    from services.solver.operating_reserve import _electrical_buses
    from services.solver.storage_inventory import SPLIT, list_storages

    if COLUMN not in net.storage_units.columns and COLUMN not in net.stores.columns:
        return None
    elec = _electrical_buses(net)
    units: dict[str, str | None] = {}
    derived: list[str] = []
    contradicted: list[str] = []
    for e in list_storages(net):
        if str(e.bus) not in elec or not is_battery(e.carrier):
            continue
        try:
            units[str(e.name)] = role_of(net.stores if e.layout == SPLIT else net.storage_units, e.name) or None
        except ValueError:
            units[str(e.name)] = None  # a stale value is no role: the fix sets one
        if e.layout == SPLIT:
            try:
                if store_role_source(net.stores, e.name)[1] == DERIVED:
                    derived.append(str(e.name))
            except StoreRoleError:
                # DC 73d: every engine refuses the contradiction by name, so it is a gap, never a set role.
                units[str(e.name)] = None
                contradicted.append(str(e.name))
            except ValueError:
                pass  # a stale unknown value: already no role above
    out = {"units": units, "missing": [s for s, r in units.items() if r is None], "flagged": notes(net)}
    if derived:
        out["derived"] = derived
    if contradicted:
        out["contradicted"] = contradicted
    return out


def _is_open_tie(net, name) -> bool:
    """True when a Link carries nothing: its static ``p_max_pu`` is 0 and no
    ``links_t.p_max_pu`` series overrides it with a non-zero value."""
    df = net.links
    if "p_max_pu" not in df.columns or float(df.at[name, "p_max_pu"]) != 0.0:
        return False
    series = net.links_t.p_max_pu
    if name in series.columns:
        return bool((series[name].fillna(0.0) == 0.0).all())
    return True


def outage_scan(net, import_links) -> tuple[
        dict[str, int], list[dict[str, str]], list[dict[str, str]]]:
    """Units with usable outage data per class, EVERY thermal-like unit
    without it (uncapped; ``suggest_eh_setup`` shares this rule, P25), and
    every unit whose outage-rate basis is refused.
    "Usable" is what the occurrence resolver yields (``resolve_outage_params``:
    asset value, else carrier default) — a finite rate AND a finite MTTR, on a
    basis ``occurrence.basis_refusal`` accepts. Thermal-like := Generators
    whose carrier ``_gen_category`` calls ``conventional`` (minus modelling
    devices), plus the import Links.

    LG-13c (GK A (63) C4): a refused basis (EAF/EUOF-type) is not usable and
    not "missing" — "enter a rate" is the wrong fix when the basis is the
    problem — so it goes on the third list, ``{class, name, basis}``, for any
    unit, since every engine refuses it whatever the unit is."""
    import math

    from services.adequacy.occurrence import basis_refusal, resolve_outage_params
    from services.profile_shapes import _gen_category

    def finite(v) -> bool:
        try:
            return math.isfinite(float(v))
        except (TypeError, ValueError):
            return False

    refused: list[dict[str, str]] = []

    def basis_ok(cls, params, name) -> bool:
        if basis_refusal(params.loc[name]) is None:
            return True
        refused.append({"class": cls, "name": str(name),
                        "basis": str(params.at[name, "basis"])})
        return False

    by_class: dict[str, int] = {}
    missing: list[dict[str, str]] = []
    imports = set(import_links)
    for cls, attr in _OUTAGE_CLASSES:
        params = resolve_outage_params(net, attr)
        df = getattr(net, attr)
        count = 0
        for name in params.index:
            # A normally-open tie never enters the study (see below): its
            # basis is neither usable nor a question.
            if cls == "Link" and _is_open_tie(net, name) \
                    and basis_refusal(params.loc[name]) is not None:
                continue
            if not basis_ok(cls, params, name):
                continue
            ok = (finite(params.at[name, "rate"])
                  and finite(params.at[name, "mttr_hours"]))
            count += int(ok)
            if ok:
                continue
            if cls == "Generator":
                carrier = (str(df.at[name, "carrier"])
                           if "carrier" in df.columns else "")
                thermal = (_gen_category(carrier) == "conventional"
                           and not any(k in carrier.lower()
                                       for k in _NOT_EQUIPMENT_KW))
            else:
                thermal = cls == "Link" and name in imports
                # A normally-open tie (p_max_pu 0) carries nothing: the study runs
                # the site as an island, so its outage rate never enters it.
                if thermal and _is_open_tie(net, name):
                    thermal = False
            if thermal:
                missing.append({"class": cls, "name": str(name)})
        by_class[cls] = count
    # AS-11: a split storage (Store + charger/discharger Links) takes its
    # outage rate from its Store, as the Monte Carlo does; it counts under
    # "StorageUnit" (storage, either layout).
    from services.solver.storage_inventory import SPLIT, list_storages
    split = [e.name for e in list_storages(net) if e.layout == SPLIT]
    if split:
        params = resolve_outage_params(net, "stores")
        by_class["StorageUnit"] = by_class.get("StorageUnit", 0) + sum(
            int(basis_ok("StorageUnit", params, s)
                and finite(params.at[s, "rate"])
                and finite(params.at[s, "mttr_hours"]))
            for s in split if s in params.index)
    return by_class, missing, refused


def _finite_or_none(v) -> float | None:
    """A JSON-safe float: an unbounded (``inf``) or missing rating is None,
    never a 500 from the serializer (P24-BE gate N7)."""
    import math
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _pack_values(pack: ArchetypePack, net, links) -> dict[str, Any]:
    """The pack's effective value for each blank Expert-panel field."""
    ov = pack.import_overlay
    cap = ov.import_p_nom_mw
    if cap is None and links:
        cap = _finite_or_none(net.links.loc[list(links), "p_nom"].sum())
    lv = pack.levers
    return {
        "import_p_nom_mw": cap,
        "import_energy_mwh_per_year": ov.import_energy_mwh_per_year,
        "mc_seed": pack.mc_seed,
        # A pack never names DSR buses; the study runs with none until asked.
        "dsr_buses": [],
        "levers": {"storage_duration": bool(lv.storage_duration),
                   "import_cap": bool(lv.import_cap),
                   "import_energy": bool(getattr(lv, "import_energy", False)),
                   "redundancy": bool(lv.redundancy)},
    }


def eh_readiness(network, pack: ArchetypePack, *, budget_solves: int,
                 stages=None, voll: float | None = None,
                 dtc_attribution: str | None = None,
                 cfg=None) -> dict[str, Any]:
    """Readiness of ``network`` for an EH study of ``pack`` (see module doc)."""
    from services.adequacy import levers as lev
    from services.adequacy import scr_gate as scr_mod
    from services.adequacy import sweep as sw
    from services.solver.storage_inventory import list_storages

    requested = (S.validate_stages(stages) if stages is not None
                 else S.default_stages_for(pack))
    warnings: list[str] = []

    net = S._private_copy(network)
    links, rule = arch.select_import_links_with_rule(net, pack.import_overlay)
    applied = None
    try:
        applied = arch.apply_archetype_pack_detailed(net, pack)
    except arch.ArchetypePackError as exc:
        warnings.append(f"pack cannot be applied: {exc}")

    from services.adequacy import dtc as dtc_mod

    attribution = dtc_attribution or "bus_aggregate_not_per_load"
    crit = S.critical_buses(net)
    dtc = S.derive_dtc_config(net, pack, attribution=attribution)
    dtc_block = ({"derivable": True,
                  "critical_bus_ids": dtc.critical_bus_ids,
                  "islanding_contingencies": dtc.islanding_contingencies,
                  "reason": None} if dtc is not None else
                 {"derivable": False, "critical_bus_ids": crit,
                  "islanding_contingencies": list(links),
                  "reason": ("tag at least one bus eh_critical"
                             if links else "no import Links identified")
                             + " — or pass dtc_config"})
    # P18: the Loads a per_load stress would treat as critical (the same
    # resolver the stage uses), so a per_load refusal is predicted.
    dtc_block["attribution"] = attribution
    dtc_block["critical_loads"] = (
        sorted(dtc_mod._critical_loads(net, dtc)) if dtc is not None else [])

    if pack.archetype == "weak_flexible":
        _block, status, payload, note = scr_mod.evaluate_network_scr_gate(net)
        scr = {"status": status, "note": note,
               "min_scr": (payload or {}).get("min_scr")}
    else:
        scr = {"status": "not_required", "note": None, "min_scr": None}

    closed = S._closed_import_links(net, pack)
    fcopy = S._private_copy(net)
    if closed:
        fcopy.remove("Link", closed)
    class_b: dict[str, Any] = {"k": 0, "closed_import_links": closed,
                               "error": None}
    contingencies: list[dict] = []
    try:
        contingencies, refused = sw.class_b_scan(fcopy)
        class_b["k"] = len(contingencies)
        if refused:  # LG-13c: named, the key only when there is one
            class_b["basis_refused"] = refused
        if left_out := sw.class_b_left_out(fcopy):
            class_b["left_out"] = left_out
        if unsized := sw.class_b_unsized(fcopy):
            class_b["unsized"] = unsized
    except sw.SweepBudgetError as exc:
        class_b["error"] = str(exc)

    try:
        _mc, info = arch.hub_boundary_copy(net, pack)
        mc_boundary = {"ok": True, "error": None, **info}
    except arch.HubBoundaryError as exc:
        mc_boundary = {"ok": False, "error": str(exc), "rule": rule}

    # P17: the Links the energy cap / import_energy lever would meter.
    metered: list[str] = []
    try:
        _patch, energy_notes = arch.import_energy_patch(net, pack)
        metered = list(_patch.get("import_energy_links") or [])
        warnings.extend(energy_notes)
    except arch.ArchetypePackError as exc:
        # The study patches its cfg before any stage: this refusal stops it.
        applied = None
        warnings.insert(0, f"pack cannot be applied: {exc}")

    # The driver's cfg VOLL (a session config without one reads as 0 there).
    voll_v = float(voll or 0.0)
    if voll_v <= 0:
        warnings.append("VOLL is 0 — frontier and fmea_top need VOLL > 0")

    ctx = {"remaining": budget_solves, "budget": budget_solves,
           "class_b": class_b, "dtc": dtc_block, "mc_boundary": mc_boundary,
           "voll": voll_v, "voll_ok": voll_v > 0,
           # Storage in either layout (AS-11: StorageUnits and split storages).
           "storage_units": len(list_storages(net)),
           # The levers stage selects with its OWN rule, not the pack's §6.
           "lever_import_links": lev._import_link_ids(net),
           "metered_links": metered}
    rows = []
    total = 0
    after_upper = False
    for stage in EH_PIPELINE_STAGES:
        if not stage_has_row(stage, requested):
            continue  # no row unless asked for, as in the study's pipeline
        if stage not in requested:
            rows.append({"stage": stage, "prediction": "not_requested",
                         "solves": 0, "basis": "exact", "reason": None})
            continue
        if applied is None:
            pred, reason = (("fails", warnings[0]) if stage == "apply_pack"
                            else ("not_reached", "apply_pack fails"))
            rows.append({"stage": stage, "prediction": pred, "solves": 0,
                         "basis": "exact", "reason": reason})
            continue
        solves, basis, reason = _stage_estimate(stage, net, pack, ctx)
        if stage == "fmea_top" and solves > ctx["remaining"]:
            # A link that the plan may still size counts among those to examine: at most so many.
            later = ctx["class_b"].get("unsized", 0)
            examined, _ = S.fmea_links(contingencies, ctx["remaining"] - later)
            solves = S.fmea_solve_cost(len(examined) + later)
        skip_budget = "may_skip_budget" if after_upper else "skipped_budget"
        if (stage not in S.ZERO_SOLVE_STAGES and stage not in S.REQUIRED_STAGES
                and ctx["remaining"] <= 0):
            pred, reason, solves = skip_budget, (
                f"budget_solves exhausted before this stage"), 0
        elif reason is not None:
            if basis == "upper_bound":
                skip_budget = "may_skip_budget"
            pred = (skip_budget if isinstance(reason, BudgetReason)
                    else "not_established")
            solves = 0
        elif stage == "fmea_top" and solves > ctx["remaining"]:
            if basis == "upper_bound":
                skip_budget = "may_skip_budget"
            pred, reason = skip_budget, (
                f"needs {solves} solves, {ctx['remaining']} left")
            solves = 0
        else:
            pred = "run"
            solves = min(solves, ctx["remaining"]) if basis == "upper_bound" \
                else solves
            after_upper = after_upper or (basis == "upper_bound" and solves > 0)
        total += solves
        ctx["remaining"] = max(0, ctx["remaining"] - solves)
        rows.append({"stage": stage, "prediction": pred, "solves": solves,
                     "basis": basis, "reason": reason})

    out = {
        "archetype": pack.archetype,
        "pack_hash": arch.pack_hash(pack),
        "import": {"rule": rule, "links": list(links),
                   "applied": applied is not None},
        "critical_buses": crit,
        "dtc": dtc_block,
        "scr": scr,
        "storage_units": ctx["storage_units"],
        "class_b": class_b,
        "mc_boundary": mc_boundary,
        "budget_solves": budget_solves,
        "estimated_solves": total,
        "stages": rows,
        "warnings": warnings,
        # P24 (additive): the hub-design Site / Goal cards read these.
        "pack_defaults": {
            "target_lole_h": pack.availability.target_lole_h,
            "ens_cap_permyriad": pack.availability.ens_cap_permyriad,
            "certification_metric": pack.availability.certification_metric,
        },
        # The pack's own values for the Expert panel's blank fields
        # (template-e2e 65): what a blank field falls back to, with the unit
        # carried by the client. An override the form sends for another field
        # leaves these alone, so they stay the archetype's own.
        "pack_values": _pack_values(pack, net, links),
        "outage_units": _outage_units(net, links),
        "import_p_nom_mw": _finite_or_none(
            net.links.loc[list(links), "p_nom"].sum()) if links else None,
        # A connection energized in steps (E2E slice 8): the MW available in
        # every period, so the Site card never reads the full rating as firm.
        "import_firm_mw": _import_firm_mw(net, links),
    }
    # DC chain 04: the Site card's battery-role row; left out when the network
    # uses no roles, so a network without them keeps master's payload.
    roles = _bess_roles(net)
    if roles is not None:
        out["bess_roles"] = roles
    from services.adequacy.range_certificate import ranged_units
    from services.adequacy.start_failures import any_to_start
    from services.solver import process_uc
    from services.solver_service import SolverConfig

    if process_uc.may_fall_back(net, cfg if cfg is not None else SolverConfig()):
        out["real_starts"] = True   # its plans take long: said before the study starts
    if ranged_units(net) and any_to_start(net):
        out["many_years"] = True   # so does its reliability check (`range_certificate.CASE_DRAWS`)
    return out


def _import_firm_mw(net, links) -> float | None:
    """Σ over the import Links of min(p_nom, the energization's horizon
    minimum), or None when no Link carries an energization schedule."""
    from services.adequacy.energization import firm_energized_mw

    if not links:
        return None
    firm = {l: firm_energized_mw(net, l) for l in links}
    if all(v is None for v in firm.values()):
        return None
    return _finite_or_none(sum(min(float(net.links.at[l, "p_nom"]), v) if v is not None
                               else float(net.links.at[l, "p_nom"]) for l, v in firm.items()))
