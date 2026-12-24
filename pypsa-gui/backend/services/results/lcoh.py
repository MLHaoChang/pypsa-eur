"""
Lifted from `routers.results` (get_lcoh).

The handler keeps the network lookup, the `_dispatch_ready` gate and every
`_state` read; this module gets the arithmetic and returns the payload, or
`None` where the endpoint answers 204. Result frames arrive through the
injected `result_df` callable where one is needed, so this runs on any
network with no router state — see `tests/test_results_seam.py`.

pandas / numpy / math are imported locally inside each function, the pattern
the router already used, so they are intentionally absent from this header.
"""
from __future__ import annotations

import re

from services.period_utils import (
    active_period_years,
    in_the_run,
    is_multi_period,
    snapshot_weights,
    years_in_service,
)
from services.results.load_frames import corrected_marginal_prices

#: MWh of H2 per kg on the lower heating value (1 kg = 33.33 kWh): EUR/MWh x this = EUR/kg,
#: MWh / this = kg. The one factor `compute_lcoh` and the headline's kg/h card use.
MWH_PER_KG_H2 = 0.03333



# Carrier names, for telling an electrolyser by the buses it joins. `busCarriers.ts` holds the same
# patterns (`test_lcoh_idle_plant.py` compares them).
_HYDROGEN = r"(h2|h₂)(?!o)|hydrogen"
_ELECTRIC = r"^(ac|dc|el|power|electric(al|ity)?( (grid|network|distribution))?|[elmh]?hv|[lm]v|(low|medium|high) voltage)?$"
_ELECTROLYSIS = r"electroly"
#: Known, and neither hydrogen nor electricity.
_OTHER = r"gas|methan|ch4|ammonia|nh3|biomass|waste|wood|oil|diesel|fuel|coal|lignite|heat|steam|cool|water|co2"


def _sort_links(n) -> tuple[list[str], list[str]]:
    """The Links that make hydrogen from electricity, and those that may do so but whose buses don't say.

    Decided by the buses, not by the Link's name: a fuel cell, a hydrogen turbine and a pipeline often
    carry "H2" too. A Link into a hydrogen bus counts when its feed is known as electricity or its
    carrier names electrolysis; a feed the app doesn't know is not enough. Such a carrier also
    decides where the outlet bus is not named as hydrogen, unless it is a known other product."""
    links = getattr(n, "links", None)
    if links is None or links.empty:
        return [], []

    def carrier(frame, name) -> str:
        value = frame.at[name, "carrier"] if "carrier" in frame.columns and name in frame.index else None
        return value.strip() if isinstance(value, str) else ""

    def has(pattern, text) -> bool:
        return re.search(pattern, text, re.I) is not None

    sure, unsure = [], []
    for name in links.index:
        own = carrier(links, name)
        feed, out = (carrier(n.buses, links.at[name, bus]) for bus in ("bus0", "bus1"))
        if has(_HYDROGEN, feed):
            continue
        named, to_h2 = has(_ELECTROLYSIS, own), has(_HYDROGEN, out)
        if (to_h2 or not has(_OTHER, out)) if named else (to_h2 and has(_ELECTRIC, feed)):
            sure.append(name)
        elif (not has(_OTHER, feed) if to_h2
              else has(_HYDROGEN, own) and has(_ELECTRIC, feed) and has(_ELECTRIC, out)):
            unsure.append(name)
    return sure, unsure


def electrolyser_links(n) -> list[str]:
    """The Links that make hydrogen from electricity (`busCarriers.ts::isElectrolyser` is the same rule)."""
    return _sort_links(n)[0]


def unsure_electrolysers(n) -> list[str]:
    """Links left out of the cost of hydrogen because their buses don't say what they are."""
    return _sort_links(n)[1]


#: Before the names of `unsure_electrolysers`; `idleElectrolysers.ts` has the same words.
UNSURE_ELECTROLYSERS = ("Left out of the cost of hydrogen, because the carriers of the buses don't say whether it "
                        "makes hydrogen from electricity (set them, for example AC and H2): ")


#: A plant that makes less than this share of what its size could make is idle: the flow is a
#: solver's rounding, not a run (five minutes of full output a year).
_IDLE_SHARE = 1e-5


def idle_electrolysers(payload: dict) -> list[str]:
    """The built and paid Links of a `compute_lcoh` payload that made no hydrogen: their fixed cost
    is in the fleet's cost (finance ruling, 23 December 2026), so a reader of it is told. Under a euro
    the size is a solver's rounding."""
    return [r["name"] for r in payload.get("rows") or []
            if r["lcoh_eur_per_mwh_h2"] is None and r["capex_eur"] >= 1]


def compute_lcoh(n, cfg, *, result_df, price_limit=...):
    """
    Levelised cost of hydrogen per electrolyser Link.

    Lifted from `routers.results.get_lcoh`, which keeps the network
    lookup, the `_dispatch_ready` gate and the `_state` reads. Returns the
    payload dict, or `None` where the handler returns 204.
    """
    import math

    import pandas as _pd
    from services.compare.economics import (
        hourly_marginal_cost,
        link_efficiency_t,
        link_output_t,
        running_cost_t,
    )
    from services.solver_service import fom_per_horizon
    from services.solver.periodized_costs import periodized_cost_view


    links_df = n.links
    candidate_names, unsure = _sort_links(n)
    left_out = {"unsure_links": unsure} if unsure else {}
    if not candidate_names:
        return {"rows": [], "total": None, "currency": "EUR", **left_out}

    # Snapshot weight × period years — same weighting basis as cost_breakdown.
    sns = n.snapshots
    is_multi = is_multi_period(n)
    weights = snapshot_weights(n, "objective")

    # ENERGY weighting for the H₂-produced denominator follows the `generators`
    # column (matching PyPSA n.statistics() and the Dispatch tab); the cost
    # terms (VOM, electricity input) keep the `objective` weighting above.
    # Identical when the two columns coincide (the common case); they diverge
    # only under representative-week weighting. `snapshot_weights` applies the
    # same generators→objective→1.0 fallback + investment-period years scaling.
    # (The router called `routers.compare._build_snapshot_weights` here through
    # a lazy import to dodge an import cycle; that helper is a documented thin
    # wrapper over exactly this call, and a service must not import a router.)
    energy_weights = snapshot_weights(n, "generators")

    try:
        with periodized_cost_view(n, cfg) as view:
            # `.copy()` is load-bearing: for an asset without overnight_cost
            # PyPSA returns the `capital_cost` COLUMN itself, and the fill's
            # revert restores the typed values into that same object on exit,
            # so an uncopied read here would lose the horizon scaling.
            cap_costs = view.c["Link"].capital_cost
            if not isinstance(cap_costs, _pd.Series):
                cap_costs = _pd.Series(cap_costs, index=links_df.index)
            cap_costs = cap_costs.copy()
    except Exception:
        # Typed annualised figure → the per-horizon basis the LP charged
        # (`fom_per_horizon` applies exactly that scaling to any column).
        cap_costs = fom_per_horizon(
            n, links_df.get("capital_cost", _pd.Series(0.0, index=links_df.index)))
    # Fixed O&M. `n.c["Link"].capital_cost` is PyPSA's INVESTMENT-only accessor
    # (`fom_cost=None`); the LP objective paid `periodized_cost = capital_cost
    # + fom_cost` per MW, and so must the LCOH numerator, or an electrolyser
    # with FOM levelises too low against the objective and against
    # /results/asset_economics. Reported separately as `fom_eur_per_year` too.
    # `fom_per_horizon`: the typed FOM is annual, the LP charged it per
    # modelled horizon (see `services.solver.periodized_costs.fom_horizon_factor`).
    if "fom_cost" in links_df.columns:
        fom_costs = fom_per_horizon(n, links_df["fom_cost"])
    else:
        fom_costs = _pd.Series(0.0, index=links_df.index)

    # assistant-assurance 17 (after the electrolyser filter, so a network
    # without one keeps its empty answer): an integer (MIP) solve's bus prices are 0.0, not
    # prices, so the electricity-cost term (and the LCOH) is not established.
    # `price_limit` is the caller's judgement of the solve that wrote the
    # prices (the route's `solved_price_limit`); without one, `n` under `cfg`.
    from harness.solve_validity import MIP_PRICES_TEXT, mip_price_limit
    if price_limit is ...:
        price_limit = mip_price_limit(n, cfg)
    if price_limit is not None:
        return {"rows": [], "total": None, "currency": "EUR",
                "unavailable_reason": price_limit, "message": MIP_PRICES_TEXT}

    # bus0 marginal prices for the electricity-cost term. Use the merit-order
    # SUBSIDY-REMOVED duals (the same correction asset_economics and the Compare
    # per-carrier economics apply via the shared helper) — NOT raw
    # n.buses_t.marginal_price. Under a curtailment_cost subsidy the raw bus
    # dual goes negative wherever a subsidised renewable sets the price, which
    # makes the electrolyser's electricity input cost negative (unphysical — no
    # money flows; it's an LP-accounting artefact) and understates LCOH.
    # corrected_marginal_prices restores the real price at those buses/snapshots.
    try:
        bus_prices = corrected_marginal_prices(n, result_df=result_df)
    except Exception:
        try:
            bus_prices = n.buses_t.marginal_price
        except Exception:
            bus_prices = None

    p0 = getattr(n.links_t, "p0", None)
    if p0 is None or p0.empty:
        return {"rows": [], "total": None, "currency": "EUR", **left_out}

    rows: list[dict] = []
    # Fleet accumulators for the aggregated LCOH at the bottom.
    # `fleet_capex_per_year` is the sum of annualised €/yr CAPEX across
    # links (the value surfaced in the response for backwards display
    # compatibility). `fleet_capex_total` is the horizon-total CAPEX used
    # in the LCOH numerator — see the active_years comment below.
    fleet_capex_per_year = 0.0
    fleet_fom_per_year = 0.0
    fleet_capex_total = 0.0
    fleet_vom = 0.0
    fleet_elec = 0.0
    fleet_h2 = 0.0
    # Fleet per-period accumulators. Only populated when the network is
    # multi-period; lets the frontend Economics tab switch between the
    # horizon-aggregate LCOH (when "Aggregated" is selected) and the
    # period-scoped LCOH for any specific year.
    fleet_by_period: dict[int, dict[str, float]] = {}

    # Helpers for per-period slicing — Multi-period MultiIndex → list of
    # period years; flat → empty (no per-period view).
    if is_multi:
        try:
            unique_periods = sorted({int(p) for p in sns.get_level_values(0)})
            period_level = sns.get_level_values(0)
        except Exception:
            unique_periods = []
            period_level = None
    else:
        unique_periods = []
        period_level = None

    # Years each Link is charged for. Per-row OPEX, electricity, and H₂
    # totals are already weighted by `weights = sw * years_s`,
    # so they accumulate ACROSS investment periods (e.g. multi-period run
    # over [2030(years=5), 2040(years=10)] yields totals that span 15
    # operational years). CAPEX is computed as `capital_cost × p_nom_opt`
    # which is PyPSA's ANNUALISED value (€/yr). To keep the LCOH numerator
    # consistent — apples-to-apples integration across the same horizon —
    # scale CAPEX by the horizon's years before mixing it with
    # OPEX/elec. Without this, a 15-year-horizon LCOH would have ~1× CAPEX
    # divided by ~15× H₂ and silently understate by an order of magnitude.
    # Flat networks (no investment periods) get factor=1.0, preserving
    # the legacy per-row formula `1-yr CAPEX + 1-yr OPEX`.
    # Of those years each Link pays for the ones it is in service (E1-27), by its own
    # build year and lifetime. Not yet: stages of limits per period (E1-26).
    active_years = active_period_years(n, "Link")
    charged = years_in_service(n, "Link")
    switched_on = in_the_run(links_df).index

    for name in candidate_names:
        try:
            p_nom_opt = float(links_df.at[name, "p_nom_opt"]) if "p_nom_opt" in links_df.columns else float(links_df.at[name, "p_nom"])
        except (TypeError, ValueError, KeyError):
            continue
        if not math.isfinite(p_nom_opt) or p_nom_opt <= 0:
            continue
        try:
            cc = float(cap_costs.at[name]) if name in cap_costs.index else 0.0
        except Exception:
            cc = 0.0
        if not math.isfinite(cc) or cc < 0:
            cc = 0.0
        try:
            fom_rate = float(fom_costs.at[name]) if name in fom_costs.index else 0.0
        except Exception:
            fom_rate = 0.0
        if not math.isfinite(fom_rate) or fom_rate < 0:
            fom_rate = 0.0
        if name not in switched_on:
            cc = fom_rate = 0.0
        # `capex_eur_per_year` is the asset's FIXED cost: annuitised investment
        # + FOM (the LP coefficient × p_nom_opt). The field name predates FOM
        # and is API; `fom_eur_per_year` is the FOM share of it.
        fom_eur_per_year = fom_rate * p_nom_opt
        capex_eur_per_year = (cc + fom_rate) * p_nom_opt
        years_charged = float(charged.at[name])

        try:
            eff = float(links_df.at[name, "efficiency"])
        except (TypeError, ValueError, KeyError):
            eff = 1.0
        if not math.isfinite(eff) or eff <= 0:
            eff = 1.0

        try:
            mc = float(links_df.at[name, "marginal_cost"])
        except (TypeError, ValueError, KeyError):
            mc = 0.0

        if name not in p0.columns:
            continue
        try:
            disp = p0[name].reindex(sns).fillna(0.0).astype(float)
        except Exception:
            continue
        # Only count the CONSUMING direction (positive p0). A reverse-flow
        # snapshot represents the link running in fuel-cell mode and isn't
        # part of H2 production cost.
        consume = disp.clip(lower=0)
        # H2 out, the same count as the Compare per-asset LCOH (`link_output_t`, issue 18).
        eff_t = link_efficiency_t(n, name, eff, sns)
        h2_t = link_output_t(disp, eff_t, energy_weights)
        h2_produced_mwh = float(h2_t.sum())
        if isinstance(eff_t, _pd.Series) and h2_produced_mwh > 0:     # the row shows the efficiency it ran at
            eff = h2_produced_mwh / float((consume * energy_weights).sum())
        idle_below = _IDLE_SHARE * p_nom_opt * eff_t * energy_weights
        # A built Link that made no H2 still carries its fixed cost into the fleet, as in the cost of
        # ammonia (finance ruling, 23 December 2026): it has no figure of its own.

        # Variable OPEX (€): Σ |p0| × marginal_cost × weight. Use |p0| so
        # reverse-flow snapshots still attract their marginal cost (PyPSA's
        # convention).
        # Reports 12: an hourly VOM (`links_t.marginal_cost`) prices each hour as the LP does, the
        # static column otherwise; `vom_t` is the rule compare/economics.py applies too (a negative
        # price is booked, a non-finite hour books nothing). `running_cost_t` adds a committed unit's
        # stand-by, start and stop costs.
        vom_series = running_cost_t(n, "links", name, disp.abs(), hourly_marginal_cost(n, "links", name, sns),
                                    mc, weights)
        vom_cost = float(vom_series.sum())

        # Electricity input cost: bus0 marginal price × consume_t × weight.
        bus0 = links_df.at[name, "bus0"] if "bus0" in links_df.columns else None
        elec_cost = 0.0
        if bus_prices is not None and bus0 is not None and bus0 in bus_prices.columns:
            try:
                bp = bus_prices[bus0].reindex(sns).fillna(0.0).astype(float)
                elec_cost = float((consume * bp * weights).sum())
            except Exception:
                elec_cost = 0.0

        # Horizon-total CAPEX for the LCOH numerator — annualised €/yr × the
        # years the Link is in service across all investment periods. Keeps the
        # ratio's units consistent (€ / MWh_H2) regardless of horizon length.
        capex_total_eur = capex_eur_per_year * years_charged

        total_cost = capex_total_eur + vom_cost + elec_cost
        lcoh_eur_per_mwh = total_cost / h2_produced_mwh if h2_produced_mwh > float(idle_below.sum()) else None
        # Convert €/MWh_H2 → €/kg using LHV: 33.33 MWh / kg
        # (1 kg H2 = 33.33 kWh = 0.03333 MWh, so €/MWh × 0.03333 → €/kg)
        lcoh_eur_per_kg = lcoh_eur_per_mwh * MWH_PER_KG_H2 if lcoh_eur_per_mwh is not None else None

        # Per-period breakdown for the Economics tab's period selector. For
        # each investment period:
        #   - h2[P]  = Σ link_output_t (p0⁺ × eff × generators weight) over snapshots in P
        #   - elec[P] = Σ consume × bus0_price × weight over snapshots in P
        #   - vom[P] = Σ |p0| × mc × weight over snapshots in P
        #   - capex[P] = annuitised cc × p_nom_opt × the years of P it is in service
        # All cost contributions in € for the period; LCOH[P] = sum / h2[P].
        per_period_rows: list[dict] = []
        if is_multi and unique_periods and period_level is not None:
            for p in unique_periods:
                mask = period_level == p
                try:
                    consume_p = consume[mask]
                    weights_p = weights[mask]
                except Exception:
                    continue
                # H₂ (energy) on the generators basis (`link_output_t`); VOM/elec (cost) on objective.
                h2_p_mwh = float(h2_t[mask].sum())
                vom_p = float(vom_series[mask].sum())
                elec_p = 0.0
                if bus_prices is not None and bus0 is not None and bus0 in bus_prices.columns:
                    try:
                        bp_p = bus_prices[bus0][mask].reindex(consume_p.index).fillna(0.0).astype(float)
                        elec_p = float((consume_p * bp_p * weights_p).sum())
                    except Exception:
                        elec_p = 0.0
                years_p = float(active_years.at[name, p])
                capex_p = capex_eur_per_year * years_p
                fom_p = fom_eur_per_year * years_p
                tot_p = capex_p + vom_p + elec_p
                lcoh_p = tot_p / h2_p_mwh if h2_p_mwh > float(idle_below[mask].sum()) else None
                lcoh_p_kg = lcoh_p * MWH_PER_KG_H2 if lcoh_p is not None else None
                per_period_rows.append({
                    "period": int(p),
                    "h2_produced_mwh": h2_p_mwh,
                    "capex_eur": capex_p,
                    "fom_eur": fom_p,
                    "vom_cost_eur": vom_p,
                    "electricity_cost_eur": elec_p,
                    "lcoh_eur_per_mwh_h2": lcoh_p,
                    "lcoh_eur_per_kg_h2": lcoh_p_kg,
                })
                # Roll into fleet per-period totals.
                fb = fleet_by_period.setdefault(int(p), {
                    "h2_produced_mwh": 0.0, "capex_eur": 0.0, "fom_eur": 0.0,
                    "vom_cost_eur": 0.0, "electricity_cost_eur": 0.0,
                })
                fb["h2_produced_mwh"] += h2_p_mwh
                fb["capex_eur"] += capex_p
                fb["fom_eur"] += fom_p
                fb["vom_cost_eur"] += vom_p
                fb["electricity_cost_eur"] += elec_p

        rows.append({
            "name": name,
            "carrier": str(links_df.at[name, "carrier"] or ""),
            "p_nom_opt_mw": p_nom_opt,
            "efficiency": eff,
            "capex_eur_per_year": capex_eur_per_year,
            "fom_eur_per_year": fom_eur_per_year,
            "capex_eur": capex_total_eur,
            "vom_cost_eur": vom_cost,
            "electricity_cost_eur": elec_cost,
            "h2_produced_mwh": h2_produced_mwh,
            "lcoh_eur_per_mwh_h2": lcoh_eur_per_mwh,
            "lcoh_eur_per_kg_h2": lcoh_eur_per_kg,
            "by_period": per_period_rows,
        })
        # Two CAPEX accumulators: annualised €/yr for display, horizon-total
        # for the LCOH numerator (apples-to-apples with OPEX/elec/H₂ totals).
        fleet_capex_per_year += capex_eur_per_year
        fleet_fom_per_year += fom_eur_per_year
        fleet_capex_total += capex_total_eur
        fleet_vom += vom_cost
        fleet_elec += elec_cost
        fleet_h2 += h2_produced_mwh

    rows.sort(key=lambda r: -(r["p_nom_opt_mw"] or 0))

    total = None
    # The fleet has a cost per kg, over the horizon or in a period, where one of its plants has.
    if any(r["lcoh_eur_per_mwh_h2"] is not None for r in rows):
        fleet_total_cost = fleet_capex_total + fleet_vom + fleet_elec
        fleet_lcoh = fleet_total_cost / fleet_h2
        # Per-period fleet LCOH — same shape as the per-row by_period array.
        fleet_by_period_list = []
        for p in sorted(fleet_by_period.keys()):
            fb = fleet_by_period[p]
            tot_p = fb["capex_eur"] + fb["vom_cost_eur"] + fb["electricity_cost_eur"]
            lcoh_p = tot_p / fb["h2_produced_mwh"] if any(
                e["period"] == p and e["lcoh_eur_per_mwh_h2"] is not None
                for r in rows for e in r["by_period"]) else None
            fleet_by_period_list.append({
                "period": p,
                "h2_produced_mwh": fb["h2_produced_mwh"],
                "capex_eur": fb["capex_eur"],
                "fom_eur": fb["fom_eur"],
                "vom_cost_eur": fb["vom_cost_eur"],
                "electricity_cost_eur": fb["electricity_cost_eur"],
                "lcoh_eur_per_mwh_h2": lcoh_p,
                "lcoh_eur_per_kg_h2": lcoh_p * MWH_PER_KG_H2 if lcoh_p is not None else None,
            })
        total = {
            "h2_produced_mwh": fleet_h2,
            "capex_eur_per_year": fleet_capex_per_year,
            "fom_eur_per_year": fleet_fom_per_year,
            # What the LCOH counts: over all periods, as the figures below.
            "capex_eur": fleet_capex_total,
            "vom_cost_eur": fleet_vom,
            "electricity_cost_eur": fleet_elec,
            "lcoh_eur_per_mwh_h2": fleet_lcoh,
            "lcoh_eur_per_kg_h2": fleet_lcoh * MWH_PER_KG_H2,
            "by_period": fleet_by_period_list,
        }
    return {"rows": rows, "total": total, "currency": "EUR", **left_out}
