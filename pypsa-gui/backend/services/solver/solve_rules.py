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

import contextlib
import copy
import logging
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pandas as pd

from services.solver import (
    always_on,
    candidate_start,
    committable_ramp,
    earlier_results,
    island_site,
    module_units,
    operating_reserve,
    ramp_limits,
    scuc,
    stopped_solves,
    whole_numbers,
    window_state,
)
from services.solver.cfe_constraint import converters_reach

logger = logging.getLogger(__name__)

META_KEY = "assistant_solve_rules"


def _demand_charge_full_year(n, cfg) -> bool:
    """E1-07: a sampled year pays its monthly demand charge for twelve months; a solve from before paid the
    modelled months only."""
    from services.commercial.lp_bindings import demand_scaled_by_config

    return bool(demand_scaled_by_config(n, getattr(cfg, "commercial", None)))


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


def _power_flow_with_stages(n, cfg) -> bool:
    """E3-11: a run of the AC power flow alone on a project with investment periods counted every branch in every one.
    It is refused now, so only a stored one is reached."""
    from services.period_utils import has_stages

    return _setting(cfg, "mode") == "pf" and has_stages(n)


def _n1_with_stages(n, cfg) -> bool:
    """E3-13: a solve over several periods checked each with the outages of the last one's grid (refused now), and a
    period that had nothing left to size was solved without N-1. A size limit per build period gives a period something
    to size that this does not see: such a plan is marked too, though it was right."""
    from services.period_utils import branches_change

    if not (_setting(cfg, "sclopf") and _setting(cfg, "multi_investment_periods")):
        return False
    if _setting(cfg, "solve_strategy") != "myopic":
        return branches_change(n)
    ahead = (
        _setting(cfg, "lf_aggregate_future")
        and _setting(cfg, "sclopf_scope") != "current_period"
    )
    return (ahead and branches_change(n)) or _a_period_sizes_nothing(n)


def _a_period_sizes_nothing(n) -> bool:
    """Whether a period has no asset to size that comes into service in it: the ones before it are fixed by then."""
    from services.period_utils import active_assets

    sizing: set = set()
    for name in ("Generator", "Link", "Line", "Transformer", "StorageUnit", "Store"):
        c = n.c[name]
        if not len(c.extendables):
            continue
        in_service = pd.DataFrame(
            {p: active_assets(n, name, p) for p in n.investment_periods}
        ).loc[c.extendables]
        sizing |= set(in_service[in_service.any(axis=1)].idxmax(axis=1))
    return bool(set(n.investment_periods) - sizing)


def _setting(cfg, name: str):
    return cfg.get(name) if isinstance(cfg, dict) else getattr(cfg, name, None)


def _co2_hourly_efficiency(n, cfg) -> bool:
    """E1-06: a CO2 price charges an hourly efficiency by the hour; a solve from before took one efficiency."""
    from services.co2_override import priced_by_hourly_efficiency

    return bool(priced_by_hourly_efficiency(n, cfg))


def _cells_wear(n, cfg) -> bool:
    """The solve charges a battery's cells for the wear of their use (`battery_wear`)."""
    from services.solver.battery_wear import reaches

    return reaches(n, cfg)


def _electric_by_bus(n, cfg) -> bool:
    """E1-46: a solve left out the load on a bus named DC, LV or low voltage. Whatever the limits: a study
    adds its own, and the hours of unserved energy are counted at the solve."""
    from services.carrier_kind import reads_differently

    return reads_differently(n)


def _bus_named_like_a_load(n, cfg) -> bool:
    """E4-50: the adequacy report of a solve read a bus by the load of the same name."""
    from services.adequacy.metrics import name_clash

    return name_clash(n)


def _constant_load_growth(n, cfg) -> bool:
    """E1-08: load growth scales a load typed as one number too; a solve from before left it out."""
    from services.adequacy.demand import scaled_constant_loads

    return bool(scaled_constant_loads(n, cfg))


def _schedule_on_sized_link(n, cfg) -> bool:
    """E8-12: a solve from before did not hold a connection schedule in MW on a link that it sizes or builds in steps,
    and neither did the binary check of its plan. An agreement with a fee per kW has the solve size a fixed link."""
    import numpy as np

    from services.adequacy import energization as en

    held = [
        link
        for link in en.energized_links(n)
        if bool(n.links.at[link, "active"])
        and np.isfinite(en.energization_mw(n, link)).any()
    ]
    if any(
        bool(n.links.at[link, "p_nom_extendable"]) or en.built_in_steps(n, link)
        for link in held
    ):
        return True
    commercial = getattr(cfg, "commercial", None)
    if not held or not commercial:
        return False
    from services.commercial import lp_bindings

    c = lp_bindings._parse(commercial)
    return (
        c.poc_link in held
        and c.connection is not None
        and c.connection.kind == "firm"
        and c.connection.capacity_fee is not None
    )


def _converter_period_weights(n, cfg) -> bool:
    """Issue 39: a period-by-period solve charged converter and STATCOM sizes for one year of each period."""
    from services.solver.pcs_statcom import pcs_statcom_tags

    return (
        getattr(cfg, "solve_strategy", "full") == "myopic"
        and bool(getattr(cfg, "multi_investment_periods", False))
        and any(tagged is not None for tagged in pcs_statcom_tags(n))
    )


def _build_years(n, cfg) -> bool:
    """E1-47, E1-49: a staged solve put an asset that is in service in no period into the first one, and ran one without
    a build year past its lifetime, or one without a lifetime past the years its cost was worked out over."""
    from services.period_utils import assumed_life, solved_otherwise

    if not getattr(cfg, "multi_investment_periods", False):
        return False
    periods = getattr(cfg, "investment_periods", None) or None
    return solved_otherwise(n, periods, assumed_life(n, cfg))


def _shut_branch_opens_its_ring(n, cfg) -> bool:
    """E1-41: a line or transformer that can carry nothing in an hour kept its ring closed, and the others with
    it. The load flow after the solve let power through one that is not in a ring too."""
    from services.solver.open_branches import by_opening, in_a_ring

    if getattr(cfg, "run_ac_pf_after_lopf", False):
        return any(gone for _hours, gone in by_opening(n, n.snapshots))
    return bool(in_a_ring(n, n.snapshots))


def _electric_rings_split_by_reactance(n, cfg) -> bool:
    """E1-53: in a ring on buses not called "AC", power split by resistance, not only for direct current."""
    from services.solver.open_branches import renamed_rings

    return renamed_rings(n, n.snapshots)


def _sized_line_gets_its_impedance(n, cfg) -> bool:
    """E1-42: a line that the solve sized kept the impedance of the size it had before."""
    from services.solver.built_rings import changes_a_plan

    return changes_a_plan(n, cfg)


def _typed_transformer_impedance(n, cfg) -> bool:
    """E1-64: a sized transformer with a type had the impedance of its entered size, and held at its size it carried
    its type's rating."""
    from services.solver.built_rings import typed_transformer_changes_a_plan

    return typed_transformer_changes_a_plan(n, cfg)


def _line_losses_leave_the_rating(n, cfg) -> bool:
    """E1-50: with line losses a line stopped at about 95 % of its rating."""
    from services.solver.line_losses import touches

    return touches(n, cfg)


def _margin_counts_reach(n, cfg) -> bool:
    """E1-31: the reserve margin or the firm-power rule counted a supply that cannot reach a load."""
    from services.solver.adequacy import reach_changes_the_margin

    return reach_changes_the_margin(n, cfg)


def _margin_branch_limits(n, cfg) -> bool:
    """Issue 07: the reserve margin counted more than the branches let through to the loads."""
    from services.solver.adequacy import branch_limits_change_the_margin

    return branch_limits_change_the_margin(n, cfg)


def _margin_rings(n, cfg) -> bool:
    """Issue 09: the reserve margin let power choose its way in a ring of lines."""
    from services.solver.adequacy import ring_changes_the_margin

    return ring_changes_the_margin(n, cfg)


def _island_serves_over_its_own_network(n, cfg) -> bool:
    """E1-60: the island rows compared sums, without the losses and ratings on the way to the critical loads."""
    return bool(getattr(cfg, "island_constraints", False)) and island_site.reaches(n)


def _margin_battery_control(n, cfg) -> bool:
    """BATTERY-RELIEF: the reserve margin counted a battery in full, also without an automatic control."""
    from services.solver.adequacy import batteries_change_the_margin

    return batteries_change_the_margin(n, cfg)


def _hourly_removal_unpaid(n, cfg) -> bool:
    """E1-13: with the switch off, a plant with an hourly CO2 figure below 0 was paid for it."""
    from services.co2_override import hourly_removal_was_paid

    return hourly_removal_was_paid(n, cfg)


def _smoothing_per_period(n, cfg) -> bool:
    """E6-25: a floor, flicker limit or backup reserve was met by every battery of the plan together, and each held it in
    every hour of the plan; now by those in service in each period, each in its own hours. The two differ where a battery
    is out of service in some period, or where the flicker limit asked for dynamic reactive power in a period in which
    it no longer counts."""
    from services.solver import envelope_floors as ef
    from services.solver.sizing_cuts import pst_leaves_out_a_period

    return bool(len(n.investment_periods)) and (
        ef.left_out_somewhere(n, ef._floors(cfg)) or pst_leaves_out_a_period(n)
    )


def _fixed_sizes_hold_reserves(n, cfg) -> bool:
    """FIXED-RESERVES-1: with every size fixed, the reserves for running without the grid were left out."""
    from services.solver.held_reserves import reaches

    return reaches(n, cfg)


def _settled_frequency(n, cfg) -> bool:
    """Issue 49: after a loss without the grid, the reserves did not say how far the frequency settles."""
    if not getattr(cfg, "island_constraints", False):
        return False
    from services.solver import island

    settings = island._settings_of(n)
    return settings is not None and "seamless" in settings["requirements"]["scenarios"]


def _calendar_step_weights(n, cfg) -> bool:
    """Steps of another length than an hour: where the weights do not count their hours (a week that weighs one,
    which `validate_for_run` refuses to solve again; a daily or quarter-hour axis left at 1.0; 3 h weights kept on an
    hourly axis) energy, fuel and emissions were wrong, and with a series finer than a step longer than an hour it
    was solved from the values at each step's first hour, where the mean is taken now."""
    from services.snapshot_index import has_miscounted_step, has_unweighed_coarse_step
    from services.user_timeseries import averages_a_series

    return (
        has_unweighed_coarse_step(n) or has_miscounted_step(n) or averages_a_series(n)
    )


#: A decision study reads only the rules named in `services.study.run_hashes.STUDY_RULES` (E1-23): its options are one
#: flat year with no growth, CO2 price, investment budget, limits per period, connection schedule or whole-number
#: decision, so of these only the battery wear reaches them. A new rule that reaches such a year is added there too.
#: The scenario comparison asks each rule about the project, not about a scenario's own changes (stress, load growth,
#: fuel price, mix): a rule that only such a change brings about would be missed.
RULES: dict[str, tuple[int, Callable[[Any, Any], bool]]] = {
    "budget_single_period": (1, _budget_single_period),
    "budget_counts_additions": (1, _budget_counts_additions),
    "demand_charge_full_year": (1, _demand_charge_full_year),
    "limits_per_period": (1, _limits_per_period),
    "power_flow_with_stages": (1, _power_flow_with_stages),
    "n1_with_stages": (1, _n1_with_stages),
    whole_numbers.RULE: (whole_numbers.VERSION, whole_numbers.touches),
    whole_numbers.MODULES_RULE: (
        whole_numbers.MODULES_VERSION,
        whole_numbers.touches_modules,
    ),
    committable_ramp.RULE: (committable_ramp.VERSION, committable_ramp.touches),
    module_units.RULE: (module_units.VERSION, module_units.touches),
    candidate_start.RULE: (candidate_start.VERSION, candidate_start.touches),
    window_state.RULE: (window_state.VERSION, window_state.touches),
    ramp_limits.RULE: (ramp_limits.VERSION, ramp_limits.touches),
    always_on.RULE: (always_on.VERSION, always_on.touches),
    # The hourly carbon-free target counts what converters draw, not what they make.
    "clean_energy_converter": (1, converters_reach),
    "co2_hourly_efficiency": (1, _co2_hourly_efficiency),
    "constant_load_growth": (1, _constant_load_growth),
    "schedule_on_sized_link": (1, _schedule_on_sized_link),
    "electric_by_bus": (1, _electric_by_bus),
    "bus_named_like_a_load": (1, _bus_named_like_a_load),
    "converter_period_weights": (1, _converter_period_weights),
    "build_years": (1, _build_years),
    # A failed run in parts left a mix of its own results and earlier ones (E1-62).
    earlier_results.RULE: (earlier_results.VERSION, earlier_results.touches),
    # E1-52: only the loss of the largest unit and battery was covered, also where it stayed off.
    "unit_loss_cover": (1, scuc.cover_grew),
    # Issue 34: the reserve, the cover and the renewable target read electric buses by a fixed list of names.
    "reserve_buses": (1, operating_reserve.reserve_changed),
    # Issue 33: the response of a plant of modules counted the whole plant for each module that runs.
    "module_response": (2, scuc.module_response),
    stopped_solves.RULE: (stopped_solves.VERSION, stopped_solves.touches),
    "calendar_step_weights": (2, _calendar_step_weights),
    "battery_wear": (1, _cells_wear),
    "shut_branch_opens_its_ring": (1, _shut_branch_opens_its_ring),
    "electric_rings_split_by_reactance": (1, _electric_rings_split_by_reactance),
    "sized_line_gets_its_impedance": (1, _sized_line_gets_its_impedance),
    "typed_transformer_impedance": (1, _typed_transformer_impedance),
    "line_losses_leave_the_rating": (1, _line_losses_leave_the_rating),
    "margin_counts_reach": (1, _margin_counts_reach),
    "margin_branch_limits": (1, _margin_branch_limits),
    "margin_rings": (1, _margin_rings),
    island_site.RULE: (island_site.VERSION, _island_serves_over_its_own_network),
    "margin_battery_control": (1, _margin_battery_control),
    "hourly_removal_unpaid": (1, _hourly_removal_unpaid),
    "smoothing_per_period": (1, _smoothing_per_period),
    "fixed_sizes_hold_reserves": (1, _fixed_sizes_hold_reserves),
    "settled_frequency": (1, _settled_frequency),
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
    with _asking_about(ctx):
        return cost_touching(ctx.network, state.get("solver_config"))


def _asking_about(ctx):
    """A rule that reads a file of the project reads this project's, whichever is open."""
    from services.pypsa_service import PyPSAService

    if PyPSAService.solve_target_context() is ctx:
        return contextlib.nullcontext()
    return PyPSAService.solving_context(ctx)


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
    with _asking_about(ctx):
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
    from services.period_utils import has_stages

    # E4-61: the floor set one margin for every period, the highest ratio of any. A margin of
    # the project's own is one for all still, so this is no rule of `RULES`.
    own = {
        "floor_margin_per_period": (1, lambda n, _cfg: n is not None and has_stages(n))
    }
    with _asking_about(ctx):
        return {**touching(ctx.network, cfg), **_reached(own, ctx.network, cfg)}


def missing_in(held, ctx) -> tuple[str, ...]:
    """`missing` for a project context and its own solver settings."""
    state = getattr(ctx, "solver_state", None) or {}
    with _asking_about(ctx):
        return missing(held, ctx.network, state.get("solver_config"))


def outdated_in(ctx) -> tuple[str, ...]:
    """`outdated` for a project context and its own solver settings."""
    state = getattr(ctx, "solver_state", None) or {}
    with _asking_about(ctx):
        return outdated(ctx.network, state.get("solver_config"))
