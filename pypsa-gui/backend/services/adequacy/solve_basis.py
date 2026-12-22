"""The period weights a run's solve charged, and the study cost on them.

One basis for the study's cost and the energy it is divided by
(`.scratch/study-cost-lcoe/definition.md`): each snapshot counts its own
weighting × the weight ``F`` the LP gave its period. ``F`` is read from the
solve's stamp (``assumptions.solve_discount``): present value × years when
auto-discount ran, the network's ``investment_period_weightings.objective``
when the stamp records that it did not, 1 on a single period and when the
stamp records a solve without multi-investment (PyPSA then ignores the weights). The solve
restores the network's own weights afterwards, so without a stamp ``F`` is not
known and nothing here guesses it: the figure is not established, with a reason.

Never read from today's solver config: the rate may have changed since.
"""

from __future__ import annotations

import math
from typing import Any

import pandas as pd

OBJECTIVE_NOT_FINITE = "objective_not_finite"
WEIGHTS_UNKNOWN = "solve_weights_unknown"
MYOPIC = "objective_covers_last_period_only"
ROLLING = "objective_covers_last_window_only"
NO_ENERGY = "no_served_electricity"
PRODUCT = "cost_covers_a_product"
HEAT = "cost_covers_heat"
#: Left out by rule (STUDY-LCOE-2 and -3), not a gap.
LEFT_OUT = (PRODUCT, HEAT)

#: Why a study cost (or the cost per MWh over it) has no value, in the words
#: every reader shows.
REASON_TEXT = {
    OBJECTIVE_NOT_FINITE: "the solve did not return a usable cost",
    WEIGHTS_UNKNOWN: (
        "this result does not record how the solve discounted its periods. "
        "Run it again to get the figure"
    ),
    MYOPIC: (
        "the plan was solved one period at a time, so the solve's cost covers only the "
        "last period"
    ),
    ROLLING: (
        "the plan was solved in rolling windows, so the solve's cost covers only the "
        "last window"
    ),
    NO_ENERGY: "no electricity was served",
    # Owner decision STUDY-LCOE-2: true of the site, so running again changes nothing.
    PRODUCT: (
        "the site delivers another product besides electricity, and the study's cost "
        "covers both"
    ),
    HEAT: "the site also supplies heat, and the study's cost covers both",
}


def reason_text(code: str | None) -> str | None:
    """``code`` in words; an unknown code reads as itself, None as None."""
    return None if code is None else REASON_TEXT.get(code, str(code))


def period_weights(n) -> dict[int, float] | None:
    """``{period: F}``; ``{}`` on a single period (F = 1), None when not known."""
    if not isinstance(n.snapshots, pd.MultiIndex):
        return {}
    from services.solver.assumptions import (
        UNKNOWN,
        solve_discount,
        solve_multi_investment,
    )

    stamp = solve_discount(n)
    if stamp == UNKNOWN:
        return None
    periods = [int(p) for p in n.snapshots.get_level_values(0).unique()]
    if stamp is None:
        multi = solve_multi_investment(n)
        if multi is None:
            return None
        if not multi:
            return {p: 1.0 for p in periods}
        own = n.investment_period_weightings["objective"]
        got = {int(p): float(w) for p, w in own.items()}
    else:
        got = stamp["factors"]
    if any(not math.isfinite(got.get(p, math.nan)) for p in periods):
        return None
    return {p: got[p] for p in periods}


def snapshot_weights(n, column: str) -> pd.Series | None:
    """``snapshot_weightings[column]`` × F per snapshot; None when F is not known."""
    f = period_weights(n)
    if f is None:
        return None
    w = n.snapshot_weightings[column].astype(float)
    if not f:
        return w
    return w * [f[int(p)] for p in w.index.get_level_values(0)]


def _shed(n, captured: dict | None) -> pd.DataFrame | None:
    """The solve's shed per Load (snapshot × Load, MW), negative dust clipped."""
    frame = (captured or {}).get("lost_load_t")
    if frame is None or getattr(frame, "empty", True):
        return None
    return frame.clip(lower=0.0).reindex(n.snapshots).fillna(0.0)


def study_cost(n, captured: dict | None) -> tuple[float | None, str | None]:
    """``(cost, reason)``: the LP objective less the shed cost, the shed at the
    weights the LP charged it. Exactly one of the two is None."""
    from services.solver.assumptions import solve_strategy

    strategy = solve_strategy(n)
    if strategy in ("myopic", "rolling"):
        return None, MYOPIC if strategy == "myopic" else ROLLING
    try:
        objective = float(n.objective)
    except (TypeError, ValueError, AttributeError):
        return None, OBJECTIVE_NOT_FINITE
    if not math.isfinite(objective):
        return None, OBJECTIVE_NOT_FINITE
    captured = captured or {}
    # On the years, undiscounted: the LP's own charge on a single period only.
    shed_cost = float(captured.get("lost_load_cost_eur", 0.0) or 0.0)
    if shed_cost and isinstance(getattr(n, "snapshots", None), pd.MultiIndex):
        w = snapshot_weights(n, "objective")
        shed = _shed(n, captured)
        voll = captured.get("voll_eur_per_mwh")
        if w is None or shed is None or voll is None:
            return None, WEIGHTS_UNKNOWN
        shed_cost = float(shed.mul(w, axis=0).to_numpy().sum()) * float(voll)
    return objective - shed_cost, None


def _is_on(n, load: str) -> bool:
    """False for a switched-off Load: the LP leaves its demand out, though a solved
    ``loads_t.p`` still shows it."""
    return "active" not in n.loads.columns or bool(n.loads.at[load, "active"])


def product_loads(n) -> list[str]:
    """The Loads that take something other than electricity (hydrogen, ammonia,
    tonnes, heat) and ask for any of it. A switched-off Load asks for nothing."""
    from services.adequacy.metrics import electrical_columns

    electrical = set(electrical_columns(n, list(n.loads.index)))
    products = [x for x in n.loads.index if x not in electrical and _is_on(n, x)]
    if not products:
        return []
    demand = n.get_switchable_as_dense("Load", "p_set")[products]
    return [x for x in products if float(demand[x].sum()) > 0]


def _is_heat(n, load: str) -> bool:
    from services.solver.assumptions import _canonical_load_carrier_key

    own = n.loads.at[load, "carrier"]
    carrier = (
        own
        if isinstance(own, str) and own.strip()
        else n.buses.at[n.loads.at[load, "bus"], "carrier"]
    )
    return _canonical_load_carrier_key(carrier) == "heat"


def _demand(n, cols: list[str]) -> pd.DataFrame:
    """Demand per Load of ``cols`` (bus units per hour). A solved network's own ``loads_t.p``:
    the demand the LP was built on, load growth included. A switched-off Load asks
    for nothing. Unsolved, or a Load without a column there (a save drops an all-zero one):
    its ``p_set``, fixed Loads included."""
    demand = n.get_switchable_as_dense("Load", "p_set")[cols].astype(float)
    p = getattr(n.loads_t, "p", None)
    if getattr(n, "is_solved", False) and p is not None:
        have = [c for c in cols if c in p.columns]
        demand[have] = p[have]
    demand[[c for c in cols if not _is_on(n, c)]] = 0.0
    return demand


def served_electricity_mwh(n, captured: dict | None) -> tuple[float | None, str | None]:
    """``(MWh, reason)``: electrical demand less the electrical Loads' own shed,
    each snapshot on the weights the solve charged. Exactly one is None. A site
    that also delivers a product has none to divide its cost by (STUDY-LCOE-2)."""
    from services.adequacy.metrics import electrical_columns

    if n.loads is None or n.loads.empty:
        return None, NO_ENERGY
    if products := product_loads(n):
        return None, HEAT if all(_is_heat(n, x) for x in products) else PRODUCT
    w = snapshot_weights(n, "generators")
    if w is None:
        return None, WEIGHTS_UNKNOWN
    demand = _demand(n, electrical_columns(n, list(n.loads.index)))
    served = float(demand.mul(w, axis=0).sum().sum())
    served -= shed_electricity_mwh(n, captured) or 0.0
    return (served, None) if served > 0 else (None, NO_ENERGY)


def shed_electricity_mwh(n, captured: dict | None) -> float | None:
    """Electrical shed on the weights the solve charged; None when not known. The
    shed of a switched-off Load counts: it can only have covered the other Loads."""
    from services.adequacy.metrics import electrical_columns

    w = snapshot_weights(n, "generators")
    if w is None:
        return None
    shed = _shed(n, captured)
    if shed is None:
        return 0.0
    cols = electrical_columns(n, list(shed.columns))
    return float(shed[cols].mul(w, axis=0).to_numpy().sum())


def objective_years(n) -> float | None:
    """The years the LP objective counts: each period's share of a year × F."""
    from services.adequacy.metrics import HOURS_PER_YEAR

    w = snapshot_weights(n, "objective")
    return None if w is None else float(w.sum()) / HOURS_PER_YEAR


def _product_name(n, carrier: str) -> str:
    """The product in words: the network's own name for the carrier, else the
    catalogue's ("H2" is Hydrogen), else the carrier as written."""
    from services.carrier_catalog import CARRIER_CATALOG

    own = n.carriers["nice_name"].get(carrier) if "nice_name" in n.carriers else None
    if isinstance(own, str) and own.strip():
        return own.strip()
    return CARRIER_CATALOG.get(carrier, {}).get("nice_name") or carrier


def unmet_products(n, captured: dict | None) -> list[dict[str, Any]]:
    """Every product (non-electrical) delivery the solved plan left short, over
    the horizon and undiscounted: the shed of its Load, plus what every
    shortfall source on its bus stood in for (`process_products.shortfalls`: a
    generator, or the solve's own slack). ``unmet`` is None when the solve's
    slack was not recorded: not known, never 0."""
    from services import process_products as PP
    from services.flow_service import _size_unit
    from services.period_utils import snapshot_weights as years_weights

    products = product_loads(n)
    if not products:
        return []
    w = years_weights(n, "generators")
    demand = _demand(n, products)
    shed = _shed(n, captured)
    sources = PP.shortfalls(n, captured)
    out = []
    for bus, loads in n.loads.loc[products].groupby("bus"):
        want = float(demand[list(loads.index)].mul(w, axis=0).sum().sum())
        short = 0.0
        if shed is not None:
            # A switched-off Load's shed covered the others on its bus.
            off = [x for x in n.loads.index[n.loads["bus"] == bus] if not _is_on(n, x)]
            cols = [c for c in [*loads.index, *off] if c in shed.columns]
            short += float(shed[cols].mul(w, axis=0).sum().sum())
        known = True
        for s in sources:
            if s.bus != bus:
                continue
            if s.p is None and s.source == "generator" and n.is_solved:
                continue  # a save drops an all-zero dispatch
            if s.p is None or s.flag == "lost_production_capture_stale":
                known = False
            else:
                short += float((s.p.fillna(0.0).clip(lower=0.0) * w).sum())
        if want > 0 and (
            not known or short > 1e-6 * want
        ):  # solver dust is not a shortfall
            carriers = [str(c) for c in loads["carrier"] if str(c)]
            product = carriers[0] if carriers else str(n.buses.at[bus, "carrier"])
            out.append(
                {
                    "product": product,
                    "name": _product_name(n, product),
                    "loads": [str(x) for x in loads.index],
                    "unmet": short if known else None,
                    "demand": want,
                    "share": short / want if known else None,
                    "unit": _size_unit(n, bus, stock=True),
                }
            )
    return out


def withhold_old_cost_per_mwh(report: dict | None) -> None:
    """Take the cost per MWh off a report saved before `lcoe_status` existed, where that
    version got it wrong: a staged plan (the energy left the years out) and a site that
    makes a product (STUDY-LCOE-2). A single-period electricity site's figure stands.
    The report's own section and completeness say the same, as `eh_study` writes them."""
    tea = (report or {}).get("tea")
    if (
        not isinstance(tea, dict)
        or "lcoe_status" in tea
        or tea.get("lcoe_eur_per_mwh") is None
    ):
        return
    product = any(tea.get(k) is not None for k in ("lcoh_eur_per_kg", "lcoa_eur_per_t"))
    # Product plant without a cost per kg or tonne: the report does not say if it delivered.
    unsure = any(
        tea.get(k) == "not_established" for k in ("lcoh_status", "lcoa_status")
    )
    if product:
        why = REASON_TEXT[PRODUCT]
    elif report.get("period_basis") != "single_period":
        why = (
            "this study ran before the figure counted every year of the plan. "
            "Run the study again to get it"
        )
    elif unsure:
        why = (
            "this study does not record whether its cost also covers a product. "
            "Run the study again to get it"
        )
    else:
        return
    left = "left out" if product else "not established"
    note = f"Cost per MWh served {left}: {why}"
    tea.update(
        lcoe_eur_per_mwh=None,
        lcoe_status="skipped" if product else "not_established",
        lcoe_note=f"{left.capitalize()}: {why}",
        notes=note,
    )
    section = (report.get("sections") or {}).get("tea")
    if isinstance(section, dict):
        # The cost per kg or tonne is still the section's figure.
        status = "ok" if product else "not_established"
        section.update(status=status, payload=dict(tea), note=note)
        if "tea" in (report.get("completeness") or {}):
            report["completeness"]["tea"] = status
