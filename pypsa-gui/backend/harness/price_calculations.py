"""Bounded bus marginal prices for checked answers (checked-results S5).

Observed `buses_t.marginal_price` (already per MWh: PyPSA normalises the dual
by the objective weighting), summarised with generator snapshot weights as
the time weight. No claim about which unit sets the price.
"""

import math

from harness import profile_common as common
from harness import solve_validity

PROFILE = "bus-price/1"
VOLL_TOLERANCE = 1e-6
REFUSALS = frozenset({"unknown_bus", "unsupported_snapshot_scope", "misaligned_source"})
METRICS = {
    "mean_price": {
        "formula_id": "bus-price-time-weighted-mean/1",
        "unit": "EUR/MWh",
        "label": "Time-weighted mean price (generator snapshot weights)",
    },
    "min_price": {"formula_id": "bus-price-min/1", "unit": "EUR/MWh", "label": "Lowest price"},
    "max_price": {"formula_id": "bus-price-max/1", "unit": "EUR/MWh", "label": "Highest price"},
    "hours_at_voll": {
        "formula_id": "bus-price-weighted-hours-at-voll/1",
        "unit": "h",
        "label": "Weighted hours priced at the solve's VoLL",
    },
}
DISCLOSURE = (
    "These are the observed marginal prices of this bus from the optimisation. "
    "The mean is time-weighted with the generator time-step weights. "
    "At the value of lost load means a price equal, within a very small tolerance, to the value of lost load the solve used. "
    "Which unit sets the price is not checked."
)


def source(ctx, entity):
    from harness.calculations import _number
    from services import period_utils

    n = ctx.network
    index = common.single_period_index(n)
    if entity not in n.buses.index:
        raise ValueError("unknown_bus")
    prices = n.buses_t.marginal_price
    if prices is None or not prices.index.equals(index):
        raise ValueError("misaligned_source")
    settings = ctx.solver_state.get("last_solve_settings") or {}
    return {
        "version": 1,
        "profile": PROFILE,
        "entity_id": entity,
        "index": [v.isoformat() for v in index],
        "weight": [_number(v) for v in period_utils.snapshot_weights(n, "generators").reindex(index)],
        "price": [_number(v) for v in prices[entity]] if entity in prices.columns else [None] * len(index),
        "voll": _number(settings.get("voll_eur_per_mwh")),
        "valid_solve": common.lp_outputs_live(ctx),
        # A MIP's buses_t.marginal_price is not a marginal price (S2, G2d), judged by
        # the solve that wrote the prices, not today's config (assistant-assurance 17 S7).
        "solve_limit": (solve_validity.STOCHASTIC if solve_validity.is_stochastic(n)
                        else solve_validity.solved_price_limit(ctx.solver_state, n)),
    }


def calculate(raw, scope):
    if raw.get("version") != 1 or raw.get("profile") != PROFILE or raw["entity_id"] != scope["entity_id"]:
        raise ValueError("price_source_identity")
    a, b = common.window(raw["index"], scope)
    price, weight = raw["price"][a : b + 1], raw["weight"][a : b + 1]
    available, reasons = {}, {}
    base = "unverified_solve" if not raw["valid_solve"] else "invalid_or_missing_price_data"
    if raw["valid_solve"] and raw.get("solve_limit"):
        base = raw["solve_limit"]
    elif raw["valid_solve"] and common.finite(price + weight) and all(w >= 0 for w in weight) and sum(weight) > 0:
        available = {
            "mean_price": math.fsum(w * p for w, p in zip(weight, price)) / math.fsum(weight),
            "min_price": min(price),
            "max_price": max(price),
        }
        voll = raw["voll"]
        if voll is not None and voll > 0:
            available["hours_at_voll"] = math.fsum(
                w for w, p in zip(weight, price) if p >= voll * (1 - VOLL_TOLERANCE)
            )
        else:
            reasons["hours_at_voll"] = "voll_missing_or_zero"
    reasons = {m: reasons.get(m, base) for m in METRICS}
    return common.facts_and_slots(scope, METRICS, available, reasons, b - a + 1)
