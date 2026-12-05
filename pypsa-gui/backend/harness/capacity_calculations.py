"""Bounded optimised capacities for checked answers (checked-results S6).

The observed `*_nom_opt` of one component of a named class, its change from
`*_nom`, and whether it was built to its upper bound (a disclosed line, not a
number). Per-unit availability limits (s_max_pu, p_max_pu) are not applied.

AA-03 S3 adds, only when asked for by name, the configured input `*_nom`
(`configured_capacity`) and an `available_capacity` slot that is always
unavailable: no availability figure is checked, so none is ever derived from
p_max_pu, s_max_pu or any derate.
"""

import math

from harness import profile_common as common

PROFILE = "capacity/1"
BOUND_TOLERANCE = 1e-6
REFUSALS = frozenset({"unknown_component", "component_class_required", "unsupported_snapshot_scope"})
# Class -> (static table attribute, nominal column, unit, what the number measures).
CLASSES = {
    "Generator": ("generators", "p_nom", "MW", "active power"),
    "Link": ("links", "p_nom", "MW", "power on the input side"),
    "StorageUnit": ("storage_units", "p_nom", "MW", "power"),
    "Store": ("stores", "e_nom", "MWh", "energy"),
    "Line": ("lines", "s_nom", "MVA", "apparent power"),
    "Transformer": ("transformers", "s_nom", "MVA", "apparent power"),
}
METRICS = {
    "optimal_capacity": {
        "formula_id": "observed-nominal-capacity/1",
        "unit": "MW, MVA or MWh by class",
        "label": "Capacity after the solve",
    },
    "capacity_change": {
        "formula_id": "nominal-capacity-change/1",
        "unit": "MW, MVA or MWh by class",
        "label": "Change from the input capacity",
    },
    "configured_capacity": {  # CONFIGURED
        "formula_id": "configured-nominal-capacity/1",
        "unit": "MW, MVA or MWh by class",
        "label": "Configured input capacity (before the solve)",
    },
}
# A request without named metrics gets what capacity/1 always answered (AA-V1-CHANGE-1).
DEFAULT_METRICS = ("optimal_capacity", "capacity_change")
CONFIGURED = "configured_capacity"
# Named, never answered: no availability figure is checked (AA-03 S3, GK B C3).
AVAILABLE = "available_capacity"
AVAILABLE_REASON = "available_capacity_not_checked"
DISCLOSURE = (
    "This is the nominal capacity in the solve, optimised where the asset is extendable. "
    "The availability limits are not applied to the figure."
)
CONFIGURED_DISCLOSURE = (
    "This is the nominal capacity as entered in the inputs, before any solve. "
    "The availability limits are not applied to the figure."
)


def disclosure(scope):
    from harness.calculations import requested_metrics

    metrics = set(requested_metrics(scope))
    if CONFIGURED not in metrics:
        return DISCLOSURE
    if metrics <= {CONFIGURED, AVAILABLE}:
        return CONFIGURED_DISCLOSURE
    # Both figures: each sentence names the figure it describes.
    return (
        "The capacity after the solve is the nominal capacity in the solve, optimised where the asset is extendable. "
        "The configured capacity is the input nominal capacity before the solve. "
        "The availability limits are not applied to either figure."
    )


def source(ctx, entity, component_class):
    from harness.calculations import _number

    n = ctx.network
    index = common.single_period_index(n)
    if component_class not in CLASSES:
        raise ValueError("component_class_required")
    table, nominal, _unit, _side = CLASSES[component_class]
    static = getattr(n, table)
    if entity not in static.index:
        raise ValueError("unknown_component")
    row = static.loc[entity]
    extendable = bool(row.get(nominal + "_extendable", False))
    return {
        "version": 1,
        "profile": PROFILE,
        "entity_id": entity,
        "component_class": component_class,
        "index": [v.isoformat() for v in index],
        "extendable": extendable,
        "nominal": _number(row[nominal]),
        "optimal": _number(row[nominal + "_opt"]) if extendable else _number(row[nominal]),
        "maximum": _number(row.get(nominal + "_max", math.inf)),
        "valid_solve": common.lp_outputs_live(ctx),
    }


def calculate(raw, scope):
    if raw.get("version") != 1 or raw.get("profile") != PROFILE or raw["entity_id"] != scope["entity_id"]:
        raise ValueError("capacity_source_identity")
    unit = CLASSES[raw["component_class"]][2]
    definitions = {m: {**d, "unit": unit} for m, d in METRICS.items()}
    available = {}
    base = "unverified_solve" if not raw["valid_solve"] else "invalid_or_missing_capacity"
    if raw["valid_solve"] and common.finite([raw["nominal"], raw["optimal"]]) and raw["optimal"] >= 0:
        available = {"optimal_capacity": raw["optimal"], "capacity_change": raw["optimal"] - raw["nominal"]}
    reasons = {m: base for m in METRICS}
    # The input needs no solve: it is what was entered, read from the class's own column.
    reasons[CONFIGURED] = "invalid_or_missing_capacity"
    if common.finite([raw["nominal"]]) and raw["nominal"] >= 0:
        available[CONFIGURED] = raw["nominal"]
    facts, slots = common.facts_and_slots(scope, definitions, available, reasons, 1)
    for slot in slots:
        if slot["metric"] == AVAILABLE:
            slot.update(disposition="unavailable", reason=AVAILABLE_REASON)
    return facts, slots


def at_upper_bound(raw):
    """True when built to *_nom_max: relative 1e-6, absolute when the bound is 0, never when inf."""
    x, top = raw["optimal"], raw["maximum"]
    if not raw["extendable"] or x is None or top is None or not math.isfinite(top):
        return False
    return abs(x - top) <= (BOUND_TOLERANCE * top if top > 0 else BOUND_TOLERANCE)


def notes(raw, scope):
    _table, _nominal, unit, side = CLASSES[raw["component_class"]]
    name = {"StorageUnit": "storage unit"}.get(raw["component_class"], raw["component_class"].lower())
    lines = [f"The capacity of a {name} is its nominal {side}, in {unit}."]
    if raw["component_class"] == "StorageUnit":
        lines.append("Its energy capacity is its power capacity times its maximum hours.")
    if raw["extendable"] and CONFIGURED in scope.get("metrics", ()):
        lines.append("The configured capacity is the input nominal capacity before the solve. The solve may build a different capacity.")
    if not raw["extendable"]:
        lines.append("The capacity is fixed and not optimised.")
    elif raw["valid_solve"] and at_upper_bound(raw):
        lines.append("The capacity is built to its upper bound.")
    return lines
