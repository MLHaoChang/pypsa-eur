"""The solve rules a stored plan was made under: {rule: version}.

A corrected solve gives another plan for some projects and the same one for the rest. The input
fingerprint cannot say so (its recipes are frozen, and the inputs did not change), so a solve records
which rules touched its project, in ``n.meta`` beside its fingerprint (`record`). A stored plan is out of
date when a rule touches the project today and the record lacks that version (`outdated`): a plan from
before the rule, on a project the rule reaches, and no other.

To add a rule: a name, its version, and ``touches(n, cfg) -> bool``. It runs on every freshness read, so
it is cheap and reads inputs only, never results. A rule that is changed again gets the next version.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from services.solver import candidate_start, committable_ramp, whole_numbers
from services.solver.cfe_constraint import converters_reach

logger = logging.getLogger(__name__)

META_KEY = "assistant_solve_rules"


def _budget_single_period(n, cfg) -> bool:
    """E1-10: a single-period project with a budget and an asset whose build year has none was solved without it."""
    from services.solver.capex_budget import without_a_year

    return bool(without_a_year(n, cfg))


def _budget_counts_additions(n, cfg) -> bool:
    """E1-10: a solve that may make an existing asset smaller could spend more than its budget on others."""
    from services.solver.capex_budget import shrinkable

    return bool(shrinkable(n, cfg))


def _limits_per_period(n, cfg) -> bool:
    from services.vintage_service import second_asset_of_a_kind, stages_beside_a_size

    return second_asset_of_a_kind(n, cfg) or stages_beside_a_size(n)


def _co2_hourly_efficiency(n, cfg) -> bool:
    """E1-06: a CO2 price charges an hourly efficiency by the hour; a solve from before took one efficiency."""
    from services.co2_override import priced_by_hourly_efficiency

    return bool(priced_by_hourly_efficiency(n, cfg))


def _constant_load_growth(n, cfg) -> bool:
    """E1-08: load growth scales a load typed as one number too; a solve from before left it out."""
    from services.adequacy.demand import scaled_constant_loads

    return bool(scaled_constant_loads(n, cfg))


def _hourly_removal_unpaid(n, cfg) -> bool:
    """E1-13: with the switch off, a plant with an hourly CO2 figure below 0 was paid for it."""
    from services.co2_override import hourly_removal_was_paid

    return hourly_removal_was_paid(n, cfg)


#: A decision study does not read these rules: its options are one flat year with no growth, CO2 price, investment
#: budget, limits per period or whole-number decision, which no rule reaches today. The first rule that reaches such a
#: year brings that check with it (E1-23).
#: The scenario comparison asks each rule about the project, not about a scenario's own changes (stress, load growth,
#: fuel price, mix): a rule that only such a change brings about would be missed.
RULES: dict[str, tuple[int, Callable[[Any, Any], bool]]] = {
    "budget_single_period": (1, _budget_single_period),
    "budget_counts_additions": (1, _budget_counts_additions),
    "limits_per_period": (1, _limits_per_period),
    whole_numbers.RULE: (whole_numbers.VERSION, whole_numbers.touches),
    committable_ramp.RULE: (committable_ramp.VERSION, committable_ramp.touches),
    candidate_start.RULE: (candidate_start.VERSION, candidate_start.touches),
    # The hourly carbon-free target counts what converters draw, not what they make.
    "clean_energy_converter": (1, converters_reach),
    "co2_hourly_efficiency": (1, _co2_hourly_efficiency),
    "constant_load_growth": (1, _constant_load_growth),
    "hourly_removal_unpaid": (1, _hourly_removal_unpaid),
}


def _co2_in_the_total(n, cfg) -> bool:
    """E1-05: the total cost holds what a CO2 price costs; a cost a study kept from before left it out."""
    from services.co2_override import co2_price_applies

    return co2_price_applies(n, cfg)[0]


#: Rules about a cost that a study keeps, the lifecycle cost of a scenario or mix planning record. The plan and its
#: Results are as they were (Results work the cost out when read), so these are not in `RULES`. The architecture
#: comparison and the system type map need none: their cost is the solve's own objective, the CO2 price included.
#: A scenario holds a CO2 price only in its fork's settings, which is what is asked.
COST_RULES: dict[str, tuple[int, Callable[[Any, Any], bool]]] = {
    "co2_in_total": (1, _co2_in_the_total),
}


def touching(n, cfg) -> dict[str, int]:
    """The rules that reach this network under these solver settings. A rule that cannot be read counts
    as reaching it: the plan then reads out of date, never wrongly current."""
    return _reached(RULES, n, cfg)


def cost_touching(n, cfg) -> dict[str, int]:
    """`touching` for `COST_RULES`."""
    return _reached(COST_RULES, n, cfg)


def cost_touching_in(ctx) -> dict[str, int]:
    """`cost_touching` for a project context and its own solver settings."""
    state = getattr(ctx, "solver_state", None) or {}
    return cost_touching(ctx.network, state.get("solver_config"))


def _reached(rules, n, cfg) -> dict[str, int]:
    out = {}
    for name, (version, touches) in rules.items():
        try:
            reached = bool(touches(n, cfg))
        except Exception:  # noqa: BLE001
            logger.warning("solve rule %s could not be read", name, exc_info=True)
            reached = True
        if reached:
            out[name] = version
    return out


def record(n, cfg) -> None:
    """Written with the solve's fingerprints, under the same lock."""
    n.meta[META_KEY] = touching(n, cfg)


def recorded(n) -> dict[str, int]:
    """The rules the network's stored plan was made under; empty for one that no rule reached, and for a plan from
    before the rules."""
    meta = getattr(n, "meta", None)
    held = meta.get(META_KEY) if isinstance(meta, dict) else None
    return held if isinstance(held, dict) else {}


def missing(held, n, cfg) -> tuple[str, ...]:
    """The rules that reach this network today and that ``held`` (`touching`, kept by a study that solved copies
    of it) lacks."""
    held = held if isinstance(held, dict) else {}
    return tuple(
        name for name, version in touching(n, cfg).items() if held.get(name) != version
    )


def outdated(n, cfg) -> tuple[str, ...]:
    """The rules this network's stored plan was not made under."""
    return missing(recorded(n), n, cfg)


def touching_in(ctx) -> dict[str, int]:
    """`touching` for a project context and its own solver settings."""
    state = getattr(ctx, "solver_state", None) or {}
    return touching(ctx.network, state.get("solver_config"))


def touching_with_a_margin(ctx) -> dict[str, int]:
    """`touching_in` as if the project also asked for a reserve margin: a scenario's planning stage adds one
    from its firm floor (`coupling.with_ram_floor`), which the project's own settings do not show."""
    state = getattr(ctx, "solver_state", None) or {}
    cfg = copy.copy(state.get("solver_config") or SimpleNamespace())
    # Any margin does: a rule asks whether there is one.
    if isinstance(cfg, dict):
        cfg["reserve_margin"] = cfg.get("reserve_margin") or 0.1
    else:
        cfg.reserve_margin = getattr(cfg, "reserve_margin", None) or 0.1
    return touching(ctx.network, cfg)


def outdated_in(ctx) -> tuple[str, ...]:
    """`outdated` for a project context and its own solver settings."""
    state = getattr(ctx, "solver_state", None) or {}
    return outdated(ctx.network, state.get("solver_config"))
