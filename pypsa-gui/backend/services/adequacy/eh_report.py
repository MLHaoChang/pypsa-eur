"""
Assemble ``ReferenceDesignReport`` — the only report builder for EH studies.

Design: docs/superpowers/specs/2026-09-14-eh-reference-design.md §4–§5
decision 16: EHStudyRunner emits reports only through this function.

Phase 5 adds sizing summary, TEA/LCOE wrap, stable export, and store/GET helpers.
"""
from __future__ import annotations

import math
from typing import Any

import pandas as pd

from models.energy_hub import (
    REPORT_SECTIONS,
    EHStudyPipeline,
    GatesBlock,
    PipelineStageRecord,
    ReferenceDesignReport,
    SectionState,
    SectionStatus,
    TeaBlock,
)
from services.adequacy import slack
from services.adequacy.worksheet import (
    LEGACY_DELTA_EUE_NOTE,
    is_legacy_class_b_delta,
    mark_legacy_delta_eue,
)

EH_REPORT_STORE_KEY = "eh_reference_design_report"

EXPORT_KEYS: tuple[str, ...] = (
    "archetype",
    "pack_hash",
    "assumptions_hash",
    "ens_cap_permyriad",
    "achieved_ens_permyriad",
    "achieved_shed_hours",
    "mc_lole_h",
    "certified",
    "cost_at_target_eur",
    "battery_wear_eur",
    "period_basis",
    "valued_to_year",
    "excludes_shed_cost",
    "completeness",
    "sections",
    "pipeline",
    "tea",
    "gates",
    "notes",
)


#: Slack carriers this report always dropped that slack.py does not hold
#: (older networks). slack.SLACK_CARRIERS stays the canonical set.
_LEGACY_ALIASES = frozenset({"voll", "dsr"})


def _is_slack(name: Any, carrier: str) -> bool:
    """A slack generator the solve adds, never a unit anyone sized or installed:
    by slack.py's carriers or name prefixes, a legacy alias, the bare ``__voll``
    prefix, or the lost-production slack (``__lost_``, outside slack.py's sets)."""
    return (slack.is_slack_carrier(carrier) or carrier in _LEGACY_ALIASES
            or slack.is_slack_name(name)
            or str(name).startswith(("__voll", slack.LOST_SLACK_PREFIX)))


#: ``process_role`` of a product bus's slack generators: bought in or lost,
#: never installed (``services.asset_schema.entries``). Read by role, never by
#: carrier name (GK A 33 S3).
_PRODUCT_SLACK_ROLES = frozenset({"buy_in", "shortfall"})

#: How far the peak import may sit above the connection limit and still read
#: "within": float summing of the import Links' flows, never a real overload.
CONNECTION_TOL_MW = 1e-6

#: The request ``import_capacity`` reads when the caller gives none. Its pack
#: only matters to the carrier rule (3) of the import-Link selection; the
#: ``eh_role`` and ``eh_poc`` rules every template uses read the network alone.
_DEFAULT_REQUEST = {"archetype": "strong_grid"}

NO_REQUEST_REFUSAL = ("No link is marked as the grid import, so the connection limit "
                      "can't be read: set the grid link's role to Grid import.")


def _picked_by_carrier(n) -> bool:
    """True when the import Links are picked by the carrier rule (3) alone:
    neither ``eh_role`` nor ``eh_poc`` marks them."""
    from services.adequacy import archetypes as arch
    from services.flow_service import _pack_for

    _links, rule = arch.select_import_links_with_rule(n, _pack_for(_DEFAULT_REQUEST).import_overlay)
    return rule not in ("eh_role", "eh_poc")


def _p_nom(row) -> float:
    """A generator's installed size: its ``p_nom_opt`` when that is finite and
    above zero (a solve's), else ``p_nom``."""
    opt = _finite(row.get("p_nom_opt"))
    if opt is not None and opt > 0:
        return opt
    return _finite(row.get("p_nom")) or 0.0


def _weighted_energy(n, name: str) -> float | None:
    """A solved generator's output over the horizon: snapshot weighting × each
    period's years, undiscounted."""
    from services.period_utils import snapshot_weights

    p = getattr(n.generators_t, "p", None)
    if not getattr(n, "is_solved", False) or p is None or name not in p.columns:
        return None
    return float((p[name] * snapshot_weights(n, "generators")).sum())


# One rule for "the grid-side bus holds nothing else of the site's", shared
# with section 5's site assets (GK A 40, follow-up b); the old names stay.
from services.flow_service import _export_only as _export_only  # noqa: E402
from services.flow_service import site_equipment_on as _site_side  # noqa: E402,F401


def grid_candidates_on(n, bus: str) -> list[str]:
    """The generators on ``bus`` that can be grid supply: all but a slack the
    solve adds and a product's buy-in or shortfall. Read by the report's
    connection and by section 5's site assets (template-e2e 61)."""
    gens = n.generators
    if gens.empty:
        return []
    here = [str(g) for g in gens.index[gens["bus"].astype(str) == bus]]
    return [g for g in here if not _is_slack(g, str(gens.at[g, "carrier"] or ""))
            and str(gens.at[g, "process_role"] if "process_role" in gens.columns else "")
            not in _PRODUCT_SLACK_ROLES]


def _import_peaks(n, links: tuple[str, ...]) -> dict[Any, float] | None:
    """The peak import through ``links`` per period (one key, None, on a
    single-period network): the max over snapshots of their summed ``p0``,
    import positive, in the bus unit; a horizon (or period) with no import
    peaks at 0, never a negative "import" (GK A 33). None when unsolved."""
    flows = getattr(n.links_t, "p0", None)
    if not getattr(n, "is_solved", False) or flows is None or not links:
        return None
    cols = [c for c in links if c in flows.columns]
    if not cols:
        return None
    total = flows[cols].sum(axis=1).clip(lower=0.0)
    if len(getattr(n, "investment_periods", ())) > 0:
        return {int(k): float(v) for k, v in total.groupby(level=0).max().items()}
    return {None: float(total.max())}


def _connection(n, request: dict | None) -> tuple[dict[str, Any], set[str]]:
    """The grid connection as the study reads it, and the generators that are
    grid supply beyond it (never installed capacity).

    The limit is `flow_service.import_capacity`, the one reading readiness and
    the run take (GK A 33 S1): refused, it is None with the refusal's words,
    never a number or "within". A generator is grid supply when it sits on the
    grid side of an import Link and that bus holds nothing of the site's; one
    beside site equipment is counted, with the reason. A generator at the PoC
    with no Link to it is the grid itself, with no limit between: "unbounded"
    (SH 40's PCC rule, GK A 33 S2)."""
    from services.adequacy.archetypes import _poc_buses
    from services.flow_service import (
        ImportCapacity,
        import_capacity,
        site_equipment_on,
        untied_poc_buses,
    )

    cap = import_capacity(n, request or _DEFAULT_REQUEST)
    if request is None and cap.links and _picked_by_carrier(n):
        # Without the study's request the pack is a placeholder: a pick by the
        # carrier rule (3) is the placeholder's, never the network's (GK A 33).
        cap = ImportCapacity((), None, NO_REQUEST_REFUSAL)
    links = set(cap.links)
    grid_side = ({str(n.links.at[x, "bus0"]) for x in cap.links} if cap.links else set())
    supply: set[str] = set()
    counted: list[str] = []
    unbounded = False
    gens = n.generators
    # A grid-side bus is a Link's bus0, so only a PoC bus can be untied.
    untied = untied_poc_buses(n)
    for bus in sorted(grid_side | _poc_buses(n)):
        here = grid_candidates_on(n, bus)
        if not here:
            continue
        if bus in untied:
            supply.update(here)
            unbounded = True
            continue
        if bus not in grid_side:
            counted += [f"{g} is counted: bus {bus} is marked as the point of connection, "
                        "but no grid import link leaves it" for g in here]
            continue
        others = site_equipment_on(n, bus, links)
        if others:
            counted += [f"{g} is counted: bus {bus} also holds {', '.join(others)}" for g in here]
        else:
            supply.update(here)
    peaks = None if unbounded else _import_peaks(n, cap.links)
    peak = max(peaks.values()) if peaks else None
    # A limit that moves over time (a p_max_pu series, or a Link active in
    # some periods only) is checked per snapshot, never at its largest value
    # (template-e2e 51, GK A 46 T1); a constant one reads as before (T4).
    varies = (not unbounded and cap.limit_t is not None
              and cap.limit_t.nunique() > 1)
    breaches: list[dict[str, Any]] = []
    if unbounded:
        check = "unbounded"
    elif cap.off_grid:
        check = "off_grid"
    elif cap.mw is None or peaks is None:
        check = None
    elif varies:
        breaches = _breaches(n, cap.links, cap.limit_t)
        check = "exceeds" if breaches else "within"
    else:
        over = any(v > cap.mw + CONNECTION_TOL_MW for v in peaks.values())
        check = "exceeds" if over else "within"
    out = {
        "grid_connection_mw": None if unbounded else cap.mw,
        "grid_connection_refusal": None if unbounded else cap.refusal,
        "grid_supply_mw": float(sum(_p_nom(gens.loc[g]) for g in sorted(supply))),
        "grid_supply_counted": counted,
        "grid_import_peak_mw": peak,
        "grid_import_peak_by_period": ({str(k): v for k, v in peaks.items()}
                                       if peaks and None not in peaks else None),
        "connection_check": check,
    }
    # Keys only where they change what is read (GK A 38 L1, 46 T4): a
    # staged plan's per-period limit only where the limit moves.
    if varies and cap.by_period is not None:
        out["grid_connection_by_period"] = {str(k): v for k, v in cap.by_period.items()}
    if varies and check in ("within", "exceeds"):
        out["grid_connection_breaches"] = breaches
    return out, supply


def _hour_words(at, staged: bool) -> str:
    """A snapshot as a person reads it: its date and hour, else as written.
    On a staged plan the period names the year, and a period's snapshots keep
    a representative year of their own, so its hour reads without one."""
    if not hasattr(at, "strftime"):
        # A snapshot that is no date: its time step (CONTEXT.md), never a bare "0".
        return f"time step {at}"
    # "1 Jan 00:00"; on one period "1 Jan 2030, 02:00" (UX 42 on #2414).
    day = f"{at.day} {at.strftime('%b')}"
    return f"{day} {at:%H:%M}" if staged else f"{day} {at.year}, {at:%H:%M}"


def _breaches(n, links: tuple[str, ...], limit_t) -> list[dict[str, Any]]:
    """Each period whose import is above its limit at some snapshot (GK A 46
    T1): ``{period, at, margin_mw}`` at its worst snapshot (the largest
    import less limit; ``period`` None on one period). Import as
    `_import_peaks` reads it: the import Links' summed ``p0``, never below 0."""
    flows = n.links_t.p0
    cols = [c for c in links if c in flows.columns]
    total = flows[cols].sum(axis=1).clip(lower=0.0).reindex(limit_t.index)
    over = total - limit_t
    staged = len(getattr(n, "investment_periods", ())) > 0
    groups = over.groupby(level=0) if staged else [(None, over)]
    out = []
    for period, part in groups:
        worst = part.idxmax()
        margin = float(part.loc[worst])
        if margin > CONNECTION_TOL_MW:
            at = worst[1] if staged else worst
            out.append({"period": None if period is None else str(int(period)),
                        "at": _hour_words(at, staged), "margin_mw": margin})
    return out


def _horizon_words(n) -> str:
    """"2027–2035" on a staged plan (its first and last period), "2030" with
    one period; "8,760 h" on a single-period network (its weighted hours; a
    network always has a snapshot)."""
    periods = [int(p) for p in getattr(n, "investment_periods", ())]
    if periods:
        return f"{periods[0]}–{periods[-1]}" if len(periods) > 1 else str(periods[0])
    return f"{float(n.snapshot_weightings.generators.sum()):,.0f} h"


def _product_slacks(n) -> list[dict[str, Any]]:
    """A product's buy-in and shortfall generators (by ``process_role``):
    never installed, never hidden either (GK A 33 S3). Each with its size, its
    energy over the horizon when solved, and its bus's units."""
    from services.flow_service import _size_unit

    gens = n.generators
    if gens.empty or "process_role" not in gens.columns:
        return []
    out = []
    for name in gens.index[gens["process_role"].isin(_PRODUCT_SLACK_ROLES)]:
        row = gens.loc[name]
        out.append({"name": str(name), "process_role": str(row["process_role"]),
                    "carrier": str(row.get("carrier", "") or ""),
                    "p_nom": _p_nom(row), "energy": _weighted_energy(n, str(name)),
                    "unit": _size_unit(n, row.get("bus"), stock=False),
                    "energy_unit": _size_unit(n, row.get("bus"), stock=True)})
    return out


def sizing_summary_from_network(n, request: dict | None = None) -> dict[str, Any]:
    """Installed p_nom by generator carrier (MVP-A sizing section), the grid
    connection and the product slacks beside it, and every asset the study
    sized.

    Installed capacity is the site's own generation: the grid supply behind
    the connection (``_connection``), a product's buy-in or shortfall and the
    VOLL / DSR slacks are not counted. ``request`` is the study's request
    (its pack picks the import Links); without one, the network's own
    ``eh_role`` / ``eh_poc`` marks pick them (issue template-e2e 20)."""
    connection, supply = _connection(n, request)
    slacks = _product_slacks(n)
    left_out = supply | {s["name"] for s in slacks}
    by_carrier: dict[str, float] = {}
    total = 0.0
    if n.generators is not None and not n.generators.empty:
        for name, row in n.generators.iterrows():
            carrier = str(row.get("carrier", "") or "")
            if _is_slack(name, carrier) or str(name) in left_out:
                continue
            p_nom = _p_nom(row)
            key = carrier or "unknown"
            by_carrier[key] = by_carrier.get(key, 0.0) + p_nom
            total += p_nom
    return {
        "by_carrier": {k: float(v) for k, v in sorted(by_carrier.items())},
        "total_p_nom_mw": float(total),
        **connection,
        "product_slacks": slacks,
        # The span the slacks' energy is over, in words (UX 34).
        "horizon": _horizon_words(n),
        "assets": sized_assets(n),
        # False: the network was not solved, so `assets` carry no built size.
        "assets_solved": bool(getattr(n, "is_solved", False)),
    }


def _finite(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


#: (component, its table, the size attribute's stem): ``p`` sizes MW, ``e`` MWh.
_SIZED = (("Generator", "generators", "p"), ("StorageUnit", "storage_units", "p"),
          ("Link", "links", "p"), ("Store", "stores", "e"))


def sized_assets(n) -> list[dict[str, Any]]:
    """One row per asset the solve sized (``*_extendable``), in component
    order then the network's: its built size (``*_opt``) and allowed range
    (an infinite or non-finite figure reads None). A storage unit adds its
    energy (``built_mw × max_hours``); a store has no MW, only MWh; a link's
    MW is on its bus0 side (``basis``). One size per asset: on a
    multi-period network PyPSA keeps one ``*_opt`` per asset (a build in
    another period is another asset, with its own ``build_year``), so each
    row is that asset's one build. On a network
    that was not solved the built figures are None, never ``p_nom`` shown as
    built (``solved``) (walkthrough asset-investment 03, GK A 30 A5)."""
    from services.flow_service import _size_unit

    solved = bool(getattr(n, "is_solved", False))
    staged = len(getattr(n, "investment_periods", ())) > 0
    rows: list[dict[str, Any]] = []
    for component, table, stem in _SIZED:
        df = getattr(n, table, None)
        ext = f"{stem}_nom_extendable"
        if df is None or df.empty or ext not in df.columns:
            continue
        for name, row in df[df[ext].fillna(False).astype(bool)].iterrows():
            carrier = str(row.get("carrier", "") or "")
            # Only a GENERATOR is slack: DSR modelled as a StorageUnit or a
            # Store is a sized asset and stays a row (GK A 30 2).
            if component == "Generator" and _is_slack(name, carrier):
                continue
            unit = "mw" if stem == "p" else "mwh"
            out: dict[str, Any] = {
                "component": component, "name": str(name), "carrier": carrier,
                f"built_{unit}": _finite(row.get(f"{stem}_nom_opt")) if solved else None,
                f"min_{unit}": _finite(row.get(f"{stem}_nom_min")),
                f"max_{unit}": _finite(row.get(f"{stem}_nom_max")),
            }
            if component == "Link":
                out["basis"] = "bus0"
            # The size's own unit (MW or t/h, MWh or t), from its bus as
            # section 5 reads it, so the report and the UI print one unit.
            out["unit"] = _size_unit(n, row.get("bus0" if component == "Link" else "bus"),
                                     stock=component == "Store")
            if staged:
                # The period a staged build lands in (one candidate per period).
                year = _finite(row.get("build_year"))
                out["stage"] = int(year) if year is not None else None
            if component == "StorageUnit":
                hours = _finite(row.get("max_hours"))
                out["max_hours"] = hours
                built = out["built_mw"]
                out["built_mwh"] = (built * hours
                                    if built is not None and hours is not None else None)
            rows.append(out)
    return rows


NO_ELECTRICITY_NOTE = "The cost per MWh is not established: the hub serves no electricity."
WINDOWED_SOLVE_NOTE = (
    "The cost per MWh is not established: the model was solved in time windows, one after the "
    "other, and the cost covers only the last window. Solve the whole horizon at once to get it."
)
NO_COST_NOTE = "The cost per MWh is not established: the study has no cost at its target or served nothing."
PRODUCT_HUB_NOTE = (
    "The cost per MWh is not established: the hub also makes something other than electricity, so its "
    "cost can't be put on the electricity alone. Use the cost per kg or tonne of the product, where "
    "the study shows one.")


UNKNOWN_CURTAILMENT_NOTE = (
    "The cost per MWh is not established: the solve didn't keep how much load the data centre curtailed. "
    "Run the study again.")


def _sells_a_product(n, electric: pd.Series) -> bool:
    """Whether a Generator took something other than electricity out of the hub, as a buyer does.
    Heat let go for nothing is waste, not a product."""
    from services.solver_service import _canonical_load_carrier_key

    p = n.generators_t.p
    gens = n.generators.reindex(p.columns)
    taken = (p * gens["sign"] < -1e-6).any() & ~gens["bus"].map(electric).astype(bool)
    cost = n.get_switchable_as_dense("Generator", "marginal_cost").reindex(columns=p.columns)
    heat = gens["bus"].map(n.buses["carrier"]).map(_canonical_load_carrier_key) == "heat"
    waste = heat & ((p * cost).sum() >= 0)
    return bool((taken & ~waste).any())


def served_electricity_mwh(n, cfg, *, captured: dict | None = None) -> tuple[float | None, str | None]:
    """The electricity the cost at target is divided by, as ``(MWh, None)``, or ``(None, why)``.

    Demand less what the solve ``captured`` as not delivered: unserved energy, demand response and
    curtailed data-centre load, whose price is in the cost. Weighted as the objective weights
    the cost it is divided into: by the snapshots' ``objective`` weights, and over the years with
    the discounting. A hub that also makes a product has no such figure (owner decision
    BC-LCOE-2): its cost can't be put on the electricity alone. The bus tells a product from
    electricity (`site_peak.electric_bus`), not the load's own carrier, which may name a use."""
    from services.adequacy.demand import lp_demand_frame
    from services.adequacy.site_peak import electric_bus
    from services.solver.assumptions import auto_discount_factors

    if getattr(cfg, "solve_strategy", "full") != "full":
        return None, WINDOWED_SOLVE_NOTE
    demand = n.get_switchable_as_dense("Load", "p_set")
    scaled = lp_demand_frame(n, cfg)  # the load growth of the solve
    if scaled is not None and not scaled.empty:
        demand[scaled.columns] = scaled
    demand = demand.loc[:, n.loads["active"].reindex(demand.columns).astype(bool)]
    electric = pd.Series({bus: electric_bus(n, bus) for bus in n.buses.index}, dtype=bool)
    on_electric = n.loads["bus"].map(electric).reindex(demand.columns).astype(bool)
    if (demand.sum()[~on_electric] > 0).any() or _sells_a_product(n, electric):
        return None, PRODUCT_HUB_NOTE
    captured = captured or {}
    curtailed = captured.get("dc_curtailment") or {}
    if curtailed.get("capture_failed"):
        return None, UNKNOWN_CURTAILMENT_NOTE
    served = demand.sum(axis=1)
    for missed in (captured.get("lost_load_t"), captured.get("dsr_t"), curtailed.get("p_t")):
        if missed is not None:
            missed = pd.DataFrame(missed).clip(lower=0.0).sum(axis=1)
            served = served - missed.reindex(served.index).fillna(0.0)
    served = served * n.snapshot_weightings["objective"]
    if getattr(cfg, "multi_investment_periods", False) and isinstance(n.snapshots, pd.MultiIndex):
        discount = auto_discount_factors(n, cfg)
        weight = (pd.Series(discount["factors"]) if discount
                  else n.investment_period_weightings["objective"])
        served = served.groupby(level=0).sum() * weight
    total = float(served.sum())
    return (total, None) if total > 0 else (None, NO_ELECTRICITY_NOTE)


def _live_result_df(n, accessor_name: str, attr: str, source: str = "lopf"):
    """``result_df`` for a network with no router state: the live frames.

    ``compute_lcoh`` reads bus duals through ``corrected_marginal_prices``,
    which takes the router's ``_result_df`` (LP-stage snapshot first, live
    network as fallback). Inside the EH study the network IS the just-solved
    plan, so the live frame is the right answer and there is no router state
    to prefer.
    """
    frame = getattr(getattr(n, accessor_name, None), attr, None)
    if frame is None:
        raise KeyError(f"{accessor_name}.{attr} not available")
    return frame


def has_electrolyser_links(n) -> bool:
    """Any Link the LCOH engine would price as an electrolyser."""
    from services.results.lcoh import electrolyser_links

    return bool(electrolyser_links(n))


def _fill_lcoa(block: TeaBlock, network, cfg) -> None:
    """The levelised cost of ammonia (EUR/t NH3) onto ``block``, flagged as LCOH is
    (ADR-0001): ``skipped`` with no ammonia-synthesis Link, ``not_established``
    when one made no NH3 or its prices are not prices. Never 0 (template-e2e 28a)."""
    from services.results.lcoa import ammonia_synthesis_links, compute_lcoa

    if not ammonia_synthesis_links(network):
        block.lcoa_status = "skipped"
        block.lcoa_note = "Cost of ammonia skipped: the network has no ammonia-synthesis Links"
        return
    try:
        from services.solver_service import SolverConfig

        from harness.solve_validity import mip_price_limit, price_limit_without_config

        # GK B2 A1: judged on the solve that produced `network`: the study's own config
        # (`st.cfg`) or the network's sealed record, never the live config; without a
        # config it fails closed.
        limit = mip_price_limit(network, cfg) if cfg is not None else price_limit_without_config(network)
        payload = compute_lcoa(network, cfg or SolverConfig(), result_df=_live_result_df,
                               price_limit=limit)
    except Exception as exc:  # noqa: BLE001 — flagged, never zeroed
        block.lcoa_status = "not_established"
        block.lcoa_note = f"Cost of ammonia not established: the engine failed ({exc})"
        return
    if payload.get("unavailable_reason"):
        block.lcoa_status = "not_established"
        block.lcoa_note = "Cost of ammonia not established: an integer (MIP) solve has no electricity price"
        return
    if payload.get("not_established"):
        block.lcoa_status = "not_established"
        block.lcoa_note = f"Cost of ammonia not established: {payload['not_established']}"
        return
    total = payload.get("total") or {}
    value = total.get("lcoa_eur_per_t")
    if value is None or not math.isfinite(float(value)):
        block.lcoa_status = "not_established"
        block.lcoa_note = (
            f"Cost of ammonia not established: {len(payload.get('rows') or [])} ammonia-synthesis "
            "Link(s) but no NH3 made in the solved dispatch")
        return
    block.lcoa_eur_per_t = float(value)
    block.currency = payload.get("currency") or block.currency
    block.lcoa_status = "ok"
    block.lcoa_note = (
        f"Cost of ammonia: fixed cost, VOM, electricity and H2 at their bus prices, divided by the NH3 made, over "
        f"{len(payload.get('rows') or [])} ammonia-synthesis Link(s), {total.get('nh3_t', 0.0):,.0f} t "
        f"({'; '.join(total.get('t_basis') or [])})")
    block.lcoa_note += _price_basis(network)
    block.notes = f"{block.notes}; {block.lcoa_note}"


def _price_basis(network) -> str:
    """What the bus prices behind a unit cost are, where they come from a solve with fixed starts."""
    from harness.solve_validity import FIXED_STARTS_SENTENCE, has_fixed_start_prices

    return f". The bus prices: {FIXED_STARTS_SENTENCE[0].lower()}{FIXED_STARTS_SENTENCE[1:]}".rstrip(".") \
        if has_fixed_start_prices(network) else ""


def compute_tea(*, cost_eur: float | None,
                served_energy_mwh: float | None,
                no_energy: str | None = None,
                network=None, cfg=None, wear_eur: float | None = None) -> TeaBlock:
    """Post-process LCOE (+ optional LCOH) from existing cost + energy — no
    second cost engine (spec decision 9).

    LCOE = ``cost_at_target_eur / served_energy_mwh`` (ex-shed cost), or why there is
    none (``no_energy``, `served_electricity_mwh`). LCOH is
    the fleet ``lcoh_eur_per_kg_h2`` of ``services.results.lcoh.compute_lcoh``
    over the solved network's electrolyser Links, when ``network`` is given
    and has any. ADR-0001: an LCOH that cannot be established is ``None`` +
    ``lcoh_status``/``lcoh_note`` — ``skipped`` when there is no electrolyser
    Link, ``not_established`` when there is one but it produced no H₂ (or the
    engine could not price it). Never 0. The cost of ammonia (EUR/t NH3) is
    flagged the same way over the ammonia-synthesis Links (``_fill_lcoa``).
    """
    if cost_eur is None or served_energy_mwh is None or served_energy_mwh <= 0:
        note = no_energy or NO_COST_NOTE
        block = TeaBlock(notes=note, lcoe_note=note)
    else:
        block = TeaBlock(
            lcoe_eur_per_mwh=float(cost_eur) / float(served_energy_mwh),
            # In words: a delivered PDF refuses a formula (services/reports/deliverable_check.py).
            notes="Cost per MWh served: the cost at target, without the cost of unserved energy, "
                  "divided by the electricity served" + (
                f"; {wear_eur / served_energy_mwh:,.2f} EUR/MWh of it is the wear of battery cells, not a payment"
                if wear_eur else ""),
        )
    block.electricity_only = True
    if network is None:
        return block
    block.years_in_service = True
    _fill_lcoh(block, network, cfg)
    # Ammonia after hydrogen, so the hydrogen path and its notes read as before (28a).
    try:
        _fill_lcoa(block, network, cfg)
    except Exception as exc:  # noqa: BLE001 — flagged, never zeroed
        block.lcoa_status = "not_established"
        block.lcoa_note = f"Cost of ammonia not established: the engine failed ({exc})"
    return block


def _fill_lcoh(block: TeaBlock, network, cfg) -> None:
    """The fleet LCOH onto ``block`` (the body ``compute_tea`` had before 28a)."""
    from services.results.lcoh import UNSURE_ELECTROLYSERS, unsure_electrolysers

    if not has_electrolyser_links(network):
        unsure = unsure_electrolysers(network)
        block.lcoh_status = "not_established" if unsure else "skipped"
        block.lcoh_note = (UNSURE_ELECTROLYSERS + ", ".join(unsure) if unsure
                           else "LCOH skipped: the network has no electrolyser Links")
        return
    try:
        from services.results.lcoh import compute_lcoh, idle_electrolysers
        from services.solver_service import SolverConfig

        payload = compute_lcoh(network, cfg or SolverConfig(),
                               result_df=_live_result_df)
    except Exception as exc:  # noqa: BLE001 — flagged, never zeroed
        block.lcoh_status = "not_established"
        block.lcoh_note = f"LCOH not established: LCOH engine failed ({exc})"
        return
    if (payload or {}).get("unavailable_reason"):
        # assistant-assurance 17: an integer (MIP) solve has no electricity price.
        block.lcoh_status = "not_established"
        block.lcoh_note = "LCOH not established: an integer (MIP) solve has no electricity price"
        return
    total = (payload or {}).get("total") or {}
    value = total.get("lcoh_eur_per_kg_h2")
    if value is None or not math.isfinite(float(value)):
        n_rows = len((payload or {}).get("rows") or [])
        block.lcoh_status = "not_established"
        block.lcoh_note = (
            f"LCOH not established: {n_rows} electrolyser Link(s) but no H₂ "
            "produced in the solved dispatch (Links never consumed)")
        return
    block.lcoh_eur_per_kg = float(value)
    block.currency = payload.get("currency") or block.currency
    block.lcoh_status = "ok"
    block.lcoh_note = (
        f"LCOH: the electrolyser fleet's CAPEX, VOM and electricity cost, divided by the H₂ produced, over "
        f"{len(payload.get('rows') or [])} electrolyser Link(s), LHV basis")
    block.idle_electrolysers = idle_electrolysers(payload)
    if block.idle_electrolysers:
        block.lcoh_note += (". The cost of hydrogen includes the fixed cost of electrolysers that are built but never run: "
                            + ", ".join(block.idle_electrolysers))
    if payload.get("unsure_links"):
        block.lcoh_note += f". {UNSURE_ELECTROLYSERS}{', '.join(payload['unsure_links'])}"
    block.lcoh_note += _price_basis(network)
    block.notes = f"{block.notes}; {block.lcoh_note}"


def assemble_reference_design_report(
    *,
    archetype: str,
    pack_hash: str,
    assumptions_hash: str,
    section_payloads: dict[str, tuple[SectionStatus, dict[str, Any] | None, str | None]],
    pipeline: EHStudyPipeline,
    ens_cap_permyriad: float | None = None,
    achieved_ens_permyriad: float | None = None,
    achieved_shed_hours: float | None = None,
    mc_lole_h: float | None = None,
    certified: bool | None = None,
    cost_at_target_eur: float | None = None,
    battery_wear_eur: float | None = None,
    process_plan: dict[str, Any] | None = None,
    period_basis: str | None = None,
    valued_to_year: int | None = None,
    tea: TeaBlock | None = None,
    gates: GatesBlock | None = None,
    notes: list[str] | None = None,
    input_stamp: dict[str, Any] | None = None,
) -> ReferenceDesignReport:
    """Build the one product artifact from stage fragments + completeness."""
    sections: dict[str, SectionState] = {}
    completeness: dict[str, SectionStatus] = {}
    for name in REPORT_SECTIONS:
        if name in section_payloads:
            status, payload, note = section_payloads[name]
        else:
            status, payload, note = "not_established", None, None
        sections[name] = SectionState(status=status, payload=payload, note=note)
        completeness[name] = status

    return ReferenceDesignReport(
        archetype=archetype,  # type: ignore[arg-type]
        pack_hash=pack_hash,
        assumptions_hash=assumptions_hash,
        ens_cap_permyriad=ens_cap_permyriad,
        achieved_ens_permyriad=achieved_ens_permyriad,
        achieved_shed_hours=achieved_shed_hours,
        mc_lole_h=mc_lole_h,
        certified=certified,
        cost_at_target_eur=cost_at_target_eur,
        battery_wear_eur=battery_wear_eur,
        process_plan=process_plan,  # type: ignore[arg-type]
        period_basis=period_basis,  # type: ignore[arg-type]
        valued_to_year=valued_to_year,
        sections=sections,
        completeness=completeness,
        pipeline=pipeline,
        tea=tea,
        gates=gates,
        notes=list(notes or []),
        input_stamp=input_stamp,
    )


def pipeline_from_records(
        records: list[PipelineStageRecord], *,
        budget_solves: int,
        solves_consumed: int,
        aborted: bool = False) -> EHStudyPipeline:
    return EHStudyPipeline(
        stages=records,
        budget_solves=budget_solves,
        solves_consumed=solves_consumed,
        aborted=aborted,
    )


def export_reference_design(report: ReferenceDesignReport) -> dict[str, Any]:
    """Stable-key export for golden fixtures / CSV/JSON download."""
    raw = report.model_dump(mode="json")
    out = {k: raw.get(k) for k in EXPORT_KEYS}
    # The input stamp (template-e2e 52) only when the study took one: a report
    # without it keeps master's export shape.
    if raw.get("input_stamp") is not None:
        out["input_stamp"] = raw["input_stamp"]
    if raw.get("process_plan") is not None:  # only a hub with process units has one
        out["process_plan"] = raw["process_plan"]
    return out


def store_eh_report(store: dict, report: ReferenceDesignReport) -> None:
    store[EH_REPORT_STORE_KEY] = report.model_dump(mode="json")


def load_eh_report(store: dict) -> ReferenceDesignReport | None:
    raw = store.get(EH_REPORT_STORE_KEY)
    if not raw:
        return None
    if isinstance(raw, ReferenceDesignReport):
        return raw
    return ReferenceDesignReport.model_validate(raw)


LEGACY_CRITICALITY_NOTE = (
    "Saved before FMEA criticality was put on a per-year basis: these "
    "criticality and severity figures are per modelled horizon, not per "
    "year. Re-run the study for per-year figures.")


def mark_legacy_fmea_top(payload: dict | None) -> dict | None:
    """
    LC-30: a saved ``fmea_top`` payload whose engine rows carry no
    ``criticality_basis`` predates the annualising — its criticality is the
    horizon's ΔEUE × VoLL. Never show it as per-year: return a copy with each
    such row marked ``criticality_basis="per_horizon_legacy"``, the payload's
    ``criticality_caveat`` set, and the caveat leading the class-A
    ``copt_fidelity_note`` (the note the panel shows beside the table).
    C#14: a class-B row with no ``delta_eue_basis`` holds the full-horizon
    ΔEUE; ``worksheet.mark_legacy_delta_eue`` blanks it (never shown or
    ranked as expected) and the payload's ``delta_eue_caveat`` says why.
    Current payloads come back unchanged.
    """
    if not isinstance(payload, dict):
        return payload
    class_a = payload.get("class_a") if isinstance(payload.get("class_a"), dict) else None
    # ``top``: the one merged list builds before the per-class ranks wrote.
    groups = [payload.get("rows"), payload.get("top"), (class_a or {}).get("rows")]
    def _legacy(r) -> bool:
        # Class C was always per event, so an old class-C row is not legacy.
        return (isinstance(r, dict) and "criticality_basis" not in r
                and r.get("criticality_eur_per_year") is not None
                and r.get("failure_class") != "C")

    rows_all = [r for g in groups if isinstance(g, list) for r in g]
    crit_legacy = any(_legacy(r) for r in rows_all)
    # C#14: a class-B ΔEUE saved before the expected basis.
    delta_legacy = any(is_legacy_class_b_delta(r) for r in rows_all)
    if not (crit_legacy or delta_legacy):
        return payload

    def _mark(rows):
        if not isinstance(rows, list):
            return rows
        return [mark_legacy_delta_eue(
                    {**r, "criticality_basis": "per_horizon_legacy"} if _legacy(r) else r)
                for r in rows]

    out = {**payload}
    if crit_legacy:
        out["criticality_caveat"] = LEGACY_CRITICALITY_NOTE
    if delta_legacy:
        out["delta_eue_caveat"] = LEGACY_DELTA_EUE_NOTE
    for key in ("rows", "top"):
        if key in payload:
            out[key] = _mark(payload[key])
    if class_a is not None:
        note = class_a.get("copt_fidelity_note")
        lead = LEGACY_CRITICALITY_NOTE if crit_legacy else None
        out["class_a"] = {**class_a, "rows": _mark(class_a.get("rows")),
                          "copt_fidelity_note": "; ".join(
                              x for x in (lead, note) if x) or None}
        if delta_legacy:
            # Its own line, first among the notes the panel shows beside
            # the table (UX 44: no "; " chain).
            out["class_a"]["delta_eue_caveat"] = LEGACY_DELTA_EUE_NOTE
    return out


OLD_COST_PER_MWH_NOTE = (
    "The cost per MWh is out of date: the study worked it out by an older rule, which can be "
    "several times too high. Run the study again.")
OLD_IDLE_NOTE = (
    "The study left out the cost of any electrolyser that is built but never runs, so the cost of "
    "hydrogen could come out too low. Run the study again.")
OLD_COST_AT_TARGET_NOTE = (
    "The cost at target is out of date: the study took too much off it for unserved energy, so it "
    "could come out too low, and so could the costs of its options. Run the study again.")
OLD_UNIT_COST_NOTE = (
    "The study counted every plant for all investment periods, also before it was "
    "built, so the cost could come out too high. Run the study again.")


def _withhold_old_unit_costs(tea, periods: bool):
    """A ``tea`` block without the figures an older rule worked out: the cost per MWh from before
    E1-28, and with several investment ``periods`` the costs of hydrogen and ammonia from before E1-27;
    the cost of hydrogen also from before it counted idle electrolysers. An odd value counts as absent."""
    if not isinstance(tea, dict):
        return None
    tea = dict(tea)
    if not isinstance(tea.get("lcoe_note", ""), str):
        tea["lcoe_note"] = None
    idle = tea.get("idle_electrolysers")
    if idle is not None and not (isinstance(idle, list) and all(isinstance(x, str) for x in idle)):
        tea["idle_electrolysers"] = None
    out = dict(tea)
    if not tea.get("electricity_only") and tea.get("lcoe_eur_per_mwh") is not None:
        out.update({"lcoe_eur_per_mwh": None, "lcoe_note": OLD_COST_PER_MWH_NOTE,
                    "notes": OLD_COST_PER_MWH_NOTE, "lcoe_out_of_date": True})
    for product, unit in (("lcoh", "eur_per_kg"), ("lcoa", "eur_per_t")):
        old = None
        if periods and not tea.get("years_in_service"):
            old = OLD_UNIT_COST_NOTE
        elif product == "lcoh" and tea.get("idle_electrolysers") is None:
            old = OLD_IDLE_NOTE
        if old and tea.get(f"{product}_{unit}") is not None:
            out.update({f"{product}_{unit}": None, f"{product}_status": "not_established",
                        f"{product}_note": old})
            # The notes quote the formula and the amounts behind the withheld figure.
            out.update({"notes": old, "unit_costs_out_of_date": True})
    return out


def old_shortfall_cost(body: dict) -> bool:
    """Whether a stored study took too much off its cost at target for unserved energy (before
    E1-28): it left some unserved over several investment periods, which a solve can discount. An
    unknown amount reads as some."""
    tea = body.get("tea")
    return (body.get("period_basis") == "npv_multi_period"
            and body.get("achieved_ens_permyriad") != 0
            and not (isinstance(tea, dict) and tea.get("electricity_only")))


def mark_legacy_report(body: dict) -> dict:
    """An exported report with its ``fmea_top`` payload through ``mark_legacy_fmea_top``, and
    without the costs an older rule worked out (a copy; the input is not mutated)."""
    if not isinstance(body, dict):
        return body
    sections = body.get("sections") if isinstance(body.get("sections"), dict) else {}
    periods = body.get("period_basis") == "npv_multi_period"
    marked = {}
    fmea, tea = sections.get("fmea_top"), sections.get("tea")
    if isinstance(fmea, dict) and isinstance(fmea.get("payload"), dict):
        marked["fmea_top"] = {**fmea, "payload": mark_legacy_fmea_top(fmea["payload"])}
    if isinstance(tea, dict):
        marked["tea"] = {**tea, "payload": _withhold_old_unit_costs(tea.get("payload"), periods)}
    out = dict(body)
    if not isinstance(body.get("cost_note", ""), str):
        out["cost_note"] = None
    if old_shortfall_cost(body):
        out.update({"cost_at_target_eur": None, "cost_note": OLD_COST_AT_TARGET_NOTE})
        if isinstance(sections.get("cost"), dict):
            marked["cost"] = {**sections["cost"], "status": "not_established",
                              "payload": None, "note": OLD_COST_AT_TARGET_NOTE}
            if isinstance(body.get("completeness"), dict):
                out["completeness"] = {**body["completeness"], "cost": "not_established"}
    if "tea" in body:
        out["tea"] = _withhold_old_unit_costs(body["tea"], periods)
    if marked:
        out["sections"] = {**sections, **marked}
    return out


def record_report(record: dict | None) -> dict | None:
    """The report a study record keeps, or None: the ONE rule the export and
    ``eh_review.review_latest`` share. Any record that is not still running
    (done, failed, aborted, partial) may hold one; a running record's report
    describes a different run."""
    if not isinstance(record, dict) or record.get("status") == "running":
        return None
    rep = record.get("report")
    return rep if isinstance(rep, dict) else None


#: The recipe a report's input stamp is read under (FP-OLD-1): the provenance
#: graph's input fingerprint, the one a solve and a stage pin. It hashes what the
#: study's solves read (the canonical network, the solve config, the stored
#: series and the DC and reserve terms), which `portfolio.network_fingerprint`
#: (adequacy rows only: no Links, so not the class-B import sweep) does not.
INPUT_STAMP_RECIPE = "input_fingerprint"


def input_stamp(ctx) -> dict[str, Any] | None:
    """The stamp of `ctx`'s current inputs, or None when they cannot be hashed.
    The caller holds the network lock (the study's hold), so this hashes afresh."""
    from services.adequacy import study_rules
    from services.provenance_graph import runs
    from services.solver import solve_rules

    digest = runs.input_fingerprint(ctx, exact=False)  # None for no context
    if not digest:
        return None
    # "plain": the `exact=False` form, the one a stage pins (``study_chain``).
    # The study solves the network too: the solve rules that reached it (`solve_rules`), when any did.
    rules = solve_rules.touching_in(ctx)
    return {"recipe": INPUT_STAMP_RECIPE, "version": runs.vouching_versions()[0],
            "form": "plain", "digest": digest, **({"solve_rules": rules} if rules else {}),
            # Only where a rule applies: every other stamp stays as it was.
            **(study_rules.mark() if study_rules.outdated({}, ctx.network) else {})}


def _stamp_is_readable(stamp) -> bool:
    """A stamp this code can compare: the recipe it names, under a version that
    may still vouch for a recorded digest (`runs.vouching_versions`)."""
    from services.provenance_graph import runs

    return (isinstance(stamp, dict) and stamp.get("recipe") == INPUT_STAMP_RECIPE
            and stamp.get("form") == "plain"
            and isinstance(stamp.get("digest"), str) and bool(stamp["digest"])
            and isinstance(stamp.get("solve_rules", {}), dict)
            and stamp.get("version") in runs.vouching_versions())


def report_freshness(report: ReferenceDesignReport, record: dict | None, ctx,
                     quiet) -> dict[str, str | None]:
    """Whether the network and sidecars still are what the study read (GK A on te 52).

    ``{"state": "current" | "stale" | "unknown", "reason": ...}``. Stale when the
    input digest or the study's sidecar basis (``front_runner.study_basis``) moved,
    or a solve rule reaches the network today that the study's solves did not have.
    Unknown, never current, when the report has no readable stamp, there is no
    open project, a write is in flight (``network_busy``), or the basis cannot be
    read. The digest is read without waiting (``runs.settled_input_fingerprint``,
    the polled read the Guided flow uses); `quiet` is that read's token.

    The digest decides, not the edit counter: an edit undone reads current
    again, and the record's ``edited_since_study`` (by revision) may still say
    edited. One residual is the cache's: a REST edit whose revision bump has not
    landed yet can read the last state's digest until it does (``study_chain._quiet``)."""
    from services.adequacy import study_rules
    from services.adequacy.front_runner import study_basis_changed
    from services.provenance_graph import runs
    from services.solver import solve_rules

    stamp = report.input_stamp
    if stamp is None:
        return {"state": "unknown", "reason": "no_stamp"}
    if not _stamp_is_readable(stamp):
        return {"state": "unknown", "reason": "stamp_unreadable"}
    if ctx is None:
        return {"state": "unknown", "reason": "no_project"}
    settled, current = runs.settled_input_fingerprint(ctx, quiet, recorded=stamp["digest"])
    if not settled:
        return {"state": "unknown", "reason": "network_busy"}
    if current is None:
        return {"state": "unknown", "reason": "inputs_unreadable"}
    if current != stamp["digest"]:
        return {"state": "stale", "reason": "network_changed"}
    # A rule may read the report's stamp, or the figures on the study record.
    if study_rules.outdated(stamp, ctx.network) or (
        isinstance(record, dict) and record
        and study_rules.outdated(record, ctx.network)
    ):
        return {"state": "stale", "reason": "study_rules"}
    held = stamp.get("solve_rules") or {}
    today = solve_rules.touching_in(ctx)
    if any(held.get(name) != version for name, version in today.items()):
        return {"state": "stale", "reason": "solve_rules"}
    # The sidecar basis lives on the study record (te 59). A report with no
    # record, a record from before the basis, or one from a project with no
    # directory (whose sidecars a later save may add) cannot be called current
    # (GK A (51) #4).
    rec = record if isinstance(record, dict) else {}
    moved = (study_basis_changed(rec["project_dir"], rec.get("sidecar_digests"))
             if rec.get("project_dir") else None)
    if moved:
        return {"state": "stale", "reason": "sidecars_changed"}
    from services.adequacy.engine_revision import REASON, outdated

    if outdated(rec, getattr(ctx, "network", None), ctx):
        return {"state": "stale", "reason": REASON}
    if moved is None:
        return {"state": "unknown", "reason": "no_sidecar_basis"}
    return {"state": "current", "reason": None}


def open_project_freshness(report: ReferenceDesignReport, record: dict | None) -> dict[str, str | None]:
    """``report_freshness`` against the open project, read the way the Guided
    flow's poll reads it: never waiting, never a write in flight."""
    from services.pypsa_service import PyPSAService
    from services.study_chain import _quiet

    try:
        ctx = PyPSAService.get_active_context()
    except Exception:  # no project open, or none can be resolved
        ctx = None
    return report_freshness(report, record, ctx, lambda: _quiet(ctx))


def eh_reference_design_http_payload(
        store: dict, record: dict | None = None, *,
        freshness=None) -> tuple[dict | None, int]:
    """Return (body, status) for GET /results/eh_reference_design.

    TE2E-16: a later foreground solve clears the stored report, but the study
    record keeps its own copy. With ``record`` given, that copy is served in
    the same export shape instead of 204. The body then carries ``stale``
    (true when it came from the record) and ``edited_since_study`` (the
    record's own value, as ``eh_review`` reports it), so a saved file says it
    is from an earlier run. Both keys are only added when ``record`` is given.
    With ``freshness(report, record)`` given (``report_freshness`` bound to the
    open project), ``inputs_freshness`` says whether the network the report was
    computed on is still the current one (template-e2e 52).
    """
    report, stale = load_eh_report(store), False
    if report is None and record_report(record) is not None:
        try:
            report = ReferenceDesignReport.model_validate(record_report(record))
            stale = True
        except ValueError:
            report = None
    if report is None:
        return None, 204
    from services.adequacy import critical_load_gate
    from services.adequacy.engine_revision import corrected_fields

    body = critical_load_gate.withheld_report(
        mark_legacy_report(export_reference_design(report)), critical_load_gate.open_project_note())
    if isinstance(record, dict):
        body["stale"] = stale
        body["edited_since_study"] = record.get("edited_since_study")
        if record.get("out_of_date_note"):
            body["out_of_date_note"] = record["out_of_date_note"]
        body.update(corrected_fields(record))
    if freshness is not None:
        # Only now, with a report in hand, is the network read (GK A (42)).
        body["inputs_freshness"] = freshness(report, record)
    return body, 200
