"""The period weights a run's solve charged, and the study cost on them.

One basis for the study's cost and the energy it is divided by
(`.scratch/study-cost-lcoe/definition.md`): each snapshot counts its own
weighting × the weight ``F`` the LP gave its period. ``F`` is read from the
solve's stamp (``assumptions.solve_discount``): present value × years when
auto-discount ran, the network's ``investment_period_weightings.objective``
when the stamp records that it did not, 1 on a single period. The solve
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

#: Why a study cost (or the cost per MWh over it) has no value, in the words
#: every reader shows.
REASON_TEXT = {
    OBJECTIVE_NOT_FINITE: "the solve recorded no finite objective",
    WEIGHTS_UNKNOWN: ("this result does not record how the solve discounted its periods. "
                      "Run it again to get the figure"),
    MYOPIC: ("the plan was solved one period at a time, so the solve's cost covers only the "
             "last period"),
    ROLLING: ("the plan was solved in rolling windows, so the solve's cost covers only the "
              "last window"),
    NO_ENERGY: "no electricity was served",
    # Owner decision STUDY-LCOE-2: true of the site, so running again changes nothing.
    PRODUCT: ("the site delivers another product besides electricity, and the study's cost "
              "covers both"),
}


def reason_text(code: str | None) -> str | None:
    """``code`` in words; an unknown code reads as itself, None as None."""
    return None if code is None else REASON_TEXT.get(code, str(code))


def period_weights(n) -> dict[int, float] | None:
    """``{period: F}``; ``{}`` on a single period (F = 1), None when not known."""
    if not isinstance(n.snapshots, pd.MultiIndex):
        return {}
    from services.solver.assumptions import UNKNOWN, solve_discount

    stamp = solve_discount(n)
    if stamp == UNKNOWN:
        return None
    periods = [int(p) for p in n.snapshots.get_level_values(0).unique()]
    if stamp is None:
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


def product_loads(n) -> list[str]:
    """The Loads that take something other than electricity (hydrogen, ammonia,
    tonnes, heat) and ask for any of it."""
    from services.adequacy.metrics import electrical_columns

    electrical = set(electrical_columns(n, list(n.loads.index)))
    products = [x for x in n.loads.index if x not in electrical]
    if not products:
        return []
    demand = n.get_switchable_as_dense("Load", "p_set")[products]
    return [x for x in products if float(demand[x].sum()) > 0]


def _electrical_demand(n) -> pd.DataFrame:
    """Demand per electrical Load (MW). A solved network's own ``loads_t.p``:
    the demand the LP was built on, load growth and inactive periods included.
    Unsolved, or a frame without every Load: ``p_set``, fixed Loads included."""
    from services.adequacy.metrics import electrical_columns

    cols = electrical_columns(n, list(n.loads.index))
    p = getattr(n.loads_t, "p", None)
    if getattr(n, "is_solved", False) and p is not None and set(cols) <= set(p.columns):
        return p[cols]
    return n.get_switchable_as_dense("Load", "p_set")[cols]


def served_electricity_mwh(n, captured: dict | None) -> tuple[float | None, str | None]:
    """``(MWh, reason)``: electrical demand less the electrical Loads' own shed,
    each snapshot on the weights the solve charged. Exactly one is None. A site
    that also delivers a product has none to divide its cost by (STUDY-LCOE-2)."""
    if n.loads is None or n.loads.empty:
        return None, NO_ENERGY
    if product_loads(n):
        return None, PRODUCT
    w = snapshot_weights(n, "generators")
    if w is None:
        return None, WEIGHTS_UNKNOWN
    served = float(_electrical_demand(n).mul(w, axis=0).sum().sum())
    served -= shed_electricity_mwh(n, captured) or 0.0
    return (served, None) if served > 0 else (None, NO_ENERGY)


def shed_electricity_mwh(n, captured: dict | None) -> float | None:
    """Electrical shed on the weights the solve charged; None when not known."""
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


def unmet_products(n, captured: dict | None) -> list[dict[str, Any]]:
    """Every product (non-electrical) delivery the solved plan left short, over
    the horizon and undiscounted: the shed of its Load, plus what a shortfall
    generator on its bus stood in for."""
    from services.flow_service import _size_unit
    from services.period_utils import snapshot_weights as years_weights

    products = product_loads(n)
    if not products:
        return []
    w = years_weights(n, "generators")
    demand = n.get_switchable_as_dense("Load", "p_set")
    shed = _shed(n, captured)
    gens = n.generators
    roles = (gens["process_role"].astype(str) if "process_role" in gens.columns
             else pd.Series("", index=gens.index))
    p = n.generators_t.p
    out = []
    for bus, loads in n.loads.loc[products].groupby("bus"):
        want = float(demand[list(loads.index)].mul(w, axis=0).sum().sum())
        short = 0.0
        if shed is not None:
            cols = [c for c in loads.index if c in shed.columns]
            short += float(shed[cols].mul(w, axis=0).sum().sum())
        slack = [g for g in gens.index[(gens["bus"] == bus) & (roles == "shortfall")]
                 if g in p.columns]
        short += float(p[slack].clip(lower=0.0).mul(w, axis=0).sum().sum())
        if want > 0 and short > 1e-6 * want:  # solver dust is not a shortfall
            carriers = [str(c) for c in loads["carrier"] if str(c)]
            out.append({"product": carriers[0] if carriers else str(n.buses.at[bus, "carrier"]),
                        "loads": [str(x) for x in loads.index],
                        "unmet": short, "demand": want, "share": short / want,
                        "unit": _size_unit(n, bus, stock=True)})
    return out
