"""Pure pre-run finding rules (PRE-RUN-CHECK-1)."""

from __future__ import annotations

MISSING_OR_WRONG = "missing_or_wrong"
UNUSUAL = "unusual"
ASSUMED = "assumed"

# An out-of-range value, a partial result, or a choice with a known cost is
# unusual. An assumed or template value, an unseen step, or a note is assumed.
KIND_BY_CODE: dict[str, str] = {
    # Project, inputs and profiles.
    "assumed_range_unreadable": UNUSUAL,
    "availability_may_include_outages": UNUSUAL,
    "bus_carrier_missing": UNUSUAL,
    "bus_carrier_unknown": UNUSUAL,
    "carrier_zero_co2": UNUSUAL,
    "fuel_curve_slope_low": UNUSUAL,
    "generator_fuel_no_efficiency": UNUSUAL,
    "gen_zero_costs": UNUSUAL,
    "outage_params_implausible": UNUSUAL,
    "outages_folded_into_availability": ASSUMED,  # Explains the documented flag the user set.
    "outages_folded_into_availability_ignored": UNUSUAL,
    "p_max_pu_above_one": UNUSUAL,
    "profile_and_outage_modelled": UNUSUAL,
    "profile_location_missing": ASSUMED,  # Weather profile setup note.
    "safety_tier_off_critical_bus": UNUSUAL,
    "series_averaged_to_steps": UNUSUAL,  # Short peaks and dips are absent from the run.
    "snapshot_weights_nyears_off": UNUSUAL,
    "time_step_weights_miscounted": UNUSUAL,  # Mismatched weights distort energy and cost.
    "timeseries_all_zero": UNUSUAL,
    "timeseries_frozen": UNUSUAL,
    "timeseries_negative": UNUSUAL,
    "timeseries_scale_outlier": UNUSUAL,
    "timeseries_spike": UNUSUAL,
    # Defaults and asset effects.
    "asset_between_periods": UNUSUAL,
    "asset_build_year_assumed": ASSUMED,
    "asset_cost_money_years_mixed": UNUSUAL,
    "asset_lifetime_assumed": ASSUMED,
    "asset_retired_before_periods": UNUSUAL,
    "asset_unbuildable_period": UNUSUAL,
    "battery_wear_counted_twice": UNUSUAL,
    "battery_wear_not_counted": UNUSUAL,
    "battery_wear_unreadable": UNUSUAL,
    "fixed_sizes_zero_nameplate": UNUSUAL,
    "loads_switched_off": ASSUMED,  # Explicitly switched-off load note.
    "storage_initial_ignored": ASSUMED,  # Cyclic storage is the default.
    "uc_start_cost_unweighted": UNUSUAL,
    # Connection and grid.
    "island_no_supply": UNUSUAL,
    "island_under_capacity": UNUSUAL,
    "line_loss_high": UNUSUAL,
    "network_islanded": UNUSUAL,
    "sclopf_large_contingency_set": UNUSUAL,
    "sclopf_radial_subnet": UNUSUAL,
    "sclopf_scope_current_with_lf": UNUSUAL,
    "scuc_contingency_switched_off": UNUSUAL,  # A requested contingency is skipped.
    "stage2_multi_slack": UNUSUAL,
    "stage2_no_explicit_slack": ASSUMED,  # The solver picks the first generator by default.
    "stage2_slack_bus_gone": UNUSUAL,  # The explicitly selected slack bus is missing.
    "transformer_loss_high": UNUSUAL,
    "transformer_type_unregistered": UNUSUAL,
    # Scenarios and solve costs.
    "capex_budget_asset_not_covered": UNUSUAL,
    "capex_budget_not_applied": ASSUMED,  # Operational runs build nothing.
    "capex_budget_unreadable": UNUSUAL,
    "co2_price_no_fossil": UNUSUAL,  # The entered carbon price charges nothing.
    "co2_removal_not_paid": UNUSUAL,
    "curtailment_cost_negative_prices": UNUSUAL,
    "curtailment_cost_on_thermal": UNUSUAL,
    "dsr_double_count_risk": UNUSUAL,
    "dsr_enabled_without_buses": UNUSUAL,
    "dsr_unknown_bus": UNUSUAL,
    "dsr_zero_volume": UNUSUAL,
    "ens_cap_generous": UNUSUAL,
    "ens_cap_without_voll": UNUSUAL,
    "ens_zone_multiple_without_cap": UNUSUAL,
    "multi_period_no_extendable": ASSUMED,  # Fixed sizes give a complete dispatch result.
    "myopic_capacity_locked_after_first_period": UNUSUAL,
    "myopic_sclopf_cost": UNUSUAL,
    "operational_rolling_user_code": UNUSUAL,
    "reserve_margin_carrier_default_derating": ASSUMED,
    "reserve_margin_import_without_outage_data": ASSUMED,  # The solver assumes full availability.
    "reserve_margin_left_to_the_solve": ASSUMED,  # The solve evaluates the margin in full.
    "reserve_margin_longer_solve": UNUSUAL,
    "reserve_margin_myopic_report_is_partial": UNUSUAL,
    "reserve_margin_supply_not_counted": UNUSUAL,
    "rolling_horizon_exceeds_snapshots": ASSUMED,  # One window gives the full solve result.
    "sizes_in_a_ring_take_many_solves": UNUSUAL,
    "voll_no_loads": ASSUMED,  # There is no demand to shed.
    # Commercial and finance.
    "commercial.arbitrage_loop": UNUSUAL,
    "commercial.arbitrage_loop_via_storage": ASSUMED,  # Cross-hour trading is an intended storage use.
    "commercial.contract_asset_missing": UNUSUAL,
    "commercial.contract_tariff_mismatch": UNUSUAL,
    "commercial.demand_partial_months": UNUSUAL,
    "commercial.demand_resolution": UNUSUAL,
    "commercial.dr_without_dsr": UNUSUAL,
    "commercial.eaas_on_poc": UNUSUAL,
    "commercial.grid_connection_double_count": UNUSUAL,
    "commercial.group_fee_bypass": UNUSUAL,
    "commercial.link_price_and_tariff": UNUSUAL,
    "commercial.meter_bypass": UNUSUAL,
    "commercial.ppa_basis_risk": UNUSUAL,
    "commercial.ppa_dispatch_not_contract_optimal": UNUSUAL,
    "commercial.ppa_export_double_count": UNUSUAL,
    "commercial.ppa_generators_switched_off": UNUSUAL,
    "commercial.ppa_uncontracted_output_free": UNUSUAL,
    "commercial.preflight_incomplete": UNUSUAL,  # Some commercial checks did not run.
    "commercial.sleeved_commodity_double_count": UNUSUAL,
    "commercial.tariff_out_of_validity": UNUSUAL,
    "commercial_bind_failed": UNUSUAL,  # Commercial settings were not checked.
    "discount_rate_no_effect": UNUSUAL,  # The entered discount rate is unused.
    "finance_bind_failed": UNUSUAL,  # The investment case may be missing.
    "library_copy_only": ASSUMED,
    "library_newer_version": ASSUMED,
    "tariff_export_exceeds_import": UNUSUAL,
    "tariff_export_exceeds_import_via_storage": ASSUMED,  # Cross-hour trading is an intended storage use.
    # Readiness and study notes.
    "eh_connection_outage_data_missing": ASSUMED,  # Readiness note about absent outage inputs.
    "eh_import_energy_note": UNUSUAL,  # A link may be left outside the energy cap.
    "eh_no_critical_load": UNUSUAL,  # The reliability study has no load marked to protect.
    "eh_no_import_link": UNUSUAL,  # No connection identified in a grid-connected archetype.
    "eh_outage_basis_refused": UNUSUAL,
    "eh_outage_data_missing": ASSUMED,  # Readiness note about absent outage inputs.
    "eh_pack_not_applicable": UNUSUAL,
    "eh_readiness_note": UNUSUAL,  # Unrecognised readiness warnings require confirmation.
    "eh_readiness_unavailable": UNUSUAL,  # The readiness preview failed.
    "eh_scr_not_established": ASSUMED,  # Unsized batteries get a grid strength result after sizing.
    "eh_voll_zero": UNUSUAL,
    "study_chain_unreadable": ASSUMED,  # An unseen previous step, independent of the new run.
    # Existing errors reissued as notes for a switched-off component
    # (validation_service._notes_for_parts_that_are_off). Error severity
    # always overrides these rows, including for components still in use.
    "bus_v_nom_invalid": ASSUMED,
    "carrier_co2_nan": ASSUMED,
    "fuel_curve_co2_cap": ASSUMED,
    "fuel_curve_invalid": ASSUMED,
    "gen_committable_extendable": ASSUMED,
    "gen_control_invalid": ASSUMED,
    "gen_uc_param_invalid": ASSUMED,
    "generator_efficiency_invalid": ASSUMED,
    "generator_min_gt_max": ASSUMED,
    "generator_no_capital_cost": ASSUMED,
    "generator_p_nom_bounds": ASSUMED,
    "generator_p_nom_invalid": ASSUMED,
    "generator_unbounded_neg_cost": ASSUMED,
    "heat_level_above_reach": ASSUMED,
    "import_energy_link_bidirectional": ASSUMED,
    "inventory_cadence_needs_year": ASSUMED,
    "level_without_supplier": ASSUMED,
    "line_no_capital_cost": ASSUMED,
    "line_s_nom_bounds": ASSUMED,
    "line_s_nom_invalid": ASSUMED,
    "line_x_invalid": ASSUMED,
    "link_efficiency_invalid": ASSUMED,
    "link_min_gt_max": ASSUMED,
    "link_no_capital_cost": ASSUMED,
    "link_p_nom_bounds": ASSUMED,
    "link_p_nom_invalid": ASSUMED,
    "link_unbounded_neg_cost": ASSUMED,
    "load_p_set_invalid": ASSUMED,
    "load_p_set_nan": ASSUMED,
    "lost_production_value_below_buy_in": ASSUMED,
    "nonfinite_bound": ASSUMED,
    "nonfinite_bound_partial_coverage": ASSUMED,
    "nonfinite_cost": ASSUMED,
    "nonfinite_cost_partial_coverage": ASSUMED,
    "nonfinite_efficiency": ASSUMED,
    "nonfinite_efficiency_partial_coverage": ASSUMED,
    "nonfinite_input": ASSUMED,
    "nonfinite_input_partial_coverage": ASSUMED,
    "nonfinite_storage_constant": ASSUMED,
    "nonfinite_storage_constant_partial_coverage": ASSUMED,
    "real_rate_unusable": ASSUMED,
    "split_storage_sizes": ASSUMED,
    "split_storage_stages": ASSUMED,
    "stage2_slack_bus_no_generator": ASSUMED,
    "stage2_zero_impedance": ASSUMED,
    "steam_level_above_reach": ASSUMED,
    "storage_max_hours_invalid": ASSUMED,
    "storage_soc_oob": ASSUMED,
    "storageunit_efficiency_invalid": ASSUMED,
    "storageunit_no_capital_cost": ASSUMED,
    "storageunit_p_nom_bounds": ASSUMED,
    "storageunit_p_nom_invalid": ASSUMED,
    "storageunit_unbounded_neg_cost": ASSUMED,
    "store_e_nom_bounds": ASSUMED,
    "store_e_nom_invalid": ASSUMED,
    "store_min_gt_max": ASSUMED,
    "store_no_capital_cost": ASSUMED,
    "store_unbounded_neg_cost": ASSUMED,
    "transformer_no_capital_cost": ASSUMED,
    "transformer_s_nom_bounds": ASSUMED,
    "transformer_s_nom_invalid": ASSUMED,
    "transformer_x_invalid": ASSUMED,
}

KIND_BY_PREFIX: dict[str, str] = {
    "assumed_": ASSUMED,  # Template ledger and current run defaults.
    "study_chain_": ASSUMED,  # Status of previous study steps.
}


def _warning_kind(code: str) -> str | None:
    if code in KIND_BY_CODE:
        return KIND_BY_CODE[code]
    return next(
        (kind for prefix, kind in KIND_BY_PREFIX.items() if code.startswith(prefix)),
        None,
    )


def kind_of(item: dict) -> str:
    """Classify a flow item. An unclassified warning needs confirmation."""
    if item["severity"] == "error":
        return MISSING_OR_WRONG
    if item["severity"] == "warning":
        return _warning_kind(item["code"]) or UNUSUAL
    return ASSUMED


def unknown_codes(items) -> list[str]:
    """Return the sorted unique codes of warnings missing from the table."""
    return sorted(
        {
            item["code"]
            for item in items
            if item["severity"] == "warning" and _warning_kind(item["code"]) is None
        }
    )


def to_confirm(items) -> list[dict]:
    """Copy the current unacknowledged, in-scope unusual items with their hashes."""
    from services.flow_service import _ack_hash

    return [
        {**item, "value_hash": _ack_hash(item)}
        for item in items
        if item.get("in_scope", True)
        and not item.get("acknowledged")
        and kind_of(item) == UNUSUAL
    ]


def start_verdict(items, seen_hashes: set[str] | None) -> dict:
    """Evaluate the current flow items against the exact values the user saw."""
    items = list(items)
    blocked_by = [
        item
        for item in items
        if item.get("in_scope", True)
        and item.get("blocking", True)
        and kind_of(item) == MISSING_OR_WRONG
    ]
    confirmations = to_confirm(items)
    seen = seen_hashes or set()
    newly_appeared = [item for item in confirmations if item["value_hash"] not in seen]
    return {
        "start": not blocked_by and not newly_appeared,
        "blocked_by": blocked_by,
        "to_confirm": confirmations,
        "newly_appeared": newly_appeared,
    }


def button_words(n: int) -> str:
    """Label the single button that confirms all current unusual findings."""
    return f"Confirm {n} and calculate" if n else "Calculate"
